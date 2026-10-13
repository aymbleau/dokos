// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.listview_settings["Trade Bill"] = {
	add_fields: ["status", "direction", "maturity_date"],

	get_indicator(doc) {
		const colors = {
			Draft: "gray",
			"In Portfolio": "blue",
			"Remitted for Collection": "orange",
			Discounted: "purple",
			"To Pay": "blue",
			Paid: "green",
			Unpaid: "red",
			Cancelled: "gray",
		};
		return [__(doc.status), colors[doc.status] || "gray", `status,=,${doc.status}`];
	},

	onload(listview) {
		listview.page.add_action_item(__("Remit for Collection"), () => {
			const names = listview
				.get_checked_items()
				.filter((doc) => doc.status === "In Portfolio")
				.map((doc) => doc.name);
			if (!names.length) {
				frappe.msgprint(__("Select bills in portfolio"));
				return;
			}
			frappe.prompt(
				{
					fieldname: "posting_date",
					fieldtype: "Date",
					label: __("Posting Date"),
					default: frappe.datetime.get_today(),
					reqd: 1,
				},
				({ posting_date }) => {
					frappe
						.xcall("erpnext.accounts.doctype.trade_bill.trade_bill.remit_for_collection", {
							names,
							posting_date,
						})
						.then(() => listview.refresh());
				},
				__("Remit for Collection"),
				__("Confirm")
			);
		});
	},
};
