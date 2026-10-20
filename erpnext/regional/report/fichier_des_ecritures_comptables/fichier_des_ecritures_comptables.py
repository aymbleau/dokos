# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import io
import zipfile

import frappe
from frappe import _
from frappe.utils import cstr, flt, format_date, format_datetime, get_datetime, getdate, sbool
from frappe.utils.data import get_url

from erpnext.accounts.utils import get_fiscal_year

# @dokos: the à-nouveaux are derived from the ledger by a shared service, so that the FEC
# and the MyUnisoft push cannot disagree about a fiscal year's opening position.
from erpnext.regional.france.fec_descriptif import get_descriptif

# @dokos: the DGFiP controls live in their own module — see the failure they exist for in
# erpnext/regional/france/fec_validation.py.
from erpnext.regional.france.fec_validation import (
	analyse_fec,
	blocking_anomalies,
)
from erpnext.regional.france.fec_validation import (
	get_fec_anomalies as _get_fec_anomalies,
)
from erpnext.regional.france.opening_balances import (
	get_opening_block,
	opening_block_is_emitted,
	resolve_opening_journal,
)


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
		# @dokos: filter on the posting date alone, never on the stored fiscal_year. The
		# à-nouveau block covers everything before the year starts and the body everything
		# from the start on, so the two must partition the ledger by date; an entry whose
		# fiscal_year is stale or empty would otherwise fall in neither.
		# @dokos: is_cancelled — without it the file carries both a cancelled entry and its
		# reversal. Under the immutable ledger nothing is ever marked cancelled and the
		# contre-passation is posted at its own date, which is the correct French treatment,
		# so the same filter is right in both modes.
		.where(
			(gle.company == company)
			& (gle.is_cancelled == 0)
			& (gle.voucher_type != "Period Closing Voucher")
		)
		.groupby(gle.voucher_type, gle.voucher_no, gle.account, gle.name, gle.ecriturenum)
		.orderby(gle.accounting_journal, gle.ecriturenum, gle.posting_date)
	)

	# @dokos: the date range is what bounds the export now that fiscal_year no longer does,
	# so fall back to the year's own bounds rather than leaving either end open.
	fy = get_fiscal_year(fiscal_year=fiscal_year)
	query = query.where(gle.posting_date >= (from_date or fy[1]))
	query = query.where(gle.posting_date <= (to_date or fy[2]))

	return query.run(as_dict=True)


def get_result(company, fiscal_year, from_date, to_date):
	use_supplier_invoice_number_in_fec = frappe.db.get_single_value(
		"Accounts Settings", "use_supplier_invoice_number_in_fec"
	)

	data = get_gl_entries(company, fiscal_year, from_date, to_date)
	data = order_data(data, company)

	company_currency = frappe.get_cached_value("Company", company, "default_currency")
	accounts = frappe.get_all(
		"Account",
		filters={"Company": company},
		fields=["name", "account_number", "account_name"],
	)
	# @dokos: company-scoped — journal codes are unique per company only, so an unscoped
	# lookup hands one company's journal label to another's entries.
	company_journals = frappe.get_all(
		"Accounting Journal",
		filters={"company": company},
		fields=["name", "journal_code", "journal_name"],
	)
	journal_codes = {j.name: j.journal_code for j in company_journals}
	journals = {j.journal_code: j.journal_name for j in company_journals}

	fiscal_year_start_date = frappe.db.get_value("Fiscal Year", fiscal_year, "year_start_date")
	if getdate(from_date) == getdate(fiscal_year_start_date):
		result = get_opening_entries_for_fec(company, fiscal_year, company_currency)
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

		ValidDate = format_datetime(d.get("GlPostDate"), "yyyyMMdd")

		PieceRef = ""
		if use_supplier_invoice_number_in_fec:
			if d.get("voucher_type") == "Purchase Invoice":
				PieceRef = frappe.db.get_value(d.get("voucher_type"), d.get("voucher_no"), "bill_no")
			if d.get("voucher_type") == "Journal Entry":
				PieceRef = frappe.db.get_value(d.get("voucher_type"), d.get("voucher_no"), "cheque_no")

		if not PieceRef:
			PieceRef = d.get("voucher_no") or "Sans Reference"

		PieceRefType = d.get("voucher_type") or "Sans Reference"

		# EcritureLib is the reference title unless it is an opening entry
		if d.get("is_opening") == "Yes":
			EcritureLib = _("Opening Entry Journal")
		if d.get("remarks") and d.get("remarks").lower() not in ("no remarks", _("no remarks")):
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

		PieceDate = format_datetime(d.get("GlPostDate"), "yyyyMMdd")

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


def get_opening_entries_for_fec(company, fiscal_year, company_currency):
	"""Format the fiscal year's a-nouveau block as FEC rows.

	The figures come from :func:`erpnext.regional.france.opening_balances.get_opening_block`,
	which derives them from the ledger itself; this only dresses them in the 18 DGFiP fields.
	The conventional values used here - journal code, ``EcritureNum`` and ``PieceRef`` of
	``AN-<exercice>``, ``PieceDate`` on the first day of the year - are those the descriptif
	produced by :mod:`erpnext.regional.france.fec_descriptif` declares.

	Nothing is emitted while the previous exercice is still open: the block would state a
	closing position that can still change. ``opening_block_is_emitted`` carries the rule and
	the block reports the omission as an anomaly, so the file is never silently short of its
	à-nouveaux.
	"""
	block = get_opening_block(company, fiscal_year)
	if not opening_block_is_emitted(block):
		return []

	journal = resolve_opening_journal(company)
	date_str = format_datetime(block.opening_date, "yyyyMMdd")
	reference = f"AN-{fiscal_year}"

	rows = []
	for line in block.lines:
		# Montantdevise is only meaningful once Idevise is set, and the DGFiP expects both
		# together or neither.
		foreign = line.account_currency and line.account_currency != company_currency
		amount_in_currency = flt(line.debit_in_account_currency) - flt(line.credit_in_account_currency)

		rows.append(
			{
				"JournalCode": journal["code"] if journal else None,
				"JournalLib": journal["label"] if journal else None,
				"EcritureNum": reference,
				"EcritureDate": date_str,
				"CompteNum": line.account_number,
				"CompteLib": line.account_name,
				"CompAuxNum": line.party or "",
				"CompAuxLib": line.party_name or "",
				"PieceRefType": "Opening Entry",
				"PieceRef": reference,
				"PieceDate": date_str,
				"EcritureLib": _("Opening Entry"),
				"Debit": f"{line.debit:.2f}".replace(".", ","),
				"Credit": f"{line.credit:.2f}".replace(".", ","),
				"EcritureLet": "",
				"DateLet": "",
				"ValidDate": date_str,
				"Montantdevise": f"{amount_in_currency:.2f}".replace(".", ",") if foreign else None,
				"Idevise": line.account_currency if foreign else None,
			}
		)

	return rows


#: The controls themselves live in :mod:`erpnext.regional.france.fec_validation`. Re-exported
#: here because this is where callers have always found them.
get_fec_anomalies = _get_fec_anomalies


def _get_opening_section(filters) -> dict:
	"""The à-nouveau block as the analysis should read it, for these filters.

	The block diagnoses itself — an opening position that is unbalanced, missing its result
	account, or held back because the previous exercice is still open is invisible in the
	formatted rows but decides whether the file is compliant.
	"""
	fiscal_year_start = frappe.db.get_value("Fiscal Year", filters.get("fiscal_year"), "year_start_date")
	if getdate(filters.get("from_date")) != getdate(fiscal_year_start):
		return {
			"included": False,
			"is_full_year": False,
			"anomalies": [
				{
					"type": "info",
					"field": "opening_entries",
					"count": 1,
					"message": _(
						"The export covers a fraction of the exercice, so it carries no à-nouveaux. "
						"The file balances on its own but does not restate the opening position."
					),
				}
			],
		}

	block = get_opening_block(filters.get("company"), filters.get("fiscal_year"))
	emitted = opening_block_is_emitted(block)

	return {
		"included": emitted,
		"is_full_year": True,
		"source": block.source,
		"previous_closing_voucher": block.previous_closing_voucher,
		"result_account": block.result_account,
		"total_debit": block.total_debit,
		"total_credit": block.total_credit,
		"is_balanced": block.is_balanced(),
		"lines": len(block.lines),
		"anomalies": block.anomalies,
	}


@frappe.whitelist()
def get_fec_analytics(filters: str | dict) -> dict:
	"""Totals, per-journal breakdown and DGFiP anomalies for the given FEC filters.

	One round trip for the whole Analyse dialog: the report is expensive enough that the
	summary and the controls must not each rebuild it.
	"""
	frappe.has_permission("GL Entry", throw=True)

	filters = frappe._dict(frappe.parse_json(filters))
	report = execute(filters=filters)
	rows = report[1] if report else []

	return analyse_fec(
		rows,
		company=filters.get("company"),
		filters=filters,
		opening=_get_opening_section(filters),
	)


@frappe.whitelist()
def get_fec_validation_report(filters: str | dict) -> list:
	"""Return DGFiP compliance anomalies for the given FEC filters (called from the UI)."""
	return get_fec_analytics(filters)["anomalies"]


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


def order_data(data, company=None):
	"""Hoist real opening entries to the top of the body.

	Distinct from the à-nouveau block: this sorts the genuine ``is_opening='Yes'`` GL entries
	a company posts itself — those the Opening Invoice Creation Tool creates, or a manual
	reprise from a previous accounting system. BOI-CF-IOR-60-40-20 §100 wants both first.
	"""
	ano_data = []
	other_data = []

	# @dokos: company-scoped, otherwise another company's Opening journal decides which of
	# this company's entries count as à-nouveaux.
	journal_filters = {"type": "Opening"}
	if company:
		journal_filters["company"] = company
	ano_journal = frappe.db.get_value("Accounting Journal", filters=journal_filters)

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


def validate_before_export(rows, filters, confirmed: bool = False) -> list:
	"""Refuse to emit a file the DGFiP would reject, unless the caller insists.

	The defect this exists for is an imbalanced file: nothing downstream of here can detect
	one, and nothing upstream did — the anomalies were reachable only through a button the
	accountant had to remember to press before exporting.

	``confirmed`` is the interactive escape hatch. The Analyse dialog sets it once the
	accountant has read the anomalies and chosen to export anyway; a file is sometimes
	needed precisely in order to diagnose it. The Period Closing Voucher path never sets it,
	so a closing cannot archive a non-compliant file.
	"""
	anomalies = analyse_fec(
		rows,
		company=filters.get("company"),
		filters=filters,
		opening=_get_opening_section(filters),
	)["anomalies"]

	blocking = blocking_anomalies(anomalies)
	if blocking and not confirmed:
		frappe.throw(
			_("The FEC does not satisfy {0} DGFiP compliance check(s):").format(len(blocking))
			+ "<ul>"
			+ "".join(f"<li>{frappe.utils.escape_html(item['message'])}</li>" for item in blocking)
			+ "</ul>",
			title=_("FEC Anomalies Detected"),
		)

	return anomalies


@frappe.whitelist()
def export_report(
	filters: str | dict,
	with_files: bool = False,
	return_file: bool = False,
	confirmed: bool = False,
) -> None:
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

	# @dokos: the gate sits here rather than in the UI so that the whitelisted endpoint, the
	# Period Closing Voucher and any server-side caller are all held to it.
	validate_before_export(report[1], filters, confirmed=sbool(confirmed))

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
			# @dokos: the descriptif travels with the file it describes — the conventions the
			# à-nouveau block relies on are only defensible when the vérificateur has both.
			descriptif=get_descriptif(
				filters.company, filters.fiscal_year, filters.get("from_date"), filters.get("to_date")
			),
			queue="long",
			timeout=3000,
		)


def schedule_fec_export(title, fec_csv_file, report, user, descriptif=None):
	from PyPDF2 import PdfMerger, PdfReader

	files = [{"file_name": f"{title}.txt", "content": fec_csv_file}]
	if descriptif:
		files.append({"file_name": f"{title}-descriptif.txt", "content": descriptif})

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

				files.append({"file_name": f"{line.get('PieceRef')}.pdf", "content": merged_pdf.read()})

			references_added.append(line.get("PieceRef"))

	filename = f"FEC+Pieces_{get_datetime().strftime('%Y%m%d_%H%M%S')}.zip"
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
	# The upload size limit applies to user uploads. This archive is generated by the server
	# and a year of attached documents can easily exceed it.
	_file.flags.skip_file_size_check = True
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
