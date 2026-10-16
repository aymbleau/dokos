# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.utils import add_days, now_datetime

from erpnext.regional.france.intra_eu import vies
from erpnext.regional.france.setup import make_custom_fields
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase

COMPANY = "_Test VIES Company"
COMPANY_VAT = "FR40303265045"
POST = "erpnext.regional.france.intra_eu.vies.requests.post"
GET = "erpnext.regional.france.intra_eu.vies.requests.get"
#: kept before setUp patches it
get_company_vat = vies.get_company_vat


def response(status_code=200, data=None):
	"""A fake ``requests.Response``."""
	mock = MagicMock(status_code=status_code, ok=status_code < 400)
	mock.json.return_value = data or {}
	return mock


def valid(**values):
	return response(
		data={
			"countryCode": "DE",
			"vatNumber": "123456789",
			"valid": True,
			"requestIdentifier": "WAPIAAAAZ1234567",
			"name": "Beispiel GmbH",
			"address": "Musterstraße 1, Berlin",
			**values,
		}
	)


def error(status_code, *codes):
	return response(
		status_code,
		{"actionSucceed": False, "errorWrappers": [{"error": code, "message": code} for code in codes]},
	)


def status(*unavailable):
	countries = [{"countryCode": code, "availability": "Unavailable"} for code in unavailable]
	return response(data={"vow": {"available": True}, "countries": countries})


class TestIntraEuVies(FrenchCompanyTestCase):
	COMPANY = COMPANY

	@classmethod
	def setup_class_fixtures(cls):
		if not frappe.get_meta("Customer").has_field("vies_status"):
			make_custom_fields()
			frappe.clear_cache(doctype="Customer")

	def setUp(self):
		super().setUp()
		patcher = patch.object(vies, "get_company_vat", return_value=COMPANY_VAT)
		patcher.start()
		self.addCleanup(patcher.stop)

	def make_customer(self, tax_id="DE123456789"):
		return frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": f"_Test VIES Customer {frappe.generate_hash(length=6)}",
				"customer_group": "_Test Customer Group",
				"territory": "_Test Territory",
				"tax_id": tax_id,
			}
		).insert()

	def test_a_valid_number_with_a_requester_gets_a_consultation_number(self):
		with patch(POST, return_value=valid()) as post:
			result = vies.check_vat_number("DE 123 456 789", COMPANY_VAT)

		self.assertEqual(result["status"], vies.STATUS_VALID)
		self.assertEqual(result["request_identifier"], "WAPIAAAAZ1234567")
		self.assertEqual(result["name"], "Beispiel GmbH")
		self.assertIsNone(result["error"])
		body = post.call_args.kwargs["json"]
		self.assertEqual(
			body,
			{
				"countryCode": "DE",
				"vatNumber": "123456789",
				"requesterMemberStateCode": "FR",
				"requesterNumber": "40303265045",
			},
		)
		self.assertEqual(post.call_args.kwargs["timeout"], vies.TIMEOUT)

	def test_an_invalid_number(self):
		with patch(POST, return_value=valid(valid=False, name="---", address="---", requestIdentifier="")):
			result = vies.check_vat_number("DE999999999", COMPANY_VAT)

		self.assertEqual(result["status"], vies.STATUS_INVALID)
		self.assertIsNone(result["name"])
		self.assertIsNone(result["address"])

	def test_a_malformed_number_is_invalid(self):
		with patch(POST, return_value=error(400, "INVALID_INPUT")):
			self.assertEqual(vies.check_vat_number("DE1", COMPANY_VAT)["status"], vies.STATUS_INVALID)

	def test_an_unknown_prefix_is_invalid_without_a_call(self):
		with patch(POST) as post:
			result = vies.check_vat_number("US123456789", COMPANY_VAT)
		self.assertEqual(result["status"], vies.STATUS_INVALID)
		post.assert_not_called()

	def test_a_member_state_unavailable_is_unavailable(self):
		with patch(POST, return_value=error(500, "MS_UNAVAILABLE")):
			result = vies.check_vat_number("DE123456789", COMPANY_VAT)
		self.assertEqual(result["status"], vies.STATUS_UNAVAILABLE)
		self.assertEqual(result["error"], "MS_UNAVAILABLE")

	def test_a_user_error_in_an_answer_is_unavailable(self):
		with patch(POST, return_value=valid(valid=False, userError="MS_MAX_CONCURRENT_REQ")):
			result = vies.check_vat_number("DE123456789", COMPANY_VAT)
		self.assertEqual(result["status"], vies.STATUS_UNAVAILABLE)

	def test_a_timeout_is_unavailable(self):
		with patch(POST, side_effect=requests.Timeout("read timed out")):
			result = vies.check_vat_number("DE123456789", COMPANY_VAT)
		self.assertEqual(result["status"], vies.STATUS_UNAVAILABLE)

	def test_a_greek_number_is_sent_with_el(self):
		with patch(POST, return_value=valid(countryCode="EL")) as post:
			vies.check_vat_number("EL094259216", COMPANY_VAT)
		self.assertEqual(post.call_args.kwargs["json"]["countryCode"], "EL")
		self.assertEqual(post.call_args.kwargs["json"]["vatNumber"], "094259216")

	def test_a_failed_status_call_gives_no_unavailable_country(self):
		with patch(GET, side_effect=requests.ConnectionError("down")):
			self.assertEqual(vies.get_unavailable_countries(), set())
		with patch(GET, return_value=status("EL", "MT")):
			self.assertEqual(vies.get_unavailable_countries(), {"EL", "MT"})

	def test_an_unavailable_country_is_not_called(self):
		german, greek = self.make_customer(), self.make_customer("EL094259216")
		with patch(GET, return_value=status("EL")) as get, patch(POST, return_value=valid()) as post:
			results = vies.check_customers([german.name, greek.name], COMPANY)

		get.assert_called_once()
		post.assert_called_once()
		self.assertEqual(results[german.name]["status"], vies.STATUS_VALID)
		self.assertEqual(results[greek.name]["status"], vies.STATUS_UNAVAILABLE)

	def test_a_recent_valid_check_is_not_repeated(self):
		customer = self.make_customer()
		recent = add_days(now_datetime(), -5)
		frappe.db.set_value(
			"Customer",
			customer.name,
			{"vies_status": "Valid", "vies_checked_on": recent},
			update_modified=False,
		)

		with patch(GET) as get, patch(POST) as post:
			results = vies.check_customers([customer.name], COMPANY, max_age_days=30)
		get.assert_not_called()
		post.assert_not_called()
		self.assertEqual(results[customer.name]["status"], vies.STATUS_VALID)

		with patch(GET, return_value=status()), patch(POST, return_value=valid()) as post:
			vies.check_customers([customer.name], COMPANY, max_age_days=2)
		post.assert_called_once()

	def test_the_result_is_stored_without_changing_modified(self):
		customer = self.make_customer()
		modified = frappe.db.get_value("Customer", customer.name, "modified")

		with patch(GET, return_value=status()), patch(POST, return_value=valid()):
			vies.check_customers([customer.name], COMPANY)

		stored = frappe.db.get_value(
			"Customer", customer.name, [*vies.CUSTOMER_FIELDS, "modified"], as_dict=True
		)
		self.assertEqual(stored.vies_status, vies.STATUS_VALID)
		self.assertEqual(stored.vies_request_identifier, "WAPIAAAAZ1234567")
		self.assertEqual(stored.vies_name, "Beispiel GmbH")
		self.assertEqual(stored.vies_address, "Musterstraße 1, Berlin")
		self.assertIsNotNone(stored.vies_checked_on)
		self.assertEqual(stored.modified, modified)

	def test_the_form_check_needs_write_permission_on_the_customer(self):
		customer = self.make_customer()
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "vies-reader@example.com",
				"first_name": "VIES",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)

		with self.set_user(user.name), patch(POST) as post:
			self.assertRaises(frappe.PermissionError, vies.check_customer_vat, customer.name, COMPANY)
		post.assert_not_called()

	def test_the_form_check_ignores_the_cache(self):
		customer = self.make_customer()
		frappe.db.set_value(
			"Customer", customer.name, {"vies_status": "Valid", "vies_checked_on": now_datetime()}
		)
		with patch(GET, return_value=status()), patch(POST, return_value=valid()) as post:
			result = vies.check_customer_vat(customer.name, COMPANY)
		post.assert_called_once()
		self.assertEqual(result["status"], vies.STATUS_VALID)

	def test_the_company_number_gets_the_french_prefix(self):
		with patch("frappe.get_cached_value", return_value="40 303 265 045"):
			self.assertEqual(get_company_vat(COMPANY), COMPANY_VAT)
