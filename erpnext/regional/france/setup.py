# Copyright (c) 2022, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import cstr, flt

from erpnext.regional.france import vat_accounts  # @dokos
from erpnext.regional.france.balance_sheet_templates import (  # @dokos
	install_balance_sheet_templates,
)
from erpnext.regional.france.chart_of_accounts import (  # @dokos
	FRENCH_CHARTS,
	default_account_numbers,
)
from erpnext.regional.france.intra_eu.scope import (  # @dokos
	DES_EXCLUSION_OTHER,
	DES_EXCLUSIONS,
	NATURES,
)
from erpnext.regional.france.intra_eu.vies import STATUSES as VIES_STATUSES  # @dokos
from erpnext.regional.france.journal_entry_templates import (  # @dokos
	create_default_journal_entry_templates,
)
from erpnext.regional.france.vat_accounts import setup_vat_settings  # @dokos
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
			frappe.enqueue(setup_vat_settings, company=company, enqueue_after_commit=True)  # @dokos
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
	install_balance_sheet_templates()  # @dokos


def make_custom_fields(update=True):
	# For translations
	__ = _("Tax Rate")
	__ = _("Tax Amount")
	__ = _("Total Amount")
	__ = _("SIREN Number")
	__ = _("Negative in Balance Sheet")
	__ = _("Gross / Depreciation / Net Columns")  # @dokos
	__ = _("Balance Sheet Mirror Category")
	__ = _("Default Tax Category")
	__ = _("Fichier des Écritures Comptables")
	__ = _("Opening Entries Journal")
	__ = _("Result Account (Profit)")
	__ = _("Result Account (Loss)")
	__ = _("Intra-EU Declarations")
	__ = _("Intra-EU Nature")
	__ = _("DES Exclusion")
	__ = _("DES Exclusion Note")
	__ = _("Empty: stock items are goods, the other items are services.")
	__ = _("A service of this category is never declared in the DES.")
	__ = _("VIES")
	__ = _("VIES Status")
	__ = _("VIES Checked On")
	__ = _("VIES Consultation Number")
	__ = _("VIES Name")
	__ = _("VIES Address")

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
		# @dokos: Brut / Amortissements / Net columns of a bilan template
		"Financial Report Template": [
			dict(
				fieldname="pcg_gross_depreciation_columns",
				label="Gross / Depreciation / Net Columns",
				fieldtype="Check",
				insert_after="report_type",
				depends_on='eval:doc.report_type == "Balance Sheet"',
				description=(
					"PCG only. Show the last period as Gross, Depreciation and Net, like the "
					"balance sheet report. Depreciation accounts are the ones of type "
					"Accumulated Depreciation or Depreciation."
				),
				translatable=0,
			),
		],
		"Item": get_intra_eu_item_fields(),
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
			*get_vies_customer_fields(),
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


def get_intra_eu_item_fields() -> list[dict]:
	"""The Item fields that place an item in the intra-EU declarations (DES, état récapitulatif TVA,
	EMEBI). Read by :mod:`erpnext.regional.france.intra_eu.scope`."""
	return [
		dict(
			fieldname="france_intra_eu_section",
			label="Intra-EU Declarations",
			fieldtype="Section Break",
			insert_after="customs_tariff_number",
			collapsible=1,
		),
		dict(
			fieldname="france_intra_eu_nature",
			label="Intra-EU Nature",
			fieldtype="Select",
			options="\n" + "\n".join(NATURES),
			insert_after="france_intra_eu_section",
			description="Empty: stock items are goods, the other items are services.",
			translatable=0,
		),
		dict(
			fieldname="france_des_exclusion",
			label="DES Exclusion",
			fieldtype="Select",
			options="\n" + "\n".join(DES_EXCLUSIONS),
			insert_after="france_intra_eu_nature",
			description="A service of this category is never declared in the DES.",
			translatable=0,
		),
		dict(
			fieldname="france_intra_eu_column_break",
			fieldtype="Column Break",
			insert_after="france_des_exclusion",
		),
		dict(
			fieldname="france_des_exclusion_note",
			label="DES Exclusion Note",
			fieldtype="Small Text",
			insert_after="france_intra_eu_column_break",
			depends_on="eval:doc.france_des_exclusion",
			mandatory_depends_on=f"eval:doc.france_des_exclusion=='{DES_EXCLUSION_OTHER}'",
			translatable=0,
		),
	]


def get_vies_customer_fields() -> list[dict]:
	"""The last VIES check of the customer's VAT number. Written by
	:mod:`erpnext.regional.france.intra_eu.vies`, never typed."""
	common = dict(read_only=1, no_copy=1, translatable=0)
	return [
		dict(
			fieldname="vies_section",
			label="VIES",
			fieldtype="Section Break",
			insert_after="tax_withholding_category",
			collapsible=1,
		),
		dict(
			fieldname="vies_status",
			label="VIES Status",
			fieldtype="Select",
			options="\n" + "\n".join(VIES_STATUSES),
			insert_after="vies_section",
			**common,
		),
		dict(
			fieldname="vies_checked_on",
			label="VIES Checked On",
			fieldtype="Datetime",
			insert_after="vies_status",
			**common,
		),
		dict(
			fieldname="vies_request_identifier",
			label="VIES Consultation Number",
			fieldtype="Data",
			insert_after="vies_checked_on",
			description="The proof of the check towards the tax administration.",
			**common,
		),
		dict(fieldname="vies_column_break", fieldtype="Column Break", insert_after="vies_request_identifier"),
		dict(
			fieldname="vies_name",
			label="VIES Name",
			fieldtype="Data",
			insert_after="vies_column_break",
			**common,
		),
		dict(
			fieldname="vies_address",
			label="VIES Address",
			fieldtype="Small Text",
			insert_after="vies_name",
			**common,
		),
	]


def add_custom_roles_for_reports():
	report_name = "Fichier des Ecritures Comptables"

	if not frappe.db.get_value("Custom Role", dict(report=report_name)):
		frappe.get_doc(
			dict(doctype="Custom Role", report=report_name, roles=[dict(role="Accounts Manager")])
		).insert()


def make_fixtures(company=None):
	company = company if company else frappe.db.get_value("Global Defaults", None, "default_company")
	company_doc: Company = frappe.get_doc("Company", company)  # type: ignore

	# @dokos: both French charts carry the same numbers for the company defaults
	if company_doc.chart_of_accounts in FRENCH_CHARTS:
		accounts = frappe.get_all(
			"Account",
			filters={"disabled": 0, "is_group": 0, "company": company},
			fields=["name", "account_number"],
		)
		account_map = default_accounts_mapping(accounts, company_doc)
		for account in account_map:
			frappe.db.set_value("Company", company, account, account_map[account])


def default_accounts_mapping(accounts, company):
	"""@dokos: the company default accounts found by number in the French chart.

	A number the company's chart does not have is left out, so it never clears the value
	``Company.set_default_accounts`` already found by account type.
	"""
	by_number = {cstr(account.account_number).strip(): account.name for account in accounts}
	return {
		field: by_number[number]
		for field, number in default_account_numbers(company.chart_of_accounts).items()
		if number in by_number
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
			# @dokos: get_value() was called with the *field name* instead of the account
			# stored in it, so it always compared the rate of a non-existent account.
			account = row.get(field)
			if not account:
				continue
			if flt(frappe.db.get_value("Account", account, "tax_rate")) != flt(row.tax_rate):  # type: ignore
				frappe.db.set_value("Account", account, "tax_rate", flt(row.tax_rate))

	if not doc.suspense_accounts_settings:
		# @dokos: pair each suspense account with the *control* account of the same rate.
		# The role map is the arbiter, so the autoliquidation accounts (445662, 4452,
		# 445718, 445663) can never be picked as a control account: a real site ended up
		# with 44564200 paired to 44566200 because any 4456% account of the right rate
		# was accepted.
		suspense_roles = {
			"44574%": (vat_accounts.ROLE_COLLECTED_SUSPENSE, vat_accounts.ROLE_COLLECTED_CONTROL),
			"44564%": (vat_accounts.ROLE_DEDUCTIBLE_SUSPENSE, vat_accounts.ROLE_DEDUCTIBLE_CONTROL),
		}
		for acc_numbers, (suspense_role, control_role) in suspense_roles.items():
			for account in frappe.get_all(
				"Account",
				filters=dict(
					account_number=("like", acc_numbers), account_type="Tax", company=doc.name, is_group=0
				),
				fields=["name", "account_number", "tax_rate"],
			):
				if vat_accounts.resolve_role(account.account_number) != suspense_role:
					continue

				control_account = get_vat_control_account(doc.name, account, control_role)
				if control_account:
					suspense_account_doc: SuspenseVATAccounts = frappe.new_doc("Suspense VAT Accounts")  # type: ignore
					suspense_account_doc.parenttype = "Company"
					suspense_account_doc.parent = doc.name
					suspense_account_doc.parentfield = "suspense_accounts_settings"
					suspense_account_doc.account_doctype = "Account"
					suspense_account_doc.vat_suspense_account = account.name
					suspense_account_doc.vat_control_account = control_account
					suspense_account_doc.tax_rate = account.tax_rate
					suspense_account_doc.insert(ignore_permissions=True)


def get_vat_control_account(company, suspense_account, control_role):
	"""@dokos: the control account of the same rate a suspense account transfers its VAT to.

	Candidates are restricted to the accounts resolving to ``control_role``
	(:mod:`erpnext.regional.france.vat_accounts`), which rules out the autoliquidation and
	credit accounts of the same family. The most specific prefix wins, so ``445710`` is
	preferred over a generic ``4457x`` account.
	"""
	candidates = frappe.get_all(
		"Account",
		filters=dict(
			account_number=("like", f"{(suspense_account.account_number or '')[:4]}%"),
			name=("!=", suspense_account.name),
			tax_rate=suspense_account.tax_rate,
			account_type="Tax",
			is_group=0,
			company=company,
		),
		fields=["name", "account_number"],
		order_by="account_number asc",
	)

	best = None
	best_length = 0
	for candidate in candidates:
		if vat_accounts.resolve_role(candidate.account_number) != control_role:
			continue
		length = max(
			(
				len(prefix)
				for prefix in vat_accounts.ROLE_PREFIXES[control_role]
				if (candidate.account_number or "").startswith(prefix)
			),
			default=0,
		)
		if length > best_length:
			best, best_length = candidate.name, length

	return best
