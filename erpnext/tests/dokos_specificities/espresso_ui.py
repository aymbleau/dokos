# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — shared Espresso layer for the desk components.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.

Every Dokos desk component draws through one façade (``erpnext.dokos.ui``, in
``public/js/utils/dokos_ui.js``) and one stylesheet (``public/scss/dokos/_espresso.scss``). The
component files are byte-identical across ``develop`` and ``v5-dev``; only those two files differ.
That arrangement fails silently in three ways, each asserted here from disk:

- a component calls a façade entry the façade does not provide (a branch whose façade is behind):
  the component throws at render time and, wrapped in a try/catch, shows nothing;
- an upstream port appends at the bundle tail and drops the façade / stylesheet import (the
  erpnext.bundle.js tail has been overwritten four times — ``project_bundle_import_clobber``);
- a migrated component slides back to the legacy colour variables (``--text-muted``,
  ``--border-color``…) or a hard-coded colour, which do not follow the Espresso dark theme.
"""

import os
import re
from typing import ClassVar

import frappe

from erpnext.tests.utils import ERPNextTestSuite

_FACADE_CALL = re.compile(r"erpnext\.dokos\.ui\s*\.\s*(\w+)")
_LEGACY_VAR = re.compile(
	r"var\(\s*--(text-muted|text-color|text-light|border-color|fg-color|bg-color|card-bg|"
	r"control-bg|subtle-fg|bg-light-gray|bg-beige)\b"
)
_HEX = re.compile(r"(?<![\w&])#[0-9a-fA-F]{3,8}\b")
# The ink hue scale is NOT the same across branches: develop runs 1-10 with `-3` a pale tint
# (200) and the text step at 7; v5 ships 1-3 with `-3` the dark text colour. A direct
# `--ink-red-3` is therefore pale text on develop and `--ink-red-7` is transparent on v5.
# Components must go through --dk-ink-{hue} / --dk-tone-{hue}, which resolve per branch.
_INK_HUE_STEP = re.compile(r"--ink-(?:red|green|amber|blue|orange|violet)-\d+")


def _app_path(*parts: str) -> str:
	return frappe.get_app_path("erpnext", *parts)


def _read(*parts: str) -> str:
	return frappe.read_file(_app_path(*parts)) or ""


class TestDokosEspressoUI(ERPNextTestSuite):
	# @dokos: component stylesheets already migrated onto the Espresso layer. Each phase of the
	# migration adds its files here; from then on they may not use a legacy colour variable or
	# a hex literal again (comments are stripped before matching).
	MIGRATED_STYLESHEETS: ClassVar[list[str]] = [
		"public/scss/dokos/_espresso.scss",
		"public/scss/payment_entry.scss",
		"public/scss/journal_entry.scss",
		"public/scss/payment_collection.scss",
		"public/scss/supply_coverage.scss",
		"public/scss/item/item_pricing_dashboard.scss",
		"public/scss/item/party_item_manager.scss",
		"public/scss/quick_payment_panel.scss",
		"public/js/bank_reconciliation_manager/bank_reconciliation_manager.scss",
		"accounts/doctype/subscription/subscription.css",
		"public/scss/manufacturing/work_order_operator_dashboard.scss",
		"public/scss/manufacturing/bom_definition_vs_actual.scss",
		"public/scss/project/project_task_manager.scss",
		"public/scss/project/project_dashboard.scss",
		"public/scss/vat_configuration_tool.scss",
		"public/scss/booking_credit_dashboard.scss",
		"public/scss/quality_management/quality_goal.scss",
		"public/scss/quality_management/quality_procedure.scss",
		"public/js/projects/pm/ProjectManagementView.scss",
		"public/js/projects/pm/ProjectManagementPlan.scss",
		"public/js/projects/pm/ProjectManagementLog.scss",
		"public/js/projects/pm/ProjectManagementPlanMobile.scss",
	]

	def test_facade_covers_every_call_site(self):
		facade = _read("public", "js", "utils", "dokos_ui.js")
		body = facade.split("erpnext.dokos.ui = {", 1)
		self.assertEqual(len(body), 2, "dokos_ui.js no longer defines erpnext.dokos.ui")
		provided = set()
		for line in body[1].splitlines():
			if line.lstrip().startswith("}"):
				break
			match = re.match(r"\s*(\w+)\s*[:,]", line)
			if match:
				provided.add(match.group(1))
		self.assertIn("status_theme", provided)

		missing = {}
		root = _app_path()
		for dirpath, dirnames, filenames in os.walk(root):
			dirnames[:] = [d for d in dirnames if d not in ("node_modules", "dist", "cashflow", "banking")]
			for filename in filenames:
				if not filename.endswith((".js", ".vue", ".html")) or filename == "dokos_ui.js":
					continue
				path = os.path.join(dirpath, filename)
				with open(path, encoding="utf-8", errors="ignore") as f:
					content = f.read()
				# comments mention the façade in prose ("erpnext.dokos.ui. Every …"); only code counts
				code = re.sub(r"/\*.*?\*/", "", content, flags=re.S)
				code = re.sub(r"(?m)(^|[^:\\])//.*$", r"\1", code)
				used = set(_FACADE_CALL.findall(code)) - provided
				# `.html` twins hang off a provided builder (`ui.pill.html`), not off `ui` itself
				if used:
					missing[os.path.relpath(path, root)] = sorted(used)
		self.assertFalse(
			missing,
			f"components call erpnext.dokos.ui entries that dokos_ui.js does not provide: {missing} "
			"— add them to the façade (on EVERY branch) before using them",
		)

	def test_bundles_load_the_shared_layer(self):
		js_bundle = _read("public", "js", "erpnext.bundle.js")
		self.assertRegex(
			js_bundle,
			r'(?m)^import "\./utils/dokos_ui\.js";',
			"erpnext.bundle.js no longer imports the erpnext.dokos.ui façade — every Dokos panel "
			"renders blank without it (bundle-tail clobber, see project_bundle_import_clobber)",
		)

		scss_bundle = _read("public", "scss", "erpnext.bundle.scss")
		imports = re.findall(r'(?m)^@import "([^"]+)";', scss_bundle)
		self.assertIn("./dokos/espresso", imports, "erpnext.bundle.scss dropped the shared Espresso layer")
		# the alias layer must precede the component sheets that read --dk-* (custom properties
		# resolve at use time, so this is about keeping the file readable, not cascade order —
		# but a port that moves it to the tail usually drops it next)
		first_component = imports.index("./quick_payment_panel")
		self.assertLess(imports.index("./dokos/espresso"), first_component)

	def test_migrated_stylesheets_stay_on_espresso_tokens(self):
		offences = {}
		for rel in self.MIGRATED_STYLESHEETS:
			content = _read(*rel.split("/"))
			self.assertTrue(content, f"{rel} is missing")
			code = re.sub(r"/\*.*?\*/", "", content, flags=re.S)
			code = re.sub(r"(?m)//.*$", "", code)
			found = set(_LEGACY_VAR.findall(code)) | set(_HEX.findall(code))
			if not rel.endswith("dokos/_espresso.scss"):
				found |= set(_INK_HUE_STEP.findall(code))
			found = sorted(found)
			if found:
				offences[rel] = found
		self.assertFalse(
			offences,
			f"migrated stylesheets use legacy colour variables or hex literals: {offences} — use "
			"the --dk-* aliases or the Espresso --ink-*/--surface-*/--outline-* tokens",
		)

	def test_status_map_covers_the_documented_themes(self):
		# The façade's status map is the single source of truth for pill / bar / dot colours.
		# Pin the decisions the design review made explicitly, so a drive-by edit to the map
		# that re-introduces the old inconsistencies (draft in red, in-progress in orange) fails.
		facade = _read("public", "js", "utils", "dokos_ui.js")
		block = facade.split("const STATUS_THEMES = {", 1)[1].split("};", 1)[0]
		themes = {}
		for theme, body in re.findall(r"(\w+):\s*\[(.*?)\]", block, flags=re.S):
			for status in re.findall(r'"([^"]+)"', body):
				self.assertNotIn(status, themes, f"status {status!r} mapped twice")
				themes[status] = theme
		self.assertEqual(themes.get("draft"), "gray")
		self.assertEqual(themes.get("in process"), "blue")
		self.assertEqual(themes.get("working"), "blue")
		self.assertEqual(themes.get("material transferred"), "blue")
		self.assertEqual(themes.get("partially paid"), "amber")
		self.assertEqual(themes.get("paid"), "green")
		self.assertEqual(themes.get("overdue"), "red")
