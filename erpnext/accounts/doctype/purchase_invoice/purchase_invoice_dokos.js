// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: "Create › Payment Order" on a submitted Purchase Invoice still to pay. Loaded after
// purchase_invoice.js through `doctype_js` in hooks.py; the mapper is the one the Payment Order's
// "Get Payments from → Purchase Invoice" uses.

frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		const doc = frm.doc;
		if (
			doc.docstatus !== 1 ||
			cint(doc.is_return) ||
			cint(doc.on_hold) ||
			flt(doc.outstanding_amount) <= 0 ||
			doc.payment_order_status === "Payment Ordered" ||
			!frappe.model.can_create("Payment Order")
		) {
			return;
		}
		frm.add_custom_button(
			__("Payment Order"),
			() =>
				frappe.model.open_mapped_doc({
					method: "erpnext.accounts.doctype.purchase_invoice.mapper.make_payment_order",
					frm: frm,
				}),
			__("Create")
		);
	},
});
