# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: the Bilan PCG Financial Report Templates (liasse 2050/2051 and 2033-A)."""

import json
from unittest.mock import patch

import frappe
from frappe.utils import flt, today

from erpnext.accounts.doctype.financial_report_template.financial_report_engine import (
	FinancialReportEngine,
)
from erpnext.accounts.doctype.financial_report_template.financial_report_validation import (
	TemplateValidator,
)
from erpnext.accounts.report.balance_sheet import balance_sheet
from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.france import balance_sheet_presentation as bsp
from erpnext.regional.france import financial_statements as fr_fs
from erpnext.regional.france.balance_sheet_templates import build, template_files
from erpnext.regional.france.chart_of_accounts import build as chart_build
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase, post_gl_entries
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Bilan PCG Company"
BASE = "Bilan PCG - Système de base"
ABREGE = "Bilan PCG - Système abrégé"


def _pcg_ledgers():
	"""(number, root_type) of every ledger of the PCG chart shipped by Dokos."""
	ledgers = []

	def walk(node, root_type):
		for child in node.values():
			if not isinstance(child, dict):
				continue
			root = child.get("root_type", root_type)
			children = {k: v for k, v in child.items() if isinstance(v, dict)}
			if children:
				walk(children, root)
			elif not child.get("is_group") and child.get("account_number", "").isdigit():
				ledgers.append((child["account_number"], root))

	walk(chart_build.build("pcg")["tree"], None)
	return ledgers


def _matches(condition, account):
	"""Evaluate a template account filter on one account, in Python."""
	if isinstance(condition, dict):
		(operator, terms), *_ = condition.items()
		results = [_matches(term, account) for term in terms]
		return all(results) if operator == "and" else any(results)

	field, operator, value = condition
	actual = account.get(field) or ""
	if operator == "like":
		return actual.startswith(value.rstrip("%"))
	if operator == "not like":
		return not actual.startswith(value.rstrip("%"))
	if operator == "in":
		return actual in value
	raise AssertionError(f"Unexpected operator {operator}")


class TestBalanceSheetTemplateFixtures(ERPNextTestSuite):
	"""The fixtures themselves: no database needed."""

	def test_fixtures_are_built_from_the_definitions(self):
		expected = {
			build.file_path(template).name: build.dumps(build.build(template)) for template in build.TEMPLATES
		}
		actual = {path.name: path.read_text(encoding="utf-8") for path in template_files()}
		self.assertEqual(actual, expected, "Run erpnext/regional/france/balance_sheet_templates/build.py")

	def test_every_pcg_account_lands_on_one_line_per_side(self):
		"""No account is lost or counted twice, whatever the sign of its balance.

		* a class 4 or 5 account is in exactly one actif line and one passif line, both
		  with a side: the sign rule then picks one of them;
		* any other account is in exactly one line that takes it without a mirror rule.
		"""
		ledgers = _pcg_ledgers()
		self.assertGreater(len(ledgers), 500)

		for template in build.TEMPLATES:
			doc = build.build(template)
			lines = [
				(row["reference_code"], row["balance_sheet_side"], json.loads(row["calculation_formula"]))
				for row in doc["rows"]
				if row["data_source"] == "Account Data"
			]
			for number, root_type in ledgers:
				if root_type not in ("Asset", "Liability", "Equity"):
					continue
				account = {"account_number": number, "root_type": root_type}
				matched = [(ref, side) for ref, side, condition in lines if _matches(condition, account)]
				with self.subTest(template=template.name, account=number):
					if number[0] in "45":
						self.assertEqual(
							sorted(side for _ref, side in matched), ["Asset", "Liability"], matched
						)
					else:
						taking = [ref for ref, side in matched if not side or side == root_type]
						self.assertEqual(len(taking), 1, matched)
						self.assertEqual(len(matched), 1, matched)

	def test_income_and_expense_go_to_the_result(self):
		for template in build.TEMPLATES:
			doc = build.build(template)
			lines = {
				row["reference_code"]: json.loads(row["calculation_formula"])
				for row in doc["rows"]
				if row["data_source"] == "Account Data"
			}
			for root_type, number in (("Income", "706"), ("Expense", "607")):
				account = {"account_number": number, "root_type": root_type}
				matched = [ref for ref, condition in lines.items() if _matches(condition, account)]
				self.assertEqual(matched, ["P_RESULTAT"])


class TestBalanceSheetTemplates(FrenchCompanyTestCase):
	"""The templates installed by the France setup and run on a PCG company."""

	COMPANY = COMPANY

	@classmethod
	def setup_class_fixtures(cls):
		cls.fiscal_year = get_fiscal_year(today(), company=COMPANY)[0]

	def _account(self, prefix):
		"""First ledger of the company whose number starts with ``prefix``."""
		return frappe.db.get_value(
			"Account",
			{"company": COMPANY, "account_number": ("like", f"{prefix}%"), "is_group": 0},
			"name",
			order_by="account_number",
		)

	def _post(self, *lines):
		"""Post ``(account prefix, debit, credit[, party type])`` lines."""
		post_gl_entries(
			COMPANY,
			[
				{
					"account": self._account(prefix),
					"debit": debit,
					"credit": credit,
					"party_type": party_type[0] if party_type else None,
					"party": f"_Test {party_type[0]}" if party_type else None,
				}
				for prefix, debit, credit, *party_type in lines
			],
			today(),
		)

	def _filters(self, **extra):
		filters = frappe._dict(
			company=COMPANY,
			filter_based_on="Fiscal Year",
			from_fiscal_year=self.fiscal_year,
			to_fiscal_year=self.fiscal_year,
			periodicity="Yearly",
			accumulated_values=1,
		)
		filters.update(extra)
		return filters

	@staticmethod
	def _net_key(columns):
		"""The Net column: the last fetched period, after its Brut and Amortissements."""
		return [column["fieldname"] for column in columns if column.get("fieldtype") == "Currency"][-1]

	def _run_template(self, template):
		"""Return the Net column key and the rows of each section, keyed by label."""
		columns, data, *_ = FinancialReportEngine().execute(self._filters(report_template=template))
		sections = {}
		section = None
		for row in data:
			if row.get("account_name") in ("Actif", "Passif") and row.get("is_blank_line"):
				section = sections.setdefault(row["account_name"], {})
			elif row.get("account_name") and section is not None:
				section[row["account_name"]] = row
		return self._net_key(columns), sections

	def _post_activity(self):
		self._post(("1013", 0, 10000), ("5121", 10000, 0))  # capital paid in
		self._post(("2183", 3000, 0), ("4041", 0, 3000, "Supplier"))  # computer bought on credit
		self._post(("68112", 500, 0), ("28183", 0, 500))  # its depreciation
		self._post(("4111", 1200, 0, "Customer"), ("706", 0, 1000), ("44571", 0, 200))  # a sale

	def test_templates_are_installed_and_valid(self):
		for name in (BASE, ABREGE):
			with self.subTest(template=name):
				doc = frappe.get_doc("Financial Report Template", name)
				self.assertTrue(doc.pcg_gross_depreciation_columns)
				result = TemplateValidator(doc).validate()
				self.assertTrue(result.is_valid, [str(issue) for issue in result.issues])
				sides = {row.reference_code: row.balance_sheet_side for row in doc.rows}
				self.assertEqual(sides["A_DISPONIBILITES"], "Asset")
				self.assertEqual(sides["P_FOURNISSEURS"], "Liability")
				self.assertFalse(sides["A_CAPITAL_NON_APPELE"])

	def test_totals_match_the_balance_sheet_report(self):
		self._post_activity()

		columns, report, *_ = balance_sheet.execute(self._filters())
		net_key = self._net_key(columns)
		totals = [row for row in report if str(row.get("account", "")).startswith("'")]
		total_asset, total_credit = flt(totals[0][net_key]), flt(totals[-1][net_key])
		self.assertEqual(total_asset, 13700)

		for name, actif_total, passif_total in (
			(BASE, "Total général (I à VI)", "Total général (I à V)"),
			(ABREGE, "Total général", "Total général"),
		):
			with self.subTest(template=name):
				key, sections = self._run_template(name)
				self.assertEqual(flt(sections["Actif"][actif_total][key]), total_asset)
				self.assertEqual(flt(sections["Passif"][passif_total][key]), total_credit)

	def test_gross_depreciation_and_net_columns(self):
		self._post_activity()

		key, sections = self._run_template(BASE)
		actif, passif = sections["Actif"], sections["Passif"]

		computers = actif["Autres immobilisations corporelles"]
		self.assertEqual(
			(computers[f"{key}_gross"], computers[f"{key}_depreciation"], computers[key]), (3000, 500, 2500)
		)
		total = actif["Total général (I à VI)"]
		self.assertEqual(
			(total[f"{key}_gross"], total[f"{key}_depreciation"], total[key]), (14200, 500, 13700)
		)

		# the passif only carries net amounts, the depreciation expense included
		total = passif["Total général (I à V)"]
		self.assertEqual((total[f"{key}_gross"], total[f"{key}_depreciation"], total[key]), (0, 0, 13700))
		self.assertEqual(passif["Résultat de l'exercice (bénéfice ou perte)"][key], 500)

	def test_overdrawn_bank_moves_to_the_passif(self):
		"""With a mirror category, a creditor bank is a bank loan, not a negative asset."""
		self._post_activity()
		self._post(("2183", 12000, 0), ("5121", 0, 12000))  # bank now at -2 000

		key, sections = self._run_template(BASE)
		self.assertEqual(sections["Actif"]["Disponibilités"][key], -2000)

		bank = self._account("5121")
		mirror_map = {name: frappe._dict(row) for name, row in bsp.get_mirror_map(COMPANY).items()}
		mirror_map[bank].update(
			negative_in_balance_sheet=0,
			balance_sheet_alternative_category=frappe.db.get_value(
				"Account", {"company": COMPANY, "root_type": "Liability", "is_group": 1}, "name"
			),
		)
		with patch.object(fr_fs, "get_mirror_map", return_value=mirror_map):
			key, sections = self._run_template(BASE)

		actif, passif = sections["Actif"], sections["Passif"]
		self.assertEqual(actif["Disponibilités"][key], 0)
		self.assertEqual(actif["Disponibilités"][f"{key}_gross"], 0)
		self.assertEqual(passif["Emprunts et dettes auprès des établissements de crédit"][key], 2000)
		self.assertEqual(actif["Total général (I à VI)"][key], passif["Total général (I à V)"][key])
		self.assertEqual(actif["Total général (I à VI)"][key], 15700)

	def test_other_templates_keep_their_columns(self):
		periods = [frappe._dict(key="dec_2026", label="2026")]
		template = frappe._dict(pcg_gross_depreciation_columns=0)
		self.assertEqual(fr_fs.extend_template_period_list(template, periods), periods)
		self.assertEqual(periods[0].label, "2026")
