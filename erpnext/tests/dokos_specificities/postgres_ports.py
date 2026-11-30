# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — postgres query-builder ports.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosShareBalanceAllShareholders(ERPNextTestSuite):
	"""@dokos: run without a shareholder filter, the Share Balance report lists every
	non-company shareholder (b3b5dfa77e2); upstream returns no rows. The as-on-date port
	(PR #56723/#56760) passed ``filters.get("shareholder")`` to ``get_all_shares`` instead of
	the loop variable, so the unfiltered report came back empty."""

	def test_unfiltered_report_lists_each_shareholder_holding(self):
		from erpnext.accounts.report.share_balance.share_balance import execute

		if not frappe.db.exists("Share Type", "_Test Dokos Share Type"):
			frappe.get_doc({"doctype": "Share Type", "title": "_Test Dokos Share Type"}).insert()
		holder = (
			frappe.get_doc(
				{"doctype": "Shareholder", "title": "_Test Dokos Share Holder", "company": "_Test Company"}
			)
			.insert()
			.name
		)
		frappe.get_doc(
			{
				"doctype": "Share Transfer",
				"transfer_type": "Issue",
				"date": "2026-06-01",
				"to_shareholder": holder,
				"share_type": "_Test Dokos Share Type",
				"from_no": 1,
				"to_no": 50,
				"no_of_shares": 50,
				"rate": 2,
				"company": "_Test Company",
				"asset_account": "Cash - _TC",
				"equity_or_liability_account": "Creditors - _TC",
			}
		).submit()

		data = execute(frappe._dict({"date": "2026-06-05", "company": "_Test Company"}))[1]

		self.assertIn([holder, "_Test Dokos Share Type", 50, 2, 100], data)


class TestDokosShareLedgerPort(ERPNextTestSuite):
	"""The postgres query-builder port (PR #56051) rewrote Share Ledger's
	``get_all_transfers`` from a conditional query to ``frappe.get_all``. The Share Ledger
	report has no ``reqd`` on its shareholder filter, so running it with only a date must
	list *all* transfers. The shareholder constraint must therefore stay *conditional*:
	applying the ``or_filters`` unconditionally with ``shareholder=None`` resolves to
	``from_shareholder IS NULL OR to_shareholder IS NULL`` and returns the wrong rows."""

	def test_no_shareholder_lists_all_transfers(self):
		from erpnext.accounts.report.share_ledger.share_ledger import get_all_transfers

		with patch("frappe.get_all", return_value=[]) as mocked:
			get_all_transfers("2026-01-01", None)
		_, kwargs = mocked.call_args
		# @dokos-port: no shareholder selected -> no shareholder constraint (list every transfer)
		self.assertIsNone(kwargs.get("or_filters"))

	def test_shareholder_constrains_from_or_to(self):
		from erpnext.accounts.report.share_ledger.share_ledger import get_all_transfers

		with patch("frappe.get_all", return_value=[]) as mocked:
			get_all_transfers("2026-01-01", "_Test Shareholder")
		_, kwargs = mocked.call_args
		self.assertEqual(
			kwargs.get("or_filters"),
			[
				["from_shareholder", "=", "_Test Shareholder"],
				["to_shareholder", "=", "_Test Shareholder"],
			],
		)


class TestDokosAccountsPostgresPort(ERPNextTestSuite):
	"""@dokos: the Postgres port of the accounts/payments queries (PR #56057) rewrote
	several controllers from a standard-ERPNext base while porting raw SQL to the query
	builder. Three @dokos specificities were hit:

	- Mode A (silent): the module-level whitelisted wrapper
	  ``payment_request.check_if_immediate_payment_is_autorized(payment_request)`` was
	  deleted, but ``payment_request.js`` still xcalls it (process-immediately button) ->
	  runtime "method not found". Origin dokos ft-pr-37400.
	- Mode A (reverse drop): ``get_subscription_details`` was *deliberately disabled* in
	  dokos (commented ``# @frappe.whitelist() @dokos: disabled``); the port resurrected it
	  from the commented block as a live whitelisted endpoint.
	- Corruption: ``bank_transaction.py`` was mangled by the merge (duplicated function
	  defs, orphaned ``remove_from_bank_transaction`` body, dropped ``StatusUpdater`` import)
	  -> the module no longer parsed/imported, taking the whole accounts module down."""

	def test_immediate_payment_whitelisted_wrapper_present(self):
		# Mode A: the JS button xcalls the *module-level* whitelisted function by dotted
		# path; deleting it (the port did) breaks the call with no compile-time signal.
		from erpnext.accounts.doctype.payment_request import payment_request

		fn = getattr(payment_request, "check_if_immediate_payment_is_autorized", None)
		self.assertTrue(
			callable(fn),
			"@dokos module-level check_if_immediate_payment_is_autorized wrapper dropped "
			"(payment_request.js still xcalls it)",
		)
		self.assertIn("payment_request", inspect.signature(fn).parameters)

	def test_get_subscription_details_stays_disabled(self):
		# Mode A (reverse): dokos deliberately disabled this whitelisted endpoint; the port
		# un-commented it. It must not be a live module attribute.
		from erpnext.accounts.doctype.payment_request import payment_request

		self.assertFalse(
			hasattr(payment_request, "get_subscription_details"),
			"get_subscription_details was deliberately disabled in dokos (@dokos: disabled); "
			"the postgres port re-enabled it as a live whitelisted endpoint",
		)

	def test_bank_transaction_module_is_intact(self):
		# Corruption guard: the module must import (it stopped parsing on the broken branch),
		# keep the StatusUpdater base, and define each ported helper exactly once.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction as bt_mod
		from erpnext.controllers.status_updater import StatusUpdater

		self.assertTrue(issubclass(bt_mod.BankTransaction, StatusUpdater))
		self.assertTrue(callable(getattr(bt_mod, "remove_from_bank_transaction", None)))
		src = inspect.getsource(bt_mod)
		for name in (
			"get_related_bank_gl_entries",
			"get_total_allocated_amount",
			"remove_from_bank_transaction",
		):
			self.assertEqual(
				src.count(f"\ndef {name}("), 1, f"{name} should be defined exactly once (merge duplicated it)"
			)


class TestDokosQueryPaymentLedgerIsAdvance(ERPNextTestSuite):
	"""@dokos: QueryPaymentLedger surfaces ``is_advance`` on every voucher-outstanding row so
	``update_voucher_outstanding`` can skip the outstanding-amount update for advance vouchers
	(utils.py: ``if outstanding.get("is_advance"): return  # @dokos``).

	The accounts query-builder / postgres port (PR #56111) wrapped every constant-per-group
	column of ``query_voucher_amount`` in ``Max()`` for postgres GROUP BY validity, but dropped
	the ``ple.is_advance`` column entirely -- while the combining CTE still selected
	``Table("vouchers").is_advance``. The "vouchers" CTE no longer projected that column, so the
	query failed at runtime ("Unknown column 'vouchers.is_advance'") for every payment /
	cancellation touching an OUTSTANDING_DOCTYPE (mode A: dropped tagged block, live call site).

	PR #57720 ("key the payment ledger CTEs on account, not Max(account)") re-did exactly the
	same drop: it rewrote ``query_voucher_amount`` from upstream's post-state as a two-level
	query (a ``grouped`` aggregate sub-select joined back to a representative PLE row for the
	free-text columns) and the ``# @dokos`` ``Max(ple.is_advance)`` line went with the old
	projection, while ``Table("vouchers").is_advance`` stayed. Because the projection now has
	two hops, the guard pins both: the aggregate in the inner select *and* its pass-through in
	the outer one."""

	def test_voucher_outstandings_query_runs(self):
		# Execution guard: even with no matching ledger entries the CTE SQL is still built and
		# run, so a dangling `vouchers.is_advance` reference raises a DB error right here. Before
		# the fix this test errored; after it the query executes cleanly.
		from erpnext.accounts.utils import QueryPaymentLedger

		ple = frappe.qb.DocType("Payment Ledger Entry")
		query = QueryPaymentLedger()
		vouchers = [frappe._dict({"voucher_type": "Sales Invoice", "voucher_no": "DOKOS-NONEXISTENT-INV"})]
		rows = query.get_voucher_outstandings(vouchers, common_filter=[ple.party_type == "Customer"])
		# is_advance is part of the projection, so any returned row carries it for the @dokos guard
		for row in rows:
			self.assertIn("is_advance", row)


class TestDokosPostgresQueryParity(ERPNextTestSuite):
	"""@dokos: the Postgres port (PR #56105, continuing #56051/#56057) made several
	link/search queries behave identically on Postgres and MariaDB. These specificities are
	invisible to a MariaDB test site -- the bugs only manifest on Postgres, whose default
	collation is case-sensitive and whose GROUP BY rejects bare non-key selects -- so the
	durable guard is the inline ``# @dokos`` marker plus this source-inspection check. A
	future upstream sync of any of these functions that drops the ``Lower()`` case-folding
	wraps or the extended ``GROUP BY`` would silently re-break the Postgres deployment.

	- queries.item_query / get_project_name: Locate() ranking wrapped in Lower() (case-fold)
	- pick_list.get_pending_work_orders: WO-name Locate() ranking wrapped in Lower()
	- pick_list.get_pick_list_query: selected customer added to GROUP BY (upstream-native since PR #70035,
	  which selects Coalesce(Sales Order customer, Pick List customer))
	- pos_invoice.validate_return_serial_nos: returned serials resolve through
	  SerialBatchIdentity, which case-folds on Postgres (upstream PR #59049 replaced the
	  dokos Lower(POI.serial_no) lookup with this upstream-native equivalent)
	- lead_conversion_time.get_first_contact_date: empty first-contact result returns None
	- queries.get_purchase_receipts / get_purchase_invoices: keep name + supplier_name + title + posting_date
	  in the SELECT (the Asset-form link-dropdown description); the qb conversion (PR #56249)
	  reduced both to name-only while adding DISTINCT -- a silent description regression.
	"""

	def _src(self, fn):
		return inspect.getsource(fn)

	def test_item_query_orderby_is_case_folded(self):
		from erpnext.controllers import queries

		src = self._src(queries.item_query)
		self.assertIn(
			"Locate(Lower(", src, "@dokos Postgres parity: item_query ranking must Lower() both operands"
		)

	def test_get_project_name_orderby_is_case_folded(self):
		from erpnext.controllers import queries

		src = self._src(queries.get_project_name)
		self.assertIn(
			"Locate(Lower(",
			src,
			"@dokos Postgres parity: get_project_name ranking must Lower() both operands",
		)

	def test_pending_work_orders_orderby_is_case_folded(self):
		from erpnext.stock.doctype.pick_list import pick_list

		src = self._src(pick_list.get_pending_work_orders)
		self.assertIn(
			"Locate(Lower(",
			src,
			"@dokos Postgres parity: get_pending_work_orders ranking must Lower() both operands",
		)

	def test_pick_list_query_groups_joined_customer(self):
		from erpnext.stock.doctype.pick_list import pick_list

		src = self._src(pick_list.get_pick_list_query)
		# the selected customer must be in the GROUP BY, not selected bare under
		# GROUP BY pick_list.name (Postgres rejects that). It falls back to the Pick List's own
		# customer for rows without a Sales Order, so the GROUP BY must use the same expression.
		self.assertIn("customer = Coalesce(SALES_ORDER.customer, PICK_LIST.customer)", src)
		self.assertIn(
			"groupby(PICK_LIST.name, customer)",
			src,
			"@dokos Postgres parity: get_pick_list_query must group by the customer it selects",
		)

	def test_pos_returned_serial_lookup_is_case_folded(self):
		from frappe.query_builder.functions import Lower

		from erpnext.accounts.doctype.pos_invoice.pos_invoice import POSInvoice
		from erpnext.stock.serial_batch_identity import SerialBatchIdentity

		# the return check compares resolved Serial No IDs, never raw POI.serial_no text
		src = self._src(POSInvoice.validate_return_serial_nos)
		self.assertIn("get_serial_batch_list_from_item", src)
		self.assertNotIn(".serial_no ==", src)
		# and the number -> ID resolution must case-fold on Postgres
		with patch.object(frappe.db, "db_type", "postgres"):
			key = SerialBatchIdentity("Serial No")._number_key(frappe.qb.DocType("Serial No").serial_no)
		self.assertIsInstance(
			key, Lower, "@dokos Postgres parity: serial number matching must Lower() on Postgres"
		)

	def test_purchase_receipt_invoice_queries_keep_description_columns(self):
		# The link-dropdown description on the Asset form (purchase_receipt / purchase_invoice
		# fields) comes from the extra SELECT columns. The qb conversion dropped title +
		# posting_date down to name-only; restore + guard so a future refactor can't re-drop
		# them. parent-level fields, so DISTINCT still collapses to one row per document.
		from erpnext.controllers import queries

		for fn in (queries.get_purchase_receipts, queries.get_purchase_invoices):
			src = self._src(fn)
			self.assertRegex(
				src,
				r"\.supplier_name\b|[\"']supplier_name[\"']",
				f"{fn.__name__} must select supplier_name for the link-dropdown description",
			)
			self.assertRegex(
				src,
				r"\.title\b|[\"']title[\"']",
				f"{fn.__name__} must select title for the link-dropdown description",
			)
			self.assertRegex(
				src,
				r"\.posting_date\b|[\"']posting_date[\"']",
				f"{fn.__name__} must select posting_date for the link-dropdown description",
			)

	def test_lead_conversion_guards_empty_first_contact(self):
		from erpnext.crm.report.lead_conversion_time import lead_conversion_time

		# a contact that only ever wrote in (no Communication addressed to it) has no first
		# contact: indexing the empty result raised IndexError -> the whole report 500s.
		# Upstream PR #59909 moved the lookup into get_first_contact_date, so the guard checks
		# the behaviour, not a literal.
		email = "_test_dokos_lead_conv_no_first_contact@example.com"
		frappe.get_doc(
			{"doctype": "Communication", "subject": "inbound only", "sender": email, "recipients": ""}
		).insert(ignore_permissions=True)

		self.assertIsNone(
			lead_conversion_time.get_first_contact_date(email),
			"empty first-contact result must be guarded before indexing (no IndexError)",
		)


class TestDokosPaymentEntrySavepointPort(ERPNextTestSuite):
	"""@dokos: the Postgres savepoint series (PR #56630) drifted in two files.

	- Mode A (phantom-code clobber, payment_entry.py): the "savepoint subscription-status
	  update loop" commit targeted a ``trigger_invoice_update_for_subscriptions`` loop that
	  does not exist in dokos. The hunk landed on ``PaymentEntry.is_down_payment()`` instead,
	  *replacing its ``return is_down_payment``* with a loop over an undefined ``invoice_names``
	  calling a nonexistent ``refresh_subscription_status``. Result: ``is_down_payment()``
	  raises ``NameError`` on every call (it is invoked via ``run_method("is_down_payment")``
	  in the get_party_account / down-payment path) -- and even if reached, returns ``None``
	  so every down payment is silently treated as a regular payment. Reverted to the plain
	  ``return``; see also ``subscriptions.test_payment_entry_defines_is_down_payment``.
	- Mode A/B (ledger_merge.py): the "savepoint per-row merge" commit re-tagged the dokos
	  savepoint block from an upstream base, dropping both ``# @dokos`` markers and the
	  ``_()`` i18n wrapper on the ``log_error`` title (FR market). The unconditional rollback
	  is a legitimate fix and was kept; the markers + i18n were restored.
	"""

	def test_is_down_payment_returns_boolean_without_phantom_loop(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry

		# A new doc has no references -> the phantom `for ... in invoice_names` loop would
		# raise NameError here; the correct method returns the boolean flag (False).
		pe = frappe.new_doc("Payment Entry")
		self.assertIs(pe.is_down_payment(), False)
		src = inspect.getsource(PaymentEntry.is_down_payment)
		self.assertIn("return is_down_payment", src)
		self.assertNotIn("invoice_names", src)
		self.assertNotIn("refresh_subscription_status", src)

	def test_ledger_merge_savepoint_keeps_dokos_marker_and_i18n(self):
		from erpnext.accounts.doctype.ledger_merge import ledger_merge

		src = inspect.getsource(ledger_merge.start_merge)
		# the savepoint/rollback are dokos Postgres-compat additions -> keep the marker
		self.assertEqual(src.count("# @dokos"), 2)
		# log_error title stays translated for the FR market
		self.assertIn('_("Ledger merge failed")', src)
