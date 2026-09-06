// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Cash Flow Forecast Settings", {
	create_default_categories(frm) {
		frappe.call({
			method: "erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings.create_default_categories",
			freeze: true,
			freeze_message: __("Creating categories..."),
		});
	},
	recompute_allocations(frm) {
		frappe.confirm(
			__(
				"Recompute the cash flow allocations of every submitted bank transaction? Manual allocations are kept."
			),
			() => {
				frappe.call({
					method: "erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings.recompute_allocations",
				});
			}
		);
	},
});
