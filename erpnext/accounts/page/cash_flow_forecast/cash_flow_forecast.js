// Copyright (c) 2026, Dokos SAS and Contributors
// For license information, please see license.txt

frappe.provide("erpnext.accounts");
frappe.provide("erpnext.cash_flow_forecast");

frappe.pages["cash-flow-forecast"].on_page_load = function (wrapper) {
	wrapper.page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Cash Flow Forecast"),
		single_column: true,
	});

	frappe.utils.make_event_emitter(erpnext.cash_flow_forecast);

	frappe.require("cash-flow-forecast.bundle.js", function () {
		erpnext.accounts.cash_flow_forecast_page = new erpnext.accounts.cashFlowForecastPage(wrapper);
	});
};
