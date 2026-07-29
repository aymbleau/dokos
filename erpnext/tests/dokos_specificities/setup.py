# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — setup (removed transaction deletion record, default UOM,
default-warehouse lookup, Company regional validation).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import ast
import inspect
import textwrap

import frappe

from erpnext.tests.utils import ERPNextTestSuite


def is_translation_call(func) -> bool:
	"""True for ``_(...)`` / ``frappe._(...)`` call targets."""
	return (isinstance(func, ast.Name) and func.id == "_") or (
		isinstance(func, ast.Attribute) and func.attr == "_"
	)


def untranslated_string_literals(node) -> set[str]:
	"""Return every string literal under `node` that is *not* an argument of a translation call."""
	translated = {
		id(arg)
		for child in ast.walk(node)
		if isinstance(child, ast.Call) and is_translation_call(child.func)
		for arg in child.args
		if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
	}
	return {
		child.value
		for child in ast.walk(node)
		if isinstance(child, ast.Constant) and isinstance(child.value, str) and id(child) not in translated
	}


def iter_hook_strings(value):
	"""Yield every string reachable from a hooks.py value (str / list / tuple / dict)."""
	if isinstance(value, str):
		yield value
	elif isinstance(value, dict):
		for item in value.values():
			yield from iter_hook_strings(item)
	elif isinstance(value, list | tuple | set | frozenset):
		for item in value:
			yield from iter_hook_strings(item)


class TestDokosTransactionDeletionRecordRemoved(ERPNextTestSuite):
	"""@dokos: the "Transaction Deletion Record" doctype is *deliberately removed* from
	Dokos (commit cdba81bb4d "remove transaction deletion record file from Dokos"; the
	controller, doctype JSON and the StatusUpdater hook entry in status_updater.py were all
	dropped, the latter left as a ``# @dokos`` comment).

	The Setup/Utilities/Templates/Regional Postgres query-builder port (PR #56134) -- while
	legitimately porting raw SQL to the query builder -- was written against a standard
	ERPNext base and resurrected the feature (mode A, reverse drop):

	- it re-created ``transaction_deletion_record.py`` (1127 lines, no JSON / no ``__init__``,
	  so a dead orphan), and
	- it added a live ``frappe.db.delete("Transaction Deletion Record", {"company": ...})``
	  to ``Company.on_trash``. Since the table does not exist in Dokos, deleting *any*
	  company raises ``ProgrammingError: table "tabTransaction Deletion Record" does not
	  exist`` -- a hard crash, only on the fork."""

	def test_company_on_trash_does_not_delete_transaction_deletion_record(self):
		# mode A (reverse drop): the upstream delete-call targets a table Dokos doesn't have.
		from erpnext.setup.doctype.company.company import Company

		source = inspect.getsource(Company.on_trash)
		code_lines = [line.split("#", 1)[0] for line in source.splitlines()]
		self.assertNotIn(
			'frappe.db.delete("Transaction Deletion Record"',
			"\n".join(code_lines),
			"@dokos: Company.on_trash must not delete the removed 'Transaction Deletion Record' "
			"doctype -- the table does not exist in Dokos and the delete raises on every company "
			"deletion (see commit cdba81bb4d).",
		)

	def test_hooks_do_not_reference_transaction_deletion_record(self):
		# mode A (reverse drop), 3rd hit — PR #57352 (upstream company-restriction follow-up)
		# turned `doc_events["*"]["validate"]` from a string into a list and, copying the
		# upstream list wholesale, added
		# `transaction_deletion_record.check_for_running_deletion_job`. `doc_events["*"]`
		# resolves on *every* document validate, so with the module removed from Dokos this
		# raises ModuleNotFoundError on saving anything at all — the site is unusable and even
		# test discovery dies. Nothing under `erpnext/hooks.py` may name the removed module.
		from erpnext import hooks

		offenders = [
			f"{hook_name} -> {value}"
			for hook_name, value in vars(hooks).items()
			if not hook_name.startswith("__")
			for value in iter_hook_strings(value)
			if "transaction_deletion_record" in value
		]
		self.assertEqual(
			offenders,
			[],
			"@dokos: hooks.py must not reference the removed 'Transaction Deletion Record' "
			f"module (commit cdba81bb4d) — found {offenders}",
		)

	def test_doc_events_handlers_are_importable(self):
		# generalisation of the above: any hook handler pointing at a module Dokos removed
		# (or a function a refactor renamed) only fails at runtime. `doc_events` is the worst
		# offender because the "*" bucket runs on every save, so resolve them all up front.
		from erpnext import hooks

		for doctype, events in hooks.doc_events.items():
			for event, handlers in events.items():
				for handler in iter_hook_strings(handlers):
					with self.subTest(doctype=doctype, event=event, handler=handler):
						try:
							target = frappe.get_attr(handler)
						except Exception as e:
							target = None
							reason = f"{type(e).__name__}: {e}"
						else:
							reason = "not callable"
						self.assertTrue(
							callable(target),
							f"doc_events[{doctype!r}][{event!r}] -> {handler} does not resolve ({reason})",
						)

	def test_transaction_deletion_record_controller_stays_removed(self):
		# re-introduction guard: the orphan controller file must not come back.
		import os

		path = frappe.get_app_path(
			"erpnext", "setup", "doctype", "transaction_deletion_record", "transaction_deletion_record.py"
		)
		self.assertFalse(
			os.path.exists(path),
			"@dokos: the 'Transaction Deletion Record' controller is removed in Dokos (commit "
			"cdba81bb4d); an upstream port re-introduced it as a dead orphan. Do not restore it.",
		)


class TestDokosSetupDefaults(ERPNextTestSuite):
	"""@dokos (issue #669): Dokos seeds "Unit" ("Unité" in French) as the default stock UOM
	on new sites, where upstream ERPNext seeds "Nos" ("N°" in French). The value is a bare
	string literal in two setup paths, with no marker of its own on the assignment target —
	an upstream re-import of either file reverts it silently, and nothing at runtime would
	notice until someone creates a site."""

	def test_default_stock_uom_on_new_sites_is_unit(self):
		from erpnext.setup.setup_wizard.operations import defaults_setup, install_fixtures

		for func in (install_fixtures.update_stock_settings, defaults_setup.set_default_settings):
			with self.subTest(setup_path=func.__qualname__):
				code = "\n".join(line.split("#", 1)[0] for line in inspect.getsource(func).splitlines())
				self.assertIn(
					'stock_settings.stock_uom = "Unit"',
					code,
					f"@dokos: {func.__qualname__} must seed Stock Settings.stock_uom with "
					'"Unit" (issue #669); upstream uses "Nos".',
				)

	def test_unit_uom_is_shipped_by_the_uom_fixture(self):
		# the default above is only reachable if the fixture actually creates the UOM.
		import json

		with open(
			frappe.get_app_path("erpnext", "setup", "setup_wizard", "data", "uom_data.json")
		) as fixture:
			uoms = json.load(fixture)

		self.assertIn(
			"Unit",
			[uom.get("uom_name") for uom in uoms],
			'@dokos: uom_data.json must ship the "Unit" UOM — it is the default stock UOM '
			"seeded on new sites (issue #669).",
		)


class TestDokosDefaultWarehouseLookup(ERPNextTestSuite):
	"""@dokos: whoever seeds the *default warehouse* must resolve it by the canonical "Stores" name
	as well as the session translation (commit 6431aaf1ce, "translate non-translated fixtures"),
	where upstream uses the module-level identity ``_``.

	Upstream PR #57392 made ``Company.create_default_warehouses`` store the canonical English
	``warehouse_name`` and updated every sibling lookup (``defaults_setup``, ``item.py``,
	``tests/utils``) — but not the Dokos one, because in Dokos it does not look like the others
	(mode B, silent): on a fresh non-English site the lookup misses the freshly created English
	"Stores" warehouse and the site is left with no default warehouse at all.

	Upstream then reverted #57392 (PR #57410), so warehouses are created translated again. Since
	upstream flip-flops on the convention, the lookup must match *either* name — the canonical one
	and the session translation — and resolve whichever created the site's warehouses.

	Upstream #57571 moved the field itself off Stock Settings onto Company, so the seeding — and
	this guard with it — now lives in ``Company.create_default_warehouses``. The port re-introduced
	the bare ``_("Stores")`` lookup there; it must go through ``item.get_stores_warehouse`` (see
	:class:`TestDokosStoresWarehouseHelper`)."""

	def test_company_default_warehouse_lookup_matches_the_canonical_name(self):
		from erpnext.setup.doctype.company import company

		tree = ast.parse(textwrap.dedent(inspect.getsource(company.Company.create_default_warehouses)))
		called = {
			node.func.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
		}

		self.assertIn(
			"get_stores_warehouse",
			called,
			"@dokos: Company.create_default_warehouses must seed default_warehouse through "
			'item.get_stores_warehouse, which matches the canonical "Stores" name as well as the '
			"session translation — upstream keeps changing which one it stores (#57392 canonical, "
			"#57410 translated again), so a translation-only lookup silently resolves to nothing on "
			"every company whose warehouses were created in another language.",
		)

	def test_stock_settings_no_longer_carries_the_warehouse_defaults(self):
		# The specificity moved to Company with upstream #57571; if the field ever comes back to
		# Stock Settings, its lookup needs the same canonical-name treatment as the Company one.
		# Read the source JSON, not the meta: on a site that has not migrated yet the cached meta
		# still carries the removed field and would fail this for the wrong reason.
		import json

		with open(
			frappe.get_app_path("erpnext", "stock", "doctype", "stock_settings", "stock_settings.json")
		) as definition:
			fieldnames = {field.get("fieldname") for field in json.load(definition).get("fields", [])}

		self.assertNotIn(
			"default_warehouse",
			fieldnames,
			"Stock Settings.default_warehouse is back — restore the canonical-name lookup guard on "
			"install_fixtures.update_stock_settings alongside the Company one.",
		)


class TestDokosCompanyRegionalValidation(ERPNextTestSuite):
	"""@dokos: ``Company.validate_inventory_account_settings`` ends by setting ``frappe.flags.company``
	and calling the regionally-overridable ``regional_validation`` hook (commits c3973fe88f0 /
	0a3bd0962d6). Upstream has no regional Company validation at all, so the two lines sit —
	untagged, historically — at the *tail* of an upstream method.

	Upstream #57571 appended ``validate_warehouses`` right after them and swallowed both (mode A,
	tail clobber): ``regional_validation`` stayed defined but lost its only caller, so every
	country-specific Company check silently stopped running. No ``@dokos`` marker was dropped, so
	the marker-count diff was clean — hence this structural guard.

	``frappe.flags.company`` matters as much as the call: ``erpnext.allow_regional`` resolves the
	region from it, and without it ``get_region`` falls back to the session country."""

	def test_validate_inventory_account_settings_dispatches_to_regional_validation(self):
		from erpnext.setup.doctype.company import company

		self.assertTrue(
			callable(getattr(company, "regional_validation", None)),
			"@dokos: company.regional_validation must exist — it is the extension point for "
			"country-specific Company validation.",
		)

		tree = ast.parse(
			textwrap.dedent(inspect.getsource(company.Company.validate_inventory_account_settings))
		)

		called = {
			node.func.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
		}
		self.assertIn(
			"regional_validation",
			called,
			"@dokos: Company.validate_inventory_account_settings must call regional_validation — "
			"without it the hook keeps its definition but loses its only caller and every "
			"country-specific Company check silently stops running.",
		)

		flag_assignments = [
			node
			for node in ast.walk(tree)
			if isinstance(node, ast.Assign)
			and any(
				isinstance(target, ast.Attribute)
				and target.attr == "company"
				and isinstance(target.value, ast.Attribute)
				and target.value.attr == "flags"
				for target in node.targets
			)
		]
		self.assertTrue(
			flag_assignments,
			"@dokos: Company.validate_inventory_account_settings must set frappe.flags.company "
			"before dispatching — erpnext.allow_regional resolves the region from that flag, so "
			"without it get_region falls back to the session country and the wrong override runs.",
		)


class TestDokosStoresWarehouseHelper(ERPNextTestSuite):
	"""@dokos: ``item.get_stores_warehouse`` matches the canonical "Stores" name first and the
	session translation second.

	It came from upstream #57392 and was dropped by that PR's revert (#57410), which restored
	translated ``warehouse_name``s in ``Company.create_default_warehouses``. Dokos keeps it: the
	``{"warehouse_name": _("Stores")}`` lookup it replaces only resolves when the *reading* session
	speaks the language the warehouse was *created* in, so on a French site every English-session
	caller (background job, API, Administrator with another language) silently finds no warehouse
	and opening stock lands nowhere.

	A future upstream sync of item.py must keep the helper and both of its call sites."""

	def test_opening_stock_lookups_go_through_get_stores_warehouse(self):
		from erpnext.stock.doctype.item import item

		self.assertTrue(
			callable(getattr(item, "get_stores_warehouse", None)),
			"@dokos: item.get_stores_warehouse must exist — it resolves the Stores warehouse whatever "
			"the language it was created in (upstream dropped it with the #57392 revert).",
		)

		literals = untranslated_string_literals(
			ast.parse(textwrap.dedent(inspect.getsource(item.get_stores_warehouse)))
		)
		self.assertIn(
			"Stores",
			literals,
			'@dokos: get_stores_warehouse must try the canonical "Stores" name, not only the session '
			"translation.",
		)

		for func in (item.Item.set_opening_stock, item.get_default_warehouse_for_opening_stock):
			tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
			called = {
				node.func.id
				for node in ast.walk(tree)
				if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
			}
			self.assertIn(
				"get_stores_warehouse",
				called,
				f"@dokos: {func.__qualname__} must resolve the Stores warehouse through "
				"get_stores_warehouse — a bare translated lookup misses the warehouse whenever the "
				"reading session's language differs from the one that created it.",
			)
