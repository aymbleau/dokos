# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — item pricing dashboard.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe
from frappe.utils import add_days, nowdate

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
	whole pricing tab/dashboard dead), and -- had it run -- no party routing (mode B).

	PR #58096 ('use EmbeddedList for item prices', MR !11396) reproduced it exactly: the
	upstream hunk re-terminates the query with ``.limit().run()``, and since the @dokos
	routing block sits where upstream's ``.where(item_code == ...)`` is, the whole block --
	party routing, item filter, ``Item Code is required`` guard and the opt-in ``limit``
	branch -- was replaced. The result was the same undefined ``prices``, and once that is
	'fixed' naively the query is left with *no* filter at all: every Item Price on the site,
	whatever the item or party. Hence the item-scoping test below.

	``price_lists``/``price_list_row_limit`` (added for gitlab#699, the pricing-dashboard
	freeze fix) are purely additive: they scope/cap the query per price list for the
	dashboard's paginated fetch, and are only reached when ``price_lists`` is passed. Every
	test above calls ``get_item_prices`` without them, so they double as a guard that the
	original ``item_code``/``limit`` behaviour stays untouched."""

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

	def test_get_item_prices_scopes_to_the_requested_item(self):
		# mode B: with the routing block gone the query keeps only the docstatus/validity
		# filters, so an unrelated item's prices come back too. A NameError-only guard misses
		# that half of the breakage as soon as the crash is patched without the filters.
		from erpnext.stock.doctype.item.item import get_item_prices

		item, _, _ = self._make_prices()
		other = _ensure_item("_Test Dokos Pricing Other Item")
		other_pl = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Selling PL"}, {"selling": 1, "currency": "INR"}
		)
		other_price = _ensure_item_price(other, other_pl, 42)

		names = {p["name"] for p in get_item_prices(item_code=item)["prices"]}
		self.assertNotIn(other_price, names, "get_item_prices must filter on the requested item_code")

		# and the item_code is mandatory on that branch -- no filterless full-table fetch.
		self.assertRaises(frappe.ValidationError, get_item_prices)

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

	def test_get_item_prices_scopes_to_requested_price_lists(self):
		# @dokos: the pricing dashboard scopes each page to only the price lists it currently
		# renders (price_lists=[...]) instead of pulling every price for the whole party.
		from erpnext.stock.doctype.item.item import get_item_prices

		item, selling_price, buying_price = self._make_prices()
		selling_pl = frappe.db.get_value("Item Price", selling_price, "price_list")

		result = get_item_prices(item_code=item, price_lists=[selling_pl])
		names = {p["name"] for p in result["prices"]}
		self.assertIn(selling_price, names)
		self.assertNotIn(buying_price, names, "price_lists must exclude prices from other price lists")
		self.assertEqual(result["has_more_by_price_list"], {selling_pl: False})

		# the dashboard JSON-stringifies array args on a plain frappe.call; parse_json must
		# transparently accept that string form too.
		stringified = get_item_prices(item_code=item, price_lists=frappe.as_json([selling_pl]))
		self.assertEqual({p["name"] for p in stringified["prices"]}, names)

	def test_get_item_prices_price_lists_empty_list_returns_no_prices(self):
		# an explicit empty selection must short-circuit, not fall through to "Item Code is
		# required" or return an unfiltered set.
		from erpnext.stock.doctype.item.item import get_item_prices

		item, _, _ = self._make_prices()
		result = get_item_prices(item_code=item, price_lists=[])
		self.assertEqual(result, {"prices": [], "has_more_by_price_list": {}})

	def test_get_item_prices_honours_price_list_row_limit_and_has_more_by_price_list(self):
		# per-price-list cap: the dashboard renders at most N rows per group and must know,
		# per price list, whether more rows exist beyond the cap.
		from erpnext.stock.doctype.item.item import get_item_prices

		item = _ensure_item("_Test Dokos Pricing Row Limit Item")
		price_list = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Row Limit PL"}, {"selling": 1, "currency": "INR"}
		)
		frappe.db.delete("Item Price", {"item_code": item, "price_list": price_list})
		self.addCleanup(frappe.db.rollback)
		for i in range(3):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item,
					"price_list": price_list,
					"price_list_rate": 10 + i,
					"valid_from": add_days(nowdate(), -i),
				}
			).insert(ignore_permissions=True)

		limited = get_item_prices(item_code=item, price_lists=[price_list], price_list_row_limit=1)
		self.assertEqual(len(limited["prices"]), 1)
		self.assertTrue(limited["has_more_by_price_list"][price_list])

		unlimited = get_item_prices(item_code=item, price_lists=[price_list])
		self.assertEqual(len(unlimited["prices"]), 3)
		self.assertFalse(unlimited["has_more_by_price_list"][price_list])

	def test_get_item_prices_exposes_the_physical_batch_number(self):
		# @dokos: upstream PR #59049 made Batch hash-named, so ``batch_no`` is an opaque ID.
		# The dashboard's dimension label renders ``batch_number`` (the physical batch_id);
		# without it every batch-specific price shows a random hash.
		from erpnext.stock.doctype.item.item import get_item_prices

		item = _ensure_item("_Test Dokos Pricing Batch Item")
		frappe.db.set_value("Item", item, "has_batch_no", 1)
		batch = frappe.get_doc(
			{"doctype": "Batch", "item": item, "batch_id": "_TEST-DOKOS-PRICE-BATCH"}
		).insert(ignore_permissions=True)
		price_list = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Selling PL"}, {"selling": 1, "currency": "INR"}
		)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": price_list,
				"price_list_rate": 10,
				"batch_no": batch.name,
			}
		).insert(ignore_permissions=True)

		for result in (
			get_item_prices(item_code=item),
			get_item_prices(item_code=item, limit=5),
			get_item_prices(item_code=item, price_lists=[price_list]),
		):
			rows = [p for p in result["prices"] if p.get("batch_no") == batch.name]
			self.assertTrue(rows)
			self.assertEqual(rows[0].get("batch_number"), "_TEST-DOKOS-PRICE-BATCH")


class TestDokosItemPriceSelectionPriority(ERPNextTestSuite):
	"""@dokos: ``get_item_price()`` orders candidate Item Prices by *specificity*:

	    customer/supplier > company > batch_no > uom > valid_from > name

	Upstream ERPNext puts ``valid_from`` first and the party last, so a customer- or
	supplier-specific price loses to a generic one that merely has a more recent
	``valid_from``. ``get_item_details.py`` is a heavily ported file, so a port that
	restores the upstream ``orderby`` chain would silently revert this (mode B: nothing
	crashes, the wrong price is simply billed).

	The second half of the specificity is in ``get_price_list_rate_for()``: it defaults
	``transaction_date`` to ``nowdate()`` so the ``valid_from``/``valid_upto`` window is
	always part of the WHERE clause. Upstream skips the validity filter entirely when no
	date is passed -- harmless while ``valid_from`` was the top sort key, but with the
	party promoted an *expired* party price would beat a currently valid generic one.

	These duplicate the ``# @dokos`` tests in
	``stock/doctype/item_price/test_item_price.py`` on purpose: that file is upstream's
	and gets re-ported wholesale, this one does not.
	"""

	price_list = "_Test Dokos Priority PL"
	customer = "_Test Customer"

	def _prices(self, rows):
		"""Rebuild the Item Price set of a dedicated item/price list, one dict per row."""
		item = _ensure_item("_Test Dokos Price Priority Item")
		price_list = _ensure(
			"Price List", {"price_list_name": self.price_list}, {"selling": 1, "currency": "INR"}
		)
		frappe.db.delete("Item Price", {"item_code": item, "price_list": price_list})
		for row in rows:
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item,
					"price_list": price_list,
					"uom": "_Test UOM",
					**row,
				}
			).insert(ignore_permissions=True)
		return item

	def _rate(self, item, **ctx):
		from erpnext.stock.get_item_details import get_price_list_rate_for

		return get_price_list_rate_for(
			{"price_list": self.price_list, "uom": "_Test UOM", "qty": 1, **ctx}, item
		)

	def test_party_price_outranks_newer_generic_price(self):
		# mode B: with upstream's ordering the generic price wins on its newer valid_from.
		item = self._prices(
			[
				{"price_list_rate": 50, "valid_from": add_days(nowdate(), -10)},
				{"price_list_rate": 10, "valid_from": add_days(nowdate(), -300), "customer": self.customer},
			]
		)
		self.addCleanup(frappe.db.rollback)

		self.assertEqual(
			self._rate(item, customer=self.customer, transaction_date=nowdate()),
			10,
			"the customer-specific price must outrank a generic price with a newer valid_from",
		)

	def test_valid_from_still_breaks_ties(self):
		# valid_from keeps its tiebreaker role between two equally specific prices.
		item = self._prices(
			[
				{"price_list_rate": 10, "valid_from": add_days(nowdate(), -300), "customer": self.customer},
				{"price_list_rate": 30, "valid_from": add_days(nowdate(), -10), "customer": self.customer},
			]
		)
		self.addCleanup(frappe.db.rollback)

		self.assertEqual(self._rate(item, customer=self.customer, transaction_date=nowdate()), 30)

	def test_validity_window_enforced_without_transaction_date(self):
		# get_price_list_rate_for must default transaction_date to today; without that
		# default the expired customer price wins on specificity alone.
		item = self._prices(
			[
				{"price_list_rate": 50, "valid_from": add_days(nowdate(), -300)},
				{
					"price_list_rate": 10,
					"valid_from": add_days(nowdate(), -300),
					"valid_upto": add_days(nowdate(), -30),
					"customer": self.customer,
				},
			]
		)
		self.addCleanup(frappe.db.rollback)

		self.assertEqual(
			self._rate(item, customer=self.customer),
			50,
			"an expired party price must not be returned when no transaction date is given",
		)

	def test_company_price_outranks_newer_shared_price(self):
		# mode B: criterion 2 (company) must beat a shared price with a newer valid_from.
		# Upstream PR #60158 (MR !13075) appended its own batch/valid_from/uom sort keys.
		item = self._prices(
			[
				{"price_list_rate": 50, "valid_from": add_days(nowdate(), -10)},
				{"price_list_rate": 20, "valid_from": add_days(nowdate(), -300), "company": "_Test Company"},
			]
		)
		self.addCleanup(frappe.db.rollback)

		self.assertEqual(
			self._rate(item, company="_Test Company", transaction_date=nowdate()),
			20,
			"the company-specific price must outrank a shared price with a newer valid_from",
		)

	def test_get_item_price_returns_additional_costs(self):
		# mode A: the @dokos additional_costs_* columns stay in the get_item_price() select.
		from erpnext.stock.get_item_details import get_item_price

		item = self._prices([{"price_list_rate": 10}])
		self.addCleanup(frappe.db.rollback)

		row = get_item_price(
			frappe._dict(price_list=self.price_list, uom="_Test UOM", transaction_date=nowdate()), item
		)[0]
		self.assertIn("additional_costs_percentage", row)
		self.assertIn("additional_costs_amount", row)

	def test_party_price_in_stock_uom_without_a_doctype(self):
		# PR #67430 reads the stock qty precision from ctx.doctype; subscription plans call
		# get_price_list_rate_for without one, and frappe.get_meta(None) raised
		item = self._prices(
			[
				{"price_list_rate": 100, "uom": "_Test UOM 1"},
				{"price_list_rate": 8, "customer": self.customer},
			]
		)
		self.addCleanup(frappe.db.rollback)

		rate = self._rate(
			item,
			uom="_Test UOM 1",
			stock_uom="_Test UOM",
			conversion_factor=10,
			customer=self.customer,
			transaction_date=nowdate(),
		)
		# the customer's stock UOM price, times the row's conversion factor
		self.assertEqual(rate, 80)


class TestDokosItemPriceCompany(ERPNextTestSuite):
	"""@dokos: Item Price has a ``company`` field (company-specific selling prices).

	Upstream PR #60158 (MR !13075) rewrote ``ItemPrice.check_duplicates`` and moved the party
	clean-up from ``before_save`` to ``validate``. The -Xtheirs port dropped both company
	specificities:
	- ``company`` is part of the duplicate key, so a company price next to a shared price
	  with the same item/price list/uom/dates is not a duplicate (mode B: the insert throws);
	- a buying price never keeps a company (mode A: the clean-up line was deleted).
	"""

	def _price(self, price_list):
		item = _ensure_item("_Test Dokos Price Company Item")
		frappe.db.delete("Item Price", {"item_code": item, "price_list": price_list})
		return item

	def _insert(self, item, price_list, **row):
		return frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": price_list,
				"uom": "_Test UOM",
				"price_list_rate": 10,
				**row,
			}
		).insert(ignore_permissions=True)

	def test_company_price_is_not_a_duplicate_of_shared_price(self):
		price_list = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Company PL"}, {"selling": 1, "currency": "INR"}
		)
		item = self._price(price_list)
		self.addCleanup(frappe.db.rollback)

		self._insert(item, price_list)
		# Must not raise ItemPriceDuplicateItem: the company makes the price distinct.
		self._insert(item, price_list, company="_Test Company", price_list_rate=20)

		from erpnext.stock.doctype.item_price.item_price import ItemPriceDuplicateItem

		self.assertRaises(ItemPriceDuplicateItem, self._insert, item, price_list, company="_Test Company")

	def test_buying_price_drops_company(self):
		price_list = _ensure(
			"Price List",
			{"price_list_name": "_Test Dokos Company Buying PL"},
			{"buying": 1, "selling": 0, "currency": "INR"},
		)
		item = self._price(price_list)
		self.addCleanup(frappe.db.rollback)

		doc = self._insert(item, price_list, company="_Test Company")
		self.assertFalse(doc.company, "a buying Item Price must not keep a company")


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


class TestDokosItemPricesStockItemsFilter(ERPNextTestSuite):
	"""@dokos: the Item Prices report has a "Stock Items Only" checkbox (item_prices.js) that
	upstream never had. Upstream PR #59463 (MR !12106, company-restricted masters in reports)
	anchored its restriction condition on the very lines of that filter and replaced them:
	the checkbox stayed on the form but no longer filtered anything (mode B)."""

	def test_stock_items_only_excludes_non_stock_items(self):
		from erpnext.stock.report.item_prices.item_prices import get_item_details

		stock_item = _ensure_item("_Test Dokos Item Prices Stock Item", is_stock_item=1)
		service_item = _ensure_item("_Test Dokos Item Prices Service Item", is_stock_item=0)

		unfiltered = get_item_details({"items": "All Items"})
		self.assertIn(stock_item, unfiltered)
		self.assertIn(service_item, unfiltered)

		stock_only = get_item_details({"items": "All Items", "stock_items": 1})
		self.assertIn(stock_item, stock_only)
		self.assertNotIn(service_item, stock_only)


class TestDokosItemSelectionWithoutPricingRules(ERPNextTestSuite):
	"""Picking an item works on rows that have no ``pricing_rules`` field.

	Upstream #69266 reads ``item_obj.pricing_rules`` directly, which raises an AttributeError
	in the Request for Quotation form (MR !16472).
	"""

	def test_item_selection_on_a_request_for_quotation(self):
		rfq = frappe.new_doc("Request for Quotation")
		rfq.company = "_Test Company"
		row = rfq.append("items", {"item_code": "_Test Item", "qty": 1})

		rfq.process_item_selection(row.idx, reset_item_details=True)

		self.assertEqual(row.item_name, "_Test Item")

	def test_reset_on_a_material_request_row(self):
		material_request = frappe.new_doc("Material Request")
		row = material_request.append("items", {"item_code": "_Test Item", "qty": 1})

		self.assertIsNone(material_request.reset_pricing_rule_values(row))
