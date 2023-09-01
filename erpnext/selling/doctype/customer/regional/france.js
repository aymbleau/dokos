frappe.ui.form.on("Customer", {
	setup: function (frm) {
		frm.set_query("customer_name", function(doc) {
			return {
				query: "erpnext.regional.france.extensions.supplier.company_query"
			};
		});
	},
})