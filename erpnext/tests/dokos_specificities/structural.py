# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — structural guards.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
import os
import re
from pathlib import Path
from typing import ClassVar
from unittest import mock

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosStructuralGuards(ERPNextTestSuite):
	"""Cheap, deterministic guards for the regression *classes* the refactor hit:
	a lost module-level export (broke install), a partially-hardcoded constant, and
	stripped DocType fields. Each of these would have caught the original drop instantly."""

	# @dokos: fork-specific Sales Order tests must survive upstream append conflicts.
	def test_sales_order_fork_regression_tests_remain(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import TestSalesOrder

		for name in (
			"test_contact_details_come_from_the_order_contact",
			"test_contact_details_of_another_customer_are_not_read",
			"test_project_estimated_cost_is_the_cost_of_the_lines",
			"test_project_cost_estimate_splits_the_lines_by_cost_type",
			"test_project_estimated_cost_is_the_total_of_the_cost_estimate",
		):
			with self.subTest(test=name):
				self.assertTrue(callable(getattr(TestSalesOrder, name, None)), f"{name} missing")

	# @dokos: Dodock's planning view reads this hook. The -Xtheirs port of PR #64850 (MR !16401)
	# dropped it together with the neighbouring unused has_upload_permission hook.
	def test_planning_hides_inactive_employees(self):
		from erpnext import hooks

		self.assertEqual(hooks.active_record_filters, {"Employee": [["Employee", "status", "=", "Active"]]})

	# @dokos: the auto-reconcile tests of Bank Transaction Rule must survive upstream ports;
	# the -Xtheirs port of PR #69690 (MR !16141) replaced all four with upstream's new test.
	def test_bank_transaction_rule_auto_reconcile_tests_remain(self):
		from erpnext.accounts.doctype.bank_transaction_rule.test_bank_transaction_rule import (
			TestBankTransactionRule,
		)

		for name in (
			"test_validate_auto_reconcile_needs_a_single_account_bank_entry",
			"test_create_bank_entry_and_reconcile_is_off_by_default",
			"test_create_bank_entry_and_reconcile_books_and_reconciles",
			"test_create_bank_entry_and_reconcile_failure_leaves_the_transaction_alone",
		):
			with self.subTest(test=name):
				self.assertTrue(callable(getattr(TestBankTransactionRule, name, None)), f"{name} missing")

	def test_shop_templates_moved_to_webshop_stay_deleted(self):
		# The shop templates live in webshop (550a8ab06e1). The -Xtheirs port of PR #69637
		# (MR !16139) resolved a modify/delete conflict by re-adding product_list.js, which
		# calls an erpnext.templates.pages.product_search endpoint that dokos does not ship.
		templates = Path(frappe.get_app_path("erpnext")) / "templates"
		for relative in (
			"includes/product_list.js",
			"includes/product_page.js",
			"pages/product_search.py",
			"pages/cart.html",
			"pages/cart.js",
		):
			with self.subTest(path=relative):
				self.assertFalse((templates / relative).exists(), f"templates/{relative} is back")

	def test_general_ledger_exports_accounting_journal_helpers(self):
		# adjustment_entry imports these from general_ledger; the refactor moved the
		# definitions out without re-exporting, so the app failed to install.
		from erpnext.accounts import general_ledger

		for name in ("get_accounting_journal", "get_accounting_journal_rules", "get_accounting_number"):
			self.assertTrue(callable(getattr(general_ledger, name, None)), f"{name} missing")

	def test_general_ledger_report_translates_doctype_columns(self):
		# @dokos: the General Ledger report formatter translates the doctype-name columns.
		# Upstream has no formatter there, so the -Xtheirs port of PR #65016 (MR !14710)
		# replaced it with upstream's onload and the labels went back to English.
		js = (
			Path(frappe.get_app_path("erpnext")) / "accounts/report/general_ledger/general_ledger.js"
		).read_text(encoding="utf-8")
		formatter = re.search(r"\n\tformatter: function \(.*?\n\t\},\n", js, re.DOTALL)
		self.assertTrue(formatter, "General Ledger report formatter missing")
		for fieldname in ("voucher_type", "party_type", "against_voucher_type", "voucher_subtype"):
			self.assertIn(f'"{fieldname}"', formatter.group(0))
		self.assertIn("value = __(value)", formatter.group(0))

	def test_cross_party_field_no_map_includes_party_fields(self):
		# the inter-company mappers spread *CROSS_PARTY_FIELD_NO_MAP; the refactor
		# hardcoded a partial subset, leaking tax_category / language / payment_terms.
		from erpnext.accounts.party import CROSS_PARTY_FIELD_NO_MAP

		for field in ("tax_category", "tax_id", "payment_terms_template", "language", "taxes_and_charges"):
			self.assertIn(field, CROSS_PARTY_FIELD_NO_MAP)

	def test_customer_and_supplier_dokos_fields_present(self):
		# the refactor merge stripped these @dokos fields/tabs (restored from develop);
		# Customer.status missing broke subscription invoicing at runtime.
		customer_meta = frappe.get_meta("Customer")
		for field in ("status", "notes", "item_prices"):
			self.assertTrue(customer_meta.has_field(field), f"Customer.{field} missing")

		supplier_meta = frappe.get_meta("Supplier")
		for field in ("activities_tab", "notes_tab", "pricing_tab"):
			self.assertTrue(supplier_meta.has_field(field), f"Supplier.{field} missing")

	def test_customer_and_supplier_primary_contact_fields_keep_pii_flag(self):
		# @dokos: the fetched primary-contact preview fields on Customer (mobile_no, email_id)
		# and Supplier (mobile_no only -- Supplier.email_id never carried the flag) carry
		# is_personal_identification_data (origin 731e76a5f4, data retention policies) so
		# DataRetentionPolicy.get_pii_fields() anonymizes the cached copy, not just the source
		# Contact. PR #57838 (hide the primary address/contact preview section) re-imported both
		# DocType JSONs and replaced the flag with `hidden: 1` -- they are orthogonal properties
		# (get_pii_fields() only reads the PII flag, never `hidden`), so nothing required
		# dropping it. DocType JSON carries no @dokos marker, so nothing else flags the loss:
		# these fields would stop being anonymized on retention.
		import json
		from pathlib import Path

		for doctype, relpath, fields in (
			("Customer", "selling/doctype/customer/customer.json", ("mobile_no", "email_id")),
			("Supplier", "buying/doctype/supplier/supplier.json", ("mobile_no",)),
		):
			path = Path(frappe.get_app_path("erpnext")) / relpath
			schema = json.loads(path.read_text(encoding="utf-8"))
			flagged = {f["fieldname"] for f in schema["fields"] if f.get("is_personal_identification_data")}
			missing = set(fields) - flagged
			self.assertFalse(
				missing,
				f"@dokos: {doctype} fields lost is_personal_identification_data: {sorted(missing)}. "
				"DataRetentionPolicy.get_pii_fields() will no longer anonymize them (GDPR leak). "
				"A DocType JSON re-import dropped the flag (origin 731e76a5f4, data retention "
				"policies) -- re-add it, it is orthogonal to `hidden`.",
			)

	def test_weekly_scheduler_keeps_cash_flow_snapshot_job(self):
		# @dokos: the cash-flow-forecast weekly snapshot job lives in the "weekly"
		# scheduler_events list. PR #56637 added its own weekly job by *replacing* this
		# line instead of appending, silently dropping the snapshot cron. Guard the entry
		# so any future weekly-job addition that clobbers it turns this test red.
		from erpnext import hooks

		weekly = hooks.scheduler_events.get("weekly", [])
		self.assertIn(
			"erpnext.accounts.cash_flow_forecast.snapshot.take_snapshots",
			weekly,
			"@dokos cash-flow snapshot weekly job dropped from scheduler_events['weekly']",
		)

	def test_cron_scheduler_keeps_weekly_project_health_job(self):
		# @dokos: the weekly project health runs on a Monday cron (origin 25b387c81d9). MR !16011
		# (PR #63403) resolved its hooks.py conflict to the upstream side and dropped it.
		from erpnext import hooks

		self.assertIn(
			"erpnext.projects.doctype.project_status_update.project_status_update.record_week",
			hooks.scheduler_events.get("cron", {}).get("0 6 * * 1", []),
			"@dokos weekly project health job dropped from scheduler_events['cron']['0 6 * * 1']",
		)

	def test_every_scheduler_event_resolves(self):
		# @dokos: a port of upstream's "send each campaign step only once a day" deleted
		# send_email_to_leads_or_contacts_hourly but left its hooks.py entry, so the
		# scheduler raised "is not a valid method" every hour. Every path must resolve.
		from erpnext import hooks

		# "cron" maps expressions to lists; every other key is a list.
		groups = [
			group
			for events in hooks.scheduler_events.values()
			for group in (events.values() if isinstance(events, dict) else [events])
		]
		paths = [path for group in groups for path in group]
		broken = []
		for path in paths:
			try:
				frappe.get_attr(path)
			except Exception as e:
				broken.append(f"{path}: {e}")
		self.assertEqual(broken, [], "scheduler_events entries that no longer resolve")

	def test_hooks_keep_pappers_after_migrate(self):
		# @dokos: the pappers entry of `after_migrate` is dokos-only, so every port that adds a
		# hook in the after_install region lands right on top of it. PR #56674 *replaced* it with
		# after_app_install/after_app_uninstall; PR #67235 added a second `after_migrate = ...`
		# line that overrode it. Nothing crashes: pappers.api.after_migrate stays defined (and
		# unit-tested), it just never runs again, so the Public Information tab silently merges
		# into a standard tab on migrate.
		from erpnext import hooks

		for method in (
			"erpnext.regional.france.pappers.api.after_migrate",
			"erpnext.setup.doctype.territory.territory.restrict_customer_territory_permissions",
		):
			self.assertIn(method, hooks.after_migrate, "after_migrate hook dropped from hooks.py")
			# the hook target must resolve -- a renamed/moved function fails the same way
			self.assertTrue(callable(frappe.get_attr(method)))

	def test_hooks_keep_payment_reference_doctypes(self):
		# @dokos: `payment_reference_doctypes` is a dokos-only hook — it registers Payment
		# Request as an implementer of the payments app's PaymentReferenceDocument protocol
		# (payments/reference_document.py reads it via frappe.get_hooks). Upstream has no such
		# key, so it sits alone right above `doc_events` and any port that rewrites that region
		# lands on it: PR #57352 deleted it wholesale while extending doc_events["*"]. Nothing
		# raises — the payment callbacks (on_payment_paid / on_payment_failed / get_tx_data)
		# simply stop being dispatched to Payment Request.
		from erpnext import hooks

		mapping = getattr(hooks, "payment_reference_doctypes", None)
		self.assertIsInstance(
			mapping,
			dict,
			"@dokos payment_reference_doctypes hook dropped from hooks.py — the payments app "
			"can no longer route payment callbacks to Payment Request",
		)
		self.assertEqual(
			mapping.get("Payment Request"),
			"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest",
			"@dokos payment_reference_doctypes no longer maps Payment Request",
		)
		# the referenced controller must resolve — a moved class fails the same way
		controller = frappe.get_attr(mapping["Payment Request"])
		self.assertTrue(callable(controller))

		# @dokos: registering the doctype is only half the contract — the controller must also
		# implement the protocol methods, and payments/controllers/payment_controller.py
		# dispatches them behind `hasattr(ref, ...)`, so a missing method is a *silent* no-op:
		# the gateway confirms, nothing settles, no Payment Entry is created, nothing raises.
		# MR !11283 (port of erpnext#57899) proved the hook check alone is blind — that PR's
		# `restrict_globals=True` hunk anchored on a `get_message` body dokos does not have,
		# landed at the wrong offset, and consumed the whole `on_payment_paid` method while
		# leaving this hook untouched. Assert the methods themselves.
		for method in ("on_payment_paid", "on_payment_failed", "on_payment_refunded"):
			self.assertTrue(
				callable(getattr(controller, method, None)),
				f"@dokos PaymentRequest.{method} dropped — the payments app dispatches the "
				"PaymentReferenceDocument protocol via hasattr(), so online payments silently "
				"stop being settled instead of raising",
			)

	def test_hooks_keep_contact_portal_role_update(self):
		# @dokos: saving a Contact gives its portal user the role profile of the Customer /
		# Supplier it is linked to (erpnext.portal.utils.update_contact_user_roles). Upstream
		# has no Contact on_update handler of its own until PR #59949 moved the call-log
		# linking there; the port wrote upstream's string over the fork's (MR !12892). Nothing
		# raises — portal users simply stop receiving their roles.
		from erpnext import hooks

		handlers = hooks.doc_events["Contact"].get("on_update") or []
		if isinstance(handlers, str):
			handlers = [handlers]
		self.assertIn(
			"erpnext.portal.utils.update_contact_user_roles",
			handlers,
			"@dokos Contact on_update hook (portal user role profiles) dropped from hooks.py",
		)
		self.assertTrue(callable(frappe.get_attr("erpnext.portal.utils.update_contact_user_roles")))

	def test_invoice_controllers_import_no_phantom_utils_symbol(self):
		# @dokos: upstream's accounts.utils has `refresh_subscription_status`; dokos never ported
		# it (subscriptions live elsewhere). The port of erpnext#59472 (MR !12111) rewrote the
		# `from erpnext.accounts.utils import (...)` block of both invoice controllers from the
		# upstream base, dragging that name in -> ImportError the moment either module loads,
		# i.e. no Sales/Purchase Invoice can be opened, saved or submitted.
		import importlib

		from erpnext.accounts import utils

		self.assertFalse(hasattr(utils, "refresh_subscription_status"))
		for module in (
			"erpnext.accounts.doctype.sales_invoice.sales_invoice",
			"erpnext.accounts.doctype.purchase_invoice.purchase_invoice",
		):
			src = Path(importlib.util.find_spec(module).origin).read_text()
			self.assertNotIn(
				"refresh_subscription_status", src, f"{module} imports an upstream-only accounts.utils name"
			)
			importlib.reload(importlib.import_module(module))

	def test_sales_invoice_submit_and_cancel_refresh_sales_order_collection(self):
		# @dokos: Sales Invoice on_submit/on_cancel recompute the collection of the Sales Orders
		# they bill. The port of erpnext#59548 (MR !13962) resolved its conflict with -Xtheirs and
		# replaced both calls with upstream's return-status block, so collections went stale.
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		for method in ("on_submit", "on_cancel"):
			self.assertIn(
				"update_collection_of_invoice(self.name)",
				inspect.getsource(getattr(SalesInvoice, method)),
				f"@dokos Sales Order collection update dropped from SalesInvoice.{method}",
			)

	def test_pre_submit_validation_wired_into_controllers(self):
		# @dokos: erpnext#59472 moved the preview-mode pre-submit checks from a doc_events hook
		# into each controller's validate(). Keep every doctype that ran them wired with the
		# checks that actually execute (Purchase Receipt / Delivery Note never had
		# check_prev_docstatus, so dropping it there is behaviour-neutral).
		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder
		from erpnext.stock.doctype.delivery_note.delivery_note import DeliveryNote

		expected = {
			SalesInvoice: ("check_prev_docstatus=True", "check_credit_limit=True"),
			PurchaseInvoice: ("check_prev_docstatus=True",),
			SalesOrder: ("check_credit_limit=True",),
			DeliveryNote: ("check_credit_limit=True", "check_packed_qty=True"),
		}
		for cls, flags in expected.items():
			src = inspect.getsource(cls.validate)
			call = re.search(r"pre_submit_validation\(self[^)]*\)", src)
			self.assertIsNotNone(call, f"{cls.__name__}.validate no longer runs pre_submit_validation")
			for flag in flags:
				self.assertIn(flag, call.group(0), f"{cls.__name__} lost {flag}")

	def test_hooks_keep_dokos_branding(self):
		# @dokos: source_link + app_logo_url point at the dokos fork, not upstream
		# frappe/erpnext. PR #56656 re-exported the workspaces from a *stock* ERPNext
		# instance, which regenerated hooks.py and reverted both to upstream values —
		# app_logo_url even pointed at erpnext-logo.svg, which does not exist in this
		# fork (broken desk logo). Guard the branding so the next workspace export that
		# runs on a non-dokos site turns this test red.
		from erpnext import hooks

		self.assertEqual(
			hooks.source_link,
			"https://gitlab.com/dokos/dokos",
			"@dokos source_link reverted to upstream frappe/erpnext",
		)
		self.assertEqual(
			hooks.app_logo_url,
			"/assets/erpnext/images/dokos_logo.svg",
			"@dokos app_logo_url reverted to upstream (erpnext-logo.svg does not exist)",
		)
		# the referenced logo asset must actually exist in the fork
		logo_path = os.path.join(frappe.get_app_path("erpnext"), "public/images/dokos_logo.svg")
		self.assertTrue(os.path.exists(logo_path), "dokos_logo.svg missing from erpnext/public/images")

	def test_hooks_apps_screen_keeps_dokos_logo(self):
		# @dokos: the apps-screen entry carries the dokos logo. PR #59709 (setup-wizard copy)
		# re-imported upstream's block and pointed it at erpnext-logo.svg, which does not exist
		# in this fork. The route stays upstream's app_home: "/desk" is the apps screen itself,
		# so the Dokos tile would route to the page it is on and do nothing.
		from erpnext import hooks

		entry = next(app for app in hooks.add_to_apps_screen if app["name"] == "erpnext")
		self.assertEqual(entry["logo"], "/assets/erpnext/images/dokos_logo.svg")

	def test_setup_wizard_has_no_demo_data_stage(self):
		# @dokos: dokos ships no demo-data stage (setup_demo is commented out in setup_wizard.py and
		# the checkbox is absent from setup_wizard.js). PR #59709 re-enabled the stage, which
		# references the undefined `setup_demo` -> NameError on every setup with the box ticked.
		from erpnext.setup.setup_wizard.setup_wizard import get_setup_stages

		stages = get_setup_stages(frappe._dict(setup_demo=1))
		fns = [task["fn"].__name__ for stage in stages for task in stage["tasks"]]
		self.assertNotIn("setup_demo", fns)

		js_path = os.path.join(frappe.get_app_path("erpnext"), "public/js/setup_wizard.js")
		with open(js_path) as f:
			self.assertNotIn('fieldname: "setup_demo"', f.read())

	def test_bank_transaction_category_tree_view(self):
		# @dokos: Bank Transaction Category is a fork-only tree (is_tree). PR #60658's hooks.py
		# conflict was resolved to upstream's treeviews list, dropping it -> /app/bank-transaction-
		# category/view/tree stopped resolving.
		from erpnext import hooks

		self.assertIn("Bank Transaction Category", hooks.treeviews)

	def test_payment_collection_fields_present(self):
		# @dokos: the "Request Payment" UX adds a standard "Payment Collection" tab +
		# section + HTML field to Sales Invoice / Sales Order / Subscription. These live
		# in the upstream DocType JSON (no @dokos comment marker is possible there), so an
		# upstream JSON re-import would silently drop them and break the lifecycle section.
		fields = {
			"dokos_payment_collection_tab": "Tab Break",
			"dokos_payment_request_section": "Section Break",
			"dokos_payment_request_status": "HTML",
		}
		for doctype in ("Sales Invoice", "Sales Order", "Subscription"):
			meta = frappe.get_meta(doctype)
			for fieldname, fieldtype in fields.items():
				df = meta.get_field(fieldname)
				self.assertIsNotNone(df, f"{doctype}.{fieldname} missing")
				self.assertEqual(df.fieldtype, fieldtype, f"{doctype}.{fieldname} should be {fieldtype}")

	def test_make_reverse_gl_entries_keeps_the_dokos_cancel_guards(self):
		# @dokos: make_reverse_gl_entries balance-checks a gl_map the caller built (stored rows
		# carry a name, a built map does not; 57512974f06) and skips the Payment Ledger reversal
		# when cancel_payment_ledger_entries is False. The -Xtheirs port of PR #69694
		# (MR !16140) dropped both blocks.
		from erpnext.accounts import general_ledger
		from erpnext.regional.doctype.france_tax_declaration_preparation import (
			france_tax_declaration_preparation as declaration_module,
		)

		def reverse(name, cancel_payment_ledger_entries):
			row = frappe._dict(
				voucher_type="Journal Entry",
				voucher_no="JV-DOKOS-GUARD",
				company="_Test Company",
				posting_date="2025-03-10",
				debit=100,
				credit=0,
				debit_in_account_currency=100,
				credit_in_account_currency=0,
				remarks="guard",
				accounting_journal="VT",
			)
			if name:
				row.name = name
			with (
				mock.patch.object(declaration_module, "check_vat_declaration_before_cancel"),
				mock.patch.object(general_ledger, "process_debit_credit_difference") as balance,
				mock.patch.object(general_ledger, "create_payment_ledger_entry") as ple,
				mock.patch.object(general_ledger, "validate_accounting_period"),
				mock.patch.object(general_ledger, "check_freezing_date"),
				mock.patch.object(general_ledger, "validate_against_pcv"),
				mock.patch.object(general_ledger, "set_as_cancel"),
				mock.patch.object(general_ledger, "get_accounting_number", return_value="AEN-GUARD"),
				mock.patch.object(general_ledger, "make_entry"),
			):
				general_ledger.make_reverse_gl_entries(
					gl_entries=[row], cancel_payment_ledger_entries=cancel_payment_ledger_entries
				)
			return balance.called, ple.called

		self.assertEqual(reverse(None, True), (True, True), "a caller-built gl_map is not balance-checked")
		self.assertEqual(reverse("GLE-DOKOS-GUARD", True), (False, True), "stored rows are balance-checked")
		self.assertEqual(
			reverse("GLE-DOKOS-GUARD", False)[1],
			False,
			"cancel_payment_ledger_entries=False still reverses the Payment Ledger",
		)

	def test_make_reverse_gl_entries_binds_accounting_number(self):
		# @dokos: reverse entries reuse the source voucher's accounting-entry number.
		# The PR #56110 merge dropped the `accounting_number = get_accounting_number(...)`
		# assignment but kept `new_gle["accounting_entry_number"] = accounting_number`,
		# leaving a dangling reference -> NameError on every voucher cancellation.
		from erpnext.accounts.general_ledger import make_reverse_gl_entries

		source = inspect.getsource(make_reverse_gl_entries)
		assign_at = source.find("accounting_number = get_accounting_number(")
		use_at = source.find('["accounting_entry_number"] = accounting_number')
		self.assertGreaterEqual(
			assign_at, 0, "accounting_number assignment dropped from make_reverse_gl_entries"
		)
		self.assertGreater(use_at, assign_at, "accounting_number used before it is assigned")

	def test_profitability_handlers_include_sales_invoice(self):
		# @dokos: the live profit-margin feature (#666) recomputes line gross profit / GP% /
		# markup% client-side. The three SellingController handlers were gated to
		# ["Sales Order", "Quotation"], excluding Sales Invoice, so margins never refreshed
		# live on invoice lines (only server-side on save) — while update_profit_margin_totals
		# and selling_controller already included "Sales Invoice". A prettier/upstream re-import
		# is prone to re-restricting these guards; keep the invoice in each handler.
		path = os.path.join(frappe.get_app_path("erpnext"), "public/js/utils/sales_common.js")
		with open(path) as f:
			source = f.read()

		for handler in ("gross_profit_percentage", "markup_percentage", "set_gross_profit"):
			# anchor on the method *definition* (line-start + 3-tab indent), not a
			# `this.set_gross_profit(...)` call site that appears earlier in the file.
			start = source.find(f"\n\t\t\t{handler}(")
			self.assertGreaterEqual(start, 0, f"{handler} missing from sales_common.js")
			# scan the handler body up to the start of the next method definition
			body = source[start + 1 : source.find("\n\t\t\t}", start)]
			self.assertIn(
				'"Sales Invoice"',
				body,
				f"@dokos profitability handler {handler} no longer includes Sales Invoice (#666)",
			)

	def test_party_module_class_bases_are_bound(self):
		# @dokos: PR #57124 and PR #57179 both rewrote the website_list_for_contact import
		# block in supplier.py / customer.py and swallowed the adjacent
		# `from erpnext.crm.utils import CRMNote` while `class Supplier(TransactionBase,
		# CRMNote)` kept referencing it -> NameError at class definition, module dead on
		# import (every CI shard died at install-app). AST-check that each top-level class
		# base identifier is bound at module level, WITHOUT importing the module -- an
		# import crash here must produce a precise failure, not a collection error.
		import ast
		import builtins

		for parts in (
			("buying", "doctype", "supplier", "supplier.py"),
			("selling", "doctype", "customer", "customer.py"),
		):
			path = frappe.get_app_path("erpnext", *parts)
			with open(path) as f:
				tree = ast.parse(f.read())

			bound = set(dir(builtins))
			for node in tree.body:
				if isinstance(node, ast.Import):
					bound.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
				elif isinstance(node, ast.ImportFrom):
					bound.update(alias.asname or alias.name for alias in node.names)
				elif isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
					bound.add(node.name)
				elif isinstance(node, ast.Assign):
					bound.update(t.id for t in node.targets if isinstance(t, ast.Name))

			for node in tree.body:
				if isinstance(node, ast.ClassDef):
					for base in node.bases:
						if isinstance(base, ast.Name):
							self.assertIn(
								base.id,
								bound,
								f"{parts[-1]}: class {node.name} base `{base.id}` is not imported/"
								"defined at module level -- an import-block rewrite dropped it "
								"(CRMNote clobber pattern, PR #57124 / #57179)",
							)

	def test_global_defaults_keeps_pappers_field_order(self):
		# @dokos: the Pappers tab fields live in the upstream global_defaults.json, so they carry
		# no @dokos marker and a wholesale field_order re-import drops them silently. PR #57124
		# did exactly that: the field *definitions* survived, so nothing looked lost, but
		# DocType.prepare_for_import() appends fields missing from field_order at the *end*, in
		# raw fields-array order. That pushed enable_pappers below pappers_api_key /
		# pappers_update_interval -- the two fields whose depends_on it gates -- so the tab
		# opened showing only a help block, with section_break_cdgg left dangling and empty.
		# Assert the *rendered* order (not just presence), because presence never broke.
		import json

		path = frappe.get_app_path("erpnext", "setup", "doctype", "global_defaults", "global_defaults.json")
		with open(path) as f:
			schema = json.load(f)

		fieldnames = [df["fieldname"] for df in schema["fields"]]
		field_order = schema.get("field_order") or fieldnames

		# every field_order entry must resolve to a real field -- the port also left a dead
		# "demo_company" entry behind, which prepare_for_import silently skips
		for fieldname in field_order:
			self.assertIn(
				fieldname, fieldnames, f"global_defaults.json field_order entry {fieldname} has no field"
			)

		# replicate DocType.prepare_for_import(): field_order first, then the leftovers appended
		rendered = [fn for fn in field_order if fn in fieldnames]
		rendered += [fn for fn in fieldnames if fn not in field_order]

		expected = [
			"pappers_tab",
			"pappers_help",
			"enable_pappers",
			"section_break_cdgg",
			"pappers_api_key",
			"pappers_update_interval",
		]
		self.assertEqual(
			[fn for fn in rendered if fn in expected],
			expected,
			"@dokos Pappers tab field order broken in global_defaults.json -- enable_pappers must "
			"come before the pappers_api_key / pappers_update_interval fields that depend on it",
		)

	def test_sales_order_keeps_dokos_field_order(self):
		# @dokos: Sales Order carries three blocks of fork-only fields that live in the
		# upstream sales_order.json and therefore carry no @dokos marker: the margin /
		# markup section, the Subscription & Auto Repeat tab, and the Payment Collection
		# tab whose dokos_payment_request_status HTML field is what
		# public/js/accounts/payment_collection.js renders into.
		#
		# The Proforma Invoice branch (ft-pr-57263) saved this DocType from the form
		# builder on a site that did not have them: the regenerated field_order dropped
		# all fifteen entries and the Payment Collection field *definitions* were replaced
		# outright by proforma_tab / proforma_html. Nothing crashed -- the payment section
		# renderer bails out silently on a missing field, and DocType.prepare_for_import()
		# appends field_order orphans at the *end* of the form, so the margin section and
		# the subscription tab merely drifted past "Connections". Assert both presence and
		# rendered position; presence alone never broke for the twelve orphaned fields.
		import json

		path = frappe.get_app_path("erpnext", "selling", "doctype", "sales_order", "sales_order.json")
		with open(path) as f:
			schema = json.load(f)

		fieldnames = [df["fieldname"] for df in schema["fields"]]
		field_order = schema.get("field_order") or fieldnames

		dokos_fields = [
			"margin_section",
			"markup_percentage",
			"column_break_zpzm",
			"gross_profit_percentage",
			"subscription__auto_repeat_tab",
			"auto_repeat_section",
			"from_date",
			"to_date",
			"column_break_108",
			"subscription",
			"auto_repeat",
			"update_auto_repeat_reference",
			"dokos_payment_collection_tab",
			"dokos_payment_request_section",
			"dokos_payment_request_status",
		]
		for fieldname in dokos_fields:
			self.assertIn(fieldname, fieldnames, f"@dokos Sales Order field {fieldname} dropped")

		# replicate DocType.prepare_for_import(): field_order first, then the leftovers appended
		rendered = [fn for fn in field_order if fn in fieldnames]
		rendered += [fn for fn in fieldnames if fn not in field_order]

		connections_at = rendered.index("connections_tab")
		for fieldname in dokos_fields:
			self.assertLess(
				rendered.index(fieldname),
				connections_at,
				f"@dokos Sales Order field {fieldname} dropped from field_order -- "
				"prepare_for_import appends it after the Connections tab",
			)

	def test_company_restriction_module_has_no_unbound_globals(self):
		# PR #57356 is a *follow-up* perf commit sitting on top of four upstream commits
		# ("enforce company restrictions at transaction level" and friends) that Dokos had
		# not ported yet. Resolving the conflict by pasting upstream's post-state of the
		# hunk region dragged validate_transaction_company / get_master_references /
		# get_blocked_masters into the fork *without* their prerequisites: the
		# `from collections import defaultdict` and `from frappe.utils import comma_and`
		# imports, the RESTRICTABLE_MASTER_DOCTYPES / COMPANY_RESTRICTION_EXEMPT_DOCTYPES
		# constants, the CompanyRestrictionError class and the doc_events wiring all live
		# *outside* the diff hunks, so none of them came over. The module still imported
		# cleanly and no marker was dropped -- the six names only blow up as NameError when
		# a function body actually runs, and nothing called them because the hook was
		# missing too. Assert every global a function references is actually bound.
		from erpnext.stock.doctype.company_restriction import company_restriction

		self.assertEqual(
			unbound_global_names(company_restriction),
			[],
			"company_restriction.py references names that are never imported or defined -- "
			"a port pasted code whose prerequisites (imports/constants/classes) were left behind",
		)

	def test_company_restriction_test_module_has_no_unbound_globals(self):
		# @dokos: the fork drops upstream's `make_customer` import from this test module and
		# builds customers through make_restrictable_customer (upstream's helper leaves
		# customer_group unset, which a Dokos site rejects). Upstream PR #59462 added three
		# tests calling the bare make_customer(); pasted as-is they raise NameError at run
		# time only, so bind-check the test module the same way as the controller.
		from erpnext.stock.doctype.company_restriction import test_company_restriction

		self.assertEqual(
			unbound_global_names(test_company_restriction),
			[],
			"test_company_restriction.py references names that are never imported or defined -- "
			"route new customers through make_restrictable_customer instead of make_customer",
		)

	def test_setup_install_modules_have_no_unbound_globals(self):
		# @dokos: upstream PR#57217 (i18n get_label context) replaced the
		# `from erpnext.setup.utils import identity as _` import with `from frappe import N_
		# as _` in both erpnext.setup.install and erpnext.setup.setup_wizard.operations.
		# install_fixtures. Since that import line sat directly above two unrelated @dokos-only
		# imports -- `update_domains` (install.py, called from after_install(); removed since
		# with the domains, dokos/dokos#603) and
		# `create_default_success_action` (install_fixtures.py, called from
		# install_fixtures(), moved there from install.py so it can use translations) -- the
		# port's line-based diff application dropped both alongside it. Neither call site was
		# touched, so both modules still imported cleanly; the NameError only fires when
		# after_install()/install_fixtures() actually run during `bench new-site` /
		# `bench install-app`.
		from erpnext.setup import install
		from erpnext.setup.setup_wizard.operations import install_fixtures

		for module in (install, install_fixtures):
			self.assertEqual(
				unbound_global_names(module),
				[],
				f"{module.__name__} references names that are never imported or defined -- "
				"a port dropped an @dokos import that sat next to an unrelated changed line",
			)

	def test_customer_group_module_has_no_unbound_globals(self):
		# @dokos: CustomerGroup.on_update enqueues update_role_for_users for every customer
		# of the group (role-profile sync, no upstream equivalent and no marker). PR #60153
		# added a price-list import on the same line and its -Xtheirs conflict resolution
		# swallowed `from erpnext.portal.utils import update_role_for_users` -> the module
		# still imports, the NameError only fires when a Customer Group with customers is
		# saved.
		from erpnext.setup.doctype.customer_group import customer_group

		self.assertEqual(
			unbound_global_names(customer_group),
			[],
			"customer_group.py references names that are never imported or defined -- "
			"a port replaced the update_role_for_users import (PR #60153)",
		)

	def test_supplier_group_module_has_no_unbound_globals(self):
		# @dokos: SupplierGroup.update_user_role (on_update) enqueues update_role_for_users for
		# the group's suppliers. The -Xtheirs port of PR #61829 (MR !13896) replaced that import
		# with upstream's validate_party_account_rows import -> NameError on every save.
		from erpnext.setup.doctype.supplier_group import supplier_group

		self.assertEqual(
			unbound_global_names(supplier_group),
			[],
			"supplier_group.py references names that are never imported or defined -- "
			"a port replaced the update_role_for_users import (PR #61829)",
		)

	def test_transaction_base_module_has_no_unbound_globals(self):
		# @dokos: TransactionBase.process_item_selection calls validate_item_exists before it
		# fetches item details. The -Xtheirs port of PR #62358 (MR !13967) rewrote the
		# get_item_details import line for its UOM check and dropped that name -> NameError
		# each time an item is picked on a transaction form.
		from erpnext.utilities import transaction_base

		self.assertEqual(
			unbound_global_names(transaction_base),
			[],
			"transaction_base.py references names that are never imported or defined -- "
			"a port replaced the validate_item_exists import (PR #62358)",
		)

	def test_sales_order_module_has_no_unbound_globals(self):
		# @dokos: SalesOrder.on_submit/on_cancel and update_items refresh the Payment Collection
		# totals through update_sales_order_collection. The -Xtheirs port of PR #63540 (MR !14349)
		# rewrote the check_credit_limit import line and dropped that name -> NameError on submit.
		from erpnext.selling.doctype.sales_order import sales_order

		self.assertEqual(
			unbound_global_names(sales_order),
			[],
			"sales_order.py references names that are never imported or defined -- "
			"a port replaced the update_sales_order_collection import (PR #63540)",
		)

	def test_sales_order_update_after_submit_refreshes_payment_collection(self):
		# @dokos: a Sales Order changed after submit refreshes its Payment Collection totals.
		# The -Xtheirs port of PR #68326 (MR !15505) replaced that call with upstream's project
		# refresh; both must run.
		from erpnext.selling.doctype.sales_order import sales_order

		order = mock.Mock(spec=sales_order.SalesOrder)
		order.name = "_Test Dokos Sales Order"
		order.get_doc_before_save.return_value = None
		with mock.patch.object(sales_order, "update_sales_order_collection") as update_collection:
			sales_order.SalesOrder.on_update_after_submit(order)

		update_collection.assert_called_once_with([order.name])
		order.update_project.assert_called_once_with(None)

	def test_sales_order_status_change_refreshes_payment_collection(self):
		# @dokos: every Sales Order status change refreshes its Payment Collection (a closed order
		# owes only what was billed). The -Xtheirs port of PR #67504 (MR !15836) replaced that
		# call with upstream's "close inward orders only on Closed" block.
		from erpnext.selling.doctype.sales_order.services import status as status_module

		for status in ("Closed", "On Hold"):
			with self.subTest(status=status):
				order = mock.Mock(name="order", docstatus=1, status="To Bill")
				order.name = "_Test Dokos Sales Order"
				service = status_module.StatusService(order)
				with (
					mock.patch.object(status_module, "update_sales_order_collection") as update_collection,
					mock.patch.object(status_module, "SubcontractingService"),
					mock.patch.object(status_module, "clear_doctype_notifications"),
					mock.patch.object(service, "check_modified_date"),
					mock.patch.object(service, "_validate_no_reserved_stock"),
				):
					service.update_status(status)

				update_collection.assert_called_once_with([order.name])

	def test_stock_controller_module_has_no_unbound_globals(self):
		# @dokos: the -Xtheirs port of PR #67315 (MR !15510) replayed an old import block and
		# dropped Order and Min, which later upstream fixes already on develop use (serial and
		# batch reservations on transfer, subcontracting transfer time) -> NameError at runtime.
		from erpnext.controllers import stock_controller

		self.assertEqual(
			unbound_global_names(stock_controller),
			[],
			"stock_controller.py references names that are never imported or defined -- "
			"a port replaced the query builder imports (PR #67315)",
		)

	def test_party_account_rows_keep_the_account_validation_context(self):
		# @dokos: the Debtor/Creditor labels passed to validate_account_head are translated
		# with context="Account Validation" (fr.po msgctxt). The PR #61829 port moved them
		# into validate_party_account_rows and dropped the context -> untranslated errors.
		from erpnext.accounts import party

		calls = []

		def recording_gettext(msg, *args, **kwargs):
			calls.append((msg, kwargs.get("context")))
			return msg

		doc = frappe._dict(
			doctype="Supplier Group",
			name="_Test Dokos Group",
			accounts=[frappe._dict(idx=1, company="_Test Company", account="A", advance_account="B")],
		)
		with (
			mock.patch.object(party, "_", side_effect=recording_gettext),
			mock.patch("erpnext.controllers.accounts_controller.validate_account_head"),
			mock.patch.object(party, "validate_party_account_type"),
			mock.patch("frappe.get_cached_value", return_value=0),
		):
			party.validate_party_account_rows(doc, "Supplier")

		for label in ("Debtor/Creditor", "Debtor/Creditor Advance"):
			self.assertIn(
				(label, "Account Validation"),
				calls,
				f"@dokos: {label!r} must be translated with context='Account Validation'",
			)

	def test_future_payments_query_survives_empty_party_type(self):
		# @dokos: get_future_payments_from_{payment_entry,journal_entry} both filter on
		# `party_type IN (self.party_type)`, and pypika renders an empty list as `IN ()`,
		# which MariaDB rejects (1064). self.party_type is derived from the *account_type*
		# filter (upstream PR #37400), so any caller that omits it -- or any site with no
		# Party Type for that account_type -- takes the whole report down. That is exactly
		# how the dokos-only Cash Flow Budget report crashed on open (fixed on v5-fix by
		# c9275d93dc; the caller was since replaced by erpnext.accounts.cash_flow_forecast,
		# which does pass account_type, but the landmine itself is still reachable).
		# Behavioural, not textual: drop the guard and this raises ProgrammingError.
		from erpnext.accounts.report.accounts_receivable.accounts_receivable import (
			ReceivablePayableReport,
		)

		report = ReceivablePayableReport({"company": "_Test Company", "show_future_payments": 1})
		report.set_defaults()
		self.assertEqual(report.party_type, [], "no account_type should yield no party types")

		report.get_future_payments()
		self.assertEqual(report.future_payments, {})


def unbound_global_names(module):
	"""Names a module *reads* but never binds, anywhere, at any scope.

	A deliberately conservative F821: any name bound somewhere in the file (argument,
	assignment, walrus, comprehension target, import alias, def/class) counts as bound
	everywhere, so a local can mask a genuinely missing global. That keeps the guard
	false-positive-free while still catching the case it exists for -- a name that appears
	*only* as a read because the code defining it was never ported.
	"""
	import ast
	import builtins

	tree = ast.parse(inspect.getsource(module))

	bound = set(vars(module)) | set(dir(builtins))
	for node in ast.walk(tree):
		if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
			bound.add(node.id)
		elif isinstance(node, ast.arg):
			bound.add(node.arg)
		elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
			bound.add(node.name)
		elif isinstance(node, ast.alias):
			bound.add((node.asname or node.name).split(".")[0])
		elif isinstance(node, ast.ExceptHandler) and node.name:
			bound.add(node.name)

	return sorted(
		{
			node.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in bound
		}
	)


class TestDokosDoctypePermissionGrants(ERPNextTestSuite):
	"""Guard pre-existing @dokos permission rows on DocType JSON permission arrays.

	MR !11536 (ft-pr-58334, "grant select on link targets to roles with write access")
	ported an upstream commit that only ever *appends* new select-only permission rows.
	On the fork, several of the target DocTypes already carried a broader @dokos
	permission row for one of those same role names (dokos had granted the role more
	than upstream ever had). The port's patch application replaced those pre-existing
	rows with upstream's leaner select-only ones instead of keeping both, silently
	downgrading (or in three cases entirely dropping) real permission grants -- e.g.
	Sales Manager/Sales User lost amend/create/submit/write on POS Invoice, System
	Manager lost all access to Shipping Rule. None of this carries an inline marker
	(permissions live in DocType JSON), so only a source guard catches it.
	"""

	def test_doctype_permission_rows_not_downgraded(self):
		import json

		# (module, doctype) -> {role: set of truthy permission flags that must be present}
		guarded = {
			("accounts", "bank"): {
				"Accounts Manager": {
					"create",
					"delete",
					"email",
					"export",
					"print",
					"read",
					"report",
					"select",
					"share",
					"write",
				},
				"Accounts User": {"read", "select"},
			},
			("accounts", "pos_invoice"): {
				"Sales Manager": {
					"amend",
					"create",
					"email",
					"export",
					"print",
					"read",
					"report",
					"select",
					"share",
					"submit",
					"write",
				},
				"Sales User": {
					"amend",
					"create",
					"delete",
					"email",
					"if_owner",
					"print",
					"read",
					"select",
					"submit",
					"write",
				},
			},
			("accounts", "pos_profile"): {
				"Sales User": {"read", "select"},
			},
			("accounts", "purchase_taxes_and_charges_template"): {
				"Purchase User": {"read", "select"},
				"Accounts Manager": {
					"create",
					"delete",
					"email",
					"export",
					"print",
					"read",
					"report",
					"select",
					"share",
					"write",
				},
				"Accounts User": {"read", "select"},
			},
			("accounts", "sales_taxes_and_charges_template"): {
				"Accounts User": {"read", "select"},
			},
			("accounts", "shipping_rule"): {
				"System Manager": {
					"create",
					"delete",
					"email",
					"export",
					"print",
					"read",
					"report",
					"select",
					"share",
					"write",
				},
			},
		}
		for (module, doctype), roles in guarded.items():
			path = frappe.get_app_path("erpnext", module, "doctype", doctype, f"{doctype}.json")
			with open(path) as f:
				schema = json.load(f)
			by_role: dict = {}
			for row in schema.get("permissions", []):
				by_role.setdefault(row.get("role"), set()).update(
					k for k, v in row.items() if k != "role" and v
				)
			for role, required_flags in roles.items():
				actual_flags = by_role.get(role, set())
				missing = required_flags - actual_flags
				self.assertFalse(
					missing,
					f"@dokos: {doctype}.json role={role!r} lost permission flags {sorted(missing)} "
					"(pre-existing dokos permission grant, MR !11536 / ft-pr-58334)",
				)

	def test_sales_person_keeps_quick_entry(self):
		import json

		path = frappe.get_app_path("erpnext", "setup", "doctype", "sales_person", "sales_person.json")
		with open(path) as f:
			schema = json.load(f)
		self.assertEqual(
			schema.get("quick_entry"),
			1,
			"@dokos: sales_person.json lost quick_entry=1 (MR !11536 / ft-pr-58334)",
		)


class TestDokosCompanyRestrictionPermlevel(ERPNextTestSuite):
	"""The company-restriction fields (``restrict_to_companies`` / ``allowed_companies``
	and their section) are gated behind **permlevel 1** on the three restrictable masters,
	and the only level-1 grant is that master's manager role.

	Two things this guards, neither of which can carry an inline ``@dokos`` marker because
	they live in DocType JSON:

	* the ``permlevel`` keys themselves -- a re-export of item/customer/supplier.json on a
	  stock bench drops them silently and every Sales/Purchase/Stock user regains write
	  access to the restriction (same clobber class as the former ``restrict_to_domain`` guard);
	* the *absence* of a level-1 row for any non-manager role. Customer historically
	  carried ``{"permlevel": 1, "read": 1, "role": "Sales User"}`` -- a leftover from when
	  other fields were level-1. It was dropped so visibility is uniform across the three
	  masters; upstream still ships it, so any re-import brings it back and re-exposes the
	  restriction to plain Sales Users.
	"""

	# doctype dir -> (module, the single role allowed at permlevel 1)
	GUARDED: ClassVar[dict] = {
		("stock", "item"): "Item Manager",
		("selling", "customer"): "Sales Master Manager",
		("buying", "supplier"): "Purchase Master Manager",
	}
	RESTRICTION_FIELDS = ("company_restrictions_section", "restrict_to_companies", "allowed_companies")

	def _schema(self, module, doctype):
		import json

		path = frappe.get_app_path("erpnext", module, "doctype", doctype, f"{doctype}.json")
		with open(path) as f:
			return json.load(f)

	def test_restriction_fields_are_permlevel_1(self):
		for (module, doctype), _role in self.GUARDED.items():
			schema = self._schema(module, doctype)
			fields = {df["fieldname"]: df for df in schema["fields"]}
			for fieldname in self.RESTRICTION_FIELDS:
				self.assertIn(fieldname, fields, f"{doctype}.json lost the {fieldname} field")
				self.assertEqual(
					fields[fieldname].get("permlevel"),
					1,
					f"@dokos: {doctype}.json lost permlevel=1 on {fieldname} -- the company "
					"restriction is writable by every level-0 role again",
				)

	def test_only_the_master_manager_role_has_permlevel_1(self):
		for (module, doctype), role in self.GUARDED.items():
			schema = self._schema(module, doctype)
			level_1 = {perm["role"] for perm in schema["permissions"] if perm.get("permlevel") == 1}
			self.assertEqual(
				level_1,
				{role},
				f"@dokos: {doctype}.json must grant permlevel 1 to {role!r} and to no other "
				f"role (found {sorted(level_1)}) -- an extra level-1 row re-exposes the "
				"company restriction fields",
			)


class TestDokosTwentyFourHourClock(ERPNextTestSuite):
	"""Desk JS never formats a time with a 12-hour / AM-PM moment pattern.

	Dodock made the 24h clock a fork-wide decision (commit 17c24d61fd, "return 24h format
	time instead of AM/AP"): ``frappe.datetime.global_date_format`` went from
	``"Do MMMM YYYY, hh:mm A"`` to ``"Do MMMM YYYY, HH:mm"`` and ``frappe.datetime.get_time``
	from ``"hh:mm A"`` to ``"HH:mm"``, both carrying a ``// @dokos`` marker. Nothing in the
	framework *enforces* it: an upstream feature that re-implements the same formatting
	inline -- rather than calling the fork helper -- silently puts AM/PM back into a
	French-market UI, with no marker to drop and no test to fail.

	That is exactly what the capacity-aware Production Plan scheduling port (#58094) did:
	``production_plan.js::format_schedule_date`` hand-rolled
	``moment(value).format("Do MMMM YYYY, h:mm A")`` -- upstream's pattern, byte for byte,
	for the one string the whole schedule preview dialog is read through.

	This walks the erpnext source JS instead of naming files, so the next hand-rolled
	formatter is caught wherever it lands.
	"""

	SKIP_PARTS: ClassVar[set] = {"node_modules", "dist", "assets", "lib"}

	# A moment format string passed to `.format("...")` that carries a 12-hour hour token
	# (`h:mm` / `hh:mm`, as opposed to `HH:mm`) or a bare meridiem token (`A` / `a`).
	# `[A]` is moment's escape for a literal, so a leading `[` is not a hit.
	FORMAT_CALL = re.compile(r"""\.format\(\s*(["'`])([^"'`]*?)\1""")
	TWELVE_HOUR = re.compile(r"(?<![A-Za-z\[])(?:h{1,2}:mm(?![A-Za-z])|[Aa](?![A-Za-z]))")

	def test_no_source_js_formats_a_time_with_am_pm(self):
		root = Path(frappe.get_app_path("erpnext"))
		offenders = []
		for path in sorted(root.rglob("*.js")):
			if self.SKIP_PARTS & set(path.parts):
				continue

			text = path.read_text(encoding="utf-8", errors="ignore")
			for match in self.FORMAT_CALL.finditer(text):
				if not self.TWELVE_HOUR.search(match.group(2)):
					continue
				line = text[: match.start()].count("\n") + 1
				offenders.append(f"{path.relative_to(root.parent)}:{line} .format({match.group(2)!r})")

		self.assertEqual(
			offenders,
			[],
			"@dokos: the fork uses a 24h clock everywhere (dodock 17c24d61fd). Use "
			"frappe.datetime.global_date_format() / frappe.datetime.get_time(), or an "
			'"HH:mm" pattern -- never a 12-hour hour token or an AM/PM meridiem:\n  '
			+ "\n  ".join(offenders),
		)


class TestDokosCashFlowForecastWiring(ERPNextTestSuite):
	"""@dokos: the cash flow forecast v2 hooks live in upstream files and are the
	kind of one-line additions ports silently drop. Guard them structurally."""

	def test_bank_transaction_recomputes_cash_flow_allocations_on_every_save(self):
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		self.assertTrue(
			hasattr(BankTransaction, "set_cash_flow_allocations"),
			"@dokos BankTransaction.set_cash_flow_allocations dropped",
		)
		for method in ("before_validate", "before_update_after_submit"):
			self.assertIn(
				"set_cash_flow_allocations",
				inspect.getsource(getattr(BankTransaction, method)),
				f"@dokos cash flow allocation call dropped from BankTransaction.{method}",
			)

	def test_install_creates_the_cash_flow_custom_fields(self):
		from erpnext.setup import install

		self.assertTrue(hasattr(install, "create_cash_flow_custom_fields"))
		self.assertIn(
			"create_cash_flow_custom_fields()",
			inspect.getsource(install.after_install),
			"@dokos create_cash_flow_custom_fields() call dropped from after_install",
		)
		fields = {
			"Customer": "cash_flow_category",
			"Supplier": "cash_flow_category",
			"Bank Transaction Rule": "cash_flow_category",
		}
		for doctype, fieldname in fields.items():
			self.assertTrue(
				frappe.db.exists("Custom Field", {"dt": doctype, "fieldname": fieldname}),
				f"@dokos custom field {doctype}.{fieldname} missing (run the patch)",
			)

	def test_bank_transaction_keeps_the_dokos_cash_flow_fields(self):
		# the doctype JSON is re-exported by ports; assert the source, not the site meta
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "accounts"
			/ "doctype"
			/ "bank_transaction"
			/ "bank_transaction.json"
		)
		field_order = frappe.parse_json(path.read_text())["field_order"]
		for fieldname in ("cash_flow_category", "cash_flow_provenance", "cash_flow_allocations"):
			self.assertIn(
				fieldname, field_order, f"@dokos Bank Transaction.{fieldname} dropped from the JSON"
			)

	def test_cash_flow_forecast_page_loads_the_widget_manifest(self):
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "accounts"
			/ "page"
			/ "cash_flow_forecast"
			/ "cash_flow_forecast.js"
		)
		source = path.read_text()
		self.assertIn("/assets/erpnext/cashflow/", source)
		self.assertIn("manifest.json", source)

	def test_banking_app_renders_the_cash_flow_category_field(self):
		"""@dokos: the treasury category selector on a bank transaction.

		It is rendered in two places of the upstream React banking app: the "Match or
		Create" panel (MatchAndReconcile) and the transaction detail sheet
		(SelectedTransactionDetails). Both are pure upstream files a port rewrites
		wholesale, and MR !11747 (ft-pr-58817) already dropped the MatchAndReconcile one
		while leaving its import in place — so assert the component is *rendered*, not
		merely imported.
		"""
		banking_src = Path(frappe.get_app_path("erpnext")).parent / "banking" / "src"
		self.assertTrue(banking_src.is_dir(), f"banking app sources missing at {banking_src}")

		for filename in ("MatchAndReconcile.tsx", "SelectedTransactionDetails.tsx"):
			path = banking_src / "components" / "features" / "BankReconciliation" / filename
			source = path.read_text(encoding="utf-8")
			self.assertIn(
				"<CashFlowCategoryField",
				source,
				f"@dokos CashFlowCategoryField is no longer rendered in banking/…/{filename}",
			)
			self.assertIn(
				"@dokos",
				source,
				f"@dokos marker dropped from banking/…/{filename}",
			)

	def test_payroll_liabilities_provider_is_registered_as_an_outflow(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.payroll_liabilities import (
			PayrollLiabilities,
		)

		self.assertIn(
			PayrollLiabilities,
			get_providers()["Outflow"],
			"@dokos PayrollLiabilities dropped from the forecast provider registry",
		)
		self.assertEqual(PayrollLiabilities.group, "Payroll Liabilities")

	def test_payroll_liabilities_is_listed_in_the_four_forecast_source_copies(self):
		"""The forecast source enum is duplicated across two JSON files and their
		auto-generated type hints: a port that regenerates one drops the others."""
		app = Path(frappe.get_app_path("erpnext"))
		copies = (
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.json",
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.py",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.json",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.py",
		)
		for path in copies:
			self.assertIn(
				"Payroll Liabilities",
				path.read_text(),
				f"@dokos forecast source 'Payroll Liabilities' dropped from {path.name}",
			)

	def test_france_tax_settings_stays_a_per_company_document(self):
		"""The French parameters live in their own doctype, keyed by company.

		A port that re-exports the doctype from a site where the naming or the
		unique constraint drifted would let two rows exist for one company, and
		every reader silently picks one of them."""
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "regional"
			/ "doctype"
			/ "france_tax_settings"
			/ "france_tax_settings.json"
		)
		settings = frappe.parse_json(path.read_text())
		self.assertEqual(settings["module"], "Regional")
		self.assertEqual(
			settings["autoname"],
			"field:company",
			"@dokos France Tax Settings must stay named after its company",
		)
		by_name = {field["fieldname"]: field for field in settings["fields"]}
		self.assertEqual(by_name["company"].get("unique"), 1, "@dokos one settings row per company")
		self.assertEqual(by_name["company"].get("reqd"), 1)

		urssaf = by_name["payroll_urssaf_due_day"]
		self.assertEqual(urssaf.get("default"), "15")
		self.assertEqual(urssaf.get("options"), "5\n15")

	def test_company_carries_no_french_tax_field(self):
		"""``tabCompany`` sits at the InnoDB 65535-byte row-size limit.

		Adding a column there makes ``bench migrate`` fail with *Row size too
		large* on real sites, which is why the French payroll and VAT parameters
		live in ``France Tax Settings`` instead. Never move them back."""
		path = Path(frappe.get_app_path("erpnext")) / "setup" / "doctype" / "company" / "company.json"
		company = frappe.parse_json(path.read_text())
		fieldnames = (
			"payroll_urssaf_due_day",
			"payroll_periodicity",
			*TestDokosFrenchVatSettings.VAT_FIELDS,
		)
		for fieldname in fieldnames:
			self.assertNotIn(
				fieldname,
				company["field_order"],
				f"@dokos {fieldname} must stay out of Company: tabCompany has no row-size budget left, "
				"the French tax settings belong to the France Tax Settings doctype",
			)


class TestDokosFrenchVatSettings(ERPNextTestSuite):
	"""@dokos: the French VAT settings live in the ``France Tax Settings`` doctype and in
	upstream files (patches.txt, the regional setup) and carry no runtime marker. Guard
	them at the source: a JSON re-export from the form builder, or an upstream patch
	appended over the tail of patches.txt, drops them silently."""

	VAT_FIELDS: ClassVar[tuple[str, ...]] = (
		"vat_regime_section",
		"vat_regime",
		"vat_periodicity",
		"vat_due_day",
		"vat_exigibility",
		"vat_refund_policy",
		"vat_refund_threshold",
		"vat_previous_year_amount",
		"vat_accounts",
	)

	def test_france_tax_settings_keeps_the_dokos_vat_fields(self):
		# the doctype JSON is re-exported by the form builder; assert the source, not the meta
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "regional"
			/ "doctype"
			/ "france_tax_settings"
			/ "france_tax_settings.json"
		)
		settings = frappe.parse_json(path.read_text())
		field_order = settings["field_order"]

		for fieldname in self.VAT_FIELDS:
			self.assertIn(
				fieldname,
				field_order,
				f"@dokos France Tax Settings.{fieldname} dropped from the JSON",
			)

		# they belong after the payroll block
		self.assertGreater(
			field_order.index("vat_regime_section"),
			field_order.index("payroll_urssaf_due_day"),
			"@dokos VAT settings moved out of their own section",
		)

		self.assertEqual(
			settings["autoname"],
			"field:company",
			"@dokos France Tax Settings must stay named after its company",
		)

		by_name = {field["fieldname"]: field for field in settings["fields"]}
		self.assertEqual(by_name["vat_accounts"].get("options"), "France VAT Account")
		self.assertEqual(by_name["vat_due_day"].get("default"), "24")

	#: @dokos: the customs declarations section (DES, état récapitulatif TVA), in this order
	CUSTOMS_FIELDS: ClassVar[tuple[str, ...]] = (
		"intra_eu_section",
		"des_enabled",
		"ertva_enabled",
		"intra_eu_vies_policy",
		"intra_eu_vies_max_age",
		"intra_eu_reminder_role",
		"intra_eu_column_break",
		"intra_eu_filer_role",
		"intra_eu_habilitation_number",
		"intra_eu_filer_vat",
		"intra_eu_filer_siret",
		"intra_eu_filer_name",
	)

	def test_france_tax_settings_keeps_the_customs_declarations_section(self):
		"""@dokos: the section sits after the signatory of the refund requests and before the VAT
		accounts, and every field is read by ``get_settings`` through ``DEFAULTS``."""
		from erpnext.regional.doctype.france_tax_settings.france_tax_settings import DEFAULTS

		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "regional"
			/ "doctype"
			/ "france_tax_settings"
			/ "france_tax_settings.json"
		)
		field_order = frappe.parse_json(path.read_text())["field_order"]
		start = field_order.index("intra_eu_section")
		self.assertEqual(
			tuple(field_order[start : start + len(self.CUSTOMS_FIELDS)]),
			self.CUSTOMS_FIELDS,
			"@dokos France Tax Settings customs declarations fields dropped or reordered",
		)
		self.assertEqual(field_order[start - 1], "vat_signatory_quality")
		self.assertEqual(field_order[start + len(self.CUSTOMS_FIELDS)], "vat_accounts_section")
		for fieldname in self.CUSTOMS_FIELDS:
			if not fieldname.endswith(("_section", "_column_break")):
				self.assertIn(fieldname, DEFAULTS, f"@dokos {fieldname} missing from DEFAULTS")

	def test_france_vat_account_child_doctype_keeps_its_roles(self):
		from erpnext.regional.france.vat_accounts import ROLE_PREFIXES, VAT_ACCOUNT_ROLES

		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "regional"
			/ "doctype"
			/ "france_vat_account"
			/ "france_vat_account.json"
		)
		self.assertTrue(path.exists(), "@dokos France VAT Account child doctype missing")
		schema = frappe.parse_json(path.read_text())
		self.assertEqual(schema.get("istable"), 1)
		self.assertEqual(schema.get("module"), "Regional")

		by_name = {field["fieldname"]: field for field in schema["fields"]}
		self.assertEqual(
			by_name["role"]["options"].split("\n"),
			list(VAT_ACCOUNT_ROLES),
			"@dokos France VAT Account.role options diverged from vat_accounts.VAT_ACCOUNT_ROLES",
		)
		self.assertEqual(set(VAT_ACCOUNT_ROLES), set(ROLE_PREFIXES))
		self.assertEqual(by_name["account"]["options"], "Account")
		self.assertEqual(by_name["account"].get("reqd"), 1)
		self.assertEqual(by_name["tax_rate"].get("fetch_from"), "account.tax_rate")

	def test_the_french_vat_patches_are_listed(self):
		path = Path(frappe.get_app_path("erpnext")) / "patches.txt"
		listed = path.read_text()
		for patch in (
			"erpnext.patches.dokos.v5_0.fix_vat_tax_type_scope",
			"erpnext.patches.dokos.v5_0.create_france_tax_settings",
		):
			self.assertIn(
				patch,
				listed,
				f"@dokos patch {patch} dropped from patches.txt "
				"(an upstream tail append has already clobbered dokos entries there)",
			)

	def test_france_setup_prefills_the_vat_accounts(self):
		from erpnext.regional.france import setup as france_setup

		self.assertIn(
			"setup_vat_settings",
			inspect.getsource(france_setup.setup),
			"@dokos setup_vat_settings() call dropped from the France regional setup",
		)
		self.assertTrue(callable(getattr(france_setup, "setup_vat_settings", None)))


class TestDokosTaxObligations(ERPNextTestSuite):
	"""@dokos: the tax calendar (Tax Obligation / Tax Payment) and its wiring.

	Nothing in these files carries an upstream counterpart, so a port that
	re-exports the forecast enums, the hooks or the provider registry drops
	them without a marker to grep.
	"""

	def test_other_taxes_provider_is_registered_as_an_outflow(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.other_taxes import OtherTaxes

		self.assertIn(
			OtherTaxes,
			get_providers()["Outflow"],
			"@dokos OtherTaxes dropped from the forecast provider registry",
		)
		self.assertEqual(OtherTaxes.group, "Other Taxes")

	def test_other_taxes_is_listed_in_the_four_forecast_source_copies(self):
		app = Path(frappe.get_app_path("erpnext"))
		copies = (
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.json",
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.py",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.json",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.py",
		)
		for path in copies:
			self.assertIn(
				"Other Taxes",
				path.read_text(),
				f"@dokos forecast source 'Other Taxes' dropped from {path.name}",
			)

	def test_the_tax_payment_refresh_runs_daily(self):
		from erpnext import hooks

		self.assertIn(
			"erpnext.accounts.cash_flow_forecast.tax_obligations.refresh_all_tax_payments",
			hooks.scheduler_events.get("daily", []),
			"@dokos daily refresh_all_tax_payments scheduler entry dropped from hooks.py",
		)

	def test_the_tax_obligation_listeners_hook_is_declared_and_called(self):
		from erpnext.accounts.doctype.tax_payment import tax_payment

		path = Path(frappe.get_app_path("erpnext")) / "hooks.py"
		self.assertIn(
			"tax_obligation_listeners",
			path.read_text(),
			"@dokos tax_obligation_listeners hook dropped from hooks.py",
		)
		self.assertIsInstance(frappe.get_hooks("tax_obligation_listeners"), list)
		self.assertIn(
			'frappe.get_hooks("tax_obligation_listeners")',
			inspect.getsource(tax_payment),
			"@dokos Tax Payment no longer calls the tax_obligation_listeners hook",
		)

	def test_the_tax_categories_are_children_of_the_taxes_group(self):
		from erpnext.accounts.cash_flow_forecast.categories import (
			DEFAULT_CATEGORIES,
			TAXES_GROUP_KEY,
		)

		by_key = {row[0]: row for row in DEFAULT_CATEGORIES}
		for key in ("corporate_tax", "local_taxes", "pas", "other_taxes"):
			self.assertIn(key, by_key, f"@dokos default cash flow category '{key}' dropped")
			self.assertEqual(
				by_key[key][-1],
				TAXES_GROUP_KEY,
				f"@dokos default category '{key}' left the Taxes group",
			)
		self.assertEqual(by_key["other_taxes"][4], "Other Taxes")

	def test_the_french_preset_covers_the_seven_obligations(self):
		from erpnext.regional.france.tax_obligations import (
			FRENCH_TAX_OBLIGATIONS,
			load_french_preset,
		)

		tax_types = {preset["tax_type"] for preset in FRENCH_TAX_OBLIGATIONS}
		self.assertEqual(
			tax_types,
			{
				"Corporate income tax (IS)",
				"CFE",
				"CVAE",
				"Payroll tax (taxe sur les salaires)",
				"Property tax (taxe foncière)",
				"C3S",
				"Company vehicle tax (TVS)",
			},
			"@dokos French tax obligation preset changed",
		)
		self.assertTrue(callable(load_french_preset))

		# both entry points of the preset: the list view button and the settings
		app = Path(frappe.get_app_path("erpnext"))
		list_view = (app / "accounts" / "doctype" / "tax_obligation" / "tax_obligation_list.js").read_text()
		self.assertIn("erpnext.regional.france.tax_obligations.load_french_preset", list_view)
		settings = (
			app / "accounts" / "doctype" / "cash_flow_forecast_settings" / "cash_flow_forecast_settings.py"
		).read_text()
		self.assertIn("load_french_tax_obligations", settings)

		options = frappe.get_meta("Tax Obligation").get_field("tax_type").options.split("\n")
		for tax_type in tax_types:
			self.assertIn(tax_type, options, f"@dokos Tax Obligation.tax_type lost '{tax_type}'")


class TestDokosVatProvider(ERPNextTestSuite):
	"""@dokos: the VAT forecast provider replaced ``providers/taxes.py``.

	Nothing here has an upstream counterpart: a port that re-exports the
	forecast enums or regenerates the provider registry drops the rename
	without a marker to grep, and the forecast silently loses its VAT row.
	"""

	def test_the_legacy_taxes_provider_is_gone(self):
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "accounts"
			/ "cash_flow_forecast"
			/ "providers"
			/ "taxes.py"
		)
		self.assertFalse(
			path.exists(),
			"@dokos providers/taxes.py is back: TaxesPayable was replaced by VATPayable "
			"(regime, exigibility and credit carried forward)",
		)

	def test_vat_payable_runs_after_the_receivables_and_payables(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables
		from erpnext.accounts.cash_flow_forecast.providers.vat import VATPayable

		outflow = get_providers()["Outflow"]
		self.assertIn(VATPayable, outflow, "@dokos VATPayable dropped from the provider registry")
		self.assertGreater(
			outflow.index(VATPayable),
			outflow.index(Payables),
			"@dokos VATPayable must run after Payables: it reads their items from "
			"context.items_by_provider to date the VAT their payment makes exigible",
		)
		self.assertEqual(VATPayable.group, "VAT")

	def test_the_engine_publishes_the_items_of_each_provider(self):
		from erpnext.accounts.cash_flow_forecast import engine

		source = inspect.getsource(engine.CashFlowForecast)
		self.assertIn(
			"items_by_provider",
			source,
			"@dokos context.items_by_provider dropped from the forecast engine: the VAT "
			"provider can no longer see the invoices whose payment makes VAT exigible",
		)

	def test_vat_is_listed_in_the_four_forecast_source_copies(self):
		app = Path(frappe.get_app_path("erpnext"))
		copies = (
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.json",
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.py",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.json",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.py",
		)
		for path in copies:
			text = path.read_text()
			self.assertTrue(
				re.search(r'(\\n|")VAT(\\n|")', text),
				f"@dokos forecast source 'VAT' dropped from {path.name}",
			)
			self.assertFalse(
				re.search(r'(\\n|")Taxes(\\n|")', text),
				f"@dokos forecast source 'Taxes' is back in {path.name} (renamed to VAT)",
			)

	def test_the_legacy_source_alias_keeps_saved_scenarios_working(self):
		from erpnext.accounts.cash_flow_forecast.providers.base import LEGACY_SOURCE_ALIASES

		self.assertEqual(
			LEGACY_SOURCE_ALIASES.get("Taxes"),
			"VAT",
			"@dokos the Taxes -> VAT alias is gone: scenarios saved before the rename "
			"would stop excluding the VAT provider",
		)

	def test_the_vat_category_declares_the_vat_source(self):
		from erpnext.accounts.cash_flow_forecast.categories import DEFAULT_CATEGORIES

		by_key = {row[0]: row for row in DEFAULT_CATEGORIES}
		self.assertEqual(by_key["vat"][4], "VAT")

	def test_the_rename_patch_is_listed(self):
		path = Path(frappe.get_app_path("erpnext")) / "patches.txt"
		self.assertIn(
			"erpnext.patches.dokos.v5_0.rename_taxes_forecast_source_to_vat",
			path.read_text(),
			"@dokos patch rename_taxes_forecast_source_to_vat dropped from patches.txt "
			"(an upstream tail append has already clobbered dokos entries there)",
		)


class TestDokosVatDeclaration(ERPNextTestSuite):
	"""@dokos: the VAT declaration reaches into four upstream files that carry no runtime
	marker — the GL Entry JSON, ``patches.txt``, ``general_ledger.py`` and the General Ledger
	report — plus the Accounting sidebar. Each of those has already been clobbered at least
	once by a JSON re-export or a tail append, and none of them would fail a test at runtime:
	the declaration would simply stop excluding what it already declared."""

	APP: ClassVar[Path] = Path(frappe.get_app_path("erpnext"))

	def test_gl_entry_json_keeps_the_vat_declaration_field(self):
		# assert the SOURCE, not the meta: a re-import from the form builder is exactly how
		# post-posting dokos columns disappear from GL Entry
		path = self.APP / "accounts" / "doctype" / "gl_entry" / "gl_entry.json"
		schema = frappe.parse_json(path.read_text())

		self.assertIn(
			"vat_declaration",
			schema["field_order"],
			"@dokos GL Entry.vat_declaration dropped from field_order",
		)

		by_name = {field["fieldname"]: field for field in schema["fields"]}
		field = by_name.get("vat_declaration")
		self.assertIsNotNone(field, "@dokos GL Entry.vat_declaration definition dropped")
		self.assertEqual(field["fieldtype"], "Link")
		self.assertEqual(field["options"], "France Tax Declaration Preparation")
		self.assertEqual(field.get("read_only"), 1)
		self.assertEqual(
			field.get("search_index"),
			1,
			"@dokos GL Entry.vat_declaration lost its index: the candidate query scans the table",
		)
		self.assertTrue(
			field.get("description"), "@dokos GL Entry.vat_declaration lost its user-facing description"
		)

	def test_the_backfill_patch_is_listed(self):
		path = self.APP / "patches.txt"
		self.assertIn(
			"erpnext.patches.dokos.v5_0.stamp_declared_vat_gl_entries",
			path.read_text(),
			"@dokos patch stamp_declared_vat_gl_entries dropped from patches.txt "
			"(an upstream tail append has already clobbered dokos entries there)",
		)

	def test_the_cancellation_guard_is_wired_into_make_reverse_gl_entries(self):
		from erpnext.accounts import general_ledger

		source = inspect.getsource(general_ledger.make_reverse_gl_entries)
		self.assertIn(
			"check_vat_declaration_before_cancel",
			source,
			"@dokos the declared-VAT cancellation guard was dropped from make_reverse_gl_entries",
		)
		self.assertIn(
			'new_gle["vat_declaration"] = None',
			source,
			"@dokos the reversal entries would inherit the original's VAT stamp and stay hidden "
			"from the next declaration",
		)
		self.assertIn("allow_declared_vat_cancellation", source)

		# make_entry must skip link validation for the live reversal, or the forced
		# cancellation dies on CancelledLinkError
		self.assertIn(
			"allow_declared_vat_cancellation",
			inspect.getsource(general_ledger.make_entry),
		)

	def test_the_general_ledger_report_exposes_the_declaration(self):
		report = self.APP / "accounts" / "report" / "general_ledger" / "general_ledger.py"
		source = report.read_text()
		self.assertIn(
			'"fieldname": "vat_declaration"',
			source,
			"@dokos the VAT Declaration column was dropped from the General Ledger report",
		)
		self.assertIn("`tabGL Entry`.vat_declaration", source, "@dokos column not selected (SQL path)")
		self.assertIn(
			'"vat_declaration",  # @dokos',
			source,
			"@dokos column not selected (duckdb path): the column would render empty",
		)
		self.assertEqual(
			source.count('filters.get("vat_not_declared")'),
			2,
			"@dokos the 'VAT not yet declared' filter must exist on both query paths",
		)

		js = (self.APP / "accounts" / "report" / "general_ledger" / "general_ledger.js").read_text()
		self.assertIn('fieldname: "vat_not_declared"', js)

	def test_the_journal_entry_stamping_hook_is_declared(self):
		hooks = frappe.get_hooks("doc_events") or {}
		self.assertIn(
			"erpnext.regional.doctype.france_tax_declaration_preparation."
			"france_tax_declaration_preparation.stamp_vat_return_journal_entry",
			frappe.utils.cstr(hooks.get("Journal Entry", {}).get("on_submit")),
			"@dokos the VAT return clearing entry would be picked up by the next declaration",
		)

	def test_the_declaration_is_never_a_cancellation_blocker(self):
		self.assertIn(
			"France Tax Declaration Preparation",
			frappe.get_hooks("ignore_links_on_delete"),
			"@dokos a declaration's detail rows would raise LinkExistsError and replace the "
			"explicit French guard message",
		)

	def test_the_accounting_sidebar_keeps_the_tax_returns_section(self):
		path = self.APP / "workspace_sidebar" / "accounting.json"
		sidebar = frappe.parse_json(path.read_text())
		labels = [item.get("label") for item in sidebar["items"]]

		self.assertIn("Tax returns", labels, "@dokos the Tax returns sidebar section was dropped")
		self.assertGreater(
			labels.index("Tax returns"),
			labels.index("Treasury"),
			"@dokos the Tax returns section moved above Treasury",
		)

		section = labels.index("Tax returns")
		following = labels[section + 1 : section + 8]
		for label in (
			"VAT Declaration",
			"VAT status",
			"Tax Obligation",
			"Tax Payment",
			"DAS2",
			"Fichier des Ecritures Comptables",
			"Intra-EU Declarations",
		):
			self.assertIn(label, following, f"@dokos '{label}' dropped from the Tax returns section")
		# the intra-EU declarations come right after the FEC
		self.assertEqual(
			labels.index("Intra-EU Declarations"),
			labels.index("Fichier des Ecritures Comptables") + 1,
			"@dokos 'Intra-EU Declarations' moved away from the FEC",
		)

	def test_the_vat_declaration_line_child_doctype_exists(self):
		path = self.APP / "regional" / "doctype" / "vat_declaration_line" / "vat_declaration_line.json"
		self.assertTrue(path.exists(), "@dokos VAT Declaration Line child doctype missing")
		schema = frappe.parse_json(path.read_text())
		self.assertEqual(schema.get("istable"), 1)
		self.assertEqual(schema.get("module"), "Regional")
		self.assertEqual(
			{field["fieldname"] for field in schema["fields"]}
			& {"line_code", "label", "base_amount", "tax_amount", "source"},
			{"line_code", "label", "base_amount", "tax_amount", "source"},
		)

	def test_the_tax_category_carries_the_vat_classification(self):
		path = self.APP / "accounts" / "doctype" / "tax_category" / "tax_category.json"
		schema = frappe.parse_json(path.read_text())
		by_name = {field["fieldname"]: field for field in schema["fields"]}

		from erpnext.regional.france.vat_lines import (
			CLASSIFICATIONS,
			REVERSE_CHARGE_LINES,
			SALE_LINES,
			UNTAXED_PURCHASE_LINES,
		)

		self.assertIn("vat_classification", schema["field_order"])
		self.assertEqual(
			by_name["vat_classification"]["options"].split("\n"),
			list(CLASSIFICATIONS),
			"@dokos Tax Category.vat_classification diverged from vat_lines.CLASSIFICATIONS: "
			"a classification with no line silently falls into the '??' line",
		)
		# every classification places at least one direction of operation
		placed = set(SALE_LINES) | set(REVERSE_CHARGE_LINES) | set(UNTAXED_PURCHASE_LINES)
		self.assertEqual(set(CLASSIFICATIONS) - placed, set())
		self.assertIn("exigibility", schema["field_order"])

		item_tax_template = frappe.parse_json(
			(self.APP / "accounts" / "doctype" / "item_tax_template" / "item_tax_template.json").read_text()
		)
		self.assertIn("exigibility", item_tax_template["field_order"])


class TestDokosDocumentProviders(ERPNextTestSuite):
	"""@dokos: the forecast sources reading documents Dokos already carries.

	SEPA direct debits, payment orders, unreconciled journal entries (erpnext),
	PSP payouts (``payments``) and employee advances (``hrms``). None of them has
	an upstream counterpart: a port that re-exports the forecast enums, the
	provider registry or the hooks of the two apps drops them with no marker to
	grep for.
	"""

	APP = Path(frappe.get_app_path("erpnext"))

	#: forecast source -> the section it is registered under (None: another app)
	SOURCES: ClassVar[dict] = {
		"SEPA Direct Debits": "Inflow",
		"Payment Orders": "Outflow",
		"Unreconciled Journal Entries": "Outflow",
		"Trade Bills": "Inflow",
		"PSP Payouts": None,
		"Employee Advances": None,
	}

	def test_the_erpnext_document_providers_are_registered(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.journal_entries import (
			UnreconciledJournalEntries,
		)
		from erpnext.accounts.cash_flow_forecast.providers.payment_orders import PaymentOrders
		from erpnext.accounts.cash_flow_forecast.providers.sepa_direct_debit import SepaDirectDebits
		from erpnext.accounts.cash_flow_forecast.providers.unreconciled_payments import (
			UnreconciledPayments,
		)

		providers = get_providers()
		for provider in (SepaDirectDebits, PaymentOrders, UnreconciledJournalEntries):
			section = self.SOURCES[provider.group]
			self.assertIn(
				provider,
				providers[section],
				f"@dokos {provider.__name__} dropped from the forecast provider registry",
			)

		# the batch providers read what the payment-level provider produced, so
		# they have to run after it
		outflow = providers["Outflow"]
		self.assertLess(outflow.index(UnreconciledPayments), outflow.index(PaymentOrders))
		self.assertLess(outflow.index(UnreconciledPayments), outflow.index(UnreconciledJournalEntries))

	def test_every_document_source_is_listed_in_the_four_forecast_source_copies(self):
		copies = (
			self.APP / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.json",
			self.APP / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.py",
			self.APP
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.json",
			self.APP
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.py",
		)
		for path in copies:
			source = path.read_text()
			for name in self.SOURCES:
				self.assertIn(
					name,
					source,
					f"@dokos forecast source {name!r} dropped from {path.name}",
				)

	def test_the_payments_app_registers_its_payout_provider(self):
		if "payments" not in frappe.get_installed_apps():
			self.skipTest("payments is not installed on this site")

		hooks = (Path(frappe.get_app_path("payments")) / "hooks.py").read_text()
		self.assertIn(
			'cash_flow_forecast_providers = ["payments.payments.cash_flow.get_providers"]',
			hooks,
			"@dokos payments cash_flow_forecast_providers hook dropped",
		)
		self.assertIn(
			"payments.payments.cash_flow.get_providers",
			frappe.get_hooks("cash_flow_forecast_providers"),
		)

		from payments.payments.cash_flow.payouts import Payouts

		self.assertEqual(Payouts.group, "PSP Payouts")
		self.assertIn(Payouts, get_forecast_providers()["Inflow"])

	def test_the_hrms_app_registers_its_employee_advance_provider(self):
		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("hrms is not installed on this site")

		hooks = (Path(frappe.get_app_path("hrms")) / "hooks.py").read_text()
		self.assertIn(
			'cash_flow_forecast_providers = ["hrms.hr.cash_flow.get_providers"]',
			hooks,
			"@dokos hrms cash_flow_forecast_providers hook dropped",
		)
		self.assertIn(
			"hrms.hr.cash_flow.get_providers",
			frappe.get_hooks("cash_flow_forecast_providers"),
		)

		from hrms.hr.cash_flow.employee_advances import EmployeeAdvances

		self.assertEqual(EmployeeAdvances.group, "Employee Advances")
		self.assertIn(EmployeeAdvances, get_forecast_providers()["Outflow"])

	def test_payments_never_imports_erpnext_at_module_load(self):
		"""``payments`` runs on sites without erpnext: the provider class is only
		built when the forecast hook asks for it."""
		if "payments" not in frappe.get_installed_apps():
			self.skipTest("payments is not installed on this site")

		import ast

		path = Path(frappe.get_app_path("payments")) / "payments" / "cash_flow" / "payouts.py"
		for node in ast.parse(path.read_text()).body:  # module top level only
			names = []
			if isinstance(node, ast.Import):
				names = [alias.name for alias in node.names]
			elif isinstance(node, ast.ImportFrom):
				names = [node.module or ""]
			self.assertFalse(
				[name for name in names if name == "erpnext" or name.startswith("erpnext.")],
				"@dokos payments/cash_flow/payouts.py must not top-level-import erpnext "
				"(payments.tests.test_no_erpnext_import is a hard invariant of that app)",
			)


def get_forecast_providers():
	from erpnext.accounts.cash_flow_forecast.providers import get_providers

	return get_providers()


class TestDokosPendingBankTransactions(ERPNextTestSuite):
	"""@dokos: bank-feed "Pending" operations (Phase 5A).

	The bank app imports the provider's scheduled/future operations as submitted Bank
	Transactions with ``status = "Pending"``. They are forecast items, not realised
	movements: every list, sum and reconciliation path in erpnext must keep them out.
	None of that carries a marker in the JSON, and the exclusions are one-line
	additions inside upstream functions -- exactly what a port drops.
	"""

	APP: ClassVar[Path] = Path(frappe.get_app_path("erpnext"))

	def test_the_status_select_keeps_the_pending_option_and_its_description(self):
		path = self.APP / "accounts" / "doctype" / "bank_transaction" / "bank_transaction.json"
		schema = frappe.parse_json(path.read_text())
		status = next(field for field in schema["fields"] if field["fieldname"] == "status")

		self.assertIn(
			"Pending",
			status["options"].split("\n"),
			"@dokos the Pending status option was dropped from Bank Transaction",
		)
		self.assertIn(
			"bank feed",
			(status.get("description") or ""),
			"@dokos the Pending description was dropped: nothing tells a user what the status means",
		)

	def test_the_controller_exports_the_pending_status_constant(self):
		from erpnext.accounts.doctype.bank_transaction import bank_transaction

		self.assertEqual(
			getattr(bank_transaction, "PENDING_STATUS", None),
			"Pending",
			"@dokos PENDING_STATUS dropped: actuals and the opening balance import it",
		)

	def test_a_pending_transaction_keeps_its_status_and_cannot_be_reconciled(self):
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		# the status map turns any submitted transaction into Unreconciled: the override
		# is what makes Pending stick through submit and update-after-submit
		self.assertIn(
			"PENDING_STATUS",
			inspect.getsource(BankTransaction.get_status),
			"@dokos BankTransaction.get_status no longer pins the Pending status",
		)
		self.assertTrue(hasattr(BankTransaction, "validate_pending_is_not_reconciled"))
		for method in ("validate", "before_update_after_submit"):
			self.assertIn(
				"validate_pending_is_not_reconciled",
				inspect.getsource(getattr(BankTransaction, method)),
				f"@dokos the Pending reconciliation guard dropped from BankTransaction.{method}",
			)
		self.assertIn(
			"is_pending",
			inspect.getsource(BankTransaction.set_cash_flow_allocations),
			"@dokos a Pending transaction is being allocated again",
		)

	def test_the_actuals_and_the_opening_balance_exclude_pending(self):
		from erpnext.accounts.cash_flow_forecast import actuals
		from erpnext.accounts.cash_flow_forecast.providers import opening_balance

		for module in (actuals, opening_balance):
			self.assertIn(
				"PENDING_STATUS",
				inspect.getsource(module),
				f"@dokos {module.__name__} counts announced operations as realised cash",
			)

	def test_the_reconciliation_tool_excludes_pending_from_every_list(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool

		for name in (
			"get_bank_transactions",
			"get_older_unreconciled_transactions",
			"get_bt_matching_query",
		):
			self.assertIn(
				"Pending",
				inspect.getsource(getattr(bank_reconciliation_tool, name)),
				f"@dokos {name} offers announced operations for reconciliation",
			)

	def test_rule_evaluation_only_looks_at_unreconciled_transactions(self):
		from erpnext.accounts.doctype.bank_transaction_rule import bank_transaction_rule

		source = inspect.getsource(bank_transaction_rule._run_rule_evaluation)
		self.assertIn(
			'"status": "Unreconciled"',
			source,
			"@dokos rule evaluation widened past Unreconciled: it would now categorise "
			"Pending transactions the bank has not booked",
		)

	def test_the_opening_balance_exposes_the_feed_versus_ledger_delta(self):
		from erpnext.accounts.cash_flow_forecast.providers.opening_balance import (
			get_opening_balances,
		)

		payload = get_opening_balances(frappe.db.get_value("Company", {}, "name") or "_Test Company")
		for key in ("total", "by_account", "ledger_balance", "ledger_delta", "balance_source"):
			self.assertIn(key, payload, f"@dokos get_opening_balances no longer returns {key}")

	def test_the_forecast_payload_passes_the_opening_dict_through(self):
		# the KPI card reads forecast.opening.ledger_delta: api._serialize must not flatten it
		from erpnext.accounts.cash_flow_forecast import api

		self.assertIn(
			'"opening": result.opening',
			inspect.getsource(api._serialize),
			"@dokos the opening payload is no longer passed through: the ledger-drift KPI goes blank",
		)

	def test_the_bank_app_imports_pending_operations_when_installed(self):
		if "bank" not in frappe.get_installed_apps():
			self.skipTest("the bank app is not installed on this site")

		from bank.controllers import bank as bank_controller

		self.assertEqual(bank_controller.PENDING_STATUS, "Pending")
		for name in (
			"match_pending_transaction",
			"stale_pending_transactions",
			"promote_pending_bank_transaction",
			"pending_transaction_values",
			"sync_account_balances",
		):
			self.assertTrue(
				callable(getattr(bank_controller, name, None)),
				f"@dokos bank.controllers.bank.{name} dropped: future operations are dropped again",
			)
		self.assertIn(
			"create_update_pending_bank_transaction",
			inspect.getsource(bank_controller.create_update_bank_transaction),
			"@dokos the bank sync stopped routing future operations to Pending",
		)


def _read(relative_path: str) -> str:
	"""Source of a file under the erpnext package (structural guards read source, not meta)."""
	import erpnext

	return (Path(erpnext.__file__).parent / relative_path).read_text()


class TestDokosRecurringPatterns(ERPNextTestSuite):
	"""@dokos: pending bank operations and recurring bank patterns feed the forecast."""

	def test_providers_are_registered(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.pending_bank_transactions import (
			PendingBankTransactions,
		)
		from erpnext.accounts.cash_flow_forecast.providers.recurring_patterns import RecurringBankPatterns

		outflow = get_providers()["Outflow"]
		self.assertIn(PendingBankTransactions, outflow)
		self.assertIn(RecurringBankPatterns, outflow)

	def test_sources_in_every_enum_copy(self):
		for path in (
			"accounts/doctype/cash_flow_category/cash_flow_category.json",
			"accounts/doctype/cash_flow_forecast_excluded_source/cash_flow_forecast_excluded_source.json",
			"accounts/doctype/cash_flow_category/cash_flow_category.py",
			"accounts/doctype/cash_flow_forecast_excluded_source/cash_flow_forecast_excluded_source.py",
		):
			source = _read(path)
			self.assertIn("Pending Bank Transactions", source, path)
			self.assertIn("Recurring Bank Patterns", source, path)

	def test_weekly_job_appended_not_replaced(self):
		from erpnext.hooks import scheduler_events

		weekly = scheduler_events["weekly"]
		self.assertIn("erpnext.accounts.cash_flow_forecast.snapshot.take_snapshots", weekly)
		self.assertIn(
			"erpnext.accounts.cash_flow_forecast.recurring_patterns.propose_rules_for_all_companies", weekly
		)

	def test_rule_carries_the_pattern_fields(self):
		source = _read("accounts/doctype/bank_transaction_rule/bank_transaction_rule.json")
		for fieldname in (
			"forecast_enabled",
			"periodicity",
			"learned_amount",
			"expected_day",
			"next_expected_date",
			"proposal_status",
			"detected_from_description",
		):
			self.assertIn(f'"{fieldname}"', source)


class TestDokosNameAfterSubmit(ERPNextTestSuite):
	"""Guard the @dokos ``name_after_submit`` accounting-document naming.

	Dodock adds a DocType-level ``name_after_submit`` flag (``frappe/model/document.py``,
	``@dokos: name_after_submit keeps a draft name until submit``): a draft gets a throwaway
	hash name and the real autoname / Document Naming Rule only runs at submit, which then
	renames the document. Dokos sets it on the four accounting documents that must not burn a
	legal sequence number while still a draft (French sequential-numbering compliance).

	The flag lives only in the fork and carries no marker inside the .json, so any port that
	re-exports one of those DocTypes drops it silently. And any upstream test that asserts a
	document name straight after ``save()`` is wrong on dokos — it has to submit first.

	MR !11845 (ft-pr-59000, "expect a naming rule counter per resolved prefix") hit exactly
	that: the upstream hunk replaced one ``si.submit()  # @dokos`` with its own assertion and
	added a third invoice that never submits, so the test read draft hash names.
	"""

	NAME_AFTER_SUBMIT_DOCTYPES: ClassVar[list[tuple[str, str]]] = [
		("accounts", "sales_invoice"),
		("accounts", "purchase_invoice"),
		("accounts", "pos_invoice"),
		("accounts", "payment_entry"),
	]

	def test_accounting_doctypes_keep_name_after_submit(self):
		import json

		for module, doctype in self.NAME_AFTER_SUBMIT_DOCTYPES:
			path = frappe.get_app_path("erpnext", module, "doctype", doctype, f"{doctype}.json")
			with open(path) as f:
				schema = json.load(f)
			self.assertEqual(
				schema.get("name_after_submit"),
				1,
				f"@dokos: {doctype}.json lost name_after_submit=1 — the document would burn its "
				"naming-rule sequence number while still a draft",
			)

	def test_naming_rule_test_submits_before_asserting_the_name(self):
		"""Every name assertion in the posting-date naming-rule test is preceded by a submit.

		A substring guard can't express this: the file keeps ``si.submit()`` elsewhere, and the
		clobber is an *ordering* one — a ``save()`` whose name is asserted with no ``submit()``
		in between. Walk the statements of the method and check the sequence.
		"""
		import ast

		path = Path(frappe.get_app_path("erpnext", "controllers", "tests", "test_accounts_controller.py"))
		tree = ast.parse(path.read_text(encoding="utf-8"))
		method = next(
			(
				node
				for node in ast.walk(tree)
				if isinstance(node, ast.FunctionDef)
				and node.name == "test_document_naming_rule_based_on_posting_date"
			),
			None,
		)
		self.assertIsNotNone(method, "test_document_naming_rule_based_on_posting_date disappeared")

		def _call(stmt):
			return stmt.value if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) else None

		def _method_name(call):
			return call.func.attr if isinstance(call.func, ast.Attribute) else None

		def _asserts_a_document_name(call):
			# self.assertEqual(si.name, "SI-...")
			if _method_name(call) != "assertEqual" or not call.args:
				return False
			first = call.args[0]
			return isinstance(first, ast.Attribute) and first.attr == "name"

		saves = submits = name_assertions = 0
		submitted_since_save = False
		for stmt in method.body:
			call = _call(stmt)
			if call is None:
				continue
			name = _method_name(call)
			if name == "save":
				saves += 1
				submitted_since_save = False
			elif name == "submit":
				submits += 1
				submitted_since_save = True
			elif _asserts_a_document_name(call):
				name_assertions += 1
				self.assertTrue(
					submitted_since_save,
					f"@dokos: assertion #{name_assertions} on the document name is not preceded by "
					"submit() — Sales Invoice is name_after_submit, so a saved draft still carries "
					"a throwaway hash name, not the Document Naming Rule prefix",
				)

		self.assertGreaterEqual(name_assertions, 3, "the naming-rule test lost its name assertions")
		self.assertEqual(
			submits,
			saves,
			"@dokos: every invoice in the naming-rule test must be submitted before its name is read",
		)
