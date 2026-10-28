import frappe
from frappe.utils.verified_command import verify_request


def get_context(context):
	if not verify_request():
		context.success = False
		return context

	email = frappe.form_dict["email"]
	appointment_name = frappe.form_dict["appointment"]

	if email and appointment_name:
		appointment = frappe.get_doc("Appointment", appointment_name)
		appointment.set_verified(email)
		context.success = True
		return context
	else:
		context.success = False
		return context

	verify_appointment(appointment)
	# GET requests are rolled back at the end of the request unless this flag is set
	frappe.local.flags.commit = True
	context.success = True
	return context


def verify_appointment(appointment):
	# the signed link is the authorization for the Guest visitor
	appointment.email_verified = True
	appointment.status = "Open"
	appointment.save(ignore_permissions=True)
