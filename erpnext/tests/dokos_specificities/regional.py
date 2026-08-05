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
