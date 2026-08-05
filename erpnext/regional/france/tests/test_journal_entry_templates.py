# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import re

import frappe

from erpnext.regional.france.journal_entry_templates import (
	GroupAccountError,
	build_context,
	create_default_journal_entry_templates,
	get_default_journal_entry_templates,
	make_journal_entry_template,
	resolve_or_create_account,
)
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test French Company 3"

# The two accounts the PCG chart does NOT carry: they come from country_wise_tax.json via
# Company.create_default_tax_template(), which runs after install_country_fixtures().
TAX_SETUP_ACCOUNTS = {"445720", "445620"}


class TestFrenchJournalEntryTemplates(ERPNextTestSuite):
	def setUp(self):
		super().setUp()
		create_company(
			company_name=COMPANY,
			country="France",
			currency="EUR",
			chart_of_accounts="Plan Comptable Général",
		)
		frappe.flags.country = "France"
		self.abbr = frappe.db.get_value("Company", COMPANY, "abbr")

	def tearDown(self):
		clear_france_regional_settings()
		super().tearDown()

	# The enqueue in regional.france.setup is deliberately NOT exercised here:
	# `enqueue_after_commit=True` defers to the commit hook and the suite rolls back, so the
	# job would never fire and every assertion below would pass vacuously.
	def _seed(self, **kwargs):
		return create_default_journal_entry_templates(COMPANY, **kwargs)

	def _templates(self):
		return frappe.get_all(
			"Journal Entry Template",
			filters={"company": COMPANY},
			fields=["name", "template_title", "modified", "accounting_journal", "voucher_type"],
		)

	def test_seeds_twenty_scoped_templates(self):
		specs = get_default_journal_entry_templates()
		self.assertEqual(len(specs), 20)

		result = self._seed()
		self.assertEqual(result["skipped"], [])

		templates = self._templates()
		self.assertEqual(len(templates), 20)
		for template in templates:
			# template_title is the autoname AND globally unique, so it must be company-scoped.
			self.assertTrue(
				template.template_title.endswith(f" - {self.abbr}"),
				f"{template.template_title} is not scoped to the company",
			)

	def test_is_idempotent(self):
		self._seed()
		before = {t.name: t.modified for t in self._templates()}

		result = self._seed()
		self.assertEqual(result["created"], [])
		self.assertEqual(len(result["existing"]), 20)

		after = {t.name: t.modified for t in self._templates()}
		# Comparing counts alone would stay green even if the second run rewrote every row.
		self.assertEqual(before, after)

	def test_spec_accounts_exist_in_the_chart(self):
		"""The create-if-missing path is a safety net, not the normal route.

		This is the assertion that goes red the day the PCG chart changes or a spec starts
		pointing at a group account such as 44571.
		"""
		context = build_context(frappe.get_cached_doc("Company", COMPANY))
		for spec in get_default_journal_entry_templates():
			for row in spec["rows"]:
				number = row["account_number"]
				if number in TAX_SETUP_ACCOUNTS:
					continue
				self.assertIn(
					number,
					context.accounts,
					f"{spec['key']}: account {number} is not a postable account in the French chart",
				)
				self.assertNotIn(
					number,
					context.groups,
					f"{spec['key']}: account {number} is a GROUP account",
				)

	def test_creates_a_missing_account(self):
		account = frappe.db.get_value("Account", {"company": COMPANY, "account_number": "491"})
		self.assertTrue(account)
		frappe.delete_doc("Account", account, force=True)

		result = self._seed()
		self.assertEqual(result["skipped"], [])

		recreated = frappe.db.get_value(
			"Account",
			{"company": COMPANY, "account_number": "491"},
			["name", "is_group", "root_type"],
			as_dict=True,
		)
		self.assertTrue(recreated)
		self.assertFalse(recreated.is_group)
		self.assertEqual(recreated.root_type, "Asset")
		self.assertIn(recreated.name, result["created_accounts"])

		title = next(
			s["title"] for s in get_default_journal_entry_templates() if s["key"] == "receivable_impairment"
		)
		self.assertTrue(frappe.db.exists("Journal Entry Template", f"{title} - {self.abbr}"))

	def test_group_account_skips_the_template_without_creating_anything(self):
		context = build_context(frappe.get_cached_doc("Company", COMPANY))
		accounts_before = frappe.db.count("Account", {"company": COMPANY})

		# 44571 "TVA collectée" is a group in the PCG — a second leaf carrying the same number
		# would corrupt the chart, so resolution must fail rather than create one.
		with self.assertRaises(GroupAccountError):
			resolve_or_create_account(
				context,
				{
					"account_number": "44571",
					"account_name": "TVA collectée",
					"root_type": "Liability",
					"account_type": "Tax",
				},
			)

		self.assertEqual(frappe.db.count("Account", {"company": COMPANY}), accounts_before)

	def test_a_failing_template_is_skipped_not_half_created(self):
		context = build_context(frappe.get_cached_doc("Company", COMPANY))
		spec = next(s for s in get_default_journal_entry_templates() if s["key"] == "vat_return")
		# Second row unresolvable: a group account.
		spec["rows"][1] = {**spec["rows"][1], "account_number": "44571"}

		with self.assertRaises(GroupAccountError):
			make_journal_entry_template(context, spec)

		self.assertFalse(
			frappe.db.exists("Journal Entry Template", f"{spec['title']} - {self.abbr}"),
			"a template must never be inserted with a partial set of rows",
		)

	def test_rows_are_postable_balanced_and_party_free(self):
		self._seed()

		for spec in get_default_journal_entry_templates():
			doc = frappe.get_doc("Journal Entry Template", f"{spec['title']} - {self.abbr}")
			self.assertGreaterEqual(len(doc.accounts), 2)
			for row in doc.accounts:
				is_group, company = frappe.db.get_value("Account", row.account, ["is_group", "company"])
				self.assertFalse(is_group, f"{spec['key']}: row {row.idx} posts to a group account")
				self.assertEqual(company, COMPANY)
				# Scope rule: party payments belong in Payment Entry, so no row carries a
				# party — which also means validate_party() can never throw in the job.
				self.assertFalse(row.party_type)
				self.assertFalse(row.party)

			sides = {row["side"] for row in spec["rows"]}
			self.assertEqual(sides, {"debit", "credit"}, f"{spec['key']} is not balanced")

	def test_every_journal_chain_ends_in_miscellaneous(self):
		"""France forces `mandatory_accounting_journal`, so a template must never resolve to
		an empty journal. Miscellaneous is the only journal `create_accounting_journals()`
		guarantees on the regional path (it is called there without a bank account, so there
		is no Bank journal), which makes it the mandatory last link of every chain."""
		for spec in get_default_journal_entry_templates():
			self.assertEqual(
				spec["journal_types"][-1],
				"Miscellaneous",
				f"{spec['key']}: journal chain must fall back to Miscellaneous",
			)

		self._seed()
		for template in self._templates():
			self.assertTrue(
				template.accounting_journal,
				f"{template.name} has no accounting journal — it would be blocked on submission",
			)

	def test_icons_exist_in_the_lucide_sprite(self):
		path = frappe.get_app_path("frappe", "public", "icons", "lucide", "icons.svg")
		try:
			with open(path) as f:
				sprite = f.read()
		except OSError:
			self.skipTest("lucide sprite not readable")

		available = set(re.findall(r'id="icon-([a-z0-9-]+)"', sprite))
		for spec in get_default_journal_entry_templates():
			self.assertIn(spec["icon"], available, f"{spec['key']}: unknown lucide icon {spec['icon']}")

	def test_journal_falls_back_when_the_bank_journal_is_missing(self):
		bank_journal = frappe.db.get_value("Accounting Journal", {"company": COMPANY, "type": "Bank"})
		misc_journal = frappe.db.get_value(
			"Accounting Journal", {"company": COMPANY, "type": "Miscellaneous"}
		)
		self.assertTrue(misc_journal, "the Miscellaneous journal is created by the regional setup")

		title = next(s["title"] for s in get_default_journal_entry_templates() if s["key"] == "vat_payment")
		self._seed()
		journal = frappe.db.get_value(
			"Journal Entry Template", f"{title} - {self.abbr}", "accounting_journal"
		)
		# create_accounting_journals() on the regional path is called without a bank account,
		# so there is no Bank journal and the chain must fall through to Miscellaneous.
		self.assertEqual(journal, bank_journal or misc_journal)

	def test_refresh_journals_fills_a_blank_without_overwriting(self):
		self._seed()
		title = next(s["title"] for s in get_default_journal_entry_templates() if s["key"] == "vat_payment")
		name = f"{title} - {self.abbr}"

		frappe.db.set_value("Journal Entry Template", name, "accounting_journal", None)
		self._seed(refresh_journals=True)
		self.assertTrue(frappe.db.get_value("Journal Entry Template", name, "accounting_journal"))

		sales_journal = frappe.db.get_value("Accounting Journal", {"company": COMPANY, "type": "Sales"})
		if sales_journal:
			frappe.db.set_value("Journal Entry Template", name, "accounting_journal", sales_journal)
			self._seed(refresh_journals=True)
			self.assertEqual(
				frappe.db.get_value("Journal Entry Template", name, "accounting_journal"),
				sales_journal,
				"refresh_journals must never overwrite an existing choice",
			)

	def test_non_french_chart_is_a_no_op(self):
		other = "_Test Company"
		if not frappe.db.exists("Company", other):
			self.skipTest(f"{other} not available")

		before = frappe.db.count("Journal Entry Template", {"company": other})
		result = create_default_journal_entry_templates(other)
		self.assertEqual(result["created"], [])
		self.assertEqual(frappe.db.count("Journal Entry Template", {"company": other}), before)
