import frappe
from frappe import _

from erpnext.accounts.doctype.bank_transaction.receipt_request import ReceiptRequest

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.throw(_("Log in to upload a receipt"), frappe.PermissionError)

	name = frappe.form_dict.get("transaction")
	context.title = _("Upload a receipt")
	context.transaction = get_transaction_summary(name)
	context.csrf_token = frappe.sessions.get_csrf_token()


def get_transaction_summary(name: str | None) -> dict:
	# One answer for a missing and a forbidden transaction.
	denied = frappe.PermissionError(_("You are not allowed to add a receipt to this transaction"))
	if not name or not frappe.db.exists("Bank Transaction", name):
		raise denied

	request = ReceiptRequest(frappe.get_doc("Bank Transaction", name))
	try:
		request.check_can_upload(frappe.session.user)
	except frappe.PermissionError:
		raise denied from None
	return request.get_portal_summary()
