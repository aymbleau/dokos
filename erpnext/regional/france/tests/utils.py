import frappe


def clear_france_regional_settings():
	frappe.flags.country = None
	frappe.delete_doc("Custom Field", "Company-siren_number", ignore_missing=True)


# @dokos
def post_gl_entries(
	company,
	lines,
	posting_date,
	*,
	accounting_journal=None,
	voucher_type="Journal Entry",
	voucher_no=None,
	is_opening="No",
	cost_center=None,
):
	"""Post a balanced set of GL entries directly, standing in for a voucher.

	The à-nouveau derivation is sensitive to the exact account, third party, posting date and
	``voucher_type`` of each row — including combinations no document produces any more, such
	as the v5 carry-forward entries (``Period Closing Voucher`` + ``is_opening='Yes'``). Going
	through real documents cannot express those, so the entries are submitted directly with
	``ignore_links``, which is what ``make_entry`` itself does for cancelled and immutable rows.

	Args:
	        company: Company the entries belong to.
	        lines: dicts of ``account`` plus any of ``debit``, ``credit``, ``party_type``, ``party``.
	        posting_date: Posting date shared by every line, as a voucher's would be.
	        accounting_journal: Journal to stamp; dokos makes it mandatory on most sites.
	        voucher_type: Stamped as-is, so a scenario can imitate a closing voucher.
	        voucher_no: Defaults to a fresh hash. It links to nothing, hence ``ignore_links``.
	        is_opening: ``"Yes"`` to imitate an opening entry.
	        cost_center: Required on profit-and-loss accounts; defaults to the company's own.

	Returns:
	        The voucher_no the entries were stamped with.
	"""
	voucher_no = voucher_no or frappe.generate_hash(length=10)
	cost_center = cost_center or frappe.get_cached_value("Company", company, "cost_center")

	for line in lines:
		gle = frappe.new_doc("GL Entry")
		gle.update(
			{
				"company": company,
				"posting_date": posting_date,
				"account": line["account"],
				"debit": line.get("debit", 0),
				"credit": line.get("credit", 0),
				"debit_in_account_currency": line.get("debit", 0),
				"credit_in_account_currency": line.get("credit", 0),
				"party_type": line.get("party_type"),
				"party": line.get("party"),
				"cost_center": line.get("cost_center", cost_center),
				"voucher_type": line.get("voucher_type", voucher_type),
				"voucher_no": voucher_no,
				"is_opening": is_opening,
				"accounting_journal": accounting_journal,
				"remarks": "france test fixture",
			}
		)
		gle.flags.ignore_permissions = True
		gle.flags.ignore_links = True
		gle.flags.notify_update = False
		gle.submit()

	return voucher_no
