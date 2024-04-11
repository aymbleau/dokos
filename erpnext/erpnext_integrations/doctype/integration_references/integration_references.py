# Copyright (c) 2023, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from payments.payment_gateways.doctype.stancer_settings.api import StancerCustomer
from payments.payment_gateways.doctype.stripe_settings.api.customer import StripeCustomer


class IntegrationReferences(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		customer: DF.Link
		customer_name: DF.Data | None
		gocardless_customer_id: DF.Data | None
		gocardless_settings: DF.Link | None
		stancer_customer_id: DF.Data | None
		stancer_settings: DF.Link | None
		stripe_customer_id: DF.Data | None
		stripe_settings: DF.Link | None
	# end: auto-generated types

	pass


def can_make_immediate_payment(payment_request, controller):
	customer = payment_request.get_customer()
	if not customer:
		return

	if controller.doctype == "Stripe Settings":
		stripe_customer_id = frappe.db.get_value(
			"Integration References",
			dict(customer=customer, stripe_settings=controller.name),
			"stripe_customer_id",
		)

		if stripe_customer_id:
			stripe_customer = StripeCustomer(controller).get(stripe_customer_id)
			has_default_source = bool(stripe_customer.get("default_source"))
			has_default_payment_method = bool(
				stripe_customer.get("invoice_settings", {}).get("default_payment_method")
			)
			return has_default_source or has_default_payment_method

	elif controller.doctype == "GoCardless Settings":
		return bool(controller.check_mandate_validity(payment_request.get_customer()).get("mandate"))

	elif controller.doctype == "Stancer Settings":
		stancer_customer_id = frappe.db.get_value(
			"Integration References",
			dict(customer=customer, stancer_settings=controller.name),
			"stancer_customer_id",
		)

		if stancer_customer_id:
			stancer_customer = StancerCustomer(controller).get(stancer_customer_id)
			# has_default_source = bool(stripe_customer.get("default_source"))
			# has_default_payment_method = bool(stripe_customer.get("invoice_settings", {}).get("default_payment_method"))
			# return has_default_source or has_default_payment_method
