# Copyright (c) 2022, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: the French VAT declaration (CA3 / CA12).

The DocType name is kept (``France Tax Declaration Preparation``) so the backport to v5 stays
a pure schema addition, but the document is no longer a worksheet: it carries a **period**, a
**status**, **frozen totals** and **CA3 lines**, it books its own clearing Journal Entry and
its payment, and it **stamps** the GL entries it consumed with ``GL Entry.vat_declaration`` so
they can never be declared twice.

What changed compared with the original worksheet
-------------------------------------------------
* Accounts come from :mod:`erpnext.regional.france.vat_accounts` (the explicit
  ``France Tax Settings.vat_accounts`` roles), never from ``Account.tax_type`` or
  ``account_type = Tax``:
  real sites carry ``tax_type = "VAT"`` on hundreds of non-tax accounts. **Suspense accounts
  are excluded** — what sits on a control account is exigible, what sits on a suspense account
  is not yet — which is what makes *TVA sur les encaissements* declare at the right period.
* The "already consumed" test is a ``vat_declaration IS NULL`` column read instead of a
  ``NOT IN (SELECT …)`` subquery over a child table that grows with every declaration. Late
  entries (posted before ``period_start`` but still unstamped) are still picked up, and
  counted in ``late_entries_count``.
* The per-invoice base of a *payment* on a control account (the encaissements transfer) is
  derived from :func:`~erpnext.regional.france.extensions.payment_entry.get_tax_reversal_entries`
  on the suspense accounts of the referenced invoices, pro-rated for partial payments, instead
  of dividing the tax by the rate.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import getseries
from frappe.utils import (
	add_days,
	add_months,
	cint,
	create_batch,
	flt,
	fmt_money,
	formatdate,
	get_first_day,
	get_last_day,
	getdate,
	nowdate,
)

from erpnext.accounts.utils import get_balance_on, get_fiscal_year
from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.extensions.payment_entry import get_tax_reversal_entries
from erpnext.regional.france.vat_accounts import (
	DEFAULT_DUE_DAY,
	REFUND_POLICY_REQUEST,
	REGIME_NORMAL,
	REGIME_SIMPLIFIED,
	ROLE_COLLECTED_CONTROL,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_CREDIT,
	ROLE_DEDUCTIBLE_CONTROL,
	ROLE_DEDUCTIBLE_SUSPENSE,
	ROLE_INSTALMENT,
	ROLE_PAYABLE,
	ROLE_REFUND,
	SIMPLIFIED_REGIME_END,
	get_vat_accounts,
	is_after_simplified_regime,
)
from erpnext.regional.france.vat_annex import (
	get_annex_amounts,
	get_annex_form,
	get_annex_total,
	is_annex_row,
	validate_annex_row,
)
from erpnext.regional.france.vat_ca12 import LATE_LINES
from erpnext.regional.france.vat_ca12 import get_due_date as get_ca12_due_date
from erpnext.regional.france.vat_controls import get_blocking, run_controls
from erpnext.regional.france.vat_forms.catalogue import FORM_CA3, FORM_CA12, get_form
from erpnext.regional.france.vat_group import get_group_amounts, is_member, validate_group_line
from erpnext.regional.france.vat_late_entries import (
	SIDE_COLLECTED,
	SIDE_DEDUCTIBLE,
	build_correspondence,
	get_prior_year_omissions,
	group_late_entries,
	is_omitted_deduction,
)
from erpnext.regional.france.vat_lines import (
	DECLARATION_TYPE_CA3,
	DECLARATION_TYPE_CA12,
	DECLARATION_TYPE_OPENING,
	EXONERATED_OPERATION_LINES,
	LINE_21,
	LINE_29,
	LINE_AA,
	LINE_AB,
	SALE_LINES,
	UNTAXED_PURCHASE_LINES,
	build_lines,
	evaluate_return,
	get_manual_sign,
	get_return_lines,
	is_base_box,
	is_manual_line,
	manual_line_needs_account,
)
from erpnext.regional.france.vat_lock import freeze_declared_period
from erpnext.regional.france.vat_takeover import (
	get_first_entry_date,
	get_opening_cutoff,
	get_residual_balances,
	get_voucher_vat,
	submit_opening_return,
)

STATUS_DRAFT = "Draft"
STATUS_PREPARED = "Prepared"
STATUS_DECLARED = "Declared"
STATUS_PAID = "Paid"

#: The autoliquidation account pairs of the PCG: (collected side, deductible side). The
#: clearing Journal Entry debits the first and credits the second — see Findings D.8, where a
#: real accountant books ``4452 D / 445662 C`` and ``445718 D / 445663 C`` every month.
AUTOLIQUIDATION_PAIRS = (("4452", "445662"), ("445718", "445663"))

#: Prefixes of the pending "taxes sur le chiffre d'affaires à régulariser" accounts whose
#: positive balance is deductible. Replaces the old ``account_type = "Payable"`` lookup, which
#: the PCG-2025 chart no longer sets.
PENDING_VAT_PREFIX = "4458"

#: PCG accounts of a rounding gain and of a rounding loss ("autres produits / charges divers de
#: gestion courante").
ROUNDING_GAIN_PREFIX = "7580"
ROUNDING_LOSS_PREFIX = "6580"

#: A declaration rounds each box to the euro: a few euros at most separate it from the ledger.
#: Anything larger is not a rounding and must not be booked as one.
MAX_ROUNDING_DIFFERENCE = 10.0

#: A VAT amount typed by hand matches its rate within this difference of its base.
FIXED_VAT_TOLERANCE = 5.0

SOURCE_MANUAL = "Manual"
SOURCE_PREFILLED = "Prefilled"

DOCTYPE = "France Tax Declaration Preparation"

VAT_RETURN_TEMPLATE_KEY = "vat_return"
VAT_PAYMENT_TEMPLATE_KEY = "vat_payment"


class FranceTaxDeclarationPreparation(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.regional.doctype.france_tax_declaration_preparation_details.france_tax_declaration_preparation_details import (
			FranceTaxDeclarationPreparationDetails,
		)
		from erpnext.regional.doctype.france_vat_opening_exclusion.france_vat_opening_exclusion import (
			FranceVATOpeningExclusion,
		)
		from erpnext.regional.doctype.vat_declaration_line.vat_declaration_line import (
			VATDeclarationLine,
		)

		amended_from: DF.Link | None
		amount_to_pay: DF.Currency
		bank_transaction: DF.Link | None
		collected_details: DF.TextEditor | None
		collected_tax_adjustments: DF.Table[FranceTaxDeclarationPreparationDetails]
		collected_tax_amount: DF.Currency
		collected_tax_details: DF.JSON | None
		collected_taxable_amount: DF.Currency
		collected_total: DF.Currency
		collected_vat: DF.Table[FranceTaxDeclarationPreparationDetails]
		company: DF.Link
		controls: DF.JSON | None
		correspondence: DF.SmallText | None
		credit_carried_in: DF.Currency
		credit_carried_out: DF.Currency
		credit_transferred: DF.Currency
		date: DF.Date
		declaration_type: DF.Literal["", "CA3", "CA12", "Instalment", "Opening"]
		deductible_details: DF.TextEditor | None
		deductible_tax_adjustments: DF.Table[FranceTaxDeclarationPreparationDetails]
		deductible_tax_amount: DF.Currency
		deductible_tax_details: DF.JSON | None
		deductible_taxable_amount: DF.Currency
		deductible_total: DF.Currency
		deductible_vat: DF.Table[FranceTaxDeclarationPreparationDetails]
		due_date: DF.Date | None
		exigibility: DF.Literal["", "Débits", "Encaissements", "Mixte"]
		express_mention: DF.Check
		filed_on: DF.Date | None
		filing_reference: DF.Data | None
		filing_fingerprint: DF.Data | None
		is_rectificative: DF.Check
		journal_entry: DF.Link | None
		late_entries: DF.JSON | None
		late_entries_count: DF.Int
		lines: DF.Table[VATDeclarationLine]
		manual_lines: DF.Table[VATDeclarationLine]
		millesime: DF.Int
		naming_series: DF.Literal["TVA-.YYYY.-.MM.-"]
		net_due: DF.Currency
		nil_return: DF.Check
		not_yet_exigible_total: DF.Currency
		opening_exclusions: DF.Table[FranceVATOpeningExclusion]
		opening_report: DF.JSON | None
		paid_by_group: DF.Currency
		payment_due_date: DF.Date | None
		payment_voucher: DF.DynamicLink | None
		payment_voucher_type: DF.Link | None
		period_end: DF.Date
		period_start: DF.Date
		periodicity: DF.Literal["", "Monthly", "Quarterly", "Annual"]
		rectifies: DF.Link | None
		refund_bank_account: DF.Link | None
		refund_comments: DF.SmallText | None
		refund_event_date: DF.Date | None
		refund_reason: DF.Literal[
			"", "First request", "Transfer, cessation, death or entry into a VAT group", "Other"
		]
		refund_requested: DF.Currency
		regime: DF.Literal["", "Franchise en base", "Réel simplifié", "Réel normal"]
		status: DF.Literal["Draft", "Prepared", "Declared", "Paid"]
		title: DF.Data
		vat_group_role: DF.Literal[
			"", "Member of a consolidated payment group", "Representative of a single taxable person"
		]
	# end: auto-generated types

	# ------------------------------------------------------------------ lifecycle

	def autoname(self):
		"""``TVA-YYYY-MM-#####`` built from the **period**, not from the creation date.

		The naming series ``TVA-.YYYY.-.MM.-`` resolves against ``creation``, so on a real site
		the catch-up declarations of January to May 2024 were all named ``TVA-2024-07-…``
		(Findings D.8). A declaration is identified by the period it declares.
		"""
		period_start = getdate(self.period_start or self.period_end or self.date or nowdate())
		prefix = f"TVA-{period_start.year:04d}-{period_start.month:02d}-"
		if self.is_opening:
			# the opening return is known by its cutoff: its period starts years before
			cutoff = getdate(self.period_end)
			prefix = f"TVA-OUV-{cutoff.year:04d}-{cutoff.month:02d}-"
		self.name = prefix + getseries(prefix, 5)

	@property
	def is_opening(self) -> bool:
		"""The opening return of the VAT declared outside Dokos; see ``vat_takeover``."""
		return self.declaration_type == DECLARATION_TYPE_OPENING

	@property
	def is_ca12(self) -> bool:
		return self.declaration_type == DECLARATION_TYPE_CA12

	def before_insert(self):
		self.set_period_defaults()
		if not self.is_opening:
			self.prepare()

	def validate(self):
		self.set_period_defaults()
		if self.docstatus == 0 and self.status not in (STATUS_DRAFT, STATUS_PREPARED):
			self.status = STATUS_DRAFT
		if self.is_opening:
			self.validate_opening()
			return
		self.set("opening_exclusions", [])
		self.set_vat_group_role()
		self.validate_manual_lines()
		self.validate_rectificative()
		if self.express_mention and not (self.correspondence or "").strip():
			# DGFiP control 128
			frappe.throw(_("An express mention needs its reason in the correspondence."))
		if self.docstatus == 0 and self.period_end:
			# a manual line changes the totals: a saved draft always shows figures that add up
			self.compute_totals()

	def set_vat_group_role(self):
		"""The VAT group role the return is filed with: the one of the return it rectifies, or the
		one of the France Tax Settings. A declared return keeps it."""
		if self.docstatus != 0:
			return
		if self.is_rectificative and self.rectifies:
			self.vat_group_role = frappe.db.get_value(DOCTYPE, self.rectifies, "vat_group_role")
		elif self.company:
			self.vat_group_role = get_settings(self.company).get("vat_group_role")

	def get_form(self):
		"""The millésime of the CA3 or the CA12 that applies to the declared period."""
		return get_form(FORM_CA12 if self.is_ca12 else FORM_CA3, self.period_end)

	def get_worksheet(self):
		"""What the print format CA3 shows: see :mod:`erpnext.regional.france.vat_worksheet`."""
		from erpnext.regional.france.vat_worksheet import get_worksheet

		return get_worksheet(self)

	@frappe.whitelist()
	def export_data_files(self):
		"""Attach the data file and the facsimile of the declared return: see
		:mod:`erpnext.regional.france.edi_tva.files`."""
		from erpnext.regional.france.edi_tva.files import attach_data_files

		return attach_data_files(self)

	def validate_manual_lines(self):
		"""A manual amount sits on a real box of the form, in the right column."""
		form = self.get_form()
		annex_form = None
		for row in self.manual_lines:
			row.line_code = (row.line_code or "").strip().upper()
			if row.source not in (SOURCE_MANUAL, SOURCE_PREFILLED):
				row.source = SOURCE_MANUAL

			if is_annex_row(row):
				if (self.declaration_type or DECLARATION_TYPE_CA3) != DECLARATION_TYPE_CA3:
					frappe.throw(
						_("Manual lines, row #{0}: the 3310A annex goes with a CA3 return.").format(row.idx)
					)
				annex_form = annex_form or get_annex_form(self)
				validate_annex_row(annex_form, row)
				continue
			row.form = form.code
			if not self.is_ca12:
				validate_group_line(self.vat_group_role, row)

			if row.line_code == LINE_29 and not self.is_ca12:
				frappe.throw(
					_(
						"Manual lines, row #{0}: line 29 is the total of the 3310A annex. Type each tax on a row of form 3310A."
					).format(row.idx)
				)
			if not is_manual_line(form, row.line_code):
				frappe.throw(
					_(
						"Manual lines, row #{0}: {1} is not a line of the form {2} that takes a manual amount. A total is computed by the form."
					).format(row.idx, frappe.bold(row.line_code), form.millesime)
				)

			is_rate_line = bool(form.get(f"{row.line_code}-base"))
			if not is_rate_line:
				if is_base_box(form.get(row.line_code)) and flt(row.tax_amount):
					frappe.throw(
						_("Manual lines, row #{0}: line {1} carries a base, not a VAT amount.").format(
							row.idx, frappe.bold(row.line_code)
						)
					)
				if not is_base_box(form.get(row.line_code)) and flt(row.base_amount):
					frappe.throw(
						_("Manual lines, row #{0}: line {1} carries a VAT amount, not a base.").format(
							row.idx, frappe.bold(row.line_code)
						)
					)
			if not row.label:
				row.label = form.line_label(row.line_code)

	def validate_rectificative(self):
		"""A rectificative return replaces the last return filed for the same period."""
		if not self.is_rectificative:
			self.rectifies = None
			return
		if not self.rectifies:
			frappe.throw(_("A rectificative return needs the return it rectifies."))

		rectified = self.get_rectified()
		if rectified.docstatus != 1:
			frappe.throw(
				_("{0} is not declared: it cannot be rectified.").format(frappe.bold(rectified.name))
			)
		if (
			rectified.company != self.company
			or getdate(rectified.period_start) != getdate(self.period_start)
			or getdate(rectified.period_end) != getdate(self.period_end)
		):
			frappe.throw(
				_("A rectificative return has the company and the period of {0}.").format(
					frappe.bold(rectified.name)
				)
			)
		later = frappe.db.get_value(
			DOCTYPE, {"rectifies": self.rectifies, "docstatus": 1, "name": ("!=", self.name or "")}, "name"
		)
		if later:
			frappe.throw(
				_("{0} is already rectified by {1}. Rectify {1}.").format(
					frappe.bold(self.rectifies), frappe.bold(later)
				)
			)

	def validate_opening(self):
		"""The opening return has no line: a cutoff, a credit, and the vouchers left out."""
		other = frappe.db.get_value(
			DOCTYPE,
			{
				"company": self.company,
				"declaration_type": DECLARATION_TYPE_OPENING,
				"docstatus": ("<", 2),
				"name": ("!=", self.name or ""),
			},
			"name",
		)
		if other:
			frappe.throw(
				_("The VAT take-over of {0} is already in {1}.").format(
					frappe.bold(self.company), frappe.bold(other)
				)
			)

		declared = frappe.db.get_value(
			DOCTYPE,
			{
				"company": self.company,
				"declaration_type": ("!=", DECLARATION_TYPE_OPENING),
				"docstatus": 1,
				"period_start": ("<=", self.period_end),
			},
			["name", "period_start"],
			order_by="period_start asc",
			as_dict=True,
		)
		if declared and not self.flags.ignore_declared_history:
			frappe.throw(
				_(
					"{0} already declares the period that starts on {1}. The VAT take-over ends before this date."
				).format(frappe.bold(declared.name), frappe.bold(formatdate(declared.period_start)))
			)

		if flt(self.credit_carried_out) < 0:
			frappe.throw(_("The VAT credit carried forward cannot be negative."))

		for table in (
			"lines",
			"manual_lines",
			"collected_vat",
			"deductible_vat",
			"collected_tax_adjustments",
			"deductible_tax_adjustments",
		):
			self.set(table, [])
		for field in (
			"collected_total",
			"deductible_total",
			"not_yet_exigible_total",
			"late_entries_count",
			"credit_carried_in",
			"net_due",
			"refund_requested",
			"amount_to_pay",
			"nil_return",
			"express_mention",
			"is_rectificative",
		):
			self.set(field, 0)
		for field in ("controls", "late_entries", "rectifies", "payment_due_date", "due_date"):
			self.set(field, None)

		self.validate_opening_exclusions()

	def validate_opening_exclusions(self):
		"""A voucher left out has entries up to the cutoff that no return declared."""
		seen = set()
		for row in self.opening_exclusions:
			key = (row.voucher_type, row.voucher_no)
			if key in seen:
				frappe.throw(
					_("Vouchers never declared, row #{0}: {1} is already in the list.").format(
						row.idx, frappe.bold(row.voucher_no)
					)
				)
			seen.add(key)
			if self.docstatus != 0:
				continue

			voucher = get_voucher_vat(self.company, row.voucher_type, row.voucher_no, self.period_end)
			if not voucher:
				frappe.throw(
					_(
						"Vouchers never declared, row #{0}: {1} has no entry up to {2} that waits for a return."
					).format(row.idx, frappe.bold(row.voucher_no), frappe.bold(formatdate(self.period_end)))
				)
			row.posting_date = voucher.posting_date
			row.vat_amount = voucher.vat_amount

	def get_rectified(self):
		"""The return this one rectifies, or ``None``."""
		if not (self.is_rectificative and self.rectifies):
			return None
		if getattr(self, "_rectified", None) is None or self._rectified.name != self.rectifies:
			self._rectified = frappe.get_doc(DOCTYPE, self.rectifies)
		return self._rectified

	def get_rectified_chain(self) -> list[str]:
		"""The returns this one replaces: the rectified one, and those it rectified itself."""
		names, name = [], self.rectifies if self.is_rectificative else None
		while name and name not in names:
			names.append(name)
			name = frappe.db.get_value(DOCTYPE, name, "rectifies")
		return names

	def get_manual_rows(self) -> list[dict]:
		"""The typed amounts that enter the declaration; a prefilled figure is only compared."""
		return [
			{"line_code": row.line_code, "base_amount": row.base_amount, "tax_amount": row.tax_amount}
			for row in self.manual_lines
			if row.source != SOURCE_PREFILLED and not is_annex_row(row)
		]

	def before_submit(self):
		"""A failed blocking control stops the declaration."""
		if self.is_opening:
			return
		self.set_controls()
		blocking = get_blocking(frappe.parse_json(self.controls))
		if blocking:
			frappe.throw(
				"<br>".join(f"{frappe.bold(row['title'])}<br>{row.get('detail') or ''}" for row in blocking),
				title=_("The return fails a blocking control"),
			)

	def on_submit(self):
		"""Submitting *is* declaring: freeze the amounts and stamp the GL entries."""
		if self.is_opening:
			# the take-over: the whole history is declared, outside Dokos
			self.db_set("opening_report", frappe.as_json(submit_opening_return(self), indent=None))
			self.db_set("status", STATUS_DECLARED)
			freeze_declared_period(self)
			return

		self.stamp_gl_entries()
		self.db_set("status", STATUS_DECLARED)
		if self.nil_return:
			# no amount, so no return entry will come to lock the period
			freeze_declared_period(self)

	def before_cancel(self):
		if self.is_opening:
			self.check_no_return_after_opening()

	def on_cancel(self):
		self.ignore_linked_doctypes = ("GL Entry",)
		if self.is_opening:
			self.db_set("opening_report", None)
		self.clear_gl_entry_stamps()
		self.db_set("status", STATUS_DRAFT)

	def check_no_return_after_opening(self):
		"""The returns made after the take-over rely on it: their credit, their late entries."""
		later = frappe.db.get_value(
			DOCTYPE,
			{
				"company": self.company,
				"declaration_type": ("!=", DECLARATION_TYPE_OPENING),
				"docstatus": 1,
				"period_end": (">", self.period_end),
			},
			"name",
		)
		if later:
			frappe.throw(
				_("{0} was declared after the VAT take-over. Cancel the returns made after it first.").format(
					frappe.bold(later)
				)
			)

	# ------------------------------------------------------------------ period & snapshots

	def set_period_defaults(self):
		"""Fill the period, the ``France Tax Settings`` snapshots and the due date.

		The snapshots are taken once, at insert: a declaration must keep declaring under the
		regime that was in force for its period even if the company changes regime later.
		"""
		settings = get_settings(self.company) if self.company else None

		if not self.period_end and self.date:
			self.period_end = self.date
		if self.is_opening and self.period_end and self.company:
			# the opening return covers the whole history of the ledger
			first_entry = get_first_entry_date(self.company)
			self.period_start = min(
				first_entry or getdate(self.period_end), get_first_day(getdate(self.period_end))
			)
		if not self.period_start and self.period_end:
			self.period_start = get_first_day(getdate(self.period_end))
		if self.period_start and not self.period_end:
			self.period_end = get_last_day(getdate(self.period_start))

		if self.period_start and self.period_end and getdate(self.period_start) > getdate(self.period_end):
			frappe.throw(_("The period start cannot be after the period end."))

		self.validate_period_after_opening()

		# `date` is kept only so existing reports and integrations keep working.
		self.date = self.period_end

		if settings:
			self.regime = self.regime or settings.get("vat_regime")
			self.periodicity = self.periodicity or settings.get("vat_periodicity")
			self.exigibility = self.exigibility or settings.get("vat_exigibility")

		self.declaration_type = self.declaration_type or self.get_default_declaration_type()
		self.validate_simplified_regime_end()
		if self.is_opening:
			# nothing is filed and nothing is paid
			self.title = self.title or _("VAT take-over at {0}").format(formatdate(self.period_end))
			return
		self.due_date = self.compute_due_date()
		self.payment_due_date = self.payment_due_date or self.due_date

		if not self.title:
			self.title = _("VAT Declaration") + f" {self.period_start or ''}"

	def get_default_declaration_type(self) -> str:
		"""The form of the VAT regime."""
		if self.regime == REGIME_SIMPLIFIED and not is_after_simplified_regime(self.period_start):
			return DECLARATION_TYPE_CA12
		return DECLARATION_TYPE_CA3

	def validate_simplified_regime_end(self):
		"""The simplified VAT regime ends on 31 December 2026: a later period is declared on a CA3."""
		if self.is_opening or not is_after_simplified_regime(self.period_start):
			return
		if self.declaration_type == DECLARATION_TYPE_CA12:
			frappe.throw(
				_(
					"The simplified VAT regime ended on {0}: declare this period on a CA3, quarterly or monthly. Switch the company to the CA3 in its France Tax Settings."
				).format(frappe.bold(formatdate(SIMPLIFIED_REGIME_END))),
				title=_("No CA12 after 2026"),
			)
		if self.regime == REGIME_SIMPLIFIED:
			# the law moved the company to the normal regime, whatever its settings still say
			self.regime = REGIME_NORMAL

	def validate_period_after_opening(self):
		"""@dokos: the opening return holds the periods declared outside Dokos; declaring one
		again here would file its VAT twice."""
		if self.is_opening or not (self.company and self.period_end):
			return
		cutoff = get_opening_cutoff(self.company)
		if cutoff and getdate(self.period_end) <= cutoff:
			frappe.throw(
				_(
					"The VAT of the periods up to {0} was declared outside Dokos (see the VAT take-over). Choose a period ending after this date."
				).format(frappe.bold(formatdate(cutoff))),
				title=_("Period already declared"),
			)

	def compute_due_date(self):
		"""Period end + 1 month, on ``France Tax Settings.vat_due_day``, capped to the month length.
		A CA12 has its own date."""
		if not self.period_end:
			return None
		if self.is_ca12:
			return get_ca12_due_date(self.period_end)
		reference = add_months(get_first_day(getdate(self.period_end)), 1)
		day = cint(get_settings(self.company).vat_due_day) if self.company else 0
		day = day or DEFAULT_DUE_DAY
		last_day = getdate(get_last_day(reference)).day
		return getdate(reference).replace(day=min(day, last_day))

	# ------------------------------------------------------------------ account sets

	@property
	def vat_account_map(self) -> dict[str, list[str]]:
		if not getattr(self, "_vat_account_map", None):
			self._vat_account_map = get_vat_accounts(self.company)
		return self._vat_account_map

	@property
	def account_details(self) -> dict[str, frappe._dict]:
		"""``account name -> (account_number, tax_rate)`` for every VAT account of the company."""
		if getattr(self, "_account_details", None) is None:
			names = {account for accounts in self.vat_account_map.values() for account in accounts}
			self._account_details = {
				row.name: row
				for row in frappe.get_all(
					"Account",
					filters={"name": ("in", list(names))} if names else {"name": ("in", [""])},
					fields=["name", "account_number", "tax_rate"],
				)
			}
		return self._account_details

	def _autoliquidation_side(self, account: str) -> str | None:
		"""``"collected"`` / ``"deductible"`` for an autoliquidation account, else ``None``."""
		number = (self.account_details.get(account, frappe._dict()).account_number or "").strip()
		for collected_prefix, deductible_prefix in AUTOLIQUIDATION_PAIRS:
			if number.startswith(collected_prefix):
				return "collected"
			if number.startswith(deductible_prefix):
				return "deductible"
		# Anything else tagged Autoliquidation follows the PCG class: 4457/4452 collect, 4456 deducts.
		if number.startswith(("4457", "4452")):
			return "collected"
		if number.startswith("4456"):
			return "deductible"
		return None

	def get_collection_accounts(self) -> dict[str, float]:
		"""Collected **control** accounts (suspense excluded) + the collected autoliquidation ones."""
		accounts = {
			name: flt(self.account_details.get(name, frappe._dict()).tax_rate)
			for name in self.vat_account_map[ROLE_COLLECTED_CONTROL]
		}
		accounts.update(self._autoliquidation_accounts("collected"))
		return accounts

	def get_deductible_accounts(self) -> dict[str, float]:
		"""Deductible **control** accounts (suspense excluded) + the deductible autoliquidation ones."""
		accounts = {
			name: flt(self.account_details.get(name, frappe._dict()).tax_rate)
			for name in self.vat_account_map[ROLE_DEDUCTIBLE_CONTROL]
		}
		accounts.update(self._autoliquidation_accounts("deductible"))
		return accounts

	def _autoliquidation_accounts(self, side: str) -> dict[str, float]:
		from erpnext.regional.france.vat_accounts import ROLE_AUTOLIQUIDATION

		return {
			name: flt(self.account_details.get(name, frappe._dict()).tax_rate)
			for name in self.vat_account_map[ROLE_AUTOLIQUIDATION]
			if self._autoliquidation_side(name) == side
		}

	def get_suspense_accounts(self) -> list[str]:
		return list(
			self.vat_account_map[ROLE_COLLECTED_SUSPENSE] + self.vat_account_map[ROLE_DEDUCTIBLE_SUSPENSE]
		)

	def get_pending_tax_accounts(self) -> list[str]:
		"""The 4458x accounts whose positive balance is deductible (acomptes, régularisations).

		Sourced from the ``Instalment`` and ``Payable`` roles instead of ``account_type =
		"Payable"``, which the PCG-2025 chart no longer sets on those accounts.

		The instalments of the simplified regime (44581, 44582) are deducted on the CA12 of their
		year, never on a CA3: a company that leaves the simplified regime still has them on the
		account until it files its last CA12.
		"""
		return self.get_instalment_accounts() + [
			name for name in self.vat_account_map[ROLE_PAYABLE] if self._is_pending_account(name)
		]

	def get_instalment_accounts(self) -> list[str]:
		"""The accounts of the instalments (44581, 44582) this declaration deducts."""
		if (self.declaration_type or DECLARATION_TYPE_CA3) == DECLARATION_TYPE_CA3:
			return []
		return [name for name in self.vat_account_map[ROLE_INSTALMENT] if self._is_pending_account(name)]

	def _is_pending_account(self, name: str) -> bool:
		number = self.account_details.get(name, frappe._dict()).account_number or ""
		return number.startswith(PENDING_VAT_PREFIX)

	def get_all_tax_accounts(self) -> dict[str, float]:
		return {name: flt(row.tax_rate) for name, row in self.account_details.items()}

	def get_account_numbers(self) -> dict[str, str]:
		return {name: row.account_number for name, row in self.account_details.items()}

	def get_accounts(self, account_type):
		return frappe.get_all(
			"Account",
			filters={"account_type": account_type, "disabled": 0, "company": self.company},
			pluck="name",
		)

	def get_suspense_by_control(self) -> dict[str, list[str]]:
		"""``control account -> [suspense accounts]``, from ``Company.suspense_accounts_settings``."""
		if getattr(self, "_suspense_by_control", None) is None:
			mapping = defaultdict(list)
			for row in frappe.get_all(
				"Suspense VAT Accounts",
				filters={"parent": self.company, "parenttype": "Company"},
				fields=["vat_suspense_account", "vat_control_account"],
			):
				if row.vat_control_account and row.vat_suspense_account:
					mapping[row.vat_control_account].append(row.vat_suspense_account)
			self._suspense_by_control = dict(mapping)
		return self._suspense_by_control

	# ------------------------------------------------------------------ candidate GL entries

	def get_gl_entries(self, accounts):
		"""Unstamped entries of ``accounts`` posted on or before ``period_end``.

		Includes the entries posted *before* ``period_start`` that no declaration has consumed
		yet — the late ones, counted in ``late_entries_count`` — which is what makes a
		regularisation roll into the next declaration on its own.
		"""
		if not accounts:
			return []

		gl_entry = frappe.qb.DocType("GL Entry")
		query = (
			frappe.qb.from_(gl_entry)
			.where(gl_entry.account.isin(list(accounts)))
			.where(gl_entry.company == self.company)
			.where(gl_entry.is_cancelled == 0)
			.where(gl_entry.is_opening == "No")
			.where(gl_entry.posting_date <= self.period_end)
			.where(self._to_declare(gl_entry))
			.where(self._not_a_clearing_voucher(gl_entry))
		)
		query = query.select(
			gl_entry.name.as_("gl_entry"),
			gl_entry.accounting_entry_number,
			gl_entry.posting_date.as_("date"),
			gl_entry.remarks,
			gl_entry.voucher_type,
			gl_entry.voucher_no,
			gl_entry.against,
			gl_entry.debit,
			gl_entry.credit,
			gl_entry.account,
			gl_entry.fiscal_year,
		).orderby(gl_entry.posting_date)
		return query.run(as_dict=True)

	def _to_declare(self, gl_entry):
		"""The entries no return has consumed, and those of this return.

		A rectificative return takes the entries of the returns it replaces, and the entries of
		its own period that were posted since. An older entry belongs to another period.
		"""
		own = gl_entry.vat_declaration == (self.name or "")
		chain = self.get_rectified_chain()
		if not chain:
			return gl_entry.vat_declaration.isnull() | own
		return (
			own
			| gl_entry.vat_declaration.isin(chain)
			| (gl_entry.vat_declaration.isnull() & (gl_entry.posting_date >= self.period_start))
		)

	def _not_a_clearing_voucher(self, gl_entry):
		"""@dokos: a VAT return booked by hand (4457 D / 4456 C / 44551 C, or straight against the
		bank) is not activity to declare; see ``vat_accounts.clearing_voucher_subqueries``."""
		from frappe.query_builder import Criterion

		from erpnext.regional.france.vat_accounts import clearing_voucher_subqueries

		subqueries = clearing_voucher_subqueries(self.company)
		if not subqueries:
			return gl_entry.name.isnotnull()
		return Criterion.all([gl_entry.voucher_no.notin(subquery) for subquery in subqueries])

	def get_linked_entries(self, accounting_entry_number):
		return frappe.get_all(
			"GL Entry",
			filters={
				"accounting_entry_number": accounting_entry_number,
				"is_cancelled": 0,
			},
			fields=[
				"name",
				"accounting_entry_number",
				"account",
				"accounting_journal",
				"posting_date as date",
				"debit",
				"credit",
			],
		)

	# ------------------------------------------------------------------ collection & deduction

	@frappe.whitelist()
	def prepare(self):
		"""Recompute everything: GL rows, CA3 lines and frozen totals."""
		if self.is_opening:
			return {"lines": []}
		self.get_deductible_vat()
		self.get_collected_vat()
		self.compute_totals()
		if self.docstatus == 0:
			self.status = STATUS_PREPARED
		return {"lines": [line.as_dict() for line in self.lines]}

	@frappe.whitelist()
	def get_deductible_vat(self):
		return self._collect("deductible")

	@frappe.whitelist()
	def get_collected_vat(self):
		return self._collect("collected")

	def _collect(self, side: str):
		"""Shared engine of ``get_deductible_vat`` / ``get_collected_vat``.

		The two used to be a 120-line copy of each other; the only differences are the account
		set, the sign of the movement and the counterpart accounts used to recover a base.
		"""
		is_deductible = side == "deductible"
		accounts = self.get_deductible_accounts() if is_deductible else self.get_collection_accounts()
		counterpart_accounts = self.get_accounts("Expense Account" if is_deductible else "Income Account")
		all_tax_accounts = self.get_all_tax_accounts()
		account_numbers = self.get_account_numbers()
		gl_entries = self.get_gl_entries(list(accounts.keys()))

		output = {
			"gl_entries": [],
			"taxable_amount": 0.0,
			"tax_amount": 0.0,
			"tax_details": defaultdict(lambda: defaultdict(lambda: defaultdict(float))),
		}

		for gl_entry in gl_entries:
			voucher_gls = []
			gl_entry["against"] = (gl_entry["against"] or "")[:140]
			gl_entry["tax_rate"] = accounts.get(gl_entry.account)
			gl_entry["tax_amount"] = (
				flt(gl_entry.get("debit")) - flt(gl_entry.get("credit"))
				if is_deductible
				else flt(gl_entry.get("credit")) - flt(gl_entry.get("debit"))
			)
			linked_entries = self.get_linked_entries(gl_entry.accounting_entry_number)

			if gl_entry.voucher_type in ("Sales Invoice", "Purchase Invoice"):
				voucher_gls = self._split_invoice_entry(gl_entry, all_tax_accounts, account_numbers)
			elif (base := self._base_from_references(gl_entry)) is not None:
				# The encaissements transfer: a Payment Entry moving the VAT of one or more
				# invoices from the suspense account to the control account.
				gl_entry["taxable_amount"] = base
				voucher_gls.append(gl_entry)
			elif len([e for e in linked_entries if e.account in accounts]) == 1 and [
				e for e in linked_entries if e.account in counterpart_accounts
			]:
				gl_entry["taxable_amount"] = sum(
					(flt(e.debit) - flt(e.credit)) if is_deductible else (flt(e.credit) - flt(e.debit))
					for e in linked_entries
					if e.account in counterpart_accounts
				)
				voucher_gls.append(gl_entry)
			else:
				gl_entry["tax_rate"] = flt(gl_entry.get("tax_rate")) or all_tax_accounts.get(
					gl_entry.get("account")
				)
				voucher_gls.append(gl_entry)

			for gl in voucher_gls:
				taxable_amount = flt(gl.get("taxable_amount"))
				tax_amount = flt(gl.get("tax_amount"))

				if taxable_amount:
					output["taxable_amount"] += taxable_amount
					output["tax_amount"] += tax_amount
					output["tax_details"][gl["account"]][gl["tax_rate"]]["taxable_amount"] += taxable_amount
					output["tax_details"][gl["account"]][gl["tax_rate"]]["tax_amount"] += tax_amount
				else:
					output["tax_details"][gl["account"]][gl["tax_rate"]]["adjustment_amount"] += tax_amount
				output["gl_entries"].append(gl)

		table = "deductible_vat" if is_deductible else "collected_vat"
		adjustments_table = "deductible_tax_adjustments" if is_deductible else "collected_tax_adjustments"
		self.set(table, [])
		self.set(adjustments_table, [])

		for gl_entry in output["gl_entries"]:
			gl_entry["vat_amount"] = gl_entry["tax_amount"]
			row = self.append(table if gl_entry.get("taxable_amount") else adjustments_table, {})
			row.update(gl_entry)

		self.append_untaxed_operations(side)

		prefix = "deductible" if is_deductible else "collected"
		self.set(f"{prefix}_taxable_amount", output["taxable_amount"])
		self.set(f"{prefix}_tax_amount", output["tax_amount"])
		self.set(f"{prefix}_tax_details", frappe.as_json(output["tax_details"]))

		# the template is a fixed path shipped with the app, not user input
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-ssti
		details = frappe.render_template(
			"erpnext/regional/doctype/france_tax_declaration_preparation/tax_details.html",
			{"details": output["tax_details"]},
		)
		self.set(f"{prefix}_details", details)
		return details

	# ------------------------------------------------------------------ operations without VAT

	def append_untaxed_operations(self, side: str) -> None:
		"""Add the invoices without VAT of one side to its detail table.

		An export, an intra-EU delivery or a purchase in franchise posts nothing on a VAT account,
		so the ledger query above never sees it; the form still wants its base (E1, E2, E3, F2,
		F6). The base is read from the invoice. The row points at the party entry of the invoice
		(receivable or payable), which is stamped like every consumed entry: a late invoice then
		rolls into the next declaration, and a declared one cannot be cancelled.
		"""
		is_deductible = side == "deductible"
		table = "deductible_vat" if is_deductible else "collected_vat"

		# the part of an invoice that did carry VAT is already in the table
		taxed_base = defaultdict(float)
		for row in self.get(table) or []:
			taxed_base[(row.voucher_type, row.voucher_no)] += flt(row.taxable_amount)

		seen = set()
		for entry in self.get_untaxed_invoice_entries(side):
			voucher = (entry.voucher_type, entry.voucher_no)
			# several party entries (payment terms): the base goes on the first, all are stamped
			base = 0.0 if voucher in seen else flt(entry.pop("base_net_total")) - taxed_base[voucher]
			entry.pop("base_net_total", None)
			seen.add(voucher)
			entry.update(
				{
					"against": (entry.get("against") or "")[:140],
					"tax_rate": 0.0,
					"taxable_amount": flt(base, 2),
					"vat_amount": 0.0,
				}
			)
			self.append(table, entry)

	def get_untaxed_invoice_entries(self, side: str) -> list[dict]:
		"""Unstamped party entries of the invoices whose Tax Category carries no VAT."""
		if not (self.company and self.period_end):
			return []

		if side == "deductible":
			doctype, party_account, classifications = (
				"Purchase Invoice",
				"credit_to",
				list(UNTAXED_PURCHASE_LINES),
			)
		else:
			doctype, party_account, classifications = (
				"Sales Invoice",
				"debit_to",
				[name for name, line in SALE_LINES.items() if line in EXONERATED_OPERATION_LINES],
			)

		categories = frappe.get_all(
			"Tax Category", filters={"vat_classification": ("in", classifications)}, pluck="name"
		)
		if not categories:
			return []

		gl_entry = frappe.qb.DocType("GL Entry")
		invoice = frappe.qb.DocType(doctype)
		query = (
			frappe.qb.from_(gl_entry)
			.join(invoice)
			.on(gl_entry.voucher_no == invoice.name)
			.where(gl_entry.voucher_type == doctype)
			.where(gl_entry.company == self.company)
			.where(gl_entry.is_cancelled == 0)
			.where(gl_entry.is_opening == "No")
			.where(gl_entry.account == invoice[party_account])
			.where(gl_entry.posting_date <= self.period_end)
			.where(self._to_declare(gl_entry))
			.where(invoice.tax_category.isin(categories))
		)
		return (
			query.select(
				gl_entry.name.as_("gl_entry"),
				gl_entry.accounting_entry_number,
				gl_entry.posting_date.as_("date"),
				gl_entry.remarks,
				gl_entry.voucher_type,
				gl_entry.voucher_no,
				gl_entry.against,
				gl_entry.account,
				gl_entry.fiscal_year,
				invoice.base_net_total,
			)
			.orderby(gl_entry.posting_date, gl_entry.name)
			.run(as_dict=True)
		)

	def _split_invoice_entry(self, gl_entry, all_tax_accounts, account_numbers):
		"""Split one invoice GL line per rate through ``item_tax_rate``, keeping adjustments."""
		voucher_gls = []
		gl_entry.setdefault("taxable_amount", 0.0)
		doc = frappe.get_doc(gl_entry.voucher_type, gl_entry.voucher_no)
		tax_amount = 0.0
		last_rate = 0.0
		is_single_fixed_vat = self._is_single_fixed_vat(doc, all_tax_accounts)

		for item in doc.get("items", []):
			for row in frappe.parse_json(item.get("item_tax_rate") or []):
				if row.get("account") == gl_entry.account or (
					row.get("account_number")
					and row.get("account_number") == account_numbers.get(gl_entry.account)
				):
					line = gl_entry.copy()
					line["tax_rate"] = flt(row.get("rate"))
					if not line["tax_rate"] and is_single_fixed_vat:
						# an amount typed by hand has no rate: it is compared with the rate of its account
						line["tax_rate"] = flt(gl_entry.tax_rate)
					last_rate = line["tax_rate"]
					line["taxable_amount"] = flt(row.get("taxable_amount"))
					line["tax_amount"] = row.get("tax_amount")

					# Handle EU withholding taxes (autoliquidation): no tax amount, only a rate.
					if not line["tax_amount"] and line["tax_rate"] != 0.0:
						line["tax_amount"] = flt(
							flt(line["taxable_amount"]) * flt(line["tax_rate"]) / 100.0, 2
						)

					tax_amount += flt(line["tax_amount"])
					line["tax_amount"] = flt(line["tax_amount"], 2)
					voucher_gls.append(line)

		if flt(gl_entry["tax_amount"], 2) != flt(tax_amount, 2):
			for tax_row in doc.get("taxes", []):
				if tax_row.account_head == gl_entry.account and tax_row.charge_type in (
					"On Previous Row Amount",
					"On Previous Row Total",
				):
					line = gl_entry.copy()
					line["tax_rate"] = last_rate or flt(all_tax_accounts.get(gl_entry.account))
					line["taxable_amount"] = flt(doc.taxes[cint(tax_row.row_id) - 1].get("base_tax_amount"))
					line["tax_amount"] = flt(flt(line["taxable_amount"]) * flt(line["tax_rate"]) / 100.0, 2)
					voucher_gls.append(line)
					tax_amount += line["tax_amount"]

		if flt(gl_entry["tax_amount"], 2) != flt(tax_amount, 2):
			line = gl_entry.copy()
			line["tax_amount"] = flt(flt(gl_entry["tax_amount"], 2) - flt(tax_amount, 2), 2)
			line["taxable_amount"] = (
				flt(line["tax_amount"] / (flt(line["tax_rate"]) / 100.0), 2) if line.get("tax_rate") else 0.0
			)
			if not voucher_gls and is_single_fixed_vat:
				# the base follows from the rate only when the invoice was taxed at that rate
				net = flt(doc.base_net_total)
				if abs(net) > abs(line["taxable_amount"]) + FIXED_VAT_TOLERANCE:
					line["taxable_amount"] = net
			voucher_gls.append(line)

		return voucher_gls

	@staticmethod
	def _is_single_fixed_vat(doc, all_tax_accounts) -> bool:
		"""A purchase whose only VAT is an amount typed by hand: its base is the net total."""
		if doc.doctype != "Purchase Invoice":
			return False
		rows = [row for row in doc.get("taxes", []) if row.account_head in all_tax_accounts]
		return len(rows) == 1 and rows[0].charge_type == "Actual"

	def _base_from_references(self, gl_entry) -> float | None:
		"""Base of an encaissements transfer, per referenced invoice.

		``get_tax_reversal_entries`` gives the total suspense VAT each referenced invoice
		carries on the suspense account paired with this control account; the invoice's base at
		that rate comes from its ``item_tax_rate``. The movement of this GL line is then a
		share of that VAT — a partial payment transfers a part of it — and the base follows the
		same share. Returns ``None`` when the entry is not such a transfer, so the caller falls
		back to the counterpart accounts and, ultimately, to ``tax / rate``.
		"""
		if gl_entry.voucher_type != "Payment Entry":
			return None

		suspense_accounts = self.get_suspense_by_control().get(gl_entry.account)
		if not suspense_accounts:
			return None

		references = frappe.get_all(
			"Payment Entry Reference",
			filters={"parent": gl_entry.voucher_no, "parenttype": "Payment Entry"},
			fields=["reference_doctype", "reference_name"],
		)

		total_base = 0.0
		total_vat = 0.0
		for reference in references:
			if reference.reference_doctype not in ("Sales Invoice", "Purchase Invoice"):
				continue
			for row in get_tax_reversal_entries(
				self.company, reference.reference_doctype, reference.reference_name, suspense_accounts
			):
				invoice_vat = abs(flt(row.get("total")))
				if not invoice_vat:
					continue
				total_vat += invoice_vat
				total_base += self._invoice_base_on_account(
					reference.reference_doctype, reference.reference_name, row.get("account")
				)

		if not total_vat or not total_base:
			return None

		return flt(total_base * abs(flt(gl_entry.get("tax_amount"))) / total_vat, 2)

	def _invoice_base_on_account(self, voucher_type: str, voucher_no: str, account: str) -> float:
		"""Sum of the ``item_tax_rate`` taxable amounts of an invoice for one tax account."""
		base = 0.0
		doc = frappe.get_cached_doc(voucher_type, voucher_no)
		for item in doc.get("items", []):
			for row in frappe.parse_json(item.get("item_tax_rate") or []):
				if row.get("account") == account:
					base += flt(row.get("taxable_amount"))
		return base

	# ------------------------------------------------------------------ CA3 lines & totals

	def get_invoice_facts(self, voucher_type: str | None, voucher_no: str | None) -> frappe._dict:
		"""``classification`` and ``is_return`` of the invoice behind a row, cached per document."""
		if voucher_type not in ("Sales Invoice", "Purchase Invoice") or not voucher_no:
			return frappe._dict(classification=None, is_return=False)

		if getattr(self, "_invoice_facts", None) is None:
			self._invoice_facts = {}

		key = (voucher_type, voucher_no)
		if key not in self._invoice_facts:
			tax_category, is_return = frappe.db.get_value(
				voucher_type, voucher_no, ["tax_category", "is_return"]
			) or (None, 0)
			self._invoice_facts[key] = frappe._dict(
				classification=(
					frappe.get_cached_value("Tax Category", tax_category, "vat_classification")
					if tax_category
					else None
				),
				is_return=bool(is_return),
			)
		return self._invoice_facts[key]

	def get_classification(self, voucher_type: str | None, voucher_no: str | None) -> str | None:
		"""``Tax Category.vat_classification`` of the invoice behind a row."""
		return self.get_invoice_facts(voucher_type, voucher_no).classification

	def aggregate_rows(self, side: str, only: set[str] | None = None) -> list[dict]:
		"""Aggregate the detail rows of one side per (account, rate, classification, direction),
		the credit notes apart: the form declares them on their own lines.

		``only`` keeps the rows of these GL entries.
		"""
		is_deductible = side == "deductible"
		tables = (
			("deductible_vat", "deductible_tax_adjustments")
			if is_deductible
			else ("collected_vat", "collected_tax_adjustments")
		)
		autoliquidation_accounts = set(self._autoliquidation_accounts(side))
		numbers = self.get_account_numbers()

		aggregated: dict[tuple, dict] = {}
		for table in tables:
			for row in self.get(table) or []:
				if only is not None and row.gl_entry not in only:
					continue
				facts = self.get_invoice_facts(row.voucher_type, row.voucher_no)
				classification = facts.classification
				# VAT collected on a purchase is VAT the buyer owes: a reverse charge, whatever
				# the account it was booked on.
				reverse_charge = row.account in autoliquidation_accounts or (
					not is_deductible and row.voucher_type == "Purchase Invoice"
				)
				# a deduction omitted on more than the previous declaration is declared on line 21
				omitted = is_deductible and not facts.is_return and self._is_omitted_deduction(row.date)
				key = (
					row.account,
					flt(row.tax_rate),
					classification,
					reverse_charge,
					facts.is_return,
					omitted,
				)
				entry = aggregated.setdefault(
					key,
					{
						"account": row.account,
						"account_number": numbers.get(row.account),
						"tax_rate": flt(row.tax_rate),
						"classification": classification,
						"autoliquidation": reverse_charge,
						"credit_note": facts.is_return,
						"line_code": LINE_21 if omitted else None,
						"taxable_amount": 0.0,
						"tax_amount": 0.0,
					},
				)
				entry["taxable_amount"] += flt(row.taxable_amount)
				entry["tax_amount"] += flt(row.vat_amount)

		return list(aggregated.values())

	def _is_omitted_deduction(self, date) -> bool:
		"""A CA12 declares every deduction of an earlier period apart (line 25)."""
		if self.is_ca12:
			return bool(date) and getdate(date) < getdate(self.period_start)
		return is_omitted_deduction(date, self.period_start, self.period_end)

	def get_credit_carried_in(self) -> float:
		"""``credit_carried_out`` of the latest submitted declaration before this period."""
		previous = self.get_previous_declaration()
		return flt(previous.credit_carried_out) if previous else 0.0

	def get_previous_declaration(self):
		"""The latest submitted declaration before this period, or ``None``."""
		if not (self.company and self.period_start):
			return None
		previous = frappe.get_all(
			DOCTYPE,
			filters={
				"company": self.company,
				"docstatus": 1,
				"period_end": ("<", self.period_start),
				"name": ("!=", self.name or ""),
			},
			fields=["name", "credit_carried_out", "declaration_type"],
			# a rectificative return is created after the return it replaces
			order_by="period_end desc, creation desc",
			limit=1,
		)
		return previous[0] if previous else None

	@staticmethod
	def is_legacy(name: str) -> bool:
		"""A return made before Dokos computed the lines of the form: it kept no credit."""
		if frappe.db.get_value(DOCTYPE, name, "declaration_type") == DECLARATION_TYPE_OPENING:
			return False
		return not frappe.db.exists(
			"VAT Declaration Line", {"parenttype": DOCTYPE, "parent": name, "parentfield": "lines"}
		)

	def get_following_declaration(self):
		"""The return filed for the period after this one, or ``None``."""
		if not (self.company and self.period_end):
			return None
		following = frappe.get_all(
			DOCTYPE,
			filters={
				"company": self.company,
				"docstatus": 1,
				"period_start": (">", self.period_end),
			},
			fields=["name", "credit_carried_in"],
			order_by="period_start asc, creation desc",
			limit=1,
		)
		return following[0] if following else None

	def get_year_start(self):
		"""Start of the accounting year of the period; 1 January without a fiscal year."""
		period_end = getdate(self.period_end)
		fiscal_year = get_fiscal_year(period_end, company=self.company, as_dict=True, raise_on_missing=False)
		if fiscal_year and fiscal_year.get("year_start_date"):
			return getdate(fiscal_year.year_start_date)
		return period_end.replace(month=1, day=1)

	def get_prior_year_omissions(self) -> float:
		"""VAT due in this return that is dated before the start of its accounting year."""
		if not self.period_end:
			return 0.0
		return get_prior_year_omissions(
			[
				{"side": side, "date": row.date, "vat_amount": row.vat_amount}
				for side, row in self.get_detail_rows()
			],
			self.get_year_start(),
		)

	def get_pending_balances(self) -> dict[str, float]:
		"""Positive balances of the 4458x accounts at the period end (acomptes already paid).

		The entry of a return clears them: they are read as they were before the entry of this
		return, and before the entries of the returns a rectificative return replaces.
		"""
		accounts = self.get_pending_tax_accounts()
		balances = {
			account: flt(get_balance_on(account, self.period_end, company=self.company))
			for account in accounts
		}
		for account, amount in self._cleared_by_return_entries(accounts).items():
			balances[account] += amount
		return {account: balance for account, balance in balances.items() if flt(balance, 2) > 0}

	def _cleared_by_return_entries(self, accounts: list[str]) -> dict[str, float]:
		names = [name for name in (*self.get_rectified_chain(), self.name) if name]
		if not (names and accounts):
			return {}
		journal_entries = frappe.get_all(
			DOCTYPE, filters={"name": ("in", names), "journal_entry": ("is", "set")}, pluck="journal_entry"
		)
		if not journal_entries:
			return {}

		from frappe.query_builder.functions import Sum

		gl_entry = frappe.qb.DocType("GL Entry")
		rows = (
			frappe.qb.from_(gl_entry)
			.select(gl_entry.account, (Sum(gl_entry.credit) - Sum(gl_entry.debit)).as_("cleared"))
			.where(gl_entry.voucher_type == "Journal Entry")
			.where(gl_entry.voucher_no.isin(journal_entries))
			.where(gl_entry.account.isin(accounts))
			.where(gl_entry.is_cancelled == 0)
			.where(gl_entry.posting_date <= self.period_end)
			.groupby(gl_entry.account)
		).run(as_dict=True)
		return {row.account: flt(row.cleared) for row in rows}

	def get_pending_deduction(self, balances: dict[str, float]) -> tuple[float, float]:
		"""``(regularisations, instalments)`` of the 4458x accounts; a CA12 declares them apart."""
		instalment_accounts = self.get_instalment_accounts() if self.is_ca12 else []
		instalments = sum(amount for account, amount in balances.items() if account in instalment_accounts)
		return sum(balances.values()) - instalments, instalments

	def get_not_yet_exigible(self) -> float:
		"""Balance of the suspense accounts at the period end. Informational only."""
		total = 0.0
		for account in self.get_suspense_accounts():
			total += abs(flt(get_balance_on(account, self.period_end, company=self.company)))
		return total

	def get_return_context(self, refund_requested: float = 0.0) -> frappe._dict:
		"""What :func:`evaluate_return` needs, from the detail tables of the declaration."""
		collected_rows = self.aggregate_rows("collected")
		deductible_rows = self.aggregate_rows("deductible")

		pending, instalments = self.get_pending_deduction(self.get_pending_balances())
		if pending:
			deductible_rows.append(
				{
					"account": None,
					"account_number": PENDING_VAT_PREFIX,
					"tax_rate": 0.0,
					"classification": None,
					"autoliquidation": False,
					"taxable_amount": 0.0,
					"tax_amount": pending,
					"line_code": LINE_21,
				}
			)

		return frappe._dict(
			declaration_type=self.declaration_type or DECLARATION_TYPE_CA3,
			period_end=self.period_end,
			collected=collected_rows,
			deductible=deductible_rows,
			untaxed_purchases=[
				row
				for row in deductible_rows
				if row.get("classification") in UNTAXED_PURCHASE_LINES and not row.get("tax_amount")
			],
			instalments=instalments,
			credit_carried_in=self.get_credit_carried_in(),
			refund_requested=flt(refund_requested),
			manual=self.get_manual_rows(),
			annex_total=get_annex_total(self),
			group_role=self.vat_group_role,
		)

	@frappe.whitelist()
	def compute_totals(self):
		"""Freeze the declaration: totals, refund policy, CA3 lines, controls and the late-entry count."""
		context = self.get_return_context()

		# The form computes the totals, in whole euros. The refund policy needs the credit first;
		# the refund then changes the credit carried forward.
		result = evaluate_return(context)
		values, lines = result.amounts, result.lines
		settings = get_settings(self.company)
		if (
			values[lines.credit]
			and not is_member(self.vat_group_role)
			and settings.vat_refund_policy == REFUND_POLICY_REQUEST
			and values[lines.credit] >= flt(settings.vat_refund_threshold)
		):
			context.refund_requested = values[lines.credit]
			result = evaluate_return(context)
			values = result.amounts

		self.collected_total = values[lines.gross]
		self.deductible_total = values[lines.deductible]
		self.credit_carried_in = values[lines.credit_in]
		self.net_due = values[lines.net_due]
		self.credit_carried_out = values[lines.credit_out]
		self.refund_requested = values[lines.refund]
		self.credit_transferred = 0 if self.is_ca12 else values[LINE_AA]
		self.paid_by_group = 0 if self.is_ca12 else values[LINE_AB]
		if self.refund_requested and not self.refund_bank_account:
			self.refund_bank_account = settings.get("vat_payment_bank_account")
		self.amount_to_pay = self.get_amount_left_to_pay(values[lines.to_pay])
		self.millesime = self.get_form().millesime
		# box 0010: no amount at all on the form
		self.nil_return = int(not any(values.values()))
		self.not_yet_exigible_total = flt(self.get_not_yet_exigible(), 2)
		self.set_late_entries()
		self.payment_due_date = self.compute_due_date()

		self.set("lines", build_lines(context))
		self.set_controls(result)
		return self.lines

	def get_amount_left_to_pay(self, amount: float) -> float:
		"""The total to pay; for a rectificative return, less the total of the rectified one."""
		rectified = self.get_rectified()
		if not rectified:
			return amount
		to_pay = get_return_lines(rectified.declaration_type).to_pay
		declared = next((flt(row.tax_amount) for row in rectified.lines if row.line_code == to_pay), None)
		if declared is None:
			# nothing to pay, or a CA12 computed before its lines were those of the form
			declared = flt(rectified.amount_to_pay)
		return max(flt(amount - declared, 2), 0.0)

	def set_controls(self, result=None):
		"""Run the controls and keep their results on the declaration.

		The controls follow the forms of the CA3 and the CA12; the other types have none.
		"""
		if (self.declaration_type or DECLARATION_TYPE_CA3) not in (
			DECLARATION_TYPE_CA3,
			DECLARATION_TYPE_CA12,
		):
			self.controls = None
			return
		result = result or evaluate_return(self.get_return_context(self.refund_requested))
		self.controls = frappe.as_json(run_controls(self, result), indent=None)

	def get_detail_rows(self):
		"""``(side, row)`` for every consumed row of the declaration."""
		for side, tables in (
			(SIDE_COLLECTED, ("collected_vat", "collected_tax_adjustments")),
			(SIDE_DEDUCTIBLE, ("deductible_vat", "deductible_tax_adjustments")),
		):
			for table in tables:
				for row in self.get(table) or []:
					yield side, row

	def set_late_entries(self):
		"""Group the entries dated before the period, and write their mention for the DGFiP.

		They are the leftovers of the declared periods: vouchers posted, or dated, after their
		declaration. They are in the lines of this declaration; the group shows them apart.
		"""
		self.late_entries = None
		self.late_entries_count = 0
		if not (self.period_start and self.period_end):
			return

		period_start = getdate(self.period_start)
		numbers = self.get_account_numbers()
		late_rows = [
			{
				"side": side,
				"date": row.date,
				"tax_rate": row.tax_rate,
				"taxable_amount": row.taxable_amount,
				"vat_amount": row.vat_amount,
				"account_number": numbers.get(row.account),
			}
			for side, row in self.get_detail_rows()
			if row.date and getdate(row.date) < period_start
		]
		self.late_entries_count = len(late_rows)
		if not late_rows:
			return

		groups = group_late_entries(late_rows, self.period_start, self.period_end)
		if self.is_ca12:
			for group in groups:
				group["line_code"] = LATE_LINES.get(group["line_code"])
		self.late_entries = frappe.as_json(
			{"groups": groups, "correspondence": build_correspondence(groups)}, indent=None
		)

	# ------------------------------------------------------------------ rectificative returns

	@frappe.whitelist()
	def make_rectificative_returns(self):
		"""Draft the rectificative return of each period that holds VAT due of an earlier year.

		Once a rectificative return is declared, its entries leave this return at the next
		Prepare. A date that no return covers has nothing to rectify: its period is still to
		declare, with an ordinary return.
		"""
		self.check_permission("write")
		year_start = self.get_year_start()
		dates = sorted(
			{
				getdate(row.date)
				for side, row in self.get_detail_rows()
				if side == SIDE_COLLECTED
				and row.date
				and flt(row.vat_amount)
				and getdate(row.date) < year_start
			}
		)

		returns, not_declared = [], []
		for date in dates:
			rectified = self.get_declaration_of(date)
			if not rectified:
				label = formatdate(date, "MM-yyyy")
				if label not in not_declared:
					not_declared.append(label)
				continue
			draft = frappe.db.get_value(DOCTYPE, {"rectifies": rectified, "docstatus": 0}, "name")
			name = draft or make_rectificative_return(rectified).name
			if name not in returns:
				returns.append(name)
		return {"returns": returns, "not_declared": not_declared}

	def get_declaration_of(self, date) -> str | None:
		"""The last return filed for the period of ``date``: the one a rectificative replaces."""
		names = frappe.get_all(
			DOCTYPE,
			filters={
				"company": self.company,
				"docstatus": 1,
				"declaration_type": DECLARATION_TYPE_CA3,
				"period_start": ("<=", date),
				"period_end": (">=", date),
				"name": ("!=", self.name or ""),
			},
			order_by="creation desc",
			pluck="name",
			limit=1,
		)
		return names[0] if names else None

	# ------------------------------------------------------------------ GL stamping

	def consumed_gl_entries(self) -> list[str]:
		return [
			row.gl_entry
			for table in (
				"collected_vat",
				"deductible_vat",
				"collected_tax_adjustments",
				"deductible_tax_adjustments",
			)
			for row in (self.get(table) or [])
			if row.gl_entry
		]

	def stamp_gl_entries(self):
		"""Mark the consumed GL entries that no return declared yet as declared by this document."""
		names = self.consumed_gl_entries()
		if not names:
			return
		gl_entry = frappe.qb.DocType("GL Entry")
		for batch in create_batch(names, 500):
			(
				frappe.qb.update(gl_entry)
				.set(gl_entry.vat_declaration, self.name)
				.where(gl_entry.name.isin(batch))
				# an entry of a rectified return stays the entry of that return
				.where(gl_entry.vat_declaration.isnull())
			).run()

	def clear_gl_entry_stamps(self):
		gl_entry = frappe.qb.DocType("GL Entry")
		(
			frappe.qb.update(gl_entry)
			.set(gl_entry.vat_declaration, None)
			.where(gl_entry.vat_declaration == self.name)
		).run()

	# ------------------------------------------------------------------ accounting follow-through

	def get_journal_entry_template(self, key: str):
		"""The seeded Journal Entry Template of ``key`` for this company, or ``None``.

		Templates are named ``"<translated title> - <abbr>"``; the title is frozen in the
		language active when the France setup ran, so both the current translation and the
		untranslated title are tried before giving up.
		"""
		from erpnext.regional.france.journal_entry_templates import (
			get_default_journal_entry_templates,
		)

		spec = next((s for s in get_default_journal_entry_templates() if s["key"] == key), None)
		if not spec:
			return None

		abbr = frappe.get_cached_value("Company", self.company, "abbr")
		candidates = [f"{spec['title']} - {abbr}"]
		untranslated = {"vat_return": "VAT Return", "vat_payment": "VAT Payment"}.get(key)
		if untranslated:
			candidates.append(f"{untranslated} - {abbr}")

		for candidate in candidates:
			if frappe.db.exists("Journal Entry Template", candidate):
				return frappe.get_cached_doc("Journal Entry Template", candidate)
		return None

	def get_clearing_amounts(self) -> dict[str, float]:
		"""``account -> signed amount`` of the clearing entry (positive = debit).

		Collected control accounts are debited and deductible ones credited with exactly what
		the ledger holds, which includes the autoliquidation pairs ``4452 D / 445662 C`` and
		``445718 D / 445663 C`` — they are ordinary members of the collected and deductible
		sets, so they clear like any other account.

		The other side is what was *declared*, in whole euros: the VAT to pay on the payable
		account, the credit on the credit account. The payment then clears the payable account
		to the cent. The cents between the ledger and the declared amounts go to a rounding
		account.

		A rectificative return books the difference with the return it rectifies: the entries
		that return did not have, and the change of each declared amount.
		"""
		if self.is_opening:
			return self.get_opening_clearing_amounts()

		rectified = self.get_rectified()
		amounts: dict[str, float] = defaultdict(float)

		own = self.get_own_gl_entries() if rectified else None
		for row in self.aggregate_rows("collected", only=own):
			if row["account"]:
				amounts[row["account"]] += flt(row["tax_amount"])
		for row in self.aggregate_rows("deductible", only=own):
			if row["account"]:
				amounts[row["account"]] -= flt(row["tax_amount"])

		for account, amount in self.get_manual_amounts().items():
			amounts[account] += amount
		# the taxes of the annex 3310-A: their accounts are debited, line 29 is owed on 44551
		for account, amount in get_annex_amounts(self).items():
			amounts[account] += amount

		payable_account = self._single_account(ROLE_PAYABLE, _("VAT payable account (44551)"))
		# A company whose chart has no 44567 ledger settles its credit on the payable account —
		# the net position is the same, and the accountant can add the 44567 role later.
		credit_account = self._optional_account(ROLE_CREDIT) or payable_account
		# the refund requested waits on 44583 until the DGFiP pays it
		refund_account = self._optional_account(ROLE_REFUND) or credit_account

		# The credit carried in was debited on 44567 by the previous declaration: use it.
		amounts[credit_account] -= flt(self.credit_carried_in)
		amounts[credit_account] += flt(self.credit_carried_out)
		amounts[refund_account] += flt(self.refund_requested)
		# a member of a consolidated payment group settles with the head of the group, not the DGFiP
		amounts[payable_account] -= flt(self.net_due) + get_annex_total(self) - flt(self.paid_by_group)
		group_account = get_settings(self.company).get("vat_group_account")
		for account, amount in get_group_amounts(self, group_account).items():
			amounts[account] += amount

		if rectified:
			# take off what the rectified return booked on the same accounts
			for account, amount in rectified.get_manual_amounts().items():
				amounts[account] -= amount
			for account, amount in get_annex_amounts(rectified).items():
				amounts[account] -= amount
			amounts[credit_account] += flt(rectified.credit_carried_in)
			amounts[credit_account] -= flt(rectified.credit_carried_out)
			amounts[refund_account] -= flt(rectified.refund_requested)
			amounts[payable_account] += (
				flt(rectified.net_due) + get_annex_total(rectified) - flt(rectified.paid_by_group)
			)
			for account, amount in get_group_amounts(rectified, group_account).items():
				amounts[account] -= amount
		else:
			# the instalments and regularisations deducted on line 21 leave their 4458x account
			for account, balance in self.get_pending_balances().items():
				amounts[account] -= balance

		difference = flt(sum(amounts.values()), 2)
		if abs(difference) > MAX_ROUNDING_DIFFERENCE:
			frappe.throw(
				_(
					"The VAT accounts and the declared amounts differ by {0}: this is more than the rounding of the declaration can explain. Check the declaration before booking it."
				).format(frappe.bold(fmt_money(abs(difference), currency=self.get_currency())))
			)
		if difference:
			# a debit left over is a gain (the declared VAT is lower than the ledger), a credit a loss
			amounts[self.get_rounding_account(gain=difference > 0) or payable_account] -= difference

		return {account: flt(amount, 2) for account, amount in amounts.items() if flt(amount, 2)}

	def get_opening_clearing_amounts(self) -> dict[str, float]:
		"""``account -> signed amount`` of the entry that clears the history (positive = debit).

		Each VAT account is cleared of the balance the stamped history leaves on it. The other
		side is the net: VAT still due goes to the payable account, a VAT credit to the credit
		account, and less than one euro to a rounding account.
		"""
		amounts: dict[str, float] = defaultdict(float)
		for account, balance in get_residual_balances(self).items():
			amounts[account] -= balance

		net = flt(sum(amounts.values()), 2)
		if net:
			payable_account = self._single_account(ROLE_PAYABLE, _("VAT payable account (44551)"))
			if abs(net) < 1:
				target = self.get_rounding_account(gain=net > 0) or payable_account
			elif net > 0:
				target = payable_account
			else:
				target = self._optional_account(ROLE_CREDIT) or payable_account
			amounts[target] -= net

		return {account: flt(amount, 2) for account, amount in amounts.items() if flt(amount, 2)}

	def get_own_gl_entries(self) -> set[str]:
		"""The GL entries this return declared itself, without those of the returns it replaces."""
		return set(frappe.get_all("GL Entry", filters={"vat_declaration": self.name}, pluck="name"))

	def get_manual_amounts(self) -> dict[str, float]:
		"""``account -> signed amount`` of the manual VAT amounts (positive = debit).

		A manual VAT amount has no entry in the ledger: its account books it in the return
		entry. VAT due is a debit (the charge of a regularisation), deductible VAT a credit.
		"""
		amounts: dict[str, float] = defaultdict(float)
		form = self.get_form()
		for row in self.manual_lines:
			if row.source == SOURCE_PREFILLED or not flt(row.tax_amount) or is_annex_row(row):
				continue
			box = form.get(f"{row.line_code}-tax") or form.get(row.line_code)
			if not manual_line_needs_account(box):
				continue
			if not row.account:
				frappe.throw(
					_(
						"Manual lines, row #{0}: set the account of line {1} to book its amount in the VAT return entry."
					).format(row.idx, frappe.bold(row.line_code))
				)
			amounts[row.account] += get_manual_sign(box) * flt(row.tax_amount)
		return amounts

	def get_currency(self) -> str:
		return frappe.get_cached_value("Company", self.company, "default_currency")

	def get_rounding_account(self, gain: bool) -> str | None:
		"""Account of the rounding difference of the declaration.

		The PCG books a rounding gain on 7580 and a loss on 6580 (autres produits / charges
		divers de gestion courante); a chart without them uses the round-off account of the
		company. ``None`` when the company has neither: the cents then stay on the payable
		account, as before the declaration was rounded.
		"""
		account = frappe.db.get_value(
			"Account",
			{
				"company": self.company,
				"is_group": 0,
				"disabled": 0,
				"account_number": ("like", f"{ROUNDING_GAIN_PREFIX if gain else ROUNDING_LOSS_PREFIX}%"),
			},
			"name",
			order_by="account_number asc",
		)
		return account or frappe.get_cached_value("Company", self.company, "round_off_account")

	def _optional_account(self, role: str) -> str | None:
		accounts = self.vat_account_map.get(role) or []
		return accounts[0] if accounts else None

	def _single_account(self, role: str, label: str) -> str:
		if account := self._optional_account(role):
			return account
		frappe.throw(
			_("No account carries the role {0} on company {1}. Set it up on the VAT accounts table.").format(
				frappe.bold(label), frappe.bold(self.company)
			)
		)

	@frappe.whitelist()
	def make_return_journal_entry(self):
		"""Draft the clearing Journal Entry of the declaration, from the ``vat_return`` template."""
		if self.docstatus != 1:
			frappe.throw(_("Submit the declaration before booking the VAT return."))
		if self.journal_entry and frappe.db.exists("Journal Entry", self.journal_entry):
			frappe.throw(
				_("The VAT return is already booked in {0}.").format(frappe.bold(self.journal_entry))
			)

		amounts = self.get_clearing_amounts()
		if not amounts:
			frappe.throw(
				_("There is nothing to clear: the declared history leaves no balance on the VAT accounts.")
				if self.is_opening
				else _("There is nothing to book: the declaration carries no amount.")
			)

		template = self.get_journal_entry_template(VAT_RETURN_TEMPLATE_KEY)
		journal_entry = frappe.new_doc("Journal Entry")
		journal_entry.company = self.company
		journal_entry.posting_date = self.period_end
		journal_entry.voucher_type = "Journal Entry"
		journal_entry.user_remark = (
			_("Rectificative VAT return {0}, rectifies {1}").format(self.name, self.rectifies)
			if self.is_rectificative
			else _("VAT return {0}").format(self.name)
		)
		if self.is_opening:
			# the history is closed: the entry is dated in the first open period
			journal_entry.posting_date = add_days(self.period_end, 1)
			journal_entry.user_remark = _("VAT take-over {0}: clearing of the VAT accounts at {1}").format(
				self.name, formatdate(self.period_end)
			)
		if template:
			journal_entry.from_template = template.name
			journal_entry.accounting_journal = template.accounting_journal

		for account, amount in amounts.items():
			journal_entry.append(
				"accounts",
				{
					"account": account,
					"debit_in_account_currency": amount if amount > 0 else 0,
					"credit_in_account_currency": -amount if amount < 0 else 0,
				},
			)

		journal_entry.insert()
		self.db_set("journal_entry", journal_entry.name)
		return journal_entry.name

	@frappe.whitelist()
	def make_payment_entry(self, bank_account: str | None = None):
		"""Draft the Bank Entry that settles the VAT payable, from the ``vat_payment`` template."""
		if self.docstatus != 1:
			frappe.throw(_("Submit the declaration before recording its payment."))
		if flt(self.amount_to_pay) <= 0:
			frappe.throw(_("This declaration has nothing to pay."))
		if self.payment_voucher and frappe.db.exists(self.payment_voucher_type, self.payment_voucher):
			frappe.throw(
				_("The payment is already recorded in {0}.").format(frappe.bold(self.payment_voucher))
			)

		template = self.get_journal_entry_template(VAT_PAYMENT_TEMPLATE_KEY)
		bank_account = bank_account or self._default_bank_account(template)
		if not bank_account:
			frappe.throw(_("Set a default bank account on company {0}.").format(frappe.bold(self.company)))

		journal_entry = frappe.new_doc("Journal Entry")
		journal_entry.company = self.company
		journal_entry.posting_date = self.payment_due_date or self.due_date
		journal_entry.voucher_type = "Bank Entry"
		journal_entry.user_remark = _("VAT payment {0}").format(self.name)
		if template:
			journal_entry.from_template = template.name
			journal_entry.accounting_journal = template.accounting_journal

		journal_entry.append(
			"accounts",
			{
				"account": self._single_account(ROLE_PAYABLE, _("VAT payable account (44551)")),
				"debit_in_account_currency": flt(self.amount_to_pay),
			},
		)
		journal_entry.append(
			"accounts",
			{"account": bank_account, "credit_in_account_currency": flt(self.amount_to_pay)},
		)
		journal_entry.insert()

		self.db_set("payment_voucher_type", "Journal Entry")
		self.db_set("payment_voucher", journal_entry.name)
		return journal_entry.name

	def _default_bank_account(self, template) -> str | None:
		if account := frappe.get_cached_value("Company", self.company, "default_bank_account"):
			return account
		if template:
			for row in template.accounts:
				if frappe.get_cached_value("Account", row.account, "account_type") == "Bank":
					return row.account
		return frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Bank", "is_group": 0}, "name"
		)

	@frappe.whitelist()
	def mark_paid(
		self,
		voucher_type: str | None = None,
		voucher_no: str | None = None,
		bank_transaction: str | None = None,
	):
		"""Close the declaration once the DGFiP debit is on the ledger."""
		if self.docstatus != 1:
			frappe.throw(_("Only a submitted declaration can be marked as paid."))

		values = {"status": STATUS_PAID}
		if voucher_type and voucher_no:
			values["payment_voucher_type"] = voucher_type
			values["payment_voucher"] = voucher_no
		if bank_transaction:
			values["bank_transaction"] = bank_transaction

		for fieldname, value in values.items():
			self.db_set(fieldname, value)
		return self.status

	# ------------------------------------------------------------------ summary (kept)

	@frappe.whitelist()
	def get_summary(self):
		collection = frappe.parse_json(self.collected_tax_details) or {}
		deductions = frappe.parse_json(self.deductible_tax_details) or {}

		summary = []
		default_currency = frappe.get_cached_value("Company", self.company, "default_currency")
		collection_total_taxable = 0.0
		collection_total_tax = 0.0
		collection_adjustment_amount = 0.0
		for account in collection:
			for rate, values in collection[account].items():
				collection_total_taxable += flt(values.get("taxable_amount"))
				collection_total_tax += flt(values.get("tax_amount"))
				collection_adjustment_amount += flt(values.get("adjustment_amount"))
				summary.append(
					{
						"account": account,
						"tax_rate": f"{rate} %",
						"taxable_amount": fmt_money(values.get("taxable_amount"), currency=default_currency),
						"tax_amount": fmt_money(values.get("tax_amount"), currency=default_currency),
						"adjustment_amount": fmt_money(
							values.get("adjustment_amount"), currency=default_currency
						),
					}
				)

		summary.append(
			{
				"account": _("Total Collected"),
				"tax_rate": "",
				"taxable_amount": fmt_money(collection_total_taxable, currency=default_currency),
				"tax_amount": fmt_money(collection_total_tax, currency=default_currency),
				"adjustment_amount": fmt_money(collection_adjustment_amount, currency=default_currency),
				"bold": 1,
			}
		)
		summary.append({})
		deductions_total_taxable = 0.0
		deductions_total_tax = 0.0
		deductions_adjustment_amount = 0.0
		for account in deductions:
			for rate, values in deductions[account].items():
				deductions_total_taxable += flt(values.get("taxable_amount"))
				deductions_total_tax += flt(values.get("tax_amount"))
				deductions_adjustment_amount += flt(values.get("adjustment_amount"))
				summary.append(
					{
						"account": account,
						"tax_rate": f"{rate} %",
						"taxable_amount": fmt_money(values.get("taxable_amount"), currency=default_currency),
						"tax_amount": fmt_money(values.get("tax_amount"), currency=default_currency),
						"adjustment_amount": fmt_money(
							values.get("adjustment_amount"), currency=default_currency
						),
					}
				)

		# @dokos: the pending 4458x accounts come from the Company VAT account roles now,
		# not from `account_type = "Payable"`, which the PCG-2025 chart no longer sets.
		for account, balance in self.get_pending_balances().items():
			deductions_total_tax += flt(balance)
			summary.append(
				{
					"account": account,
					"tax_rate": "",
					"tax_amount": fmt_money(balance, currency=default_currency),
					"adjustment_amount": "",
				}
			)

		summary.append(
			{
				"account": _("Total Deductible"),
				"tax_rate": "",
				"taxable_amount": fmt_money(deductions_total_taxable, currency=default_currency),
				"tax_amount": fmt_money(deductions_total_tax, currency=default_currency),
				"adjustment_amount": fmt_money(deductions_adjustment_amount, currency=default_currency),
				"bold": 1,
			}
		)

		summary.append({})
		summary.append(
			{
				"account": _("Balance"),
				"taxable_amount": "",
				"tax_rate": "",
				"tax_amount": fmt_money(
					flt(collection_total_tax) - flt(deductions_total_tax), currency=default_currency
				),
				"adjustment_amount": fmt_money(
					flt(collection_adjustment_amount) - flt(deductions_adjustment_amount),
					currency=default_currency,
				),
				"bold": 1,
			}
		)

		return {"columns": self.get_columns(), "data": summary}

	@staticmethod
	def get_columns():
		return [
			{
				"id": "account",
				"name": _("Account"),
				"editable": 0,
				"resizable": 0,
				"sortable": 0,
				"focusable": 0,
				"dropdown": 0,
				"width": 500,
			},
			{
				"id": "tax_rate",
				"name": _("Tax Rate"),
				"editable": 0,
				"resizable": 0,
				"sortable": 0,
				"focusable": 0,
				"dropdown": 0,
				"width": 150,
			},
			{
				"id": "taxable_amount",
				"name": _("Taxable Amount"),
				"editable": 0,
				"resizable": 0,
				"sortable": 0,
				"focusable": 0,
				"dropdown": 0,
				"width": 200,
			},
			{
				"id": "tax_amount",
				"name": _("Tax Amount"),
				"editable": 0,
				"resizable": 0,
				"sortable": 0,
				"focusable": 0,
				"dropdown": 0,
				"width": 200,
			},
			{
				"id": "adjustment_amount",
				"name": _("Adjustments Amount"),
				"editable": 0,
				"resizable": 0,
				"sortable": 0,
				"focusable": 0,
				"dropdown": 0,
				"width": 200,
			},
		]


# ---------------------------------------------------------------------------------------
# @dokos: module-level helpers used from outside the document
# ---------------------------------------------------------------------------------------


@frappe.whitelist()
def make_rectificative_return(name: str):
	"""Draft the rectificative return of a declared return: same period, same manual lines."""
	rectified = frappe.get_doc(DOCTYPE, name)
	rectified.check_permission("read")
	if rectified.is_opening:
		frappe.throw(_("The VAT take-over is not a return: it cannot be rectified."))
	frappe.has_permission(DOCTYPE, "create", throw=True)
	declaration = frappe.new_doc(DOCTYPE)
	declaration.update(
		{
			"company": rectified.company,
			"period_start": rectified.period_start,
			"period_end": rectified.period_end,
			"declaration_type": rectified.declaration_type,
			"regime": rectified.regime,
			"periodicity": rectified.periodicity,
			"exigibility": rectified.exigibility,
			"is_rectificative": 1,
			"rectifies": rectified.name,
			"title": _("Rectificative VAT Declaration") + f" {rectified.period_start}",
			"correspondence": rectified.correspondence,
			"express_mention": rectified.express_mention,
		}
	)
	for row in rectified.manual_lines:
		declaration.append(
			"manual_lines",
			{
				"line_code": row.line_code,
				"label": row.label,
				"base_amount": row.base_amount,
				"tax_amount": row.tax_amount,
				"source": row.source,
				"account": row.account,
			},
		)
	declaration.insert()
	return declaration


def get_declared_vat_declaration(voucher_type: str, voucher_no: str) -> str | None:
	"""The declaration that already declared the VAT of a voucher, or ``None``. One index read."""
	return frappe.db.get_value(
		"GL Entry",
		{
			"voucher_type": voucher_type,
			"voucher_no": voucher_no,
			"is_cancelled": 0,
			"vat_declaration": ("is", "set"),
		},
		"vat_declaration",
	)


def check_vat_declaration_before_cancel(voucher_type: str, voucher_no: str) -> None:
	"""Refuse to cancel a voucher whose VAT has already been declared.

	Dokos runs with the immutable ledger disabled, so cancelling flags both the original and
	its reversal ``is_cancelled = 1`` and the declared VAT would silently vanish from the
	ledger while the CA3 filed with the DGFiP still carries it. The French rule for a submitted
	invoice is a credit note, not a cancellation. An Accounts Manager can still force it
	through :func:`cancel_with_declared_vat`, which books the reversal *live*.
	"""
	if frappe.flags.allow_declared_vat_cancellation:
		return
	if not (voucher_type and voucher_no):
		return

	declaration = get_declared_vat_declaration(voucher_type, voucher_no)
	if not declaration:
		return

	frappe.throw(
		_(
			"The VAT of {0} {1} has already been declared in {2}. Issue a credit note or a "
			"reversing entry instead of cancelling it."
		).format(_(voucher_type), frappe.bold(voucher_no), frappe.bold(declaration)),
		title=_("VAT already declared"),
	)


@frappe.whitelist()
def cancel_with_declared_vat(voucher_type: str, voucher_no: str):
	"""Cancel a voucher whose VAT is declared, booking its reversal live.

	Reserved to the Accounts Manager. The reversal entries are written with ``is_cancelled =
	0`` and today's posting date, so the next declaration picks them up as a regularisation;
	the original keeps its ``vat_declaration`` stamp as the audit trail of what was filed.
	"""
	if "Accounts Manager" not in frappe.get_roles():
		frappe.throw(
			_("Only an Accounts Manager can cancel a voucher whose VAT has already been declared."),
			frappe.PermissionError,
		)

	doc = frappe.get_doc(voucher_type, voucher_no)
	doc.check_permission("cancel")

	frappe.flags.allow_declared_vat_cancellation = True
	try:
		doc.cancel()
	finally:
		frappe.flags.allow_declared_vat_cancellation = False

	return doc.name


def stamp_vat_return_journal_entry(doc, method=None):
	"""``Journal Entry.on_submit`` hook: stamp the entries a declaration generated itself.

	The clearing entry (``4457 D / 4456 C / 44551 C``) and the payment entry are posted *on the
	control accounts*, so without this the next declaration would pick them up and cancel the
	period out. They are stamped with the declaration that created them the moment they hit the
	ledger, and are therefore never candidates.
	"""
	if frappe.get_cached_value("Company", doc.company, "country") != "France":
		return

	return_of = frappe.db.get_value(
		"France Tax Declaration Preparation",
		{"journal_entry": doc.name, "docstatus": 1},
		"name",
	)
	declaration = return_of or frappe.db.get_value(
		"France Tax Declaration Preparation",
		{"payment_voucher": doc.name, "payment_voucher_type": "Journal Entry", "docstatus": 1},
		"name",
	)
	if not declaration:
		return

	gl_entry = frappe.qb.DocType("GL Entry")
	(
		frappe.qb.update(gl_entry)
		.set(gl_entry.vat_declaration, declaration)
		.where((gl_entry.voucher_type == "Journal Entry") & (gl_entry.voucher_no == doc.name))
	).run()

	if return_of:
		# the return entry is the last entry of the period: a hard lock can now freeze it
		freeze_declared_period(frappe.get_doc("France Tax Declaration Preparation", return_of))


def link_bank_transaction_to_vat_declaration(doc) -> str | None:
	"""Mark the VAT declaration a reconciled bank withdrawal settles as Paid.

	    Called from the cash flow allocation of a Bank Transaction (the single place every
	    reconciliation goes through). Two ways in, in order:

	1. one of the reconciled vouchers **is** a declaration's payment voucher;
	2. the transaction description parses as a DGFiP VAT debit (``DGFIP TVA-022025-3310CA3``)
	   whose period has a *Declared* declaration and whose amount matches ``amount_to_pay``.

	    Returns the declaration name when one was closed, else ``None``.
	"""
	if doc.docstatus != 1 or not doc.company:
		return None
	if frappe.get_cached_value("Company", doc.company, "country") != "France":
		return None

	withdrawal = flt(doc.get("debit") or doc.get("withdrawal"))
	if withdrawal <= 0:
		return None

	for payment in doc.get("payment_entries") or []:
		declaration = frappe.db.get_value(
			"France Tax Declaration Preparation",
			{
				"company": doc.company,
				"docstatus": 1,
				"payment_voucher_type": payment.payment_document,
				"payment_voucher": payment.payment_entry,
			},
			"name",
		)
		if declaration:
			return _close_declaration(declaration, payment.payment_document, payment.payment_entry, doc.name)

	from erpnext.regional.france.dgfip_labels import match_vat_declaration_payment

	declaration = match_vat_declaration_payment(doc.company, doc.description, withdrawal)
	if declaration:
		return _close_declaration(declaration, None, None, doc.name)

	return None


def _close_declaration(name, voucher_type, voucher_no, bank_transaction) -> str | None:
	if frappe.db.get_value("France Tax Declaration Preparation", name, "status") == STATUS_PAID:
		return None
	frappe.get_doc("France Tax Declaration Preparation", name).mark_paid(
		voucher_type=voucher_type, voucher_no=voucher_no, bank_transaction=bank_transaction
	)
	return name
