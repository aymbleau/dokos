# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Shipping Rule.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import ast
import inspect

import frappe
from frappe.model.document import Document

from erpnext.tests.utils import ERPNextTestSuite

# Fieldtypes that carry no value and therefore get no entry in the auto-generated
# types block.
LAYOUT_FIELDTYPES = {
	"Section Break",
	"Column Break",
	"Tab Break",
	"Fold",
	"Heading",
	"HTML",
	"Button",
	"Image",
}


class TestDokosShippingRule(ERPNextTestSuite):
	"""@dokos: the Shipping Rule controller & DocType carry a large fork surface.

	The dokos Shipping Rule is a near-rewrite of the upstream one: it adds the
	``Custom Formula`` / ``Hook`` calculation modes, the e-commerce fields
	(``show_on_website``, ``description``, ``pickup_locations``), the ``shipping_taxes``
	table, and ``get_ecommerce_shipping_rules()`` — all consumed by the webshop app.

	Porting upstream PR #57355 ("Cost Center optional") re-imported upstream's
	*auto-generated types* hunk. Upstream's hunk starts **inside** the class body, so on the
	dokos file — whose class header sits at a different offset — the paste landed over
	``class ShippingRule(Document):`` itself: the module became an ``IndentationError`` (every
	importer of ``erpnext.accounts.doctype.shipping_rule.shipping_rule`` died), and every
	dokos field disappeared from the annotations. The same port's DocType re-export dropped the
	``pickup_locations`` field definition, silently disabling the webshop pick-up-point flow
	(``webshop/shopping_cart/cart.py`` → ``available_pickup_locations``) since
	``validate_pickup_location()`` simply returns early on a falsy attribute.

	Finally, the port made ``cost_center`` optional (correct) without the company-default
	fallback its own description promised — leaving the shipping tax row with an empty cost
	center on an income account."""

	def test_module_imports_and_class_is_intact(self):
		"""The clobbered file raised IndentationError at import — this is the tripwire."""
		from erpnext.accounts.doctype.shipping_rule import shipping_rule

		self.assertTrue(issubclass(shipping_rule.ShippingRule, Document))
		for method in (
			"apply",
			"get_shipping_amount",
			"_evaluate_custom_formula",  # @dokos
			"_evaluate_from_hook",  # @dokos
			"evaluate_shipping_rule",  # @dokos
			"validate_pickup_location",  # @dokos
			"add_tax_on_shipping",  # @dokos
			"get_cost_center",  # @dokos
		):
			self.assertTrue(
				callable(getattr(shipping_rule.ShippingRule, method, None)),
				f"ShippingRule.{method} is gone",
			)
		self.assertTrue(callable(shipping_rule.get_ecommerce_shipping_rules))  # @dokos

	def test_annotations_cover_every_doctype_field(self):
		"""Every Shipping Rule field must appear in the auto-generated types block.

		Re-importing upstream's block dropped custom_formula / description /
		show_on_website / shipping_taxes / pickup_locations and narrowed
		``calculate_based_on`` back to the three upstream modes.
		"""
		from erpnext.accounts.doctype.shipping_rule.shipping_rule import ShippingRule

		tree = ast.parse(inspect.getsource(inspect.getmodule(ShippingRule)))
		class_node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ShippingRule")
		type_checking = next(
			node
			for node in class_node.body
			if isinstance(node, ast.If)
			and isinstance(node.test, ast.Name)
			and node.test.id == "TYPE_CHECKING"
		)
		annotated = {
			node.target.id
			for node in type_checking.body
			if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
		}

		expected = {
			df["fieldname"]
			for df in self._doctype_fields().values()
			if df["fieldtype"] not in LAYOUT_FIELDTYPES
		}
		self.assertFalse(
			expected - annotated,
			f"auto-generated types block is missing: {sorted(expected - annotated)}",
		)

		source = inspect.getsource(ShippingRule)
		self.assertIn("Custom Formula", source)  # @dokos calculation mode
		self.assertIn("Hook", source)  # @dokos calculation mode

	@staticmethod
	def _doctype_fields() -> dict[str, dict]:
		"""The *shipped* DocType definition, keyed by fieldname.

		Read from the JSON on disk, not from ``frappe.get_meta``: the site meta carries
		site-local Custom Fields (accounting dimensions) that are never part of the
		definition, and it would still report a field the re-export dropped until the next
		migrate — which is exactly the window this guard has to cover.
		"""
		definition = frappe.get_file_json(
			frappe.get_app_path("erpnext", "accounts", "doctype", "shipping_rule", "shipping_rule.json")
		)
		return {df["fieldname"]: df for df in definition["fields"]}

	def test_pickup_locations_field_survives(self):
		"""@dokos e-commerce field, consumed by webshop's checkout pick-up point selector."""
		fields = self._doctype_fields()

		field = fields.get("pickup_locations")
		self.assertIsNotNone(field, "Shipping Rule.pickup_locations was dropped")
		self.assertEqual(field["fieldtype"], "Table")
		self.assertEqual(field["options"], "Pick-up Location")

		# The other @dokos e-commerce/tax fields the same re-export can take with it.
		for fieldname, fieldtype in (
			("show_on_website", "Check"),
			("description", "Text Editor"),
			("shipping_taxes", "Table"),
			("custom_formula", "Code"),
		):
			df = fields.get(fieldname)
			self.assertIsNotNone(df, f"Shipping Rule.{fieldname} was dropped")
			self.assertEqual(df["fieldtype"], fieldtype)

		options = (fields["calculate_based_on"].get("options") or "").split("\n")
		self.assertIn("Custom Formula", options)
		self.assertIn("Hook", options)

	def _shipping_rule(self, **kwargs):
		rule = frappe.new_doc("Shipping Rule")
		rule.update(
			{
				"label": "_Test Dokos Shipping Guard",
				"shipping_rule_type": "Selling",
				"company": "_Test Company",
				"account": "_Test Account Shipping Charges - _TC",
				"calculate_based_on": "Fixed",
				"shipping_amount": 100,
			}
		)
		rule.update(kwargs)
		return rule

	def test_blank_cost_center_falls_back_to_company_default(self):
		"""cost_center is no longer ``reqd`` — the tax row must still get one."""
		company_cost_center = frappe.get_cached_value("Company", "_Test Company", "cost_center")
		self.assertTrue(company_cost_center, "_Test Company has no default cost center")

		rule = self._shipping_rule(cost_center=None)
		self.assertEqual(rule.get_cost_center(), company_cost_center)

		quotation = frappe.new_doc("Quotation")
		quotation.company = "_Test Company"
		rule.add_shipping_rule_to_tax_table(quotation, 100)

		self.assertEqual(len(quotation.taxes), 1)
		# Upstream leaves this None -> "Cost Center is required for Profit and Loss account".
		self.assertEqual(quotation.taxes[0].cost_center, company_cost_center)

	def test_explicit_cost_center_wins_over_company_default(self):
		rule = self._shipping_rule(cost_center="_Test Cost Center - _TC")
		self.assertEqual(rule.get_cost_center(), "_Test Cost Center - _TC")

		quotation = frappe.new_doc("Quotation")
		quotation.company = "_Test Company"
		rule.add_shipping_rule_to_tax_table(quotation, 100)

		self.assertEqual(quotation.taxes[0].cost_center, "_Test Cost Center - _TC")

	def test_rule_project_is_applied_to_the_tax_row(self):
		"""@dokos: the rule's Project existed but was never propagated to the tax row."""
		rule = self._shipping_rule(cost_center="_Test Cost Center - _TC", project="_Test Project Guard")

		quotation = frappe.new_doc("Quotation")
		quotation.company = "_Test Company"
		rule.add_shipping_rule_to_tax_table(quotation, 100)

		self.assertEqual(quotation.taxes[0].project, "_Test Project Guard")

	def test_blank_rule_project_does_not_wipe_the_row_project(self):
		"""A project entered by hand on the tax row survives a rule without one."""
		rule = self._shipping_rule(cost_center="_Test Cost Center - _TC", project=None)

		quotation = frappe.new_doc("Quotation")
		quotation.company = "_Test Company"
		row = quotation.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": rule.account,
				"cost_center": rule.cost_center,
				"project": "_Test Manual Project",
			},
		)
		rule.add_shipping_rule_to_tax_table(quotation, 100)

		self.assertEqual(row.project, "_Test Manual Project")

	def test_validate_keeps_dokos_rules(self):
		"""Porting PR #59142 replaced validate() with upstream's body, dropping the @dokos rules.

		Upstream validate() only knows Fixed / Net Total / Net Weight, so the re-import lost:
		clearing shipping_taxes off non-Selling rules, the mandatory custom_formula, and the
		skip of the from/to condition checks for Custom Formula rules.
		"""
		# Buying rules carry no shipping taxes (not implemented for purchasing documents).
		rule = self._shipping_rule(shipping_rule_type="Buying")
		rule.append("shipping_taxes", {"item_tax_template": "_Test Guard Template"})
		rule.validate()
		self.assertFalse(rule.shipping_taxes)

		# Custom Formula is mandatory in that mode.
		rule = self._shipping_rule(calculate_based_on="Custom Formula", custom_formula=None)
		self.assertRaises(frappe.MandatoryError, rule.validate)

		# ...and its leftover conditions are not validated as from/to bands.
		rule = self._shipping_rule(calculate_based_on="Custom Formula", custom_formula="shipping_amount = 10")
		rule.append("conditions", {"from_value": 100, "to_value": 10, "shipping_amount": 5})
		rule.validate()

	def test_net_total_rule_returns_its_band_amount(self):
		"""Porting PR #63799 pasted upstream's ``value = ...; by_value = True`` into the fork's
		get_shipping_amount, which never reads those names: every Net Total rule returned 0.
		"""
		rule = self._shipping_rule(calculate_based_on="Net Total", shipping_amount=0)
		rule.append("conditions", {"from_value": 0, "to_value": 100, "shipping_amount": 50})
		rule.append("conditions", {"from_value": 101, "to_value": 200, "shipping_amount": 75})

		doc = frappe._dict(
			base_net_total=150,
			apply_discount_on="Net Total",
			discount_amount=0,
			currency="INR",
			company_currency="INR",
			items=[],
		)
		self.assertEqual(rule.get_shipping_amount(doc), 75)
