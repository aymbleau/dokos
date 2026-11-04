// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt
frappe.ui.form.on("POS Profile", {
	setup: function (frm) {
		frm.set_query("selling_price_list", function () {
			return { filters: { selling: 1 } };
		});

		frm.set_query("tc_name", function () {
			return { filters: { selling: 1, disabled: 0 } };
		});

		erpnext.queries.setup_queries(frm, "Warehouse", function () {
			return erpnext.queries.warehouse(frm.doc);
		});

		// @dokos: the POS screen creates the invoice type set in POS Settings (Sales Invoice by
		// default) and prints the receipt of that document. Offer the formats of that doctype too,
		// not only the POS Invoice formats (which also render on a Sales Invoice).
		frappe.db.get_single_value("POS Settings", "invoice_type").then((invoice_type) => {
			frm.pos_invoice_type = invoice_type || "Sales Invoice";
		});
		frm.set_query("print_format", function () {
			const doctypes = [...new Set(["POS Invoice", frm.pos_invoice_type || "Sales Invoice"])];
			return {
				filters: [["Print Format", "doc_type", "in", doctypes]],
			};
		});

		frm.set_query("account_for_change_amount", function (doc) {
			if (!doc.company) {
				frappe.throw(__("Please set Company"));
			}

			return {
				filters: {
					account_type: ["in", ["Cash", "Bank"]],
					is_group: 0,
					company: doc.company,
				},
			};
		});

		frm.set_query("taxes_and_charges", function () {
			return {
				filters: [
					["Sales Taxes and Charges Template", "company", "=", frm.doc.company],
					["Sales Taxes and Charges Template", "disabled", "=", 0],
				],
			};
		});

		frm.set_query("company_address", function (doc) {
			if (!doc.company) {
				frappe.throw(__("Please set Company"));
			}

			return {
				query: "frappe.contacts.doctype.address.address.address_query",
				filters: {
					link_doctype: "Company",
					link_name: doc.company,
				},
			};
		});

		frm.set_query("income_account", function (doc) {
			if (!doc.company) {
				frappe.throw(__("Please set Company"));
			}

			return {
				filters: {
					is_group: 0,
					company: doc.company,
					account_type: "Income Account",
				},
			};
		});

		frm.set_query("cost_center", function (doc) {
			if (!doc.company) {
				frappe.throw(__("Please set Company"));
			}

			return {
				filters: {
					company: doc.company,
					is_group: 0,
				},
			};
		});

		frm.set_query("expense_account", function (doc) {
			if (!doc.company) {
				frappe.throw(__("Please set Company"));
			}

			return {
				filters: {
					report_type: "Profit and Loss",
					company: doc.company,
					is_group: 0,
				},
			};
		});

		frm.set_query("select_print_heading", function () {
			return {
				filters: [["Print Heading", "docstatus", "!=", 2]],
			};
		});

		frm.set_query("write_off_account", function (doc) {
			return {
				filters: {
					report_type: "Profit and Loss",
					is_group: 0,
					company: doc.company,
				},
			};
		});

		frm.set_query("write_off_cost_center", function (doc) {
			return {
				filters: {
					is_group: 0,
					company: doc.company,
				},
			};
		});

		erpnext.accounts.dimensions.setup_dimension_filters(frm, frm.doctype);
	},

	refresh: function (frm) {
		if (frm.doc.company) {
			frm.trigger("toggle_display_account_head");
		}
	},

	company: function (frm) {
		frm.trigger("toggle_display_account_head");
		erpnext.accounts.dimensions.update_dimension(frm, frm.doctype);
		erpnext.utils.set_letter_head(frm);
	},

	toggle_display_account_head: function (frm) {
		frm.toggle_display("expense_account", erpnext.is_perpetual_inventory_enabled(frm.doc.company));
	},
});
