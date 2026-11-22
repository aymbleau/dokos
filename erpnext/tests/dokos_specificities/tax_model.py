# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — tax model (item_tax_rate list[dict]) + pricing-rule flag.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

from unittest.mock import patch

import frappe
from frappe.utils import flt

from erpnext.tests.dokos_specificities._helpers import (
	_ensure,
	_make_item_tax_template,
	_make_sales_taxes_template,
	_quotation_with_item_tax_rate,
	_setting,
)
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosTaxModel(ERPNextTestSuite):
	"""Dokos stores ``item_tax_rate`` as a JSON ``list[dict]`` ({account, rate,
	add_deduct_tax, description, ...}), NOT ERPNext's ``{account_head: rate}`` dict.
	NOT_APPLICABLE_TAX is stored as the *rate value*, not the dict key."""

	def test_party_account_preserves_tax_category_precedence(self):  # @dokos
		from erpnext.accounts.party import find_party_account

		for party_type in ("Customer", "Supplier"):
			for explicit, default, mappings, expected in (
				("Explicit", None, {"Explicit": "Explicit Account"}, "Explicit Account"),
				(
					"Explicit",
					"Default",
					{"Explicit": "Explicit Account", "Default": "Default Account"},
					"Default Account",
				),
				("Explicit", "Default", {"Explicit": "Explicit Account"}, "Party Account"),
				(None, None, {}, "Party Account"),
			):
				with (  # @dokos
					self.subTest(party_type=party_type, explicit=explicit, default=default),
					patch("erpnext.accounts.party.frappe.get_cached_value", return_value=default),
					patch(
						"erpnext.accounts.party.get_party_account_from_tax_category",
						side_effect=lambda _type, _company, category: mappings.get(category),
					),
					patch(
						"erpnext.accounts.party.get_party_account_from_settings", return_value="Party Account"
					),
					patch("erpnext.accounts.party.get_party_gle_currency", return_value=None),
				):
					self.assertEqual(find_party_account(party_type, "Party", "Company", explicit), expected)

	def test_fork_item_tax_template_tests_remain_defined(self):
		"""@dokos: ports must retain the fork's side and tax-category regression tests."""
		from erpnext.accounts.doctype.item_tax_template.test_item_tax_template import TestItemTaxTemplate

		for name in (
			"test_sales_transaction_skips_purchase_template",
			"test_purchase_transaction_skips_sales_template",
			"test_validation_lists_only_templates_of_the_transaction_side",
			"test_template_without_side_applies_everywhere",
			"test_unknown_transaction_type_keeps_every_template",
			"test_template_of_another_category_is_replaced",
			"test_template_of_the_same_category_is_kept",
			"test_no_template_when_the_category_has_no_row",
			"test_blank_category_row_matches_a_transaction_without_category",
			"test_tax_info_updates_lines_on_category_change",
		):
			self.assertTrue(callable(getattr(TestItemTaxTemplate, name, None)), name)

	def test_get_item_tax_map_returns_list_of_dicts(self):
		from erpnext.stock.get_item_details import get_item_tax_map

		template = _make_item_tax_template("_Test Dokos ITT", {"_Test Account VAT - _TC": 10})
		tax_map = get_item_tax_map(
			doc={"doctype": "Sales Invoice", "company": "_Test Company"},
			tax_template=template,
			as_json=True,
		)
		parsed = frappe.parse_json(tax_map)
		# @dokos: list[dict] with an "account" key, not a {account_head: rate} dict
		self.assertIsInstance(parsed, list)
		self.assertTrue(parsed)
		self.assertIn("account", parsed[0])
		self.assertEqual(parsed[0]["account"], "_Test Account VAT - _TC")

	def test_get_default_taxes_and_charges_prefers_tax_category(self):
		"""@dokos: get_default_taxes_and_charges accepts a tax_category and prefers a
		template matching it over the is_default one."""
		from erpnext.accounts.services.taxes import get_default_taxes_and_charges

		category = _ensure("Tax Category", {"title": "_Test Dokos Category"})
		default_tpl = _make_sales_taxes_template("_Test Dokos Default Taxes", is_default=1)
		cat_tpl = _make_sales_taxes_template("_Test Dokos Category Taxes", tax_category=category)

		res = get_default_taxes_and_charges(
			"Sales Taxes and Charges Template", company="_Test Company", tax_category=category
		)
		self.assertEqual(res["taxes_and_charges"], cat_tpl)

		# without a tax category it falls back to the is_default template
		res_default = get_default_taxes_and_charges(
			"Sales Taxes and Charges Template", company="_Test Company"
		)
		self.assertEqual(res_default["taxes_and_charges"], default_tpl)

	def test_append_taxes_from_item_tax_template_consumes_dokos_list(self):
		"""@dokos: TaxService must iterate item_tax_rate as a list[dict] of tax rows.
		The refactor assumed ERPNext's dict and raised 'list' object has no attribute
		'items' on every transaction with item-level taxes."""
		from erpnext.accounts.services.taxes import TaxService

		vat = "_Test Account VAT - _TC"
		with _setting("add_taxes_from_item_tax_template", 1):
			quotation = _quotation_with_item_tax_rate(
				[{"account": vat, "rate": 10, "add_deduct_tax": "Add", "description": "VAT"}]
			)
			TaxService(quotation).append_taxes_from_item_tax_template()

		added = [t for t in quotation.get("taxes") if t.account_head == vat]
		self.assertTrue(added, "Dokos list[dict] item_tax_rate should add a tax row")
		self.assertEqual(added[0].charge_type, "On Net Total")

	def test_template_fallback_and_previous_row_tax_matching(self):
		"""@dokos: template fallback keeps fork tax rows and runs without template permissions."""
		from erpnext.accounts.services.taxes import TaxService
		from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

		vat = "_Test Account VAT - _TC"
		quotation = _quotation_with_item_tax_rate([])
		quotation.items[0].item_tax_template = "Test Template"
		quotation.items[0].item_tax_rate = None
		row = {"account": vat, "rate": 10, "description": "VAT"}
		with _setting("add_taxes_from_item_tax_template", 1):
			with patch("erpnext.accounts.services.taxes._get_item_tax_map", return_value=[row]) as lookup:
				TaxService(quotation).append_taxes_from_item_tax_template()
		lookup.assert_called_once()
		self.assertEqual(quotation.taxes[0].account_head, vat)
		calculator = calculate_taxes_and_totals.__new__(calculate_taxes_and_totals)
		tax = frappe._dict(charge_type="On Net Total")
		self.assertTrue(calculator._is_item_tax_map_for(tax, row))

	def test_add_taxes_from_tax_template_consumes_dokos_list(self):
		"""@dokos: add_taxes_from_tax_template (child-item update path) consumes the
		list[dict] format and checks NOT_APPLICABLE_TAX as the *rate value*."""
		from erpnext.accounts.services.taxes import add_taxes_from_tax_template

		vat = "_Test Account VAT - _TC"
		parent = frappe.get_doc(
			{"doctype": "Sales Order", "company": "_Test Company", "currency": "INR", "taxes": []}
		)
		child = frappe._dict(
			item_tax_rate=frappe.as_json(
				[
					{"account": vat, "rate": 18, "add_deduct_tax": "Add", "description": "VAT"},
					{"account": "_Test Account Service Tax - _TC", "rate": "N/A"},
				]
			)
		)
		with _setting("add_taxes_from_item_tax_template", 1):
			add_taxes_from_tax_template(child, parent, db_insert=False)

		account_heads = [t.account_head for t in parent.get("taxes")]
		self.assertIn(vat, account_heads)
		# @dokos: NOT_APPLICABLE_TAX ("N/A") rows are skipped, not booked at rate 0
		self.assertNotIn("_Test Account Service Tax - _TC", account_heads)

	def test_add_taxes_from_item_template_preserves_add_deduct_tax(self):
		"""@dokos: add_taxes_from_item_template must build the tax row from the list[dict]
		entry (account/add_deduct_tax/description/included_in_print_rate), not from upstream's
		`tax_head` dict key. A "Deduct" line must stay "Deduct" — relying on the child-doctype
		default would silently turn it into "Add" and flip its GL sign (FR VAT-on-payments)."""
		vat = "_Test Account VAT - _TC"
		pinv = frappe.new_doc("Purchase Invoice")
		pinv.company = "_Test Company"
		# Purchase Taxes and Charges carries add_deduct_tax (Sales does not).
		item_details = frappe._dict(
			item_tax_rate=frappe.as_json(
				[
					{
						"account": vat,
						"rate": 10,
						"add_deduct_tax": "Deduct",
						"description": "Reverse charge VAT",
						"included_in_print_rate": 1,
					}
				]
			)
		)
		with _setting("add_taxes_from_item_tax_template", 1):
			pinv.add_taxes_from_item_template(frappe._dict(), item_details)

		rows = [t for t in pinv.get("taxes") if t.account_head == vat]
		self.assertTrue(rows, "Dokos list[dict] item_tax_rate should add a tax row")
		row = rows[0]
		self.assertEqual(row.charge_type, "On Net Total")
		# @dokos: per-row values preserved, not reset to the child-doctype defaults
		self.assertEqual(row.add_deduct_tax, "Deduct")
		self.assertEqual(row.included_in_print_rate, 1)
		self.assertEqual(row.description, "Reverse charge VAT")  # @dokos

	def test_inclusive_tax_flag_set_on_doc_flags_and_settings(self):
		"""@dokos: set_print_templates_for_taxes must expose show_inclusive_tax_in_print
		on BOTH doc.flags and print_settings.

		Several print formats read it from doc.flags (accounts/print_format/pos_invoice,
		sales_invoice_standard, templates/print_formats/includes/{total,taxes_and_charges}.html)
		while taxes.html reads it from print_settings. Setting it only on ``settings`` (the
		regression) leaves inclusive taxes hidden on the POS Invoice format even when
		Accounts Settings > Show Inclusive Tax in Print is enabled."""
		from erpnext.controllers.print_settings import set_print_templates_for_taxes

		def fake_doc(is_inclusive):
			return frappe._dict(
				flags=frappe._dict(),
				print_templates=frappe._dict(),
				is_inclusive_tax=lambda: is_inclusive,
				should_show_taxes_as_table_in_print=lambda: 1,
			)

		doc, settings = fake_doc(1), frappe._dict()
		set_print_templates_for_taxes(doc, settings)
		self.assertEqual(doc.flags.show_inclusive_tax_in_print, 1)
		self.assertEqual(settings.show_inclusive_tax_in_print, 1)

		doc, settings = fake_doc(0), frappe._dict()
		set_print_templates_for_taxes(doc, settings)
		self.assertEqual(doc.flags.show_inclusive_tax_in_print, 0)
		self.assertEqual(settings.show_inclusive_tax_in_print, 0)

	def test_inclusive_tax_always_shown_in_print_for_french_companies(self):
		"""@dokos: the VAT amount is a mandatory mention on French invoices, so inclusive
		taxes are printed for a French company even when Accounts Settings > Show
		Inclusive Tax in Print is disabled."""
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = "_Test Company"
		invoice.append("taxes", {"charge_type": "On Net Total", "included_in_print_rate": 1})

		with patch("frappe.get_single_value", return_value=0):
			with patch("erpnext.get_region", return_value="France"):
				self.assertEqual(invoice.is_inclusive_tax(), 1)
			with patch("erpnext.get_region", return_value="Belgium"):
				self.assertEqual(invoice.is_inclusive_tax(), 0)


class TestDokosIgnorePricingRuleFlag(ERPNextTestSuite):
	"""@dokos: ``flags.ignore_pricing_rule`` (feat d9091b7dfd, "Additional flags to ignore
	pricing rules in transactions") is a runtime suppression path distinct from the
	``ignore_pricing_rule`` field. PR #56315 ("rewrite item rate calculation") rebuilt
	``calculate_item_rate`` from a standard-ERPNext base and dropped the
	``and not self.doc.flags.ignore_pricing_rule`` guard, so margins would be re-applied
	from pricing rules even when the flag asked to ignore them. Guard the *behaviour*:
	when the flag is set the pricing-rule margin loop must not run.
	"""

	def _make_calculator(self, *, flag):
		from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

		# Build the calculator without the heavy __init__ (DB / company lookups).
		calc = calculate_taxes_and_totals.__new__(calculate_taxes_and_totals)
		calc.doc = frappe._dict(
			ignore_pricing_rule=0,
			flags=frappe._dict(ignore_pricing_rule=flag),
		)
		item = frappe._dict(
			price_list_rate=100.0,
			pricing_rules='["_Test Pricing Rule"]',
			margin_type=None,
			margin_rate_or_amount=0.0,
			rate=0.0,
			discount_percentage=0.0,
			discount_amount=0.0,
			precision=lambda _f: 2,
		)
		return calc, item

	def _run(self, *, flag):
		# PR #62347 (MR !13932) -Xtheirs dropped the flag again while reshaping the check
		# around get_applied_pricing_rules: assert the margin is not applied, not how the
		# rules are read, so the guard survives the next reshape.
		import erpnext.controllers.taxes_and_totals as mod

		calc, item = self._make_calculator(flag=flag)
		with (
			patch.object(mod, "get_applied_pricing_rules", return_value=["_Test Pricing Rule"]),
			patch.object(mod.frappe, "get_cached_doc"),
			patch.object(mod, "apply_pricing_rule_margin") as apply_margin,
			patch.object(mod, "get_rate_with_margin", return_value=100.0),
		):
			calc.calculate_item_rate(item)
		return apply_margin

	def test_flag_suppresses_pricing_rule_margin_loop(self):
		# flag set -> treated as having no applicable pricing rules
		self._run(flag=True).assert_not_called()

	def test_no_flag_runs_pricing_rule_margin_loop(self):
		# Discriminator: with the flag clear the loop *does* run (proves the assertion above
		# is not vacuously true and the guard is the thing being tested).
		self._run(flag=False).assert_called_once()


class TestDokosTaxServiceTaxCategory(ERPNextTestSuite):
	"""@dokos: set_taxes resolves the taxes template from the document's Tax Category before
	falling back to the company default, and falls back to the items' own tax templates when
	there is no master at all.

	Regression: the extraction into ``accounts/services/taxes.py`` kept only the ``is_default``
	lookup, dropping five ``@dokos`` markers at once — the Tax-Category branch, the
	``apply_shipping_rule()`` call and the ``append_taxes_from_item_tax_template()`` fallback
	(whose helper survived, uncalled, as dead code).
	"""

	def test_set_taxes_prefers_the_tax_category_template(self):
		"""A document carrying a Tax Category must pick that category's taxes template, not the
		company default. TaxService is driven directly here: going through set_missing_values
		would re-resolve tax_category from the party and mask what we're guarding."""
		from erpnext.accounts.services.taxes import TaxService

		category = _ensure("Tax Category", {"title": "_Test Dokos Tax Category"})

		default_template = _make_sales_taxes_template("_Test Dokos Default Taxes", is_default=1)
		category_template = _make_sales_taxes_template(
			"_Test Dokos Category Taxes", is_default=0, tax_category=category
		)
		self.assertNotEqual(default_template, category_template)

		quotation = frappe.new_doc("Quotation")
		quotation.company = "_Test Company"
		quotation.party_name = "_Test Customer"
		quotation.transaction_date = frappe.utils.nowdate()
		quotation.tax_category = category
		quotation.append("items", {"item_code": "_Test Item", "qty": 1, "rate": 100})

		TaxService(quotation).set_taxes()

		self.assertEqual(quotation.taxes_and_charges, category_template)

	def test_set_taxes_falls_back_to_the_company_default(self):
		"""With no tax category, the company default still wins — the fix must not regress it."""
		from erpnext.accounts.services.taxes import TaxService

		default_template = _make_sales_taxes_template("_Test Dokos Default Taxes", is_default=1)

		quotation = frappe.new_doc("Quotation")
		quotation.company = "_Test Company"
		quotation.party_name = "_Test Customer"
		quotation.transaction_date = frappe.utils.nowdate()
		quotation.append("items", {"item_code": "_Test Item", "qty": 1, "rate": 100})

		TaxService(quotation).set_taxes()

		self.assertEqual(quotation.taxes_and_charges, default_template)


class TestDokosPartySetTaxesDefaultTemplate(ERPNextTestSuite):
	"""@dokos: ``erpnext.accounts.party.set_taxes`` takes a ``doctype`` and, when no Tax Rule
	matches, falls back to that doctype's default taxes template for the Tax Category
	(``get_default_taxes_and_charges``). Upstream has neither the argument nor the fallback.

	Regression (PR #59358): the port renamed the tax_rule import on the line above and
	overwrote the fork's ``get_default_taxes_and_charges`` import while the call stayed, so
	every party change on a document without a matching Tax Rule raised ``NameError``.

	Regression (PR #59784): upstream put a "select" check on the whitelisted
	``get_default_taxes_and_charges`` and moved its own server-side callers to the unchecked
	``_get_default_taxes_and_charges``. The fork's fallback is not upstream code, so it stayed
	on the checked one and raised ``PermissionError`` for sessions without that permission.
	The new inner helper also lost the ``tax_category`` parameter its body reads.
	"""

	def test_set_taxes_falls_back_to_the_default_template_of_the_doctype(self):
		from erpnext.accounts.party import set_taxes

		with (
			patch("erpnext.accounts.doctype.tax_rule.tax_rule.get_tax_template", return_value=None),
			patch(
				"erpnext.accounts.services.taxes._get_default_taxes_and_charges",
				return_value={"taxes_and_charges": "_Test Dokos Default Taxes"},
			) as get_default,
		):
			template = set_taxes(
				"_Test Customer",
				"Customer",
				frappe.utils.nowdate(),
				"_Test Company",
				tax_category="_Test Dokos Tax Category",
				doctype="Sales Invoice",
			)

		self.assertEqual(template, "_Test Dokos Default Taxes")
		self.assertEqual(get_default.call_args.kwargs["master_doctype"], "Sales Taxes and Charges Template")
		self.assertEqual(get_default.call_args.kwargs["tax_category"], "_Test Dokos Tax Category")

	def test_set_taxes_fallback_skips_the_template_permission_check(self):
		from erpnext.accounts.party import set_taxes
		from erpnext.tests.permission_test_utils import as_user, make_fenced_user

		default_template = _make_sales_taxes_template("_Test Dokos Default Taxes", is_default=1)
		roleless = make_fenced_user("dokos-taxes-roleless@example.com", [])

		with (
			patch("erpnext.accounts.doctype.tax_rule.tax_rule.get_tax_template", return_value=None),
			as_user(roleless),
		):
			self.assertFalse(frappe.has_permission("Sales Taxes and Charges Template", "select"))
			template = set_taxes(
				"_Test Customer",
				"Customer",
				frappe.utils.nowdate(),
				"_Test Company",
				doctype="Sales Invoice",
			)

		self.assertEqual(template, default_template)

	def test_tax_templates_have_one_rule_per_role(self):
		"""The port appended an "Accounts User" select rule to a template where the fork
		already grants that role read + select; a second rule for the same role and level
		makes the DocType unsaveable ("Only one rule allowed with the same Role...")."""
		for doctype in ("sales_taxes_and_charges_template", "purchase_taxes_and_charges_template"):
			# the shipped JSON, not the meta: a site's Custom DocPerm rows replace these
			path = frappe.get_app_path("erpnext", "accounts", "doctype", doctype, f"{doctype}.json")
			rules = [
				(perm["role"], perm.get("permlevel", 0), perm.get("if_owner", 0))
				for perm in frappe.get_file_json(path)["permissions"]
			]
			self.assertEqual(len(rules), len(set(rules)), doctype)


class TestDokosActualTaxAllocation(ERPNextTestSuite):
	"""@dokos: an "Actual" tax is spread only over the items whose ``item_tax_rate`` carries its
	account; a row no item carries keeps ERPNext's spread over every item.

	Web shop imports (WooCommerce) send one "Actual" row per VAT rate. Spread over every item,
	each VAT amount showed on the lines of the other rate in the itemised tax breakup
	(reported on a customer site). ERPNext ports of ``calculate_taxes`` / ``get_current_tax_and_net_amount``
	drop the allocation and the "last eligible item" rounding target. Port ft-pr-59670
	(upstream #59670) replaced the call with its own ``set_actual_tax_distribution``, which
	splits over every applicable item: ``set_actual_tax_allocation`` must still run first and
	the distribution must follow it.
	"""

	def _make_calculator(self):
		from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

		calc = calculate_taxes_and_totals.__new__(calculate_taxes_and_totals)
		calc.doc = frappe._dict(net_total=400.0)
		vat_10 = frappe._dict(
			idx=1, charge_type="Actual", account_head="VAT 10", tax_amount=10.0, precision=lambda _f: 2
		)
		shipping = frappe._dict(
			idx=2, charge_type="Actual", account_head="Shipping", tax_amount=8.0, precision=lambda _f: 2
		)
		calc.doc.taxes = [vat_10, shipping]
		calc.doc.get = lambda key, default=None: calc.doc[key] if key in calc.doc else default
		calc._items = [
			frappe._dict(net_amount=100.0, item_tax_rate='[{"account": "VAT 10", "rate": 10}]'),
			frappe._dict(net_amount=300.0, item_tax_rate='[{"account": "VAT 20", "rate": 20}]'),
		]
		# same order as calculate_taxes
		calc.set_actual_tax_allocation()
		with patch.object(type(calc), "_get_tax_rate", return_value=0.0):
			calc.set_actual_tax_distribution()
		return calc, vat_10, shipping

	def _amounts(self, calc, tax):
		with (
			patch.object(type(calc), "_get_tax_rate", return_value=0.0),
			patch.object(type(calc), "set_item_wise_tax"),
		):
			return [calc.get_current_tax_and_net_amount(item, tax, [])[1] for item in calc._items]

	def test_actual_vat_row_goes_only_to_items_carrying_its_account(self):
		calc, vat_10, _shipping = self._make_calculator()
		self.assertEqual(self._amounts(calc, vat_10), [10.0, 0.0])
		self.assertEqual(vat_10._actual_allocation_last_idx, 0)

	def test_actual_row_no_item_carries_keeps_spread_over_every_item(self):
		calc, _vat_10, shipping = self._make_calculator()
		self.assertEqual(self._amounts(calc, shipping), [2.0, 6.0])
		self.assertEqual(shipping._actual_allocation_last_idx, 1)

	def test_calculate_taxes_allocates_before_distributing(self):
		import inspect

		from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

		source = inspect.getsource(calculate_taxes_and_totals.calculate_taxes)
		self.assertIn(
			"self.set_actual_tax_allocation()",
			source,
			"@dokos: calculate_taxes must call set_actual_tax_allocation() (dropped by ft-pr-59670)",
		)
		self.assertLess(
			source.index("self.set_actual_tax_allocation()"),
			source.index("self.set_actual_tax_distribution()"),
			"@dokos: the distribution reads the allocation, it must run after it",
		)


class TestDokosInclusiveRoundingTaxGroups(ERPNextTestSuite):
	"""@dokos: PR #62420 (MR !14221) carries inclusive net rounding between items with the same
	taxes, keyed by ``tuple(sorted(item_tax_map.items()))``. Dokos ``item_tax_rate`` is a
	``list[dict]``, so that key raised ``AttributeError`` on every item with an item tax template
	once the document had an inclusive tax. ``_get_item_tax_group_key`` handles the list."""

	def _quotation(self, discount=0):
		from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

		item_tax_rate = [{"account": "_Test Account Service Tax - _TC", "rate": 21}]
		quotation = _quotation_with_item_tax_rate(item_tax_rate)
		quotation.append("items", {**quotation.items[0].as_dict(), "idx": 2})
		quotation.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": "_Test Account Service Tax - _TC",
				"description": "Tax 21%",
				"rate": 21,
				"included_in_print_rate": 1,
			},
		)
		quotation.apply_discount_on = "Grand Total"
		quotation.additional_discount_percentage = discount
		with _setting("round_row_wise_tax", 0):
			calculate_taxes_and_totals(quotation)
		return quotation

	def test_inclusive_rounding_groups_list_item_tax_rate(self):
		quotation = self._quotation()
		self.assertEqual(quotation.total, 200)
		self.assertEqual(flt(quotation.net_total + quotation.total_taxes_and_charges, 2), 200)

	def test_inclusive_discount_groups_list_item_tax_rate(self):
		quotation = self._quotation(discount=10)
		self.assertEqual(flt(quotation.net_total + quotation.total_taxes_and_charges, 2), 180)


class TestDokosSalesInvoiceTestModuleIntegrity(ERPNextTestSuite):
	"""@dokos: ``test_sales_invoice.py`` carries fork-owned print tests. Upstream ports that insert
	a test at the same anchor overwrite them: PR #62420 (MR !14221) did with -Xtheirs. Guarded by
	binding: a method is only on the class if it is actually defined."""

	def test_the_fork_owned_tests_stay_defined(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import TestSalesInvoice

		for name in ("test_print_renders_with_taxes", "test_print_shows_discount_percentage_in_label"):
			self.assertTrue(hasattr(TestSalesInvoice, name), f"TestSalesInvoice.{name} was dropped")
