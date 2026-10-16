# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the French VAT account map.

Everything that needs to know *which* accounts carry the VAT of a company — the VAT
declaration, the cash flow forecast provider, the suspense-account pairing — goes through
this module instead of guessing from ``Account.tax_type``. Real sites carry
``tax_type = "VAT"`` on hundreds of accounts across classes 1 to 7 (see the corrective
patch ``dokos/v5_0/fix_vat_tax_type_scope``), so ``tax_type`` is not a usable selector.

The source of truth is the explicit, user-confirmable ``France Tax Settings.vat_accounts``
table (child DocType ``France VAT Account``). When it is empty — an existing site, or a company
created before this feature — the map is discovered from the ``Account.account_number``
prefixes of the Plan Comptable Général.

Ordering rule (important): an account belongs to the role whose matching prefix is the
**most specific** one, i.e. the longest. The suspense prefixes (``44574``, ``44564``) and
the autoliquidation prefixes (``445662``, ``445663``, ``445718``) are therefore always
preferred over the generic control prefixes (``4457``, ``4456``) they start with — that is
what keeps ``445742`` out of the collected control set and ``445662`` out of the deductible
control set. Ties between two roles are broken by the declaration order of ``ROLE_PREFIXES``.
"""

from datetime import date

import frappe
from frappe import _
from frappe.query_builder import Criterion
from frappe.utils import getdate

ROLE_COLLECTED_CONTROL = "Collected control"
ROLE_DEDUCTIBLE_CONTROL = "Deductible control"
ROLE_COLLECTED_SUSPENSE = "Collected suspense"
ROLE_DEDUCTIBLE_SUSPENSE = "Deductible suspense"
ROLE_PAYABLE = "Payable"
ROLE_CREDIT = "Credit"
ROLE_INSTALMENT = "Instalment"
ROLE_REFUND = "Refund"
ROLE_AUTOLIQUIDATION = "Autoliquidation"

#: Every role, in the order of the ``France VAT Account.role`` Select options.
VAT_ACCOUNT_ROLES = (
	ROLE_COLLECTED_CONTROL,
	ROLE_DEDUCTIBLE_CONTROL,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_DEDUCTIBLE_SUSPENSE,
	ROLE_PAYABLE,
	ROLE_CREDIT,
	ROLE_INSTALMENT,
	ROLE_REFUND,
	ROLE_AUTOLIQUIDATION,
)

#: ``account_number`` prefixes per role. Longest match wins (see the module docstring).
ROLE_PREFIXES: dict[str, tuple[str, ...]] = {
	ROLE_COLLECTED_CONTROL: ("44571", "44570", "4457"),
	ROLE_DEDUCTIBLE_CONTROL: ("44566", "44562", "44563", "44561", "4456"),
	ROLE_COLLECTED_SUSPENSE: ("44574",),
	ROLE_DEDUCTIBLE_SUSPENSE: ("44564",),
	ROLE_PAYABLE: ("44551", "4455"),
	ROLE_CREDIT: ("44567",),
	ROLE_INSTALMENT: ("44581", "44582"),
	ROLE_REFUND: ("44583",),
	ROLE_AUTOLIQUIDATION: ("4452", "445662", "445718", "445663", "44566200", "44571800"),
}

#: The two "the VAT is not exigible yet" roles.
SUSPENSE_ROLES = (ROLE_COLLECTED_SUSPENSE, ROLE_DEDUCTIBLE_SUSPENSE)

#: The two "the VAT is exigible" roles the declaration mines.
CONTROL_ROLES = (ROLE_COLLECTED_CONTROL, ROLE_DEDUCTIBLE_CONTROL)

EXIGIBILITY_ON_DEBITS = "Débits"
EXIGIBILITY_ON_PAYMENTS = "Encaissements"
EXIGIBILITY_MIXED = "Mixte"

REGIME_FRANCHISE = "Franchise en base"
REGIME_SIMPLIFIED = "Réel simplifié"
REGIME_NORMAL = "Réel normal"

#: Every regime, in the order of the ``France Tax Settings.vat_regime`` Select options.
VAT_REGIMES = (REGIME_FRANCHISE, REGIME_SIMPLIFIED, REGIME_NORMAL)

#: Last day of the simplified VAT regime (loi n° 2025-127 du 14 février 2025, art. 38). From
#: 1 January 2027 its companies file a CA3, quarterly below the threshold of the CGI, art. 287,
#: monthly above it. The CA12 of 2026 is the last one, filed in 2027.
SIMPLIFIED_REGIME_END = date(2026, 12, 31)


def is_after_simplified_regime(day) -> bool:
	"""``day`` falls after the end of the simplified VAT regime: no CA12 declares it."""
	return bool(day) and getdate(day) > SIMPLIFIED_REGIME_END


REFUND_POLICY_CARRY_FORWARD = "Carry forward"
REFUND_POLICY_REQUEST = "Request refund"

#: Defaults of the ``France Tax Settings`` VAT block, shared with ``DEFAULTS`` there.
DEFAULT_PERIODICITY = "Monthly"
DEFAULT_DUE_DAY = 24
DEFAULT_REFUND_THRESHOLD = 760


def _empty_map() -> dict[str, list[str]]:
	return {role: [] for role in VAT_ACCOUNT_ROLES}


def resolve_role(account_number: str | None) -> str | None:
	"""Return the role of an account number, or ``None`` when it carries no VAT role.

	The most specific (longest) matching prefix wins, so ``445742`` resolves to
	``Collected suspense`` rather than ``Collected control`` and ``445662`` to
	``Autoliquidation`` rather than ``Deductible control``.
	"""
	number = (account_number or "").strip()
	if not number:
		return None

	best_role = None
	best_length = 0
	for role in VAT_ACCOUNT_ROLES:
		for prefix in ROLE_PREFIXES[role]:
			if number.startswith(prefix) and len(prefix) > best_length:
				best_role, best_length = role, len(prefix)

	return best_role


def discover_vat_accounts(company: str) -> dict[str, list[str]]:
	"""Compute the role -> account names map from the chart of accounts.

	Only the ``account_number`` is looked at — never ``tax_type``, which is unreliable on
	real sites. Group and disabled accounts are skipped.
	"""
	accounts = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0, "disabled": 0},
		fields=["name", "account_number"],
		order_by="account_number asc, name asc",
	)

	discovered = _empty_map()
	for account in accounts:
		if role := resolve_role(account.account_number):
			discovered[role].append(account.name)

	return discovered


def get_vat_accounts(company: str) -> dict[str, list[str]]:
	"""Return the role -> account names map of a company.

	Reads the explicit ``France Tax Settings.vat_accounts`` table; falls back to
	:func:`discover_vat_accounts` when that table is empty.
	"""
	rows = frappe.get_all(
		"France VAT Account",
		filters={
			"parent": company,
			"parenttype": "France Tax Settings",
			"parentfield": "vat_accounts",
		},
		fields=["role", "account"],
		order_by="idx asc",
	)
	if not rows:
		return discover_vat_accounts(company)

	accounts = _empty_map()
	for row in rows:
		if row.account and row.role in accounts and row.account not in accounts[row.role]:
			accounts[row.role].append(row.account)

	return accounts


def get_control_and_suspense(company: str) -> tuple[list[str], list[str], list[str], list[str]]:
	"""Convenience accessor: ``(collected_control, deductible_control, collected_suspense,
	deductible_suspense)`` account name lists."""
	accounts = get_vat_accounts(company)
	return (
		accounts[ROLE_COLLECTED_CONTROL],
		accounts[ROLE_DEDUCTIBLE_CONTROL],
		accounts[ROLE_COLLECTED_SUSPENSE],
		accounts[ROLE_DEDUCTIBLE_SUSPENSE],
	)


def get_exigibility(accounts: dict[str, list[str]]) -> str:
	"""Débits unless the company keeps suspense accounts, in which case Encaissements."""
	if accounts.get(ROLE_COLLECTED_SUSPENSE) or accounts.get(ROLE_DEDUCTIBLE_SUSPENSE):
		return EXIGIBILITY_ON_PAYMENTS
	return EXIGIBILITY_ON_DEBITS


def setup_vat_settings(company: str, overwrite: bool = False) -> dict[str, list[str]]:
	"""Prefill ``France Tax Settings.vat_accounts`` from the chart and default the exigibility.

	Called by the France regional setup next to ``setup_suspense_accounts()`` and by the
	"Set up VAT accounts" button on the France Tax Settings form. Existing rows are left
	alone unless ``overwrite`` is set — the mapping is meant to be confirmed by the
	accountant. The settings document is created when it does not exist yet.

	Returns the resulting role -> account names map.
	"""
	if (frappe.get_cached_value("Company", company, "country") or "") != "France":
		return _empty_map()

	# imported here, not at module level: france_tax_settings imports this module for its
	# defaults, so a module-level import would be a cycle
	from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create

	doc = get_or_create(company)

	existing = doc.get("vat_accounts") or []
	changed = False
	if existing and not overwrite:
		accounts = get_vat_accounts(company)
	else:
		accounts = discover_vat_accounts(company)
		doc.set("vat_accounts", [])
		for role in VAT_ACCOUNT_ROLES:
			for account in accounts[role]:
				doc.append("vat_accounts", {"role": role, "account": account})
		changed = True

	exigibility = get_exigibility(accounts)
	if doc.vat_exigibility != exigibility:
		doc.vat_exigibility = exigibility
		changed = True

	if changed:
		doc.save(ignore_permissions=True)

	return accounts


@frappe.whitelist()
def setup_vat_accounts(company: str) -> dict[str, list[str]]:
	"""France Tax Settings form button: (re)discover the VAT account roles from the chart."""
	frappe.only_for("Accounts Manager")
	# the settings document may not exist yet: check the doctype, not a document
	frappe.has_permission("France Tax Settings", "write", throw=True)
	frappe.has_permission("Company", "write", doc=company, throw=True)

	accounts = setup_vat_settings(company, overwrite=True)
	frappe.msgprint(
		_(
			"{0} VAT accounts have been mapped. Please review them before submitting a VAT declaration."
		).format(sum(len(names) for names in accounts.values())),
		indicator="green",
		alert=True,
	)
	return accounts


def clearing_voucher_subqueries(company: str, roles: dict | None = None) -> list:
	"""Subqueries of the vouchers that *settle* VAT rather than generate it.

	Three signatures, all excluded from the exigible movements of a period:

	* a voucher touching a payable / credit / instalment account (the "VAT
	  return" entry 4457 D / 4456 C / 44551 C and its payment);
	* a Journal Entry that debits a collected control account **and** credits
	  a deductible control account in the same voucher (the same return booked
	  straight against the bank, as accountants did before 44551 was used);
	* a Journal Entry booked only on VAT accounts and rounding accounts (658 / 758) that
	  touches the general account 445 or a rounding account: the balances of the VAT accounts
	  cleared by hand, or their cents written off. A Journal Entry that only moves VAT from one
	  VAT account to another is a reclassification, and stays activity.

	Credit notes debit a collected account too, but through a Sales Invoice,
	so they keep reducing the period.
	"""
	roles = roles or get_vat_accounts(company)
	subqueries = []
	gle = frappe.qb.DocType("GL Entry")

	clearing_accounts = [
		account
		for role in (ROLE_PAYABLE, ROLE_CREDIT, ROLE_INSTALMENT)
		for account in (roles.get(role) or [])
	]
	if clearing_accounts:
		other = frappe.qb.DocType("GL Entry").as_("vat_clearing")
		subqueries.append(
			frappe.qb.from_(other)
			.select(other.voucher_no)
			.where(
				(other.company == company)
				& (other.is_cancelled == 0)
				& (other.account.isin(clearing_accounts))
			)
		)

	collected = roles.get(ROLE_COLLECTED_CONTROL) or []
	deductible = roles.get(ROLE_DEDUCTIBLE_CONTROL) or []
	if collected and deductible:
		debit_side = frappe.qb.DocType("GL Entry").as_("vat_return_debit")
		credit_side = frappe.qb.DocType("GL Entry").as_("vat_return_credit")
		credits = (
			frappe.qb.from_(credit_side)
			.select(credit_side.voucher_no)
			.where(
				(credit_side.company == company)
				& (credit_side.is_cancelled == 0)
				& (credit_side.voucher_type == "Journal Entry")
				& (credit_side.account.isin(deductible))
				& (credit_side.credit > 0)
			)
		)
		subqueries.append(
			frappe.qb.from_(debit_side)
			.select(debit_side.voucher_no)
			.where(
				(debit_side.company == company)
				& (debit_side.is_cancelled == 0)
				& (debit_side.voucher_type == "Journal Entry")
				& (debit_side.account.isin(collected))
				& (debit_side.debit > 0)
				& (debit_side.voucher_no.isin(credits))
			)
		)
	if settling := get_settling_accounts(company):
		vat_or_rounding = [*get_accounts_by_number(company, (VAT_ACCOUNT_PREFIX,)), *settling]
		settling_side = frappe.qb.DocType("GL Entry").as_("vat_settling")
		outside = frappe.qb.DocType("GL Entry").as_("vat_outside")
		not_only_vat = (
			frappe.qb.from_(outside)
			.select(outside.voucher_no)
			.where(
				(outside.company == company)
				& (outside.is_cancelled == 0)
				& (outside.voucher_type == "Journal Entry")
				& (outside.account.notin(vat_or_rounding))
			)
		)
		subqueries.append(
			frappe.qb.from_(settling_side)
			.select(settling_side.voucher_no)
			.where(
				(settling_side.company == company)
				& (settling_side.is_cancelled == 0)
				& (settling_side.voucher_type == "Journal Entry")
				& (settling_side.account.isin(settling))
				& (settling_side.voucher_no.notin(not_only_vat))
			)
		)
	del gle
	return subqueries


#: Every VAT account of the PCG starts with 445.
VAT_ACCOUNT_PREFIX = "445"

#: The rounding accounts of the PCG: cents of VAT go to 658 or 758.
ROUNDING_ACCOUNT_PREFIXES = ("658", "758")


def get_accounts_by_number(company: str, prefixes: tuple[str, ...]) -> list[str]:
	"""The ledger accounts of ``company`` whose number starts with one of ``prefixes``."""
	account = frappe.qb.DocType("Account")
	return (
		frappe.qb.from_(account)
		.select(account.name)
		.where(account.company == company)
		.where(account.is_group == 0)
		.where(Criterion.any([account.account_number.like(f"{prefix}%") for prefix in prefixes]))
	).run(pluck=True)


def get_settling_accounts(company: str) -> list[str]:
	"""The general VAT account 445 (``445``, ``4450``, ``445000``…) and the rounding accounts.

	A VAT account cleared by hand is cleared against one of them.
	"""
	general = [
		name
		for name, number in frappe.get_all(
			"Account",
			filters={"company": company, "is_group": 0, "account_number": ("like", f"{VAT_ACCOUNT_PREFIX}%")},
			fields=["name", "account_number"],
			as_list=True,
		)
		if not (number or "").strip()[len(VAT_ACCOUNT_PREFIX) :].strip("0")
	]
	rounding = get_accounts_by_number(company, ROUNDING_ACCOUNT_PREFIXES)
	if round_off := frappe.get_cached_value("Company", company, "round_off_account"):
		rounding.append(round_off)
	return list(dict.fromkeys(general + rounding))
