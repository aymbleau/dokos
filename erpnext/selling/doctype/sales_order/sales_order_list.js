frappe.listview_settings["Sales Order"] = {
	add_fields: [
		"base_grand_total",
		"customer_name",
		"currency",
		"delivery_date",
		"per_delivered",
		"per_billed",
		"status",
		"advance_payment_status",
		"order_type",
		"name",
		"skip_delivery_note",
		"amount_to_collect", // @dokos
		"collection_status", // @dokos
	],
	formatters: {
		// @dokos: the amount still owed, flagged when it is overdue or a payment link is out
		amount_to_collect(value, df, doc) {
			if (doc.docstatus !== 1) return "";
			if (doc.collection_status === "Paid") {
				return `<span class="text-muted">${__("Paid")}</span>`;
			}
			const amount = frappe.format(value, df, { only_value: true }, doc);
			const flagged = ["Overdue", "Requested"].includes(doc.collection_status);
			const pill = flagged
				? erpnext.dokos.ui.pill.html({ status: doc.collection_status, size: "sm" })
				: "";
			return `<span class="tabular-nums">${amount}</span> ${pill}`;
		},
	},
	get_indicator: function (doc) {
		if (doc.status === "Closed") {
			// Closed
			return [__("Closed"), "green", "status,=,Closed"];
		} else if (doc.status === "On Hold") {
			// on hold
			return [__("On Hold"), "orange", "status,=,On Hold"];
		} else if (doc.status === "Completed") {
			return [__("Completed"), "green", "status,=,Completed"];
		} else if (doc.advance_payment_status === "Requested") {
			return [__("To Pay"), "gray", "advance_payment_status,=,Requested"];
		} else if (!doc.skip_delivery_note && flt(doc.per_delivered) < 100) {
			if (frappe.datetime.get_diff(doc.delivery_date) < 0) {
				// not delivered & overdue
				return [
					__("Overdue"),
					"red",
					"per_delivered,<,100|delivery_date,<,Today|status,!=,Closed|docstatus,=,1",
				];
			} else if (flt(doc.grand_total) === 0) {
				// not delivered (zeroount order)
				return [
					__("To Deliver"),
					"orange",
					"per_delivered,<,100|grand_total,=,0|status,!=,Closed|docstatus,=,1",
				];
			} else if (flt(doc.per_billed) < 100) {
				// not delivered & not billed
				return [
					__("To Deliver and Bill"),
					"orange",
					"per_delivered,<,100|per_billed,<,100|status,!=,Closed",
				];
			} else {
				// not billed
				return [__("To Deliver"), "orange", "per_delivered,<,100|per_billed,=,100|status,!=,Closed"];
			}
		} else if (
			flt(doc.per_delivered) === 100 &&
			flt(doc.grand_total) !== 0 &&
			flt(doc.per_billed) < 100
		) {
			// to bill
			return [__("To Bill"), "orange", "per_delivered,=,100|per_billed,<,100|status,!=,Closed"];
		} else if (doc.skip_delivery_note && flt(doc.per_billed) < 100) {
			return [__("To Bill"), "orange", "per_billed,<,100|status,!=,Closed"];
		}
	},
	onload: function (listview) {
		// @dokos
		listview.dashboard = new frappe.ui.ListDashboard({
			list_view: listview,
			settings: {
				method: "frappe.desk.reportview.get_list_dashboard_data",
				args: {
					doctype: "Sales Order",
					group_by: "status",
					aggregate_field: "base_net_total",
				},
				cards: [
					{
						field: "status",
						value: "Draft",
						label: __("To Submit"),
						color: "#2563eb",
						bg: "#dbeafe",
						icon: "edit",
					},
					{
						id: "to_deliver",
						label: __("To Deliver"),
						color: "#ea580c",
						bg: "#ffedd5",
						icon: "package",
						filters: [
							["Sales Order", "status", "in", ["To Deliver", "To Deliver and Bill"]],
							["Sales Order", "delivery_date", ">=", frappe.datetime.nowdate()],
						],
					},
					{
						field: "status",
						value: "To Bill",
						label: __("To Bill"),
						color: "#ea580c",
						bg: "#ffedd5",
						icon: "clock",
					},
					{
						id: "overdue",
						label: __("Overdue"),
						color: "#dc2626",
						bg: "#fee2e2",
						icon: "triangle-alert",
						filters: [
							["Sales Order", "per_delivered", "<", 100],
							["Sales Order", "delivery_date", "<", frappe.datetime.nowdate()],
							["Sales Order", "status", "!=", "Closed"],
							["Sales Order", "docstatus", "=", 1],
						],
					},
					{
						// @dokos: what customers still owe on submitted orders, in company currency
						id: "to_collect",
						label: __("To Collect"),
						color: "#7c3aed",
						bg: "#ede9fe",
						icon: "wallet",
						aggregate_field: "base_amount_to_collect",
						filters: [
							["Sales Order", "amount_to_collect", ">", 0],
							["Sales Order", "docstatus", "=", 1],
						],
					},
					{
						id: "payment_overdue",
						label: __("Payment Overdue"),
						color: "#dc2626",
						bg: "#fee2e2",
						icon: "alarm-clock",
						aggregate_field: "base_amount_to_collect",
						filters: [["Sales Order", "collection_status", "=", "Overdue"]],
					},
					{
						field: "status",
						value: "Completed",
						label: __("Completed"),
						color: "#16a34a",
						bg: "#dcfce7",
						icon: "check-check",
					},
				],
			},
		});

		var method = "erpnext.selling.doctype.sales_order.sales_order.close_or_unclose_sales_orders";

		listview.page.add_action_item(__("Close"), function () {
			listview.call_for_selected_items(method, { status: "Closed" });
		});

		listview.page.add_action_item(__("Re-open"), function () {
			listview.call_for_selected_items(method, { status: "Submitted" });
		});

		if (frappe.model.can_create("Sales Invoice")) {
			listview.page.add_action_item(__("Sales Invoice"), () => {
				erpnext.bulk_transaction_processing.create(listview, "Sales Order", "Sales Invoice");
			});
		}

		if (frappe.model.can_create("Delivery Note")) {
			listview.page.add_action_item(__("Delivery Note"), () => {
				frappe.call({
					method: "erpnext.selling.doctype.sales_order.sales_order.is_enable_cutoff_date_on_bulk_delivery_note_creation",
					callback: (r) => {
						if (r.message) {
							var dialog = new frappe.ui.Dialog({
								title: __("Select Items up to Delivery Date"),
								fields: [
									{
										fieldtype: "Date",
										fieldname: "delivery_date",
										default: frappe.datetime.add_days(frappe.datetime.nowdate(), 1),
									},
								],
							});
							dialog.set_primary_action(__("Select"), function (values) {
								var until_delivery_date = values.delivery_date;
								erpnext.bulk_transaction_processing.create(
									listview,
									"Sales Order",
									"Delivery Note",
									{
										until_delivery_date,
									}
								);
								dialog.hide();
							});
							dialog.show();
						} else {
							erpnext.bulk_transaction_processing.create(
								listview,
								"Sales Order",
								"Delivery Note"
							);
						}
					},
				});
			});
		}

		if (frappe.model.can_create("Payment Entry")) {
			listview.page.add_action_item(__("Advance Payment"), () => {
				erpnext.bulk_transaction_processing.create(listview, "Sales Order", "Payment Entry");
			});
		}
	},
};
