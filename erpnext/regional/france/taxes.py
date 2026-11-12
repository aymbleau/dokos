import json

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.controllers.taxes_and_totals import get_itemised_tax
from erpnext.stock.get_item_details import PREVIOUS_ROW_CHARGE_TYPES  # @dokos


def update_itemised_tax_data(doc):
	if not doc.taxes:
		return

	itemised_tax = get_itemised_tax(doc, True)

	# Remove non tax fees
	tax_accounts = set(
		itemised_tax[item][tax].get("tax_account") for item in itemised_tax for tax in itemised_tax[item]
	)
	tax_accounts = frappe.get_all(
		"Account",
		filters={"name": ("in", list(tax_accounts)), "account_type": "Tax"},
		fields=["name", "account_number"],
	)
	valid_tax_accounts = [t.name for t in tax_accounts]
	account_numbers = {t.name: t.account_number for t in tax_accounts}  # @dokos: was t.accounr_number

	valid_itemised_tax = {}
	for item in itemised_tax:
		valid_itemised_tax[item] = {}
		for tax in itemised_tax[item]:
			if itemised_tax[item][tax].get("tax_account") in valid_tax_accounts and (
				itemised_tax[item][tax].get("tax_rate") or itemised_tax[item][tax].get("tax_amount")
			):
				valid_itemised_tax[item][tax] = itemised_tax[item][tax]

	account_amounts = get_line_tax_amounts_per_account(doc, valid_tax_accounts)  # @dokos
	# @dokos: taxes computed on another tax row (e.g. VAT on shipping), by description as in get_itemised_tax
	previous_row_charge_types = {
		tax.description: tax.charge_type for tax in doc.taxes if tax.charge_type in PREVIOUS_ROW_CHARGE_TYPES
	}

	for row in doc.items:
		if not row.item_code:
			continue

		tax_rate = 0.0
		item_tax_rate = 0.0
		item_specific_rates = []

		if row.item_tax_rate:
			item_tax_rate = frappe.parse_json(row.item_tax_rate)

		# First check if tax rate is present
		# If not then look up in item_wise_tax_detail
		if item_tax_rate:
			tax_rate += _sum_item_tax_rates(item_tax_rate)

		elif row.item_code and valid_itemised_tax.get(row.item_code):
			tax_rate = sum(
				[tax.get("tax_rate", 0) for _dummy, tax in valid_itemised_tax.get(row.item_code, {}).items()]
			)

		meta = frappe.get_meta(row.doctype)
		if meta.has_field("tax_rate"):
			row.tax_rate = flt(tax_rate, row.precision("tax_rate"))
			row.tax_amount = flt((row.base_net_amount * tax_rate) / 100, row.precision("base_net_amount"))
			row.total_amount = flt((row.base_net_amount + row.tax_amount), row.precision("total_amount"))

		row.item_tax_rate = json.dumps(
			[
				{
					"account": tax.get("tax_account"),
					"account_number": account_numbers.get(tax.get("tax_account")),
					"rate": tax.get("tax_rate", 0),
					"taxable_amount": row.get("base_net_amount"),
					# @dokos: the account's own share of the line, not the line's whole VAT
					"tax_amount": flt(
						account_amounts.get((id(row), tax.get("tax_account")), row.get("tax_amount")),
						row.precision("base_net_amount"),
					),
					# @dokos: marks the entry as not being an item tax (see is_previous_row_tax_map)
					**(
						{"charge_type": previous_row_charge_types[d]}
						if d in previous_row_charge_types
						else {}
					),
				}
				for d, tax in (item_specific_rates or valid_itemised_tax.get(row.item_code, {}).items())
			]
		)


def get_line_tax_amounts_per_account(doc, tax_accounts) -> dict:
	"""``(id(item row), account) -> base tax amount`` posted on each VAT account for each line.

	Read from the item-wise tax details of the last calculation, so a line taxed by several
	VAT rows (e.g. ``Actual`` rows imported from a web shop) gets each row's own share.
	"""
	amounts = {}
	for detail in doc.get("_item_wise_tax_details") or []:
		item, tax = detail.get("item"), detail.get("tax")
		if not item or not tax or tax.account_head not in tax_accounts:
			continue

		key = (id(item), tax.account_head)
		amounts[key] = amounts.get(key, 0.0) + flt(detail.get("amount"))

	return amounts


def get_itemised_tax_breakup_taxes(doc):
	"""Only VAT rows are columns of the itemised tax breakup.

	Shipping or fees imported as "Actual" rows are spread over every item, which reads as
	VAT on each line.
	"""
	taxes = [tax for tax in doc.taxes if not (getattr(tax, "category", None) and tax.category == "Valuation")]
	vat_accounts = set(
		frappe.get_all(
			"Account",
			filters={"name": ("in", list({tax.account_head for tax in taxes})), "account_type": "Tax"},
			pluck="name",
		)
	)

	return [tax for tax in taxes if tax.account_head in vat_accounts]


def _sum_item_tax_rates(item_tax_rate):
	"""Sum the rates of an item_tax_rate value.

	Accepts the France list format ([{"rate": ...}]) and the standard ERPNext
	format ({account: rate}). Rates may be stored as strings, and None is 0.
	"""
	if isinstance(item_tax_rate, dict):
		rates = item_tax_rate.values()
	else:
		rates = [tax.get("rate") for tax in item_tax_rate if isinstance(tax, dict)]

	return sum(flt(rate) for rate in rates)


def warn_missing_item_tax_coverage(doc) -> None:
	"""Warn when an Item or Item Group has no Item Tax Template for an active tax category.

	With tax categories in use, item tax template rows are matched strictly per
	tax category (see `_get_item_tax_template`), so each active category needs a
	row on the item or one of its item group ancestors. The alert is non blocking
	and can be disabled in Accounts Settings.
	"""
	if frappe.flags.in_migrate or frappe.flags.in_import or frappe.flags.in_patch or frappe.flags.in_install:
		return

	if doc.doctype == "Item" and (doc.disabled or not (doc.is_sales_item or doc.is_purchase_item)):
		return

	if frappe.db.get_single_value("Accounts Settings", "disable_item_tax_category_alerts"):
		return

	active_categories = frappe.get_all("Tax Category", filters={"disabled": 0}, pluck="name")
	if not active_categories:
		return

	# Only alert when tax categories actually drive the tax determination
	if not frappe.db.exists("Tax Rule", {"tax_category": ("is", "set")}):
		return

	covered = {row.tax_category for row in doc.get("taxes", []) if row.tax_category}
	covered.update(_get_item_group_tax_categories(doc))

	missing = [category for category in active_categories if category not in covered]
	if not missing:
		return

	frappe.msgprint(
		_("No Item Tax Template is defined for the following tax categories: {0}").format(
			", ".join(frappe.bold(category) for category in missing)
		),
		title=_("Tax categories without Item Tax Template"),
		indicator="orange",
	)


def _get_item_group_tax_categories(doc) -> set:
	"""Return the tax categories covered by the item group ancestors of the document."""
	from frappe.utils.nestedset import get_ancestors_of

	if doc.doctype == "Item":
		if not doc.item_group:
			return set()
		groups = [doc.item_group, *get_ancestors_of("Item Group", doc.item_group)]
	else:
		groups = get_ancestors_of("Item Group", doc.name) if not doc.is_new() else []

	categories = set()
	for group in groups:
		group_doc = frappe.get_cached_doc("Item Group", group)
		categories.update(row.tax_category for row in group_doc.get("taxes", []) if row.tax_category)
	return categories
