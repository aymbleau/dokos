// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: "Create › Trade Bill" on a submitted Sales or Purchase Invoice still to pay. Loaded
// after the form script of both invoices through `doctype_js` in hooks.py.

frappe.provide("erpnext.dokos");

erpnext.dokos.add_trade_bill_button = function (frm) {
	const doc = frm.doc;
	if (
		doc.docstatus !== 1 ||
		cint(doc.is_return) ||
		flt(doc.outstanding_amount) <= 0 ||
		!frappe.model.can_create("Trade Bill")
	) {
		return;
	}
	frm.add_custom_button(
		__("Trade Bill"),
		() =>
			frappe
				.xcall("erpnext.accounts.doctype.trade_bill.trade_bill.make_trade_bill", {
					source_doctype: doc.doctype,
					source_name: doc.name,
				})
				.then((bill) => {
					const [synced] = frappe.model.sync(bill);
					frappe.set_route("Form", synced.doctype, synced.name);
				}),
		__("Create")
	);
};

["Sales Invoice", "Purchase Invoice"].forEach((doctype) => {
	frappe.ui.form.on(doctype, { refresh: erpnext.dokos.add_trade_bill_button });
});
