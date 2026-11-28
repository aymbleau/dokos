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

	These tests don't target one patch: they enforce the *invariant* that protects the
	whole family of ports -- every listed patch must be importable, and every dokos patch
	module on disk must stay listed. Same clobber pattern as
	project_upstream_port_doctype_clobber."""

	# @dokos: patch modules under erpnext/patches/dokos/ that are deliberately NOT listed.
	# Keep this set tiny and justified -- anything else here is a dropped migration.
	UNLISTED_DOKOS_PATCHES: ClassVar[set] = set()

	def test_every_dokos_patch_module_stays_listed(self):
		"""@dokos: the fork-only migrations under ``erpnext/patches/dokos/`` must stay listed.

		patches.txt has no ``@dokos`` marker and the dokos entries live at the *tail* of the
		file, which is exactly where an upstream port appends its own patch. A port generated
		against upstream's tail overwrites the dokos line instead of appending after it
		(MR !11367, MR !11370 and MR !11401 all replaced ``dokos.v5_0.cleanup_venue_leftovers``
		with their own entry; MR !11840 went further and replaced the *whole* dokos tail --
		seven ``dokos.v5_0`` cash-flow / French-VAT migrations -- with its single new line,
		because upstream PR #58953's hunk is a pure ``+`` append at the end of upstream's
		file). Nothing breaks loudly: the module file is still on disk, the
		"every entry resolves" test above still passes, and the migration simply never runs
		again on any site that has not already applied it.

		Pinning one patch name only guards that patch, so assert the *invariant* instead --
		every module under ``erpnext/patches/dokos/`` is listed, except a small documented set.
		"""
		unlisted = sorted(
			self._patch_modules_on_disk("dokos") - self._listed_patches() - self.UNLISTED_DOKOS_PATCHES
		)
		self.assertEqual(
			unlisted,
			[],
			"dokos patch modules exist on disk but are not listed in patches.txt "
			f"(they will never run): {unlisted}",
		)

	def test_every_v16_patch_module_stays_listed(self):
		"""@dokos: every patch module under ``erpnext/patches/v16_0/`` must stay listed.

		The tail of patches.txt is not always a ``dokos.*`` line: once a port has appended an
		upstream ``v16_0`` entry there, the *next* port overwrites that one instead. MR !12375
		(PR #59867) replaced ``v16_0.remove_invalid_fetch_from_italy_payment_schedule_swift_number``
		(PR #59944) with its own ``set_user_on_timesheets`` line, so the SWIFT fix would never
		have run. Same invariant as above, for the series ports append to.
		"""
		unlisted = sorted(self._patch_modules_on_disk("v16_0") - self._listed_patches())
		self.assertEqual(
			unlisted,
			[],
			f"v16_0 patch modules exist on disk but are not listed in patches.txt (they will never run): {unlisted}",
		)

	def test_patch_module_scan_excludes_tests(self):
		with patch("frappe.get_app_path", return_value="/app/erpnext"), patch(
			"os.walk",
			return_value=[
				("/app/erpnext/patches/v16_0", [], ["__init__.py", "fix_data.py", "test_fix_data.py"])
			],
		):
			self.assertEqual(self._patch_modules_on_disk("v16_0"), {"erpnext.patches.v16_0.fix_data"})

	# @dokos: one-liner ``execute:`` entries have no module on disk, so the two invariants above
	# cannot see them. Pin the ones a tail-append port already dropped.
	PINNED_EXECUTE_ENTRIES = (
		# MR !13006 (PR #60126) overwrote the whole tail, this line included
		'execute:frappe.db.set_value("Report", "Negative Batch Report", "prepared_report", 1)',
		# MR !14354 overwrote the dunning status refresh with its process-loss patch.
		'execute:frappe.get_attr("erpnext.accounts.doctype.dunning.dunning.update_superseded_dunnings")()',
	)

	def test_pinned_execute_entries_stay_listed(self):
		import os

		with open(os.path.join(frappe.get_app_path("erpnext"), "patches.txt")) as f:
			lines = {raw.strip() for raw in f}
		dropped = [entry for entry in self.PINNED_EXECUTE_ENTRIES if entry not in lines]
		self.assertEqual(
			dropped, [], f"execute: entries dropped from patches.txt (they will never run): {dropped}"
		)

	def test_no_duplicate_entries(self):
		"""@dokos: no patch may be listed twice.

		A port whose upstream hunk re-adds a line dokos already carries pastes it a second
		time over the tail. MR !13045 (PR #60128) replaced the dokos tail with
		``v16_0.fix_ifrs_cash_flow_template_formulas`` although that entry was already listed
		a few lines above -> configparser raises DuplicateOptionError and ``bench migrate``
		dies before a single test runs.
		"""
		import os
		from collections import Counter

		with open(os.path.join(frappe.get_app_path("erpnext"), "patches.txt")) as f:
			entries = [raw.split("#", 1)[0].strip() for raw in f]
		counts = Counter(entry for entry in entries if entry and not entry.startswith("["))
		duplicates = sorted(entry for entry, n in counts.items() if n > 1)
		self.assertEqual(duplicates, [], f"patches.txt lists these entries more than once: {duplicates}")

	@staticmethod
	def _patch_modules_on_disk(subdir: str) -> set:
		import os

		app_path = frappe.get_app_path("erpnext")
		on_disk = set()
		for dirpath, _dirnames, filenames in os.walk(os.path.join(app_path, "patches", subdir)):
			for filename in filenames:
				if not filename.endswith(".py") or filename == "__init__.py" or filename.startswith("test_"):
					continue
				module_path = os.path.join(dirpath, filename)[: -len(".py")]
				on_disk.add("erpnext." + os.path.relpath(module_path, app_path).replace(os.sep, "."))
		return on_disk

	@staticmethod
	def _listed_patches() -> set:
		import os

		listed = set()
		with open(os.path.join(frappe.get_app_path("erpnext"), "patches.txt")) as f:
			for raw in f:
				line = raw.split("#", 1)[0].strip()
				if not line or line.startswith("["):
					continue
				listed.add(line.split()[0].split(":")[0])
		return listed

	def test_drop_orphan_banking_sidebar_patch_stays_listed(self):
		"""@dokos: erpnext.patches.v16_0.drop_orphan_banking_sidebar must stay listed.

		Unlike the other dokos patches, this module lives under ``erpnext/patches/v16_0/``
		(not ``erpnext/patches/dokos/``) because it retires a *dokos-only* navigation
		leftover using an upstream-numbered patch slot, so it carries no ``@dokos`` marker
		of its own and is invisible to test_every_dokos_patch_module_stays_listed above.
		Commit 10f3f62ec58 already replaced this exact tail line once; ft-pr-58530 did it
		again by appending its own patch over the same line. The module file staying on
		disk does not save it -- an unlisted patch simply never runs again.
		"""
		import os

		app_path = frappe.get_app_path("erpnext")
		patch_module = "erpnext.patches.v16_0.drop_orphan_banking_sidebar"

		self.assertTrue(
			os.path.exists(os.path.join(app_path, "patches", "v16_0", "drop_orphan_banking_sidebar.py")),
			f"{patch_module} module file is missing -- has the migration itself been removed?",
		)

		listed = set()
		with open(os.path.join(app_path, "patches.txt")) as f:
			for raw in f:
				line = raw.split("#", 1)[0].strip()
				if not line or line.startswith("["):
					continue
				listed.add(line.split()[0].split(":")[0])

		self.assertIn(
			patch_module,
			listed,
			f"{patch_module} was dropped from patches.txt (it has no @dokos-directory guard "
			"and no marker, so nothing else catches this)",
		)

	def test_remove_frappe_crm_custom_fields_patch_stays_listed(self):
		"""@dokos: erpnext.patches.v16_0.remove_frappe_crm_custom_fields must stay listed.

		Same shape as drop_orphan_banking_sidebar above: this module lives under
		``erpnext/patches/v16_0/`` (not ``erpnext/patches/dokos/``) and carries no
		``@dokos`` marker of its own, so test_every_dokos_patch_module_stays_listed cannot
		see it. MR !11620 ("fix(sms_settings): add patch to pre-fill roles into SMS Settings
		Roles Table") appended its own new patch line directly over this one -- the fourth
		tail-append clobber to hit this file. The module file staying on disk does not
		save it -- an unlisted patch simply never runs again.
		"""
		import os

		app_path = frappe.get_app_path("erpnext")
		patch_module = "erpnext.patches.v16_0.remove_frappe_crm_custom_fields"

		self.assertTrue(
			os.path.exists(os.path.join(app_path, "patches", "v16_0", "remove_frappe_crm_custom_fields.py")),
			f"{patch_module} module file is missing -- has the migration itself been removed?",
		)

		listed = set()
		with open(os.path.join(app_path, "patches.txt")) as f:
			for raw in f:
				line = raw.split("#", 1)[0].strip()
				if not line or line.startswith("["):
					continue
				listed.add(line.split()[0].split(":")[0])

		self.assertIn(
			patch_module,
			listed,
			f"{patch_module} was dropped from patches.txt (it has no @dokos-directory guard "
			"and no marker, so nothing else catches this)",
		)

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

	It happened again with PR #58839 ("allow parent item groups in filters"), which
	introduces its own ``./utils/item_quick_entry`` import and pasted it *on* the line
	holding the marker-less dokos ``./utils/event_slot_booking_quick_entry`` import —
	marker count unchanged (the dropped line carried none), so a marker diff stays green.

	This test enforces three things: the dokos imports stay, every ``*_quick_entry.js``
	module on disk is actually bundled, AND the legitimately removed naming_series import
	does not creep back. Same clobber pattern as TestDokosProjectPortalTemplates
	(marker-less front-end clobber)."""

	REQUIRED_DOKOS_IMPORTS = (
		"./controllers/taxes_table_ui.js",
		"./utils/item_pricing_dashboard.js",
		"./utils/party_item_manager.js",
		"./controllers/down_payments.js",
		"./accounts/drawer_panel.js",  # shared drawer scaffold (the Quick Payment panel was removed)
		# @dokos: marker-less dokos-only entry point — PR #58839 pasted its new
		# `./utils/item_quick_entry` import ON this line instead of appending.
		"./utils/event_slot_booking_quick_entry",
		# @dokos: PR #59321 (serial & batch wise stock balance) pasted its tail-appended
		# `./stock_balance_report.js` import over the whole dokos block, dropping these 3
		# along with the 5 above.
		"./accounts/payment_request_panel.js",
		"./accounts/payment_collection.js",
		"./stock/supply_coverage.js",
	)

	# dokos-owned front-end directories: every module in them is a dokos feature entry point
	# (or a helper of one), so each must be imported by the bundle or by a sibling module.
	DOKOS_MODULE_DIRS = ("accounts", "stock")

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

	def test_every_quick_entry_module_is_bundled(self):
		"""Structural guard: a *_quick_entry.js module that nothing imports is dead code.

		The named-import list above only catches the entry points we already know about.
		Quick-entry overrides are resolved by the framework purely from the global
		``frappe.ui.form.<DocType>QuickEntryForm``, so a dropped import produces no error
		at all — the plain framework dialog is used instead and the customization is
		silently lost. Assert instead that *every* quick-entry module on disk is wired in.
		"""
		import glob
		import os

		content = self._read_bundle()
		utils_dir = os.path.join(frappe.get_app_path("erpnext"), "public/js/utils")
		unbundled = []
		for path in sorted(glob.glob(os.path.join(utils_dir, "*_quick_entry.js"))):
			module = "./utils/" + os.path.basename(path)[: -len(".js")]
			if module not in content:
				unbundled.append(module)
		self.assertEqual(
			unbundled,
			[],
			f"quick-entry modules exist but are never imported by erpnext.bundle.js: {unbundled}",
		)

	def test_every_dokos_module_is_imported(self):
		"""Structural guard: a module in a dokos-owned directory that nothing imports is dead code.

		The named list above only covers the entry points known today; PR #59321 dropped 8
		of them at once, 3 of which were not in the list yet. A dropped bundle import raises
		nothing in the browser — the feature just never loads — so assert reachability: an
		``import`` from another public/js module, or a ``doctype_js`` path in hooks.py.
		"""
		import glob
		import os
		import re

		app_path = frappe.get_app_path("erpnext")
		js_root = os.path.join(app_path, "public/js")
		with open(os.path.join(app_path, "hooks.py")) as f:
			hooks = f.read()
		sources = {}
		for path in glob.glob(os.path.join(js_root, "**", "*.js"), recursive=True):
			with open(path) as f:
				sources[path] = f.read()

		orphans = []
		for directory in self.DOKOS_MODULE_DIRS:
			for path in sorted(glob.glob(os.path.join(js_root, directory, "*.js"))):
				stem = re.escape(os.path.basename(path)[: -len(".js")])
				pattern = re.compile(rf"""import\b[^;]*?["'][^"']*/{stem}(?:\.js)?["']""")
				if f'"public/js/{directory}/{os.path.basename(path)}"' in hooks:
					continue
				if not any(pattern.search(src) for other, src in sources.items() if other != path):
					orphans.append(os.path.relpath(path, js_root))
		self.assertEqual(orphans, [], f"dokos front-end modules are never imported: {orphans}")

	def test_bundle_does_not_resurrect_naming_series(self):
		# naming_series.js moved to the Dodock framework; the file is deleted in dokos.
		content = self._read_bundle()
		self.assertNotIn(
			"./utils/naming_series.js",
			content,
			"naming_series.js import resurrected (it moved to frappe.ui.NamingSeriesController)",
		)


class TestDokosScssBundleImports(ERPNextTestSuite):
	"""@dokos: every SCSS partial must stay reachable from a ``*.bundle.scss`` entry point.

	erpnext.bundle.scss is the stylesheet twin of erpnext.bundle.js: upstream's version is
	four lines, dokos appends one ``@import`` per front-end feature. PR #59376 (Customer
	Overview) re-imported the upstream file to add ``./customer_overview`` and dropped all
	14 dokos imports below it — the PM view, bank reconciliation manager, item/project/
	quality/work-order dashboards, VAT tool, payment entry, payment collection, journal
	entry and supply coverage panels. Nothing raises: the features render unstyled.

	Assert reachability instead of a named list, so a partial added tomorrow is covered too.
	"""

	# @dokos: partials deliberately not bundled. Keep this tiny and justified.
	UNBUNDLED: ClassVar[set] = {
		# upstream leftover of the shopping cart (moved to webshop); referenced by nothing
		"scss/shopping_cart.scss",
	}

	def test_every_scss_partial_is_bundled(self):
		import glob
		import os
		import re

		public = os.path.join(frappe.get_app_path("erpnext"), "public")
		files = {
			os.path.relpath(p, public): p
			for p in glob.glob(os.path.join(public, "**", "*.scss"), recursive=True)
			if "node_modules" not in p
		}
		import_re = re.compile(r"""@(?:import|use)\s+["']([^"']+)["']""")

		def resolve(src, target):
			base = os.path.normpath(os.path.join(os.path.dirname(src), target))
			head, tail = os.path.split(base)
			for candidate in (f"{base}.scss", os.path.join(head, f"_{tail}.scss"), base):
				rel = os.path.relpath(candidate, public)
				if rel in files:
					return rel

		reached = set()
		pending = [rel for rel in files if rel.endswith(".bundle.scss")]
		while pending:
			rel = pending.pop()
			if rel in reached:
				continue
			reached.add(rel)
			with open(files[rel]) as f:
				for target in import_re.findall(f.read()):
					if (dep := resolve(files[rel], target)) and dep not in reached:
						pending.append(dep)

		orphans = sorted(set(files) - reached - self.UNBUNDLED)
		self.assertEqual(orphans, [], f"SCSS partials no bundle imports (styles silently lost): {orphans}")


class TestDokosDoctypeJsHookShape(ERPNextTestSuite):
	"""@dokos: hooks.py appends fork scripts to upstream ``doctype_js`` entries.

	The VIES line wrapped the upstream "Customer" entry as ``[upstream, vies]``, assuming a
	string. PR #60554 (Supplier Overview) made that entry a list, so the value nested and
	the framework's get_code_files_via_hooks() raised ``'list' object has no attribute
	'strip'``: the Customer form scripts and the translation extraction both broke.
	"""

	HOOKS: ClassVar[tuple] = ("doctype_js", "doctype_list_js", "doctype_tree_js", "doctype_calendar_js")

	def test_every_hook_value_is_a_flat_path_list(self):
		from erpnext import hooks

		for hook in self.HOOKS:
			for doctype, value in (getattr(hooks, hook, None) or {}).items():
				paths = value if isinstance(value, list) else [value]
				self.assertTrue(
					all(isinstance(p, str) for p in paths),
					f"hooks.{hook}[{doctype!r}] nests a list: {value!r}",
				)

	def test_customer_keeps_upstream_scripts_and_vies(self):
		from frappe.desk.form.meta import get_code_files_via_hooks

		files = get_code_files_via_hooks("doctype_js", "Customer")
		for script in ("customer_overview.js", "regional/france/customer_vies.js"):
			self.assertTrue(
				any(f.endswith(script) for f in files),
				f"the Customer form no longer loads {script}",
			)

	#: fork-only doctype_js entries. PR #60646 (Project overview) resolved its hooks.py conflict
	#: with -Xtheirs and dropped every one of them, to add its "Project" entry at the same place;
	#: PR #64077 (Overview as a Vue island) dropped them again while removing that entry.
	DOKOS_DOCTYPE_JS: ClassVar[dict] = {
		"Work Order": ("manufacturing/work_order_operator_dashboard.js",),
		"Payment Order": ("payment_order/payment_order_dokos.js",),
		"Purchase Invoice": (
			"purchase_invoice/purchase_invoice_dokos.js",
			"accounts/trade_bill_from_invoice.js",
		),
		"Sales Invoice": ("accounts/trade_bill_from_invoice.js",),
		"France Tax Declaration Preparation": ("regional/france/declaration_controls.js",),
		"France Intra-EU Declaration": ("regional/france/declaration_controls.js",),
		"Customize Form": ("customize_form_precision.js",),
	}

	def test_dokos_doctype_js_entries_are_kept(self):
		from frappe.desk.form.meta import get_code_files_via_hooks

		for doctype, scripts in self.DOKOS_DOCTYPE_JS.items():
			files = get_code_files_via_hooks("doctype_js", doctype)
			for script in scripts:
				with self.subTest(doctype=doctype, script=script):
					self.assertTrue(
						any(f.endswith(script) for f in files),
						f"the {doctype} form no longer loads {script}",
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


# @dokos: distributions Dodock declares; erpnext must not pin them a second time
PROVIDED_BY_DODOCK = frozenset({"googlemaps", "pycountry"})


class TestDokosPyprojectDependencies(ERPNextTestSuite):
	"""@dokos: pyproject.toml's dependency list is a marker-less clobber hotspot.

	Dokos adds third-party runtime dependencies upstream ERPNext does not ship
	(``ofxtools``, ``sepaxml``, ``schwifty``) and deliberately leaves out the ones
	Dodock already provides (``googlemaps``, ``pycountry``): a second pin conflicts
	with Dodock's and breaks the install. A port that touches a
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

	def test_dodock_dependencies_not_redeclared(self):
		# @dokos: these are shipped by Dodock (frappe/pyproject.toml); erpnext keeps them
		# commented out on purpose. A second pin conflicts with Dodock's and the install fails.
		declared = {self._distribution(d) for d in self._dependencies()}
		redeclared = sorted(PROVIDED_BY_DODOCK & declared)
		self.assertEqual(
			redeclared,
			[],
			f"re-declared in erpnext/pyproject.toml but already provided by Dodock: {redeclared}",
		)


class TestDokosPackageJsonIntegrity(ERPNextTestSuite):
	"""@dokos: the root package.json is a marker-less clobber hotspot (JSON takes no comment).

	Dokos ships a second Vite app, ``cashflow/`` (the treasury / cash-flow-forecast widget),
	that the root ``postinstall`` and ``build`` scripts must install and build next to
	``banking/``; and the package metadata names Dodock / Dokos SAS, not Frappe. A port that
	adds a script re-imports upstream's whole file: PR #59276 (MR !12008, which only meant to
	add ``test:js``) dropped the cashflow steps, so ``bench build`` stopped shipping the
	forecast widget, and restored Frappe's metadata. Same clobber pattern as
	TestDokosPyprojectDependencies."""

	def _package(self) -> dict:
		import json
		import os

		path = os.path.join(os.path.dirname(frappe.get_app_path("erpnext")), "package.json")
		with open(path) as f:
			return json.load(f)

	def test_cashflow_app_is_installed_and_built(self):
		scripts = self._package()["scripts"]
		# PR #63053 (MR !14404) dropped both again when it added upstream's islands app.
		# The Payments Hub is no longer a Vite app of its own: it is a Frappe UI page island,
		# built by framework from erpnext/accounts/page/payments_hub.
		for app in ("cashflow",):
			for script in ("postinstall", "build"):
				with self.subTest(app=app, script=script):
					self.assertIn(
						f"cd ../{app}",
						scripts.get(script, ""),
						f"package.json `{script}` no longer covers the @dokos {app} app "
						"(bench build would stop shipping it)",
					)

	def test_package_metadata_stays_dokos(self):
		package = self._package()
		self.assertIn("Dodock", package["description"])
		self.assertIn("gitlab.com/dokos/dokos", package["repository"]["url"])
		self.assertEqual(package["author"], "Dokos SAS")


class TestDokosBootstrapIsSharedSetup(ERPNextTestSuite):
	"""The test bootstrap runs inside ``ImpactMapRecorder.shared_setup()``.

	Its records are created once and kept for every later test file. Outside the block, the
	test impact map ties the code that creates them (company.py, fiscal_year.py...) to the
	first test file that imported ``erpnext/tests/utils.py`` only, and a change there would
	select too few tests.
	"""

	def test_bootstrap_call_is_inside_shared_setup(self):
		import ast

		import erpnext.tests.utils as utils

		with open(utils.__file__, encoding="utf-8") as f:
			tree = ast.parse(f.read())
		blocks = [
			node
			for node in tree.body
			if isinstance(node, ast.With)
			and ast.unparse(node.items[0].context_expr) == "ImpactMapRecorder.shared_setup()"
		]
		calls = [ast.unparse(node) for block in blocks for node in block.body]
		self.assertIn("BootStrapTestData()", calls)
		bare = [n for n in tree.body if isinstance(n, ast.Expr) and ast.unparse(n) == "BootStrapTestData()"]
		self.assertEqual(bare, [], "BootStrapTestData() also runs outside shared_setup()")
