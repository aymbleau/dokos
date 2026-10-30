frappe.listview_settings["Subscription"] = {
	get_indicator: function (doc) {
		if (doc.status === "Trial") {
			return [__("Trial"), "blue", "status,=,Trial"];
		} else if (doc.status === "Active") {
			return [__("Active"), "blue", "status,=,Active"];
		} else if (doc.status === "Unpaid") {
			return [__(doc.status), "red", "status,=,Unpaid"];
		} else if (doc.status === "Paid") {
			return [__("Paid"), "green", "status,=,Paid"];
		} else if (doc.status === "Cancelled") {
			return [__("Cancelled"), "darkgrey", "status,=,Cancelled"];
		} else if (doc.status === "Billable") {
			return [__("Billable"), "orange", "status,=,Billable"];
		} else if (doc.status === "Billing failed") {
			return [__("Billing failed"), "red", "status,=,Billing failed"];
		} else if (doc.status === "Payable") {
			return [__("Payable", null, "Subscription"), "orange", "status,=,Payable"];
		} else if (doc.status === "Draft invoices") {
			return [__("Draft invoices"), "orange", "status,=,Draft invoices"];
		} else if (doc.status === "Refunded") {
			// @dokos
			return [__("Refunded"), "grey", "status,=,Refunded"]; // @dokos
		}
	},
};
