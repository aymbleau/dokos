import frappe

PARTY_NAME_FIELDS = {
	"Sales Invoice": "customer_name",
	"POS Invoice": "customer_name",
	"Sales Order": "customer_name",
	"Quotation": "customer_name",
	"Delivery Note": "customer_name",
	"Purchase Invoice": "supplier_name",
	"Purchase Order": "supplier_name",
	"Supplier Quotation": "supplier_name",
	"Purchase Receipt": "supplier_name",
}


def execute():
	"""Clear the titles that only repeat the party name, so `title` keeps only labels users typed."""
	for doctype, party_name_field in PARTY_NAME_FIELDS.items():
		if frappe.get_meta(doctype).title_field == "title":
			continue
		if not frappe.db.has_column(doctype, "title"):
			continue

		table = frappe.qb.DocType(doctype)
		(frappe.qb.update(table).set(table.title, None).where(table.title == table[party_name_field])).run()
