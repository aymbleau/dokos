// Copyright (c) 2026, Dokos SAS and contributors
// License: See license.txt
// @dokos

frappe.query_reports["DAS2"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "fiscal_year",
			label: __("Fiscal Year"),
			fieldtype: "Link",
			options: "Fiscal Year",
			default: erpnext.utils.get_fiscal_year(frappe.datetime.get_today()),
			reqd: 1,
		},
		{
			fieldname: "threshold",
			label: __("Seuil de déclaration (€)"),
			fieldtype: "Currency",
			default: 1200,
		},
	],

	onload: function (report) {
		report.page.add_inner_button(__("Exporter CSV (TDFC-DAS2)"), function () {
			const filters = report.get_values();
			frappe.call({
				method: "erpnext.regional.report.das2.das2.export_tdfc_csv",
				args: { filters },
				callback: function (r) {
					if (r.message) {
						const blob = new Blob([r.message], { type: "text/csv;charset=utf-8;" });
						const url = URL.createObjectURL(blob);
						const a = document.createElement("a");
						a.href = url;
						a.download = `DAS2_${filters.fiscal_year}_${filters.company}.csv`;
						a.click();
					}
				},
			});
		});
	},
};
