# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: the Bilan PCG Financial Report Templates (liasse 2050/2051 and 2033-A)."""

import json
import re
from contextlib import contextmanager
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
from erpnext.regional.france import party_balances
from erpnext.regional.france.balance_sheet_templates import build, template_files
from erpnext.regional.france.balance_sheet_templates.model import REVIEW_SUFFIX
from erpnext.regional.france.chart_of_accounts import build as chart_build
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase, post_gl_entries
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Bilan PCG Company"
BASE = "Bilan PCG - Système de base"
ABREGE = "Bilan PCG - Système abrégé"

#: Boxes printed on the DGFiP forms of millésime 2026, checked against
#: 2050-SD / 2051-SD (cerfa 15949*08) and 2033-A-SD (cerfa 15948*08).
FORM_BOXES = {
	BASE: {
		# 2050-SD, Brut and Amortissements boxes
		"AA", "AB / AC", "CX / CQ", "AF / AG", "AH / AI", "AJ / AK", "AL / AM", "AN / AO",
		"AP / AQ", "AR / AS", "AT / AU", "AV / AW", "CS / CT", "CU / CV", "BB / BC", "BD / BE",
		"BF / BG", "BH / BI", "BJ / BK", "BL / BM", "BN / BO", "BP / BQ", "BR / BS", "BT / BU",
		"BV / BW", "BX / BY", "BZ / CA", "CB / CC", "CD / CE", "CF / CG", "CH / CI", "CJ / CK",
		"CW", "CM", "CN", "CO / 1A",
		# 2051-SD
		"DA", "DB", "DC", "DD", "DE", "DF", "DG", "DH", "DI", "DJ", "DK", "DL", "DM", "DN",
		"DO", "DP", "DQ", "DR", "DS", "DT", "DU", "DV", "D1", "DW", "DX", "DY", "DZ", "EA",
		"EB", "EC", "ED", "EE",
	},
	ABREGE: {
		"010 / 012", "014 / 016", "028 / 030", "040 / 042", "044 / 048", "050 / 052",
		"060 / 062", "064 / 066", "068 / 070", "072 / 074", "092 / 094", "080 / 082",
		"084 / 086", "096 / 098", "110 / 112",
		"120", "124", "126", "130", "132", "134", "136", "137", "140", "142", "154", "156",
		"164", "166", "172", "173", "175", "174", "176", "180",
	},
}  # fmt: skip

#: PCG ledgers no line of the form takes: they land on « Comptes à reclasser ».
EXPECTED_UNMAPPED = {
	BASE: ["36", "38"],
	ABREGE: [
		"109", "169", "36", "38", "4741", "4742", "4746", "4751", "4752", "4756", "4761",
		"4762", "4768", "4771", "4772", "4778", "481",
	],
}  # fmt: skip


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


def _account_lines(template, with_review_rows=False):
	"""(reference code, side, filter) of the account rows of a built template."""
	return [
		(row["reference_code"], row["balance_sheet_side"], json.loads(row["calculation_formula"]))
		for row in build.build(template)["rows"]
		if row["data_source"] == "Account Data"
		and (with_review_rows or not row["reference_code"].endswith(REVIEW_SUFFIX))
	]


def _strip_box(label):
	return re.sub(r" \[[^\]]*\]$", "", label)


class TestBalanceSheetTemplateFixtures(ERPNextTestSuite):
	"""The fixtures themselves: no database needed."""

	def test_fixtures_are_built_from_the_definitions(self):
		expected = {
			build.file_path(template).name: build.dumps(build.build(template))
			for template in build.forms.TEMPLATES
		}
		actual = {path.name: path.read_text(encoding="utf-8") for path in template_files()}
		self.assertEqual(actual, expected, "Run erpnext/regional/france/balance_sheet_templates/build.py")
		self.assertEqual(build.mapping_path().read_text(encoding="utf-8"), build.mapping_csv())

	def test_every_pcg_account_lands_on_one_line_per_side(self):
		"""No account is lost or counted twice, whatever the sign of its balance.

		* a class 4 or 5 account is in exactly one actif line and one passif line, both
		  with a side: the sign rule then picks one of them;
		* any other account is in exactly one line that takes it without a mirror rule.
		"""
		ledgers = _pcg_ledgers()
		self.assertGreater(len(ledgers), 500)

		for template in build.forms.TEMPLATES:
			lines = _account_lines(template)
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

	def test_only_the_known_exceptions_are_unmapped(self):
		"""Every other ledger of the chart is mapped, automatically or for review."""
		ledgers = _pcg_ledgers()
		for template in build.forms.TEMPLATES:
			unmapped = [
				condition for ref, _side, condition in _account_lines(template) if "A_RECLASSER" in ref
			]
			found = sorted(
				{
					number
					for number, root_type in ledgers
					for condition in unmapped
					if _matches(condition, {"account_number": number, "root_type": root_type})
				}
			)
			self.assertEqual(found, EXPECTED_UNMAPPED[template.name], template.name)

	def test_review_rows_are_a_part_of_their_line(self):
		ledgers = _pcg_ledgers()
		for template in build.forms.TEMPLATES:
			lines = {ref: condition for ref, _side, condition in _account_lines(template, True)}
			for ref, condition in lines.items():
				if not ref.endswith(REVIEW_SUFFIX):
					continue
				line = lines[ref.removesuffix(REVIEW_SUFFIX)]
				for number, root_type in ledgers:
					account = {"account_number": number, "root_type": root_type}
					if _matches(condition, account):
						with self.subTest(template=template.name, row=ref, account=number):
							self.assertTrue(_matches(line, account))

	def test_lines_carry_the_2026_boxes(self):
		for template in build.forms.TEMPLATES:
			boxes = {
				match.group(1)
				for row in build.build(template)["rows"]
				if (match := re.search(r"\[([^\]]*)\]$", row.get("display_name") or ""))
			}
			self.assertEqual(boxes, FORM_BOXES[template.name], template.name)

	def test_income_and_expense_go_to_the_result(self):
		for template in build.forms.TEMPLATES:
			lines = _account_lines(template)
			for root_type, number in (("Income", "706"), ("Expense", "607")):
				account = {"account_number": number, "root_type": root_type}
				matched = [ref for ref, _side, condition in lines if _matches(condition, account)]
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
		"""Post ``(account prefix, debit, credit[, party type[, party]])`` lines."""
		post_gl_entries(
			COMPANY,
			[
				{
					"account": self._account(prefix),
					"debit": debit,
					"credit": credit,
					"party_type": party[0] if party else None,
					"party": (party[1] if len(party) > 1 else f"_Test {party[0]}") if party else None,
				}
				for prefix, debit, credit, *party in lines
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
		"""Return the Net column key and the rows of each section, keyed by label without box."""
		columns, data, *_ = FinancialReportEngine().execute(self._filters(report_template=template))
		sections = {}
		section = None
		for row in data:
			name = row.get("account_name") or ""
			if row.get("is_blank_line") and name.startswith(("Actif - ", "Passif - ")):
				section = sections.setdefault(name.split(" - ")[0], {})
			elif name and section is not None:
				section[_strip_box(name)] = row
		return self._net_key(columns), sections

	@contextmanager
	def _mirror_rule_on(self, *prefixes):
		"""Configure the sign rule on the first ledger of each prefix, in memory."""
		mirror_map = {name: frappe._dict(row) for name, row in bsp.get_mirror_map(COMPANY).items()}
		for prefix in prefixes:
			mirror_map[self._account(prefix)].update(
				negative_in_balance_sheet=0, balance_sheet_alternative_category="any mirror group"
			)
		with (
			patch.object(fr_fs, "get_mirror_map", return_value=mirror_map),
			patch.object(party_balances, "get_mirror_map", return_value=mirror_map),
		):
			yield

	def _post_activity(self):
		self._post(("1013", 0, 10000), ("5121", 10000, 0))  # capital paid in
		self._post(("2183", 3000, 0), ("4041", 0, 3000, "Supplier"))  # computer bought on credit
		self._post(("68112", 500, 0), ("28183", 0, 500))  # its depreciation
		self._post(("4111", 1200, 0, "Customer"), ("706", 0, 1000), ("44571", 0, 200))  # a sale

	def _assert_balanced(self, template, sections, key):
		actif = next(row for name, row in sections["Actif"].items() if name.startswith("Total général"))
		passif = next(row for name, row in sections["Passif"].items() if name.startswith("Total général"))
		self.assertEqual(flt(actif[key]), flt(passif[key]), template)
		return flt(actif[key])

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
				self.assertFalse(sides["A_FONDS_COMMERCIAL"])

	def test_totals_match_the_balance_sheet_report(self):
		self._post_activity()

		columns, report, *_ = balance_sheet.execute(self._filters())
		net_key = self._net_key(columns)
		totals = [row for row in report if str(row.get("account", "")).startswith("'")]
		total_asset, total_credit = flt(totals[0][net_key]), flt(totals[-1][net_key])
		self.assertEqual(total_asset, 13700)
		self.assertEqual(total_credit, 13700)

		for name in (BASE, ABREGE):
			with self.subTest(template=name):
				key, sections = self._run_template(name)
				self.assertEqual(self._assert_balanced(name, sections, key), total_asset)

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

		with self._mirror_rule_on("5121"):
			key, sections = self._run_template(BASE)

		actif, passif = sections["Actif"], sections["Passif"]
		self.assertEqual(actif["Disponibilités"][key], 0)
		self.assertEqual(actif["Disponibilités"][f"{key}_gross"], 0)
		self.assertEqual(passif["Emprunts et dettes auprès des établissements de crédit"][key], 2000)
		self.assertEqual(self._assert_balanced(BASE, sections, key), 15700)

	def test_customers_are_split_party_by_party(self):
		"""A debit of 10 000 and a credit of 2 000 give 10 000 and 2 000, never 8 000."""
		self._post(("4111", 10000, 0, "Customer", "_Test Customer"), ("706", 0, 10000))
		self._post(("5121", 2000, 0), ("4111", 0, 2000, "Customer", "_Test Customer 1"))  # an advance

		key, sections = self._run_template(BASE)
		self.assertEqual(sections["Actif"]["Clients et comptes rattachés"][key], 8000)

		with self._mirror_rule_on("4111"):
			for name, debtors, creditors in (
				(BASE, "Clients et comptes rattachés", "Autres dettes"),
				(ABREGE, "Clients et comptes rattachés", "Autres dettes"),
			):
				with self.subTest(template=name):
					key, sections = self._run_template(name)
					self.assertEqual(sections["Actif"][debtors][key], 10000)
					self.assertEqual(sections["Actif"][debtors][f"{key}_gross"], 10000)
					self.assertEqual(sections["Passif"][creditors][key], 2000)
					self.assertEqual(self._assert_balanced(name, sections, key), 12000)

	def test_unmapped_balances_stay_visible_and_in_the_totals(self):
		self._post(("38", 700, 0), ("1013", 0, 700))  # stock in transit: line depends on its nature

		key, sections = self._run_template(BASE)
		self.assertEqual(sections["Actif"]["Comptes à reclasser (hors formulaire)"][key], 700)
		self.assertEqual(self._assert_balanced(BASE, sections, key), 700)

		key, sections = self._run_template(ABREGE)
		self.assertEqual(sections["Actif"]["Comptes à reclasser (hors formulaire)"][key], 700)

	def test_review_conventions_are_shown_under_their_line(self):
		self._post(("5121", 1500, 0), ("1013", 0, 1000), ("1041", 0, 500))

		key, sections = self._run_template(ABREGE)
		passif = sections["Passif"]
		self.assertEqual(passif["Capital social ou individuel"][key], 1500)
		self.assertEqual(passif["dont à revoir : 10, 104"][key], 500)
		self.assertEqual(passif["Total I"][key], 1500)

	def test_other_templates_keep_their_columns(self):
		periods = [frappe._dict(key="dec_2026", label="2026")]
		template = frappe._dict(pcg_gross_depreciation_columns=0)
		self.assertEqual(fr_fs.extend_template_period_list(template, periods), periods)
		self.assertEqual(periods[0].label, "2026")
