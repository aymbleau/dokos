// Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Subscription Plan", {
	setup(frm) {
		frm.set_query("item", "subscription_plans_template", () => {
			return {
				query: "erpnext.controllers.queries.item_query",
				filters: { is_sales_item: 1 },
			};
		});

		// @dokos: a plan is not tied to a company, so only group cost centers are left out
		const cost_center_query = () => ({ filters: { is_group: 0 } });
		frm.set_query("cost_center", cost_center_query);
		frm.set_query("cost_center", "subscription_plans_template", cost_center_query);
	},
});
