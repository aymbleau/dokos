# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import get_chart
from erpnext.patches.dokos.v6_0 import remap_removed_belgian_chart
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"


class TestRemapRemovedBelgianChart(ERPNextTestSuite):
	def test_replacement_chart_exists(self):
		self.assertTrue(get_chart(remap_removed_belgian_chart.REPLACEMENT_CHART))

	def test_patch_remaps_removed_chart(self):
		frappe.db.set_value(
			"Company", COMPANY, "chart_of_accounts", remap_removed_belgian_chart.REMOVED_CHART
		)

		remap_removed_belgian_chart.execute()
		remap_removed_belgian_chart.execute()

		self.assertEqual(
			frappe.db.get_value("Company", COMPANY, "chart_of_accounts"),
			remap_removed_belgian_chart.REPLACEMENT_CHART,
		)

	def test_patch_keeps_other_charts(self):
		frappe.db.set_value("Company", COMPANY, "chart_of_accounts", "Standard")

		remap_removed_belgian_chart.execute()

		self.assertEqual(frappe.db.get_value("Company", COMPANY, "chart_of_accounts"), "Standard")
