# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: check the VAT numbers of customers in VIES, the European Commission's VAT number
validation service.

The REST API is public and needs no credentials. When the request names the requester (the
company's own VAT number), VIES returns a consultation number (``requestIdentifier``): the proof
of the check towards a tax administration.

A failure of the service (network error, timeout, a member state that does not answer) gives
``Unavailable``, never ``Invalid``: only VIES says that a number is invalid.

Every function here makes network calls: never call them while a document is saved.
"""

from collections.abc import Iterable

import frappe
import requests
from frappe import _
from frappe.utils import add_days, get_datetime, now_datetime

from erpnext.regional.france import eu

VIES_URL = "https://ec.europa.eu/taxation_customs/vies/rest-api/"
TIMEOUT = 10
LOG_TITLE = "VIES check"

STATUS_VALID = "Valid"
STATUS_INVALID = "Invalid"
STATUS_UNAVAILABLE = "Unavailable"
#: The options of Customer.vies_status, after the empty "not checked" value.
STATUSES = (STATUS_VALID, STATUS_INVALID, STATUS_UNAVAILABLE)

#: VIES error codes that say the number itself is wrong. Any other error is a service failure.
INVALID_ERRORS = frozenset(("INVALID_INPUT",))
#: VIES returns this placeholder for a name or an address it does not give.
_NOT_GIVEN = "---"

CUSTOMER_FIELDS = ("vies_status", "vies_checked_on", "vies_request_identifier", "vies_name", "vies_address")


# --- VIES calls ---------------------------------------------------------------------------------


def check_vat_number(vat_number: str | None, requester_vat: str | None = None) -> dict:
	"""Check one VAT number in VIES.

	``requester_vat`` is the VAT number of the company that checks; with it, VIES returns a
	consultation number. Returns ``status``, ``request_identifier``, ``checked_on``, ``name``,
	``address`` and ``error`` (a message when the check did not give a Valid result).
	"""
	vat_number = eu.normalise_vat_number(vat_number)
	prefix, number = vat_number[:2], vat_number[2:]
	if not number or not eu.country_for_vat_prefix(prefix):
		return _result(STATUS_INVALID, error=_("{0} is not an EU VAT number prefix").format(prefix))

	try:
		response = requests.post(
			VIES_URL + "check-vat-number", json=_request_body(prefix, number, requester_vat), timeout=TIMEOUT
		)
	except requests.RequestException as e:
		return _unavailable(vat_number, str(e))
	return _read_check_response(vat_number, response)


def get_unavailable_countries() -> set[str]:
	"""The VAT prefixes (``EL`` for Greece) of the member states VIES reports as unavailable.

	An empty set when the status cannot be read: each number is then checked on its own.
	"""
	try:
		response = requests.get(VIES_URL + "check-status", timeout=TIMEOUT)
		response.raise_for_status()
		countries = response.json().get("countries") or []
	except (requests.RequestException, ValueError) as e:
		frappe.log_error(LOG_TITLE, f"check-status: {e}")
		return set()
	return {row.get("countryCode") for row in countries if row.get("availability") == "Unavailable"}


def _request_body(prefix: str, number: str, requester_vat: str | None) -> dict:
	body = {"countryCode": prefix, "vatNumber": number}
	requester_vat = eu.normalise_vat_number(requester_vat)
	if eu.country_for_vat_prefix(requester_vat[:2]) and len(requester_vat) > 2:
		body.update(requesterMemberStateCode=requester_vat[:2], requesterNumber=requester_vat[2:])
	return body


def _read_check_response(vat_number: str, response: requests.Response) -> dict:
	try:
		data = response.json()
	except ValueError:
		data = {}

	if response.ok and "valid" in data:
		return _checked_result(data)
	codes = [row.get("error") for row in data.get("errorWrappers") or []]
	if response.status_code == 400 and codes and set(codes) <= INVALID_ERRORS:
		return _result(STATUS_INVALID, error=", ".join(codes))
	return _unavailable(vat_number, ", ".join(filter(None, codes)) or f"HTTP {response.status_code}")


def _checked_result(data: dict) -> dict:
	"""The result of an answered check. A member state that does not answer gives ``valid:
	false`` with a ``userError`` other than ``INVALID``: it is a service failure."""
	user_error = data.get("userError")
	if not data.get("valid") and user_error not in (None, "VALID", "INVALID"):
		return _result(STATUS_UNAVAILABLE, error=user_error)
	return _result(
		STATUS_VALID if data.get("valid") else STATUS_INVALID,
		request_identifier=data.get("requestIdentifier") or None,
		name=_given(data.get("name")),
		address=_given(data.get("address")),
	)


def _unavailable(vat_number: str, error: str) -> dict:
	frappe.log_error(LOG_TITLE, f"{vat_number}: {error}")
	return _result(STATUS_UNAVAILABLE, error=error)


def _given(value: str | None) -> str | None:
	value = (value or "").strip()
	return value if value and value != _NOT_GIVEN else None


def _result(status: str, request_identifier=None, name=None, address=None, error=None) -> dict:
	return {
		"status": status,
		"request_identifier": request_identifier,
		"checked_on": now_datetime(),
		"name": name,
		"address": address,
		"error": error,
	}


# --- Customers ----------------------------------------------------------------------------------


def check_customers(customers: Iterable[str], company: str, max_age_days: int = 30) -> dict[str, dict]:
	"""Check the VAT number of each customer and store the result on the Customer.

	A customer checked Valid within ``max_age_days`` is not checked again: its stored result is
	returned. A customer without a VAT number is left out. The member states VIES reports as
	unavailable are not called: their customers are Unavailable.
	"""
	rows = _get_customer_rows(customers)
	requester_vat = get_company_vat(company)
	unavailable = None
	results = {}
	for row in rows:
		if _is_fresh(row, max_age_days):
			results[row.name] = _stored_result(row)
			continue
		if unavailable is None:
			unavailable = get_unavailable_countries()
		results[row.name] = _check_row(row, requester_vat, unavailable)
		_store_result(row.name, results[row.name])
	return results


def get_company_vat(company: str) -> str:
	"""The company's VAT number, normalised, the requester of the checks. A number typed without
	its prefix is French: the checks are made for French companies only."""
	vat_number = eu.normalise_vat_number(frappe.get_cached_value("Company", company, "tax_id"))
	return "FR" + vat_number if vat_number[:1].isdigit() else vat_number


def _get_customer_rows(customers: Iterable[str]) -> list:
	customers = list(set(filter(None, customers)))
	if not customers:
		return []
	customer = frappe.qb.DocType("Customer")
	return (
		frappe.qb.from_(customer)
		.select(customer.name, customer.tax_id, *(customer[field] for field in CUSTOMER_FIELDS))
		.where(customer.name.isin(customers) & customer.tax_id.isnotnull() & (customer.tax_id != ""))
		.run(as_dict=True)
	)


def _is_fresh(row, max_age_days: int) -> bool:
	if row.vies_status != STATUS_VALID or not row.vies_checked_on:
		return False
	return get_datetime(row.vies_checked_on) >= add_days(now_datetime(), -max_age_days)


def _check_row(row, requester_vat: str, unavailable: set[str]) -> dict:
	prefix = eu.normalise_vat_number(row.tax_id)[:2]
	if prefix in unavailable:
		return _result(STATUS_UNAVAILABLE, error=_("VIES reports {0} as unavailable").format(prefix))
	return check_vat_number(row.tax_id, requester_vat)


def _stored_result(row) -> dict:
	return {
		"status": row.vies_status,
		"request_identifier": row.vies_request_identifier,
		"checked_on": row.vies_checked_on,
		"name": row.vies_name,
		"address": row.vies_address,
		"error": None,
	}


def _store_result(customer: str, result: dict) -> None:
	"""The Customer fields describe the last check, whatever its result."""
	keys = ("status", "checked_on", "request_identifier", "name", "address")
	frappe.db.set_value(
		"Customer", customer, {f"vies_{key}": result[key] for key in keys}, update_modified=False
	)


# --- Customer form ------------------------------------------------------------------------------


@frappe.whitelist()
def check_customer_vat(customer: str, company: str | None = None) -> dict:
	"""Check the VAT number of a customer now, from the Customer form."""
	frappe.has_permission("Customer", "write", doc=customer, throw=True)
	company = company or frappe.defaults.get_user_default("Company")
	if not company or frappe.get_cached_value("Company", company, "country") != "France":
		frappe.throw(_("Select a French company to check VAT numbers in VIES"))
	if not frappe.db.get_value("Customer", customer, "tax_id"):
		frappe.throw(_("The customer has no VAT number"))
	return check_customers([customer], company, max_age_days=0)[customer]
