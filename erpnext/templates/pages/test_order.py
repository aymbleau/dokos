from contextlib import contextmanager
from unittest.mock import patch

import frappe
from bs4 import BeautifulSoup
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.utils import get_html_for_route
from frappe.website.page_renderers.template_page import TemplatePage

from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_invoice
from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.templates.pages.order import get_context, get_payment_details
from erpnext.tests.permission_test_utils import as_user, make_fenced_user
from erpnext.tests.utils import ERPNextTestSuite

# @dokos: the portal form reuses an existing payable payment request.
MAKE_PAYMENT_REQUEST = "erpnext.accounts.doctype.payment_request.payment_request.get_or_make_payment_request"
MAKE_PORTAL_PURCHASE_INVOICE = (
	"erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_invoice_from_portal"
)


class TestOrder(ERPNextTestSuite):
	@ERPNextTestSuite.change_settings("Buying Settings", {"show_pay_button": 0})
	def test_buying_pay_button_setting_skips_selling_documents(self):
		so = make_sales_order()
		po = create_purchase_order()
		user = make_fenced_user("_test_portal_payer@example.com", ["Accounts User"])

		with (
			as_user(user),
			patch.object(frappe, "get_installed_apps", return_value=["frappe", "erpnext", "payments"]),
		):
			self.assertEqual(get_payment_details(so), (True, so.grand_total))
			self.assertEqual(get_payment_details(po), (False, 0))

	def test_pay_button_matches_portal_payment_permissions(self):
		so = make_sales_order()
		invoice = create_sales_invoice()
		user = make_portal_user("_test_portal_customer@example.com", so.customer)  # @dokos
		accounts_user = make_fenced_user("_test_portal_accounts@example.com", ["Accounts User"])
		cancelled_order = make_sales_order()
		cancelled_order.cancel()

		for payer, doc, allowed in (
			# @dokos: a portal customer pays its own documents through the Shopping Cart flow
			(user, so, True),
			(user, invoice, True),
			(user, make_sales_order(customer="_Test Customer 1"), False),
			(user, make_sales_order(do_not_submit=True), False),
			(user, cancelled_order, False),
			(user, create_purchase_order(), False),
			(accounts_user, so, True),
			("Guest", so, False),
		):
			with (
				self.subTest(payer=payer, doctype=doc.doctype, name=doc.name),
				as_user(payer),
				patch.object(frappe, "get_installed_apps", return_value=["frappe", "erpnext", "payments"]),
			):
				self.assertEqual(get_payment_details(doc), (True, doc.grand_total) if allowed else (False, 0))

	def test_pay_button_is_hidden_for_purchase_documents(self):
		purchase_order = create_purchase_order(qty=1, rate=100)
		purchase_invoice = make_purchase_invoice(purchase_order.name)
		purchase_invoice.insert()
		purchase_invoice.submit()
		user = make_fenced_user("purchase-portal-payments@example.com", ["Accounts User", "Purchase User"])

		installed_apps = frappe.get_installed_apps()  # @dokos: keep hrms and co. for get_context
		for doc in (purchase_order, purchase_invoice):
			with (
				self.subTest(doctype=doc.doctype),
				as_user(user),
				patch.object(frappe, "get_installed_apps", return_value=[*installed_apps, "payments"]),
				patch.dict(frappe.form_dict, {"doctype": doc.doctype, "name": doc.name}),
			):
				self.assertTrue(frappe.has_permission("Payment Request", "create"))
				self.assertTrue(doc.has_permission("read"))
				context = frappe._dict()
				get_context(context)
				self.assertFalse(context.show_pay_button)
				self.assertEqual(context.pay_amount, 0)
				template = frappe.get_template("erpnext/templates/pages/order.html")
				header = "".join(template.blocks["header_actions"](template.new_context(context)))
				self.assertIsNone(BeautifulSoup(header, "html.parser").find(id="pay-for-order"))

	def test_make_purchase_invoice_is_a_post_form(self):
		purchase_order = create_purchase_order(qty=1, rate=100)
		user = make_fenced_user("purchase-portal-invoice@example.com", ["Accounts User", "Purchase User"])

		with (
			as_user(user),
			patch.dict(frappe.form_dict, {"doctype": purchase_order.doctype, "name": purchase_order.name}),
		):
			frappe.session.data.csrf_token = 'portal-csrf-token"<&'
			context = frappe._dict()
			get_context(context)
			template = frappe.get_template("erpnext/templates/pages/order.html")
			header = "".join(template.blocks["header_actions"](template.new_context(context)))

		button = BeautifulSoup(header, "html.parser").find(attrs={"data-action": "make_purchase_invoice"})
		form = button.find_parent("form")
		fields = {field["name"]: field["value"] for field in form.find_all("input", type="hidden")}

		self.assertEqual(button.name, "button")
		self.assertEqual(form["method"], "post")
		self.assertEqual(form["action"], f"/api/method/{MAKE_PORTAL_PURCHASE_INVOICE}")
		self.assertEqual(
			fields, {"purchase_order_name": purchase_order.name, "csrf_token": 'portal-csrf-token"<&'}
		)

	def test_pay_button_is_a_post_form_to_make_payment_request(self):
		so = make_sales_order(customer="_Test Customer")
		user = make_fenced_user("_test_portal_payer@example.com", ["Accounts User"])

		installed_apps = [*frappe.get_installed_apps(), "payments"]
		with (
			as_user(user),
			patch.object(frappe, "get_installed_apps", return_value=installed_apps),
			patch.dict(frappe.form_dict, {"doctype": so.doctype, "name": so.name}),
			patch.dict(frappe.session.data, {"csrf_token": 'portal-csrf-token"<&'}),
		):
			context = frappe._dict()
			get_context(context)
			template = frappe.get_template("erpnext/templates/pages/order.html")
			html = "".join(template.blocks["header_actions"](template.new_context(context)))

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
				"csrf_token": 'portal-csrf-token"<&',
			},
		)

	def test_desk_user_does_not_see_fields_above_their_permlevel(self):
		make_property_setter("Sales Order Item", "qty", "permlevel", 1, "Int")  # @dokos
		make_property_setter("Sales Order Item", "item_name", "permlevel", 1, "Int")  # @dokos
		make_property_setter("Sales Order Item", "rate", "permlevel", 1, "Int")
		make_property_setter("Sales Order Item", "amount", "permlevel", 1, "Int")
		make_property_setter("Sales Order", "grand_total", "permlevel", 1, "Int")
		so = make_sales_order(qty=3, rate=987.65)
		user = make_fenced_user("_test_portal_sales_user@example.com", ["Sales User"])

		with as_user(user):
			html = get_order_page_content(so)  # @dokos

		page = BeautifulSoup(html, "html.parser")
		self.assertEqual(page.select_one(".order-rate").get_text(strip=True), "")
		# @dokos: the macro is in order_macros.html, shared with the material request page
		self.assertEqual(page.select_one(".order-qty").get_text(strip=True), "Qty ()")
		self.assertEqual(page.select_one(".no-image-cart-item").get_text(strip=True), "NA")
		self.assertNotIn("987.65", html)
		self.assertNotIn("2,962.95", html)

	def test_pay_button_is_hidden_when_a_desk_user_cannot_see_the_total(self):  # @dokos
		make_property_setter("Sales Order", "grand_total", "permlevel", 1, "Int")
		make_property_setter("Sales Order", "rounded_total", "permlevel", 1, "Int")
		make_property_setter("Sales Order", "advance_paid", "permlevel", 1, "Int")
		so = make_sales_order(qty=3, rate=987.65)
		user = make_fenced_user("_test_portal_sales_user@example.com", ["Sales User"])

		installed_apps = [*frappe.get_installed_apps(), "payments"]
		with (
			as_user(user),
			patch.object(frappe, "get_installed_apps", return_value=installed_apps),
			patch.dict(frappe.form_dict, {"doctype": so.doctype, "name": so.name}),
		):
			context = frappe._dict()
			get_context(context)

		self.assertFalse(context.show_pay_button)
		self.assertEqual(context.pay_amount, 0)

	def test_portal_customer_sees_fields_above_their_permlevel(self):  # @dokos
		make_property_setter("Sales Order", "grand_total", "permlevel", 1, "Int")
		so = make_sales_order(qty=3, rate=987.65)
		user = make_portal_user("_test_portal_customer@example.com", so.customer)

		with as_user(user), patch.dict(frappe.form_dict, {"doctype": so.doctype, "name": so.name}):
			context = frappe._dict()
			get_context(context)

		self.assertEqual(context.doc.grand_total, so.grand_total)

	def test_refused_and_missing_documents_render_the_same_page(self):
		portal_user = make_portal_user("_test_portal_payer@example.com", "_Test Customer")
		other_customers_order = make_sales_order(customer="_Test Customer 1").name
		restore_local_request(self)  # @dokos

		for user, doctype, name in (
			("Guest", "Sales Order", other_customers_order),
			("Guest", "User", "Administrator"),
			(portal_user, "Sales Order", other_customers_order),
			(portal_user, "Customer", "_Test Customer"),
		):
			with self.subTest(user=user, doctype=doctype), as_user(user):
				self.assertEqual(
					render_order_page(doctype, name), render_order_page(doctype, "_test-missing-document")
				)


def render_order_page(doctype, name):
	with patch.dict(frappe.form_dict, {"doctype": doctype, "name": name}), use_erpnext_order_page():
		html = get_html_for_route("/order")

	# only the page body; the first render in a process can add footer scripts
	return str(BeautifulSoup(html, "html.parser").find("main"))


@contextmanager
def use_erpnext_order_page():  # @dokos
	"""webshop ships its own order page; hide it from the page lookup only."""
	set_template_path = TemplatePage.set_template_path
	page_apps = [app for app in frappe.get_installed_apps() if app != "webshop"]

	def set_erpnext_template_path(page):
		with patch.object(frappe, "get_installed_apps", return_value=page_apps):
			set_template_path(page)

	with patch.object(TemplatePage, "set_template_path", set_erpnext_template_path):
		yield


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


def get_order_page_content(doc):  # @dokos
	"""Render erpnext's own order page: webshop ships one for the same route and would hide it."""
	with patch.dict(frappe.form_dict, {"doctype": doc.doctype, "name": doc.name}):
		context = frappe._dict()
		get_context(context)

	macros = frappe.get_template("erpnext/templates/includes/order/order_macros.html").module
	context.item_name_and_description = macros.item_name_and_description
	template = frappe.get_template("erpnext/templates/pages/order.html")
	return "".join(template.blocks["page_content"](template.new_context(context)))


def make_portal_user(email, customer):  # @dokos
	"""A website user linked to `customer` as a portal user, without Payment Request permissions."""
	user = make_fenced_user(email, ["Customer"])
	customer = frappe.get_doc("Customer", customer)
	if user not in [row.user for row in customer.portal_users]:
		customer.append("portal_users", {"user": user})
		customer.save()
	return user
