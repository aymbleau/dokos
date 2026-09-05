# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the French VAT account role map (``erpnext.regional.france.vat_accounts``)."""

import frappe

from erpnext.patches.dokos.v5_0.create_france_tax_settings import execute as create_france_tax_settings
from erpnext.patches.dokos.v5_0.fix_vat_tax_type_scope import execute as fix_vat_tax_type_scope
from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france.setup import setup_suspense_accounts
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings
from erpnext.regional.france.vat_accounts import (
	ROLE_AUTOLIQUIDATION,
	ROLE_COLLECTED_CONTROL,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_CREDIT,
	ROLE_DEDUCTIBLE_CONTROL,
	ROLE_DEDUCTIBLE_SUSPENSE,
	ROLE_INSTALMENT,
	ROLE_PAYABLE,
	ROLE_REFUND,
	VAT_ACCOUNT_ROLES,
	discover_vat_accounts,
	get_control_and_suspense,
	get_vat_accounts,
	resolve_role,
	setup_vat_settings,
)
from erpnext.tests.utils import ERPNextTestSuite

# account_number -> (account_name, parent account number, tax_rate, account_type)
TEST_ACCOUNTS = {
	"445710": ("TVA 10% Collectée", "4457", 10.0, "Tax"),
	"445720": ("TVA 20% Collectée", "4457", 20.0, "Tax"),
	"445742": ("TVA collectée sur encaissements - 20%", "4457", 20.0, "Tax"),
	"445620": ("TVA 20% Déductible", "4456", 20.0, "Tax"),
	"445642": ("TVA déductible sur encaissements - 20%", "4456", 20.0, "Tax"),
	"445662": ("TVA déductible sur acquisitions intracommunautaires", "4456", 20.0, "Tax"),
	"445718": ("TVA due intracommunautaire sur services", "4457", 20.0, "Tax"),
}


class TestFrenchVATAccounts(ERPNextTestSuite):
	def setUp(self):
		self.company = create_company(
			company_name="_Test French VAT Company",
			country="France",
			currency="EUR",
			chart_of_accounts="Plan Comptable Général",
		)
		frappe.flags.country = "France"
		self.abbr = frappe.db.get_value("Company", self.company, "abbr")
		self.create_test_accounts()
		# the France regional setup maps the VAT accounts when the company is created,
		# i.e. before the test accounts above exist: start every test from an empty map
		# so the reads exercise the discovery, not that partial snapshot
		self.clear_vat_accounts()

	def tearDown(self):
		super().tearDown()
		clear_france_regional_settings()

	def create_test_accounts(self):
		for number, (name, parent_number, tax_rate, account_type) in TEST_ACCOUNTS.items():
			if self.account(number):
				# already seeded by the chart or by create_default_tax_template()
				continue
			parent = frappe.db.get_value(
				"Account", {"account_number": parent_number, "company": self.company}
			)
			if not parent:
				continue
			account = frappe.new_doc("Account")
			account.update(
				{
					"account_number": number,
					"account_name": name,
					"company": self.company,
					"parent_account": parent,
					"account_type": account_type,
					"tax_rate": tax_rate,
				}
			)
			account.insert(ignore_if_duplicate=True)

	def account(self, number):
		return frappe.db.get_value("Account", {"account_number": number, "company": self.company})

	def settings(self):
		"""The ``France Tax Settings`` of the test company, created on first use."""
		return get_or_create(self.company)

	def clear_vat_accounts(self):
		doc = self.settings()
		doc.set("vat_accounts", [])
		doc.save()
		frappe.clear_document_cache("France Tax Settings", self.company)

	# ------------------------------------------------------------------ specificity

	def test_the_most_specific_prefix_wins(self):
		self.assertEqual(resolve_role("445720"), ROLE_COLLECTED_CONTROL)
		self.assertEqual(resolve_role("445710"), ROLE_COLLECTED_CONTROL)
		self.assertEqual(resolve_role("44570000"), ROLE_COLLECTED_CONTROL)
		self.assertEqual(resolve_role("445620"), ROLE_DEDUCTIBLE_CONTROL)
		self.assertEqual(resolve_role("445610"), ROLE_DEDUCTIBLE_CONTROL)
		# suspense beats the generic control prefix it starts with
		self.assertEqual(resolve_role("445742"), ROLE_COLLECTED_SUSPENSE)
		self.assertEqual(resolve_role("445642"), ROLE_DEDUCTIBLE_SUSPENSE)
		self.assertEqual(resolve_role("44564200"), ROLE_DEDUCTIBLE_SUSPENSE)
		# autoliquidation beats the generic control prefixes too
		self.assertEqual(resolve_role("445662"), ROLE_AUTOLIQUIDATION)
		self.assertEqual(resolve_role("44566200"), ROLE_AUTOLIQUIDATION)
		self.assertEqual(resolve_role("445718"), ROLE_AUTOLIQUIDATION)
		self.assertEqual(resolve_role("4452"), ROLE_AUTOLIQUIDATION)
		# the remaining roles
		self.assertEqual(resolve_role("44551"), ROLE_PAYABLE)
		self.assertEqual(resolve_role("44567"), ROLE_CREDIT)
		self.assertEqual(resolve_role("44581"), ROLE_INSTALMENT)
		self.assertEqual(resolve_role("44582"), ROLE_INSTALMENT)
		self.assertEqual(resolve_role("44583"), ROLE_REFUND)
		# not a VAT account
		self.assertIsNone(resolve_role("6060"))
		self.assertIsNone(resolve_role("44586"))
		self.assertIsNone(resolve_role(None))
		self.assertIsNone(resolve_role(""))

	# ------------------------------------------------------------------- discovery

	def test_discovery_reads_the_french_chart_by_account_number(self):
		discovered = discover_vat_accounts(self.company)
		self.assertEqual(set(discovered), set(VAT_ACCOUNT_ROLES))

		self.assertIn(self.account("445720"), discovered[ROLE_COLLECTED_CONTROL])
		self.assertIn(self.account("445710"), discovered[ROLE_COLLECTED_CONTROL])
		self.assertIn(self.account("445620"), discovered[ROLE_DEDUCTIBLE_CONTROL])
		self.assertIn(self.account("445742"), discovered[ROLE_COLLECTED_SUSPENSE])
		self.assertIn(self.account("445642"), discovered[ROLE_DEDUCTIBLE_SUSPENSE])
		self.assertIn(self.account("445662"), discovered[ROLE_AUTOLIQUIDATION])
		self.assertIn(self.account("445718"), discovered[ROLE_AUTOLIQUIDATION])
		self.assertIn(self.account("44551"), discovered[ROLE_PAYABLE])
		self.assertIn(self.account("44581"), discovered[ROLE_INSTALMENT])
		self.assertIn(self.account("44583"), discovered[ROLE_REFUND])

		# the specificity rule, seen through the discovery
		self.assertNotIn(self.account("445742"), discovered[ROLE_COLLECTED_CONTROL])
		self.assertNotIn(self.account("445662"), discovered[ROLE_DEDUCTIBLE_CONTROL])
		self.assertNotIn(self.account("445718"), discovered[ROLE_COLLECTED_CONTROL])

	def test_discovery_ignores_group_and_disabled_accounts(self):
		disabled = self.account("445710")
		frappe.db.set_value("Account", disabled, "disabled", 1)
		try:
			discovered = discover_vat_accounts(self.company)
			self.assertNotIn(disabled, discovered[ROLE_COLLECTED_CONTROL])
		finally:
			frappe.db.set_value("Account", disabled, "disabled", 0)

		groups = frappe.get_all("Account", filters={"company": self.company, "is_group": 1}, pluck="name")
		discovered = discover_vat_accounts(self.company)
		for names in discovered.values():
			self.assertFalse(set(names) & set(groups))

	def test_discovery_does_not_depend_on_tax_type(self):
		# a whole French chart stamped tax_type = VAT must not widen the account set
		frappe.db.set_value(
			"Account",
			frappe.db.get_value("Account", {"account_number": "601", "company": self.company})
			or self.account("44586"),
			"tax_type",
			"VAT",
		)
		discovered = discover_vat_accounts(self.company)
		self.assertNotIn(self.account("44586"), discovered[ROLE_PAYABLE])

	# --------------------------------------------------------------------- reading

	def test_empty_table_falls_back_to_discovery(self):
		self.clear_vat_accounts()

		self.assertEqual(get_vat_accounts(self.company), discover_vat_accounts(self.company))

	def test_a_filled_table_wins_over_discovery(self):
		doc = self.settings()
		doc.set("vat_accounts", [])
		doc.append("vat_accounts", {"role": ROLE_COLLECTED_CONTROL, "account": self.account("445720")})
		doc.save()

		accounts = get_vat_accounts(self.company)
		self.assertEqual(accounts[ROLE_COLLECTED_CONTROL], [self.account("445720")])
		# 445710 is discovered but is not in the table: the table is the truth
		self.assertNotIn(self.account("445710"), accounts[ROLE_COLLECTED_CONTROL])
		self.assertEqual(accounts[ROLE_DEDUCTIBLE_CONTROL], [])

	def test_get_control_and_suspense(self):
		collected, deductible, collected_suspense, deductible_suspense = get_control_and_suspense(
			self.company
		)
		self.assertIn(self.account("445720"), collected)
		self.assertIn(self.account("445620"), deductible)
		self.assertIn(self.account("445742"), collected_suspense)
		self.assertIn(self.account("445642"), deductible_suspense)
		self.assertNotIn(self.account("445662"), deductible)

	# ----------------------------------------------------------------------- setup

	def test_setup_fills_the_table_and_defaults_the_exigibility(self):
		self.clear_vat_accounts()

		setup_vat_settings(self.company)

		doc = frappe.get_doc("France Tax Settings", self.company)
		rows = {(row.role, row.account) for row in doc.vat_accounts}
		self.assertIn((ROLE_COLLECTED_CONTROL, self.account("445720")), rows)
		self.assertIn((ROLE_COLLECTED_SUSPENSE, self.account("445742")), rows)
		self.assertIn((ROLE_AUTOLIQUIDATION, self.account("445662")), rows)
		# the suspense accounts exist -> the company is on encaissements
		self.assertEqual(doc.vat_exigibility, "Encaissements")

	def test_setup_creates_the_settings_document_when_it_is_missing(self):
		frappe.delete_doc("France Tax Settings", self.company, force=True, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("France Tax Settings", self.company))

		setup_vat_settings(self.company)

		self.assertTrue(frappe.db.exists("France Tax Settings", self.company))
		self.assertTrue(frappe.get_doc("France Tax Settings", self.company).vat_accounts)

	def test_setup_keeps_existing_rows_unless_overwrite(self):
		doc = self.settings()
		doc.set("vat_accounts", [])
		doc.append("vat_accounts", {"role": ROLE_PAYABLE, "account": self.account("44551")})
		doc.save()

		setup_vat_settings(self.company)
		doc.reload()
		self.assertEqual(len(doc.vat_accounts), 1)

		setup_vat_settings(self.company, overwrite=True)
		doc.reload()
		self.assertGreater(len(doc.vat_accounts), 1)

	def test_setup_defaults_to_debits_without_suspense_accounts(self):
		for number in ("445742", "445642"):
			frappe.db.set_value("Account", self.account(number), "disabled", 1)
		self.clear_vat_accounts()
		try:
			setup_vat_settings(self.company, overwrite=True)
			self.assertEqual(
				frappe.db.get_value("France Tax Settings", self.company, "vat_exigibility"), "Débits"
			)
		finally:
			for number in ("445742", "445642"):
				frappe.db.set_value("Account", self.account(number), "disabled", 0)

	# ------------------------------------------------------- create settings patch

	def test_create_france_tax_settings_patch(self):
		frappe.delete_doc("France Tax Settings", self.company, force=True, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("France Tax Settings", self.company))

		create_france_tax_settings()

		doc = frappe.get_doc("France Tax Settings", self.company)
		self.assertTrue(doc.vat_accounts)

		# an existing document is left alone, rows included
		doc.set("vat_accounts", [])
		doc.append("vat_accounts", {"role": ROLE_PAYABLE, "account": self.account("44551")})
		doc.save()

		create_france_tax_settings()

		doc.reload()
		self.assertEqual(len(doc.vat_accounts), 1)

	# ------------------------------------------------- suspense auto-pairing (fix)

	def test_suspense_pairing_never_picks_an_autoliquidation_account(self):
		company = frappe.get_doc("Company", self.company)
		company.suspense_accounts_settings = []
		company.save()

		setup_suspense_accounts(self.company)
		company.reload()

		self.assertTrue(company.suspense_accounts_settings)
		pairs = {
			(row.vat_suspense_account, row.vat_control_account) for row in company.suspense_accounts_settings
		}
		self.assertIn((self.account("445742"), self.account("445720")), pairs)
		# 445662 has the same 20 % rate and the same 4456 family as 445642 but is an
		# autoliquidation account: it must never be used as a control account.
		self.assertIn((self.account("445642"), self.account("445620")), pairs)
		for _suspense, control in pairs:
			self.assertNotEqual(control, self.account("445662"))
			self.assertNotEqual(control, self.account("445718"))

	# --------------------------------------------------------------- tax_type patch

	def test_fix_vat_tax_type_scope_patch(self):
		non_tax = frappe.db.get_value(
			"Account", {"company": self.company, "account_number": "44586"}
		) or self.account("44581")
		frappe.db.set_value("Account", non_tax, {"account_type": "", "tax_type": "VAT"})

		tax_account = self.account("445720")
		frappe.db.set_value("Account", tax_account, "tax_type", None)

		fix_vat_tax_type_scope()

		self.assertFalse(frappe.db.get_value("Account", non_tax, "tax_type"))
		self.assertEqual(frappe.db.get_value("Account", tax_account, "tax_type"), "VAT")

		# idempotent
		fix_vat_tax_type_scope()
		self.assertFalse(frappe.db.get_value("Account", non_tax, "tax_type"))
		self.assertEqual(frappe.db.get_value("Account", tax_account, "tax_type"), "VAT")
