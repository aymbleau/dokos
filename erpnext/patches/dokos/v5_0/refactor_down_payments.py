import frappe


def execute():
	for item in frappe.get_all(
		"Item",
		filters={"is_down_payment_item": 1},
		fields=["name", "item_name", "down_payment_percentage", "stock_uom"],
		order_by="creation asc",
		limit=1,
	):
		for company in frappe.get_all("Company"):
			frappe.db.set_value("Company", company.name, "default_advance_received_label", item.item_name)
			frappe.db.set_value(
				"Company", company.name, "default_advance_received_percentage", item.down_payment_percentage
			)
			frappe.db.set_value("Company", company.name, "default_advance_received_uom", item.stock_uom)
