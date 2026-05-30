# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import io
import zipfile

import frappe
from frappe import _
from frappe.utils import cstr, flt, format_date, format_datetime, get_datetime, getdate, sbool
from frappe.utils.data import get_url

from erpnext.accounts.utils import get_fiscal_year


def execute(filters=None):
	validate_filters(filters)
	columns = get_columns()
	data = get_result(
		company=filters["company"],
		fiscal_year=filters["fiscal_year"],
		from_date=filters.get("from_date"),
		to_date=filters.get("to_date"),
	)

	return columns, data


def validate_filters(filters):
	if not filters.get("company"):
		frappe.throw(_("{0} is mandatory").format(_("Company")))

	if not filters.get("fiscal_year"):
		frappe.throw(_("{0} is mandatory").format(_("Fiscal Year")))

	if getdate(filters.get("to_date")) < getdate(filters.get("from_date")):
		frappe.throw(_("From date must be before To date"))

	fiscal_year = get_fiscal_year(fiscal_year=filters.get("fiscal_year"))
	if not (fiscal_year[1] <= getdate(filters.get("from_date")) <= fiscal_year[2]):
		frappe.throw(_("From date must be within fiscal year {0}").format(fiscal_year[0]))

	if not (fiscal_year[1] <= getdate(filters.get("to_date")) <= fiscal_year[2]):
		frappe.throw(_("To date must be within fiscal year {0}").format(fiscal_year[0]))


def get_columns():
	columns = [
		{"label": "JournalCode", "fieldname": "JournalCode", "width": 90},
		{"label": "JournalLib", "fieldname": "JournalLib", "width": 150},
		{"label": "EcritureNum", "fieldname": "EcritureNum", "width": 160},
		{"label": "EcritureDate", "fieldname": "EcritureDate", "width": 90},
		{"label": "CompteNum", "fieldname": "CompteNum", "width": 90},
		{"label": "CompteLib", "fieldname": "CompteLib", "width": 180},
		{"label": "CompAuxNum", "fieldname": "CompAuxNum", "width": 120},
		{"label": "CompAuxLib", "fieldname": "CompAuxLib", "width": 180},
		{"label": "PieceRefType", "fieldname": "PieceRefType", "width": 90, "hidden": 1},
		{
			"label": "PieceRef",
			"fieldname": "PieceRef",
			"width": 140,
			"fieldtype": "Dynamic Link",
			"options": "PieceRefType",
		},
		{"label": "PieceDate", "fieldname": "PieceDate", "width": 90},
		{"label": "EcritureLib", "fieldname": "EcritureLib", "width": 180},
		{"label": "Debit", "fieldname": "Debit", "width": 90},
		{"label": "Credit", "fieldname": "Credit", "width": 90},
		{"label": "EcritureLet", "fieldname": "EcritureLet", "width": 90},
		{"label": "DateLet", "fieldname": "DateLet", "width": 90},
		{"label": "ValidDate", "fieldname": "ValidDate", "width": 90},
		{"label": "Montantdevise", "fieldname": "Montantdevise", "width": 90},
		{"label": "Idevise", "fieldname": "Idevise", "width": 90},
	]

	return columns


def get_gl_entries(company, fiscal_year, from_date, to_date):
	gle = frappe.qb.DocType("GL Entry")
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	purchase_invoice = frappe.qb.DocType("Purchase Invoice")
	journal_entry = frappe.qb.DocType("Journal Entry")
	payment_entry = frappe.qb.DocType("Payment Entry")
	customer = frappe.qb.DocType("Customer")
	supplier = frappe.qb.DocType("Supplier")
	employee = frappe.qb.DocType("Employee")

	debit = frappe.query_builder.functions.Sum(gle.debit).as_("debit")
	credit = frappe.query_builder.functions.Sum(gle.credit).as_("credit")
	debit_currency = frappe.query_builder.functions.Sum(gle.debit_in_account_currency).as_("debitCurr")
	credit_currency = frappe.query_builder.functions.Sum(gle.credit_in_account_currency).as_("creditCurr")
	gl_creation = frappe.query_builder.functions.Max(gle.creation).as_("GlCreation")
	bill_date = frappe.query_builder.functions.Max(purchase_invoice.bill_date).as_("BillDate")

	query = (
		frappe.qb.from_(gle)
		.left_join(sales_invoice)
		.on(gle.voucher_no == sales_invoice.name)
		.left_join(purchase_invoice)
		.on(gle.voucher_no == purchase_invoice.name)
		.left_join(journal_entry)
		.on(gle.voucher_no == journal_entry.name)
		.left_join(payment_entry)
		.on(gle.voucher_no == payment_entry.name)
		.left_join(customer)
		.on(gle.party == customer.name)
		.left_join(supplier)
		.on(gle.party == supplier.name)
		.left_join(employee)
		.on(gle.party == employee.name)
		.select(
			gle.posting_date.as_("GlPostDate"),
			gle.name.as_("GlName"),
			gle.account,
			gle.transaction_date,
			debit,
			credit,
			debit_currency,
			credit_currency,
			gl_creation,
			gle.accounting_entry_number,
			gle.ecriturenum,
			gle.voucher_type,
			gle.voucher_no,
			gle.against_voucher_type,
			gle.against_voucher,
			gle.account_currency,
			gle.against,
			gle.party_type,
			gle.party,
			gle.accounting_journal,
			gle.remarks,
			gle.is_opening,
			sales_invoice.name.as_("InvName"),
			sales_invoice.customer.as_("InvTitle"),
			sales_invoice.posting_date.as_("InvPostDate"),
			purchase_invoice.name.as_("PurName"),
			purchase_invoice.title.as_("PurTitle"),
			purchase_invoice.posting_date.as_("PurPostDate"),
			bill_date,
			journal_entry.cheque_no.as_("JnlRef"),
			journal_entry.posting_date.as_("JnlPostDate"),
			journal_entry.title.as_("JnlTitle"),
			payment_entry.name.as_("PayName"),
			payment_entry.posting_date.as_("PayPostDate"),
			payment_entry.title.as_("PayTitle"),
			customer.customer_name,
			customer.name.as_("cusName"),
			supplier.supplier_name,
			supplier.name.as_("supName"),
			employee.employee_name,
			employee.name.as_("empName"),
		)
		.where(
			(gle.company == company)
			& (gle.fiscal_year == fiscal_year)
			& (gle.voucher_type != "Period Closing Voucher")
		)
		.groupby(gle.voucher_type, gle.voucher_no, gle.account, gle.name, gle.ecriturenum)
		.orderby(gle.accounting_journal, gle.ecriturenum, gle.posting_date)
	)

	if from_date:
		query = query.where(gle.posting_date >= from_date)

	if to_date:
		query = query.where(gle.posting_date <= to_date)

	return query.run(as_dict=True)


def get_result(company, fiscal_year, from_date, to_date):
	use_supplier_invoice_number_in_fec = frappe.db.get_single_value(
		"Accounts Settings", "use_supplier_invoice_number_in_fec"
	)

	data = get_gl_entries(company, fiscal_year, from_date, to_date)
	data = order_data(data)

	company_currency = frappe.get_cached_value("Company", company, "default_currency")
	accounts = frappe.get_all(
		"Account",
		filters={"Company": company},
		fields=["name", "account_number", "account_name"],
	)
	journal_codes = {
		j.name: j.journal_code for j in frappe.get_all("Accounting Journal", fields=["journal_code", "name"])
	}

	journals = {
		j.journal_code: j.journal_name
		for j in frappe.get_all("Accounting Journal", fields=["journal_code", "journal_name"])
	}

	fiscal_year_start_date = frappe.db.get_value("Fiscal Year", fiscal_year, "year_start_date")
	if getdate(from_date) == getdate(fiscal_year_start_date):
		result = get_opening_entries_for_fec(
			company, fiscal_year, fiscal_year_start_date, accounts, journal_codes, journals, company_currency
		)
	else:
		result = []

	party_data = [x for x in data if x.get("against_voucher")]

	for d in data:
		JournalCode = journal_codes.get(
			d.get("accounting_journal")
		)  # or re.split("-|/|[0-9]", d.get("voucher_no"))[0]
		EcritureNum = d.get("ecriturenum") or d.get("accounting_entry_number")

		EcritureDate = format_datetime(d.get("GlPostDate"), "yyyyMMdd")

		account_number = [
			{"account_number": account.account_number, "account_name": account.account_name}
			for account in accounts
			if account.name == d.get("account") and account.account_number
		]
		if account_number:
			CompteNum = account_number[0]["account_number"]
			CompteLib = account_number[0]["account_name"]
		else:
			frappe.throw(
				_(
					"Account number for account {0} is not available.<br> Please setup your Chart of Accounts correctly."
				).format(d.get("account"))
			)

		if d.get("party_type") == "Customer":
			CompAuxNum = d.get("cusName")
			CompAuxLib = d.get("customer_name")

		elif d.get("party_type") == "Supplier":
			CompAuxNum = d.get("supName")
			CompAuxLib = d.get("supplier_name")

		elif d.get("party_type") == "Employee":
			CompAuxNum = d.get("empName")
			CompAuxLib = d.get("employee_name")

		else:
			CompAuxNum = ""
			CompAuxLib = ""

		# ValidDate = date the entry was submitted/validated, not the accounting date
		ValidDate = format_datetime(
			getdate(d.get("GlCreation")) if d.get("GlCreation") else d.get("GlPostDate"),
			"yyyyMMdd",
		)

		PieceRef = ""
		if use_supplier_invoice_number_in_fec:
			if d.get("voucher_type") == "Purchase Invoice":
				PieceRef = frappe.db.get_value(d.get("voucher_type"), d.get("voucher_no"), "bill_no")
			if d.get("voucher_type") == "Journal Entry":
				PieceRef = frappe.db.get_value(d.get("voucher_type"), d.get("voucher_no"), "cheque_no")

		if not PieceRef:
			PieceRef = d.get("voucher_no") or "Sans Reference"

		PieceRefType = d.get("voucher_type") or "Sans Reference"

		if d.get("is_opening") == "Yes":
			EcritureLib = _("Opening Entry Journal")
		elif d.get("remarks") and d.get("remarks").lower() not in ("no remarks", _("no remarks").lower()):
			EcritureLib = d.get("remarks")
		elif d.get("voucher_type") == "Sales Invoice":
			EcritureLib = d.get("InvTitle")
		elif d.get("voucher_type") == "Purchase Invoice":
			EcritureLib = d.get("PurTitle")
		elif d.get("voucher_type") == "Journal Entry":
			EcritureLib = d.get("JnlTitle")
		elif d.get("voucher_type") == "Payment Entry":
			EcritureLib = d.get("PayTitle")
		else:
			EcritureLib = d.get("voucher_type")

		EcritureLib = " ".join(EcritureLib.splitlines()) if EcritureLib else ""

		# PieceDate = date of the source document; for purchase invoices use bill_date
		# (the date on the supplier's invoice) when it differs from the posting date
		if d.get("voucher_type") == "Purchase Invoice":
			piece_date_raw = d.get("BillDate") or d.get("PurPostDate") or d.get("GlPostDate")
		elif d.get("voucher_type") == "Sales Invoice":
			piece_date_raw = d.get("InvPostDate") or d.get("GlPostDate")
		elif d.get("voucher_type") == "Journal Entry":
			piece_date_raw = d.get("JnlPostDate") or d.get("GlPostDate")
		elif d.get("voucher_type") == "Payment Entry":
			piece_date_raw = d.get("PayPostDate") or d.get("GlPostDate")
		else:
			piece_date_raw = d.get("GlPostDate")
		PieceDate = format_datetime(piece_date_raw, "yyyyMMdd")

		debit = "{:.2f}".format(d.get("debit")).replace(".", ",")

		credit = "{:.2f}".format(d.get("credit")).replace(".", ",")

		if d.debit == d.credit == 0:
			continue

		Idevise = d.get("account_currency")

		DateLet = get_date_let(d, party_data) if d.get("against_voucher") else None
		EcritureLet = d.get("against_voucher", "") if DateLet else ""

		Montantdevise = None
		if Idevise != company_currency:
			Montantdevise = (
				"{:.2f}".format(d.get("debitCurr")).replace(".", ",")
				if d.get("debitCurr") != 0
				else "{:.2f}".format(d.get("creditCurr")).replace(".", ",")
			)

		row = {
			"JournalCode": JournalCode,
			"JournalLib": journals.get(JournalCode),
			"EcritureNum": EcritureNum,
			"EcritureDate": EcritureDate,
			"CompteNum": CompteNum,
			"CompteLib": CompteLib.strip(),
			"CompAuxNum": CompAuxNum,
			"CompAuxLib": CompAuxLib.strip(),
			"PieceRefType": PieceRefType,
			"PieceRef": PieceRef,
			"PieceDate": PieceDate,
			"EcritureLib": EcritureLib,
			"Debit": debit,
			"Credit": credit,
			"EcritureLet": EcritureLet,
			"DateLet": DateLet or "",
			"ValidDate": ValidDate,
			"Montantdevise": Montantdevise,
			"Idevise": Idevise if Idevise != company_currency else None,
		}

		result.append(row)

	return result


def get_opening_entries_for_fec(
	company, fiscal_year, fiscal_year_start_date, accounts, journal_codes, journals, company_currency
):
	"""
	Dynamically compute à-nouveaux from Account Closing Balance of the previous Period Closing Voucher.
	Physical carry-forward GL entries (voucher_type='Period Closing Voucher') are excluded from the FEC
	query, so opening balances must be reconstructed here to stay DGFiP-compliant.
	"""
	previous_pcv = frappe.db.get_value(
		"Period Closing Voucher",
		{"company": company, "period_end_date": ("<", fiscal_year_start_date), "docstatus": 1},
		"name",
		order_by="period_end_date desc",
	)
	if not previous_pcv:
		return []

	closing_balances = frappe.get_all(
		"Account Closing Balance",
		filters={"period_closing_voucher": previous_pcv, "company": company},
		fields=["account", "debit", "credit", "account_currency"],
	)

	# Aggregate across analytical dimensions — FEC is account-level only
	balances_by_account = {}
	for b in closing_balances:
		entry = balances_by_account.setdefault(
			b.account, {"debit": 0.0, "credit": 0.0, "account_currency": b.account_currency}
		)
		entry["debit"] += flt(b.debit)
		entry["credit"] += flt(b.credit)

	opening_journal = frappe.db.get_value("Accounting Journal", {"type": "Opening"}, "name")
	opening_journal_code = journal_codes.get(opening_journal) if opening_journal else None
	opening_journal_lib = journals.get(opening_journal_code) if opening_journal_code else None
	date_str = format_datetime(getdate(fiscal_year_start_date), "yyyyMMdd")
	accounts_map = {a.name: a for a in accounts if a.account_number}

	rows = []
	for account, bal in balances_by_account.items():
		net = flt(bal["debit"]) - flt(bal["credit"])
		if not net:
			continue

		account_info = accounts_map.get(account)
		if not account_info:
			continue

		debit_val = max(net, 0)
		credit_val = max(-net, 0)
		Idevise = bal["account_currency"]

		rows.append(
			{
				"JournalCode": opening_journal_code,
				"JournalLib": opening_journal_lib,
				"EcritureNum": f"AN-{fiscal_year}",
				"EcritureDate": date_str,
				"CompteNum": account_info.account_number,
				"CompteLib": account_info.account_name.strip(),
				"CompAuxNum": "",
				"CompAuxLib": "",
				"PieceRefType": "Opening Entry",
				"PieceRef": f"AN-{fiscal_year}",
				"PieceDate": date_str,
				"EcritureLib": _("Opening Entry"),
				"Debit": f"{debit_val:.2f}".replace(".", ","),
				"Credit": f"{credit_val:.2f}".replace(".", ","),
				"EcritureLet": "",
				"DateLet": "",
				"ValidDate": date_str,
				"Montantdevise": None,
				"Idevise": Idevise if Idevise != company_currency else None,
			}
		)

	return rows


def get_fec_anomalies(rows):
	"""Return a list of DGFiP compliance anomalies found in prepared FEC rows.

	Each entry: {"type": "error"|"warning", "field": str, "count": int, "message": str}.
	Does not block export — caller decides how to surface the results.
	"""

	def _amt(s):
		try:
			return float(str(s or "0").replace(",", "."))
		except (ValueError, TypeError):
			return 0.0

	anomalies = []

	no_journal = [r for r in rows if not r.get("JournalCode")]
	if no_journal:
		anomalies.append(
			{
				"type": "error",
				"field": "JournalCode",
				"count": len(no_journal),
				"message": _(
					"{0} row(s) have no JournalCode — accounting journal is missing on the GL entry"
				).format(len(no_journal)),
			}
		)

	no_enum = [r for r in rows if not r.get("EcritureNum")]
	if no_enum:
		anomalies.append(
			{
				"type": "error",
				"field": "EcritureNum",
				"count": len(no_enum),
				"message": _("{0} row(s) have no EcritureNum").format(len(no_enum)),
			}
		)

	def _is_collective(compte_num):
		return bool(compte_num) and (
			compte_num.startswith("40") or compte_num.startswith("41") or compte_num.startswith("42")
		)

	missing_aux = [r for r in rows if _is_collective(r.get("CompteNum")) and not r.get("CompAuxNum")]
	if missing_aux:
		anomalies.append(
			{
				"type": "warning",
				"field": "CompAuxNum",
				"count": len(missing_aux),
				"message": _(
					"{0} row(s) on collective accounts (40x/41x/42x) have no CompAuxNum — the counterparty identifier is required by the DGFiP spec"
				).format(len(missing_aux)),
			}
		)

	voucher_totals = {}
	for r in rows:
		ref = r.get("PieceRef") or ""
		if ref in ("Sans Reference", ""):
			continue
		voucher_totals.setdefault(ref, 0.0)
		voucher_totals[ref] += _amt(r.get("Debit")) - _amt(r.get("Credit"))

	unbalanced = [k for k, v in voucher_totals.items() if abs(v) > 0.01]
	if unbalanced:
		anomalies.append(
			{
				"type": "error",
				"field": "balance",
				"count": len(unbalanced),
				"message": _("{0} voucher(s) have unbalanced debit/credit: {1}").format(
					len(unbalanced), ", ".join(unbalanced[:5])
				),
			}
		)

	return anomalies


@frappe.whitelist()
def get_fec_validation_report(filters: str | dict) -> list:
	"""Return DGFiP compliance anomalies for the given FEC filters (called from the UI)."""
	filters = frappe._dict(frappe.parse_json(filters))
	report = execute(filters=filters)
	if not report or not report[1]:
		return []
	return get_fec_anomalies(report[1])


def get_date_let(d, data):
	let_dates = [
		x.get("GlPostDate")
		for x in data
		if (
			x.get("against_voucher") == d.get("against_voucher")
			and x.get("against_voucher_type") == d.get("against_voucher_type")
			and x.get("party") == d.get("party")
		)
	]

	if not let_dates or len(let_dates) == 1:
		let_vouchers = frappe.get_all(
			"GL Entry",
			filters={
				"against_voucher": d.get("against_voucher"),
				"against_voucher_type": d.get("against_voucher_type"),
				"party": d.get("party"),
			},
			fields=["posting_date"],
		)

		if len(let_vouchers) > 1:
			return format_datetime(max([x.get("posting_date") for x in let_vouchers]), "yyyyMMdd")

	return format_datetime(max(let_dates), "yyyyMMdd") if len(let_dates) > 1 else None


def order_data(data):
	ano_data = []
	other_data = []

	ano_journal = frappe.db.get_value("Accounting Journal", filters={"type": "Opening"})

	for d in data:
		if ano_journal:
			if d.accounting_journal == ano_journal:
				ano_data.append(d)
			else:
				other_data.append(d)
		else:
			if d.is_opening:
				ano_data.append(d)
			else:
				other_data.append(d)

	return ano_data + other_data


@frappe.whitelist()
def export_report(filters: str | dict, with_files: bool = False, return_file: bool = False) -> None:
	from frappe.utils.csvutils import to_csv

	filters = frappe._dict(frappe.parse_json(filters))
	with_files = sbool(with_files)

	siren = frappe.db.get_value("Company", filters.company, "siren_number")
	if not siren:
		frappe.msgprint(_("Please register the SIREN number in the company information file"))

	year_end_date = frappe.db.get_value("Fiscal Year", filters.fiscal_year, "year_end_date")
	title = f"{siren}FEC{format_date(year_end_date, 'YYYYMMdd')}"
	report = execute(filters=filters)
	if not report:
		return

	prepared_values = []
	header_row = []
	for header in report[0]:
		if header.get("fieldname") != "PieceRefType":
			header_row.append(header.get("label"))

	prepared_values.append(header_row)
	for line in report[1]:
		prepared_line = line.copy()
		prepared_line.pop("PieceRefType")
		prepared_values.append(prepared_line.values())

	fec_csv_file = cstr(to_csv(prepared_values, quoting="QUOTE_MINIMAL", delimiter="\t", escapechar="\\"))

	if not with_files:
		if return_file:
			return fec_csv_file, title
		else:
			frappe.response["result"] = fec_csv_file
			frappe.response["doctype"] = title
			frappe.response["type"] = "txt"

	else:
		frappe.enqueue(
			schedule_fec_export,
			title=title,
			fec_csv_file=fec_csv_file,
			report=report,
			user=frappe.session.user,
			queue="long",
			timeout=3000,
		)


def schedule_fec_export(title, fec_csv_file, report, user):
	from PyPDF2 import PdfMerger, PdfReader

	files = [{"file_name": f"{title}.txt", "content": fec_csv_file}]

	sales_invoice_default_print_format = frappe.get_meta("Sales Invoice").default_print_format
	purchase_invoice_meta = frappe.get_meta("Purchase Invoice")
	ocr_is_installed = purchase_invoice_meta.has_field("ocr_original_file")

	references_added = []
	for line in report[1]:
		merger = PdfMerger()
		if (
			line.get("PieceRef")
			and line.get("PieceRef") not in references_added
			and line.get("PieceRef") != "Sans Reference"
			and line.get("PieceRefType") in ["Sales Invoice", "Purchase Invoice", "Expense Claim"]
		):
			attached_files = frappe.get_all(
				"File",
				filters={
					"attached_to_doctype": line.get("PieceRefType"),
					"attached_to_name": line.get("PieceRef"),
				},
				fields=["name", "file_name", "file_url"],
			)

			if not attached_files and line.get("PieceRefType") == "Sales Invoice":
				try:
					attached_file = frappe.attach_print(
						line.get("PieceRefType"),
						line.get("PieceRef"),
						print_format=sales_invoice_default_print_format,
					)
					content = io.BytesIO(attached_file["fcontent"])
					merger.append(PdfReader(content))
				except Exception as e:
					frappe.log_error(
						"FEC attachments generation for {}: {}".format(
							line.get("PieceRefType"), line.get("PieceRef")
						),
						str(e),
					)

			if not attached_files and line.get("PieceRefType") == "Purchase Invoice" and ocr_is_installed:
				if ocr_file := frappe.db.get_value(
					"Purchase Invoice", line.get("PieceRef"), "ocr_original_file"
				):
					attached_files.append(
						frappe.db.get_value("File", ocr_file, ["name", "file_name", "file_url"], as_dict=True)
					)

			for attached_file in attached_files:
				if attached_file.file_name.endswith(".pdf"):
					filedoc = frappe.get_doc("File", attached_file.name)
					try:
						content = io.BytesIO(filedoc.get_content())
						merger.append(PdfReader(content))
					except Exception:
						continue

			if merger.pages:
				merged_pdf = io.BytesIO()
				merger.write(merged_pdf)

				merger.close()
				merged_pdf.seek(0)

				files.append({"file_name": f'{line.get("PieceRef")}.pdf', "content": merged_pdf.read()})

			references_added.append(line.get("PieceRef"))

	filename = f'FEC+Pieces_{get_datetime().strftime("%Y%m%d_%H%M%S")}.zip'
	zip_file = zip_files(files)
	file = save_fec_file(filename, zip_file)
	send_email(file, user)


def save_fec_file(filename, content):
	_file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"is_private": True,
			"content": content,
		}
	)
	return _file.insert(ignore_if_duplicate=True)


def send_email(file, user):
	"""
	Sends the link to the FEC file
	"""
	msg = f"<p>{_('Hello')}</p>"
	msg += "<br>"
	msg = f"<p>{_('Your FEC is ready to be downloaded.')}</p>"
	msg += "<br>"
	msg += f"<a href='{get_url(file.file_url)}'>{_('Download your file')}</a>"

	subject = _("Your FEC is ready - {0}").format(file.file_name)

	frappe.sendmail(recipients=[user], message=msg, subject=subject)


def zip_files(files):
	zip_file = io.BytesIO()
	zf = zipfile.ZipFile(zip_file, "w", zipfile.ZIP_DEFLATED)
	for _file in files:
		zf.writestr(_file["file_name"], _file["content"])
	zf.close()
	return zip_file.getvalue()
