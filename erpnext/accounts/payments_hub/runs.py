# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: payment runs of the Payments Hub.

A **pay run** is a Payment Order of Purchase Invoices (``payment_order/services``); a **collect
run** is a Sepa Direct Debit collecting Sales Invoices (``sepa_direct_debit/services/collection``).
This module only reads them and forwards the actions to those services."""

from collections import Counter, defaultdict

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce
from frappe.utils import flt, getdate

from erpnext.accounts.doctype.payment_order.services.employees import row_party
from erpnext.accounts.payments_hub.common import (
	date_str,
	get_company_currency,
	get_party_bank_details,
	mask_iban,
	parse_list,
	today,
)

PAY = "pay"
COLLECT = "collect"


def validate_lane(lane: str) -> str:
	if lane not in (PAY, COLLECT):
		frappe.throw(_("Unknown lane {0}").format(lane))
	return lane


# ----------------------------------------------------------------------
# list
# ----------------------------------------------------------------------


def list_runs(company: str, lane: str, limit: int = 20) -> list[dict]:
	if validate_lane(lane) == PAY:
		return _list_pay_runs(company, limit)
	return _list_collect_runs(company, limit)


def _list_pay_runs(company: str, limit: int) -> list[dict]:
	orders = frappe.get_list(
		"Payment Order",
		filters={
			"company": company,
			"payment_order_type": ["in", ["Purchase Invoice", "Employee"]],  # salaries too
			"docstatus": ["<", 2],
		},
		fields=[
			"name",
			"posting_date",
			"total_amount",
			"status",
			"docstatus",
			"approval_status",
			"payment_order_type",
		],
		order_by="creation desc",
		limit=int(limit or 20),
	)
	counts, exceptions = _count_rows(
		"Payment Order Reference", "Payment Order", [order.name for order in orders]
	)
	return [
		{
			"name": order.name,
			"execution_date": date_str(order.posting_date),
			"count": counts.get(order.name, 0),
			"total": flt(order.total_amount),
			"status": "Draft" if order.docstatus == 0 else order.status,
			"approval_status": order.approval_status or None,
			"exceptions": exceptions.get(order.name, 0),
			"kind": "employees" if order.payment_order_type == "Employee" else "suppliers",
		}
		for order in orders
	]


def _list_collect_runs(company: str, limit: int) -> list[dict]:
	files = frappe.get_list(
		"Sepa Direct Debit",
		filters={
			"company": company,
			"schema": ["like", "pain.008%"],
			"payment_order": ["is", "not set"],
			"docstatus": ["<", 2],
		},
		fields=["name", "collection_date", "total_amount", "docstatus"],
		order_by="creation desc",
		limit=int(limit or 20),
	)
	names = [row.name for row in files]
	rows = defaultdict(list)
	if names:
		for row in frappe.get_all(
			"Sepa Direct Debit Details",
			filters={"parenttype": "Sepa Direct Debit", "parent": ["in", names]},
			fields=["parent", "payment_document", "execution_status"],
		):
			rows[row.parent].append(row)

	result = []
	for file in files:
		file_rows = rows.get(file.name, [])
		if not file_rows or any(row.payment_document != "Sales Invoice" for row in file_rows):
			continue  # legacy files of Payment Entries are not collection runs
		result.append(
			{
				"name": file.name,
				"execution_date": date_str(file.collection_date),
				"count": len(file_rows),
				"total": flt(file.total_amount),
				"status": _direct_debit_status(file.docstatus, file_rows),
				"exceptions": sum(1 for row in file_rows if row.execution_status == "Returned"),
			}
		)
	return result


def _direct_debit_status(docstatus: int, rows) -> str:
	if docstatus == 0:
		return "Draft"
	if docstatus == 2:
		return "Cancelled"
	statuses = {row.execution_status for row in rows} - {"Returned"}
	if statuses == {"Executed"}:
		return "Executed"
	if "Executed" in statuses:
		return "Partially Executed"
	return "Released"


def _count_rows(child: str, parenttype: str, parents: list[str]) -> tuple[Counter, Counter]:
	counts, returned = Counter(), Counter()
	if not parents:
		return counts, returned
	for row in frappe.get_all(
		child,
		filters={"parenttype": parenttype, "parent": ["in", parents]},
		fields=["parent", "execution_status"],
	):
		counts[row.parent] += 1
		if row.execution_status == "Returned":
			returned[row.parent] += 1
	return counts, returned


# ----------------------------------------------------------------------
# pay runs
# ----------------------------------------------------------------------


def create_or_extend_run(
	company: str, company_bank_account: str, execution_date, invoices, payment_order: str | None = None
) -> dict:
	invoices = parse_list(invoices)
	if not payment_order:
		from erpnext.accounts.doctype.payment_order.services.creation import (
			create_payment_order_from_invoices,
		)

		_validate_invoices_company(invoices, company)
		return {"name": create_payment_order_from_invoices(invoices, company_bank_account, execution_date)}

	order = _get_draft_order(payment_order)
	if order.company != company:
		frappe.throw(_("Payment Order {0} belongs to another company").format(frappe.bold(order.name)))
	if order.payment_order_type == "Employee" and invoices:
		frappe.throw(
			_("Payment Order {0} pays employees: put supplier invoices in another file").format(
				frappe.bold(order.name)
			)
		)

	existing = {row.reference_name for row in order.references if row.reference_doctype == "Purchase Invoice"}
	to_add = [name for name in invoices if name not in existing]
	if to_add:
		from erpnext.accounts.doctype.payment_order.services.creation import _get_invoices, _validate_invoices

		for name in to_add:
			frappe.has_permission("Purchase Invoice", "read", name, throw=True)
		sources = _get_invoices(to_add)
		if _validate_invoices(to_add, sources) != company:
			frappe.throw(_("The selected invoices belong to another company"))
		for row in _map_invoice_rows(to_add):
			order.append("references", row)

	if company_bank_account:
		order.company_bank_account = company_bank_account
	if execution_date:
		order.posting_date = getdate(execution_date)
	order.save()
	return {"name": order.name}


def _validate_invoices_company(invoices: list[str], company: str) -> None:
	companies = set(
		frappe.get_all("Purchase Invoice", filters={"name": ["in", invoices or [""]]}, pluck="company")
	)
	if companies and companies != {company}:
		frappe.throw(_("The selected invoices belong to another company"))


def _map_invoice_rows(invoices: list[str]) -> list[dict]:
	"""The reference rows the Purchase Invoice mapper builds for the invoices (as "Get Payments
	from" does), so every path fills them the same way."""
	from erpnext.accounts.doctype.purchase_invoice.mapper import make_payment_order

	mapped = None
	for name in invoices:
		mapped = make_payment_order(name, mapped.as_json() if mapped else None)
	fields = ("reference_doctype", "reference_name", "amount", "supplier", "bank_account", "due_date")
	return [{field: row.get(field) for field in fields} for row in mapped.references]


def _get_draft_order(name: str):
	order = frappe.get_doc("Payment Order", name)
	order.check_permission("write")
	if order.docstatus != 0:
		frappe.throw(_("Payment Order {0} is not a draft anymore").format(frappe.bold(order.name)))
	return order


def get_run(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.preflight import get_preflight
	from erpnext.accounts.doctype.payment_order.services.release import get_file_url

	order = frappe.get_doc("Payment Order", name)
	order.check_permission("read")

	preflight = get_preflight(name)
	preflight["execution_date"] = date_str(preflight.get("execution_date"))
	company_iban = frappe.db.get_value("Bank Account", order.company_bank_account, "iban")
	file_record = (
		frappe.db.get_value(
			"Sepa Direct Debit",
			order.sepa_file,
			["name", "file_version", "message_id", "docstatus", "modified", "modified_by"],
			as_dict=True,
		)
		if order.sepa_file
		else None
	)

	return {
		"name": order.name,
		"docstatus": order.docstatus,
		"status": "Draft" if order.docstatus == 0 else order.status,
		"approval_status": order.get("approval_status") or None,
		"approved_by": order.get("approved_by"),
		"company": order.company,
		"company_bank_account": order.company_bank_account,
		"iban_masked": mask_iban(company_iban),
		"execution_date": date_str(order.posting_date),
		"currency": get_company_currency(order.company),
		"total": flt(order.total_amount),
		"number_of_transfers": order.number_of_transfers,
		"kind": "employees" if order.payment_order_type == "Employee" else "suppliers",
		"transit_account": order.transit_account or preflight.get("transit_account"),
		"file": {
			"url": get_file_url(file_record.name),
			"version": file_record.file_version,
			"message_id": file_record.message_id,
		}
		if file_record
		else None,
		"clearing_journal_entry": order.clearing_journal_entry,
		"groups": _get_groups(order),
		"preflight": preflight,
		"timeline": _get_timeline(order, file_record),
	}


def _get_groups(order) -> list[dict]:
	rows = [row for row in order.references if row.reference_name]
	invoices = [row.reference_name for row in rows if row.reference_doctype == "Purchase Invoice"]
	bill_nos = (
		dict(
			frappe.get_all(
				"Purchase Invoice",
				filters={"name": ["in", invoices]},
				fields=["name", "bill_no"],
				as_list=True,
			)
		)
		if invoices
		else {}
	)
	names = _party_names(rows)
	bank_details = get_party_bank_details([row.bank_account for row in rows])

	groups = {}
	for row in rows:
		party_type, party = row_party(row)
		key = (party_type, party, row.bank_account)
		if key not in groups:
			details = bank_details.get(row.bank_account) or frappe._dict()
			groups[key] = {
				# "supplier" names the party of the group, an employee in a salary run
				"party_type": party_type,
				"supplier": party,
				"supplier_name": names.get((party_type, party)) or party,
				"bank_account": row.bank_account,
				"iban_masked": mask_iban(details.iban),
				"total": 0.0,
				"lines": [],
			}
		group = groups[key]
		group["total"] = flt(group["total"] + flt(row.amount), 2)
		group["lines"].append(
			{
				"row": row.name,
				"invoice": row.reference_name,
				"reference_doctype": row.reference_doctype,
				"bill_no": bill_nos.get(row.reference_name)
				if row.reference_doctype == "Purchase Invoice"
				else None,
				"due_date": date_str(row.due_date),
				"amount": flt(row.amount),
				"execution_status": row.execution_status or None,
				"payment_entry": row.payment_entry,
				"end_to_end_id": row.end_to_end_id,
			}
		)
	return list(groups.values())


def _party_names(rows) -> dict[tuple[str, str], str]:
	parties = {}
	for row in rows:
		party_type, party = row_party(row)
		if party:
			parties.setdefault(party_type, set()).add(party)
	fields = {"Supplier": "supplier_name", "Employee": "employee_name"}
	names = {}
	for party_type, party_names in parties.items():
		if party_type not in fields:
			continue
		for name, label in frappe.get_all(
			party_type,
			filters={"name": ["in", list(party_names)]},
			fields=["name", fields[party_type]],
			as_list=True,
		):
			names[(party_type, name)] = label
	return names


def _get_timeline(order, file_record) -> list[dict]:
	submitted = order.docstatus == 1
	released = bool(
		submitted
		and (order.status in ("Released", "Partially Executed", "Executed"))
		and file_record
		and file_record.docstatus == 1
	)
	clearing = (
		frappe.db.get_value(
			"Journal Entry",
			order.clearing_journal_entry,
			["posting_date", "owner", "docstatus"],
			as_dict=True,
		)
		if order.clearing_journal_entry
		else None
	)
	debited = bool(
		submitted
		and (order.status in ("Partially Executed", "Executed") or (clearing and clearing.docstatus == 1))
	)
	approval_status = order.get("approval_status")

	return [
		{
			"key": "ordered",
			"label": _("Ordered"),
			"done": submitted,
			"date": date_str(order.creation),
			"by": order.owner,
		},
		{
			"key": "approved",
			"label": _("Approval not required") if approval_status == "Not Required" else _("Approved"),
			"done": submitted and approval_status in ("Approved", "Not Required"),
			"date": date_str(order.get("approved_on")),
			"by": order.get("approved_by"),
		},
		{
			"key": "released",
			"label": _("Released to the bank"),
			"done": released,
			"date": date_str(file_record.modified) if released else None,
			"by": file_record.modified_by if released else None,
		},
		{
			"key": "debited",
			"label": _("Debited by the bank"),
			"done": debited,
			"date": date_str(clearing.posting_date) if debited and clearing else None,
			"by": clearing.owner if debited and clearing else None,
		},
		{
			"key": "reconciled",
			"label": _("Reconciled"),
			"done": submitted and order.status == "Executed",
			"date": date_str(clearing.posting_date) if clearing and order.status == "Executed" else None,
			"by": None,
		},
	]


def remove_run_line(name: str, row: str) -> None:
	order = _get_draft_order(name)
	rows = [reference for reference in order.references if reference.name != row]
	if len(rows) == len(order.references):
		frappe.throw(_("Row {0} is not a row of Payment Order {1}").format(row, order.name))
	order.set("references", rows)
	order.save()


def update_run(name: str, execution_date=None, company_bank_account: str | None = None) -> None:
	order = _get_draft_order(name)
	if execution_date:
		order.posting_date = getdate(execution_date)
	if company_bank_account:
		order.company_bank_account = company_bank_account
	order.save()


def submit_run(name: str) -> None:
	order = frappe.get_doc("Payment Order", name)
	order.check_permission("submit")
	order.submit()


# ----------------------------------------------------------------------
# collect runs
# ----------------------------------------------------------------------


def get_collection_settings(company: str) -> frappe._dict:
	"""The company's direct debit (pain.008) settings with a transit account."""
	settings = frappe.get_all(
		"Sepa Direct Debit Settings",
		filters={"company": company, "schema": ["like", "pain.008%"], "transit_account": ["is", "set"]},
		fields=["name", "schema", "mode_of_payment", "transit_account"],
		order_by="name asc",
		limit=1,
	)
	if not settings:
		frappe.throw(
			_(
				"Please create Sepa Direct Debit Settings with a direct debit schema (pain.008) and a Transit Account for company {0}"
			).format(frappe.bold(company)),
			title=_("Missing direct debit settings"),
		)
	return settings[0]


def create_direct_debit_run(company: str, invoices, collection_date) -> dict:
	from erpnext.accounts.doctype.sepa_direct_debit.services.collection import get_invoices_to_collect

	frappe.has_permission("Sepa Direct Debit", "create", throw=True)
	invoices = parse_list(invoices)
	if not invoices:
		frappe.throw(_("Select at least one Sales Invoice"))
	settings = get_collection_settings(company)

	collectable = {row["payment_entry"]: row for row in get_invoices_to_collect(company)}
	if not_collectable := [name for name in invoices if name not in collectable]:
		frappe.throw(
			_(
				"These invoices can't be collected by direct debit (not outstanding, of another company, without exactly one active mandate or already in a direct debit): {0}"
			).format(", ".join(frappe.bold(name) for name in not_collectable)),
			title=_("Cannot create the direct debit"),
		)

	doc = frappe.new_doc("Sepa Direct Debit")
	doc.company = company
	doc.settings = settings.name
	doc.schema = settings.schema
	doc.mode_of_payment = settings.mode_of_payment
	doc.currency = get_company_currency(company)
	doc.collection_date = getdate(collection_date)
	for name in invoices:
		row = collectable[name]
		doc.append(
			"payment_entries",
			{
				"payment_document": row["payment_document"],
				"payment_entry": row["payment_entry"],
				"against_account": row["against_account"],
				"amount": row["amount"],
				"posting_date": row["posting_date"],
				"reference_date": row["reference_date"],
				"sepa_mandate": row["sepa_mandate"],
			},
		)
	doc.insert()
	return {"name": doc.name}


def get_direct_debit_run(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.release import get_file_url

	doc = frappe.get_doc("Sepa Direct Debit", name)
	doc.check_permission("read")

	rows = list(doc.payment_entries)
	customers = list({row.against_account for row in rows if row.against_account})
	customer_names = (
		dict(
			frappe.get_all(
				"Customer",
				filters={"name": ["in", customers]},
				fields=["name", "customer_name"],
				as_list=True,
			)
		)
		if customers
		else {}
	)
	mandates = _get_row_mandates(rows)
	return {
		"name": doc.name,
		"docstatus": doc.docstatus,
		"collection_date": date_str(doc.collection_date),
		"total": flt(doc.total_amount),
		"bank_account": frappe.db.get_value("Sepa Direct Debit Settings", doc.settings, "bank_account"),
		"file": {"url": get_file_url(doc.name), "version": doc.file_version, "message_id": doc.message_id}
		if doc.message_id
		else None,
		"lines": [
			{
				"row": row.name,
				"customer": row.against_account,
				"customer_name": customer_names.get(row.against_account) or row.against_account,
				"invoice": row.payment_entry,
				"amount": flt(row.amount),
				"mandate": row.sepa_mandate,
				"sequence_type": row.sequence_type or (mandates.get(row.sepa_mandate) or {}).get("sequence"),
				"execution_status": row.execution_status or None,
				"end_to_end_id": row.end_to_end_id,
				"return_reason_code": row.return_reason_code,
				"return_journal_entry": row.return_journal_entry,
			}
			for row in rows
		],
		"checks": _get_direct_debit_checks(doc, mandates),
	}


def _get_row_mandates(rows) -> dict[str, dict]:
	names = list({row.sepa_mandate for row in rows if row.sepa_mandate})
	if not names:
		return {}
	mandates = frappe.get_all(
		"Sepa Mandate",
		filters={"name": ["in", names]},
		fields=["name", "status", "bank_account", "first_collected_on"],
	)
	bank_details = get_party_bank_details([mandate.bank_account for mandate in mandates])
	return {
		mandate.name: {
			"status": mandate.status,
			"sequence": "RCUR" if mandate.first_collected_on else "FRST",
			"iban": (bank_details.get(mandate.bank_account) or frappe._dict()).iban,
		}
		for mandate in mandates
	}


def _get_direct_debit_checks(doc, mandates: dict) -> list[dict]:
	"""What would stop (error) or deserves a look (warning) before releasing the collection."""
	if doc.docstatus != 0:
		return []
	checks = []
	if not doc.payment_entries:
		checks.append({"level": "error", "message": _("Add the invoices to collect")})
	if not doc.collection_date or getdate(doc.collection_date) <= today():
		checks.append(
			{
				"level": "error",
				"message": _("The collection date must be after today for the bank to process it"),
			}
		)
	if not frappe.db.get_value("Sepa Direct Debit Settings", doc.settings, "transit_account"):
		checks.append(
			{
				"level": "error",
				"message": _("Sepa Direct Debit Settings {0} have no transit account").format(doc.settings),
			}
		)
	for row in doc.payment_entries:
		mandate = mandates.get(row.sepa_mandate)
		if not mandate:
			checks.append(
				{
					"level": "error",
					"message": _("Row {0}: no mandate for customer {1}").format(row.idx, row.against_account),
				}
			)
		elif mandate["status"] != "Active":
			checks.append(
				{
					"level": "error",
					"message": _("Row {0}: mandate {1} is not active").format(row.idx, row.sepa_mandate),
				}
			)
		elif not mandate["iban"]:
			checks.append(
				{
					"level": "error",
					"message": _("Row {0}: the bank account of mandate {1} has no IBAN").format(
						row.idx, row.sepa_mandate
					),
				}
			)
	return checks


def release_direct_debit_run(name: str) -> None:
	doc = frappe.get_doc("Sepa Direct Debit", name)
	doc.check_permission("submit")
	doc.submit()


# ----------------------------------------------------------------------
# exceptions
# ----------------------------------------------------------------------


def get_exceptions(company: str, lane: str) -> list[dict]:
	if validate_lane(lane) == PAY:
		Reference = frappe.qb.DocType("Payment Order Reference")
		Order = frappe.qb.DocType("Payment Order")
		query = (
			frappe.qb.from_(Reference)
			.inner_join(Order)
			.on(Order.name == Reference.parent)
			.select(
				Order.name.as_("run"),
				Reference.name.as_("row"),
				Coalesce(Reference.party, Reference.supplier).as_("party"),
				Reference.amount,
				Reference.return_reason_code.as_("reason_code"),
				Reference.return_journal_entry.as_("journal_entry"),
			)
			.where(Reference.parenttype == "Payment Order")
			.where(Order.company == company)
			.where(Order.docstatus == 1)
			.where(Reference.execution_status == "Returned")
		)
		readable = set(
			frappe.get_list("Payment Order", filters={"company": company, "docstatus": 1}, pluck="name")
		)
	else:
		Details = frappe.qb.DocType("Sepa Direct Debit Details")
		SepaDirectDebit = frappe.qb.DocType("Sepa Direct Debit")
		query = (
			frappe.qb.from_(Details)
			.inner_join(SepaDirectDebit)
			.on(SepaDirectDebit.name == Details.parent)
			.select(
				SepaDirectDebit.name.as_("run"),
				Details.name.as_("row"),
				Details.against_account.as_("party"),
				Details.amount,
				Details.return_reason_code.as_("reason_code"),
				Details.return_journal_entry.as_("journal_entry"),
			)
			.where(Details.parenttype == "Sepa Direct Debit")
			.where(SepaDirectDebit.company == company)
			.where(SepaDirectDebit.docstatus == 1)
			.where(Details.execution_status == "Returned")
		)
		readable = set(
			frappe.get_list("Sepa Direct Debit", filters={"company": company, "docstatus": 1}, pluck="name")
		)

	rows = [row for row in query.run(as_dict=True) if row.run in readable]
	journal_entries = [row.journal_entry for row in rows if row.journal_entry]
	dates = (
		dict(
			frappe.get_all(
				"Journal Entry",
				filters={"name": ["in", journal_entries]},
				fields=["name", "posting_date"],
				as_list=True,
			)
		)
		if journal_entries
		else {}
	)
	return [
		{
			"kind": "returned",
			"run": row.run,
			"row": row.row,
			"party": row.party,
			"amount": flt(row.amount),
			"reason_code": row.reason_code,
			"date": date_str(dates.get(row.journal_entry)),
		}
		for row in rows
	]
