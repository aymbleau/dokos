from frappe import _


def get_data():
	return {
		"heatmap": True,
		"heatmap_message": _(
			"This is based on transactions against this Supplier. See timeline below for details"
		),
		"fieldname": "supplier",
		"non_standard_fieldnames": {"Payment Entry": "party", "Bank Account": "party"},
		"dynamic_links": {"party": ["Supplier", "party_type"]},
		"transactions": [
			{"label": _("Procurement"), "items": ["Request for Quotation", "Supplier Quotation"]},
			{
				"label": _("Orders"),
				"items": ["Purchase Order", "Purchase Receipt", "Purchase Invoice"],
				"summary_fields": {  # @dokos
					"Purchase Invoice": {
						"field": "net_total",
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
				"items": ["Payment Entry", "Bank Account"],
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
			{"label": _("Pricing"), "items": ["Pricing Rule"]},
		],
	}
