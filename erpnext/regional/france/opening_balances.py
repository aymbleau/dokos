# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Écritures d'à-nouveau — the opening position of a fiscal year.

BOI-CF-IOR-60-40-20 §100 requires the FEC to open with the carry-forward of the previous
exercice's balance-sheet positions. ERPNext has no such concept: its ledger is continuous,
the Period Closing Voucher zeroes profit-and-loss accounts only, and a balance sheet is
always derived by summing history rather than by re-opening it.

The block is therefore **computed, never stored**. Posting real à-nouveau GL entries — as
this fork did until v5 — adds a second copy of every balance-sheet balance on top of the
movements that produced it; that is masked in the Trial Balance and the financial
statements, which exclude ``voucher_type = 'Period Closing Voucher'``, but doubles the
opening balances in the General Ledger report, which does not. A stored snapshot avoids the
doubling but reintroduces the same failure in a subtler form: a second source of truth that
drifts from the ledger. Deriving it on demand cannot drift.

The derivation is the whole ledger up to the day before the year starts, netted per account
and per third party:

* Period Closing Voucher entries are **included**. Because the closing voucher reverses each
  P&L account onto ``closing_account_head`` / ``closing_account_head_loss``, including them
  makes classes 6 and 7 net to zero on their own and leaves the result on 120/129.
* Whatever P&L residual survives — an unclosed exercice, a quarterly closing that left a
  tail, an ``is_opening='Yes'`` posting the closing voucher never reverses — is folded onto
  the result account exactly as the closing voucher would have. When the year was properly
  closed that residual is 0.00 and the fold is a no-op, so there is one code path rather
  than a "closed" and an "unclosed" one.
* The block is then balanced by the double-entry invariant. It is asserted all the same:
  ``make_reverse_gl_entries`` can post a contre-passation at its own date, and a
  contrived ledger could split a balanced voucher across the cutoff.

Deriving the block is not the same as exporting it. It is always computed — the accountant
must be able to see what a closing would carry forward — but it only reaches the FEC once
the previous exercice actually has a Period Closing Voucher; see
:func:`opening_block_is_emitted`.

Because the block is synthetic it carries conventional values — journal code, ``EcritureNum``
and ``PieceRef`` of ``AN-<exercice>``, ``PieceDate`` on the first day of the year. Those are
sanctioned by BOI-CF-IOR-60-40-20 §110, §180 and §190 **on condition that the conventions are
stated in the descriptif** handed to the vérificateur; see
:mod:`erpnext.regional.france.fec_descriptif`, which documents them.
"""

import datetime
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import flt, getdate

#: Anything below this is a rounding artefact, not an imbalance.
BALANCE_TOLERANCE = 0.01

#: Account numbers the Plan Comptable Général reserves for the result of the exercice.
#: Only a last-resort fallback — see :func:`resolve_result_accounts`.
PCG_PROFIT_ACCOUNT_NUMBER = "120"
PCG_LOSS_ACCOUNT_NUMBER = "129"


@dataclass(frozen=True)
class OpeningLine:
	"""One line of the à-nouveau block: an account, optionally a third party, and its net."""

	account: str
	account_number: str
	account_name: str
	account_currency: str
	party_type: str | None
	party: str | None
	party_name: str | None
	debit: float
	credit: float
	debit_in_account_currency: float
	credit_in_account_currency: float

	@property
	def net(self) -> float:
		return flt(self.debit) - flt(self.credit)


@dataclass(frozen=True)
class OpeningBlock:
	"""The à-nouveau block of one fiscal year, and where its figures came from."""

	company: str
	fiscal_year: str
	opening_date: datetime.date
	lines: list[OpeningLine] = field(default_factory=list)
	result_account: str | None = None
	result_amount: float = 0.0
	previous_closing_voucher: str | None = None
	source: str = "empty"
	anomalies: list[dict] = field(default_factory=list)

	@property
	def total_debit(self) -> float:
		return flt(sum(line.debit for line in self.lines), 2)

	@property
	def total_credit(self) -> float:
		return flt(sum(line.credit for line in self.lines), 2)

	def is_balanced(self, tolerance: float = BALANCE_TOLERANCE) -> bool:
		return abs(self.total_debit - self.total_credit) <= tolerance

	def as_account_map(self) -> dict[str, float]:
		"""Net position per account, third-party detail collapsed.

		The shape consumers that do not carry auxiliary accounts expect — the MyUnisoft
		opening entry in particular.
		"""
		balances: dict[str, float] = {}
		for line in self.lines:
			balances[line.account] = balances.get(line.account, 0.0) + line.net
		return balances


def get_opening_block(company: str, fiscal_year: str, *, by_party: bool = True) -> OpeningBlock:
	"""Build the à-nouveau block opening ``fiscal_year`` for ``company``.

	Args:
	        company: Company whose ledger is read.
	        fiscal_year: Fiscal Year the block opens. Only its start date is used, so a block
	                can be produced for a year that has not started.
	        by_party: Split lines of party accounts per third party, which is what the FEC needs
	                to fill ``CompAuxNum`` on the collective accounts. Pass ``False`` for consumers
	                that work at account level only.

	Returns:
	        An :class:`OpeningBlock`. It is empty — rather than absent — for a company with no
	        history before the year starts.

	Raises:
	        frappe.ValidationError: if the fiscal year is unknown, or if the ledger holds a
	                balance on an account that has no account number. Dropping such an account
	                would silently unbalance the block; the FEC body already refuses it too.
	"""
	year_start_date = frappe.db.get_value("Fiscal Year", fiscal_year, "year_start_date")
	if not year_start_date:
		frappe.throw(_("Unknown fiscal year {0}.").format(fiscal_year))

	opening_date = getdate(year_start_date)
	accounts = _get_accounts(company)
	rows = _aggregate_ledger(company, opening_date)

	buckets: dict[tuple, dict] = {}
	pl_residual = 0.0

	for row in rows:
		account = accounts.get(row.account)
		if not account:
			# An account of another company, or one deleted while its entries survive.
			frappe.throw(
				_("Account {0} carries a balance before {1} but does not belong to company {2}.").format(
					row.account, opening_date, company
				)
			)

		net = flt(row.debit) - flt(row.credit)
		net_in_account_currency = flt(row.debit_in_account_currency) - flt(row.credit_in_account_currency)

		if account.report_type == "Profit and Loss":
			# Dropped from the block, but the money is kept — see the fold below.
			pl_residual += net
			continue

		key = (row.account, row.party_type, row.party) if by_party else (row.account, None, None)
		bucket = buckets.setdefault(key, {"net": 0.0, "net_in_account_currency": 0.0})
		bucket["net"] += net
		bucket["net_in_account_currency"] += net_in_account_currency

	result_account, result_amount = _fold_result(company, buckets, pl_residual, accounts)

	lines = _build_lines(buckets, accounts)
	voucher = previous_closing_voucher(company, opening_date)
	block = OpeningBlock(
		company=company,
		fiscal_year=fiscal_year,
		opening_date=opening_date,
		lines=lines,
		result_account=result_account,
		result_amount=result_amount,
		previous_closing_voucher=voucher,
		source=("closing_voucher" if voucher else "ledger") if lines else "empty",
		anomalies=[],
	)

	# @dokos: a block that never reaches the file cannot make the file wrong. Its defects are
	# still worth reading — they say what the à-nouveaux *would* be — but at "error" they
	# would refuse an export, and a Period Closing Voucher submit, over rows nobody exported.
	emitted = opening_block_is_emitted(block)
	severity = "error" if emitted else "info"

	# The invariant holds by construction; assert it rather than trust it.
	if lines and not block.is_balanced():
		block.anomalies.append(
			{
				"type": severity,
				"field": "balance",
				"count": 1,
				"message": _(
					"The opening entries (à-nouveaux) of fiscal year {0} are unbalanced by {1}. "
					"The exported file will not satisfy the DGFiP debit/credit equality check."
				).format(fiscal_year, flt(block.total_debit - block.total_credit, 2)),
			}
		)

	if flt(pl_residual, 2) and not result_account:
		block.anomalies.append(
			{
				"type": severity,
				"field": "result_account",
				"count": 1,
				"message": _(
					"A profit and loss balance of {0} predates fiscal year {1} but no result account "
					"is configured. Set Result Account (Profit) and Result Account (Loss) on company {2}."
				).format(flt(pl_residual, 2), fiscal_year, company),
			}
		)

	block.anomalies.extend(_emission_anomalies(block))

	return block


def opening_block_is_emitted(block: "OpeningBlock") -> bool:
	"""Whether ``block`` belongs in the exported file.

	The à-nouveaux state the closing position of the previous exercice. Derived from an
	exercice still open they state it provisionally — the previous year can still move, and
	the next export would contradict this one — so the file would assert a closing that
	never happened. Until the Period Closing Voucher exists the exercice opens without
	them, and :func:`_emission_anomalies` says so.

	Omitting the block cannot unbalance the file: every voucher in the body balances on its
	own, and the block is balanced in its own right.
	"""
	return bool(block.lines and block.previous_closing_voucher)


def _emission_anomalies(block: "OpeningBlock") -> list[dict]:
	"""Report what the file carries — or does not — in place of à-nouveaux."""
	if opening_block_is_emitted(block):
		return []

	if not block.lines:
		# Nothing precedes the exercice, so no closing is owed and none is missing.
		return [
			{
				"type": "info",
				"field": "opening_entries",
				"count": 1,
				"message": _(
					"No position precedes fiscal year {0}, so the file opens without à-nouveaux."
				).format(block.fiscal_year),
			}
		]

	return [
		{
			"type": "warning",
			"field": "opening_entries",
			"count": len(block.lines),
			"message": _(
				"Balances of {0} predate fiscal year {1} but the previous exercice has no Period "
				"Closing Voucher, so the à-nouveaux are left out of the file. Close the previous "
				"exercice to carry them forward."
			).format(flt(block.total_debit, 2), block.fiscal_year),
		}
	]


def previous_closing_voucher(company: str, before_date) -> str | None:
	"""The last submitted Period Closing Voucher whose period ends before ``before_date``.

	No longer a source of figures — the ledger is. It still decides *whether* an opening
	position is final, which is what the MyUnisoft push and :func:`opening_block_is_emitted`
	both gate on, and it names the result accounts the closing used.
	"""
	return frappe.db.get_value(
		"Period Closing Voucher",
		{"company": company, "period_end_date": ("<", getdate(before_date)), "docstatus": 1},
		"name",
		order_by="period_end_date desc",
	)


def resolve_opening_journal(company: str) -> dict | None:
	"""The Accounting Journal the à-nouveaux are filed under, as ``{name, code, label}``.

	``Company.fec_opening_journal`` when set, otherwise the company's journal of type
	``Opening``. Always company-scoped: journal codes are unique per company only, so an
	unscoped lookup hands one company's journal to another.
	"""
	journal = _company_setting(company, "fec_opening_journal")

	if not journal:
		journal = frappe.db.get_value(
			"Accounting Journal", {"type": "Opening", "company": company, "disabled": 0}, "name"
		)

	if not journal:
		return None

	code, label = frappe.db.get_value("Accounting Journal", journal, ["journal_code", "journal_name"])
	return {"name": journal, "code": code, "label": label}


def resolve_result_accounts(company: str) -> tuple[str | None, str | None]:
	"""The accounts carrying the result of the exercice, as ``(profit, loss)``.

	Resolution order, so that a company set up from the Plan Comptable Général needs no
	configuration at all:

	1. ``Company.fec_result_account`` / ``fec_result_loss_account``;
	2. the last Period Closing Voucher's ``closing_account_head`` / ``closing_account_head_loss``,
	   so the block agrees with whatever the closing actually used;
	3. the PCG accounts 120 (bénéfice) and 129 (perte).
	"""
	profit = _company_setting(company, "fec_result_account")
	loss = _company_setting(company, "fec_result_loss_account")

	if not (profit and loss):
		voucher = frappe.db.get_value(
			"Period Closing Voucher",
			{"company": company, "docstatus": 1},
			["closing_account_head", "closing_account_head_loss"],
			order_by="period_end_date desc",
			as_dict=True,
		)
		if voucher:
			profit = profit or voucher.closing_account_head
			loss = loss or voucher.closing_account_head_loss

	profit = profit or _account_by_number(company, PCG_PROFIT_ACCOUNT_NUMBER)
	loss = loss or _account_by_number(company, PCG_LOSS_ACCOUNT_NUMBER)

	# A chart with only one result account routes both sides to it, as the closing voucher does.
	return profit or loss, loss or profit


@frappe.whitelist()
def preview_opening_block(company: str, fiscal_year: str) -> dict:
	"""The à-nouveau block as the FEC will emit it, for inspection from the report."""
	frappe.has_permission("GL Entry", throw=True)

	block = get_opening_block(company, fiscal_year)
	journal = resolve_opening_journal(company)

	return {
		"company": block.company,
		"fiscal_year": block.fiscal_year,
		"opening_date": block.opening_date,
		"journal_code": journal["code"] if journal else None,
		"journal_label": journal["label"] if journal else None,
		"source": block.source,
		# @dokos: derived is not the same as exported. The block is always computed, so the
		# accountant can see what a closing would carry forward, but it only reaches the file
		# once the previous exercice is closed.
		"emitted": opening_block_is_emitted(block),
		"previous_closing_voucher": block.previous_closing_voucher,
		"result_account": block.result_account,
		"result_amount": block.result_amount,
		"total_debit": block.total_debit,
		"total_credit": block.total_credit,
		"is_balanced": block.is_balanced(),
		"anomalies": block.anomalies,
		"lines": [
			{
				"account": line.account,
				"account_number": line.account_number,
				"account_name": line.account_name,
				"party_type": line.party_type,
				"party": line.party,
				"party_name": line.party_name,
				"debit": line.debit,
				"credit": line.credit,
			}
			for line in block.lines
		],
	}


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _aggregate_ledger(company: str, opening_date) -> list:
	"""Net every posting made before ``opening_date``, per account and third party.

	Period Closing Voucher entries are included on purpose — they are what moves the P&L
	onto the result account. The one exception is the carry-forward entries this fork used
	to post (``voucher_type='Period Closing Voucher'`` *and* ``is_opening='Yes'``): those
	duplicate the balance sheet and must never be counted. Genuine closing entries are
	always ``is_opening='No'``, so the exclusion cannot drop a legitimate row. It is the
	real guard — a site whose migration patch has not run, or whose company country was
	changed away from France after the fact, is protected here rather than by the patch.
	"""
	gle = frappe.qb.DocType("GL Entry")

	return (
		frappe.qb.from_(gle)
		.select(
			gle.account,
			gle.party_type,
			gle.party,
			Sum(gle.debit).as_("debit"),
			Sum(gle.credit).as_("credit"),
			Sum(gle.debit_in_account_currency).as_("debit_in_account_currency"),
			Sum(gle.credit_in_account_currency).as_("credit_in_account_currency"),
		)
		.where(gle.company == company)
		.where(gle.posting_date < opening_date)
		.where(gle.is_cancelled == 0)
		.where(((gle.voucher_type == "Period Closing Voucher") & (gle.is_opening == "Yes")).negate())
		.groupby(gle.account, gle.party_type, gle.party)
	).run(as_dict=True)


def _company_setting(company: str, fieldname: str):
	"""Read a France custom field off Company, tolerating its absence.

	These are created by :func:`erpnext.regional.france.setup.make_custom_fields`, which has
	not necessarily run — the block is derived on a plain site too, and every one of these
	fields has a fallback.
	"""
	if not frappe.get_meta("Company").has_field(fieldname):
		return None
	return frappe.db.get_value("Company", company, fieldname)


def _get_accounts(company: str) -> dict:
	return {
		account.name: account
		for account in frappe.get_all(
			"Account",
			filters={"company": company},
			fields=["name", "account_number", "account_name", "account_currency", "report_type"],
		)
	}


def _account_by_number(company: str, account_number: str) -> str | None:
	"""The company's account carrying ``account_number``, preferring a postable one.

	The regulation subdivides 120 (1209 "Acomptes sur dividendes"), so a chart may carry it
	as a group and the postable-only lookup used elsewhere finds nothing. The block never
	posts — it only needs a number and a label — so a group account is accepted as a last
	resort.
	"""
	for is_group in (0, 1):
		account = frappe.db.get_value(
			"Account", {"company": company, "account_number": account_number, "is_group": is_group}
		)
		if account:
			return account
	return None


def _fold_result(company: str, buckets: dict, pl_residual: float, accounts: dict) -> tuple[str | None, float]:
	"""Move an unclosed profit-and-loss residual onto the result account.

	Balance-sheet lines alone sum to ``-pl_residual``, so the block balances once a line of
	``+pl_residual`` is added. A residual on the debit side means expenses exceeded income —
	a loss — which lands as a debit on 129, matching
	``PeriodClosingVoucher.get_gle_for_closing_account``. It reads backwards; the tests pin it.
	"""
	if not flt(pl_residual, 2):
		return None, 0.0

	profit_account, loss_account = resolve_result_accounts(company)
	target = loss_account if pl_residual > 0 else profit_account
	if not target or target not in accounts:
		return None, flt(pl_residual, 2)

	bucket = buckets.setdefault((target, None, None), {"net": 0.0, "net_in_account_currency": 0.0})
	bucket["net"] += pl_residual
	bucket["net_in_account_currency"] += pl_residual

	return target, flt(pl_residual, 2)


def _build_lines(buckets: dict, accounts: dict) -> list[OpeningLine]:
	"""Turn netted buckets into sorted, non-zero, sign-split lines."""
	party_names = _get_party_names(buckets)
	lines = []

	for (account, party_type, party), bucket in buckets.items():
		net = flt(bucket["net"], 2)
		if not net:
			# A zero line is a blocking anomaly for Test Compta Demat, not a neutral row.
			continue

		info = accounts[account]
		if not info.account_number:
			frappe.throw(
				_(
					"Account {0} carries an opening balance but has no account number. "
					"The FEC requires one on every line."
				).format(account)
			)

		net_in_account_currency = flt(bucket["net_in_account_currency"], 2)
		lines.append(
			OpeningLine(
				account=account,
				account_number=info.account_number,
				account_name=(info.account_name or "").strip(),
				account_currency=info.account_currency,
				party_type=party_type,
				party=party,
				party_name=party_names.get((party_type, party)),
				debit=max(net, 0.0),
				credit=max(-net, 0.0),
				debit_in_account_currency=max(net_in_account_currency, 0.0),
				credit_in_account_currency=max(-net_in_account_currency, 0.0),
			)
		)

	# Account number then third party: the order an accountant reads a balance in.
	lines.sort(key=lambda line: (line.account_number, line.party or ""))
	return lines


def _get_party_names(buckets: dict) -> dict:
	"""Display names of every third party in the block, one query per party type."""
	parties: dict[str, set] = {}
	for _account, party_type, party in buckets:
		if party_type and party:
			parties.setdefault(party_type, set()).add(party)

	names = {}
	for party_type, party_set in parties.items():
		title_field = frappe.get_meta(party_type).get_title_field()
		for row in frappe.get_all(
			party_type, filters={"name": ("in", list(party_set))}, fields=["name", title_field]
		):
			names[(party_type, row.name)] = row.get(title_field) or row.name

	return names
