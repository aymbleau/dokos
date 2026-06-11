"""
Unit tests validating that all functions consuming item_tax_map use the Dokos
list[dict] structure rather than the upstream ERPNext dict {account_head: rate}.

ERPNext: item_tax_map = {"Tax Account": 18.0}
Dokos:   item_tax_map = [{"account": "Tax Account", "rate": 18.0,
                           "add_deduct_tax": "Add", "description": "GST",
                           "included_in_print_rate": 0}]
"""

import json
import unittest
from unittest.mock import MagicMock, patch

from frappe.utils import flt

from erpnext.stock.get_item_details import NOT_APPLICABLE_TAX


def _make_tax_entry(account="Tax Account - XY", rate=18.0, add_deduct="Add", na=False):
	return {
		"account": account,
		"rate": NOT_APPLICABLE_TAX if na else rate,
		"add_deduct_tax": add_deduct,
		"description": "Test Tax",
		"included_in_print_rate": 0,
	}


class TestItemTaxMapStructure(unittest.TestCase):
	"""Validate that get_item_tax_map returns a list[dict] (Dokos shape)."""

	def _call_get_item_tax_map(self, doc_taxes=None, template_taxes=None, na=False):
		from erpnext.stock.get_item_details import get_item_tax_map

		doc = {"company": "_Test Company", "taxes": doc_taxes or []}

		if template_taxes is None:
			return get_item_tax_map(doc=doc, as_json=False)

		mock_row = MagicMock()
		mock_row.tax_type = "Tax Account - XY"
		mock_row.tax_rate = 18.0
		mock_row.add_deduct_tax = "Add"
		mock_row.description = "Test Tax"
		mock_row.get.side_effect = lambda k, *d: (
			True if k == "not_applicable" and na else (0 if k == "included_in_print_rate" else None)
		)

		mock_template = MagicMock()
		mock_template.taxes = [mock_row]

		with (
			patch("erpnext.stock.get_item_details.frappe.get_cached_doc", return_value=mock_template),
			patch("erpnext.stock.get_item_details.frappe.get_cached_value", return_value="_Test Company"),
		):
			return get_item_tax_map(doc=doc, tax_template="Test Template", as_json=False)

	def test_returns_list(self):
		result = self._call_get_item_tax_map(template_taxes=True)
		self.assertIsInstance(result, list, "item_tax_map must be a list (Dokos), not a dict (ERPNext)")

	def test_entry_has_required_keys(self):
		result = self._call_get_item_tax_map(template_taxes=True)
		self.assertEqual(len(result), 1)
		entry = result[0]
		for key in ("account", "rate", "add_deduct_tax", "description", "included_in_print_rate"):
			self.assertIn(key, entry, f"item_tax_map entry missing key '{key}'")

	def test_account_key_not_account_head(self):
		"""Dokos uses 'account', ERPNext uses 'account_head' as the dict key."""
		result = self._call_get_item_tax_map(template_taxes=True)
		self.assertIn("account", result[0])
		self.assertNotIn("account_head", result[0])

	def test_not_applicable_stored_as_rate_value(self):
		"""N/A is stored as rate value in the dict, not as a dict key like ERPNext."""
		result = self._call_get_item_tax_map(template_taxes=True, na=True)
		self.assertEqual(len(result), 1)
		self.assertEqual(result[0]["rate"], NOT_APPLICABLE_TAX)
		self.assertEqual(result[0]["account"], "Tax Account - XY")

	def test_doc_taxes_populate_map(self):
		doc_taxes = [
			{
				"account_head": "Tax Account - XY",
				"rate": 10.0,
				"add_deduct_tax": "Add",
				"description": "VAT",
				"included_in_print_rate": 0,
				"set_by_item_tax_template": 0,
			}
		]
		result = self._call_get_item_tax_map(doc_taxes=doc_taxes)
		self.assertIsInstance(result, list)
		self.assertEqual(result[0]["account"], "Tax Account - XY")
		self.assertEqual(result[0]["rate"], 10.0)

	def test_as_json_returns_valid_list_json(self):
		from erpnext.stock.get_item_details import get_item_tax_map

		mock_row = MagicMock()
		mock_row.tax_type = "Tax Account - XY"
		mock_row.tax_rate = 18.0
		mock_row.add_deduct_tax = "Add"
		mock_row.description = "GST"
		mock_row.get.side_effect = lambda k, *d: (
			False if k == "not_applicable" else (0 if k == "included_in_print_rate" else None)
		)

		mock_template = MagicMock()
		mock_template.taxes = [mock_row]

		with (
			patch("erpnext.stock.get_item_details.frappe.get_cached_doc", return_value=mock_template),
			patch("erpnext.stock.get_item_details.frappe.get_cached_value", return_value="_Test Company"),
		):
			result_json = get_item_tax_map(doc={"company": "_Test Company"}, tax_template="T", as_json=True)

		parsed = json.loads(result_json)
		self.assertIsInstance(parsed, list, "JSON-serialised item_tax_map must decode to a list")


class TestGetTaxRateDokos(unittest.TestCase):
	"""Validate _get_tax_rate handles Dokos list[dict] item_tax_map."""

	def _make_calculator(self):
		from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

		doc = MagicMock()
		doc.precision.return_value = 2
		calc = object.__new__(calculate_taxes_and_totals)
		calc.doc = doc
		return calc

	def test_returns_rate_when_account_matches(self):
		calc = self._make_calculator()
		tax = MagicMock()
		tax.account_head = "Tax Account - XY"
		tax.rate = 5.0
		item_tax_map = [_make_tax_entry("Tax Account - XY", 18.0)]
		result = calc._get_tax_rate(tax, item_tax_map)
		self.assertEqual(result, flt(18.0, 2))

	def test_falls_back_to_tax_rate_when_no_match(self):
		calc = self._make_calculator()
		tax = MagicMock()
		tax.account_head = "Other Account - XY"
		tax.rate = 5.0
		item_tax_map = [_make_tax_entry("Tax Account - XY", 18.0)]
		result = calc._get_tax_rate(tax, item_tax_map)
		self.assertEqual(result, 5.0)

	def test_returns_not_applicable_when_rate_is_na(self):
		calc = self._make_calculator()
		tax = MagicMock()
		tax.account_head = "Tax Account - XY"
		item_tax_map = [_make_tax_entry("Tax Account - XY", na=True)]
		result = calc._get_tax_rate(tax, item_tax_map)
		self.assertEqual(result, NOT_APPLICABLE_TAX)

	def test_handles_empty_map(self):
		calc = self._make_calculator()
		tax = MagicMock()
		tax.account_head = "Tax Account - XY"
		tax.rate = 9.0
		self.assertEqual(calc._get_tax_rate(tax, []), 9.0)
		self.assertEqual(calc._get_tax_rate(tax, {}), 9.0)


class TestAddTaxesFromTaxTemplateDokos(unittest.TestCase):
	"""Validate add_taxes_from_tax_template reads Dokos list[dict] item_tax_rate."""

	def _run(self, tax_map_list, existing_taxes=None):
		from erpnext.controllers.accounts_controller import add_taxes_from_tax_template

		child_item = MagicMock()
		child_item.get.return_value = json.dumps(tax_map_list)

		parent_doc = MagicMock()
		parent_doc.get.return_value = existing_taxes or []
		parent_doc.doctype = "Sales Order"

		appended = []

		def fake_append(table, row):
			mock_row = MagicMock()
			appended.append(mock_row)
			return mock_row

		parent_doc.append.side_effect = fake_append

		with patch("erpnext.controllers.accounts_controller.frappe.get_single_value", return_value=1):
			add_taxes_from_tax_template(child_item, parent_doc, db_insert=False)

		return appended, parent_doc

	def test_appends_tax_row_for_new_account(self):
		tax_map = [_make_tax_entry("Tax Account - XY", 18.0)]
		appended, _ = self._run(tax_map)
		self.assertEqual(len(appended), 1)

	def test_skips_not_applicable_entries(self):
		tax_map = [_make_tax_entry("Tax Account - XY", na=True)]
		appended, _ = self._run(tax_map)
		self.assertEqual(len(appended), 0)

	def test_skips_existing_account(self):
		existing = MagicMock()
		existing.account_head = "Tax Account - XY"
		tax_map = [_make_tax_entry("Tax Account - XY", 18.0)]
		appended, _ = self._run(tax_map, existing_taxes=[existing])
		self.assertEqual(len(appended), 0)

	def test_na_check_before_flt_conversion(self):
		"""flt('N/A') returns 0.0 — the N/A check must happen before flt()."""
		self.assertEqual(flt(NOT_APPLICABLE_TAX), 0.0)
		tax_map = [_make_tax_entry("Tax Account - XY", na=True)]
		appended, _ = self._run(tax_map)
		self.assertEqual(len(appended), 0, "N/A entry must be skipped before flt() conversion")


class TestAddTaxesFromItemTemplateDokos(unittest.TestCase):
	"""Validate add_taxes_from_item_template in TransactionBase reads Dokos structure."""

	def _run(self, tax_map_list, existing_taxes=None):
		from erpnext.utilities.transaction_base import TransactionBase

		obj = object.__new__(TransactionBase)
		obj.taxes = existing_taxes or []
		# @dokos: the row is built via get_table_field_doctype() + frappe.new_doc(),
		# so stub the child-doctype lookup and hand back a fresh mock per row.
		obj.get_table_field_doctype = lambda fieldname: "Sales Taxes and Charges"

		appended = []

		def fake_append(table, row):
			appended.append(row)

		obj.append = fake_append

		item_details = MagicMock()
		item_details.item_tax_rate = json.dumps(tax_map_list)

		with (
			patch("erpnext.utilities.transaction_base.frappe.get_single_value", return_value=1),
			patch(
				"erpnext.utilities.transaction_base.frappe.new_doc", side_effect=lambda *a, **k: MagicMock()
			),
		):
			obj.add_taxes_from_item_template(MagicMock(), item_details)

		return appended

	def test_appends_tax_row(self):
		tax_map = [_make_tax_entry("Tax Account - XY", 18.0)]
		appended = self._run(tax_map)
		self.assertEqual(len(appended), 1)
		self.assertEqual(appended[0].account_head, "Tax Account - XY")

	def test_skips_not_applicable_rate(self):
		tax_map = [_make_tax_entry("Tax Account - XY", na=True)]
		appended = self._run(tax_map)
		self.assertEqual(len(appended), 0)

	def test_skips_existing_account_head(self):
		existing = MagicMock()
		existing.account_head = "Tax Account - XY"
		tax_map = [_make_tax_entry("Tax Account - XY", 18.0)]
		appended = self._run(tax_map, existing_taxes=[existing])
		self.assertEqual(len(appended), 0)

	def test_account_head_derived_from_account_key(self):
		"""Dokos uses 'account' key, not 'account_head', in item_tax_map entries."""
		tax_map = [_make_tax_entry("Tax Account - XY", 18.0)]
		appended = self._run(tax_map)
		self.assertEqual(appended[0].account_head, "Tax Account - XY")
