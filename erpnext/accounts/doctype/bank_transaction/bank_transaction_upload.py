# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, formatdate, getdate
from frappe.utils.dateutils import parse_date
from ofxtools.models.bank import STMTRS
from ofxtools.Parser import OFXTree


@frappe.whitelist()
def upload_ofx_bank_statement() -> dict | None:  # @dokos
	# Parsing a statement is the first step of creating Bank Transactions from it, so that is the
	# right to require.
	frappe.has_permission("Bank Transaction", "create", throw=True)

	ofx_parser = OFXTree()
	columns = [
		{
			"field": "id",
			"label": "ID",
		},
		{"field": "type", "label": _("Type")},
		{
			"field": "date",
			"label": _("Date"),
			"type": "date",
			"width": "100%",
			"dateInputFormat": "yyyy-MM-dd",
			"dateOutputFormat": frappe.db.get_default("date_format")
			.replace("Y", "y")
			.replace("m", "M")
			.replace("D", "d")
			or "yyyy-MM-dd",
		},
		{"field": "description", "label": _("Description")},
		{"field": "debit", "label": _("Debit"), "type": "decimal"},
		{"field": "credit", "label": _("Credit"), "type": "decimal"},
		{"field": "currency", "label": _("Currency")},
	]
	data = []
	try:
		from io import BytesIO

		with BytesIO(frappe.local.uploaded_file) as file:
			ofx_parser.parse(file)
			ofx = ofx_parser.convert()
			stmts = ofx.statements

			for stmt in stmts:
				txs = stmt.transactions or []
				for transaction in txs:
					data.append(make_transaction_row(stmt, transaction, stmt.curdef))

		return {"columns": columns, "data": data}
	except Exception:
		frappe.log_error(_("OFX Parser Error"))
		frappe.throw(_("OFX Parser Error. Please check your error logs."))


def make_transaction_row(stmt, transaction, currency=None):  # @dokos
	return {
		"id": transaction.fitid,
		"type": transaction.trntype,
		"date": formatdate(transaction.dtposted, "YYYY-MM-dd"),
		"description": (transaction.name or "") + " | " + (transaction.memo or ""),
		"debit": abs(transaction.trnamt) if flt(transaction.trnamt) < 0 else 0,
		"credit": transaction.trnamt if flt(transaction.trnamt) > 0 else 0,
		"currency": currency,
		"statement": "Bank" if type(stmt) == STMTRS else "Credit Card",
	}


@frappe.whitelist()
def upload_csv_bank_statement() -> dict:
	# @dokos: CSV twin of upload_ofx_bank_statement (upstream has neither), so it gets the same
	# guard upstream PR #59100 put on its single upload_bank_statement.
	frappe.has_permission("Bank Transaction", "create", throw=True)

	if frappe.safe_encode(frappe.local.uploaded_filename).lower().endswith(b"csv"):
		from frappe.utils.csvutils import read_csv_content

		rows = read_csv_content(frappe.local.uploaded_file)

	elif frappe.safe_encode(frappe.local.uploaded_filename).lower().endswith(b"xlsx"):
		from frappe.utils.xlsxutils import read_xlsx_file_from_attached_file

		rows = read_xlsx_file_from_attached_file(fcontent=frappe.local.uploaded_file)

	elif frappe.safe_encode(frappe.local.uploaded_filename).lower().endswith(b"xls"):
		from frappe.utils.xlsxutils import read_xls_file_from_attached_file

		rows = read_xls_file_from_attached_file(frappe.local.uploaded_file)

	else:
		frappe.throw(_("Please upload a csv, xls or xlsx file"))

	column_row = rows[0]
	columns = [{"field": x, "label": x} for x in column_row]
	rows.pop(0)
	data = []
	for row in rows:
		data.append(dict(zip(column_row, row, strict=False)))

	return {"columns": columns, "data": data}


@frappe.whitelist(methods=["POST"])
def create_bank_entries(columns: str, data: str | list, bank_account: str, upload_type: str | None = None):
	# @dokos: dokos adds OFX import alongside CSV, dispatched via upload_type. Upstream has
	# no upload_type/OFX path — do not drop this signature or the get_header_mapping dispatch.
	if not upload_type:
		frappe.throw(_("Please upload a file first"))

	# insert()/submit() below already enforce this per document, but only after the per-row loop has
	# read the Bank Account and its Bank mapping and written an Error Log for every rejected row —
	# so check once up front rather than failing row by row.
	frappe.has_permission("Bank Transaction", "create", throw=True)
	frappe.has_permission("Bank Account", doc=bank_account, throw=True)

	header_map = get_header_mapping(columns, bank_account, upload_type)  # @dokos
	if not header_map:
		return {"status": "Missing header map"}

	success = 0
	errors = 0
	duplicates = 0
	for d in frappe.parse_json(data):
		if all(item is None for item in d) is True:
			continue
		fields = {}
		for key, _value in header_map.items():
			fields.update({header_map.get(key): d.get(key)})

		frappe.db.savepoint("bank_entry")
		try:
			bank_transaction = frappe.new_doc("Bank Transaction")
			bank_transaction.update(fields)
			bank_transaction.date = getdate(parse_date(bank_transaction.date))
			bank_transaction.bank_account = bank_account
			bank_transaction.flags.import_statement = True
			bank_transaction.insert()
			bank_transaction.submit()
			success += 1
			if not frappe.in_test:
				frappe.db.commit()
		except frappe.UniqueValidationError:
			duplicates += 1
			frappe.clear_messages()

		except frappe.DuplicateEntryError:
			duplicates += 1
			frappe.clear_messages()

		except Exception:
			frappe.db.rollback(save_point="bank_entry")
			frappe.log_error(title="Bank entry creation failed")
			errors += 1
			bank_transaction.log_error(_("Bank transaction creation error"))

	return {"success": success, "errors": errors, "duplicates": duplicates, "status": "Complete"}


def get_header_mapping(columns, bank_account, upload_type):
	if upload_type == "csv":
		return get_csv_header_mapping(columns, bank_account)
	elif upload_type == "ofx":
		return get_ofx_header_mapping(columns)


def get_csv_header_mapping(columns, bank_account):  # @dokos
	return get_bank_mapping(bank_account)


def get_ofx_header_mapping(columns):
	return {
		"id": "reference_number",
		"date": "date",
		"description": "description",
		"debit": "debit",
		"credit": "credit",
	}


def get_bank_mapping(bank_account):
	bank_name = frappe.get_cached_value("Bank Account", bank_account, "bank")
	bank = frappe.get_doc("Bank", bank_name)

	mapping = {row.file_field: row.bank_transaction_field for row in bank.bank_transaction_mapping}

	return mapping


@frappe.whitelist()
def get_bank_accounts_list():
	bank_logos = {
		x.get("name"): x.get("bank_logo") for x in frappe.get_all("Bank", fields=["name", "bank_logo"])
	}

	bank_accounts = frappe.get_all(
		"Bank Account",
		filters={"is_company_account": 1},
		fields=["name", "account_name", "bank", "company"],
	)

	return [dict(x, **{"logo": bank_logos.get(x.get("bank"))}) for x in bank_accounts]
