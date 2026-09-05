// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Cash Flow Forecast Settings", {
	// @dokos: turning the weighting off puts unbilled orders, computed taxes and
	// every other estimate in the grid at 100% of their face value
	apply_confidence(frm) {
		if (!frm.doc.apply_confidence) {
			frappe.show_alert({
				message: __(
					"Projected amounts are now taken at face value: orders, taxes and payroll estimates are no longer weighted by their confidence."
				),
				indicator: "orange",
			});
		}
	},
	create_default_categories(frm) {
		frappe.call({
			method: "erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings.create_default_categories",
			freeze: true,
			freeze_message: __("Creating categories..."),
		});
	},
	// @dokos: the French tax calendar (IS, CFE, CVAE, taxe foncière...)
	load_french_tax_obligations(frm) {
		frappe.prompt(
			[
				{
					fieldname: "company",
					label: __("Company"),
					fieldtype: "Link",
					options: "Company",
					reqd: 1,
					default: frappe.defaults.get_user_default("Company"),
				},
			],
			(values) => {
				frappe.call({
					method: "erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings.load_french_tax_obligations",
					args: { company: values.company },
					freeze: true,
					freeze_message: __("Creating the French tax calendar..."),
				});
			},
			__("Load French Tax Obligations"),
			__("Create")
		);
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
