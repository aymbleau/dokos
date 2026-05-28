# @dokos
import frappe
from frappe.utils import now


def execute():
	"""
	Remove physical carry-forward opening GL entries created by generate_carry_forward_entry
	for French companies. These entries (voucher_type='Period Closing Voucher', is_opening='Yes')
	are excluded from the FEC query, making the FEC non-compliant with DGFiP requirements.
	Opening balances are now computed dynamically from Account Closing Balance at FEC export time.
	"""
	Company = frappe.qb.DocType("Company")
	GL = frappe.qb.DocType("GL Entry")

	french_companies = (frappe.qb.from_(Company).select(Company.name).where(Company.country == "France")).run(
		pluck="name"
	)

	if not french_companies:
		return

	entries = (
		frappe.qb.from_(GL)
		.select(GL.name)
		.where(
			(GL.company.isin(french_companies))
			& (GL.voucher_type == "Period Closing Voucher")
			& (GL.is_opening == "Yes")
			& (GL.is_cancelled == 0)
		)
	).run(pluck="name")

	if not entries:
		return

	(frappe.qb.update(GL).set(GL.is_cancelled, 1).set(GL.modified, now()).where(GL.name.isin(entries))).run()

	frappe.logger().info(
		f"[France compliance] Cancelled {len(entries)} incorrect carry-forward opening GL entries"
		f" across {len(french_companies)} French companies."
	)
