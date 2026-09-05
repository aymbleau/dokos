# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Cash flow categories: the business taxonomy of the treasury grid.

A category is resolved from the **chart of accounts**: every category carries
account mappings (explicit accounts or account-number prefixes), so the same
rule categorises bank actuals (through the reconciled vouchers) and forecast
items (through the documents' accounts). The bank categories of the
transactions, whoever stamped them, are only a fallback for transactions that
are not reconciled yet.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.doctype.cash_flow_category.cash_flow_category import (
	ROOT_CATEGORY,
	clear_resolver_cache,
	ensure_root,
)

FLOWS = ("Inflow", "Outflow", "Transfer")
CACHE_KEY = "cash_flow_category_mappings"

# key, label, flow, account number prefixes (French PCG), forecast source, color, group
DEFAULT_CATEGORIES = [
	# --- inflows ---
	("sales_goods", "Sales of goods", "Inflow", ["701", "702", "703", "707"], None, "#268c5c", "inflows"),
	(
		"services",
		"Services revenue",
		"Inflow",
		["704", "705", "706", "708"],
		"Receivables",
		"#43ac79",
		"inflows",
	),
	("subscriptions", "Subscriptions", "Inflow", [], "Subscriptions", "#7edaa1", "inflows"),
	("grants", "Grants and subsidies", "Inflow", ["74"], None, "#a8e6be", "inflows"),
	("vat_refunds", "VAT refunds", "Inflow", ["44583"], None, "#bdefcc", "inflows"),
	("loans_received", "Loans received", "Inflow", ["16"], None, "#14804d", "inflows"),
	(
		"contributions",
		"Shareholder contributions",
		"Inflow",
		["101", "108", "455"],
		None,
		"#075e35",
		"inflows",
	),
	("other_income", "Other income", "Inflow", ["75", "76", "77", "791"], None, "#e4faeb", "inflows"),
	# --- outflows ---
	(
		"purchases",
		"Purchases of goods",
		"Outflow",
		["601", "602", "603", "607"],
		"Payables",
		"#ce2c2c",
		"outflows",
	),
	(
		"subcontracting",
		"Subcontracting",
		"Outflow",
		["604", "605", "611", "621"],
		None,
		"#e03434",
		"outflows",
	),
	("rent", "Rent and utilities", "Outflow", ["613", "614", "6061"], None, "#b41d1d", "outflows"),
	("supplies", "Maintenance and supplies", "Outflow", ["606", "615"], None, "#f79596", "outflows"),
	("insurance", "Insurance", "Outflow", ["616"], None, "#fdc2c2", "outflows"),
	("fees", "Professional fees", "Outflow", ["622"], None, "#941616", "outflows"),
	("marketing", "Marketing", "Outflow", ["623"], None, "#ffd8d8", "outflows"),
	("travel", "Travel and expense claims", "Outflow", ["625"], "Expense Claims", "#ffe7e7", "outflows"),
	("telecom", "Telecom and postage", "Outflow", ["626"], None, "#f79596", "outflows"),
	("software", "Software and subscriptions", "Outflow", ["651", "6183"], None, "#fdc2c2", "outflows"),
	("bank_fees", "Bank fees and interest", "Outflow", ["627", "661"], None, "#4d0e0e", "outflows"),
	("salaries", "Salaries", "Outflow", ["641", "421"], "Payroll", "#ce2c2c", "outflows"),
	# @dokos: 4486 (social charges to be paid) settles with the 43x bodies
	("social", "Social contributions", "Outflow", ["645", "43", "4486"], None, "#e03434", "outflows"),
	("taxes", "Taxes", "Outflow", ["63", "444", "447", "695"], None, "#b41d1d", "outflows"),
	# @dokos: withholding tax on salaries (prélèvement à la source), paid to the DGFiP
	("pas", "Withholding tax (PAS)", "Outflow", ["4421"], None, "#a31313", "outflows"),
	("vat", "VAT", "Outflow", ["4455"], "Taxes", "#941616", "outflows"),
	("loan_repayments", "Loan repayments", "Outflow", ["16", "168"], None, "#4d0e0e", "outflows"),
	("investments", "Investments", "Outflow", ["20", "21", "23", "27"], None, "#f79596", "outflows"),
	("dividends", "Owner withdrawals and dividends", "Outflow", ["455", "457"], None, "#fdc2c2", "outflows"),
	("other_expenses", "Other expenses", "Outflow", ["65", "67"], None, "#ffd8d8", "outflows"),
	# --- transfers between the company's own accounts ---
	("transfers", "Internal transfers", "Transfer", ["51", "58"], None, "#999999", "transfers"),
]

DEFAULT_GROUPS = {
	"inflows": ("Cash Inflows", "Inflow"),
	"outflows": ("Cash Outflows", "Outflow"),
	"transfers": ("Transfers", "Transfer"),
}

# substrings of Bank Transaction Category labels (French, whatever provider or
# user created them) -> default category key
BANK_CATEGORY_KEYWORDS = [
	("virement interne", "transfers"),
	("transfert", "transfers"),
	("salaire", "salaries"),
	("urssaf", "social"),
	("cotisation", "social"),
	("loyer", "rent"),
	("assurance", "insurance"),
	("tva", "vat"),
	("impôt", "taxes"),
	("impot", "taxes"),
	("taxe", "taxes"),
	("emprunt", "loan_repayments"),
	("prêt", "loan_repayments"),
	("pret", "loan_repayments"),
	("logiciel", "software"),
	("abonnement", "software"),
	("télécom", "telecom"),
	("telecom", "telecom"),
	("téléphon", "telecom"),
	("frais bancaire", "bank_fees"),
	("banque", "bank_fees"),
	("agios", "bank_fees"),
	("marketing", "marketing"),
	("publicité", "marketing"),
	("voyage", "travel"),
	("transport", "travel"),
	("restaurant", "travel"),
	("déplacement", "travel"),
	("subvention", "grants"),
	("vente", "services"),
	("client", "services"),
	("fournisseur", "purchases"),
	("achat", "purchases"),
	("dividende", "dividends"),
]


def setup_default_categories(force: bool = False) -> list[str]:
	"""Seed the default tree with its account mappings.

	Only creates what is missing, so it is safe to call from setup wizards,
	demo generators, the settings button and migrations: an existing tree keeps
	the user's categories, mappings and renamings untouched and simply gains
	the default categories a newer version introduced (``pas``...).
	``force`` is kept for callers that want to make the intent explicit.
	Returns the names of the categories created.
	"""
	root = ensure_root()
	created = []
	groups = {}
	for key, (label, flow) in DEFAULT_GROUPS.items():
		groups[key] = _get_or_create_category(
			_(label), flow, parent=root.name, is_group=1, sort_order=len(groups), created=created
		)

	by_key = {}
	for index, (key, label, flow, prefixes, source, color, group) in enumerate(DEFAULT_CATEGORIES):
		by_key[key] = _get_or_create_category(
			_(label),
			flow,
			parent=groups[group],
			is_group=0,
			sort_order=index,
			color=color,
			forecast_source=source,
			prefixes=prefixes,
			created=created,
		)

	map_bank_transaction_categories(by_key)
	clear_resolver_cache()
	return created


def _get_or_create_category(
	name, flow, parent, is_group, sort_order, created, color=None, forecast_source=None, prefixes=None
):
	if frappe.db.exists("Cash Flow Category", name):
		return name

	doc = frappe.get_doc(
		{
			"doctype": "Cash Flow Category",
			"category_name": name,
			"flow": flow,
			"parent_cash_flow_category": parent,
			"is_group": is_group,
			"sort_order": sort_order,
			"color": color,
			"forecast_source": forecast_source,
			"account_mappings": [{"account_number_prefix": prefix} for prefix in (prefixes or [])],
		}
	)
	doc.insert(ignore_permissions=True)
	created.append(doc.name)
	return doc.name


def accounts_by_number_prefix(company: str, prefixes) -> list[frappe._dict]:
	"""@dokos: non-group accounts of ``company`` whose account number starts with
	one of ``prefixes``, longest matching prefix first on each row.

	The chart of accounts is the discovery mechanism of the ledger-driven
	providers (payroll liabilities, taxes): a company may hold several accounts
	per obligation (``421``, ``42110000``, one per employee...) and prefix
	matching is the only primitive that survives real charts.
	"""
	prefixes = [p for p in (prefixes or []) if p]
	if not prefixes:
		return []

	rows = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0},
		or_filters=[["account_number", "like", f"{prefix}%"] for prefix in prefixes],
		fields=["name", "account_number", "account_type", "root_type"],
		order_by="account_number asc",
	)
	for row in rows:
		number = (row.account_number or "").strip()
		matching = [prefix for prefix in prefixes if number.startswith(prefix)]
		row.prefix = max(matching, key=len) if matching else None
	return [row for row in rows if row.prefix]


def map_bank_transaction_categories(by_key: dict[str, str]) -> int:
	"""Map the existing Bank Transaction Categories (created by a bank feed
	provider, an import or by hand) onto the default tree by keyword, for rows
	that have no mapping yet. Returns the count."""
	if not frappe.db.exists("DocType", "Bank Transaction Category"):
		return 0

	mapped = 0
	rows = frappe.get_all(
		"Bank Transaction Category",
		filters={"is_group": 0, "mapped_cash_flow_category": ("is", "not set")},
		fields=["name", "category"],
	)
	for row in rows:
		label = (row.category or "").lower()
		for keyword, key in BANK_CATEGORY_KEYWORDS:
			if keyword in label and by_key.get(key):
				frappe.db.set_value(
					"Bank Transaction Category",
					row.name,
					"mapped_cash_flow_category",
					by_key[key],
					update_modified=False,
				)
				mapped += 1
				break
	return mapped


# ---------------------------------------------------------------------------
# resolution
# ---------------------------------------------------------------------------


def _load_mappings() -> list[dict]:
	mapping = frappe.qb.DocType("Cash Flow Account Mapping")
	category = frappe.qb.DocType("Cash Flow Category")
	return (
		frappe.qb.from_(mapping)
		.join(category)
		.on(mapping.parent == category.name)
		.select(
			category.name.as_("category"),
			category.flow,
			mapping.account_number_prefix.as_("prefix"),
			mapping.account,
			mapping.chart_of_accounts,
		)
		.where((category.disabled == 0) & (category.is_group == 0))
		.run(as_dict=True)
	)


def get_mappings() -> list[dict]:
	return frappe.cache.get_value(CACHE_KEY, _load_mappings)


class CategoryResolver:
	"""Account -> Cash Flow Category, with the flow of the movement as a tie-breaker.

	Rules: an explicit account mapping wins over prefixes; among prefixes the
	longest match wins; among equal candidates the one whose category flow
	matches the movement wins (so ``16`` resolves to *Loans received* for a
	deposit and to *Loan repayments* for a withdrawal).
	"""

	def __init__(self):
		self.mappings = get_mappings()
		self._accounts = {}

	def _account_info(self, account):
		if account not in self._accounts:
			info = (
				frappe.get_cached_value("Account", account, ["account_number", "company"], as_dict=True)
				or frappe._dict()
			)
			info.chart = (
				frappe.get_cached_value("Company", info.company, "chart_of_accounts")
				if info.company
				else None
			)
			self._accounts[account] = info
		return self._accounts[account]

	def resolve(self, account: str | None, flow: str | None = None) -> str | None:
		if not account or not self.mappings:
			return None

		explicit = [m for m in self.mappings if m.account and m.account == account]
		if explicit:
			return self._pick(explicit, flow)

		info = self._account_info(account)
		number = (info.account_number or "").strip()
		if not number:
			return None

		candidates = [
			m
			for m in self.mappings
			if m.prefix
			and number.startswith(m.prefix)
			and (not m.chart_of_accounts or m.chart_of_accounts == info.chart)
		]
		if not candidates:
			return None

		longest = max(len(m.prefix) for m in candidates)
		return self._pick([m for m in candidates if len(m.prefix) == longest], flow)

	@staticmethod
	def _pick(candidates, flow):
		if flow:
			for candidate in candidates:
				if candidate.flow == flow:
					return candidate.category
		return candidates[0].category

	def resolve_source(self, source: str, flow: str | None = None) -> str | None:
		"""Category declared as the landing place of a forecast source."""
		filters = {"forecast_source": source, "disabled": 0, "is_group": 0}
		if flow:
			filters["flow"] = flow
		names = frappe.get_all(
			"Cash Flow Category", filters=filters, order_by="sort_order asc, name asc", pluck="name", limit=1
		)
		return names[0] if names else None


def get_category_tree(include_disabled: bool = False) -> list[dict]:
	"""Flat, depth-first list of the categories under the root, for the grid."""
	filters = {"name": ("!=", ROOT_CATEGORY)}
	if not include_disabled:
		filters["disabled"] = 0
	rows = frappe.get_all(
		"Cash Flow Category",
		filters=filters,
		fields=[
			"name",
			"parent_cash_flow_category as parent",
			"flow",
			"is_group",
			"color",
			"sort_order",
			"lft",
			"rgt",
			"forecast_source",
		],
		order_by="lft asc",
	)
	# depth from the root, computed from the nested set intervals
	stack = []
	for row in rows:
		while stack and not (stack[-1].lft < row.lft < stack[-1].rgt):
			stack.pop()
		row.indent = len(stack)
		if row.is_group:
			stack.append(row)
	return rows


def get_flow_of(category: str | None) -> str | None:
	if not category:
		return None
	return frappe.get_cached_value("Cash Flow Category", category, "flow")


def signed(amount: float, flow: str | None) -> float:
	"""Sign an absolute amount by the section it belongs to (outflows are negative)."""
	return -abs(flt(amount)) if flow == "Outflow" else abs(flt(amount))
