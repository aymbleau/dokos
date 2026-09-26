# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""HTTP client for the MyUnisoft partner API.

Every ``/api/v1`` route needs two credentials: an ``Authorization: Bearer <API token>``
header and an ``X-Third-Party-Secret`` header carrying the partner secret. Both live on
the :doc:`MyUnisoft Connection` record as Password fields.

All traffic goes through :meth:`MyUnisoftClient._request`, which owns the timeout, the
rate limiter, the ``request-id`` capture and the error normalisation, so no caller has to
remember any of it.
"""

import json
import time
from typing import Any
from urllib.parse import urlencode

import frappe
import requests
from frappe import _
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

#: MyUnisoft allows 20 requests per 10 seconds per API token. We stay well inside it with
#: a fixed minimum spacing rather than a burst-then-sleep scheme, because a push runs for
#: minutes and a steady pace is friendlier than repeatedly hitting the ceiling.
MIN_SECONDS_BETWEEN_REQUESTS = 0.7

REQUEST_TIMEOUT = 30

#: Only the last MAD format version is accepted by the /mad/* routes.
MAD_VERSION = "1.0.0"

#: Every account class, for the mandatory repeatable ``classAccount`` filter on /mad/balance.
ALL_ACCOUNT_CLASSES = ("1%", "2%", "3%", "4%", "5%", "6%", "7%")

#: Error codes that mean the credentials themselves are wrong, as opposed to the payload.
AUTH_ERROR_CODES = frozenset(
	{
		"ERR-SECRET-HEADER-NOT-SET",
		"ERR-SECRET-NOT-CONFIGURED",
		"ERR-INVALID-SECRET",
		"ERR-INVALID-AUTH-HEADER",
		"ERR-INVALID-JWT",
		"ERR-INVALID-API-JWT",
		"ERR-INVALID-USER-JWT",
		"ERR-INVALID-FIRM-JWT",
		"ERR-API-TOKEN-NOT-FOUND",
		"ERR-FIRM-TOKEN-NOT-FOUND",
		"ERR-FOLDER-NOT-FOUND",
	}
)

RATE_LIMIT_ERROR_CODES = frozenset({"ERR-TOO-MANY-REQUEST", "ERR-TOO-MANY-CONCURRENT-REQUESTS"})

#: Error codes meaning the folder has no usable exercice. GBL19 is raised by far more than
#: the entry routes — reading the chart of accounts hits it too — so a folder without an
#: exercice covering the current date is unusable end to end, not merely unable to receive
#: entries.
NO_EXERCICE_ERROR_CODES = frozenset({"GBL19", "ECR10"})

#: Remedies for the errors an operator can actually fix, so the desk shows a next step
#: rather than a bare code.
ERROR_HINTS = {
	"GBL19": "No MyUnisoft exercice covers today's date. Create the exercices from the connection before continuing.",
	"ECR10": "The entry date falls outside every MyUnisoft exercice. Create the matching exercice first.",
	"ECR15": "The MyUnisoft exercice covering this date is closed and refuses new entries.",
	"ECR26": "MyUnisoft opening entries cannot be modified once created; correct it in MyUnisoft directly.",
	"ECR31": "MyUnisoft opening entries cannot be deleted; correct it in MyUnisoft directly.",
	"ECR1": "The entry is unbalanced: total debit must equal total credit.",
	"ECR14": "The entry is unbalanced: total debit must equal total credit.",
	"ECR27": "A line carries both a debit and a credit; exactly one must be zero.",
	"COMPTE6": "The account number must start with a digit between 1 and 9.",
	"COMPTE7": "The account number must not exceed 20 characters.",
	"ERR-INVALID-SECRET": "The X-Third-Party-Secret is not recognised. Check it is the partner secret for this environment.",
	"ERR-SECRET-HEADER-NOT-SET": "The X-Third-Party-Secret header is missing.",
	"ERR-API-TOKEN-NOT-FOUND": "The API token has been revoked or does not exist. Generate a new connector key in MyUnisoft.",
}


class MyUnisoftAPIError(frappe.ValidationError):
	"""A non-2xx response from MyUnisoft.

	MyUnisoft always answers with ``{"error": {"code", "message", "details"}}`` and its
	documentation is explicit that ``message`` is not stable — so callers must branch on
	:attr:`code`. :attr:`request_id` comes from the ``request-id`` response header and is
	what MyUnisoft support asks for.
	"""

	def __init__(
		self,
		code: str,
		message: str,
		status_code: int | None = None,
		request_id: str | None = None,
	) -> None:
		self.code = code
		self.raw_message = message
		self.status_code = status_code
		self.request_id = request_id
		super().__init__(f"[{code}] {message}" + (f" (request-id: {request_id})" if request_id else ""))

	@property
	def is_auth_error(self) -> bool:
		return self.code in AUTH_ERROR_CODES

	@property
	def is_rate_limited(self) -> bool:
		return self.code in RATE_LIMIT_ERROR_CODES

	@property
	def needs_exercice(self) -> bool:
		return self.code in NO_EXERCICE_ERROR_CODES

	@property
	def hint(self) -> str | None:
		"""What the operator should do about it, when we know."""
		return ERROR_HINTS.get(self.code)

	def as_message(self) -> str:
		"""Operator-facing one-liner: the remedy when we have one, else MyUnisoft's text."""
		from frappe import _

		hint = self.hint
		return _(hint) if hint else _("{0} — {1}").format(self.code, self.raw_message)


class MyUnisoftClient:
	"""One client per :doc:`MyUnisoft Connection`.

	The rate limit is enforced per API token, so per-company clients do not contend with
	each other. Within one company, never run two clients concurrently.
	"""

	def __init__(self, connection) -> None:
		self.connection = connection
		self.base_url: str = (connection.base_url or "https://api.myunisoft.fr/api/v1").rstrip("/")
		self._last_request_at: float = 0.0
		self._session = self._build_session()

	# ------------------------------------------------------------------ plumbing

	@staticmethod
	def _build_session() -> requests.Session:
		"""Session that retries idempotent reads only.

		``allowed_methods`` deliberately excludes POST: replaying ``POST /entry`` would
		create a duplicate entry. Write-side resilience comes from the
		``entry_origin_partner_id`` probe in the push loop instead.
		"""
		session = requests.Session()
		retry = Retry(
			total=3,
			backoff_factor=1.0,
			status_forcelist=(429, 500, 502, 503, 504),
			allowed_methods=frozenset(["GET"]),
			raise_on_status=False,
		)
		session.mount("https://", HTTPAdapter(max_retries=retry))
		session.mount("http://", HTTPAdapter(max_retries=retry))
		return session

	def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
		api_token = self.connection.get_password("api_token", raise_exception=False)
		secret = self.connection.get_password("third_party_secret", raise_exception=False)
		if not api_token or not secret:
			frappe.throw(
				_(
					"Set both the API Token and the Third Party Secret on the MyUnisoft connection for {0}."
				).format(self.connection.company)
			)

		headers = {
			"Authorization": f"Bearer {api_token}",
			"X-Third-Party-Secret": secret,
			"Accept": "application/json",
		}
		# A société key is already scoped to one folder; sending society-id is only
		# meaningful — and only accepted — with a cabinet key.
		if self.connection.access_type == "Cabinet" and self.connection.myunisoft_society_id:
			headers["society-id"] = str(self.connection.myunisoft_society_id)
		if extra:
			headers.update(extra)
		return headers

	def _throttle(self) -> None:
		elapsed = time.monotonic() - self._last_request_at
		if self._last_request_at and elapsed < MIN_SECONDS_BETWEEN_REQUESTS:
			time.sleep(MIN_SECONDS_BETWEEN_REQUESTS - elapsed)
		self._last_request_at = time.monotonic()

	@staticmethod
	def _sleep_until_rate_limit_reset(response: requests.Response) -> None:
		"""Honour ``X-Rate-Limit-Reset`` when the API says we went too fast.

		The header is an epoch timestamp for the end of the current window. Cap the wait so
		a bogus value cannot park a background job indefinitely.
		"""
		reset = response.headers.get("X-Rate-Limit-Reset")
		delay = 10.0
		if reset:
			try:
				delay = max(0.0, float(reset) - time.time())
			except (TypeError, ValueError):
				pass
		time.sleep(min(delay, 30.0))

	def _request(
		self,
		method: str,
		path: str,
		*,
		params: dict[str, Any] | None = None,
		json_body: Any = None,
		data: bytes | None = None,
		headers: dict[str, str] | None = None,
	) -> Any:
		"""Perform one API call and return the decoded body.

		``path`` is relative to the connection base URL. Raises :class:`MyUnisoftAPIError`
		on any non-2xx response.
		"""
		url = path if path.startswith("http") else f"{self.base_url}/{path.lstrip('/')}"

		for attempt in range(2):
			self._throttle()
			try:
				response = self._session.request(
					method,
					url,
					headers=self._headers(headers),
					params=params,
					json=json_body,
					data=data,
					timeout=REQUEST_TIMEOUT,
				)
			except requests.RequestException as exc:
				raise MyUnisoftAPIError("ERR-CONNECTION", str(exc)) from exc

			if response.ok:
				return self._decode(response)

			error = self._parse_error(response)
			# One polite retry after the documented rate-limit window, then give up so the
			# caller records the failure rather than blocking the whole run.
			if error.is_rate_limited and attempt == 0:
				self._sleep_until_rate_limit_reset(response)
				continue
			raise error

		raise error

	@staticmethod
	def _decode(response: requests.Response) -> Any:
		if not response.content:
			return None
		content_type = response.headers.get("Content-Type") or ""
		if "json" not in content_type:
			return response.content
		try:
			return response.json()
		except ValueError:
			return response.content

	@staticmethod
	def _parse_error(response: requests.Response) -> MyUnisoftAPIError:
		request_id = response.headers.get("request-id")
		code, message = "ERR-HTTP", (response.text or "")[:500]
		try:
			payload = response.json()
		except ValueError:
			payload = None

		if isinstance(payload, dict):
			# Most routes nest the error; /api/authenticate/* returns it at the root.
			error = payload.get("error") if isinstance(payload.get("error"), dict) else payload
			code = error.get("code") or code
			message = error.get("message") or message
			details = error.get("details")
			if isinstance(details, dict):
				request_id = details.get("requestId") or request_id

		return MyUnisoftAPIError(code, message, status_code=response.status_code, request_id=request_id)

	# ------------------------------------------------------------------ metadata

	def key_info(self, extended: bool = True) -> dict:
		"""Token status and the list of routes it may call.

		This call doubles as the documented **activation** step: a freshly generated
		connector key stays "En attente de connexion" in MyUnisoft until it succeeds once.
		"""
		return self._request("GET", "/key/info", params={"mode": "extended"} if extended else None)

	def society(self, mode: int = 1) -> dict:
		society = self._request("GET", "/society", params={"mode": mode})
		# The route is documented as returning an object but has been observed wrapping it
		# in a single-element list.
		if isinstance(society, list):
			society = society[0] if society else {}
		return society or {}

	def exercices(self) -> list[dict]:
		return self._request("GET", "/society/exercice") or []

	def create_exercice(
		self,
		start_date: str,
		end_date: str,
		label: str | None = None,
		review_model_id: int = 1,
	) -> dict:
		"""Create one exercice.

		The route takes a list under an ``exercice`` key, not a bare object, and expects a
		review model — ``1`` is the MyUnisoft standard model.
		"""
		return self._request(
			"POST",
			"/society/exercice",
			json_body={
				"exercice": [
					{
						"start_date": start_date,
						"end_date": end_date,
						"label": label or start_date[:4],
						"id_review_model": review_model_id,
						"change_model": False,
						"used_software": "Dokos",
					}
				]
			},
			headers={"Content-Type": "application/json"},
		)

	def diaries(self) -> list[dict]:
		return self._request("GET", "/diary") or []

	def accounts(self, mode: int = 2) -> list[dict]:
		"""Chart of accounts. ``mode=1`` returns id/number/label only, ``mode=2`` everything."""
		payload = self._request("GET", "/account", params={"mode": mode})
		if isinstance(payload, dict):
			return payload.get("account_array") or []
		return payload or []

	def upsert_account(self, account_number: str, label: str, **extra) -> dict:
		"""Fetch an account by number, creating it when it does not exist.

		The JSON entry import cannot create third-party accounts on the fly, so every
		account must exist before an entry referencing it is posted.
		"""
		return self._request(
			"POST",
			"/account",
			json_body={"account_number": account_number, "label": label, **extra},
			headers={"Content-Type": "application/json"},
		)

	def payment_types(self) -> list[dict]:
		return self._request("GET", "/payment_type") or []

	def currencies(self) -> list[dict]:
		return self._request("GET", "/currencies") or []

	# ------------------------------------------------------------------ entries

	def find_entry(self, id_origin: str) -> dict | None:
		"""Look an entry up by our own partner id, or ``None`` when MyUnisoft has none.

		Used before every push so an entry created just before a crash is not duplicated on
		the next run.

		An unknown id comes back as ``400 GBL10`` ("le paramètre id_origin est manquant ou
		invalide") rather than a 404, so on this route that code means *not found* — verified
		against the API by probing a known id and an unknown one. A genuinely malformed id
		is indistinguishable, which is acceptable here: the caller's next move either way is
		to create the entry, and creating it is what proves the id was usable.
		"""
		try:
			return self._request("GET", "/entry/id", params={"id_origin": id_origin}) or None
		except MyUnisoftAPIError as exc:
			if exc.status_code == 404 or exc.code == "GBL10":
				return None
			raise

	def create_entry(self, payload: dict) -> dict:
		return self._request(
			"POST",
			"/entry",
			params={"type": "e"},
			json_body=payload,
			headers={"Content-Type": "application/json"},
		)

	def entries(self, filters: list[dict], sort: dict | None = None, entry_type: str = "e") -> dict:
		"""Search entries.

		The response carries ``debit_total`` / ``credit_total`` for the whole filtered set,
		which makes this the cheapest control total available. Note that an empty period
		returns just ``{"type": "E"}`` — every other key is absent, never null.
		"""
		body: dict[str, Any] = {"filters": filters}
		if sort:
			body["sort"] = sort
		return (
			self._request(
				"POST",
				"/entries",
				params={"type": entry_type},
				json_body=body,
				headers={"Content-Type": "application/json"},
			)
			or {}
		)

	def account_entries(
		self, account_no: str, start_date: str | None = None, end_date: str | None = None
	) -> Any:
		"""Entries of a single account — the drill-down behind one reconciliation line.

		``search_date`` is a JSON object embedded in the query string, and its dates are
		``YYYYMMDD`` — unlike every other date in this API, which is ``YYYY-MM-DD``.
		"""
		params: dict[str, Any] = {"account_no": account_no}
		if start_date and end_date:
			params["search_date"] = json.dumps(
				{"start_date": start_date.replace("-", ""), "end_date": end_date.replace("-", "")}
			)
		return self._request("GET", "/account/entries", params=params)

	# ------------------------------------------------------------------ balances

	def balance(
		self,
		start_date: str | None = None,
		end_date: str | None = None,
		exercice_id: int | None = None,
		class_accounts: tuple[str, ...] = ALL_ACCOUNT_CLASSES,
	) -> list[dict]:
		"""Account balances as ``SUM(debit - credit)`` over a window of at most 12 months.

		The window is given **either** as a date range **or** as an exercice id, never both:
		sending both is rejected with ``querystring/startDate must NOT be valid``. Dates win
		when both are supplied, since a reconciliation needs an arbitrary cut-off rather
		than a whole exercice.

		``classAccount`` is mandatory and repeatable, so it is encoded by hand rather than
		through the ``params`` dict. MyUnisoft excludes ``OD_EXC`` (extra-accounting)
		journals from these figures.
		"""
		query = [("version", MAD_VERSION)]
		if start_date and end_date:
			query.extend([("startDate", start_date), ("endDate", end_date)])
		elif exercice_id:
			query.append(("idExercice", str(exercice_id)))
		else:
			frappe.throw(_("A date range or an exercice id is required to read MyUnisoft balances."))
		query.extend(("classAccount", value) for value in class_accounts)
		return self._request("GET", f"/mad/balance?{urlencode(query)}") or []

	# ------------------------------------------------------------------ documents

	def add_document(self, location: str, object_id: int, filename: str, content: bytes) -> Any:
		"""Attach a file to an existing entry.

		``location`` is ``ENTRIES`` for a validated entry or ``ENTRIES_TEMP`` for a pending
		invoice. The body is the raw bytes, not multipart.
		"""
		return self._request(
			"POST",
			"/document/add_all_types",
			params={
				"location": location,
				"object_id": object_id,
				"filename_extension": filename,
				"type_result": 1,
			},
			data=content,
			headers={"Content-Type": "application/octet-stream"},
		)
