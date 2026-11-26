# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Per-company resolution of the MyUnisoft connection.

Configuration is per Company: there is no Single doctype and no ambient default, so every
public entry point in this package takes ``company`` as its first argument.
"""

import frappe
from frappe import _

from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import record_run
from erpnext.regional.france.integrations.myunisoft.client import MyUnisoftAPIError, MyUnisoftClient

#: How this integration is named in the Accounting Integration Log.
PROVIDER = "MyUnisoft"


def get_connection(company: str, enabled_only: bool = True):
	"""Return the ``MyUnisoft Connection`` of a company.

	Raises when there is none, or when it exists but is disabled and the caller asked for
	an enabled one.
	"""
	name = frappe.db.get_value("MyUnisoft Connection", {"company": company})
	if not name:
		frappe.throw(
			_("No MyUnisoft connection is configured for company {0}.").format(company),
			title=_("MyUnisoft"),
		)

	connection = frappe.get_doc("MyUnisoft Connection", name)
	if enabled_only and not connection.enabled:
		frappe.throw(
			_("The MyUnisoft connection for company {0} is disabled.").format(company),
			title=_("MyUnisoft"),
		)
	return connection


def get_client(company: str, enabled_only: bool = True) -> MyUnisoftClient:
	return MyUnisoftClient(get_connection(company, enabled_only=enabled_only))


def get_active_connections() -> list[str]:
	"""Companies with an enabled connection, for the scheduler to iterate over."""
	return frappe.get_all("MyUnisoft Connection", filters={"enabled": 1}, pluck="company", order_by="company")


def check_health(company: str, store: bool = True) -> dict:
	"""Probe the credentials and report without raising.

	Hits ``GET /key/info?mode=extended``, which is also the documented activation call: a
	freshly generated connector key stays pending in MyUnisoft until it succeeds once.
	"""
	try:
		connection = get_connection(company, enabled_only=False)
	except frappe.ValidationError as exc:
		return {"status": "error", "message": str(exc)}

	try:
		info = MyUnisoftClient(connection).key_info()
	except MyUnisoftAPIError as exc:
		message = _("{0} — {1}").format(exc.code, exc.raw_message)
		if exc.is_auth_error:
			message = _("Credentials rejected ({0}): {1}").format(exc.code, exc.raw_message)
		result = {"status": "error", "message": message}
	except Exception:
		frappe.log_error(frappe.get_traceback(), "MyUnisoft health check")
		result = {"status": "error", "message": _("Unexpected error, see the Error Log.")}
	else:
		result = {"status": "ok", "message": _describe_key(info), "info": info}

	if store:
		record_run(
			company,
			PROVIDER,
			"Connection",
			"Success" if result["status"] == "ok" else "Failed",
			result["message"],
			error=None if result["status"] == "ok" else result["message"],
		)
	return result


def _describe_key(info: dict) -> str:
	"""One-line summary of a ``key/info`` payload for the health field."""
	target = info.get("target") or {}
	activated = info.get("isActivated")
	return _("Activated: {0} — society {1}, schema {2} — {3} routes available").format(
		_("yes") if activated else _("no"),
		target.get("societyId") or "?",
		target.get("schemaId") or "?",
		len(info.get("routes") or []),
	)


def check_access(company: str, ptype: str = "read", doctype: str = "MyUnisoft Connection") -> None:
	"""Refuse a user who may not work on this company's MyUnisoft data.

	A check on the doctype alone lets a user limited to one company by User Permissions
	read or act on another company's folder, so the company and its own connection are
	checked as well.
	"""
	frappe.has_permission("Company", "read", doc=company, throw=True)
	frappe.has_permission(doctype, ptype, throw=True)
	if frappe.db.exists("MyUnisoft Connection", company):
		connection_ptype = ptype if doctype == "MyUnisoft Connection" else "read"
		frappe.has_permission("MyUnisoft Connection", connection_ptype, doc=company, throw=True)


@frappe.whitelist()
def test_connection(company: str) -> dict:
	"""Desk button. Never raises — the result is rendered as a message."""
	check_access(company, "write")
	return check_health(company, store=True)


@frappe.whitelist()
def fetch_society(company: str) -> dict:
	"""Read the folder identity and store the ids the entry payload needs.

	``etablissement_id`` defaults to the society id: a folder with no secondary
	establishment books everything against the main one.
	"""
	check_access(company, "write")
	connection = get_connection(company, enabled_only=False)
	society = MyUnisoftClient(connection).society(mode=1)

	society_id = society.get("society_id")
	if not society_id:
		frappe.throw(_("MyUnisoft did not return a society id for company {0}.").format(company))

	connection.myunisoft_society_id = society_id
	if not connection.etablissement_id:
		connection.etablissement_id = society_id
	connection.save()

	secondary = society.get("secondary_establishments") or []
	return {
		"name": society.get("name"),
		"siret": society.get("siret"),
		"society_id": society_id,
		"etablissement_id": connection.etablissement_id,
		"secondary_establishments": [{"id": e.get("society_id"), "name": e.get("name")} for e in secondary],
	}


def run_all_health_checks() -> None:
	"""Daily scheduler task.

	One broken connection must never stop the others, so each is isolated.
	"""
	for company in get_active_connections():
		try:
			check_health(company, store=True)
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"MyUnisoft health check: {company}")
