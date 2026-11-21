# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — bank reconciliation matching.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

from unittest.mock import MagicMock, patch

import frappe

from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	get_pe_matching_query,
)
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosBankReconciliationUnallocatedAmountSign(ERPNextTestSuite):
	"""@dokos: get_pe_matching_query compares the Payment Entry amount field against
	``abs(transaction.unallocated_amount)``. MR !11716 (ft-pr-57740, upstream #57740 —
	"match Payment Entries on the bank-side amount") rewrote the amount comparison to pick
	a direction-specific field (received_amount_after_tax / paid_amount_after_tax) but
	dropped the @dokos abs() wrapping, comparing directly against the signed
	unallocated_amount. A withdrawal-side Bank Transaction's unallocated_amount can be
	negative, so a Payment Entry that should exact-match it would compare against a
	negative literal and never match."""

	def test_amount_equality_uses_absolute_unallocated_amount(self):
		transaction = frappe._dict(deposit=0.0, reference_number=None, unallocated_amount=-1250.0)
		common_filters = frappe._dict(bank_account="_Test Bank - _TC")

		query = get_pe_matching_query(
			exact_match=True,
			account_from_to="paid_from",
			transaction=transaction,
			from_date=None,
			to_date=None,
			filter_by_reference_date=0,
			from_reference_date=None,
			to_reference_date=None,
			common_filters=common_filters,
		)
		sql = query.get_sql()

		self.assertIn(
			"1250",
			sql,
			"amount comparison lost its @dokos abs() wrapping (negative unallocated_amount never matches)",
		)
		self.assertNotIn(
			"-1250",
			sql,
			"amount comparison compares against a signed (negative) unallocated_amount",
		)

	def test_create_payment_entry_uses_absolute_bank_amount(self):
		# @dokos: signed transactions must produce positive payment and reconciliation amounts.
		import json

		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool as module

		currencies = {"Bank": "USD", "Party": "INR", "Company": "INR"}
		for deposit, payment_type in ((0, "Pay"), (100, "Receive")):
			with self.subTest(payment_type=payment_type):
				transaction = frappe._dict(
					unallocated_amount=-100, deposit=deposit, bank_account="Bank Account"
				)
				pe = MagicMock()
				pe.precision.return_value = 2
				pe.name = "PAY-TEST"

				def cached_value(doctype, name, field):
					if doctype == "Bank Account":
						return "Bank"
					if field == "company":
						return "Company"
					return currencies[name]

				with (
					patch.object(frappe, "has_permission", return_value=True),
					patch.object(module, "require_party_permission", return_value="Party"),
					patch.object(frappe.db, "get_values", return_value=[transaction]),
					patch.object(frappe, "get_cached_value", side_effect=cached_value),
					patch.object(module, "get_party_account", return_value="Party"),
					patch.object(frappe, "new_doc", return_value=pe),
					patch.object(module, "get_exchange_rate", return_value=2),
					patch.object(module, "_reconcile_vouchers") as reconcile,
				):
					module.create_payment_entry_bts("BT-TEST", party_type="Customer", party="Party")

				self.assertEqual(
					(pe.paid_amount, pe.received_amount), (100, 200) if payment_type == "Pay" else (200, 100)
				)
				self.assertEqual(json.loads(reconcile.call_args.args[1])[0]["amount"], 100)


class TestDokosBankReconciliationBankSideAmount(ERPNextTestSuite):
	"""@dokos: get_pe_matching_query ranks and filters on the amount that actually hits the
	bank account — ``received_amount_after_tax`` when the bank account is the Payment Entry's
	``paid_to`` (a deposit), ``paid_amount_after_tax`` when it is ``paid_from`` (a withdrawal)
	— and returns that same field as ``paid_amount`` so the match card shows what it compared
	(commit cca0f2cc033). Upstream ranks and filters on ``pe.paid_amount``, which differs from
	the displayed amount whenever the two sides of a transfer differ by a charge.

	This is fork-only, untagged code, so the twin tests that covered it in
	``test_bank_reconciliation_tool.py`` read as plain upstream tests: MR !11884 (ft-pr-58688)
	regenerated that file from the upstream base and deleted both of them, together with the
	two ``# @dokos`` helper imports the fork's own tests below them still call."""

	def _sql(self, account_from_to, deposit):
		transaction = frappe._dict(deposit=deposit, reference_number=None, unallocated_amount=1250.0)
		return get_pe_matching_query(
			exact_match=True,
			account_from_to=account_from_to,
			transaction=transaction,
			from_date=None,
			to_date=None,
			filter_by_reference_date=0,
			from_reference_date=None,
			to_reference_date=None,
			common_filters=frappe._dict(bank_account="_Test Bank - _TC"),
		).get_sql()

	def test_a_deposit_matches_on_the_received_side(self):
		sql = self._sql("paid_to", 1250.0)
		self.assertIn(
			"received_amount_after_tax",
			sql,
			"@dokos a deposit no longer matches on the amount received in this bank account",
		)

	def test_a_withdrawal_matches_on_the_paid_side(self):
		sql = self._sql("paid_from", 0.0)
		self.assertIn(
			"paid_amount_after_tax",
			sql,
			"@dokos a withdrawal no longer matches on the amount paid from this bank account",
		)

	def test_the_match_card_shows_the_field_it_compared(self):
		# aliased as paid_amount: the card must display the amount the rank/filter used
		self.assertIn(
			"received_amount_after_tax",
			self._sql("paid_to", 1250.0).split("from")[0],
			"@dokos the deposit match card no longer selects the bank-side amount",
		)


class TestDokosBankReconciliationTestModuleIntegrity(ERPNextTestSuite):
	"""@dokos: ``test_bank_reconciliation_tool.py`` carries fork-owned tests and two fork-only
	helper imports. Ports that re-import the upstream test file wholesale drop them: the
	imports go first (their call sites stay, so the fork tests die on ``NameError``), then the
	untagged fork tests around the upstream insertion anchor. Guarded by binding, not by
	substring — a name is only a module attribute if it is actually imported, and a method is
	only on the class if it is actually defined."""

	@staticmethod
	def _module():
		from erpnext.accounts.doctype.bank_reconciliation_tool import (
			test_bank_reconciliation_tool as module,
		)

		return module

	def test_the_fork_only_helpers_stay_imported(self):
		module = self._module()
		for name in ("get_mode_of_payment_fee_account",):
			self.assertTrue(
				hasattr(module, name),
				f"@dokos {name} is no longer imported: the fork tests calling it raise NameError",
			)

	def test_the_fork_owned_tests_stay_defined(self):
		suite = self._module().TestBankReconciliationTool
		for name in (
			"test_deposit_matches_amount_received_in_bank_account",
			"test_withdrawal_matches_amount_paid_from_bank_account",
			"test_get_mode_of_payment_fee_account",
		):
			self.assertTrue(
				callable(getattr(suite, name, None)),
				f"@dokos TestBankReconciliationTool.{name} was dropped by an upstream re-import",
			)


class TestDokosBankReconciliationForkEndpoints(ERPNextTestSuite):
	"""@dokos: ``preview_payment_entry`` and ``get_mode_of_payment_fee_account`` are fork-only
	whitelisted endpoints the /banking SPA calls (``RecordPaymentModalContent``), and the desk
	Bank Reconciliation page imports the second one at module level. MR !11964 (ft-pr-59144,
	upstream #59144) rewrote the FX block around them and deleted both: the desk page became
	unimportable and the SPA's live exchange-gain/loss preview and bank-charge prefill 404ed.
	A port that rewrites this region must keep the endpoints whitelisted, not merely defined."""

	@staticmethod
	def _module():
		from erpnext.accounts.doctype.bank_reconciliation_tool import (
			bank_reconciliation_tool as module,
		)

		return module

	def test_the_fork_only_endpoints_stay_whitelisted(self):
		module = self._module()
		for name in ("preview_payment_entry", "get_mode_of_payment_fee_account"):
			fn = getattr(module, name, None)
			self.assertTrue(callable(fn), f"@dokos {name} was dropped: its /banking caller 404s")
			self.assertIn(
				fn,
				frappe.whitelisted,
				f"@dokos {name} is no longer whitelisted: its /banking caller 404s",
			)

	def test_the_desk_page_import_of_the_fee_account_helper_resolves(self):
		from erpnext.accounts.page.bank_reconciliation import bank_reconciliation as page

		self.assertTrue(
			callable(getattr(page, "get_mode_of_payment_fee_account", None)),
			"@dokos the desk Bank Reconciliation page no longer imports the fee-account helper",
		)

	def test_the_preview_shares_the_save_paths_fx_helper(self):
		"""@dokos: the preview must run the *same* helper as create_payment_entry_and_reconcile,
		or the rates and difference shown in /banking are not the ones that get saved."""
		import inspect

		module = self._module()
		preview = inspect.getsource(module.preview_payment_entry)
		save = inspect.getsource(module.create_payment_entry_and_reconcile)
		self.assertIn("set_multi_currency_amounts", preview)
		self.assertIn("set_multi_currency_amounts", save)


class TestDokosBankReconciliationSharedForeignCurrency(ERPNextTestSuite):
	"""@dokos: the fork's dropped ``reset_multicurrency_exchange_rates`` existed for one case the
	/banking UI hits and upstream used to get wrong -- the party account and the bank account
	share a foreign currency that still differs from the company currency. MR !11964 converged on
	upstream's ``set_multi_currency_amounts``; this pins that it still resolves a real rate on
	both legs there instead of the 1:1 the SPA sends."""

	def test_shared_foreign_currency_still_resolves_a_real_rate_on_both_legs(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool as module

		pe = frappe._dict(
			company="_Test Company",
			paid_from="_Test Bank USD",
			paid_to="_Test Payable USD",
			payment_type="Pay",
			paid_amount=100.0,
			received_amount=100.0,
			posting_date="2026-01-01",
			precision=lambda _fieldname: 2,
		)
		currencies = {"_Test Company": "INR", "_Test Bank USD": "USD", "_Test Payable USD": "USD"}
		with (
			patch.object(frappe, "get_cached_value", side_effect=lambda _dt, name, _f: currencies[name]),
			patch.object(module, "get_exchange_rate", return_value=3.0),
		):
			module.set_multi_currency_amounts(pe)

		self.assertEqual((pe.source_exchange_rate, pe.target_exchange_rate), (3.0, 3.0))
		# both legs share the currency, so the bank-side amount carries over untouched
		self.assertEqual((pe.paid_amount, pe.received_amount), (100.0, 100.0))

	def test_a_half_filled_preview_document_is_left_alone(self):
		"""@dokos: preview_payment_entry is whitelisted and gets in-flight documents."""
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool as module

		pe = frappe._dict(company="_Test Company", paid_from=None, paid_to=None, payment_type="Pay")
		module.set_multi_currency_amounts(pe)  # must not raise
		self.assertIsNone(pe.get("source_exchange_rate"))


class TestDokosPaymentEntryUnreconciledLegs(ERPNextTestSuite):
	"""@dokos: ``PaymentEntry.update_unreconciled_amount`` is a fork-only field pair that Bank
	Transaction validates every allocation against. It used ``paid_amount`` for BOTH legs, which
	is only right while paid_amount == received_amount. MR !11964 (ft-pr-59144, upstream #59144)
	made the reconciliation tool derive the party side from the bank side, so a Receive's
	paid_to leg became under-stated by the exchange rate and Bank Transaction rejected the
	bank-side allocation with "allocated amount is greater than the unreconciled amount"."""

	@staticmethod
	def _pe(payment_type, paid_amount, received_amount, paid_from=None, paid_to=None):
		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = payment_type
		pe.paid_from = paid_from  # @dokos
		pe.paid_to = paid_to  # @dokos
		pe.paid_amount = paid_amount
		pe.received_amount = received_amount
		pe.update_unreconciled_amount()
		return pe

	def test_a_receive_is_unreconciled_for_its_bank_side_amount(self):
		pe = self._pe("Receive", paid_amount=33.33, received_amount=100.0)
		self.assertEqual(pe.unreconciled_to_amount, 100.0)
		self.assertEqual(pe.unreconciled_from_amount, 0.0)
		self.assertEqual(pe.unreconciled_amount, 100.0)

	def test_a_pay_is_unreconciled_for_its_bank_side_amount(self):
		pe = self._pe("Pay", paid_amount=100.0, received_amount=33.33)
		self.assertEqual(pe.unreconciled_from_amount, 100.0)
		self.assertEqual(pe.unreconciled_to_amount, 0.0)
		self.assertEqual(pe.unreconciled_amount, 100.0)

	def test_an_internal_transfer_keeps_both_legs_in_their_own_currency(self):
		pe = self._pe("Internal Transfer", paid_amount=100.0, received_amount=33.33)
		self.assertEqual((pe.unreconciled_from_amount, pe.unreconciled_to_amount), (100.0, 33.33))

	def test_the_cash_leg_of_an_internal_transfer_is_not_unreconciled(self):
		# @dokos (dokos/dokos#560): a cash deposit is reconciled on its bank leg only
		deposit = self._pe(
			"Internal Transfer", 100.0, 100.0, paid_from="_Test Cash - _TC", paid_to="_Test Bank - _TC"
		)
		self.assertEqual((deposit.unreconciled_from_amount, deposit.unreconciled_to_amount), (0.0, 100.0))
		self.assertEqual(deposit.unreconciled_amount, 100.0)

		withdrawal = self._pe(
			"Internal Transfer", 100.0, 100.0, paid_from="_Test Bank - _TC", paid_to="_Test Cash - _TC"
		)
		self.assertEqual(
			(withdrawal.unreconciled_from_amount, withdrawal.unreconciled_to_amount), (100.0, 0.0)
		)

	def test_the_patch_releases_the_cash_leg_of_submitted_internal_transfers(self):
		# @dokos (dokos/dokos#560)
		from erpnext.patches.dokos.v6_0 import ignore_cash_leg_of_internal_transfers

		pe = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": "_Test Company",
				"payment_type": "Internal Transfer",
				"paid_from": "_Test Cash - _TC",
				"paid_to": "_Test Bank - _TC",
				"paid_amount": 100,
				"received_amount": 100,
				"source_exchange_rate": 1,
				"target_exchange_rate": 1,
				"reference_no": frappe.generate_hash(length=10),
				"reference_date": frappe.utils.nowdate(),
			}
		).insert()
		pe.submit()
		# The values the old code stored: both legs unreconciled
		frappe.db.set_value(
			"Payment Entry",
			pe.name,
			{"unreconciled_from_amount": 100, "unreconciled_amount": 200},
		)

		ignore_cash_leg_of_internal_transfers.execute()

		pe.reload()
		self.assertEqual((pe.unreconciled_from_amount, pe.unreconciled_to_amount), (0.0, 100.0))
		self.assertEqual(pe.unreconciled_amount, 100.0)
		self.assertEqual(pe.status, "Unreconciled")


class TestDokosBankReconciliationStatementSections(ERPNextTestSuite):
	"""@dokos: the Bank Reconciliation Statement report is sectioned (outstanding / incorrectly
	cleared / card accounts / Bank Transaction verification): execute() heads every section with
	get_section_header_row, and the incorrectly-cleared and card Payment Entry queries build an
	IF() through ``frappe.query_builder``. MR !12436 (ft-pr-60024, upstream #60024) resolved its
	conflict on upstream's flat report, deleting the helper and the import while every call site
	stayed -> NameError on every run of the report."""

	def test_section_header_helper_present(self):
		from erpnext.accounts.report.bank_reconciliation_statement import bank_reconciliation_statement

		row = bank_reconciliation_statement.get_section_header_row("Section", "EUR")
		self.assertEqual(row["is_section_header"], 1)
		self.assertEqual(row["account_currency"], "EUR")

	def test_incorrectly_cleared_payment_entry_query_runs(self):
		from erpnext.accounts.report.bank_reconciliation_statement import bank_reconciliation_statement

		filters = frappe._dict(account="_Test Bank - _TC", company="_Test Company", report_date="2000-01-01")
		self.assertEqual(bank_reconciliation_statement._get_incorrectly_cleared_pe(filters), [])

	def test_the_outstanding_section_is_computed_in_execute(self):
		# @dokos: MR !13631 (ft-pr-61266, upstream #61266) resolved -Xtheirs on upstream's flat
		# section 1, dropping outstanding_entries and calling an unimported get_balance_on
		from frappe.utils import strip_html

		from erpnext.accounts.report.bank_reconciliation_statement import bank_reconciliation_statement

		# a GL account carries one Bank Account only: reuse the one other tests may have made
		bank_account = frappe.db.get_value("Bank Account", {"account": "_Test Bank - _TC"})
		if not bank_account:
			bank = frappe.get_doc(doctype="Bank", bank_name="_Test Dokos BRS Sections").insert()
			bank_account = (
				frappe.get_doc(
					doctype="Bank Account",
					account_name="_Test Dokos BRS Sections",
					bank=bank.name,
					is_company_account=1,
					company="_Test Company",
					account="_Test Bank - _TC",
				)
				.insert()
				.name
			)
		filters = frappe._dict(company="_Test Company", bank_account=bank_account, report_date="2000-01-01")
		labels = [
			strip_html(row["payment_entry"])
			for row in bank_reconciliation_statement.execute(filters)[1]
			if row.get("payment_entry")
		]
		self.assertIn("Total Outstanding Cheques and Deposits", labels)


class TestDokosBankRuleSavepoint(ERPNextTestSuite):  # @dokos
	def test_automatic_entry_uses_a_savepoint(self):  # @dokos
		from erpnext.accounts.doctype.bank_transaction_rule.bank_transaction_rule import (
			_create_bank_entry_and_reconcile,
		)

		rule = frappe._dict(auto_reconcile=1, classify_as="Bank Entry", account="Bank")
		transaction = frappe._dict(name="TEST-TRANSACTION")
		with (
			patch.object(frappe.db, "savepoint") as savepoint,
			patch(
				"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.create_bulk_bank_entry_and_reconcile"
			),
		):
			self.assertTrue(_create_bank_entry_and_reconcile(rule, transaction))
		savepoint.assert_called_once_with("bank_transaction_rule_entry")
