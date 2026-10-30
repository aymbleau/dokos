frappe.listview_settings["Customer"] = {
	add_fields: [
		"customer_name",
		"territory",
		"customer_group",
		"customer_type",
		"image",
		"status", // @dokos
		"disabled", // @dokos
		"is_frozen", // @dokos
		"on_hold",
		"release_date",
	],
	get_indicator: function (doc) {
		const is_hold_active = !doc.release_date || doc.release_date >= frappe.datetime.get_today();
		if (!cint(doc.disabled) && cint(doc.on_hold) && is_hold_active) {
			return [__("On Hold"), "red", "on_hold,=,1"];
		}

		// @dokos: `status` is denormalized and can still hold a legacy value on sites
		// upgraded from before the field existed ("Active", or nothing at all). Only trust
		// it for the "Subscriber" flavour it alone carries, and derive the rest from the
		// checkboxes so a stale value can never render an uncoloured or blank pill.
		// Upstream's list (#59303) only shows "On Hold"; keep the full dokos chain below it.
		if (doc.status === "Subscriber") {
			return [__("Subscriber"), "blue", "status,=,Subscriber"];
		} else if (cint(doc.disabled)) {
			return [__("Disabled"), "gray", "disabled,=,1"];
		} else if (cint(doc.is_frozen)) {
			return [__("Frozen"), "orange", "is_frozen,=,1"];
		} else {
			return [__("Enabled"), "green", "disabled,=,0|is_frozen,=,0"];
		}
	},
};
