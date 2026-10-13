# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils.nestedset import NestedSet, get_root_of

# @dokos: no-op that marks a label for extraction (babel keyword); frappe has no N_ on this branch
from erpnext.setup.utils import identity as N_

ROOT_CATEGORY = N_("All Cash Flow Categories")


class CashFlowCategory(NestedSet):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.cash_flow_account_mapping.cash_flow_account_mapping import (
			CashFlowAccountMapping,
		)

		account_mappings: DF.Table[CashFlowAccountMapping]
		category_name: DF.Data
		color: DF.Color | None
		description: DF.SmallText | None
		disabled: DF.Check
		flow: DF.Literal["Inflow", "Outflow", "Transfer"]
		forecast_source: DF.Literal[
			"",
			"Receivables",
			"Sales Orders",
			"Subscriptions",
			"Repeated Sales Invoices",
			"Payables",
			"Purchase Orders",
			"Repeated Purchase Invoices",
			"Expense Claims",
			"Payroll",
			"Payroll Liabilities",
			"VAT",
			"Unreconciled Payments",
			"Repeated Journal Entries",
			"Other Taxes",
			"SEPA Direct Debits",
			"Payment Orders",
			"Unreconciled Journal Entries",
			"PSP Payouts",
			"Employee Advances",
			"Pending Bank Transactions",
			"Recurring Bank Patterns",
			"Trade Bills",
		]
		is_group: DF.Check
		lft: DF.Int
		old_parent: DF.Link | None
		parent_cash_flow_category: DF.Link | None
		rgt: DF.Int
		sort_order: DF.Int
	# end: auto-generated types

	nsm_parent_field = "parent_cash_flow_category"

	def validate(self):
		if self.category_name != ROOT_CATEGORY and not self.parent_cash_flow_category:
			self.parent_cash_flow_category = get_root_of("Cash Flow Category") or ensure_root().name

		if self.parent_cash_flow_category and not self.is_group:
			parent_flow = frappe.db.get_value("Cash Flow Category", self.parent_cash_flow_category, "flow")
			if parent_flow and self.parent_cash_flow_category != ROOT_CATEGORY and parent_flow != self.flow:
				frappe.throw(
					_("Category {0} must have the same flow as its parent {1} ({2})").format(
						self.category_name, self.parent_cash_flow_category, _(parent_flow)
					)
				)

		self.validate_mappings()

	def validate_mappings(self):
		seen = set()
		for row in self.account_mappings:
			row.account_number_prefix = (row.account_number_prefix or "").strip()
			if not row.account_number_prefix and not row.account:
				frappe.throw(_("Row {0}: set an account number prefix or an account").format(row.idx))
			key = (row.account_number_prefix, row.account, row.chart_of_accounts)
			if key in seen:
				frappe.throw(_("Row {0}: duplicate mapping").format(row.idx))
			seen.add(key)

	def on_update(self):
		super().on_update()
		clear_resolver_cache()

	def on_trash(self):
		super().on_trash()
		clear_resolver_cache()


def ensure_root():
	"""Create the invisible root of the tree if it does not exist yet."""
	if frappe.db.exists("Cash Flow Category", ROOT_CATEGORY):
		return frappe.get_doc("Cash Flow Category", ROOT_CATEGORY)

	root = frappe.get_doc(
		{
			"doctype": "Cash Flow Category",
			"category_name": ROOT_CATEGORY,
			"flow": "Inflow",
			"is_group": 1,
			"parent_cash_flow_category": "",
		}
	)
	root.flags.ignore_mandatory = True
	root.insert(ignore_permissions=True)
	return root


def clear_resolver_cache():
	frappe.cache.delete_value("cash_flow_category_mappings")


def on_doctype_update():
	frappe.db.add_index("Cash Flow Category", ["lft", "rgt"])
