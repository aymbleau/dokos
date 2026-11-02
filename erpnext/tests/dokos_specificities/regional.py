# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — regional / France (VAT on payments).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosFranceRegional(ERPNextTestSuite):
	"""France VAT-on-payments (TVA sur encaissements) regional behaviour."""

	def test_country_tax_defaults_preserve_french_vat_on_payments(self):
		"""@dokos: setup retains the French chart, VAT accounts and payment templates."""
		import json

		path = frappe.get_app_path("erpnext", "setup", "setup_wizard", "data", "country_wise_tax.json")
		with open(path) as f:
			data = json.load(f)
		france = data["France"]
		chart = france["chart_of_accounts"]["Plan Comptable Général"]
		self.assertIn("Union Européeenne", france["tax_categories"])
		for key, title, number in (
			("sales_tax_templates", "TVA collectée sur encaissements - 20%", "445742"),
			("purchase_tax_templates", "TVA déductible sur encaissements - 20%", "445642"),
		):
			template = next(t for t in chart[key] if t["title"] == title)
			account = template["taxes"][0]["account_head"]
			self.assertEqual(account["account_number"], number)
			self.assertEqual(account["tax_type"], "VAT")
			self.assertIn(title, [t["title"] for t in chart["item_tax_templates"]])
		self.assertEqual(data["Egypt"]["Egypt Tax"]["tax_rate"], 14.0)

	def test_add_regional_taxes_is_regionally_overridable(self):
		"""@dokos: payment_entry.add_regional_taxes must keep @erpnext.allow_regional
		so the France VAT-on-payments override fires. Dropping the decorator silently
		disabled the France VAT GL (the suspense->control transfer at payment time)."""
		from erpnext.accounts.doctype.payment_entry import payment_entry

		# @erpnext.allow_regional wraps the function via functools.wraps -> __wrapped__
		self.assertTrue(
			hasattr(payment_entry.add_regional_taxes, "__wrapped__"),
			"add_regional_taxes lost its @erpnext.allow_regional decorator",
		)
		france_overrides = frappe.get_hooks("regional_overrides", {}).get("France", {})
		self.assertIn(
			"erpnext.accounts.doctype.payment_entry.payment_entry.add_regional_taxes",
			france_overrides,
		)

	def test_depreciation_schedule_keeps_its_regional_hooks(self):
		"""@dokos: the depreciation controller routes get_total_days / _get_pro_rata_amt through
		two module-level @erpnext.allow_regional hooks, overridden for France (30/360 day count).

		The port of PR #59883 appended get_elapsed_months over the tail of the module and deleted
		both hooks, while the two call sites and the hooks.py overrides stayed: NameError on every
		depreciation schedule. Behavioural assert: both methods run, and France changes the result."""
		from types import SimpleNamespace

		from erpnext.assets.doctype.asset_depreciation_schedule import (
			deppreciation_schedule_controller as controller,
		)

		module = controller.__name__
		france_overrides = frappe.get_hooks("regional_overrides", {}).get("France", {})
		for hook in ("regional_get_total_days", "regional_get_pro_rata_amt"):
			self.assertTrue(
				hasattr(getattr(controller, hook, None), "__wrapped__"),
				f"{hook} is missing or lost its @erpnext.allow_regional decorator",
			)
			self.assertIn(f"{module}.{hook}", france_overrides)

		schedule = SimpleNamespace(fb_row=frappe._dict(frequency_of_depreciation=12), depreciation_amount=360)
		schedule.get_total_days = lambda date: controller.DepreciationScheduleController.get_total_days(
			schedule, date
		)
		get_pro_rata_amt = controller.DepreciationScheduleController._get_pro_rata_amt

		previous_country, previous_company = frappe.flags.country, frappe.flags.company
		try:
			frappe.flags.company = None
			frappe.flags.country = "India"
			self.assertEqual(schedule.get_total_days("2025-12-31"), 365)
			self.assertEqual(get_pro_rata_amt(schedule, "2025-07-01", "2025-12-31")[1], 184)

			frappe.flags.country = "France"
			self.assertEqual(schedule.get_total_days("2025-12-31"), 360)
			self.assertEqual(get_pro_rata_amt(schedule, "2025-07-01", "2025-12-31")[0], 180)
		finally:
			frappe.flags.country, frappe.flags.company = previous_country, previous_company

	def test_company_keeps_pcg_discount_accounts(self):
		"""@dokos: Company must keep discount_allowed_account / discount_received_account.

		regional/france/setup.py::default_accounts_mapping maps them to PCG accounts
		7096 / 6098 and writes them via frappe.db.set_value("Company", ...). Upstream frappe
		PR#56748 (ignore_user_permissions) dropped the two field definitions from
		company.json; on dokos that would crash French company setup with Unknown column.
		This guard fails if either field is dropped again."""
		meta = frappe.get_meta("Company")
		for fieldname in ("discount_allowed_account", "discount_received_account"):
			self.assertTrue(
				meta.has_field(fieldname),
				f"@dokos: Company.{fieldname} was dropped — France PCG setup "
				"(regional/france/setup.py) sets it via frappe.db.set_value and will crash.",
			)

	def test_pcv_validates_loss_closing_account_currency(self):
		"""@dokos: closing_account_head_loss gets the same company-currency check as closing_account_head.

		The FEC 120/129 routing (commit 6100f9107f) lets a loss-making period close onto a
		separate account (PCG compte 129) instead of compte 120. Both accounts land in the
		same closing GL entries, so both must be in the company currency — a loss account in
		a foreign currency would post an unconvertible closing entry.

		The upstream port of PR #57811 pasted ``before_submit`` over the tail of
		``check_closing_account_currency`` and ate this half of the check. It carried no
		``@dokos`` marker, so every marker-count scan stayed green. Behavioural assert: the
		currency check must fire on the loss account alone, with the main account valid."""
		from unittest.mock import patch

		from erpnext.accounts.doctype.period_closing_voucher import (
			period_closing_voucher as pcv_module,
		)

		doc = frappe._dict(
			company="_Test Dokos FEC Currency Co",
			closing_account_head="120 - Result",
			closing_account_head_loss="129 - Loss",
		)
		currencies = {"120 - Result": "EUR", "129 - Loss": "USD"}

		with patch.object(pcv_module, "get_account_currency", side_effect=currencies.get), patch.object(
			pcv_module.frappe, "get_cached_value", return_value="EUR"
		):
			with self.assertRaises(
				frappe.ValidationError,
				msg="@dokos: Period Closing Voucher no longer validates the currency of "
				"closing_account_head_loss — the FEC 120/129 routing can close a period onto a "
				"foreign-currency compte 129.",
			):
				pcv_module.PeriodClosingVoucher.check_closing_account_currency(doc)

			# and it must stay silent when both accounts are in the company currency
			currencies["129 - Loss"] = "EUR"
			pcv_module.PeriodClosingVoucher.check_closing_account_currency(doc)

	def test_pcv_validates_loss_closing_account(self):
		"""@dokos: closing_account_head_loss gets the same account checks as closing_account_head.

		Upstream #62468 rewrote ``check_closing_account_type`` into ``check_closing_account``
		(root type, company, group, disabled, frozen) for the main account only. The -Xtheirs
		port dropped the dokos root-type check on the loss account (compte 129), so a period
		could close a loss onto an income account. Behavioural assert: with a valid main
		account, an invalid loss account must still be refused."""
		from unittest.mock import patch

		from erpnext.accounts.doctype.period_closing_voucher import (
			period_closing_voucher as pcv_module,
		)

		company = "_Test Dokos FEC Co"
		valid = frappe._dict(root_type="Equity", company=company, is_group=0, disabled=0)
		accounts = {"120 - Result": valid, "129 - Loss": frappe._dict(valid, root_type="Income")}
		doc = frappe.new_doc("Period Closing Voucher")
		doc.update(
			{
				"company": company,
				"closing_account_head": "120 - Result",
				"closing_account_head_loss": "129 - Loss",
			}
		)

		def get_account(doctype, name, *args, **kwargs):
			return accounts[name]

		with patch.object(pcv_module.frappe, "get_cached_value", side_effect=get_account), patch.object(
			pcv_module, "validate_frozen_account"
		):
			with self.assertRaisesRegex(
				frappe.ValidationError,
				"Closing Account \\(Loss\\)",
				msg="@dokos: Period Closing Voucher no longer validates closing_account_head_loss",
			):
				doc.check_closing_account()

			for bad in ({"company": "Other Co"}, {"is_group": 1}, {"disabled": 1}):
				accounts["129 - Loss"] = frappe._dict(valid, **bad)
				with self.assertRaises(frappe.ValidationError, msg=f"loss account not refused for {bad}"):
					doc.check_closing_account()

			accounts["129 - Loss"] = valid
			doc.check_closing_account()

	def test_reverse_gl_entries_drop_the_vat_declaration_stamp(self):
		"""@dokos: a reversal GL entry never inherits the original's ``vat_declaration``.

		``make_reverse_gl_entries`` deep-copies the original row, so without the reset the
		reversal carries the stamp and the next VAT declaration never sees it. When an Accounts
		Manager forces the cancellation of a declared voucher
		(``frappe.flags.allow_declared_vat_cancellation``), the reversal is booked live and
		dated today so the next declaration regularises it. The upstream #62468 port resolved
		a conflict on that loop to the upstream side and dropped the whole block."""
		from unittest.mock import patch

		from frappe.utils import getdate

		from erpnext.accounts import general_ledger
		from erpnext.regional.doctype.france_tax_declaration_preparation import (
			france_tax_declaration_preparation as declaration_module,
		)

		def reverse(forced):
			original = frappe._dict(
				name="GLE-DOKOS-GUARD",
				voucher_type="Journal Entry",
				voucher_no="JV-DOKOS-GUARD",
				company="_Test Company",
				posting_date="2025-03-10",
				debit=0,
				credit=200,
				debit_in_account_currency=0,
				credit_in_account_currency=200,
				remarks="guard",
				accounting_journal="VT",
				vat_declaration="VAT-DECL-0001",
			)
			made = []
			with (
				patch.object(declaration_module, "check_vat_declaration_before_cancel"),
				patch.object(general_ledger, "validate_accounting_period"),
				patch.object(general_ledger, "check_freezing_date"),
				patch.object(general_ledger, "validate_against_pcv"),
				patch.object(general_ledger, "get_accounting_number", return_value="AEN-GUARD"),
				patch.object(general_ledger, "make_entry", side_effect=lambda gle, *a, **k: made.append(gle)),
			):
				frappe.flags.allow_declared_vat_cancellation = forced
				try:
					general_ledger.make_reverse_gl_entries(
						gl_entries=[original], cancel_payment_ledger_entries=False
					)
				finally:
					frappe.flags.allow_declared_vat_cancellation = False
			self.assertEqual(len(made), 1)
			return made[0]

		reversal = reverse(forced=False)
		self.assertIsNone(
			reversal["vat_declaration"],
			"@dokos: the reversal GL entry inherits the original's vat_declaration stamp",
		)
		self.assertEqual(reversal["is_cancelled"], 1)

		forced = reverse(forced=True)
		self.assertIsNone(forced["vat_declaration"])
		self.assertEqual(forced["is_cancelled"], 0, "@dokos: a forced reversal must be booked live")
		self.assertEqual(
			getdate(forced["posting_date"]), getdate(), "@dokos: a forced reversal is dated today"
		)

	def test_pcv_keeps_the_loss_closing_account_field(self):
		"""@dokos: Period Closing Voucher keeps ``closing_account_head_loss`` in its schema.

		The FEC 120/129 routing (commit 6100f9107f) reads it in the controller and in
		``regional/france/opening_balances.py``. The port of PR #60170 resolved a JSON conflict
		with -Xtheirs and replaced the field with upstream's ``stock_value_difference``. The JSON
		has no ``@dokos`` marker and the controller still uses the field, so loss-making
		periods closed silently onto compte 120. Reads the JSON from disk: a meta-based check
		stays green on a site that has not migrated yet."""
		import json

		path = frappe.get_app_path(
			"erpnext", "accounts", "doctype", "period_closing_voucher", "period_closing_voucher.json"
		)
		with open(path) as f:
			schema = json.load(f)

		fields = {f["fieldname"]: f for f in schema["fields"]}
		self.assertIn(
			"closing_account_head_loss",
			fields,
			"@dokos: closing_account_head_loss dropped from period_closing_voucher.json",
		)
		self.assertEqual(fields["closing_account_head_loss"]["fieldtype"], "Link")
		self.assertEqual(fields["closing_account_head_loss"]["options"], "Account")
		order = schema["field_order"]
		self.assertIn("closing_account_head_loss", order)
		self.assertEqual(
			order.index("closing_account_head_loss"),
			order.index("closing_account_head") + 1,
			"@dokos: closing_account_head_loss must follow closing_account_head in field_order",
		)

	def test_france_setup_enqueues_journal_entry_templates(self):
		"""@dokos: regional/france/setup.py must keep seeding the default JE templates.

		The generator module (regional/france/journal_entry_templates.py) is pure-dokos and
		nothing upstream can touch it. What an upstream merge of setup.py silently drops is
		the CALL SITE — and with it the whole feature, with no marker left behind.

		``enqueue_after_commit=True`` is load-bearing, not styling: Company.on_update runs
		install_country_fixtures() BEFORE create_default_tax_template(), so the rate-specific
		VAT accounts (445720, 445620) do not exist yet while setup() runs. Turning this into
		a direct call would seed every VAT template against accounts created on the fly under
		the wrong parents."""
		import inspect

		from erpnext.regional.france import setup as france_setup

		source = inspect.getsource(france_setup.setup)
		self.assertIn(
			"create_default_journal_entry_templates",
			source,
			"@dokos: regional/france/setup.py no longer seeds the default Journal Entry Templates",
		)
		self.assertIn(
			"enqueue_after_commit=True",
			source,
			"@dokos: the JE template seeding must stay enqueued after commit — the VAT "
			"accounts it needs are created after install_country_fixtures()",
		)

	def test_nepal_deletion_lock_stays_removed(self):
		"""@dokos: erpnext.regional carries no check_deletion_permission and no doc_event calls it.

		The fork dropped upstream's Nepal deletion lock (hooks.py: "@dokos: not needed"). The
		frappe PR#59903 port (UAE VAT settings) appended rename_vat_settings to the module from
		the upstream base and pasted the function back, with its get_region import."""
		import erpnext.regional

		self.assertFalse(
			hasattr(erpnext.regional, "check_deletion_permission"),
			"@dokos: check_deletion_permission was pasted back into erpnext/regional/__init__.py",
		)
		for doctype, events in frappe.get_hooks("doc_events").items():
			for event, handlers in events.items():
				self.assertNotIn(
					"erpnext.regional.check_deletion_permission",
					handlers,
					f"@dokos: the Nepal deletion lock is hooked again on {doctype}.{event}",
				)

	def test_address_tax_category_keeps_its_country_fetch(self):
		"""@dokos: Address.tax_category is fetched from Country.default_tax_category (France setup).

		erpnext.patches.v16_0.migrate_address_contact_custom_fields deletes and recreates the
		field without `fetch_from`, so the Dokos patch that restores it must run after it."""
		from frappe.modules.patch_handler import get_patches_from_app

		from erpnext.regional.france.setup import make_custom_fields

		patches = get_patches_from_app("erpnext")
		self.assertGreater(
			patches.index("erpnext.patches.dokos.v5_0.restore_france_address_tax_category_fetch"),
			patches.index("erpnext.patches.v16_0.migrate_address_contact_custom_fields"),
			"@dokos: the Address tax category fetch is restored before upstream drops it again",
		)

		source = inspect.getsource(make_custom_fields)
		self.assertIn(
			'fetch_from="country.default_tax_category"',
			source,
			"@dokos: the France setup no longer fetches the Address tax category from the country",
		)

	def test_coa_import_clears_the_company_suspense_vat_accounts(self):
		"""@dokos: replacing a chart (chart_of_accounts_importer.unset_existing_data) must
		delete the company's Suspense VAT Accounts rows before its accounts.

		Those rows hold Dynamic Links to Account. The PR #62150 port switched the account
		deletion to frappe.delete_doc (link checks on) and dropped the @dokos delete: the
		import then failed with LinkExistsError on the first suspense/control account."""
		from erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer import (
			unset_existing_data,
		)

		company = frappe.get_doc(
			doctype="Company",
			company_name="_Test COA Suspense VAT",
			abbr="TCSV",
			country="United States",
			default_currency="USD",
			chart_of_accounts="Standard",
		).insert()
		for name in frappe.get_all("Item Tax Template", filters={"company": company.name}, pluck="name"):
			frappe.delete_doc("Item Tax Template", name)

		accounts = frappe.get_all("Account", filters={"company": company.name, "is_group": 0}, pluck="name")
		company.append(
			"suspense_accounts_settings",
			{
				"account_doctype": "Account",
				"vat_suspense_account": accounts[0],
				"vat_control_account": accounts[1],
				"tax_rate": 20,
			},
		)
		company.save()

		unset_existing_data(company.name)

		self.assertFalse(frappe.db.exists("Account", {"company": company.name}))
		self.assertFalse(frappe.db.exists("Suspense VAT Accounts", {"parent": company.name}))
