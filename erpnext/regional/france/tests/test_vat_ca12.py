# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the CA12 (form 3517-S). The expected lines are those of the official form and notice."""

import frappe
from frappe.utils import flt, fmt_money, getdate

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.regional.france.vat_accounts import REFUND_POLICY_REQUEST
from erpnext.regional.france.vat_ca12 import LATE_LINES, get_due_date
from erpnext.regional.france.vat_controls import check_amounts
from erpnext.regional.france.vat_forms.catalogue import FORM_CA12, get_form
from erpnext.regional.france.vat_lines import (
	CLASS_DOMESTIC_REVERSE_CHARGE,
	CLASS_EU_DISTANCE_SALES,
	CLASS_EU_GOODS,
	CLASS_EU_SERVICES,
	CLASS_EXPORT,
	CLASS_FRANCHISE_PURCHASES,
	CLASS_NON_ESTABLISHED_SUPPLIER,
	CLASS_NOT_TAXABLE,
	DECLARATION_TYPE_CA3,
	DECLARATION_TYPE_CA12,
	build_lines,
	evaluate_return,
)
from erpnext.tests.utils import ERPNextTestSuite

DECLARATION = "France Tax Declaration Preparation"


def evaluate(**context):
	return evaluate_return(frappe._dict(declaration_type=DECLARATION_TYPE_CA12, **context))


def sale(rate, base, classification=None, **values):
	return {
		"tax_rate": rate,
		"taxable_amount": base,
		"tax_amount": base * rate / 100,
		"classification": classification,
		**values,
	}


class TestCA12Lines(ERPNextTestSuite):
	def lines(self, **context) -> dict:
		context["declaration_type"] = DECLARATION_TYPE_CA12
		return {row["line_code"]: row for row in build_lines(frappe._dict(context))}

	def test_the_sales_go_to_the_line_of_their_rate(self):
		lines = self.lines(collected=[sale(20, 1000), sale(5.5, 200), sale(10, 500), sale(2.1, 1000)])
		expected = {"5A": (1000, 200), "06": (200, 11), "6C": (500, 50), "09": (1000, 21)}
		for code, amounts in expected.items():
			self.assertEqual((lines[code]["base_amount"], lines[code]["tax_amount"]), amounts, code)
			self.assertEqual(lines[code]["form"], FORM_CA12)
		self.assertEqual(lines["16"]["tax_amount"], 282)
		self.assertEqual(lines["56"]["tax_amount"], 282)

	def test_the_labels_are_those_of_the_form(self):
		lines = self.lines(collected=[sale(20, 1000)], deductible=[{"tax_amount": 300}])
		self.assertEqual(lines["26"]["label"], "Total de la TVA déductible (lignes 22 + 23 + 24 + 25 + AE)")
		self.assertEqual(
			lines["51"]["label"], "Crédit à reporter ligne 24 de la prochaine déclaration CA12 / CA12E"
		)

	def test_the_operations_without_vat(self):
		lines = self.lines(
			collected=[
				sale(0, 100, CLASS_EXPORT),
				sale(0, 200, CLASS_NOT_TAXABLE),
				sale(0, 300, CLASS_EU_DISTANCE_SALES),
				sale(0, 400, CLASS_EU_GOODS),
			],
			untaxed_purchases=[sale(0, 500, CLASS_FRANCHISE_PURCHASES)],
		)
		for code, base in (("02", 100), ("03", 200), ("3A", 300), ("04", 400), ("01", 500)):
			self.assertEqual(lines[code]["base_amount"], base, code)

	def test_a_reverse_charged_purchase_has_its_own_line(self):
		for classification, code in (
			(CLASS_EU_SERVICES, "AC"),
			(CLASS_NON_ESTABLISHED_SUPPLIER, "AB"),
			(CLASS_DOMESTIC_REVERSE_CHARGE, "13"),
		):
			lines = self.lines(
				collected=[sale(20, 100, classification, autoliquidation=True, account_number="445718")],
				deductible=[{"tax_amount": 20, "classification": classification}],
			)
			self.assertEqual((lines[code]["base_amount"], lines[code]["tax_amount"]), (100, 20))
			self.assertNotIn("5A", lines)
			self.assertEqual(lines["20"]["tax_amount"], 20)
			self.assertEqual(lines["56"]["tax_amount"] if "56" in lines else 0, 0)

	def test_an_acquisition_without_a_line_is_a_warning(self):
		result = evaluate(
			collected=[sale(20, 100, CLASS_EU_GOODS, autoliquidation=True, account_number="4452")]
		)
		self.assertEqual(result.amounts["13-tax"], 20)
		controls = {row["code"]: row for row in check_amounts(result)}
		self.assertEqual(
			(controls["outside_form"]["level"], controls["outside_form"]["status"]), ("Warning", "Failed")
		)

	def test_the_deductible_vat(self):
		lines = self.lines(
			deductible=[
				{"tax_amount": 100, "account_number": "445660"},
				{"tax_amount": 40, "account_number": "445620"},
				{"tax_amount": 10, "line_code": "21"},
			],
			credit_carried_in=30,
		)
		for code, tax in (("20", 100), ("22", 100), ("23", 40), ("24", 30), ("25", 10), ("26", 180)):
			self.assertEqual(lines[code]["tax_amount"], tax, code)
		for code in ("29", "35", "49", "51"):
			self.assertEqual(lines[code]["tax_amount"], 180, code)

	def test_the_credit_notes(self):
		lines = self.lines(
			collected=[
				sale(20, 1000),
				sale(20, -100, credit_note=True),
				sale(0, 300, CLASS_EXPORT),
				sale(0, -50, CLASS_EXPORT, credit_note=True),
			],
			deductible=[{"tax_amount": 80}, {"tax_amount": -15, "credit_note": True}],
		)
		self.assertEqual((lines["5A"]["base_amount"], lines["5A"]["tax_amount"]), (1000, 200))
		self.assertEqual(lines["25"]["tax_amount"], 20)
		self.assertEqual(lines["18"]["tax_amount"], 15)
		self.assertEqual(lines["02"]["base_amount"], 250)

	def test_the_instalments_are_not_deductible_vat(self):
		# a credit: the instalments are paid in excess
		amounts = evaluate(deductible=[{"tax_amount": 52}], instalments=304).amounts
		self.assertEqual(
			[amounts[code] for code in ("26", "29", "30", "33", "34", "35", "51")],
			[52, 52, 304, 0, 304, 356, 356],
		)

		# a balance to pay
		amounts = evaluate(collected=[sale(20, 2000)], instalments=304).amounts
		self.assertEqual(
			[amounts[code] for code in ("28", "29", "33", "34", "35", "54", "56")], [400, 0, 96, 0, 0, 96, 96]
		)

		# an overpayment
		amounts = evaluate(collected=[sale(20, 1000)], instalments=304).amounts
		self.assertEqual([amounts[code] for code in ("28", "33", "34", "35", "56")], [200, 0, 104, 104, 0])

	def test_the_base_of_the_next_instalments(self):
		amounts = evaluate(
			collected=[sale(20, 10000)],
			deductible=[{"tax_amount": 300}, {"tax_amount": 100, "account_number": "445620"}],
			manual=[{"line_code": "11", "base_amount": 1000, "tax_amount": 200}],
		).amounts
		# line 16 - (11 + 12 + 22): the VAT on fixed assets is not taken off
		self.assertEqual(amounts["57"], 2200 - 200 - 300)

	def test_the_refund_is_taken_off_the_credit_carried_forward(self):
		amounts = evaluate(deductible=[{"tax_amount": 500}], refund_requested=200).amounts
		self.assertEqual((amounts["50"], amounts["51"]), (200, 300))
		controls = {
			row["code"]: row
			for row in check_amounts(evaluate(deductible=[{"tax_amount": 100}], refund_requested=140))
		}
		self.assertEqual((controls["refund"]["level"], controls["refund"]["status"]), ("Blocking", "Failed"))
		self.assertEqual(controls["refund_threshold"]["status"], "Failed")

	def test_an_unknown_rate_blocks_and_is_still_owed(self):
		result = evaluate(collected=[sale(17, 100)])
		self.assertEqual(result.unmapped, (100, 17))
		self.assertEqual(result.amounts["56"], 17)
		controls = {row["code"]: row for row in check_amounts(result)}
		self.assertEqual(
			(controls["unmapped"]["level"], controls["unmapped"]["status"]), ("Blocking", "Failed")
		)

	def test_a_nil_return_prints_its_totals(self):
		lines = self.lines()
		self.assertEqual(set(lines), {"16", "19", "26", "49", "50", "51"})
		self.assertFalse(any(row["tax_amount"] for row in lines.values()))

	def test_the_late_lines_are_lines_of_the_form(self):
		codes = get_form(FORM_CA12).lines()
		for code in LATE_LINES.values():
			self.assertIn(code, codes)

	def test_the_due_date(self):
		for period_end, due_date in (
			("2024-12-31", "2025-05-05"),
			("2025-12-31", "2026-05-05"),
			("2026-12-31", "2027-05-04"),
			("2025-06-30", "2025-09-30"),
			("2025-11-30", "2026-02-28"),
		):
			self.assertEqual(get_due_date(period_end), getdate(due_date))


class TestCA12Return(FrenchCompanyTestCase):
	COMPANY = "_Test CA12 Company"

	def setUp(self):
		super().setUp()
		self.set_tax_settings(vat_regime="Réel simplifié", vat_periodicity="Annual")

	def set_tax_settings(self, **values):
		doc = get_or_create(self.company)
		for field, value in values.items():
			doc.db_set(field, value, update_modified=False)
		frappe.clear_document_cache("France Tax Settings", self.company)

	def account(self, number):
		return frappe.db.get_value("Account", {"account_number": number, "company": self.company}, "name")

	def bank(self):
		return self.account("5121") or frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Bank", "is_group": 0}, "name"
		)

	def book(self, posting_date, debit, credit, amount):
		entry = frappe.new_doc("Journal Entry")
		entry.update({"company": self.company, "posting_date": posting_date, "voucher_type": "Journal Entry"})
		entry.append("accounts", {"account": debit, "debit_in_account_currency": amount})
		entry.append("accounts", {"account": credit, "credit_in_account_currency": amount})
		entry.insert()
		entry.submit()
		return entry

	def deduct(self, posting_date, amount):
		return self.book(posting_date, self.account("44566"), self.bank(), amount)

	def pay_instalment(self, posting_date, amount):
		return self.book(posting_date, self.account("44581"), self.bank(), amount)

	def make_return(self, period_start="2025-01-01", period_end="2025-12-31", submit=False, **values):
		doc = frappe.new_doc(DECLARATION)
		doc.update(
			{"company": self.company, "period_start": period_start, "period_end": period_end, **values}
		)
		doc.insert()
		if submit:
			doc.submit()
			doc.reload()
		return doc

	def tax(self, doc, code):
		return next((flt(row.tax_amount) for row in doc.lines if row.line_code == code), 0.0)

	def controls(self, doc):
		return {row["code"]: row for row in frappe.parse_json(doc.controls)}

	def test_the_declaration_type_follows_the_regime(self):
		self.assertEqual(self.make_return().declaration_type, DECLARATION_TYPE_CA12)
		self.assertEqual(self.make_return("2027-01-01", "2027-03-31").declaration_type, DECLARATION_TYPE_CA3)
		chosen = self.make_return("2025-01-01", "2025-01-31", declaration_type=DECLARATION_TYPE_CA3)
		self.assertEqual(chosen.declaration_type, DECLARATION_TYPE_CA3)

		self.set_tax_settings(vat_regime="Réel normal")
		self.assertEqual(self.make_return("2025-02-01", "2025-02-28").declaration_type, DECLARATION_TYPE_CA3)

	def test_the_return_from_its_creation_to_its_entry(self):
		self.pay_instalment("2025-07-24", 304)
		self.deduct("2025-03-10", 52)
		doc = self.make_return(submit=True)

		self.assertEqual(str(doc.due_date), "2026-05-05")
		self.assertEqual(str(doc.payment_due_date), "2026-05-05")
		self.assertEqual((doc.deductible_total, doc.credit_carried_out), (52, 356))
		self.assertEqual([self.tax(doc, code) for code in ("30", "34", "51")], [304, 304, 356])

		summary = doc.get_summary()
		# an entry without a base is a deduction too
		self.assertEqual(summary["data"][-1]["adjustment_amount"], fmt_money(-52, currency="EUR"))
		entry = frappe.get_doc("Journal Entry", doc.make_return_journal_entry())
		amounts = {row.account: flt(row.debit) - flt(row.credit) for row in entry.accounts}
		self.assertEqual(amounts[self.account("44581")], -304)
		self.assertEqual(amounts[self.account("44566")], -52)
		self.assertEqual(sum(amounts.values()), 0)
		entry.submit()

		# the entry clears the instalments: the declared figures do not move
		doc.reload()
		self.assertEqual(doc.get_summary(), summary)

	def test_cancelling_the_return_frees_its_entries(self):
		self.deduct("2025-03-10", 52)
		doc = self.make_return(submit=True)
		self.assertTrue(frappe.db.exists("GL Entry", {"vat_declaration": doc.name}))
		doc.cancel()
		self.assertFalse(frappe.db.exists("GL Entry", {"vat_declaration": doc.name}))

	def test_a_balance_to_pay(self):
		self.book("2025-03-10", self.bank(), self.account("445720"), 400)
		self.pay_instalment("2025-07-24", 304)
		doc = self.make_return()
		doc.append("manual_lines", {"line_code": "5A", "base_amount": 2000})
		doc.save()
		# a journal entry has no base: its VAT follows the rate of the account
		self.assertEqual(doc.amount_to_pay, self.tax(doc, "56"))
		self.assertEqual(doc.amount_to_pay, self.tax(doc, "28") - 304)

	def test_the_credit_goes_to_line_24_of_the_next_return(self):
		self.deduct("2024-03-10", 100)
		previous = self.make_return("2024-01-01", "2024-12-31", submit=True)
		doc = self.make_return()
		self.assertEqual(self.tax(doc, "24"), 100)
		self.assertEqual(self.controls(doc)["credit_carried_in"]["status"], "Passed")

		doc.append("manual_lines", {"line_code": "24", "tax_amount": 5})
		doc.save()
		control = self.controls(doc)["credit_carried_in"]
		self.assertEqual((control["status"], control["level"]), ("Failed", "Blocking"))
		self.assertIn(previous.name, control["detail"])

	def test_a_legacy_previous_return_has_no_known_credit(self):
		self.deduct("2024-03-10", 100)
		previous = self.make_return("2024-01-01", "2024-12-31", submit=True)
		frappe.db.delete("VAT Declaration Line", {"parent": previous.name})
		frappe.db.set_value(DECLARATION, previous.name, "credit_carried_out", 0)

		doc = self.make_return()
		control = self.controls(doc)["credit_carried_in"]
		self.assertEqual((control["status"], control["level"]), ("Failed", "Warning"))

		doc.append("manual_lines", {"line_code": "24", "tax_amount": 100})
		doc.save()
		self.assertEqual(self.controls(doc)["credit_carried_in"]["status"], "Passed")
		doc.submit()

	def test_an_instalment_of_an_earlier_year_is_a_warning(self):
		self.pay_instalment("2024-07-24", 304)
		doc = self.make_return()
		self.assertEqual(self.tax(doc, "30"), 304)
		control = self.controls(doc)["older_instalments"]
		self.assertEqual((control["status"], control["level"]), ("Failed", "Warning"))

		# taken off by hand, it stays on its account
		doc.append("manual_lines", {"line_code": "30", "tax_amount": -304, "account": self.account("44581")})
		doc.save()
		self.assertEqual(self.tax(doc, "30"), 0)
		doc.submit()
		self.assertNotIn(self.account("44581"), doc.get_clearing_amounts())

	def test_the_instalments_of_the_year_are_not_older(self):
		self.pay_instalment("2025-07-24", 304)
		self.assertNotIn("older_instalments", self.controls(self.make_return()))

	def test_a_late_deduction_goes_to_line_25(self):
		self.make_return("2023-01-01", "2023-12-31", submit=True)
		self.deduct("2023-06-10", 60)
		doc = self.make_return("2024-01-01", "2024-12-31")
		self.assertEqual((self.tax(doc, "20"), self.tax(doc, "25")), (0, 60))
		groups = frappe.parse_json(doc.late_entries)["groups"]
		self.assertEqual([group["line_code"] for group in groups], ["25"])

	def test_the_refund_policy(self):
		self.set_tax_settings(vat_refund_policy=REFUND_POLICY_REQUEST, vat_refund_threshold=150)
		self.deduct("2025-03-10", 500)
		doc = self.make_return()
		self.assertEqual((doc.refund_requested, doc.credit_carried_out), (500, 0))
		# the request is on the CA12 itself: no form 3519 to complete
		self.assertNotIn("refund_request", self.controls(doc))
		doc.submit()

	def test_the_credit_imputed_on_the_next_instalments_is_booked(self):
		self.deduct("2025-03-10", 500)
		doc = self.make_return()
		doc.append("manual_lines", {"line_code": "52", "tax_amount": 200, "account": self.account("44581")})
		doc.save()
		doc.submit()
		amounts = doc.get_clearing_amounts()
		self.assertEqual((doc.credit_carried_out, amounts[self.account("44581")]), (300, 200))
		self.assertEqual(sum(amounts.values()), 0)

	def test_a_manual_line_is_a_line_of_the_ca12(self):
		doc = self.make_return()
		doc.append("manual_lines", {"line_code": "T6", "tax_amount": 10})
		self.assertRaises(frappe.ValidationError, doc.save)

	def test_the_worksheet_follows_the_form(self):
		self.deduct("2025-03-10", 52)
		doc = self.make_return()
		worksheet = doc.get_worksheet()
		self.assertEqual([frame.key for frame in worksheet.frames], ["B_due", "B_deductible", "result"])
		self.assertIn("52", frappe.get_print(DECLARATION, doc.name, print_format="CA3"))

		# the lines of an older return do not carry the numbers of the form
		for line in doc.lines:
			line.form = "3310CA3"
		worksheet = doc.get_worksheet()
		self.assertFalse(worksheet.frames)
		self.assertTrue(worksheet.other_lines)

	def make_purchase_invoice(self, vat):
		invoice = frappe.new_doc("Purchase Invoice")
		invoice.update(
			{
				"company": self.company,
				"supplier": "_Test Supplier",
				"currency": "EUR",
				"conversion_rate": 1,
				"posting_date": "2025-03-10",
				"set_posting_time": 1,
				"due_date": "2025-03-10",
				"bill_no": f"CA12-{vat}",
				"bill_date": "2025-03-10",
				"credit_to": frappe.db.get_value("Company", self.company, "default_payable_account"),
			}
		)
		invoice.append(
			"items",
			{
				"item_code": "_Test Non Stock Item",
				"qty": 1,
				"rate": 440.88,
				"expense_account": frappe.db.get_value("Company", self.company, "default_expense_account"),
				"cost_center": f"Main - {self.abbr}",
			},
		)
		invoice.taxes_and_charges = ""
		invoice.taxes = []
		invoice.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": self.account("44566"),
				"description": "VAT",
				"tax_amount": vat,
				"category": "Total",
				"add_deduct_tax": "Add",
				"cost_center": f"Main - {self.abbr}",
			},
		)
		invoice.insert()
		invoice.submit()
		return invoice

	def test_a_vat_amount_below_its_rate_keeps_the_net_total_as_its_base(self):
		frappe.db.set_value("Account", self.account("44566"), "tax_rate", 20)
		invoice = self.make_purchase_invoice(39.69)
		doc = self.make_return()
		self.assertEqual(flt(doc.deductible_vat[0].taxable_amount), 440.88)
		control = self.controls(doc)["document_rates"]
		self.assertEqual((control["status"], control["level"]), ("Failed", "Warning"))
		self.assertIn(invoice.name, control["detail"])

	def test_an_invoice_without_the_tax_of_its_items_keeps_the_net_total_as_its_base(self):
		frappe.db.set_value("Account", self.account("44566"), "tax_rate", 20)
		invoice = self.make_purchase_invoice(39.69)
		frappe.db.set_value("Purchase Invoice Item", {"parent": invoice.name}, "item_tax_rate", "[]")
		doc = self.make_return()
		self.assertEqual(flt(doc.deductible_vat[0].taxable_amount), 440.88)
		self.assertEqual(self.controls(doc)["document_rates"]["status"], "Failed")

	def test_a_vat_amount_at_its_rate_is_no_warning(self):
		frappe.db.set_value("Account", self.account("44566"), "tax_rate", 20)
		self.make_purchase_invoice(88.18)
		doc = self.make_return()
		self.assertAlmostEqual(flt(doc.deductible_vat[0].taxable_amount), 440.9, places=1)
		self.assertNotIn("document_rates", self.controls(doc))

	def test_the_patch_gives_the_annual_legacy_returns_their_period(self):
		from erpnext.patches.dokos.v5_0.set_period_of_legacy_vat_returns import execute

		self.deduct("2023-12-10", 10)
		first = self.make_return(
			"2023-12-01", "2023-12-31", declaration_type=DECLARATION_TYPE_CA3, submit=True
		)
		self.deduct("2024-03-10", 100)
		annual = self.make_return(
			"2024-12-01", "2024-12-31", declaration_type=DECLARATION_TYPE_CA3, submit=True
		)
		self.deduct("2025-12-10", 100)
		monthly = self.make_return(
			"2025-12-01", "2025-12-31", declaration_type=DECLARATION_TYPE_CA3, submit=True
		)
		frappe.db.delete("VAT Declaration Line", {"parent": ("in", [first.name, annual.name, monthly.name])})

		for _run in range(2):
			execute()
			starts = [
				str(frappe.db.get_value(DECLARATION, doc.name, "period_start"))
				for doc in (first, annual, monthly)
			]
			self.assertEqual(starts, ["2023-12-01", "2024-01-01", "2025-12-01"])
