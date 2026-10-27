# @dokos
import frappe

from erpnext.patches.dokos.v6_0 import remove_domains
from erpnext.tests.utils import ERPNextTestSuite


class TestRemoveDomains(ERPNextTestSuite):
	"""Rebuild what an inactive Stocks domain left on a site, then run the patch."""

	def setUp(self):
		for domain in remove_domains.DOMAINS:
			if not frappe.db.exists("Domain", domain):
				frappe.get_doc({"doctype": "Domain", "domain": domain}).insert(ignore_permissions=True)

		# every domain active but Stocks
		frappe.db.delete("Has Domain", {"parent": "Domain Settings"})
		for idx, domain in enumerate(d for d in remove_domains.DOMAINS if d != "Stocks"):
			frappe.get_doc(
				{
					"doctype": "Has Domain",
					"parent": "Domain Settings",
					"parenttype": "Domain Settings",
					"parentfield": "active_domains",
					"domain": domain,
					"idx": idx + 1,
				}
			).db_insert()

		# what Domain.remove_domain did for Stocks
		frappe.make_property_setter(
			{"doctype": "Sales Order Item", "fieldname": "warehouse", "property": "hidden", "value": 1},
			validate_fields_for_doctype=False,
		)
		frappe.make_property_setter(
			{
				"doctype": "Sales Order Item",
				"fieldname": "conversion_factor",
				"property": "default",
				"value": 1,
			},
			validate_fields_for_doctype=False,
		)
		frappe.db.set_value("Role", "Stock User", {"restrict_to_domain": "Stocks", "disabled": 1})
		frappe.db.set_value("Module Def", "Stock", "restrict_to_domain", "Stocks")
		frappe.db.set_value("DocType", "Pick List", "restrict_to_domain", "Stocks")

		# a user's own setter on a restricted field stays
		frappe.make_property_setter(
			{"doctype": "Delivery Note", "fieldname": "set_warehouse", "property": "hidden", "value": 1},
			validate_fields_for_doctype=False,
			is_system_generated=False,
		)

		frappe.db.set_single_value("Stock Settings", "show_barcode_field", 1)

		self.system_manager = "domains-removal-sm@example.com"
		if not frappe.db.exists("User", self.system_manager):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": self.system_manager,
					"first_name": "Domains",
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
			user.add_roles("System Manager")
		frappe.get_doc("User", self.system_manager).remove_roles("Stock User")

	def test_inactive_domain_is_lifted(self):
		remove_domains.execute()

		self.assertFalse(
			frappe.db.exists(
				"Property Setter",
				{"doc_type": "Sales Order Item", "field_name": "warehouse", "property": "hidden"},
			)
		)
		self.assertFalse(
			frappe.db.exists(
				"Property Setter",
				{"doc_type": "Sales Order Item", "field_name": "conversion_factor", "property": "default"},
			)
		)
		self.assertTrue(
			frappe.db.exists(
				"Property Setter",
				{"doc_type": "Delivery Note", "field_name": "set_warehouse", "property": "hidden"},
			)
		)

		self.assertEqual(
			frappe.db.get_value("Role", "Stock User", ["disabled", "restrict_to_domain"]), (0, None)
		)
		self.assertIn("Stock User", frappe.get_roles(self.system_manager))
		self.assertFalse(frappe.db.get_value("Module Def", "Stock", "restrict_to_domain"))
		self.assertFalse(frappe.db.get_value("DocType", "Pick List", "restrict_to_domain"))

		self.assertEqual(frappe.db.get_single_value("Stock Settings", "show_barcode_field"), 0)

		self.assertFalse(frappe.db.exists("Domain", {"name": ("in", remove_domains.DOMAINS)}))
		self.assertFalse(frappe.db.exists("Has Domain", {"domain": ("in", remove_domains.DOMAINS)}))

	def test_active_domain_keeps_its_settings(self):
		frappe.get_doc(
			{
				"doctype": "Has Domain",
				"parent": "Domain Settings",
				"parenttype": "Domain Settings",
				"parentfield": "active_domains",
				"domain": "Stocks",
				"idx": 10,
			}
		).db_insert()

		remove_domains.execute()

		self.assertEqual(frappe.db.get_single_value("Stock Settings", "show_barcode_field"), 1)
		# restrictions are lifted for every removed domain, active or not
		self.assertFalse(frappe.db.get_value("Module Def", "Stock", "restrict_to_domain"))
