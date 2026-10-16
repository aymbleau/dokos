# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from decimal import Decimal

from erpnext.regional.france.intra_eu import scope
from erpnext.regional.france.intra_eu.aggregate import aggregate
from erpnext.regional.france.intra_eu.engine import build_computation_lines, spread
from erpnext.regional.france.intra_eu.regimes import regime_for
from erpnext.regional.france.intra_eu.rounding import round_to_euro
from erpnext.regional.france.tests.intra_eu_fixtures import GOODS_ITEM, sales_row
from erpnext.tests.utils import ERPNextTestSuite

DES = scope.DECLARATION_DES
ERTVA = scope.DECLARATION_ERTVA


def goods(**values):
	return sales_row(item_code=GOODS_ITEM, item_nature=scope.NATURE_GOODS, **values)


def accessory(**values):
	return sales_row(item_code="_Test Transport", item_nature=scope.NATURE_ACCESSORY, **values)


def by_row(lines):
	return {line["source_row"]: line for line in lines}


def declare(rows, kind):
	"""The declaration lines of ``rows``, with the computation lines and their links."""
	lines = build_computation_lines(rows, kind)
	declaration_lines, links = aggregate(lines, kind)
	return lines, declaration_lines, links


class TestIntraEuEngine(ERPNextTestSuite):
	def test_a_mixed_invoice_is_split_between_the_des_and_the_ertva(self):
		rows = [sales_row(row="service", base_net_amount=300.0), goods(row="goods", base_net_amount=1000.0)]

		des = build_computation_lines(rows, DES)
		ertva = build_computation_lines(rows, ERTVA)

		self.assertEqual([line["source_row"] for line in des], ["service"])
		self.assertEqual(des[0]["value"], Decimal("300.0"))
		self.assertIsNone(des[0]["regime"])
		self.assertEqual(des[0]["rule"], "SI.service -> DES")
		self.assertEqual([line["source_row"] for line in ertva], ["goods"])
		self.assertEqual(ertva[0]["value"], Decimal("1000.0"))
		self.assertEqual(ertva[0]["regime"], "21")
		self.assertEqual(ertva[0]["rule"], "SI.goods -> ERTVA 21")
		self.assertEqual(ertva[0]["source_doctype"], "Sales Invoice")
		self.assertEqual(ertva[0]["partner_vat"], "DE123456789")
		self.assertEqual(ertva[0]["partner_country"], "DE")

	def test_a_row_outside_the_intra_eu_family_is_declared_nowhere(self):
		rows = [sales_row(classification="Domestic"), goods(classification="Export")]
		self.assertEqual(build_computation_lines(rows, DES), [])
		self.assertEqual(build_computation_lines(rows, ERTVA), [])

	def test_an_unknown_kind_is_refused(self):
		self.assertRaises(ValueError, build_computation_lines, [sales_row()], "EMEBI")

	def test_the_accessory_costs_are_spread_over_the_goods(self):
		rows = [
			goods(row="g1", base_net_amount=600.0),
			goods(row="g2", base_net_amount=400.0),
			accessory(row="transport", base_net_amount=50.0),
		]

		lines = by_row(build_computation_lines(rows, ERTVA))

		self.assertEqual(set(lines), {"g1", "g2"})
		self.assertEqual(lines["g1"]["accessory_value"], Decimal("30"))
		self.assertEqual(lines["g1"]["value"], Decimal("630"))
		self.assertEqual(lines["g2"]["value"], Decimal("420"))
		self.assertEqual(lines["g2"]["accessory_source_rows"], ("transport",))
		self.assertEqual(build_computation_lines(rows, DES), [], "the accessory belongs to the goods")

	def test_the_accessory_costs_of_one_invoice_stay_on_its_goods(self):
		rows = [
			goods(invoice="A", row="a"),
			accessory(invoice="B", row="b-transport"),
			goods(invoice="B", row="b"),
		]
		lines = by_row(build_computation_lines(rows, ERTVA))
		self.assertEqual(lines["a"]["accessory_value"], 0)
		self.assertEqual(lines["b"]["accessory_value"], Decimal("100.0"))

	def test_the_spread_adds_up_to_the_accessory_cost(self):
		shares = spread(Decimal("10"), [Decimal(1)] * 3)
		self.assertEqual(sum(shares), Decimal("10"))
		self.assertEqual(spread(Decimal("9"), [Decimal(0), Decimal(0)]), [Decimal("4.5"), Decimal("4.5")])

	def test_the_accessory_costs_go_to_the_des_without_goods(self):
		rows = [
			sales_row(row="service", base_net_amount=200.0),
			accessory(row="transport", base_net_amount=30.0),
		]

		des = by_row(build_computation_lines(rows, DES))

		self.assertEqual(set(des), {"service", "transport"})
		self.assertEqual(des["transport"]["rule"], "SI.accessory -> DES")
		self.assertEqual(build_computation_lines(rows, ERTVA), [])
		_, declaration_lines, _ = declare(rows, DES)
		self.assertEqual(declaration_lines[0]["value"], 230)

	def test_a_credit_note_nets_into_the_customer_line_of_the_des(self):
		rows = [
			sales_row(invoice="SINV-1", base_net_amount=1000.0),
			sales_row(invoice="CN-1", row="cn", is_return=1, base_net_amount=-300.0),
		]

		lines, declaration_lines, links = declare(rows, DES)

		self.assertEqual(lines[1]["value"], Decimal("-300.0"))
		self.assertEqual(len(declaration_lines), 1)
		self.assertEqual(declaration_lines[0]["value"], 700)
		self.assertEqual(declaration_lines[0]["computation_count"], 2)
		self.assertEqual(links, [0, 0])

	def test_a_negative_des_net_is_declared_negative(self):
		rows = [
			sales_row(invoice="SINV-1", base_net_amount=100.0),
			sales_row(invoice="CN-1", row="cn", is_return=1, base_net_amount=-250.0),
		]
		_, declaration_lines, _ = declare(rows, DES)
		self.assertEqual(declaration_lines[0]["value"], -150)
		self.assertEqual(declaration_lines[0]["line_number"], 1)

	def test_a_goods_credit_note_is_a_regime_25_minoration(self):
		rows = [
			goods(invoice="SINV-1", base_net_amount=1000.0),
			goods(invoice="CN-1", row="cn", is_return=1, base_net_amount=-400.0),
			accessory(invoice="CN-1", row="cn-transport", is_return=1, base_net_amount=-20.0),
		]

		lines, declaration_lines, _ = declare(rows, ERTVA)

		self.assertEqual(lines[1]["regime"], "25")
		self.assertEqual(lines[1]["value"], Decimal("420.0"))
		self.assertEqual(lines[1]["rule"], "SI.goods -> ERTVA 25")
		self.assertEqual(
			[(line["regime"], line["value"]) for line in declaration_lines], [("21", 1000), ("25", 420)]
		)

	def test_a_debit_note_is_a_regime_26_majoration(self):
		row = goods(is_debit_note=1, return_against="SINV-1", base_net_amount=150.0)
		lines = build_computation_lines([row], ERTVA)
		self.assertEqual(lines[0]["regime"], "26")
		self.assertEqual(lines[0]["value"], Decimal("150.0"))
		self.assertIsNone(regime_for(row, DES))

	def test_rounding_is_half_up_on_the_absolute_value(self):
		cases = {"0.49": 0, "0.50": 1, "-0.50": -1, "-0.49": 0, "2.5": 3, "-2.5": -3, "1234.4999": 1234}
		for value, expected in cases.items():
			with self.subTest(value=value):
				self.assertEqual(round_to_euro(Decimal(value)), expected)
		self.assertEqual(round_to_euro(0.5), 1)
		self.assertEqual(round_to_euro(None), 0)

	def test_the_aggregate_is_rounded_once_after_the_sum(self):
		rows = [sales_row(invoice=f"SINV-{i}", base_net_amount=0.3) for i in range(2)]
		_, declaration_lines, _ = declare(rows, DES)
		self.assertEqual(declaration_lines[0]["unrounded_value"], Decimal("0.6"))
		self.assertEqual(declaration_lines[0]["value"], 1)

	def test_an_aggregate_rounded_to_zero_is_kept_without_a_number(self):
		rows = [
			sales_row(invoice="A", tax_id="DE111111111", base_net_amount=500.0),
			sales_row(invoice="B", tax_id="DE222222222", base_net_amount=0.4),
			sales_row(invoice="C", tax_id="DE333333333", base_net_amount=-0.49),
			sales_row(invoice="D", tax_id="IT12345678901", base_net_amount=80.0),
		]

		_, declaration_lines, _ = declare(rows, DES)

		self.assertEqual(
			[
				(line["partner_vat"], line["line_number"], line["rounded_to_zero"])
				for line in declaration_lines
			],
			[
				("DE111111111", 1, 0),
				("DE222222222", None, 1),
				("DE333333333", None, 1),
				("IT12345678901", 2, 0),
			],
		)
		self.assertEqual(declaration_lines[1]["value"], 0)
		self.assertEqual(declaration_lines[1]["unrounded_value"], Decimal("0.4"))

	def test_excluded_rows_are_returned_with_their_reason_and_never_aggregated(self):
		rows = [
			sales_row(invoice="OK", row="ok"),
			sales_row(invoice="NOVAT", row="no-vat", tax_id=""),
			sales_row(
				invoice="CANARY", row="canary", tax_id="ESB12345678", country_code="ES", postcode="35001"
			),
			sales_row(
				invoice="MONACO", row="monaco", tax_id="FR12345678901", country_code="MC", postcode="98000"
			),
			sales_row(
				invoice="BUS",
				row="bus",
				des_exclusion="Passenger transport",
				des_exclusion_note="Coach hire",
			),
		]

		lines, declaration_lines, links = declare(rows, DES)
		lines = by_row(lines)

		self.assertEqual(lines["ok"]["excluded"], 0)
		expected = {
			"no-vat": (scope.REASON_MISSING_VAT_NUMBER, None),
			"canary": (scope.REASON_EXCLUDED_TERRITORY, "Îles Canaries"),
			"monaco": (scope.REASON_FRENCH_VAT_TERRITORY, "MC"),
			"bus": ("des_passenger_transport", "Coach hire"),
		}
		for row, (reason, note) in expected.items():
			with self.subTest(row=row):
				self.assertEqual(lines[row]["excluded"], 1)
				self.assertEqual(lines[row]["exclusion_reason"], reason)
				self.assertEqual(lines[row]["exclusion_note"], note)
		self.assertEqual(len(declaration_lines), 1)
		self.assertEqual(declaration_lines[0]["computation_count"], 1)
		self.assertEqual(links, [0, None, None, None, None])

	def test_the_item_exclusion_does_not_apply_to_goods(self):
		row = goods(des_exclusion="Passenger transport")
		self.assertEqual(build_computation_lines([row], ERTVA)[0]["excluded"], 0)

	def test_the_numbering_is_stable_by_vat_number_then_regime(self):
		rows = [
			goods(invoice="1", tax_id="IT12345678901", base_net_amount=10.0),
			goods(invoice="2", tax_id="DE123456789", is_return=1, base_net_amount=-5.0),
			goods(invoice="3", tax_id="BE0123456789", base_net_amount=7.0),
			goods(invoice="4", tax_id="DE123456789", base_net_amount=20.0),
		]

		_, forward, _ = declare(rows, ERTVA)
		_, backward, _ = declare(list(reversed(rows)), ERTVA)

		expected = [
			(1, "BE0123456789", "21", 7),
			(2, "DE123456789", "21", 20),
			(3, "DE123456789", "25", 5),
			(4, "IT12345678901", "21", 10),
		]
		for result in (forward, backward):
			self.assertEqual(
				[
					(line["line_number"], line["partner_vat"], line["regime"], line["value"])
					for line in result
				],
				expected,
			)
