# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: default Journal Entry Templates for French companies.

The dense Journal Entry entry screen (``erpnext/public/js/accounts/journal_entry_ledger.js``)
opens on a template gallery. Without seeded templates that gallery is an empty page, so a
France + "Plan Comptable Général" company gets the 20 *écritures d'opérations diverses* below
at setup time.

Scope rule
----------
No template for an operation that already has a dedicated doctype. Payments to or from a
party belong in **Payment Entry**, and depreciation / disposal belong in the **Asset** module;
a Journal Entry template for those would teach the wrong workflow. Also deliberately absent:
bad-debt write-off (654/411), transfer to doubtful receivables (416/411) and shareholder
current account (455), which are all party-bearing, and FX revaluation, whose 476/477
conversion accounts are groups in the PCG.

Ordering constraint
-------------------
``Company.on_update`` calls ``install_country_fixtures()`` (which lands in
``regional.france.setup.setup``) BEFORE ``create_default_tax_template()``. The rate-specific
VAT accounts (445720, 445620) come from the latter, via ``country_wise_tax.json``, so they do
not exist yet while France setup runs. ``setup()`` therefore enqueues this module's
orchestrator with ``enqueue_after_commit=True``. As a belt-and-braces, a missing account is
created rather than skipped — and ``taxes_setup.get_or_create_account()`` matches on account
number, so an account created here is reused by the tax-template setup, not duplicated.

Frozen titles
-------------
``template_title`` is the autoname of Journal Entry Template and is globally unique, so titles
are suffixed with the company abbreviation (like ``AccountingJournal.autoname``) and frozen in
the language active when the template is created. This mirrors the existing behaviour of
``create_accounting_journals()`` (``_("MOP") - ABBR``) and of the ``_("Main")`` cost center.
"""

import frappe
from frappe import _
from frappe.utils import cstr

TREASURY = "#2490EF"
TAX = "#7C3AED"
PAYROLL = "#F5A623"
FINANCING = "#0EA5E9"
CLOSING = "#6E7C87"
OPENING = "#29CD42"

PCG = "Plan Comptable Général"

# Row recipes reused across templates. Each carries everything needed to CREATE the account,
# not just to look it up: `resolve_or_create_account` falls back to creating it under
# `parent_number` when a site runs a trimmed or customised chart.
VAT_COLLECTED = {
	"account_number": "445720",
	"account_name": "TVA 20% Collectée",  # exactly as in country_wise_tax.json
	"root_type": "Liability",
	"account_type": "Tax",
	"parent_number": "4457",
	"tax_rate": 20.0,
}
VAT_DEDUCTIBLE = {
	"account_number": "445620",
	"account_name": "TVA 20% Déductible",
	"root_type": "Asset",
	"account_type": "Tax",
	"parent_number": "4456",
	"tax_rate": 20.0,
}
VAT_PAYABLE = {
	"account_number": "44551",
	"account_name": "TVA à décaisser",
	"root_type": "Liability",
	"parent_number": "4455",
}
BANK = {
	"account_number": "5121",
	"account_name": "Comptes en monnaie nationale",
	"root_type": "Asset",
	"account_type": "Bank",
	"parent_number": "512",
}
CASH = {
	"account_number": "5311",
	"account_name": "Caisse en monnaie nationale",
	"root_type": "Asset",
	"account_type": "Cash",
	"parent_number": "531",
}


def _row(recipe: dict, side: str, user_remark: str, **overrides) -> dict:
	"""Build a row spec: an account recipe + which side of the entry it seeds."""
	return {**recipe, "side": side, "user_remark": user_remark, **overrides}


def get_default_journal_entry_templates() -> list[dict]:
	"""The 20 default French templates.

	Built at call time, never as a module constant: a module-level list would resolve every
	``_()`` at import time and freeze the first-loaded language into the worker process for
	its whole life. Inline literals are also what ``bench get-untranslated`` extracts.

	``default_debit`` / ``default_credit`` are both seeded at 0 — the accountant types the
	amount. What the template carries is *which side each account sits on*, in the right
	order, which is what the gallery preview and ``from_template`` consume.
	"""
	return [
		{
			"key": "vat_return",
			"title": _("VAT Return"),
			"description": _("Clear collected and deductible VAT into the VAT payable account."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "percent",
			"color": TAX,
			"rows": [
				_row(VAT_COLLECTED, "debit", _("VAT collected")),
				_row(VAT_DEDUCTIBLE, "credit", _("VAT deductible")),
				_row(VAT_PAYABLE, "credit", _("VAT payable to the Treasury")),
			],
		},
		{
			"key": "vat_payment",
			"title": _("VAT Payment"),
			"description": _("Settle the VAT payable balance with the Treasury."),
			"voucher_type": "Bank Entry",
			"journal_types": ["Bank", "Miscellaneous"],
			"icon": "landmark",
			"color": TAX,
			"rows": [
				_row(VAT_PAYABLE, "debit", _("VAT payable to the Treasury")),
				_row(BANK, "credit", _("Bank")),
			],
		},
		{
			"key": "payroll_booking",
			"title": _("Payroll Booking"),
			"description": _("Book gross salaries and employer social contributions for the period."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "users",
			"color": PAYROLL,
			"rows": [
				_row(
					{
						"account_number": "641",
						"account_name": "Rémunérations du personnel",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"debit",
					_("Gross salaries"),
				),
				_row(
					{
						"account_number": "645",
						"account_name": "Charges de Sécurité sociale et de prévoyance",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"debit",
					_("Employer social contributions"),
				),
				_row(
					{
						"account_number": "421",
						"account_name": "Personnel - Rémunérations dues",
						"root_type": "Liability",
						"account_type": "Payable",
					},
					"credit",
					_("Net salaries due"),
				),
				_row(
					{
						"account_number": "430",
						"account_name": "Sécurité Sociale et autres organismes sociaux",
						"root_type": "Liability",
						"account_type": "Payable",
					},
					"credit",
					_("Social security bodies"),
				),
			],
		},
		{
			"key": "accrued_payroll",
			"title": _("Accrued Payroll and Paid Leave"),
			"description": _("Year-end accrual for paid leave and the related payroll taxes."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "calendar-days",
			"color": PAYROLL,
			"rows": [
				_row(
					{
						"account_number": "641",
						"account_name": "Rémunérations du personnel",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"debit",
					_("Accrued paid leave"),
				),
				_row(
					{
						"account_number": "645",
						"account_name": "Charges de Sécurité sociale et de prévoyance",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"debit",
					_("Social contributions on accrued leave"),
				),
				_row(
					{
						"account_number": "428",
						"account_name": "Personnel - Charges à payer et produits à recevoir",
						"root_type": "Liability",
						"account_type": "Payable",
					},
					"credit",
					_("Accrued payroll liability"),
				),
				_row(
					{
						"account_number": "4482",
						"account_name": "Charges fiscales à payer sur congés à payer",
						"root_type": "Liability",
						"parent_number": "448",
					},
					"credit",
					_("Accrued payroll taxes"),
				),
			],
		},
		{
			"key": "bank_charges",
			"title": _("Bank Charges"),
			"description": _("Account fees and commissions charged directly by the bank."),
			"voucher_type": "Bank Entry",
			"journal_types": ["Bank", "Miscellaneous"],
			"icon": "receipt",
			"color": TREASURY,
			"rows": [
				_row(
					{
						"account_number": "627",
						"account_name": "Services bancaires et assimilés",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"debit",
					_("Bank charges"),
				),
				_row(VAT_DEDUCTIBLE, "debit", _("VAT deductible")),
				_row(BANK, "credit", _("Bank")),
			],
		},
		{
			"key": "cash_deposit",
			"title": _("Cash Deposit to Bank"),
			"description": _("Pay the cash on hand into the bank account."),
			"voucher_type": "Contra Entry",
			"journal_types": ["Bank", "Miscellaneous"],
			"icon": "arrow-left-right",
			"color": TREASURY,
			"rows": [
				_row(BANK, "debit", _("Bank")),
				_row(CASH, "credit", _("Cash on hand")),
			],
		},
		{
			"key": "cash_takings",
			"title": _("Daily Cash Takings"),
			"description": _("Record the day's cash sales including collected VAT."),
			"voucher_type": "Cash Entry",
			"journal_types": ["Cash", "Miscellaneous"],
			"icon": "banknote",
			"color": TREASURY,
			"rows": [
				_row(CASH, "debit", _("Cash on hand")),
				_row(
					{
						"account_number": "707",
						"account_name": "Ventes de marchandises",
						"root_type": "Income",
						"account_type": "Income Account",
					},
					"credit",
					_("Goods sold"),
				),
				_row(VAT_COLLECTED, "credit", _("VAT collected")),
			],
		},
		{
			"key": "petty_cash_expense",
			"title": _("Petty Cash Expense"),
			"description": _("Small purchase settled straight out of the cash box."),
			"voucher_type": "Cash Entry",
			"journal_types": ["Cash", "Miscellaneous"],
			"icon": "coins",
			"color": TREASURY,
			"rows": [
				_row(
					{
						"account_number": "606",
						"account_name": "Achats non stockés de matière et fournitures",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"debit",
					_("Consumables"),
				),
				_row(VAT_DEDUCTIBLE, "debit", _("VAT deductible")),
				_row(CASH, "credit", _("Cash on hand")),
			],
		},
		{
			"key": "internal_transfer",
			"title": _("Internal Funds Transfer"),
			"description": _("Move funds between two treasury accounts through the transit account."),
			"voucher_type": "Contra Entry",
			"journal_types": ["Bank", "Miscellaneous"],
			"icon": "scale",
			"color": TREASURY,
			"rows": [
				_row(
					{
						"account_number": "580",
						"account_name": "Virements internes",
						"root_type": "Asset",
						"account_type": "Bank",
					},
					"debit",
					_("Internal transfer account"),
				),
				_row(BANK, "credit", _("Bank")),
			],
		},
		{
			"key": "loan_receipt",
			"title": _("Bank Loan Receipt"),
			"description": _("Record the funds released by a new bank loan."),
			"voucher_type": "Bank Entry",
			"journal_types": ["Bank", "Miscellaneous"],
			"icon": "piggy-bank",
			"color": FINANCING,
			"rows": [
				_row(BANK, "debit", _("Bank")),
				_row(
					{
						"account_number": "164",
						"account_name": "Emprunts auprès des établissements de crédit",
						"root_type": "Liability",
						"account_type": "Payable",
					},
					"credit",
					_("Loan principal"),
				),
			],
		},
		{
			"key": "loan_instalment",
			"title": _("Loan Instalment"),
			"description": _("Split a loan instalment between principal repayment and interest."),
			"voucher_type": "Bank Entry",
			"journal_types": ["Bank", "Miscellaneous"],
			"icon": "calendar-clock",
			"color": FINANCING,
			"rows": [
				_row(
					{
						"account_number": "164",
						"account_name": "Emprunts auprès des établissements de crédit",
						"root_type": "Liability",
						"account_type": "Payable",
					},
					"debit",
					_("Principal repayment"),
				),
				_row(
					{
						"account_number": "661",
						"account_name": "Charges d'intérêts",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"debit",
					_("Interest"),
				),
				_row(BANK, "credit", _("Bank")),
			],
		},
		{
			"key": "prepaid_expenses",
			"title": _("Prepaid Expenses Cut-off"),
			"description": _("Defer the share of an expense that belongs to the next period."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "hourglass",
			"color": CLOSING,
			"rows": [
				_row(
					{
						"account_number": "486",
						"account_name": "Charges constatées d'avance",
						"root_type": "Asset",
					},
					"debit",
					_("Prepaid expenses"),
				),
				_row(
					{
						"account_number": "613",
						"account_name": "Locations",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"credit",
					_("Expense to defer"),
				),
			],
		},
		{
			"key": "deferred_revenue",
			"title": _("Deferred Revenue Cut-off"),
			"description": _("Defer the share of an invoiced service not yet delivered."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "clock",
			"color": CLOSING,
			"rows": [
				_row(
					{
						"account_number": "706",
						"account_name": "Prestations de services",
						"root_type": "Income",
						"account_type": "Income Account",
					},
					"debit",
					_("Revenue to defer"),
				),
				_row(
					{
						"account_number": "487",
						"account_name": "Produits constatés d'avance",
						"root_type": "Liability",
					},
					"credit",
					_("Deferred revenue"),
				),
			],
		},
		{
			"key": "accrued_supplier_invoices",
			"title": _("Accrued Supplier Invoices"),
			"description": _("Goods or services received but not yet invoiced by the supplier."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "package",
			"color": CLOSING,
			"rows": [
				_row(
					{
						"account_number": "606",
						"account_name": "Achats non stockés de matière et fournitures",
						"root_type": "Expense",
						"account_type": "Expense Account",
					},
					"debit",
					_("Expense to accrue"),
				),
				_row(
					{
						"account_number": "44586",
						"account_name": "Taxes sur le chiffre d'affaires sur factures non parvenues",
						# Liability, not Asset: the whole 4458 subtree hangs under 445
						# "Dettes fiscales et sociales" in the PCG, deductible or not.
						"root_type": "Liability",
						"parent_number": "4458",
					},
					"debit",
					_("VAT on invoices not received"),
				),
				_row(
					{
						"account_number": "4081",
						"account_name": "Fournisseurs - Factures non parvenues",
						"root_type": "Liability",
					},
					"credit",
					_("Invoices not received"),
				),
			],
		},
		{
			"key": "accrued_customer_invoices",
			"title": _("Accrued Customer Invoices"),
			"description": _("Services delivered but not yet invoiced to the customer."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "file-text",
			"color": CLOSING,
			"rows": [
				_row(
					{
						"account_number": "418",
						"account_name": "Clients - Produits non encore facturés",
						"root_type": "Asset",
					},
					"debit",
					_("Invoices to be issued"),
				),
				_row(
					{
						"account_number": "706",
						"account_name": "Prestations de services",
						"root_type": "Income",
						"account_type": "Income Account",
					},
					"credit",
					_("Revenue to accrue"),
				),
				_row(
					{
						"account_number": "44587",
						"account_name": "Taxes sur le chiffre d'affaires sur factures à établir",
						"root_type": "Liability",
						"parent_number": "4458",
					},
					"credit",
					_("VAT on invoices to be issued"),
				),
			],
		},
		{
			"key": "inventory_variation",
			"title": _("Inventory Variation"),
			"description": _("Adjust the closing stock against the inventory variation account."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "boxes",
			"color": CLOSING,
			"rows": [
				_row(
					{
						"account_number": "603",
						"account_name": "Variation des stocks (approvisionnements et marchandises)",
						"root_type": "Expense",
						"account_type": "Stock Adjustment",
					},
					"debit",
					_("Inventory variation"),
				),
				_row(
					{
						"account_number": "310",
						"account_name": "Matières premières (et fournitures)",
						"root_type": "Asset",
						"account_type": "Stock",
					},
					"credit",
					_("Closing stock"),
				),
			],
		},
		{
			"key": "receivable_impairment",
			"title": _("Receivable Impairment"),
			"description": _("Provision against a receivable whose collection has become doubtful."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "shield-alert",
			"color": CLOSING,
			"rows": [
				_row(
					{
						"account_number": "681",
						"account_name": "Dotations aux amortissements, dépréciations et provisions",
						"root_type": "Expense",
						"account_type": "Depreciation",
					},
					"debit",
					_("Impairment charge"),
				),
				_row(
					{
						"account_number": "491",
						"account_name": "Dépréciation des comptes de clients",
						"root_type": "Asset",
					},
					"credit",
					_("Receivable impairment"),
				),
			],
		},
		{
			"key": "income_tax_charge",
			"title": _("Corporate Income Tax Charge"),
			"description": _("Book the corporate income tax due for the financial year."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "building-2",
			"color": TAX,
			"rows": [
				_row(
					{
						"account_number": "695",
						"account_name": "Impôts sur les bénéfices",
						"root_type": "Expense",
						"account_type": "Tax",
					},
					"debit",
					_("Corporate income tax"),
				),
				_row(
					{
						"account_number": "444",
						"account_name": "État - Impôts sur les bénéfices",
						"root_type": "Liability",
						"account_type": "Tax",
					},
					"credit",
					_("Income tax payable"),
				),
			],
		},
		{
			"key": "profit_allocation",
			"title": _("Profit Allocation"),
			"description": _("Allocate the result of the year to reserves, retained earnings and dividends."),
			"voucher_type": "Journal Entry",
			"journal_types": ["Miscellaneous"],
			"icon": "chart-pie",
			"color": CLOSING,
			"rows": [
				_row(
					{
						"account_number": "120",
						"account_name": "Résultat de l'exercice",
						"root_type": "Equity",
						"account_type": "Equity",
					},
					"debit",
					_("Result of the year"),
				),
				_row(
					{
						"account_number": "1061",
						"account_name": "Réserve légale",
						"root_type": "Equity",
						"account_type": "Equity",
						"parent_number": "106",
					},
					"credit",
					_("Legal reserve"),
				),
				_row(
					{
						"account_number": "110",
						"account_name": "Report à nouveau",
						"root_type": "Equity",
						"account_type": "Equity",
					},
					"credit",
					_("Retained earnings"),
				),
				_row(
					{
						"account_number": "457",
						"account_name": "Associés - Dividendes à payer",
						"root_type": "Liability",
						"account_type": "Payable",
					},
					"credit",
					_("Dividends payable"),
				),
			],
		},
		{
			"key": "opening_balances",
			"title": _("Opening Balances"),
			"description": _("Skeleton for carrying the closing balance sheet forward into a new year."),
			"voucher_type": "Opening Entry",
			"journal_types": ["Opening", "Miscellaneous"],
			"icon": "flag",
			"color": OPENING,
			"is_opening": "Yes",
			# No party_type on 411 / 401: an opening skeleton is per-account, not per-party.
			"rows": [
				_row(
					{
						"account_number": "218",
						"account_name": "Autres immobilisations corporelles",
						"root_type": "Asset",
						"account_type": "Fixed Asset",
					},
					"debit",
					_("Fixed assets"),
				),
				_row(
					{
						"account_number": "310",
						"account_name": "Matières premières (et fournitures)",
						"root_type": "Asset",
						"account_type": "Stock",
					},
					"debit",
					_("Inventory"),
				),
				_row(
					{
						"account_number": "411",
						"account_name": "Clients",
						"root_type": "Asset",
						"account_type": "Receivable",
					},
					"debit",
					_("Trade receivables"),
				),
				_row(BANK, "debit", _("Bank")),
				_row(
					{
						"account_number": "281",
						"account_name": "Amortissements des immobilisations corporelles",
						"root_type": "Asset",
						"account_type": "Accumulated Depreciation",
					},
					"credit",
					_("Accumulated depreciation"),
				),
				_row(
					{
						"account_number": "101",
						"account_name": "Capital",
						"root_type": "Equity",
						"account_type": "Equity",
					},
					"credit",
					_("Share capital"),
				),
				_row(
					{
						"account_number": "110",
						"account_name": "Report à nouveau",
						"root_type": "Equity",
						"account_type": "Equity",
					},
					"credit",
					_("Retained earnings"),
				),
				_row(
					{
						"account_number": "401",
						"account_name": "Fournisseurs",
						"root_type": "Liability",
						"account_type": "Payable",
					},
					"credit",
					_("Trade payables"),
				),
			],
		},
	]


class GroupAccountError(frappe.ValidationError):
	"""A row spec points at a number that exists as a GROUP account on this company."""


def build_context(company_doc) -> frappe._dict:
	"""Everything the generator needs, fetched once per run."""
	accounts = {}
	groups = {}
	for account in frappe.get_all(
		"Account",
		filters={"company": company_doc.name},
		fields=["name", "account_number", "is_group", "disabled"],
	):
		number = cstr(account.account_number).strip()
		if not number:
			continue
		if account.is_group:
			groups.setdefault(number, account.name)
		elif not account.disabled:
			accounts.setdefault(number, account.name)

	journals = {}
	for journal in frappe.get_all(
		"Accounting Journal", filters={"company": company_doc.name, "disabled": 0}, fields=["name", "type"]
	):
		journals.setdefault(journal.type, journal.name)

	from erpnext.accounts.doctype.journal_entry_template.journal_entry_template import get_naming_series

	return frappe._dict(
		company=company_doc.name,
		abbr=company_doc.abbr,
		accounts=accounts,
		groups=groups,
		journals=journals,
		series=cstr(get_naming_series()).split("\n")[0],
		created_accounts=[],
	)


def resolve_or_create_account(context: frappe._dict, row_spec: dict) -> str:
	"""Return the account for a row spec, creating it when the chart does not carry it.

	Account numbers are matched as exact stripped STRINGS, not through ``cint()`` as the
	neighbouring ``regional.france.setup.default_accounts_mapping`` does: ``cint`` cannot
	distinguish "445720" from a zero-padded variant, and the six-digit VAT accounts sit right
	next to five-digit ones in the PCG.
	"""
	number = cstr(row_spec["account_number"]).strip()

	if number in context.accounts:
		return context.accounts[number]

	if number in context.groups:
		# Posting to a group is impossible, and silently creating a second leaf carrying the
		# same number would corrupt the chart. Fail so the whole template is skipped.
		raise GroupAccountError(
			_("Account {0} exists as a group account on company {1}").format(number, context.company)
		)

	parent = None
	if row_spec.get("parent_number"):
		parent = context.groups.get(cstr(row_spec["parent_number"]).strip())
	if not parent:
		parent = frappe.db.get_value(
			"Account",
			{
				"company": context.company,
				"root_type": row_spec["root_type"],
				"is_group": 1,
				"parent_account": ("in", ("", None)),
			},
		)
	if not parent:
		raise frappe.ValidationError(
			_("No parent account found for account {0} on company {1}").format(number, context.company)
		)

	account = frappe.new_doc("Account")
	account.update(
		{
			"account_name": row_spec["account_name"],
			"account_number": number,
			"parent_account": parent,
			"company": context.company,
			# Account.set_root_and_report_type() overwrites both from the parent — these two
			# only matter for the root-group fallback above.
			"root_type": row_spec["root_type"],
			"account_type": row_spec.get("account_type"),
			"tax_rate": row_spec.get("tax_rate"),
			"is_group": 0,
		}
	)
	# account_currency is left unset on purpose: validate_account_currency() fills it from the
	# company and keeps `currency_explicitly_specified` False. Setting it explicitly would push
	# this currency down onto child companies in a group instead of their own default.
	account.insert(ignore_permissions=True)

	context.accounts[number] = account.name
	context.created_accounts.append(account.name)
	return account.name


def resolve_journal(context: frappe._dict, spec: dict) -> str | None:
	"""First match in the spec's fallback chain, or None.

	The chain matters: ``create_accounting_journals(company)`` on the regional path is called
	without a bank account, so it creates MOP/SAL/PUR/AN but no Bank journal.
	"""
	for journal_type in spec.get("journal_types") or []:
		if journal_type in context.journals:
			return context.journals[journal_type]
	return None


def make_journal_entry_template(context: frappe._dict, spec: dict) -> str | None:
	"""Create one template from its spec. Returns the name, or None when it already exists."""
	title = f"{spec['title']} - {context.abbr}"
	if frappe.db.exists("Journal Entry Template", title):
		# Never overwrite: the accountant may have edited it.
		return None

	rows = []
	for row_spec in spec["rows"]:
		account = resolve_or_create_account(context, row_spec)
		row = {
			"account": account,
			"default_debit": 0,
			"default_credit": 0,
			"user_remark": row_spec.get("user_remark"),
		}
		# The amount is left at 0 on purpose — what the template carries is which SIDE each
		# account sits on. `from_template` maps these onto debit/credit_in_account_currency.
		rows.append((row_spec["side"], row))

	sides = {side for side, _row_values in rows}
	if len(rows) < 2 or sides != {"debit", "credit"}:
		raise frappe.ValidationError(
			_("Template {0} is not balanced: it needs at least one debit and one credit row").format(
				spec["key"]
			)
		)

	doc = frappe.new_doc("Journal Entry Template")
	doc.update(
		{
			"template_title": title,
			"description": spec.get("description"),
			"voucher_type": spec["voucher_type"],
			"accounting_journal": resolve_journal(context, spec),
			"naming_series": context.series,
			"company": context.company,
			"icon": spec.get("icon"),
			"color": spec.get("color"),
			"is_opening": spec.get("is_opening") or "No",
			"multi_currency": 0,
		}
	)
	for _side, row in rows:
		doc.append("accounts", row)

	doc.insert(ignore_permissions=True)
	return doc.name


def create_default_journal_entry_templates(company: str, refresh_journals: bool = False) -> dict:
	"""Seed the 20 default French Journal Entry Templates on ``company``.

	Idempotent: a template that already exists is left untouched. Returns a report rather than
	raising, so the enqueued job and the migration patch both surface what happened.
	"""
	result = {"created": [], "existing": [], "skipped": [], "created_accounts": []}

	company_doc = frappe.get_cached_doc("Company", company)
	# Both guards matter: the job runs asynchronously, and account NUMBERS only carry meaning
	# under the PCG (same guard `regional.france.setup.make_fixtures` uses).
	if company_doc.country != "France" or company_doc.chart_of_accounts != PCG:
		return result

	context = build_context(company_doc)

	for index, spec in enumerate(get_default_journal_entry_templates()):
		title = f"{spec['title']} - {context.abbr}"
		# One savepoint per template: a failure must not leave half a template — nor the
		# accounts created while resolving it — behind, and must not poison the templates
		# that follow.
		save_point = f"je_template_{index}"
		resolved_before = dict(context.accounts)
		created_before = list(context.created_accounts)
		frappe.db.savepoint(save_point)
		try:
			name = make_journal_entry_template(context, spec)
		except Exception as e:
			frappe.db.rollback(save_point=save_point)
			# The rollback also undid any account created above, so drop them from the cache:
			# a later template reusing the same number would otherwise link a dead name.
			context.accounts = resolved_before
			context.created_accounts = created_before

			if isinstance(e, frappe.DuplicateEntryError):
				# Benign race between two workers seeding the same company.
				result["existing"].append(title)
				continue

			# NOT `insert(ignore_if_duplicate=True)` + a bare log: that flag swallows any
			# UniqueValidationError raised anywhere during insert, so a genuine schema bug
			# reads as "already exists". Record the traceback and move to the next template.
			frappe.log_error(
				title=f"Journal Entry Template seeding failed: {spec['key']}",
				message=frappe.get_traceback(),
			)
			result["skipped"].append(spec["key"])
			continue
		else:
			frappe.db.release_savepoint(save_point)

		if name:
			result["created"].append(name)
		else:
			result["existing"].append(title)
			if refresh_journals:
				_refresh_journal(context, spec, title, result)

	result["created_accounts"] = context.created_accounts
	return result


def _refresh_journal(context: frappe._dict, spec: dict, title: str, result: dict) -> None:
	"""Back-fill accounting_journal on an existing template that has none.

	The setup wizard creates the Bank journal (``install_fixtures.create_bank_account``) after
	the regional setup has already run, so a template seeded on the regional path can end up
	with an empty journal even though a Bank journal exists today. Only ever fills a blank —
	never overwrites the accountant's choice, and never touches a row.
	"""
	if frappe.db.get_value("Journal Entry Template", title, "accounting_journal"):
		return
	journal = resolve_journal(context, spec)
	if journal:
		frappe.db.set_value("Journal Entry Template", title, "accounting_journal", journal)
