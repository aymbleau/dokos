// @dokos
frappe.listview_settings["Bank"] = {
	add_fields: ["disabled"],
	get_indicator(doc) {
		if (doc.disabled) {
			return [__("Disabled"), "grey", "disabled,=,1"];
		}
		return [__("Enabled"), "blue", "disabled,=,0"];
	},
};
