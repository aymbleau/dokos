# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — assets (Asset Capitalization i18n).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

from unittest.mock import patch

import frappe

from erpnext.assets.doctype.asset_capitalization import asset_capitalization
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosAssetCapitalizationStatusTranslation(ERPNextTestSuite):
	"""@dokos: the "Target Asset {0} cannot be {1}" error must translate the asset status.
	Statuses are translatable labels (FR: "Mis au rebut", "Vendu", ...). Upstream passes the
	raw value; the PR #59924 port (ft-pr-59924) un-nested validate_target_asset and took
	upstream's bare ``target_asset.status`` (Mode B -- silent i18n regression)."""

	def test_target_asset_status_is_translated(self):
		doc = frappe.new_doc("Asset Capitalization")
		doc.target_asset = "_Test Target Asset"
		doc.target_item_code = "_Test Item"
		doc.company = "_Test Company"
		target_asset = frappe._dict(
			name=doc.target_asset,
			asset_type="Composite Asset",
			item_code=doc.target_item_code,
			status="Scrapped",
			docstatus=0,
			company=doc.company,
		)

		with (
			patch.object(asset_capitalization, "_", side_effect=lambda msg, *a, **kw: f"<{msg}>"),
			patch.object(type(doc), "get_asset_for_validation", return_value=target_asset),
			self.assertRaises(frappe.ValidationError) as ctx,
		):
			doc.validate_target_asset()

		self.assertIn("<Scrapped>", str(ctx.exception), "target asset status must stay wrapped in _()")
