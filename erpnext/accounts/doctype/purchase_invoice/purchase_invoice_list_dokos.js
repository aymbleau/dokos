// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: "Pay selected" action of the Purchase Invoice list — a draft Payment Order paying the
// selected invoices. Loaded after purchase_invoice_list.js through `doctype_list_js` in hooks.py:
// it wraps the list's `onload` instead of editing the upstream settings.

frappe.provide("erpnext.dokos");

erpnext.dokos.pay_selected_invoices = {
	setup(listview) {
		if (!frappe.model.can_create("Payment Order")) {
			return;
		}
		listview.page.add_action_item(__("Pay selected"), () => this.open_dialog(listview));
	},

	open_dialog(listview) {
		const invoices = listview.get_checked_items();
		if (!invoices.length) {
			frappe.msgprint(__("Select the Purchase Invoices to pay"));
			return;
		}
		const companies = [...new Set(invoices.map((invoice) => invoice.company))];
		if (companies.length > 1) {
			frappe.msgprint(__("Select the invoices of one company"), __("Several companies"));
			return;
		}
		const company = companies[0];

		const dialog = new frappe.ui.Dialog({
			title: __("Pay {0} invoices", [invoices.length]),
			fields: [
				{
					fieldname: "company_bank_account",
					fieldtype: "Link",
					options: "Bank Account",
					label: __("Company Bank Account"),
					reqd: 1,
					get_query: () => ({ filters: { is_company_account: 1, company: company, disabled: 0 } }),
				},
				{
					fieldname: "execution_date",
					fieldtype: "Date",
					label: __("Execution Date"),
					reqd: 1,
					default: this.default_execution_date(invoices),
				},
			],
			primary_action_label: __("Create Payment Order"),
			primary_action: (values) => {
				frappe
					.xcall(
						"erpnext.accounts.doctype.payment_order.payment_order.create_payment_order_from_invoices",
						{
							invoices: invoices.map((invoice) => invoice.name),
							company_bank_account: values.company_bank_account,
							execution_date: values.execution_date,
						}
					)
					.then((name) => {
						dialog.hide();
						frappe.set_route("Form", "Payment Order", name);
					});
			},
		});
		dialog.show();

		frappe.db
			.get_value(
				"Bank Account",
				{ is_company_account: 1, company: company, is_default: 1, disabled: 0 },
				"name"
			)
			.then((r) => {
				if (r.message?.name && !dialog.get_value("company_bank_account")) {
					dialog.set_value("company_bank_account", r.message.name);
				}
			});
	},

	// the earliest due date still ahead, today otherwise
	default_execution_date(invoices) {
		const today = frappe.datetime.get_today();
		const due_dates = invoices
			.map((invoice) => invoice.due_date)
			.filter((due_date) => due_date && due_date >= today)
			.sort();
		return due_dates[0] || today;
	},
};

(() => {
	const settings = (frappe.listview_settings["Purchase Invoice"] ||= {});
	if (settings.__dokos_pay_selected) {
		return;
	}
	settings.__dokos_pay_selected = true;
	const onload = settings.onload;
	settings.onload = function (listview) {
		onload?.apply(this, arguments);
		erpnext.dokos.pay_selected_invoices.setup(listview);
	};
})();
