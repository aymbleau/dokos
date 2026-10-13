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

# @dokos: no-op that marks a label for extraction (babel keyword); frappe has no N_ on this branch
from erpnext.setup.utils import identity as N_

FLOWS = ("Inflow", "Outflow", "Transfer")
CACHE_KEY = "cash_flow_category_mappings"

# @dokos: "Taxes" is a group nested under the outflows, not a leaf (see
# ``_ensure_taxes_group`` for how an existing flat "Taxes" is upgraded)
TAXES_GROUP_KEY = "taxes"
TAXES_GROUP_LABEL = N_("Taxes")
TAXES_GROUP_COLOR = "#b41d1d"
# prefixes the flat "Taxes" leaf carried before the split; the children own them now
LEGACY_TAXES_PREFIXES = ("63", "444", "447", "695")

# key, label, flow, account number prefixes (French PCG), forecast source, color, group
DEFAULT_CATEGORIES = [
	# --- inflows ---
	("sales_goods", N_("Sales of goods"), "Inflow", ["701", "702", "703", "707"], None, "#268c5c", "inflows"),
	(
		"services",
		N_("Services revenue"),
		"Inflow",
		["704", "705", "706", "708"],
		"Receivables",
		"#43ac79",
		"inflows",
	),
	("subscriptions", N_("Subscriptions"), "Inflow", [], "Subscriptions", "#7edaa1", "inflows"),
	("grants", N_("Grants and subsidies"), "Inflow", ["74"], None, "#a8e6be", "inflows"),
	# @dokos: 4191 "clients · avances et acomptes reçus". A down payment received
	# on an order is cash in, and it has nothing to do with the revenue accounts:
	# without this prefix every acompte landed in "Uncategorised".
	("customer_advances", N_("Customer advances"), "Inflow", ["419"], None, "#8fd9ab", "inflows"),
	("vat_refunds", N_("VAT refunds"), "Inflow", ["44583"], None, "#bdefcc", "inflows"),
	("loans_received", N_("Loans received"), "Inflow", ["16"], None, "#14804d", "inflows"),
	(
		"contributions",
		N_("Shareholder contributions"),
		"Inflow",
		["101", "108", "455"],
		None,
		"#075e35",
		"inflows",
	),
	("other_income", N_("Other income"), "Inflow", ["75", "76", "77", "791"], None, "#e4faeb", "inflows"),
	# --- outflows ---
	(
		"purchases",
		N_("Purchases of goods"),
		"Outflow",
		["601", "602", "603", "607"],
		"Payables",
		"#ce2c2c",
		"outflows",
	),
	(
		"subcontracting",
		N_("Subcontracting"),
		"Outflow",
		["604", "605", "611", "621"],
		None,
		"#e03434",
		"outflows",
	),
	# @dokos: 4091 "fournisseurs · avances et acomptes versés", the mirror of 4191
	("supplier_advances", N_("Supplier advances"), "Outflow", ["409"], None, "#e35a5a", "outflows"),
	("rent", N_("Rent and utilities"), "Outflow", ["613", "614", "6061"], None, "#b41d1d", "outflows"),
	("supplies", N_("Maintenance and supplies"), "Outflow", ["606", "615"], None, "#f79596", "outflows"),
	("insurance", N_("Insurance"), "Outflow", ["616"], None, "#fdc2c2", "outflows"),
	("fees", N_("Professional fees"), "Outflow", ["622"], None, "#941616", "outflows"),
	("marketing", N_("Marketing"), "Outflow", ["623"], None, "#ffd8d8", "outflows"),
	("travel", N_("Travel and expense claims"), "Outflow", ["625"], "Expense Claims", "#ffe7e7", "outflows"),
	("telecom", N_("Telecom and postage"), "Outflow", ["626"], None, "#f79596", "outflows"),
	("software", N_("Software and subscriptions"), "Outflow", ["651", "6183"], None, "#fdc2c2", "outflows"),
	("bank_fees", N_("Bank fees and interest"), "Outflow", ["627", "661"], None, "#4d0e0e", "outflows"),
	("salaries", N_("Salaries"), "Outflow", ["641", "421"], "Payroll", "#ce2c2c", "outflows"),
	# @dokos: 4486 (social charges to be paid) settles with the 43x bodies
	("social", N_("Social contributions"), "Outflow", ["645", "43", "4486"], None, "#e03434", "outflows"),
	# @dokos: taxes are a group of their own, because the amounts, the calendars
	# and the people who decide them have nothing in common: corporate income
	# tax follows the result, local taxes the premises, the PAS the payroll.
	(
		"corporate_tax",
		N_("Corporate income tax"),
		"Outflow",
		["444", "695"],
		None,
		"#b41d1d",
		TAXES_GROUP_KEY,
	),
	("local_taxes", N_("Local taxes"), "Outflow", ["447", "635"], None, "#c33131", TAXES_GROUP_KEY),
	# @dokos: withholding tax on salaries (prélèvement à la source), paid to the DGFiP
	("pas", N_("Withholding tax (PAS)"), "Outflow", ["4421"], None, "#a31313", TAXES_GROUP_KEY),
	("other_taxes", N_("Other taxes"), "Outflow", ["63", "637"], "Other Taxes", "#d45252", TAXES_GROUP_KEY),
	# @dokos: the source was called "Taxes" while TaxesPayable was the only tax
	# provider; VATPayable owns it now (legacy rows are read through
	# ``LEGACY_SOURCE_ALIASES`` and rewritten by a patch)
	# @dokos: 4455 is what is due to the DGFiP, 4457 / 4456 the VAT collected and
	# deducted on the invoices themselves · the tax share of a receipt or of a
	# supplier payment belongs on the VAT row, not in the revenue or expense ones
	("vat", N_("VAT"), "Outflow", ["4455", "4456", "4457"], "VAT", "#941616", "outflows"),
	("loan_repayments", N_("Loan repayments"), "Outflow", ["16", "168"], None, "#4d0e0e", "outflows"),
	("investments", N_("Investments"), "Outflow", ["20", "21", "23", "27"], None, "#f79596", "outflows"),
	(
		"dividends",
		N_("Owner withdrawals and dividends"),
		"Outflow",
		["455", "457"],
		None,
		"#fdc2c2",
		"outflows",
	),
	("other_expenses", N_("Other expenses"), "Outflow", ["65", "67"], None, "#ffd8d8", "outflows"),
	# --- transfers between the company's own accounts ---
	("transfers", N_("Internal transfers"), "Transfer", ["51", "58"], None, "#999999", "transfers"),
]

DEFAULT_GROUPS = {
	"inflows": (N_("Cash Inflows"), "Inflow"),
	"outflows": (N_("Cash Outflows"), "Outflow"),
	"transfers": (N_("Transfers"), "Transfer"),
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
	("impôt sur les sociétés", "corporate_tax"),
	("cfe", "local_taxes"),
	("foncier", "local_taxes"),
	("foncière", "local_taxes"),
	("impôt", "other_taxes"),
	("impot", "other_taxes"),
	("taxe", "other_taxes"),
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

	@dokos: the flat "Taxes" leaf became the group of the tax children
	(corporate income tax, local taxes, PAS, other taxes). The upgrade is done
	in place and is deliberately the least destructive option available:

	* the category keeps its name, so every document, allocation and scenario
	  that points at "Taxes" keeps pointing at a live category (the grid sums a
	  group's own movements together with its children's);
	* the mappings the user added to it move to "Other taxes", because the
	  resolver ignores the mappings of a group; the default prefixes are simply
	  dropped, since the children now carry them;
	* "Withholding tax (PAS)" is moved under the group only while it still
	  hangs where the defaults put it.
	"""
	root = ensure_root()
	created = []
	groups = {}
	for key, (label, flow) in DEFAULT_GROUPS.items():
		groups[key] = _get_or_create_category(
			_(label), flow, parent=root.name, is_group=1, sort_order=len(groups), created=created
		)

	groups[TAXES_GROUP_KEY], legacy_mappings = _ensure_taxes_group(groups["outflows"], created)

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

	_move_legacy_taxes_mappings(legacy_mappings, by_key.get("other_taxes"))
	map_bank_transaction_categories(by_key)
	clear_resolver_cache()
	return created


def _ensure_taxes_group(parent, created) -> tuple[str, list[dict]]:
	"""@dokos: the "Taxes" group, upgrading an existing flat leaf in place.

	Returns the group name and the account mappings the leaf carried that the
	default children do not cover, for the caller to move to "Other taxes".
	"""
	name = _(TAXES_GROUP_LABEL)
	if not frappe.db.exists("Cash Flow Category", name):
		return (
			_get_or_create_category(
				name,
				"Outflow",
				parent=parent,
				is_group=1,
				sort_order=len(DEFAULT_GROUPS),
				color=TAXES_GROUP_COLOR,
				created=created,
			),
			[],
		)

	doc = frappe.get_doc("Cash Flow Category", name)
	if doc.is_group:
		return doc.name, []

	leftovers = [
		row.as_dict()
		for row in doc.account_mappings
		if row.account or (row.account_number_prefix or "").strip() not in LEGACY_TAXES_PREFIXES
	]
	doc.is_group = 1
	doc.account_mappings = []
	doc.save(ignore_permissions=True)
	return doc.name, leftovers


def _move_legacy_taxes_mappings(mappings: list[dict], target: str | None):
	"""Re-attach the mappings of the former "Taxes" leaf to "Other taxes"."""
	if not mappings or not target:
		return

	doc = frappe.get_doc("Cash Flow Category", target)
	existing = {
		((row.account_number_prefix or "").strip(), row.account or "", row.chart_of_accounts or "")
		for row in doc.account_mappings
	}
	added = False
	for row in mappings:
		key = (
			(row.get("account_number_prefix") or "").strip(),
			row.get("account") or "",
			row.get("chart_of_accounts") or "",
		)
		if key in existing:
			continue
		doc.append(
			"account_mappings",
			{
				"account_number_prefix": row.get("account_number_prefix"),
				"account": row.get("account"),
				"chart_of_accounts": row.get("chart_of_accounts"),
			},
		)
		existing.add(key)
		added = True

	if added:
		doc.save(ignore_permissions=True)


def _reparent_default_category(name: str, parent: str | None):
	"""@dokos: move a default category a newer version nests deeper.

	Only categories still hanging where the defaults put them are moved: one
	the user filed elsewhere keeps its place.
	"""
	if not parent:
		return
	current = frappe.db.get_value("Cash Flow Category", name, "parent_cash_flow_category")
	if current == parent or current not in {_(label) for label, _flow in DEFAULT_GROUPS.values()}:
		return

	doc = frappe.get_doc("Cash Flow Category", name)
	doc.parent_cash_flow_category = parent
	doc.save(ignore_permissions=True)


def _refresh_forecast_source(name: str, forecast_source: str | None):
	"""@dokos: keep the source of a default category in step with the code.

	``forecast_source`` is a system field (which provider fills the row), not a
	user mapping: when a provider is renamed · "Taxes" became "VAT" · the
	existing trees have to follow, or the category silently stops receiving its
	items. Only an empty value or the legacy name of *this* source is rewritten,
	so a category the user pointed at another provider keeps its choice.
	"""
	from erpnext.accounts.cash_flow_forecast.providers.base import legacy_source_names

	if not forecast_source:
		return

	current = frappe.db.get_value("Cash Flow Category", name, "forecast_source")
	if current == forecast_source or current not in [None, "", *legacy_source_names(forecast_source)]:
		return

	frappe.db.set_value("Cash Flow Category", name, "forecast_source", forecast_source)


def _get_or_create_category(
	name, flow, parent, is_group, sort_order, created, color=None, forecast_source=None, prefixes=None
):
	if frappe.db.exists("Cash Flow Category", name):
		_reparent_default_category(name, parent)
		_refresh_forecast_source(name, forecast_source)  # @dokos
		_add_missing_default_prefixes(name, prefixes)  # @dokos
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


def _add_missing_default_prefixes(name, prefixes):
	"""@dokos: append the default account prefixes a shipped category is missing.

	Defaults grow over releases (4456/4457 on VAT, 4486 on social contributions);
	an installed tree only ever gains rows here, nothing the user mapped or removed
	on purpose is touched and an explicit account mapping is left alone.
	"""
	wanted = [p for p in (prefixes or []) if p]
	if not wanted:
		return

	existing = set(
		frappe.get_all(
			"Cash Flow Account Mapping",
			filters={"parent": name, "parenttype": "Cash Flow Category"},
			pluck="account_number_prefix",
		)
	)
	missing = [p for p in wanted if p not in existing]
	if not missing:
		return

	doc = frappe.get_doc("Cash Flow Category", name)
	for prefix in missing:
		doc.append("account_mappings", {"account_number_prefix": prefix})
	doc.save(ignore_permissions=True)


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
		from erpnext.accounts.cash_flow_forecast.providers.base import legacy_source_names

		# @dokos: a tree seeded before a provider was renamed still carries the
		# old source name until the patch (or setup_default_categories) runs
		filters = {"forecast_source": ("in", legacy_source_names(source)), "disabled": 0, "is_group": 0}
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
