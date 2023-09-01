frappe.ui.form.on("Supplier", {
	setup: function (frm) {
		frm.set_query("supplier_name", function(doc) {
			return {
				query: "erpnext.regional.france.extensions.supplier.company_query"
			};
		});
	},
})