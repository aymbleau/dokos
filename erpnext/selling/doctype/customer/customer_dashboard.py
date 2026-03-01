from frappe import _


def get_data():
	return {
		"heatmap": True,
		"heatmap_message": _(
			"This is based on transactions against this Customer. See timeline below for details"
		),
		"fieldname": "customer",
		"non_standard_fieldnames": {
			"Payment Entry": "party",
			"Quotation": "party_name",
			"Opportunity": "party_name",
			"Contract": "party_name",
			"Bank Account": "party",
		},
		"dynamic_links": {
			"party_name": ["Customer", "quotation_to"],
			"party": ["Customer", "party_type"],
		},
		"transactions": [
			{"label": _("Pre Sales"), "items": ["Opportunity", "Quotation", "Contract"]},
			{
				"label": _("Orders"),
				"items": ["Sales Order", "Delivery Note", "Sales Invoice"],
				"summary_fields": {  # @dokos
					"Sales Invoice": {
						"field": "grand_total",
						"label": _("Total Billed"),
						"fieldtype": "Currency",
						"open_field": "outstanding_amount",
						"open_label": _("Outstanding"),
						"open_filters": {"docstatus": 1, "outstanding_amount": [">", 0]},
					},
				},
			},
			{
				"label": _("Payments"),
				"items": ["Payment Entry", "Bank Account", "Dunning"],
				"summary_fields": {  # @dokos
					"Payment Entry": {
						"field": "paid_amount",
						"label": _("Total Paid"),
						"fieldtype": "Currency",
						"open_field": "unallocated_amount",
						"open_label": _("Unallocated"),
						"open_filters": {"docstatus": 1, "unallocated_amount": [">", 0]},
					},
				},
			},
			{
				"label": _("Support"),
				"items": ["Issue", "Maintenance Visit", "Installation Note", "Warranty Claim"],
			},
			{"label": _("Projects"), "items": ["Project"]},
			{"label": _("Pricing"), "items": ["Pricing Rule"]},
			{"label": _("Subscriptions"), "items": ["Subscription"]},
		],
	}
