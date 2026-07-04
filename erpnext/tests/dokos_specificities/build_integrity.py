# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — build integrity (patches.txt + bundle imports).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPatchesTxtIntegrity(ERPNextTestSuite):
	"""patches.txt is a notorious merge-conflict / port-clobber hotspot.

	Porting an upstream PR (here the serial/batch index perf PR #56032) repeatedly drags
	along *unrelated* patches.txt lines from whatever base the port was generated on, while
	silently dropping dokos entries. On ft-pr-56032 the tail had picked up two subscription
	patches from the still-unmerged feat #55617 (``migrate_subscription_generate_invoice_at``
	and ``rename_subscription_billing_period_fields``) whose module files do NOT exist on
	develop -> ``bench migrate`` crashes with ModuleNotFoundError. At the same time the dokos
	``remove_invalid_navbar_items`` patch (file present, fixes a real label-less navbar row)
	had its entry dropped, so it would silently stop running.

	These two tests don't target one patch: they enforce the *invariant* that protects the
	whole family of ports -- every listed patch must be importable, and the dokos navbar
	patch must stay listed. Same clobber pattern as project_upstream_port_doctype_clobber."""

	def test_every_patch_entry_resolves_to_a_module(self):
		# mode A: a patches.txt line with no module file = ModuleNotFoundError on migrate.
		import importlib.util
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		missing = []
		with open(patches_txt) as f:
			for raw in f:
				line = raw.split("#", 1)[0].strip()
				if not line or line.startswith("["):
					continue
				# patch entries are dotted module paths (optionally "module.execute" / "module function")
				module = line.split()[0].split(":")[0]
				if not module.startswith("erpnext."):
					continue
				if importlib.util.find_spec(module) is None:
					missing.append(module)
		self.assertEqual(
			missing, [], f"patches.txt references patch modules with no file (would crash migrate): {missing}"
		)

	def test_dokos_navbar_patch_still_listed(self):
		# the dokos remove_invalid_navbar_items entry must not be dropped by a port.
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		with open(patches_txt) as f:
			content = f.read()
		self.assertIn(
			"erpnext.patches.v16_0.remove_invalid_navbar_items",
			content,
			"@dokos remove_invalid_navbar_items patch dropped from patches.txt by a port",
		)

	def test_dokos_subscription_submit_invoice_patch_still_listed(self):
		# @dokos: the set_submit_invoice_on_subscriptions patch (commit 701f4cb2ed,
		# "option to leave generated invoices as draft") backfills existing subscriptions
		# to submit_invoice=1, preserving the pre-feature auto-submit behaviour. The field
		# has no JSON default (-> 0), so if this de-registers, existing subscriptions
		# silently start leaving their invoices as drafts on migrate. PR #56261's first
		# commit (UAE VAT) overwrote this tail line instead of appending its own.
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		with open(patches_txt) as f:
			content = f.read()
		self.assertIn(
			"erpnext.patches.v16_0.set_submit_invoice_on_subscriptions",
			content,
			"@dokos set_submit_invoice_on_subscriptions patch dropped from patches.txt by a port",
		)


class TestDokosErpnextBundleImports(ERPNextTestSuite):
	"""@dokos: erpnext.bundle.js must keep its dokos entry-point imports.

	The bundle is a marker-less clobber hotspot: it is the single place where the
	dokos front-end features are wired into the browser, and each import line carries
	a ``// @dokos`` marker. Upstream PR #56309 ("removing the document naming series
	dialog and moving to framework") legitimately deleted ``./utils/naming_series.js``
	(the controller now lives in the Dodock framework as ``frappe.ui.NamingSeriesController``),
	but the port dropped *five* unrelated ``// @dokos`` imports in the same hunk,
	orphaning the features on disk (they exist but are never loaded):
	  - controllers/taxes_table_ui.js      (per-doctype taxes table UI)
	  - utils/item_pricing_dashboard.js    (price-list dashboard)
	  - utils/party_item_manager.js        (Party Specific Item manager)
	  - controllers/down_payments.js       (acompte / down-payment lines)
	  - accounts/quick_payment_panel.js    (Quick Payment side panel)

	This test enforces both halves: the dokos imports stay, AND the legitimately
	removed naming_series import does not creep back. Same clobber pattern as
	TestDokosProjectPortalTemplates (marker-less front-end clobber)."""

	REQUIRED_DOKOS_IMPORTS = (
		"./controllers/taxes_table_ui.js",
		"./utils/item_pricing_dashboard.js",
		"./utils/party_item_manager.js",
		"./controllers/down_payments.js",
		"./accounts/quick_payment_panel.js",
	)

	def _read_bundle(self) -> str:
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "public/js/erpnext.bundle.js")
		with open(path) as f:
			return f.read()

	def test_bundle_keeps_dokos_entry_point_imports(self):
		content = self._read_bundle()
		for imp in self.REQUIRED_DOKOS_IMPORTS:
			self.assertIn(
				imp,
				content,
				f"@dokos bundle import {imp} dropped from erpnext.bundle.js (PR #56309 clobber)",
			)

	def test_bundle_does_not_resurrect_naming_series(self):
		# naming_series.js moved to the Dodock framework; the file is deleted in dokos.
		content = self._read_bundle()
		self.assertNotIn(
			"./utils/naming_series.js",
			content,
			"naming_series.js import resurrected (it moved to frappe.ui.NamingSeriesController)",
		)


class TestDokosWorkspaceFixtureIntegrity(ERPNextTestSuite):
	"""@dokos: workspace / desktop-icon JSON fixtures are a marker-less clobber hotspot.

	These files carry no ``@dokos`` marker, yet they hold dokos-curated dashboard content
	(number cards, desktop-icon visibility). A port that *regenerates* a workspace from a
	stale standard-ERPNext base silently reverts that curation while only *intending* to
	change something unrelated. The icon-migration port PR #56864 ("replace all old icons")
	did exactly this: rebased onto develop it rewrote every workspace JSON and, in passing,
	  - dropped 7 of the 10 Buying number cards (lost Outstanding Payables, Active Suppliers,
	    Purchase Orders to Receive/Count, Invoiced This Month, Annual Purchase, ...),
	  - dropped the Selling "Outstanding Receivables" number card,
	  - flipped the CRM and Support desktop icons from visible to ``hidden``,
	  - changed the Accounting desktop icon ``icon_type`` from Link to Folder.
	None of these is an icon change, and none conflicted loudly -- the drift rides in on the
	re-export. These tests assert the dokos-curated values directly so the next workspace
	re-export cannot quietly shrink them. Same pattern as project_upstream_port_doctype_clobber
	and PR #56656 (workspace export regenerating hooks.py)."""

	def _load(self, relpath: str) -> dict:
		import json
		import os

		with open(os.path.join(frappe.get_app_path("erpnext"), relpath)) as f:
			return json.load(f)

	def test_selling_workspace_keeps_dokos_number_cards(self):
		labels = {c["label"] for c in self._load("selling/workspace/selling/selling.json")["number_cards"]}
		self.assertIn(
			"Outstanding Receivables",
			labels,
			"Selling workspace 'Outstanding Receivables' number card dropped by a workspace re-export",
		)

	def test_buying_workspace_keeps_dokos_number_cards(self):
		labels = {c["label"] for c in self._load("buying/workspace/buying/buying.json")["number_cards"]}
		expected = {"Outstanding Payables", "Active Suppliers", "Purchase Orders to Receive", "Annual Purchase"}
		missing = expected - labels
		self.assertEqual(
			missing, set(), f"Buying workspace number cards dropped by a workspace re-export: {missing}"
		)

	def test_desktop_icons_keep_dokos_visibility(self):
		# CRM and Support are visible in dokos; a stale-erpnext regen hides them.
		for name in ("crm", "support"):
			icon = self._load(f"desktop_icon/{name}.json")
			self.assertEqual(
				icon["hidden"], 0, f"{name} desktop icon flipped to hidden by a workspace re-export"
			)

	def test_accounting_desktop_icon_type_preserved(self):
		icon = self._load("desktop_icon/accounting.json")
		self.assertEqual(
			icon["icon_type"],
			"Link",
			"Accounting desktop icon_type changed away from 'Link' by a workspace re-export",
		)
