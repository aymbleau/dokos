# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — sales mapping (quotation -> sales order).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosQuotationMapperFlagsArgs(ERPNextTestSuite):
	"""@dokos: the Quotation->Sales Order mapper must tolerate ``frappe.flags.args is None``.

	``erpnext/selling/doctype/quotation/mapper.py::_make_sales_order`` reads the
	JS-supplied ``selected_items`` out of ``frappe.flags.args``. The upstream refactor
	(Nabin Hait, 92deb4b7ea) wrote this as ``frappe.flags.get("args", {})`` — which only
	falls back to ``{}`` when the *key is absent*, not when it is present with value
	``None``. ``dict.get`` never substitutes the default for an explicit ``None``.

	In pure upstream ERPNext ``frappe.flags.args`` is only ever a ``_dict`` or absent, so
	this never surfaces. But the **dokos down-payment** feature (``is_down_payment_invoice``,
	``# @dokos`` at sales_order/mapper.py) makes ``frappe.flags.args = None`` a reachable
	state — its tests set then reset the flag to ``None``, and the runtime guard at
	``sales_order/mapper.py`` (``(frappe.flags.args or {}).get(...)  # @dokos``) exists
	precisely because dokos knows the flag can be ``None`` mid-request. Result: a quotation
	-> SO mapping after a down-payment flow crashed with
	``AttributeError: 'NoneType' object has no attribute 'get'``.

	The fix re-aligns the line with the ``frappe.flags.args or {}`` idiom used everywhere
	else in the fork. This test pins it: with ``frappe.flags.args`` forced to ``None`` (as
	the down-payment teardown leaves it), the mapper must still produce a Sales Order."""

	def test_make_sales_order_tolerates_none_flags_args(self):
		from erpnext.selling.doctype.quotation.mapper import make_sales_order
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation

		quotation = make_quotation()
		quotation.submit()

		previous = frappe.flags.get("args")
		frappe.flags.args = None  # the state the @dokos down-payment teardown leaves behind
		try:
			# Old (`frappe.flags.get("args", {})`) raises AttributeError here; the @dokos
			# `(frappe.flags.args or {})` guard returns the doc.
			so = make_sales_order(quotation.name)
		finally:
			frappe.flags.args = previous

		self.assertEqual(so.doctype, "Sales Order")
		self.assertEqual(so.items[0].prevdoc_docname, quotation.name)


class TestDokosQuotationRevisionPort(ERPNextTestSuite):
	"""@dokos: the upstream "revise quotations without cancelling" port (PR #59378, MR !12076)
	was written against upstream's Quotation and dropped three untagged fork behaviours:

	- ``Quotation.validate`` lost ``validate_recurring_items()`` (the dokos subscription engine:
	  a recurring item must list the quotation's ``recurrence_period``) — upstream's
	  ``validate_revision()`` was pasted over it;
	- the Sales Order "Get items from Quotation" picker lost its ``excluded_statuses`` filter
	  (expired quotations are hidden unless the Selling Settings option allows them), leaving
	  the ``@dokos`` list computed but unused;
	- the Quotation dashboard relabelled Auto Repeat "Subscription" — a dokos doctype of its
	  own — where every other dokos dashboard says "Repeat"."""

	def _recurrence_period(self, title, count):
		# billing_interval links to a UOM that fresh CI sites don't ship
		if not frappe.db.exists("UOM", "Month"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Month"}).insert(ignore_permissions=True)
		if not frappe.db.exists("Recurrence Period", title):
			frappe.get_doc(
				{
					"doctype": "Recurrence Period",
					"title": title,
					"billing_interval": "Month",
					"periodicity": "Month",
					"billing_interval_count": count,
				}
			).insert()
		return title

	def test_quotation_validates_recurring_items(self):
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation
		from erpnext.stock.doctype.item.test_item import make_item

		monthly = self._recurrence_period("_Test Dokos Quotation Monthly", 1)
		yearly = self._recurrence_period("_Test Dokos Quotation Yearly", 12)
		item = make_item(
			"_Test Dokos Recurring Quotation Item",
			{
				"is_stock_item": 0,
				"is_recurring_item": 1,
				"recurrence_periods": [{"recurrence_period": monthly}],
			},
		)

		quotation = make_quotation(item_code=item.name, do_not_save=1)
		quotation.recurrence_period = yearly
		self.assertRaisesRegex(frappe.ValidationError, "not compatible", quotation.insert)

		quotation.recurrence_period = monthly
		quotation.insert()

	def test_sales_order_quotation_picker_excludes_expired(self):
		from pathlib import Path

		source = Path(
			frappe.get_app_path("erpnext", "selling/doctype/sales_order/sales_order.js")
		).read_text()
		self.assertIn('excluded_statuses.push("Expired")', source)
		self.assertIn('status: ["not in", excluded_statuses]', source)

	def test_auto_repeat_dashboard_label_is_repeat(self):
		from pathlib import Path

		labels = {}
		for path in Path(frappe.get_app_path("erpnext")).glob("*/doctype/*/*_dashboard.py"):
			module = ".".join(
				path.relative_to(Path(frappe.get_app_path("erpnext")).parent).with_suffix("").parts
			)
			for group in frappe.get_module(module).get_data().get("transactions", []):
				if "Auto Repeat" in group.get("items", []):
					labels[path.stem] = group["label"]

		self.assertEqual(labels.get("quotation_dashboard"), frappe._("Repeat"))
		# "Subscription" is dokos' own doctype: Auto Repeat must never be grouped under it
		self.assertEqual({k: v for k, v in labels.items() if v == frappe._("Subscription")}, {})
