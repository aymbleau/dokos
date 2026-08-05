# Copyright (c) 2022, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import cint, flt

from erpnext.regional.france.journal_entry_templates import (  # @dokos
	create_default_journal_entry_templates,
)
from erpnext.setup.setup_wizard.operations.company_setup import (
	create_accounting_journals,
)

if TYPE_CHECKING:
	from erpnext.accounts.doctype.suspense_vat_accounts.suspense_vat_accounts import SuspenseVATAccounts
	from erpnext.setup.doctype.company.company import Company


def setup(company=None, patch=True):
	setup_company_independent_fixtures()
	if not patch:
		if company:
			make_fixtures(company)

		setup_accounts_settings()

		if company:
			create_accounting_journals(company)
			frappe.enqueue(setup_suspense_accounts, company=company, enqueue_after_commit=True)
			# @dokos: enqueued after commit on purpose — the rate-specific VAT accounts
			# (445720, 445620) are created by Company.create_default_tax_template(), which
			# runs AFTER install_country_fixtures() in Company.on_update.
			frappe.enqueue(
				create_default_journal_entry_templates,
				company=company,
				enqueue_after_commit=True,
				job_id=f"france-je-templates-{company}",
				deduplicate=True,
			)


def setup_company_independent_fixtures():
	make_custom_fields()
	add_custom_roles_for_reports()


def make_custom_fields(update=True):
	# For translations
	__ = _("Tax Rate")
	__ = _("Tax Amount")
	__ = _("Total Amount")
	__ = _("SIREN Number")
	__ = _("Negative in Balance Sheet")
	__ = _("Balance Sheet Mirror Category")
	__ = _("Default Tax Category")
	__ = _("Fichier des Écritures Comptables")
	__ = _("Opening Entries Journal")
	__ = _("Result Account (Profit)")
	__ = _("Result Account (Loss)")

	invoice_item_fields = [
		dict(
			fieldname="tax_rate",
			label="Tax Rate",
			fieldtype="Float",
			insert_after="item_tax_template",
			print_hide=1,
			read_only=1,
			translatable=0,
		),
		dict(
			fieldname="tax_amount",
			label="Tax Amount",
			fieldtype="Currency",
			insert_after="tax_rate",
			print_hide=1,
			read_only=1,
			options="Company:company:default_currency",
			translatable=0,
		),
		dict(
			fieldname="total_amount",
			label="Total Amount",
			fieldtype="Currency",
			insert_after="tax_amount",
			print_hide=1,
			read_only=1,
			options="Company:company:default_currency",
			translatable=0,
		),
	]

	custom_fields = {
		"Account": [
			dict(
				fieldname="negative_in_balance_sheet",
				label="Keep Negative Balance on Own Side",
				fieldtype="Check",
				insert_after="include_in_gross",
				depends_on='eval:doc.report_type=="Balance Sheet" && !doc.is_group',
				# The check reads the other way round from what the name suggests: set (the
				# default) disables the French mirror rule entirely. See
				# erpnext/regional/france/balance_sheet_presentation.py.
				description=(
					"Checked (default): the account stays on its own side of the balance sheet even "
					"when its balance reverses. Clear it to present the account under its mirror "
					"category instead, as required by the PCG for class 4 and 5 accounts."
				),
				default="1",
			),
			dict(
				fieldname="balance_sheet_alternative_category",
				label="Balance Sheet Mirror Category",
				fieldtype="Link",
				options="Account",
				insert_after="negative_in_balance_sheet",
				depends_on='eval:doc.report_type=="Balance Sheet" && !doc.is_group && !doc.negative_in_balance_sheet',
				translatable=0,
			),
		],
		# Configuration of the à-nouveau block the FEC export opens with.
		# It lives on Company rather than on Period Closing Voucher because the block has to
		# exist for a company that never closes a period — see
		# erpnext.regional.france.opening_balances.
		"Company": [
			dict(
				fieldname="fec_section",
				label="Fichier des Écritures Comptables",
				fieldtype="Section Break",
				insert_after="default_finance_book",
				collapsible=1,
			),
			dict(
				fieldname="fec_opening_journal",
				label="Opening Entries Journal",
				fieldtype="Link",
				options="Accounting Journal",
				insert_after="fec_section",
				description=(
					"Journal the à-nouveaux are filed under in the FEC. Defaults to this company's "
					"journal of type Opening."
				),
				translatable=0,
			),
			dict(
				fieldname="fec_column_break",
				fieldtype="Column Break",
				insert_after="fec_opening_journal",
			),
			dict(
				fieldname="fec_result_account",
				label="Result Account (Profit)",
				fieldtype="Link",
				options="Account",
				insert_after="fec_column_break",
				description=(
					"Carries a profit that predates the exercice when it was not closed by a Period "
					"Closing Voucher. Defaults to the last closing's account, then to PCG 120."
				),
				translatable=0,
			),
			dict(
				fieldname="fec_result_loss_account",
				label="Result Account (Loss)",
				fieldtype="Link",
				options="Account",
				insert_after="fec_result_account",
				description=(
					"The loss counterpart of Result Account (Profit). Defaults to the last closing's "
					"loss account, then to PCG 129."
				),
				translatable=0,
			),
		],
		"Financial Report Row": [
			dict(
				fieldname="balance_sheet_side",
				label="Balance Sheet Side",
				fieldtype="Select",
				options="\nAsset\nLiability",
				insert_after="reverse_sign",
				description=(
					"PCG only. Set it to make this row a balance-sheet rubric: an account then "
					"contributes only when the sign of its closing balance puts it on this side, "
					"following its mirror category. Leave empty to keep the standard behaviour."
				),
				translatable=0,
			),
		],
		"Purchase Invoice Item": invoice_item_fields,
		"Sales Order Item": invoice_item_fields,
		"Delivery Note Item": invoice_item_fields,
		"Sales Invoice Item": invoice_item_fields,
		"Quotation Item": invoice_item_fields,
		"Purchase Order Item": invoice_item_fields,
		"Purchase Receipt Item": invoice_item_fields,
		"Supplier Quotation Item": invoice_item_fields,
		"Customer": [
			dict(fieldname="customer_info_section", fieldtype="Section Break", insert_after="image"),
			dict(
				fieldname="siren_number",
				label="SIREN Number",
				fieldtype="Data",
				insert_after="customer_info_section",
				translatable=0,
				allow_in_quick_entry=1,
			),
		],
		"Supplier": [
			dict(fieldname="supplier_info_section", fieldtype="Section Break", insert_after="image"),
			dict(
				fieldname="siren_number",
				label="SIREN Number",
				fieldtype="Data",
				insert_after="supplier_info_section",
				translatable=0,
				allow_in_quick_entry=1,
			),
		],
		"Country": [
			dict(
				fieldname="default_tax_category",
				label="Default Tax Category",
				fieldtype="Link",
				options="Tax Category",
				insert_after="code",
				description="Used to set the tax category on addresses and parties from this country",
				translatable=0,
			),
		],
		"Address": [
			# Adds country-based tax category determination to the field created in
			# erpnext.setup.install.create_address_and_contact_custom_fields.
			# Kept here so the fetch_from only exists alongside Country.default_tax_category.
			dict(
				fieldname="tax_category",
				label="Tax Category",
				fieldtype="Link",
				options="Tax Category",
				insert_after="fax",
				fetch_from="country.default_tax_category",
				fetch_if_empty=1,
			),
			dict(
				fieldname="siret_number",
				label="SIRET Number",
				fieldtype="Data",
				insert_after="tax_category",
				translatable=0,
			),
		],
		"Sales Invoice": [
			dict(
				fieldname="siren_number",
				label="SIREN Number",
				fieldtype="Data",
				insert_after="tax_id",
				translatable=0,
				read_only=1,
				fetch_from="customer.siren_number",
			)
		],
		"Purchase Invoice": [
			dict(
				fieldname="siren_number",
				label="SIREN Number",
				fieldtype="Data",
				insert_after="tax_id",
				translatable=0,
				read_only=1,
				fetch_from="supplier.siren_number",
			)
		],
	}
	create_custom_fields(custom_fields, ignore_validate=frappe.flags.in_patch, update=update)  # type: ignore


def add_custom_roles_for_reports():
	report_name = "Fichier des Ecritures Comptables"

	if not frappe.db.get_value("Custom Role", dict(report=report_name)):
		frappe.get_doc(
			dict(doctype="Custom Role", report=report_name, roles=[dict(role="Accounts Manager")])
		).insert()


def make_fixtures(company=None):
	company = company if company else frappe.db.get_value("Global Defaults", None, "default_company")
	company_doc: Company = frappe.get_doc("Company", company)  # type: ignore

	if company_doc.chart_of_accounts == "Plan Comptable Général":
		accounts = frappe.get_all(
			"Account",
			filters={"disabled": 0, "is_group": 0, "company": company},
			fields=["name", "account_number"],
		)
		account_map = default_accounts_mapping(accounts, company_doc)
		for account in account_map:
			frappe.db.set_value("Company", company, account, account_map[account])


def default_accounts_mapping(accounts, company):
	account_map = {
		"inter_banks_transfer_account": 580,
		"default_receivable_account": 411,
		"round_off_account": 658,
		"write_off_account": 658,
		"discount_allowed_account": 709,
		"discount_received_account": 609,
		"exchange_gain_loss_account": 666,
		"unrealized_exchange_gain_loss_account": 686,
		"default_payable_account": 401,
		"default_expense_account": 600,
		"default_income_account": 701,
		"default_deferred_revenue_account": 487,
		"default_deferred_expense_account": 486,
		"default_inventory_account": 310,
		"stock_adjustment_account": 603,
		"stock_received_but_not_billed": 4081,
		"stock_delivered_but_not_billed": 418,
		"default_provisional_account": 4081,
		"accumulated_depreciation_account": 281,
		"depreciation_expense_account": 681,
		"disposal_account": 675,
		"capital_work_in_progress_account": 231,
		"asset_received_but_not_billed": 722,
		"default_advance_received_account": 4191,
		"default_advance_paid_account": 4091,
	}

	return {
		x: ([y.name for y in accounts if cint(y.account_number) == account_map[x]] or [""])[0]
		for x in account_map
	}


def setup_accounts_settings():
	if frappe.flags.in_test:
		return

	frappe.db.set_single_value("Accounts Settings", "mandatory_accounting_journal", 1)
	frappe.db.set_single_value("Accounts Settings", "force_unique_journal_in_transaction", 1)


def update_regional_tax_settings(country, company):
	pass


def setup_suspense_accounts(company):
	doc = frappe.get_doc("Company", company)

	for row in doc.suspense_accounts_settings:
		if row.vat_suspense_account == row.vat_control_account:
			frappe.throw(_("Please set different account for VAT Suspense Account and VAT Control Account"))

		for field in ("vat_suspense_account", "vat_control_account"):
			if flt(frappe.db.get_value("Account", field, "tax_rate")) != flt(row.tax_rate):  # type: ignore
				frappe.db.set_value("Account", field, "tax_rate", flt(row.tax_rate))

	if not doc.suspense_accounts_settings:
		for acc_numbers in ("44574%", "44564%"):
			for account in frappe.get_all(
				"Account",
				filters=dict(
					account_number=("like", acc_numbers), account_type="Tax", company=doc.name, is_group=0
				),
				fields=["name", "tax_rate"],
			):
				if control_account := frappe.db.get_value(
					"Account",
					dict(
						account_number=("like", f"{acc_numbers[:4]}%"),
						name=("!=", account.name),
						tax_rate=account.tax_rate,
						account_type="Tax",
						company=doc.name,
					),
				):
					suspense_account_doc: SuspenseVATAccounts = frappe.new_doc("Suspense VAT Accounts")  # type: ignore
					suspense_account_doc.parenttype = "Company"
					suspense_account_doc.parent = doc.name
					suspense_account_doc.parentfield = "suspense_accounts_settings"
					suspense_account_doc.account_doctype = "Account"
					suspense_account_doc.vat_suspense_account = account.name
					suspense_account_doc.vat_control_account = control_account  # type: ignore
					suspense_account_doc.tax_rate = account.tax_rate
					suspense_account_doc.insert(ignore_permissions=True)
