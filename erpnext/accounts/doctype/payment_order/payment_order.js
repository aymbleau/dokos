// Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

// @dokos: the order type the imported rows lock the order to (replaces the former
// `remove_button`, whose reduce() never matched and which looked for the buttons in a
// "Get from" group that doesn't exist)
function get_locked_order_type(frm) {
	const has_rows = (frm.doc.references || []).some((row) => row.reference_name);
	return has_rows ? frm.doc.payment_order_type : null;
}

// @dokos: drop the empty filters instead of sending `undefined`/"" to the dialog query
function compact_filters(filters) {
	return Object.fromEntries(
		Object.entries(filters).filter(([, value]) => value !== undefined && value !== null && value !== "")
	);
}

frappe.ui.form.on("Payment Order", {
	setup: function (frm) {
		frm.set_query("company_bank_account", function () {
			return {
				filters: {
					is_company_account: 1,
				},
			};
		});

		frm.set_query("bank_account", "references", function (doc, cdt, cdn) {
			const row = locals[cdt][cdn];
			return {
				filters: {
					party_type: "Supplier",
					party: row.supplier,
				},
			};
		});

		frm.set_df_property("references", "cannot_add_rows", true);
	},
	refresh: function (frm) {
		if (frm.doc.docstatus == 0) {
			// @dokos: once rows of one type are imported, only that type's source remains
			const sources = {
				"Payment Request": "get_from_payment_request",
				"Payment Entry": "get_from_payment_entry",
				"Purchase Invoice": "get_from_purchase_invoice",
			};
			const locked_type = get_locked_order_type(frm);
			Object.entries(sources).forEach(([order_type, trigger]) => {
				if (locked_type && locked_type !== order_type) {
					return;
				}
				frm.add_custom_button(
					__(order_type),
					function () {
						frm.trigger(trigger);
					},
					__("Get Payments from")
				);
			});
		}

		// payment Entry
		if (
			frm.doc.docstatus === 1 &&
			["Payment Request", "Purchase Invoice"].includes(frm.doc.payment_order_type)
		) {
			frm.add_custom_button(
				__("Journal entries for one supplier"),
				function () {
					frm.trigger("make_payment_records");
				},
				__("Create")
			);

			frm.add_custom_button(
				__("Payment entries in batch"),
				function () {
					return frappe
						.call({
							method: "make_payments_in_batch",
							doc: frm.doc,
							freeze: true,
						})
						.then((r) => {
							frappe.show_alert({
								indicator: "green",
								message: __("Payments created"),
							});
							frm.reload_doc();
						});
				},
				__("Create")
			);

			frm.add_custom_button(
				__("Sepa Credit Transfer"),
				function () {
					return frappe
						.call({
							method: "make_sepa_credit_transfer",
							doc: frm.doc,
							freeze: true,
						})
						.then((r) => {
							frappe.show_alert({
								indicator: "green",
								message: __("SEPA credit transfer created in draft"),
							});
							frm.reload_doc();
						});
				},
				__("Create")
			);
		}
	},

	remove_row_if_empty: function (frm) {
		// remove if first row is empty
		if (frm.doc.references.length > 0 && !frm.doc.references[0].reference_name) {
			frm.doc.references = [];
		}
	},

	get_from_payment_entry: function (frm) {
		frm.trigger("remove_row_if_empty");
		erpnext.utils.map_current_doc({
			method: "erpnext.accounts.doctype.payment_entry.payment_entry.make_payment_order",
			source_doctype: "Payment Entry",
			target: frm,
			date_field: "posting_date",
			setters: {
				party_type: "Supplier",
				party: frm.doc.party || "", // @dokos: the order's field is `party`
			},
			// @dokos: `company_bank` and `party` are the order's real fields
			get_query_filters: compact_filters({
				bank: frm.doc.company_bank,
				docstatus: 1,
				payment_type: ["!=", "Receive"],
				party_type: "Supplier",
				party: frm.doc.party,
				bank_account: frm.doc.company_bank_account,
				paid_from: frm.doc.account,
				payment_order_status: ["=", "Initiated"],
			}),
		});
	},

	get_from_payment_request: function (frm) {
		frm.trigger("remove_row_if_empty");
		erpnext.utils.map_current_doc({
			method: "erpnext.accounts.doctype.payment_request.payment_request.make_payment_order",
			source_doctype: "Payment Request",
			target: frm,
			setters: {
				party_type: "Supplier",
				party: frm.doc.party || "", // @dokos: the order's field is `party`
			},
			// @dokos: a Payment Request has no `bank` field; filter on the supplier instead
			get_query_filters: compact_filters({
				docstatus: 1,
				status: ["=", "Initiated"],
				company: frm.doc.company,
				party_type: "Supplier",
				party: frm.doc.party,
			}),
		});
	},

	// @dokos: dokos-specific "Get Payments from → Purchase Invoice" flow. The mapper lives
	// in purchase_invoice/mapper.py (moved there by the upstream mapper refactor); keep the
	// `mapper` path in sync with the other purchase_invoice mappers.
	get_from_purchase_invoice: function (frm) {
		frm.trigger("remove_row_if_empty");
		erpnext.utils.map_current_doc({
			method: "erpnext.accounts.doctype.purchase_invoice.mapper.make_payment_order",
			source_doctype: "Purchase Invoice",
			target: frm,
			date_field: "due_date",
			setters: {
				supplier: frm.doc.party || "",
				posting_date: null,
				due_date: null,
				company: frm.doc.company,
				outstanding_amount: null,
			},
			get_query_filters: compact_filters({
				docstatus: 1,
				outstanding_amount: [">", 0.0],
				supplier: frm.doc.party,
				on_hold: 0,
				payment_order_status: ["!=", "Payment Ordered"],
			}),
		});
	},

	make_payment_records: function (frm) {
		var dialog = new frappe.ui.Dialog({
			title: __("For Supplier"),
			fields: [
				{
					fieldtype: "Link",
					label: __("Supplier"),
					fieldname: "supplier",
					options: "Supplier",
					get_query: function () {
						return {
							query: "erpnext.accounts.doctype.payment_order.payment_order.get_supplier_query",
							filters: { parent: frm.doc.name },
						};
					},
					reqd: 1,
				},

				{
					fieldtype: "Link",
					label: __("Mode of Payment"),
					fieldname: "mode_of_payment",
					options: "Mode of Payment",
					get_query: function () {
						return {
							query: "erpnext.accounts.doctype.payment_order.payment_order.get_mop_query",
							filters: { parent: frm.doc.name },
						};
					},
				},
			],
		});

		dialog.set_primary_action(__("Submit"), function () {
			var args = dialog.get_values();
			if (!args) return;

			return frappe.call({
				method: "erpnext.accounts.doctype.payment_order.payment_order.make_payment_records",
				args: {
					name: frm.doc.name,
					supplier: args.supplier,
					mode_of_payment: args.mode_of_payment,
				},
				freeze: true,
				callback: function (r) {
					dialog.hide();
					frm.refresh();
				},
			});
		});

		dialog.show();
	},
});
