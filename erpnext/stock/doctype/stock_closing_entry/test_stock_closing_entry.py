# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.utils import add_days, today

from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.stock_closing_entry.stock_closing_entry import (
	StockClosing,
	prepare_closing_stock_balance,
)
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
WAREHOUSE = "_Test Warehouse - _TC"


class TestStockClosingEntry(ERPNextTestSuite):
	"""
	Integration tests for StockClosingEntry.
	Use this class for testing interactions between multiple components.
	"""

	def test_reconciliation_quantity_in_closing_balance(self):
		module = "erpnext.stock.doctype.stock_closing_entry.stock_closing_entry"
		item_details = frappe._dict(
			item_group="All Item Groups", item_name="Closing Test", stock_uom="Nos", has_serial_no=0
		)
		for reconciled_qty, expected_qty in ((0, 50), (20, 70), (None, 150)):
			with self.subTest(reconciled_qty=reconciled_qty):
				rows = [
					frappe._dict(
						item_code="Closing Test",
						warehouse=WAREHOUSE,
						actual_qty=qty,
						qty_after_transaction=balance,
						stock_value_difference=value,
						posting_date="2026-01-01",
					)
					for qty, balance, value in (
						(100, 100, 1000),
						(0, reconciled_qty, (reconciled_qty - 100) * 10 if reconciled_qty is not None else 0),
						(50, expected_qty, 500),
					)
				]
				# Carried-forward balances have no qty_after_transaction and must not reset quantity.
				if reconciled_qty is None:
					del rows[1]["qty_after_transaction"]

				with (
					patch(f"{module}.get_inventory_dimensions", return_value=[]),
					patch.object(StockClosing, "get_last_stock_closing_entry", return_value=None),
					patch.object(StockClosing, "get_sle_entries", return_value=rows),
					patch("frappe.get_cached_value", return_value=item_details),
				):
					entries = StockClosing(COMPANY, "2026-01-01", "2026-01-03").get_stock_closing_entries()

				balance = entries[("Closing Test", WAREHOUSE)]
				self.assertEqual(balance.actual_qty, expected_qty)
				self.assertEqual(balance.stock_value_difference, expected_qty * 10)

	def test_closing_entry_reads_previous_closing_balance(self):
		"""A closing entry created after another one must read the previous balance.

		Regression for the query that filtered `Stock Closing Balance` by a
		non-existent `closing_stock_balance` column, raising an OperationalError
		for every closing entry created after the first one.
		"""
		item = make_item(properties={"is_stock_item": 1}).name
		first_date = add_days(today(), -10)

		# Complete the previous closing before looking up its balance.
		with patch("erpnext.stock.doctype.stock_closing_entry.stock_closing_entry.enqueue"):
			entry = self.make_stock_closing_entry(first_date, first_date)
		prepare_closing_stock_balance(entry.name)
		self.assertEqual(frappe.db.get_value("Stock Closing Entry", entry.name, "status"), "Completed")

		second_from_date = add_days(first_date, 1)
		make_stock_entry(
			item_code=item,
			to_warehouse=WAREHOUSE,
			qty=10,
			rate=100,
			posting_date=second_from_date,
			company=COMPANY,
		)

		closing = StockClosing(COMPANY, second_from_date, add_days(second_from_date, 1))
		entries = closing.get_sle_entries()

		self.assertEqual(closing.last_closing_balance.name, self.last_closing_entry)
		self.assertIn(item, {row.item_code for row in entries})

	def make_stock_closing_entry(self, from_date, to_date):
		entry = frappe.get_doc(
			doctype="Stock Closing Entry",
			company=COMPANY,
			from_date=from_date,
			to_date=to_date,
		).submit()
		self.last_closing_entry = entry.name
		return entry
