# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Journal Entry ledger UX layer.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.

The @dokos entry screen for Journal Entry lives in a PARALLEL UI mounted on a leading
"Data Entry" tab, plus a handful of fields added to two upstream template doctypes. None of
that leaves a marker inside a ``.json`` — a form-builder save or an upstream doctype
re-import silently drops it (``project_upstream_port_doctype_clobber``,
``project_pr57124_pappers_field_order_clobber``).

Every assertion here reads the JSON **from disk**, not through ``frappe.get_meta``: a
meta-based guard stays green on a site that has not migrated yet, so it would not catch the
clobber until long after the port landed (``project_pr57263_proforma_formbuilder_clobber``).

Field ORDER is asserted, not just presence: a re-import that keeps a field but drops it from
``field_order`` renders it in the wrong place (or, for the mount point, breaks the tab
layout entirely) while a presence-only check stays green.
"""

import json
import re

import frappe

from erpnext.tests.utils import ERPNextTestSuite


def _doctype_schema(module: str, doctype: str) -> dict:
	path = frappe.get_app_path("erpnext", module, "doctype", doctype, f"{doctype}.json")
	with open(path) as f:
		return json.load(f)


def _fields_by_name(schema: dict) -> dict:
	return {f["fieldname"]: f for f in schema.get("fields", [])}


class TestDokosJournalEntryLedgerUX(ERPNextTestSuite):
	"""@dokos: the Journal Entry data-entry overlay — its mount point, its wiring and the
	template fields it reads. All of it is marker-less inside the doctype JSONs."""

	def test_journal_entry_mounts_the_ux_tab_first(self):
		# The overlay renders into `je_ux_html`. `details_tab` is NOT optional: without it
		# every native field up to `more_info_tab` would fall into the "Data Entry" tab.
		schema = _doctype_schema("accounts", "journal_entry")
		self.assertEqual(
			schema["field_order"][:3],
			["je_ux_tab", "je_ux_html", "details_tab"],
			"the @dokos Journal Entry UX mount point was dropped or reordered in field_order",
		)

		fields = _fields_by_name(schema)
		for fieldname, fieldtype in (
			("je_ux_tab", "Tab Break"),
			("je_ux_html", "HTML"),
			("details_tab", "Tab Break"),
		):
			self.assertIn(fieldname, fields, f"@dokos field {fieldname} dropped from journal_entry.json")
			self.assertEqual(
				fields[fieldname]["fieldtype"],
				fieldtype,
				f"@dokos field {fieldname} changed fieldtype",
			)

		# Frappe prepends the form dashboard to the FIRST tab unless a Tab Break claims it
		# (frappe/public/js/frappe/form/form.js, `show_dashboard`). Without this key the
		# Connections block lands on top of the entry screen (dokos/dokos#703). It is a single
		# marker-less JSON key — exactly what a form-builder re-export drops.
		self.assertEqual(
			fields["details_tab"].get("show_dashboard"),
			1,
			"@dokos show_dashboard dropped from details_tab: the Connections block moves back "
			"to the top of the Data Entry tab",
		)

	def test_journal_entry_account_keeps_project_in_field_order(self):
		# `project` was present in `fields` but missing from `field_order`, so Frappe appended
		# it at the very end of the row form, outside the Accounting Dimensions section where
		# cost_center sits (the template child doctype places it correctly).
		schema = _doctype_schema("accounts", "journal_entry_account")
		order = schema["field_order"]
		self.assertIn("project", order, "project dropped from journal_entry_account field_order")
		self.assertIn("accounting_dimensions_section", order)
		self.assertGreater(
			order.index("project"),
			order.index("accounting_dimensions_section"),
			"project must stay inside the Accounting Dimensions section",
		)

	def test_journal_entry_template_keeps_gallery_fields(self):
		# The template gallery reads these; without them every card renders bare.
		schema = _doctype_schema("accounts", "journal_entry_template")
		fields = _fields_by_name(schema)
		order = schema["field_order"]
		for fieldname, fieldtype in (
			("description", "Small Text"),
			("icon", "Icon"),
			("color", "Color"),
		):
			self.assertIn(fieldname, fields, f"@dokos gallery field {fieldname} dropped from the template")
			self.assertEqual(fields[fieldname]["fieldtype"], fieldtype)
			self.assertIn(
				fieldname,
				order,
				f"@dokos gallery field {fieldname} survives in fields but was dropped from field_order",
			)

	def test_journal_entry_template_account_keeps_default_amounts(self):
		# from_template maps these onto debit_in_account_currency / credit_in_account_currency.
		schema = _doctype_schema("accounts", "journal_entry_template_account")
		fields = _fields_by_name(schema)
		order = schema["field_order"]
		for fieldname, fieldtype in (
			("default_debit", "Currency"),
			("default_credit", "Currency"),
			("user_remark", "Small Text"),
		):
			self.assertIn(fieldname, fields, f"@dokos template field {fieldname} dropped")
			self.assertEqual(fields[fieldname]["fieldtype"], fieldtype)
			self.assertIn(
				fieldname,
				order,
				f"@dokos template field {fieldname} survives in fields but was dropped from field_order",
			)

	def test_ledger_overlay_is_wired(self):
		# The overlay is a NEW file wired through doctype_js, so it survives upstream ports of
		# journal_entry.js untouched — but only while the hook and the bundle import stay.
		from erpnext import hooks

		# Order matters: the façade defines erpnext.dokos.je_ui, which the overlay calls while
		# rendering. Loading it second would leave the screen blank — and silently, since
		# render() is wrapped in a try/catch.
		self.assertEqual(
			hooks.doctype_js.get("Journal Entry"),
			[
				"public/js/accounts/journal_entry_ledger_ui.js",
				"public/js/accounts/journal_entry_ledger.js",
			],
			"the @dokos Journal Entry ledger overlay was unhooked from doctype_js, or the façade "
			"no longer loads before it",
		)

		overlay = frappe.read_file(
			frappe.get_app_path("erpnext", "public", "js", "accounts", "journal_entry_ledger.js")
		)
		self.assertIn(
			"erpnext.dokos.JournalEntryLedger = class",
			overlay,
			"journal_entry_ledger.js no longer defines erpnext.dokos.JournalEntryLedger",
		)
		# A doctype_js file is a classic script: a top-level `const` lands in the global lexical
		# scope and a duplicate declaration anywhere on the page kills both scripts.
		for line in overlay.splitlines():
			self.assertFalse(
				line.startswith(("const ", "let ", "var ")),
				f"module-scope binding in a doctype_js file leaks into global scope: {line!r}",
			)

		bundle = frappe.read_file(frappe.get_app_path("erpnext", "public", "scss", "erpnext.bundle.scss"))
		self.assertIn(
			'@import "./journal_entry"',
			bundle,
			"the @dokos journal_entry.scss import was dropped from erpnext.bundle.scss",
		)

	def test_facade_covers_every_call_site(self):
		# The overlay is byte-identical on `develop` and on `v5-dev`; only the façade differs
		# (a delegation to the Espresso components here, a hand-rolled implementation there).
		# So a primitive used by the overlay but missing from the façade is a screen that
		# renders BLANK — silently, since render() is wrapped in a try/catch. Assert the
		# inclusion mechanically instead of trusting a header comment.
		def _read(name):
			return frappe.read_file(frappe.get_app_path("erpnext", "public", "js", "accounts", name))

		overlay = _read("journal_entry_ledger.js")
		facade = _read("journal_entry_ledger_ui.js")

		# The overlay chains across lines (`erpnext.dokos.je_ui\n\t.badge({...})`), so the
		# separator has to tolerate whitespace or half the call sites go unseen.
		used = set(re.findall(r"erpnext\.dokos\.je_ui\s*\.\s*(\w+)", overlay))
		self.assertTrue(used, "no je_ui call site found — did the overlay stop using the façade?")

		# Read the keys out of the `erpnext.dokos.je_ui = {...}` literal itself. The develop
		# façade writes `name: (opts) => ...`, the v5-dev one uses shorthand `name,` for the
		# primitives it defines as local functions — this test ships to both branches.
		body = facade.split("erpnext.dokos.je_ui = {", 1)
		self.assertEqual(len(body), 2, "journal_entry_ledger_ui.js no longer defines erpnext.dokos.je_ui")
		provided = set()
		for line in body[1].splitlines():
			if line.lstrip().startswith("}"):
				break
			match = re.match(r"\s*(\w+)\s*[:,]", line)
			if match:
				provided.add(match.group(1))
		missing = sorted(used - provided)
		self.assertFalse(
			missing,
			f"journal_entry_ledger.js calls je_ui.{missing} but journal_entry_ledger_ui.js does "
			"not provide it — add the primitive to the façade (on EVERY branch) before using it",
		)

	def test_template_lines_are_fetched_through_the_parent_permission(self):
		# `Journal Entry Template Account` is a child table with no permission rows: queried
		# on its own, reportview checks it against itself and only Administrator passes
		# ("Insufficient Permission"). `parent_doctype` makes the check use the template's
		# roles. `parent:` is NOT the same kwarg — DatabaseQuery.execute() rejects it (TypeError).
		overlay = frappe.read_file(
			frappe.get_app_path("erpnext", "public", "js", "accounts", "journal_entry_ledger.js")
		)
		call = overlay.split('.get_list("Journal Entry Template Account", {', 1)
		self.assertEqual(len(call), 2, "the ledger no longer fetches Journal Entry Template Account rows")
		args = call[1].split("})", 1)[0]
		self.assertIn('parent_doctype: "Journal Entry Template"', args)
		self.assertNotRegex(args, r'(?m)^\s*parent:\s*"Journal Entry Template"')

	def test_accounts_roles_can_read_template_lines(self):
		from frappe.desk.reportview import execute

		for role in ("Accounts User", "Accounts Manager"):
			user = f"je-template-{role.lower().replace(' ', '-')}@example.com"
			if not frappe.db.exists("User", user):
				frappe.get_doc(
					{"doctype": "User", "email": user, "first_name": role, "send_welcome_email": 0}
				).insert(ignore_permissions=True)
			frappe.get_doc("User", user).add_roles(role)

			with self.set_user(user):
				execute(
					"Journal Entry Template Account",
					parent_doctype="Journal Entry Template",
					fields=["parent", "account"],
					filters={"parenttype": "Journal Entry Template"},
					limit=1,
				)
				with self.assertRaises(frappe.PermissionError):
					execute("Journal Entry Template Account", fields=["parent"], limit=1)
