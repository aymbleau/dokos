# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.regional.france.vat_controls import _check_refund_threshold
from erpnext.regional.france.vat_lines import LINE_26
from erpnext.regional.france.vat_refund import (
	REASON_EVENT,
	REASON_FIRST,
	REASON_OTHER,
	files_refund_request,
	get_problems,
)
from erpnext.tests.utils import ERPNextTestSuite


def make_return(**values):
	return frappe._dict(
		{
			"company": "_Test Company",
			"period_end": "2026-03-31",
			"refund_requested": 1200,
			"is_rectificative": 0,
			"refund_reason": REASON_OTHER,
			**values,
		}
	)


class TestVatRefund(ERPNextTestSuite):
	"""The rules of the refund request (form 3519), without a bank account."""

	def test_only_a_return_that_requests_a_refund_files_a_3519(self):
		self.assertTrue(files_refund_request(make_return()))
		self.assertFalse(files_refund_request(make_return(refund_requested=0)))
		# no rectificative refund request: a second 3519 would be a second refund
		self.assertFalse(files_refund_request(make_return(is_rectificative=1)))
		self.assertEqual(get_problems(make_return(refund_requested=0, refund_reason=None)), [])

	def test_the_request_has_one_reason(self):
		self.assertEqual(get_problems(make_return()), [])
		self.assertEqual(len(get_problems(make_return(refund_reason=None))), 1)

	def test_a_transfer_or_a_cessation_needs_its_date(self):
		self.assertEqual(len(get_problems(make_return(refund_reason=REASON_EVENT))), 1)
		self.assertEqual(
			get_problems(make_return(refund_reason=REASON_EVENT, refund_event_date="2026-03-15")), []
		)

	def test_a_first_request_lists_its_invoices_and_its_bank_account(self):
		self.assertEqual(len(get_problems(make_return(refund_reason=REASON_FIRST))), 2)
		self.assertEqual(
			len(get_problems(make_return(refund_reason=REASON_FIRST, refund_comments="Facture F-0001"))), 1
		)

	def test_no_legal_minimum_after_a_cessation(self):
		amounts = {LINE_26: 300}
		self.assertEqual(
			_check_refund_threshold(amounts, frappe.utils.getdate("2026-03-31"))["status"], "Failed"
		)
		self.assertEqual(
			_check_refund_threshold(amounts, frappe.utils.getdate("2026-03-31"), event=True)["status"],
			"Passed",
		)
