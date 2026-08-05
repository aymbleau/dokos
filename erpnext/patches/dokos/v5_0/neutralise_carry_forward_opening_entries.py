# @dokos
import frappe
from frappe.utils import now

from erpnext.regional.france.setup import make_custom_fields

#: Neutralising these can touch a lot of rows on a site with several closed exercices.
BATCH_SIZE = 500


def execute():
	"""Neutralise the physical à-nouveau GL entries this fork used to post at period closing.

	``generate_carry_forward_entry`` copied the balance-sheet closing entries and re-posted
	them on the first day of the next exercice. Because the Period Closing Voucher only
	zeroes profit-and-loss accounts, that added a second copy of every balance-sheet balance
	on top of the movements that produced it — masked in the Trial Balance and the financial
	statements, which exclude ``voucher_type = 'Period Closing Voucher'``, but doubling the
	opening balances in the General Ledger report, which does not.

	The à-nouveaux are now derived from the ledger at export time
	(:mod:`erpnext.regional.france.opening_balances`), so these rows have no purpose left.

	Supersedes ``cancel_incorrect_carry_forward_opening_entries``, which is already recorded
	on sites that ran it and so cannot be amended in place. Two things differ:

	* it is not restricted to companies whose country is currently France — a company set up
	  as French and later changed still carries the rows, and no other company ever had them,
	  so dropping the restriction is a no-op everywhere else;
	* it works in batches rather than loading every affected name at once.

	``is_cancelled = 1`` is the ERPNext idiom for neutralising a GL row and every consumer
	honours it. Posting contra entries instead would put junk in the FEC of whatever year
	they landed in.
	"""
	gle = frappe.qb.DocType("GL Entry")

	# Genuine closing entries are always is_opening='No' (PeriodClosingVoucher.get_gle_for_*),
	# so this pair can never match a legitimate row.
	def _selector(query):
		return query.where(
			(gle.voucher_type == "Period Closing Voucher")
			& (gle.is_opening == "Yes")
			& (gle.is_cancelled == 0)
		)

	total = 0
	while True:
		names = _selector(frappe.qb.from_(gle).select(gle.name)).limit(BATCH_SIZE).run(pluck="name")
		if not names:
			break

		(
			frappe.qb.update(gle)
			.set(gle.is_cancelled, 1)
			.set(gle.modified, now())
			.where(gle.name.isin(names))
		).run()
		frappe.db.commit()  # nosemgrep: keeps the batch loop from replaying work after a timeout
		total += len(names)

	_neutralise_payment_ledger_entries()
	_migrate_opening_journal()

	if total:
		frappe.logger().info(
			f"[France compliance] Neutralised {total} carry-forward opening GL entries. "
			"À-nouveaux are now derived from the ledger at FEC export time."
		)


def _neutralise_payment_ledger_entries():
	"""Cancel any Payment Ledger Entry the carry-forward postings produced.

	The closing entries carry no party so this is normally empty, but a customised closing
	account could have been a Receivable, in which case the outstanding amounts are doubled
	in the same way the ledger was.
	"""
	ple = frappe.qb.DocType("Payment Ledger Entry")

	count = frappe.db.count("Payment Ledger Entry", {"voucher_type": "Period Closing Voucher", "delinked": 0})
	if not count:
		return

	(
		frappe.qb.update(ple)
		.set(ple.delinked, 1)
		.set(ple.modified, now())
		.where((ple.voucher_type == "Period Closing Voucher") & (ple.delinked == 0))
	).run()

	frappe.logger().info(f"[France compliance] Delinked {count} carry-forward Payment Ledger Entries.")


def _migrate_opening_journal():
	"""Carry ``Period Closing Voucher.accounting_journal_for_opening_entry`` over to Company.

	The field is gone from the voucher: the à-nouveau block has to exist for a company that
	never closes a period, so the journal cannot be pinned on a closing. Whatever a site had
	configured becomes ``Company.fec_opening_journal``.
	"""
	if not frappe.db.has_column("Period Closing Voucher", "accounting_journal_for_opening_entry"):
		return

	if not frappe.get_all("Company", filters={"country": "France"}, limit=1):
		return

	# The destination is a France custom field; on an existing site the regional setup may
	# not have run since it was added.
	make_custom_fields()

	pcv = frappe.qb.DocType("Period Closing Voucher")
	rows = (
		frappe.qb.from_(pcv)
		.select(pcv.company, pcv.accounting_journal_for_opening_entry)
		.where(pcv.accounting_journal_for_opening_entry.isnotnull())
		.orderby(pcv.period_end_date)
	).run(as_dict=True)

	for row in rows:
		if not frappe.db.get_value("Company", row.company, "fec_opening_journal"):
			frappe.db.set_value(
				"Company",
				row.company,
				"fec_opening_journal",
				row.accounting_journal_for_opening_entry,
				update_modified=False,
			)
