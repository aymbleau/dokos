# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — item pricing dashboard.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.dokos_specificities._helpers import _ensure, _ensure_item, _ensure_item_price
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosItemPricingDashboard(ERPNextTestSuite):
	"""@dokos: get_item_prices is the shared, permission-checked backend for both the
	upstream item-prices view (Item only, with a ``limit``) and the Dokos pricing dashboard,
	which reuses it across Item, Customer and Supplier forms (no limit). It routes the query
	by ``doctype``/``docname`` (Supplier -> buying prices for that supplier, Customer ->
	selling prices for that customer, otherwise the item_code) and *runs* the query.

	The opening-stock PR (#54570) merge ('fix: so many conflicts') mangled the function:
	it dropped the @dokos doctype/docname routing block AND the query execution, leaving a
	body that referenced an undefined ``prices`` -> ``NameError`` on every call (mode A: the
	whole pricing tab/dashboard dead), and -- had it run -- no party routing (mode B)."""

	# fixtures are built inside each test (idempotent): records created in setUpClass are not
	# committed, so ERPNextTestSuite's per-test rollback would hide them from later tests.
	customer = "_Test Customer"
	supplier = "_Test Supplier"

	def _make_prices(self):
		item = _ensure_item("_Test Dokos Pricing Item")
		selling_pl = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Selling PL"}, {"selling": 1, "currency": "INR"}
		)
		buying_pl = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Buying PL"}, {"buying": 1, "currency": "INR"}
		)
		selling_price = _ensure_item_price(item, selling_pl, 100, customer=self.customer)
		buying_price = _ensure_item_price(item, buying_pl, 80, supplier=self.supplier)
		return item, selling_price, buying_price

	def test_get_item_prices_runs_and_returns_prices(self):
		# mode A: the function must build *and run* the query (no undefined `prices` NameError).
		from erpnext.stock.doctype.item.item import get_item_prices

		item, selling_price, buying_price = self._make_prices()
		result = get_item_prices(item_code=item)
		self.assertIsInstance(result, dict)
		self.assertIsInstance(result["prices"], list)
		names = {p["name"] for p in result["prices"]}
		self.assertIn(selling_price, names)
		self.assertIn(buying_price, names)

	def test_get_item_prices_routes_by_party(self):
		# mode B: the @dokos routing must filter by the owning Customer/Supplier so the shared
		# dashboard shows only the relevant side; dropping it leaks the other party's prices.
		from erpnext.stock.doctype.item.item import get_item_prices

		_, selling_price, buying_price = self._make_prices()
		supplier_names = {
			p["name"] for p in get_item_prices(doctype="Supplier", docname=self.supplier)["prices"]
		}
		self.assertIn(buying_price, supplier_names)
		self.assertNotIn(selling_price, supplier_names)

		customer_names = {
			p["name"] for p in get_item_prices(doctype="Customer", docname=self.customer)["prices"]
		}
		self.assertIn(selling_price, customer_names)
		self.assertNotIn(buying_price, customer_names)

	def test_get_item_prices_honours_limit_and_has_more(self):
		# the upstream item-prices view passes limit=…; the dashboard passes none. Both paths
		# were destroyed by the merge, so guard the limit/has_more contract too.
		from erpnext.stock.doctype.item.item import get_item_prices

		item, _, _ = self._make_prices()
		limited = get_item_prices(item_code=item, limit=1)
		self.assertEqual(len(limited["prices"]), 1)
		self.assertTrue(limited["has_more"])

		unlimited = get_item_prices(item_code=item)
		self.assertFalse(unlimited["has_more"])


class TestDokosProductPriceImports(ERPNextTestSuite):
	"""erpnext.utilities.product.get_price() is a @dokos customization: it builds the Item
	Price filters dict with query-builder keys -- IfNull(IP.valid_from/valid_upto/...) over
	DocType("Item Price") plus nowdate() -- to get open-ended valid_from/valid_upto and
	company/customer-aware price selection.

	The case-insensitive (Lower) Postgres fix had bundled `Lower` onto the same
	`from frappe.query_builder.functions import IfNull` line. Reverting that fix
	(ft-pr-56393) over-reverted the whole import block and dropped IfNull / DocType /
	nowdate too -- names the surviving @dokos get_price code still references -> NameError
	the moment a price is looked up. (Same class of breakage as the on-develop
	"restore validate_email_address import dropped by Postgres fix".)
	"""

	def test_get_price_query_builder_names_are_imported(self):
		import erpnext.utilities.product as product_module

		for name in ("IfNull", "DocType", "nowdate"):
			self.assertTrue(
				hasattr(product_module, name),
				f"erpnext.utilities.product no longer imports `{name}` -- @dokos get_price() "
				f"filters reference it and will raise NameError at runtime",
			)

	def test_get_price_filters_build_without_nameerror(self):
		# Exercise the exact @dokos filter-key construction get_price() performs up front,
		# using the module's own bindings; a dropped import surfaces as NameError here.
		from erpnext.utilities.product import DocType, IfNull, nowdate

		IP = DocType("Item Price")
		filters = {
			IfNull(IP.valid_from, "2000-01-01"): ("<=", nowdate()),
			IfNull(IP.valid_upto, "2999-12-31"): (">=", nowdate()),
		}
		self.assertEqual(len(filters), 2)
