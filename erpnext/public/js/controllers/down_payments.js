frappe.provide("erpnext.down_payment");

erpnext.down_payment.set_down_payment_lines = async (frm, company, data) => {
	const reference_dt = frm.doc.doctype === "Sales Invoice" ? "Sales Order" : "Purchase Order";
	const reference_fieldname = frappe.model.scrub(reference_dt);

	const order_id = frm.doc.items.find((line) => line[reference_fieldname])?.[reference_fieldname];
	await frappe.model.with_doc(reference_dt, order_id);
	const order = await frappe.db.get_doc(reference_dt, order_id);

	const tax_breakdown = order.items.reduce((acc, line) => {
		const rate = line.tax_rate || 0;
		const base_net_amount = line.base_net_amount || 0;
		const net_amount = line.net_amount || 0;

		if (!acc[rate]) {
			acc[rate] = { base_net_amount: 0.0, net_amount: 0.0 };
		}

		acc[rate]["base_net_amount"] += base_net_amount;
		acc[rate]["net_amount"] += net_amount;

		return acc;
	}, {});

	frm.set_value("items", []);
	Object.keys(tax_breakdown).forEach((tax_rate) => {
		const base_net_amount = tax_breakdown[tax_rate]["base_net_amount"];
		const net_amount = tax_breakdown[tax_rate]["net_amount"];
		const d = frm.add_child("items");
		d.qty = 1;
		d.uom = company.default_advance_received_uom;
		d.item_name = data.down_payment_label;
		d.item_description = data.down_payment_label;
		d.down_payment_rate = data.down_payment_percentage;
		d[reference_fieldname] = order_id;

		if (frm.doc.doctype === "Sales Invoice") {
			d.income_account = company.default_advance_received_account;
		} else {
			d.expense_account = company.default_advance_paid_account;
		}

		const down_payment_base_amount = (flt(data.down_payment_percentage) / 100.0) * flt(base_net_amount);
		const down_payment_amount = (flt(data.down_payment_percentage) / 100.0) * flt(net_amount);
		d.price_list_rate = down_payment_amount;
		d.base_net_rate = down_payment_base_amount;
		d.base_rate = down_payment_base_amount;
		d.rate = down_payment_amount;
		d.amount = down_payment_amount;
	});

	frm.refresh_field("items");

	adjust_discount_amount(frm);
};

const adjust_discount_amount = (frm) => {
	if (frm.doc.is_down_payment_invoice) {
		if (frm.doc.additional_discount_percentage === 0.0 && frm.doc.discount_amount > 0.0) {
			frm.set_value("discount_amount", 0.0);
		}
	}
};
