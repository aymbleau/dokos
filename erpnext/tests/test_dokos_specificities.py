# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Regression guard for Dokos-specific (``@dokos`` / ``@lne``) customizations in erpnext.

This module asserts the *behaviour* of fork customizations directly, so a future
upstream port or refactor cannot drop them again without a red test.

Coverage catalog — every identified specificity and where it is guarded.
"HERE" = a test in this module; otherwise the existing test file that exercises it,
or "inline // @dokos in <path>" for JS/Vue/HTML behaviour that has no Python test.

Tax model (erpnext/controllers/taxes_and_totals.py)
- item_tax_rate parsed as list[dict] {account, rate}, matched by "account" field
  (NOT ERPNext's {account_head: rate} dict key lookup) in `_get_tax_rate`     -> HERE (TestDokosTaxModel)
- inclusive tax computed on unrounded net amount to avoid double rounding
  (frappe PR#52512 backport, built on the list[dict] tax map)                 -> HERE (TestDokosTaxModel)
- JS mirror of the list[dict] tax map handling in
  public/js/controllers/taxes_and_totals.js                                   -> inline // @dokos in erpnext/public/js/controllers/taxes_and_totals.js
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals


class TestDokosTaxModel(FrappeTestCase):
	"""@dokos: in Dokos, ``item_tax_rate`` is a JSON ``list[dict]`` (``{account, rate, ...}``),
	not ERPNext's ``{account_head: rate}`` dict. The tax engine matches by the ``"account"``
	field, and inclusive taxes are computed on the unrounded net amount (frappe PR#52512)."""

	def _calc(self, discount_applied=False):
		# Bypass __init__ (which hits the DB via calculate()); we only exercise pure helpers.
		inst = calculate_taxes_and_totals.__new__(calculate_taxes_and_totals)
		inst.doc = frappe._dict(precision=lambda *a, **k: 9)
		inst.discount_amount_applied = discount_applied
		return inst

	def test_get_tax_rate_reads_dokos_list_dict_item_tax_map(self):
		"""@dokos: rate is matched by the "account" field of a list[dict] item_tax_map.

		A refactor that reverts to ERPNext's `account_head in item_tax_map` dict lookup
		would miss the match and fall back to `tax.rate` (here a deliberately wrong 99)."""
		inst = self._calc()
		tax = frappe._dict(account_head="VAT - X", rate=99.0)  # fallback differs from the map
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		self.assertEqual(inst._get_tax_rate(tax, item_tax_map), 20.0)

	def test_inclusive_tax_uses_unrounded_net_amount(self):
		"""@dokos: inclusive ("included_in_print_rate") tax is computed on the unrounded net.

		PR#52512 stores `_unrounded_net_amount`; dropping its use double-rounds and yields
		0.20 * 100.0 = 20.0 instead of 0.20 * 99.995 = 19.999."""
		inst = self._calc()
		tax = frappe._dict(
			charge_type="On Net Total",
			account_head="VAT - X",
			included_in_print_rate=1,
			dont_recompute_tax=1,
			rate=20.0,
		)
		item = frappe._dict(net_amount=100.0, _unrounded_net_amount=99.995)
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		net, tax_amount = inst.get_current_tax_and_net_amount(item, tax, item_tax_map)

		self.assertEqual(net, 100.0)
		self.assertAlmostEqual(tax_amount, 19.999, places=6)

	def test_exclusive_tax_uses_rounded_net_amount(self):
		"""@dokos: the unrounded-net path must apply *only* to inclusive taxes.

		For an exclusive tax the rounded `net_amount` is used (0.20 * 100.0 = 20.0)."""
		inst = self._calc()
		tax = frappe._dict(
			charge_type="On Net Total",
			account_head="VAT - X",
			included_in_print_rate=0,
			dont_recompute_tax=1,
			rate=20.0,
		)
		item = frappe._dict(net_amount=100.0, _unrounded_net_amount=99.995)
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		net, tax_amount = inst.get_current_tax_and_net_amount(item, tax, item_tax_map)

		self.assertEqual(tax_amount, 20.0)
