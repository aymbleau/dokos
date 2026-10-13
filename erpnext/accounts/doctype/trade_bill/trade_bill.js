// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Trade Bill", {
	setup(frm) {
		frm.set_query("party_type", () => ({ filters: { name: ["in", ["Customer", "Supplier"]] } }));
		frm.set_query("bank_account", () => ({
			filters: { is_company_account: 1, company: frm.doc.company },
		}));
		["party_account", "bill_account"].forEach((fieldname) => {
			frm.set_query(fieldname, () => ({
				filters: { company: frm.doc.company, is_group: 0, account_type: frm.doc.direction },
			}));
		});
		frm.set_query("reference_doctype", "references", () => ({
			filters: { name: frm.events.invoice_type(frm) },
		}));
		frm.set_query("reference_name", "references", () => ({
			filters: {
				docstatus: 1,
				company: frm.doc.company,
				outstanding_amount: [">", 0],
				[frm.doc.direction === "Receivable" ? "customer" : "supplier"]: frm.doc.party,
			},
		}));
	},

	refresh(frm) {
		if (frm.doc.docstatus !== 1) {
			return;
		}
		const status = frm.doc.status;
		if (status === "In Portfolio") {
			frm.add_custom_button(__("Remit for Collection"), () =>
				frm.events.run_step(frm, "remit_for_collection", __("Remit for Collection"))
			);
		}
		if (status === "In Portfolio" && frm.doc.direction === "Receivable") {
			frm.add_custom_button(__("Discount the Bill"), () =>
				frm.events.run_step(frm, "discount", __("Discount the Bill"), ["interest", "charges"])
			);
		}
		if (["In Portfolio", "Remitted for Collection", "To Pay"].includes(status)) {
			frm.add_custom_button(__("Mark as Paid"), () =>
				frm.events.run_step(frm, "mark_as_paid", __("Mark as Paid"), ["charges"])
			);
		}
		if (["In Portfolio", "Remitted for Collection", "Discounted"].includes(status)) {
			frm.add_custom_button(__("Mark as Unpaid"), () =>
				frm.events.run_step(frm, "mark_as_unpaid", __("Mark as Unpaid"))
			);
		}
	},

	direction(frm) {
		frm.set_value("party_type", frm.doc.direction === "Receivable" ? "Customer" : "Supplier");
		frm.set_value({ party: null, party_account: null, bill_account: null });
		frm.clear_table("references");
		frm.refresh_field("references");
	},

	invoice_type(frm) {
		return frm.doc.direction === "Receivable" ? "Sales Invoice" : "Purchase Invoice";
	},

	run_step(frm, method, title, amounts = []) {
		const amount_labels = { interest: __("Discount Interest"), charges: __("Bank Charges") };
		const fields = [
			{
				fieldname: "posting_date",
				fieldtype: "Date",
				label: __("Posting Date"),
				default: frappe.datetime.get_today(),
				reqd: 1,
			},
		];
		amounts.forEach((fieldname) => {
			fields.push({
				fieldname,
				fieldtype: "Currency",
				label: amount_labels[fieldname],
				options: "Company:company:default_currency",
			});
		});
		frappe.prompt(
			fields,
			(values) => {
				frm.call(method, values).then(() => frm.reload_doc());
			},
			title,
			__("Confirm")
		);
	},
});

frappe.ui.form.on("Trade Bill Reference", {
	references_add(frm, cdt, cdn) {
		frappe.model.set_value(cdt, cdn, "reference_doctype", frm.events.invoice_type(frm));
	},

	reference_name(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.reference_name) {
			return;
		}
		frappe.db
			.get_value(row.reference_doctype, row.reference_name, ["due_date", "outstanding_amount"])
			.then(({ message }) => {
				frappe.model.set_value(cdt, cdn, {
					due_date: message.due_date,
					outstanding_amount: message.outstanding_amount,
					allocated_amount: message.outstanding_amount,
				});
			});
	},
});
