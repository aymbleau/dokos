# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Keeps the ``Tax Payment`` calendar of every company in step with the ledger.

The basis of an obligation moves as the year goes (the previous-year balance of
the account closes, a notice is paid), so the Expected instalments are
recomputed daily. Frozen and Paid rows are never touched.
"""

import frappe

DEFAULT_HORIZON_MONTHS = 12


def refresh_all_tax_payments(horizon_months: int = DEFAULT_HORIZON_MONTHS) -> dict:
	"""Daily scheduler job: refresh the payments of every enabled obligation."""
	summary = {"obligations": 0, "created": 0, "updated": 0, "deleted": 0}

	for name in frappe.get_all("Tax Obligation", filters={"enabled": 1}, pluck="name"):
		try:
			result = frappe.get_doc("Tax Obligation", name).refresh_payments(horizon_months)
		except Exception:
			frappe.log_error(
				title=f"Tax Obligation refresh failed: {name}",
				message=frappe.get_traceback(with_context=True),
			)
			continue

		summary["obligations"] += 1
		for key in ("created", "updated", "deleted"):
			summary[key] += len(result[key])

	return summary
