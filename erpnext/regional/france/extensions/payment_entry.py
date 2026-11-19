import frappe
from frappe import _
from frappe.query_builder import functions
from frappe.query_builder.utils import DocType
from frappe.utils import flt

from erpnext.accounts.utils import get_currency_precision


def add_regional_taxes(doc):
	if frappe.db.get_value("Company", doc.company, "country") != "France":
		return

	company = frappe.get_cached_doc("Company", doc.company)
	if not company.suspense_accounts_settings:
		return

	supense_accounts_mapping = {
		account.vat_suspense_account: account.vat_control_account
		for account in company.suspense_accounts_settings
	}
	supense_accounts = supense_accounts_mapping.keys()

	doc.set("taxes", [])
	# an invoice paid term by term has one reference per term
	allocated_by_previous_rows = {}
	for reference in doc.references:
		invoice = (reference.reference_doctype, reference.reference_name)
		already_allocated = allocated_by_previous_rows.get(invoice, 0.0)
		allocated_by_previous_rows[invoice] = already_allocated + flt(reference.allocated_amount)

		res = get_tax_reversal_entries(
			doc.company, reference.reference_doctype, reference.reference_name, supense_accounts
		)
		for row in res:
			tax_amount = get_vat_to_transfer(reference, abs(flt(row.get("total"))), already_allocated)
			if tax_amount:
				append_taxes(doc, row, supense_accounts_mapping, tax_amount)


def get_vat_to_transfer(reference, pending_vat, already_allocated=0.0):
	"""VAT of the invoice that becomes due with this reference row, for one suspense account.

	The VAT waiting on the suspense account is released in proportion to the amount allocated to
	the invoice, not to the whole paid amount, which may settle several invoices. The share is
	computed on the cumulated amount settled, so that partial payments add up to the exact VAT.
	A credit note (negative total) gives a negative amount: its VAT goes back the other way.

	Args:
	        reference: Payment Entry Reference row. Its outstanding amount is the one before this
	                payment: `validate` runs only on a draft or on submission.
	        pending_vat: VAT posted by the invoice on the suspense account, as a positive amount.
	        already_allocated: Amount allocated to the same invoice by the previous rows of the payment.
	"""
	total = flt(reference.get("total_amount"))
	if not total or not pending_vat:
		return 0.0

	# currency precision, as the GL entries: the float precision may carry a third decimal
	precision = get_currency_precision()
	settled = total - flt(reference.get("outstanding_amount")) + already_allocated
	share_before = min(max(settled / total, 0.0), 1.0)
	share_after = min(max((settled + flt(reference.get("allocated_amount"))) / total, 0.0), 1.0)

	tax_amount = flt(
		flt(pending_vat * share_after, precision) - flt(pending_vat * share_before, precision),
		precision,
	)
	return -tax_amount if total < 0 else tax_amount


def append_taxes(doc, row, supense_accounts_mapping, tax_amount):
	tax_rate = flt(frappe.get_cached_value("Account", row["account"], "tax_rate"))

	doc.append(
		"taxes",
		{
			"add_deduct_tax": "Deduct",
			"included_in_paid_amount": 0,
			"charge_type": "Actual",
			"account_head": row["account"],
			"rate": tax_rate,
			"tax_amount": tax_amount,
			"description": row["remarks"],
		},
	)

	doc.append(
		"taxes",
		{
			"add_deduct_tax": "Add",
			"included_in_paid_amount": 0,
			"charge_type": "Actual",
			"account_head": supense_accounts_mapping.get(row.account),
			"rate": tax_rate,
			"tax_amount": tax_amount,
			"description": row["remarks"],
		},
	)


def get_tax_reversal_entries(company, voucher_type, voucher_no, pending_vat_accounts):
	filters = {
		"is_cancelled": 0,
		"account": ["in", pending_vat_accounts],
		"voucher_type": voucher_type,
		"voucher_no": voucher_no,
		"company": company,
	}

	gl = DocType("GL Entry")
	return frappe.db.get_all(
		"GL Entry",
		filters=filters,
		fields=["account", (functions.Sum(gl.credit) - functions.Sum(gl.debit)).as_("total"), "remarks"],
		group_by="account",
	)
