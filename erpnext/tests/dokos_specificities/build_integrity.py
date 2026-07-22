# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — build integrity (patches.txt + bundle imports).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

from typing import ClassVar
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
		expected = {
			"Outstanding Payables",
			"Active Suppliers",
			"Purchase Orders to Receive",
			"Annual Purchase",
		}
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


class TestDokosPyprojectDependencies(ERPNextTestSuite):
	"""@dokos: pyproject.toml's dependency list is a marker-less clobber hotspot.

	Dokos adds third-party runtime dependencies upstream ERPNext does not ship
	(``ofxtools``, ``sepaxml``, ``schwifty``, ``pycountry``) and deliberately *removes*
	one it does (``googlemaps`` — already provided by Dodock). A port that touches a
	dependency version typically pastes upstream's whole ``# integration dependencies``
	block over the dokos one: the dokos-only pins vanish and upstream's reappear, all
	without a conflict. PR #57339 ("remove apiclient", which only meant to swap
	google-api-python-client for python-youtube) did exactly that — it dropped
	``"ofxtools==0.9.5", # @dokos`` while ``bank_transaction_upload.py`` still imports
	``ofxtools`` at module level, so a fresh install / CI runner would ImportError on
	every OFX bank-statement upload. The same paste re-added ``googlemaps`` and
	duplicated ``plaid-python`` / ``python-youtube`` (with conflicting pins).

	These tests assert the invariant rather than the single pin: every third-party
	distribution imported by erpnext must stay declared, and the list must stay
	duplicate-free. Same clobber pattern as TestDokosPatchesTxtIntegrity."""

	# module imported at erpnext module level -> distribution name declared in pyproject
	REQUIRED_DOKOS_DEPENDENCIES: ClassVar[dict[str, str]] = {
		"ofxtools": "erpnext/accounts/doctype/bank_transaction/bank_transaction_upload.py",
		"sepaxml": "erpnext/accounts/doctype/bank_payment_file/",
		"schwifty": "IBAN validation",
		"pycountry": "country/currency utilities",
		"python-youtube": "erpnext/utilities/doctype/video/video.py (pyyoutube)",
	}

	def _dependencies(self) -> list[str]:
		import os

		import tomllib

		path = os.path.join(os.path.dirname(frappe.get_app_path("erpnext")), "pyproject.toml")
		with open(path, "rb") as f:
			return tomllib.load(f)["project"]["dependencies"]

	@staticmethod
	def _distribution(requirement: str) -> str:
		import re

		return re.split(r"[<>=~!\[; ]", requirement.strip(), maxsplit=1)[0].lower().replace("_", "-")

	def test_dokos_only_dependencies_still_declared(self):
		# mode A: an upstream dependency-block paste silently drops the dokos-only pins.
		declared = {self._distribution(d) for d in self._dependencies()}
		missing = {
			dist: why
			for dist, why in self.REQUIRED_DOKOS_DEPENDENCIES.items()
			if dist.lower() not in declared
		}
		self.assertEqual(
			missing,
			{},
			f"@dokos dependencies dropped from pyproject.toml (ImportError on fresh install): {missing}",
		)

	def test_dependencies_are_not_duplicated(self):
		# a pasted upstream block shows up as the same distribution declared twice,
		# often with conflicting version specifiers.
		from collections import Counter

		counts = Counter(self._distribution(d) for d in self._dependencies())
		duplicates = {dist: n for dist, n in counts.items() if n > 1}
		self.assertEqual(
			duplicates,
			{},
			f"pyproject.toml declares the same distribution more than once (pasted dependency block): {duplicates}",
		)

	def test_googlemaps_not_redeclared(self):
		# @dokos: googlemaps is shipped by Dodock (frappe/pyproject.toml); erpnext keeps it
		# commented out on purpose. An upstream paste un-comments it and pins a second copy.
		declared = {self._distribution(d) for d in self._dependencies()}
		self.assertNotIn(
			"googlemaps",
			declared,
			"googlemaps re-declared in erpnext/pyproject.toml — it is already provided by Dodock",
		)
