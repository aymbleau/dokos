# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — setup (removed transaction deletion record, default UOM).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

import frappe

from erpnext.tests.utils import ERPNextTestSuite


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
