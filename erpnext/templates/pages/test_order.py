from contextlib import contextmanager
from unittest.mock import patch

import frappe
from bs4 import BeautifulSoup
from frappe.utils import get_html_for_route
from frappe.website.page_renderers.template_page import TemplatePage

from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.templates.pages.order import get_payment_details
from erpnext.tests.permission_test_utils import as_user, make_fenced_user
from erpnext.tests.utils import ERPNextTestSuite

# @dokos: the form goes through get_or_make_payment_request, which reuses a payable request
MAKE_PAYMENT_REQUEST = "erpnext.accounts.doctype.payment_request.payment_request.get_or_make_payment_request"


class TestOrder(ERPNextTestSuite):
	def test_pay_button_only_for_documents_the_portal_can_pay(self):
		so = make_sales_order()
		po = create_purchase_order()

		with patch.object(frappe, "get_installed_apps", return_value=["frappe", "erpnext", "payments"]):
			self.assertEqual(get_payment_details(so), (True, so.grand_total))
			self.assertEqual(get_payment_details(po), (False, 0))

	def test_pay_button_is_a_post_form_to_make_payment_request(self):
		so = make_sales_order(customer="_Test Customer")
		user = make_fenced_user("_test_portal_payer@example.com", ["Customer"])
		customer = frappe.get_doc("Customer", "_Test Customer")
		customer.append("portal_users", {"user": user})
		customer.save()

		restore_local_request(self)  # @dokos
		installed_apps = [*frappe.get_installed_apps(), "payments"]
		with (
			as_user(user),
			patch.object(frappe, "get_installed_apps", return_value=installed_apps),
			render_erpnext_order_page(),  # @dokos
		):
			frappe.session.data.csrf_token = "portal-csrf-token"
			html = get_html_for_route(f"/orders/{so.name}")

		pay_button = BeautifulSoup(html, "html.parser").find(id="pay-for-order")
		form = pay_button.find_parent("form")
		fields = {field["name"]: field["value"] for field in form.find_all("input", type="hidden")}

		self.assertEqual(pay_button.name, "button")
		self.assertEqual(form["method"], "post")
		self.assertEqual(form["action"], f"/api/method/{MAKE_PAYMENT_REQUEST}")
		self.assertEqual(
			fields,
			{
				"dn": so.name,
				"dt": "Sales Order",
				"submit_doc": "1",
				"order_type": "Shopping Cart",
				"csrf_token": "portal-csrf-token",
			},
		)


def restore_local_request(test_case):  # @dokos
	"""Put frappe.local.request back as it was: setting it to None breaks later print tests."""
	had_request = hasattr(frappe.local, "request")
	previous = getattr(frappe.local, "request", None)

	def restore():
		if had_request:
			frappe.local.request = previous
		elif hasattr(frappe.local, "request"):
			del frappe.local.request

	test_case.addCleanup(restore)


@contextmanager
def render_erpnext_order_page():  # @dokos
	"""Serve erpnext's order page even when webshop, which ships its own order page, is installed.

	The last installed app wins both the page lookup and the template load (by the relative
	path templates/pages/order.html), so webshop's page would hide erpnext's one.
	"""
	page_apps = [app for app in frappe.get_active_apps() if app != "webshop"]
	set_page_properties = TemplatePage.set_page_properties

	def set_app_template(page):
		set_page_properties(page)
		page.context.template = f"{page.app}/{page.template_path}"

	with (
		patch.object(frappe, "get_active_apps", return_value=page_apps),
		patch.object(TemplatePage, "set_page_properties", set_app_template),
	):
		yield
