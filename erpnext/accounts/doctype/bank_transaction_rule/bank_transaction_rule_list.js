// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: recurring bank patterns proposed by the treasury forecast are reviewed from the list
frappe.listview_settings["Bank Transaction Rule"] = {
	add_fields: ["proposal_status", "forecast_enabled"],
	get_indicator(doc) {
		if (doc.proposal_status === "Proposed") {
			return [__("Proposed pattern"), "orange", "proposal_status,=,Proposed"];
		}
		if (doc.forecast_enabled) {
			return [__("In the forecast"), "green", "forecast_enabled,=,1"];
		}
		if (doc.proposal_status === "Rejected") {
			return [__("Rejected pattern"), "gray", "proposal_status,=,Rejected"];
		}
		return null;
	},
	onload(listview) {
		const act = (method, label) => {
			const names = listview.get_checked_items(true);
			if (!names.length) {
				frappe.show_alert({ message: __("Select at least one rule"), indicator: "orange" });
				return;
			}
			Promise.all(
				names.map((rule) =>
					frappe.xcall(`erpnext.accounts.cash_flow_forecast.recurring_patterns.${method}`, { rule })
				)
			).then(() => {
				frappe.show_alert({ message: label, indicator: "green" });
				listview.refresh();
			});
		};
		listview.page.add_inner_button(__("Accept as recurring"), () =>
			act("accept_proposal", __("Patterns accepted"))
		);
		listview.page.add_inner_button(__("Reject proposal"), () =>
			act("reject_proposal", __("Proposals rejected"))
		);
		listview.page.add_inner_button(__("Detect recurring patterns"), () => {
			const company = frappe.defaults.get_user_default("Company");
			frappe
				.xcall("erpnext.accounts.cash_flow_forecast.recurring_patterns.propose_rules", { company })
				.then((created) => {
					frappe.show_alert({
						message: __("{0} pattern(s) proposed", [(created || []).length]),
						indicator: "green",
					});
					listview.refresh();
				});
		});
	},
};
