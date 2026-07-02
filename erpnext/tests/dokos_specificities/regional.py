# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — regional / France (VAT on payments).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosFranceRegional(ERPNextTestSuite):
	"""France VAT-on-payments (TVA sur encaissements) regional behaviour."""

	def test_add_regional_taxes_is_regionally_overridable(self):
		"""@dokos: payment_entry.add_regional_taxes must keep @erpnext.allow_regional
		so the France VAT-on-payments override fires. Dropping the decorator silently
		disabled the France VAT GL (the suspense->control transfer at payment time)."""
		from erpnext.accounts.doctype.payment_entry import payment_entry

		# @erpnext.allow_regional wraps the function via functools.wraps -> __wrapped__
		self.assertTrue(
			hasattr(payment_entry.add_regional_taxes, "__wrapped__"),
			"add_regional_taxes lost its @erpnext.allow_regional decorator",
		)
		france_overrides = frappe.get_hooks("regional_overrides", {}).get("France", {})
		self.assertIn(
			"erpnext.accounts.doctype.payment_entry.payment_entry.add_regional_taxes",
			france_overrides,
		)

	def test_country_wise_tax_has_france_vat_on_payments(self):
		"""@dokos: the France VAT-on-payments templates (keyed by the
		'Plan Comptable Général' chart) must survive in country_wise_tax.json — an
		upstream merge once renamed the chart key and dropped them, breaking French
		company setup."""
		import json

		path = frappe.get_app_path("erpnext", "setup", "setup_wizard", "data", "country_wise_tax.json")
		with open(path) as f:
			data = json.load(f)

		pcg = data["France"]["chart_of_accounts"]["Plan Comptable Général"]
		sales_titles = [t["title"] for t in pcg.get("sales_tax_templates", [])]
		purchase_titles = [t["title"] for t in pcg.get("purchase_tax_templates", [])]
		self.assertIn("TVA collectée sur encaissements - 20%", sales_titles)
		self.assertIn("TVA déductible sur encaissements - 20%", purchase_titles)

	def test_company_keeps_pcg_discount_accounts(self):
		"""@dokos: Company must keep discount_allowed_account / discount_received_account.

		regional/france/setup.py::default_accounts_mapping maps them to PCG accounts
		709 / 609 and writes them via frappe.db.set_value("Company", ...). Upstream frappe
		PR#56748 (ignore_user_permissions) dropped the two field definitions from
		company.json; on dokos that would crash French company setup with Unknown column.
		This guard fails if either field is dropped again."""
		meta = frappe.get_meta("Company")
		for fieldname in ("discount_allowed_account", "discount_received_account"):
			self.assertTrue(
				meta.has_field(fieldname),
				f"@dokos: Company.{fieldname} was dropped — France PCG setup "
				"(regional/france/setup.py) sets it via frappe.db.set_value and will crash.",
			)
