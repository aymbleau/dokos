// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("Item Price", {
	setup(frm) {
		if (frm.doc.__islocal) {
			frm.doc.company = "";
		}
		frm.set_query("item_code", function () {
			return {
				filters: {
					has_variants: 0,
				},
			};
		});
	},

	onload(frm) {
		// Fetch price list details
		frm.add_fetch("price_list", "buying", "buying");
		frm.add_fetch("price_list", "selling", "selling");
		frm.add_fetch("price_list", "currency", "currency");

		// Fetch item details
		frm.add_fetch("item_code", "item_name", "item_name");
		frm.add_fetch("item_code", "description", "item_description");
		frm.add_fetch("item_code", "stock_uom", "uom");

		frm.set_df_property(
			"bulk_import_help",
			"options",
			'<a href="/app/data-import-tool/Item Price">' + __("Import in Bulk") + "</a>"
		);

		frm.set_query("batch_no", function () {
			return {
				filters: {
					item: frm.doc.item_code,
				},
			};
		});
	},

	additional_costs_percentage(frm) {
		if (frm.no_recalculation) {
			frm.no_recalculation = false;
		} else {
			const amount = (frm.doc.price_list_rate * frm.doc.additional_costs_percentage) / 100.0;
			frm.no_recalculation = true;
			frm.set_value("additional_costs_amount", amount);
		}
	},

	additional_costs_amount(frm) {
		if (frm.no_recalculation) {
			frm.no_recalculation = false;
		} else {
			const percent = frm.doc.price_list_rate
				? (frm.doc.additional_costs_amount / frm.doc.price_list_rate) * 100.0
				: 0;
			frm.no_recalculation = true;
			frm.set_value("additional_costs_percentage", percent);
		}
	},
});
