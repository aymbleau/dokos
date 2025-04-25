import frappe


def execute():
	item_tax_map = get_item_tax_map()
	print(item_tax_map)

	for shipping_rule in frappe.get_all("Shipping Rule"):
		doc = frappe.get_doc("Shipping Rule", shipping_rule)
		if not doc.shipping_taxes:
			continue

		for shipping_tax in doc.shipping_taxes:
			if not shipping_tax.tax_template:
				continue

			template = frappe.get_doc("Sales Taxes and Charges Template", shipping_tax.tax_template)
			tax_list = []
			for tax in template.taxes:
				tax_list.append(tax.account_head)

			if tuple(tax_list) in item_tax_map:
				frappe.db.set_value(
					"Shipping Tax", shipping_tax.name, "tax_template", item_tax_map[tuple(tax_list)]
				)
			else:
				item_tax_template = frappe.new_doc("Item Tax Template")
				item_tax_template.title = template.title
				item_tax_template.company = template.company
				item_tax_template.applicable_for = "Sales"
				for tax in template.taxes:
					item_tax_template.append(
						"taxes",
						{
							"tax_type": tax.account_head,
							"tax_rate": tax.rate,
							"included_in_print_rate": tax.included_in_print_rate,
							"description": tax.description,
						},
					)
				item_tax_template.insert()

				item_tax_map[tuple(tax_list)] = item_tax_template.name
				frappe.db.set_value("Shipping Tax", shipping_tax.name, "tax_template", item_tax_template.name)


def get_item_tax_map():
	item_tax_templates = frappe.get_all("Item Tax Template", filters={"disabled": 0})

	output = {}
	for item_tax_template in item_tax_templates:
		doc = frappe.get_doc("Item Tax Template", item_tax_template)
		tax_list = list()
		for tax in doc.taxes:
			tax_list.append(tax.tax_type)

		output[tuple(tax_list)] = doc.name

	return output
