import unittest

from erpnext.regional.france.taxes import _sum_item_tax_rates


class TestSumItemTaxRates(unittest.TestCase):
	def test_france_list_with_numeric_rates(self):
		self.assertEqual(_sum_item_tax_rates([{"rate": 20.0}, {"rate": 2.0}]), 22.0)

	def test_france_list_with_string_rates(self):
		self.assertEqual(_sum_item_tax_rates([{"rate": "20.00"}, {"rate": "0"}]), 20.0)

	def test_france_list_with_none_rate(self):
		self.assertEqual(_sum_item_tax_rates([{"rate": None}, {"rate": 5.5}]), 5.5)

	def test_standard_account_rate_map(self):
		self.assertEqual(_sum_item_tax_rates({"445710 - TVA - _FC": "20", "445720": 5.5}), 25.5)

	def test_list_ignores_non_dict_entries(self):
		self.assertEqual(_sum_item_tax_rates(["stray", {"rate": 10}]), 10.0)
