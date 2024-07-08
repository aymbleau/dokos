# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import frappe
from frappe import _
from frappe.utils.nestedset import NestedSet, get_root_of

from erpnext.portal.utils import update_role_for_users


class CustomerGroup(NestedSet):
	nsm_parent_field = "parent_customer_group"

	def validate(self):
		if not self.parent_customer_group:
			self.parent_customer_group = get_root_of("Customer Group")
		self.validate_currency_for_receivable_and_advance_account()

	def validate_currency_for_receivable_and_advance_account(self):
		for x in self.accounts:
			company_default_currency = frappe.get_cached_value("Company", x.company, "default_currency")
			receivable_account_currency = None
			advance_account_currency = None

			if x.account:
				receivable_account_currency = frappe.get_cached_value(
					"Account", x.account, "account_currency"
				)

			if x.advance_account:
				advance_account_currency = frappe.get_cached_value(
					"Account", x.advance_account, "account_currency"
				)

			if receivable_account_currency and receivable_account_currency != company_default_currency:
				frappe.throw(
					_("Receivable Account: {0} must be in Company default currency: {1}").format(
						frappe.bold(x.account),
						frappe.bold(company_default_currency),
					)
				)

			if advance_account_currency and advance_account_currency != company_default_currency:
				frappe.throw(
					_("Advance Account: {0} must be in Company default currency: {1}").format(
						frappe.bold(x.advance_account), frappe.bold(company_default_currency)
					)
				)

			if (
				receivable_account_currency
				and advance_account_currency
				and receivable_account_currency != advance_account_currency
			):
				frappe.throw(
					_(
						"Both Receivable Account: {0} and Advance Account: {1} must be of same currency for company: {2}"
					).format(
						frappe.bold(x.account),
						frappe.bold(x.advance_account),
						frappe.bold(x.company),
					)
				)

	def on_update(self):
		super().on_update()
		self.validate_one_root()
		self.update_user_role()

	def update_user_role(self):
		customer_has_role_profile = frappe.get_meta("Supplier").has_field("role_profile_name")
		fields = ["name", "role_profile_name"] if customer_has_role_profile else ["name"]
		for customer in frappe.get_all(
			"Customer", filters={"disabled": 0, "customer_group": self.name}, fields=fields
		):
			frappe.enqueue(
				update_role_for_users,
				doctype="Customer",
				docname=customer.name,
				role_profile=customer.role_profile_name
				if customer_has_role_profile
				else self.role_profile_name,
			)


def get_parent_customer_groups(customer_group):
	lft, rgt = frappe.db.get_value("Customer Group", customer_group, ["lft", "rgt"])

	return frappe.db.sql(
		"""select name from `tabCustomer Group`
		where lft <= %s and rgt >= %s
		order by lft asc""",
		(lft, rgt),
		as_dict=True,
	)


def on_doctype_update():
	frappe.db.add_index("Customer Group", ["lft", "rgt"])
