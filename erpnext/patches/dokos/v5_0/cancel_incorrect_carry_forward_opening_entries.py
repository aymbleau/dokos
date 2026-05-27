# @dokos
import frappe


def execute():
	"""
	Remove physical carry-forward opening GL entries created by generate_carry_forward_entry
	for French companies. These entries (voucher_type='Period Closing Voucher', is_opening='Yes')
	are excluded from the FEC query, making the FEC non-compliant with DGFiP requirements.
	Opening balances are now computed dynamically from Account Closing Balance at FEC export time.
	"""
	french_companies = frappe.get_all("Company", filters={"country": "France"}, pluck="name")
	if not french_companies:
		return

	entries = frappe.get_all(
		"GL Entry",
		filters={
			"company": ["in", french_companies],
			"voucher_type": "Period Closing Voucher",
			"is_opening": "Yes",
			"is_cancelled": 0,
		},
		pluck="name",
	)

	if not entries:
		return

	frappe.db.sql(
		"""
		UPDATE `tabGL Entry`
		SET is_cancelled = 1, modified = NOW()
		WHERE name IN %(entries)s
		""",
		{"entries": entries},
	)

	frappe.logger().info(
		f"[France compliance] Cancelled {len(entries)} incorrect carry-forward opening GL entries"
		f" across {len(french_companies)} French companies."
	)
