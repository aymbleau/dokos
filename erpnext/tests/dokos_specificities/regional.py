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

	def test_fec_opening_entries_come_from_the_shared_service(self):
		"""@dokos: the FEC à-nouveau block must stay derived from the ledger.

		Two earlier mechanisms failed here and both would pass a "the feature exists" check:
		v5 posted real carry-forward GL entries, which doubled the balance sheet in the
		General Ledger report and never reached the FEC because it filters
		``voucher_type = 'Period Closing Voucher'``; the first fix read the previous Period
		Closing Voucher's Account Closing Balance, which has no party field and produced
		nothing at all for a company that never closes a period.

		An upstream re-import of the report, or a well-meaning "restore the closing-balance
		lookup" port, would silently reinstate either. Assert the wiring, not the output."""
		import inspect

		from erpnext.regional.report.fichier_des_ecritures_comptables import (
			fichier_des_ecritures_comptables as fec,
		)

		source = inspect.getsource(fec.get_opening_entries_for_fec)
		self.assertIn(
			"get_opening_block",
			source,
			"@dokos: the FEC opening rows no longer come from "
			"erpnext.regional.france.opening_balances.get_opening_block.",
		)
		self.assertNotIn(
			"Account Closing Balance",
			source,
			"@dokos: the FEC opening rows are reading Account Closing Balance again — it has "
			"no party field, so CompAuxNum is empty on 40x/41x, and it yields nothing without "
			"a Period Closing Voucher.",
		)

		block_source = inspect.getsource(
			frappe.get_module("erpnext.regional.france.opening_balances")._aggregate_ledger
		)
		self.assertIn(
			"is_cancelled",
			block_source,
			"@dokos: the à-nouveau aggregation stopped excluding cancelled GL entries.",
		)
		self.assertIn(
			'is_opening == "Yes"',
			block_source,
			"@dokos: the à-nouveau aggregation stopped excluding the legacy carry-forward rows "
			"(Period Closing Voucher + is_opening='Yes'); they double the balance sheet.",
		)

	def test_period_closing_voucher_has_no_opening_journal_field(self):
		"""@dokos: Period Closing Voucher.accounting_journal_for_opening_entry stays removed.

		Its only reader was ``generate_carry_forward_entry``. The à-nouveau block must exist
		for a company that never closes a period, so the journal is pinned on Company
		(``fec_opening_journal``) instead. A doctype re-import that brings the field back
		would invite the carry-forward mechanism back with it.

		Asserted against the doctype JSON rather than the meta: a form-builder save or an
		upstream re-import lands in the source file, and a meta check only turns red after
		the next migrate — too late to catch it in review."""
		import json

		path = frappe.get_app_path(
			"erpnext", "accounts", "doctype", "period_closing_voucher", "period_closing_voucher.json"
		)
		with open(path) as f:
			doctype = json.load(f)

		fieldnames = {field["fieldname"] for field in doctype["fields"]}
		self.assertNotIn(
			"accounting_journal_for_opening_entry",
			fieldnames,
			"@dokos: accounting_journal_for_opening_entry is back on Period Closing Voucher — the "
			"à-nouveau journal belongs on Company.fec_opening_journal.",
		)
		self.assertNotIn("accounting_journal_for_opening_entry", doctype["field_order"])

	def test_france_closing_hook_does_not_post_carry_forward_entries(self):
		"""@dokos: closing a period must never post à-nouveau GL entries again."""
		import inspect

		from erpnext.regional.france import utils as france_utils

		self.assertFalse(
			hasattr(france_utils, "generate_carry_forward_entry"),
			"@dokos: generate_carry_forward_entry is back. It posts a second copy of every "
			"balance-sheet balance; the à-nouveaux are derived at export time instead.",
		)
		self.assertNotIn(
			"make_gl_entries",
			inspect.getsource(france_utils),
			"@dokos: the France closing hook is posting GL entries again.",
		)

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

	def test_pcv_validates_loss_closing_account_currency(self):
		"""@dokos: closing_account_head_loss gets the same company-currency check as closing_account_head.

		The FEC 120/129 routing (commit 6100f9107f) lets a loss-making period close onto a
		separate account (PCG compte 129) instead of compte 120. Both accounts land in the
		same closing GL entries, so both must be in the company currency — a loss account in
		a foreign currency would post an unconvertible closing entry.

		The upstream port of PR #57811 pasted ``before_submit`` over the tail of
		``check_closing_account_currency`` and ate this half of the check. It carried no
		``@dokos`` marker, so every marker-count scan stayed green. Behavioural assert: the
		currency check must fire on the loss account alone, with the main account valid."""
		from unittest.mock import patch

		from erpnext.accounts.doctype.period_closing_voucher import (
			period_closing_voucher as pcv_module,
		)

		doc = frappe._dict(
			company="_Test Dokos FEC Currency Co",
			closing_account_head="120 - Result",
			closing_account_head_loss="129 - Loss",
		)
		currencies = {"120 - Result": "EUR", "129 - Loss": "USD"}

		with patch.object(pcv_module, "get_account_currency", side_effect=currencies.get), patch.object(
			pcv_module.frappe, "get_cached_value", return_value="EUR"
		):
			with self.assertRaises(
				frappe.ValidationError,
				msg="@dokos: Period Closing Voucher no longer validates the currency of "
				"closing_account_head_loss — the FEC 120/129 routing can close a period onto a "
				"foreign-currency compte 129.",
			):
				pcv_module.PeriodClosingVoucher.check_closing_account_currency(doc)

			# and it must stay silent when both accounts are in the company currency
			currencies["129 - Loss"] = "EUR"
			pcv_module.PeriodClosingVoucher.check_closing_account_currency(doc)
