// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

// render
frappe.listview_settings["Purchase Invoice"] = {
	add_fields: [
		"supplier",
		"supplier_name",
		"base_grand_total",
		"outstanding_amount",
		"due_date",
		"company",
		"currency",
		"is_return",
		"release_date",
		"on_hold",
		"represents_company",
		"is_internal_supplier",
	],
	get_indicator(doc) {
		if (doc.status == "Debit Note Issued") {
			return [__(doc.status), "gray", "status,=," + doc.status];
		}

		if (flt(doc.outstanding_amount) > 0 && doc.docstatus == 1 && cint(doc.on_hold)) {
			if (!doc.release_date) {
				return [__("On Hold"), "darkgrey"];
			} else if (frappe.datetime.get_diff(doc.release_date, frappe.datetime.nowdate()) > 0) {
				return [__("Temporarily on Hold"), "darkgrey"];
			}
		}

		const status_colors = {
			Unpaid: "orange",
			Paid: "green",
			Return: "gray",
			Overdue: "red",
			"Partly Paid": "yellow",
			"Internal Transfer": "darkgrey",
		};

		if (status_colors[doc.status]) {
			return [__(doc.status), status_colors[doc.status], "status,=," + doc.status];
		}
	},
	onload: function (listview) {
		if (frappe.model.can_create("Purchase Receipt")) {
			listview.page.add_action_item(__("Purchase Receipt"), () => {
				erpnext.bulk_transaction_processing.create(listview, "Purchase Invoice", "Purchase Receipt");
			});
		}

		if (frappe.model.can_create("Payment Entry")) {
			listview.page.add_action_item(__("Payment"), () => {
				erpnext.bulk_transaction_processing.create(listview, "Purchase Invoice", "Payment Entry");
			});
		}

		listview.dashboard = new frappe.ui.ListDashboard({
			// @dokos
			list_view: listview,
			settings: {
				method: "frappe.desk.reportview.get_list_dashboard_data",
				args: {
					doctype: "Purchase Invoice",
					group_by: "status",
					aggregate_field: "base_grand_total", // @dokos: include taxes
				},
				cards: [
					{
						field: "status",
						value: "Draft",
						label: __("To Submit"),
						description: __("Total including taxes of the invoices to submit"), // @dokos
						color: "#2563eb",
						bg: "#dbeafe",
						icon: "edit",
					},
					{
						field: "status",
						value: "Unpaid",
						// @dokos: a partly paid invoice is still unpaid, and only its remainder is due
						filters: [["Purchase Invoice", "status", "in", ["Unpaid", "Partly Paid"]]], // @dokos
						aggregate_field: "outstanding_amount", // @dokos
						label: __("Unpaid"),
						description: __("Amount still due on unpaid and partly paid invoices"), // @dokos
						color: "#ea580c",
						bg: "#ffedd5",
						icon: "clock",
					},
					{
						id: "Overdue",
						field: "status",
						value: "Overdue",
						aggregate_field: "outstanding_amount", // @dokos: sum what is due, not the invoice total
						label: __("Overdue"),
						description: __("Amount still due on invoices past their due date"), // @dokos
						color: "#dc2626",
						bg: "#fee2e2",
						icon: "triangle-alert",
					},
					{
						field: "status",
						value: "Paid",
						label: __("Paid"),
						description: __("Total including taxes of the fully paid invoices"), // @dokos
						color: "#16a34a",
						bg: "#dcfce7",
						icon: "check-check",
					},
				],
			},
		});
	},
};
