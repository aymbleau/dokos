# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import frappe


def _derive_alternative_item_palette(hex_color: str) -> dict:
	"""Return a palette of inline-style-safe colors derived from *hex_color*.

	All tints are computed by linear interpolation toward white or black so the
	result is always print-friendly regardless of the chosen base color.
	"""
	hex_color = (hex_color or "#9ca3af").strip()
	# Normalise shorthand (#abc → #aabbcc)
	if hex_color.startswith("#") and len(hex_color) == 4:
		hex_color = "#" + "".join(c * 2 for c in hex_color[1:])
	if not (hex_color.startswith("#") and len(hex_color) == 7):
		hex_color = "#9ca3af"

	r = int(hex_color[1:3], 16)
	g = int(hex_color[3:5], 16)
	b = int(hex_color[5:7], 16)

	def tint(weight):
		"""Blend toward white; weight 0 → white, 1 → original."""
		tr = int(r * weight + 255 * (1 - weight))
		tg = int(g * weight + 255 * (1 - weight))
		tb = int(b * weight + 255 * (1 - weight))
		return f"#{tr:02x}{tg:02x}{tb:02x}"

	def shade(weight):
		"""Blend toward black; weight 0 → black, 1 → original."""
		sr = int(r * weight)
		sg = int(g * weight)
		sb = int(b * weight)
		return f"#{sr:02x}{sg:02x}{sb:02x}"

	return {
		"row_bg": tint(0.08),  # very light wash for the data rows
		"badge_bg": tint(0.15),  # badge fill
		"badge_border": tint(0.40),  # badge outline
		"badge_text": shade(0.55),  # readable label text
		"amount_text": shade(0.60),  # amount cell value
		"note_text": shade(0.50),  # "not included in total" note
	}


def set_print_templates_for_item_table(doc, settings):
	doc.print_templates = {
		"items": "templates/print_formats/includes/items.html",
	}

	doc.child_print_templates = {
		"items": {
			"qty": "templates/print_formats/includes/item_table_qty.html",
			"serial_and_batch_bundle": "templates/print_formats/includes/serial_and_batch_bundle.html",
		},
		"packed_items": {
			"serial_and_batch_bundle": "templates/print_formats/includes/serial_and_batch_bundle.html",
		},
		"supplied_items": {
			"serial_and_batch_bundle": "templates/print_formats/includes/serial_and_batch_bundle.html",
		},
	}

	doc.flags.compact_item_fields = ["description", "qty", "rate", "amount", "net_rate", "net_amount"]

	if settings.compact_item_print:
		doc.child_print_templates["items"][
			"description"
		] = "templates/print_formats/includes/item_table_description.html"
		doc.flags.format_columns = format_columns


def set_print_templates_for_quotation_with_alternatives(doc, settings):
	"""Override the items table template when the Quotation contains alternative item lines,
	so that alternative rows are visually distinguished from the main items and clearly
	labelled as not contributing to the document total."""
	if doc.doctype != "Quotation":
		return

	if not any(getattr(row, "is_alternative", False) for row in doc.get("items") or []):
		return

	hex_color = frappe.get_single_value("Print Settings", "alternative_item_color") or "#9ca3af"
	doc.flags.alternative_item_palette = _derive_alternative_item_palette(hex_color)

	doc.print_templates["items"] = "templates/print_formats/includes/quotation_items_with_alternatives.html"


def set_print_templates_for_taxes(doc, settings):
	settings.show_inclusive_tax_in_print = doc.is_inclusive_tax()
	# @dokos: some print formats/templates read the flag from ``doc.flags`` (pos_invoice,
	# sales_invoice_standard, taxes_and_charges.html, total.html) while others read it from
	# ``print_settings`` (taxes.html, sales_invoice_return.html). Mirror it onto doc.flags so
	# inclusive taxes render consistently regardless of which object the template looks at.
	doc.flags.show_inclusive_tax_in_print = settings.show_inclusive_tax_in_print
	doc.print_templates.update(
		{
			"total": "templates/print_formats/includes/total.html",
			"grand_total": "templates/print_formats/includes/grand_total.html",
		}
	)

	if not doc.should_show_taxes_as_table_in_print():
		doc.print_templates.update(
			{
				"taxes": "templates/print_formats/includes/taxes.html",
			}
		)


def format_columns(display_columns, compact_fields):
	compact_fields = [*compact_fields, "image", "item_code", "item_name"]
	final_columns = []
	for column in display_columns:
		if column not in compact_fields:
			final_columns.append(column)
	return final_columns
