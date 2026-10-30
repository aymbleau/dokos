// @dokos: warn in Customize Form when a total field and its net counterpart have a different
// precision (dokos/dokos#452). The taxes and totals calculation rounds both fields: with a
// different precision, "Total" and "Net Total" (or "Amount" and "Net Amount" on the lines)
// differ by a rounding difference even without a discount.

frappe.provide("erpnext.customize_form");

// fields rounded with their own precision that must stay equal without a discount
erpnext.customize_form.precision_pairs = [
	["total", "net_total"],
	["base_total", "base_net_total"],
	["rate", "net_rate"],
	["amount", "net_amount"],
	["base_rate", "base_net_rate"],
	["base_amount", "base_net_amount"],
];

erpnext.customize_form.get_precision_mismatches = function (fields) {
	const by_fieldname = {};
	(fields || []).forEach((df) => (by_fieldname[df.fieldname] = df));

	return erpnext.customize_form.precision_pairs
		.map(([fieldname, net_fieldname]) => [by_fieldname[fieldname], by_fieldname[net_fieldname]])
		.filter(([df, net_df]) => df && net_df)
		.map(([df, net_df]) => ({
			df,
			net_df,
			precision: frappe.meta.get_field_precision(df),
			net_precision: frappe.meta.get_field_precision(net_df),
		}))
		.filter((pair) => pair.precision !== pair.net_precision);
};

erpnext.customize_form.show_precision_warning = function (frm) {
	const mismatches = frm.doc.doc_type
		? erpnext.customize_form.get_precision_mismatches(frm.doc.fields)
		: [];

	if (!mismatches.length) {
		frm.set_intro("");
		return;
	}

	const lines = mismatches.map((pair) =>
		__("{0} ({1} decimals) and {2} ({3} decimals)", [
			frappe.utils.escape_html(__(pair.df.label || pair.df.fieldname)),
			pair.precision,
			frappe.utils.escape_html(__(pair.net_df.label || pair.net_df.fieldname)),
			pair.net_precision,
		])
	);
	frm.set_intro(
		__(
			"These fields have a different precision: {0}. The totals can then differ by a rounding difference. Set the same precision on both fields.",
			[lines.join(", ")]
		),
		"orange"
	);
};

frappe.ui.form.on("Customize Form", {
	refresh(frm) {
		erpnext.customize_form.show_precision_warning(frm);
	},
});

frappe.ui.form.on("Customize Form Field", {
	precision(frm) {
		erpnext.customize_form.show_precision_warning(frm);
	},
});
