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
