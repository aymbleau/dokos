frappe.provide("erpnext.down_payment");

erpnext.down_payment.set_down_payment_lines = async (frm, company, data) => {
	const reference_dt = frm.doc.doctype === "Sales Invoice" ? "Sales Order" : "Purchase Order";
	const reference_fieldname = frappe.model.scrub(reference_dt);

	const order_id = frm.doc.items.find((line) => line[reference_fieldname])?.[reference_fieldname];
	await frappe.model.with_doc(reference_dt, order_id);
	const order = await frappe.db.get_doc(reference_dt, order_id);

	// The down payment is a percentage of the order, or a fixed amount, taxes included
	const use_percentage = flt(data.down_payment_percentage) > 0;
	let dp_ratio = 0;
	if (use_percentage) {
		dp_ratio = flt(data.down_payment_percentage) / 100.0;
	} else if (flt(order.grand_total)) {
		dp_ratio = flt(data.down_payment_amount) / flt(order.grand_total);
	}

	// The down payment invoice is the order scaled down to the down payment ratio:  // @dokos
	// one line per item tax template of the order, taxed like the order lines it stands for,
	// and the taxes of the order, so that it carries its own VAT.
	const amount_by_item_tax_template = new Map();
	for (const item of order.items || []) {
		const item_tax_template = item.item_tax_template || "";
		amount_by_item_tax_template.set(
			item_tax_template,
			(amount_by_item_tax_template.get(item_tax_template) || 0) + flt(item.amount)
		);
	}

	frm.set_value("items", []);

	for (const [item_tax_template, amount] of amount_by_item_tax_template) {
		const dp_amount = dp_ratio * amount;
		const d = frm.add_child("items");
		d.qty = 1;
		d.uom = company.default_advance_received_uom;
		d.conversion_factor = 1;
		d.item_name = data.down_payment_label;
		d.item_description = data.down_payment_label;
		d[reference_fieldname] = order_id;

		if (frm.doc.doctype === "Sales Invoice") {
			d.income_account = company.default_advance_received_account;
		} else {
			d.expense_account = company.default_advance_paid_account;
		}

		if (use_percentage) {
			d.down_payment_rate = data.down_payment_percentage;
		}

		d.price_list_rate = dp_amount;
		d.rate = dp_amount;
		d.amount = dp_amount;

		if (item_tax_template) {
			// Set through the model so that the item tax rates of the line are fetched
			await frappe.model.set_value(d.doctype, d.name, "item_tax_template", item_tax_template);
		}
	}

	// Rates apply to the scaled lines; amounts that do not depend on them are scaled here,
	// and must not be computed again from the shipping rule of the order
	frm.doc.shipping_rule = "";
	const order_taxes = [...(order.taxes || [])];
	for (const tax of frm.doc.taxes || []) {
		// The row of the order it comes from: the first one left on the same account
		const index = order_taxes.findIndex((order_tax) => order_tax.account_head === tax.account_head);
		if (index === -1) continue;
		const [order_tax] = order_taxes.splice(index, 1);
		if (
			order_tax.charge_type === "Actual" ||
			(order_tax.charge_type === "On Item Quantity" && !order_tax.included_in_print_rate)
		) {
			tax.charge_type = "Actual";
			tax.tax_amount = dp_ratio * flt(order_tax.tax_amount);
		}
	}
	// A down payment has no stock item: taxes that only add to the valuation are left out
	(frm.doc.taxes || [])
		.filter((tax) => tax.category === "Valuation")
		.forEach((tax) => frappe.model.clear_doc(tax.doctype, tax.name));
	if (!flt(frm.doc.additional_discount_percentage) && flt(order.discount_amount) > 0) {
		frm.doc.discount_amount = dp_ratio * flt(order.discount_amount);
	}

	frm.refresh_field("items");
	frm.refresh_field("taxes");
	frm.refresh_field("shipping_rule");
	frm.refresh_field("discount_amount");
	frm.cscript.calculate_taxes_and_totals();
};
