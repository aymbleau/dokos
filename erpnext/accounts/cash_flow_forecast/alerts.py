# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import fmt_money, nowdate
from frappe.utils.user import get_users_with_role

from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast

ALERT_HORIZON_MONTHS = 2
ALERT_ROLE = "Accounts Manager"


def check_thresholds():
	"""Daily scheduled job: warn Accounts Managers when the projected balance
	of a monitored scenario falls below its minimum cash threshold.

	Only scenarios with a company are monitored (setting one is the opt-in); a
	threshold of 0 means "alert me on any projected negative balance".
	"""
	scenarios = frappe.get_all(
		"Cash Flow Forecast Scenario",
		filters={"company": ("is", "set")},
		fields=["name", "company", "minimum_cash_threshold"],
	)

	for scenario in scenarios:
		try:
			forecast = CashFlowForecast(
				{
					"company": scenario.company,
					"scenario": scenario.name,
					"horizon_months": ALERT_HORIZON_MONTHS,
					"history_months": 0,
					"granularity": "Weekly",
				}
			).run()
		except Exception:
			frappe.log_error(
				title=_("Cash flow threshold check failed"),
				message=f"Scenario: {scenario.name}",
			)
			continue

		if forecast.alerts:
			notify_breach(scenario, forecast)


def notify_breach(scenario, forecast):
	subject = _("Cash flow alert: {0} falls below the threshold in {1}").format(
		scenario.company, forecast.alerts[0]["period"]
	)

	if _already_notified_today(subject):
		return

	from erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings import get_settings

	users = get_users_with_role(get_settings().alert_role or ALERT_ROLE)
	if not users:
		return

	currency = frappe.get_cached_value("Company", scenario.company, "default_currency")
	lines = [
		_("Scenario {0}: the projected balance falls below {1} in the following periods:").format(
			scenario.name, fmt_money(scenario.minimum_cash_threshold, currency=currency)
		)
	]
	lines.extend(
		f"- {alert['period']}: {fmt_money(alert['balance'], currency=currency)}"
		for alert in forecast.alerts[:8]
	)

	enqueue_create_notification(
		users,
		{
			"type": "Alert",
			"document_type": "Cash Flow Forecast Scenario",
			"document_name": scenario.name,
			"subject": subject,
			"email_content": "\n".join(lines),
		},
	)


def _already_notified_today(subject):
	return bool(
		frappe.get_all(
			"Notification Log",
			filters={"subject": subject, "creation": (">=", nowdate())},
			limit=1,
		)
	)
