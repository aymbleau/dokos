## temp utility

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import create_batch, cstr

from erpnext.utilities.activation import get_level

LOG_REFERENCE_FIELDS = {
	"Comment": ("reference_doctype", "reference_name"),
	"Version": ("ref_doctype", "docname"),
	"ToDo": ("reference_type", "reference_name"),
	"DocShare": ("share_doctype", "share_name"),
	"View Log": ("reference_doctype", "reference_name"),
	"Document Follow": ("ref_doctype", "ref_docname"),
	"Notification Log": ("document_type", "document_name"),
}


def clear_logs_with_references(doctype, filters):
	names = frappe.get_all(doctype, filters=filters, pluck="name")
	for batch in create_batch(names, 1000):
		attached_files = frappe.get_all(
			"File",
			filters={"attached_to_doctype": doctype, "attached_to_name": ("in", batch)},
			pluck="name",
		)
		if attached_files:
			frappe.delete_doc("File", attached_files, ignore_permissions=True, delete_permanently=True)

		for reference_doctype, (doctype_field, name_field) in LOG_REFERENCE_FIELDS.items():
			frappe.db.delete(reference_doctype, {doctype_field: doctype, name_field: ("in", batch)})

		frappe.db.delete(doctype, {"name": ("in", batch)})


def update_doctypes():
	df = frappe.qb.DocType("DocField")
	dt_table = frappe.qb.DocType("DocType")
	for d in (
		frappe.qb.from_(df)
		.inner_join(dt_table)
		.on(df.parent == dt_table.name)
		.select(df.parent, df.fieldname)
		.where(df.fieldname.like("%description%") & (dt_table.istable == 1))
		.run(as_dict=1)
	):
		dt = frappe.get_doc("DocType", d.parent)

		for f in dt.fields:
			if f.fieldname == d.fieldname and f.fieldtype in ("Text", "Small Text"):
				f.fieldtype = "Text Editor"
				dt.save()
				break


def get_site_info(site_info):
	# called via hook
	company = frappe.db.get_single_value("Global Defaults", "default_company")
	domain = None  # @dokos: kept for compatibility

	if not company:
		company = frappe.get_all("Company", order_by="creation asc", pluck="name")
		company = company[0] if company else None

	if company:
		domain = frappe.get_cached_value("Company", cstr(company), "domain")

	return {"company": company, "domain": domain, "activation": get_level(site_info)}


@contextmanager
def payment_app_import_guard():
	# @dokos: point users to the dokos payments fork on GitLab, not the upstream
	# frappe/payments (marketplace/github). Origin: dokos!601 / 20ae5ad9f4.
	gitlab_link = '<a href="https://gitlab.com/dokos/payments/">Gitlab</a>'  # @dokos
	msg = _("payments app is not installed. Please install it from {0}").format(gitlab_link)

	if "payments" not in frappe.get_installed_apps():
		frappe.throw(msg, title=_("Missing Payments App"), exc=frappe.AppNotInstalledError)

	try:
		yield
	except ImportError:
		frappe.throw(msg, title=_("Missing Payments App"), exc=frappe.AppNotInstalledError)


@contextmanager
def webshop_app_import_guard():
	# @dokos: import guard for the dokos webshop fork (used by payment_request.py and
	# the subscription portal page). Origin: dokos!601 / 20ae5ad9f4. Upstream ERPNext
	# has no webshop guard, so an upstream message-cleanup port deletes this whole block.
	gitlab_link = '<a href="https://gitlab.com/dokos/webshop/">Gitlab</a>'  # @dokos
	msg = _("Webshop app is not installed. Please install it from {0}").format(gitlab_link)

	if "webshop" not in frappe.get_installed_apps():
		frappe.throw(msg, title=_("Missing Webshop App"), exc=frappe.AppNotInstalledError)

	try:
		yield
	except ImportError:
		frappe.throw(msg, title=_("Missing Webshop App"), exc=frappe.AppNotInstalledError)
