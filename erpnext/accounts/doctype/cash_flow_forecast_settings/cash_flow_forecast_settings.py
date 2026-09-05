# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class CashFlowForecastSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		alert_role: DF.Link | None
		apply_confidence: DF.Check
		default_granularity: DF.Literal["Daily", "Weekly", "Monthly", "Quarterly"]
		default_history_months: DF.Int
		default_horizon_months: DF.Int
		default_mode: DF.Literal["Committed", "Order Book"]
		order_book_max_age_months: DF.Int
		overdue_spread_periods: DF.Int
		unreconciled_payment_max_age_days: DF.Int
	# end: auto-generated types

	def validate(self):
		if cint(self.default_horizon_months) < 1:
			frappe.throw(_("The default horizon must be at least one month"))
		# @dokos: the projection-accuracy knobs have no meaningful zero
		if self.overdue_spread_periods is not None and cint(self.overdue_spread_periods) < 1:
			frappe.throw(_("An overdue amount has to be spread over at least one period"))
		if (
			self.unreconciled_payment_max_age_days is not None
			and cint(self.unreconciled_payment_max_age_days) < 1
		):
			frappe.throw(_("The unreconciled payment max age must be at least one day"))
		if self.order_book_max_age_months is not None and cint(self.order_book_max_age_months) < 1:
			frappe.throw(_("The order book max age must be at least one month"))


def get_settings() -> frappe._dict:
	"""Forecast defaults with hard fallbacks, so callers never depend on the single being saved."""
	settings = frappe.get_cached_doc("Cash Flow Forecast Settings")
	return frappe._dict(
		default_horizon_months=cint(settings.default_horizon_months) or 6,
		default_history_months=cint(settings.default_history_months)
		if settings.default_history_months is not None
		else 3,
		default_granularity=settings.default_granularity or "Monthly",
		default_mode=settings.default_mode or "Committed",
		alert_role=settings.alert_role or "Accounts Manager",
		# @dokos: projection accuracy (phase 4 engine defects). Every knob keeps a
		# hard default so a site that never opened the single behaves like the code.
		apply_confidence=cint(settings.apply_confidence) if settings.apply_confidence is not None else 1,
		overdue_spread_periods=cint(settings.overdue_spread_periods) or 2,
		unreconciled_payment_max_age_days=cint(settings.unreconciled_payment_max_age_days) or 90,
		order_book_max_age_months=cint(settings.order_book_max_age_months) or 6,
	)


@frappe.whitelist()
def create_default_categories():
	from erpnext.accounts.cash_flow_forecast.categories import setup_default_categories

	frappe.only_for(("System Manager", "Accounts Manager"))
	created = setup_default_categories()
	if created:
		frappe.msgprint(_("{0} categories created").format(len(created)), alert=True)
	else:
		frappe.msgprint(_("Categories already exist, nothing was created"), alert=True)
	return created


@frappe.whitelist()
def load_french_tax_obligations(company: str):
	"""@dokos: seed the French tax calendar (disabled) for the company."""
	from erpnext.regional.france.tax_obligations import load_french_preset

	return load_french_preset(company)


@frappe.whitelist()
def recompute_allocations(company: str | None = None):
	from erpnext.accounts.cash_flow_forecast.allocation import backfill

	frappe.only_for(("System Manager", "Accounts Manager"))
	frappe.enqueue(backfill, company=company, queue="long", timeout=3600, job_name="cash_flow_backfill")
	frappe.msgprint(_("Allocations are being recomputed in the background"), alert=True)
