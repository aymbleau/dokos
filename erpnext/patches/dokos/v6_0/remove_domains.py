# @dokos
"""Remove the ERPNext domains (dokos/dokos#603).

ERPNext no longer declares domains, like upstream. For each domain that was inactive on the site:
- delete the Property Setters the domain created to hide its fields or change their properties,
- switch off the settings that upstream uses to hide the same features.
Then lift the domain restrictions (doctypes, modules, pages, reports, roles, workspaces) and
delete the domains.

`removed_domains.json` is a frozen copy of the `restricted_fields` and `disabled_properties` of
the deleted `erpnext/domains/*.yaml` files.
"""

import json
from pathlib import Path

import frappe
from frappe.patches.dokos.v5_0.remove_orphan_domain_restrictions import lift_domain_restrictions

DOMAINS = ("Accounting", "Assets", "Buying", "Manufacturing", "Quality", "Stocks")

# Settings that upstream uses to hide the features of a domain: {domain: {settings: {field: value}}}
SETTINGS_OF_INACTIVE_DOMAINS = {
	"Stocks": {
		"Stock Settings": {
			"enable_serial_and_batch_no_for_item": 0,
			"show_barcode_field": 0,
			"auto_reserve_stock": 0,
			"auto_reserve_stock_for_sales_order_on_purchase": 0,
			"enable_stock_reservation": 0,
			"auto_indent": 0,
		},
	},
	"Accounting": {
		"Selling Settings": {"enable_discount_accounting": 0},
		"Accounts Settings": {"enable_accounting_dimensions": 0},
	},
}

SAVEPOINT = "remove_domains_setting"


def execute():
	existing = set(frappe.get_all("Domain", filters={"name": ("in", DOMAINS)}, pluck="name"))
	if not existing:
		return

	active = set(frappe.get_all("Has Domain", filters={"parent": "Domain Settings"}, pluck="domain"))
	inactive = sorted(existing - active)
	removed_domains = json.loads((Path(__file__).parent / "removed_domains.json").read_text())

	for domain in inactive:
		delete_domain_property_setters(removed_domains.get(domain, {}))
		switch_off_settings(SETTINGS_OF_INACTIVE_DOMAINS.get(domain, {}))

	lift_domain_restrictions(sorted(existing))

	frappe.db.delete("Has Domain", {"domain": ("in", DOMAINS)})
	for domain in existing:
		frappe.delete_doc("Domain", domain, force=True, ignore_permissions=True)

	frappe.clear_cache()


def delete_domain_property_setters(domain_data: dict) -> None:
	"""Delete the setters the domain made. A user's own setter (`is_system_generated` off) stays."""
	for doctype, fieldnames in (domain_data.get("restricted_fields") or {}).items():
		for fieldname in fieldnames:
			delete_property_setters(doctype, fieldname, "hidden")

	for args in domain_data.get("disabled_properties") or []:
		delete_property_setters(args["doctype"], args["fieldname"], args["property"])


def delete_property_setters(doctype: str, fieldname: str, property: str) -> None:
	for name in frappe.get_all(
		"Property Setter",
		filters={
			"doc_type": doctype,
			"field_name": fieldname,
			"property": property,
			"is_system_generated": 1,
		},
		pluck="name",
	):
		frappe.delete_doc("Property Setter", name, ignore_permissions=True)


def switch_off_settings(settings: dict) -> None:
	"""Save each change through its Settings doc: the upstream toggles only make their Property
	Setters when the value changes. A change the Settings refuse (for example serial / batch
	numbers already in use) is skipped."""
	for doctype, values in settings.items():
		if doctype == "Accounts Settings" and frappe.db.exists("Accounting Dimension"):
			continue

		for fieldname, value in values.items():
			if not frappe.get_meta(doctype).has_field(fieldname):
				continue

			doc = frappe.get_single(doctype)
			if doc.get(fieldname) == value:
				continue

			frappe.db.savepoint(SAVEPOINT)
			try:
				doc.set(fieldname, value)
				doc.flags.ignore_permissions = True
				doc.save()
			except frappe.ValidationError:
				frappe.db.rollback(save_point=SAVEPOINT)
				frappe.clear_last_message()
				print(f"Domains removal: kept {doctype}.{fieldname}, the change was refused.")
