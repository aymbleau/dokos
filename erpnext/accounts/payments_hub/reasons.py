# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: why a customer payment failed, in words a person can act on.

A gateway reports a refused card payment with a code (``51``, ``insufficient_funds``…) and the bank
reports a returned SEPA debit with an R-code (``AM04``…). This module reads the code where each
source keeps it and sorts it into what to do next:

- ``soft``: the same payment method may work later (insufficient funds, issuer unavailable): retry.
- ``auth``: the bank wants the customer to authenticate: send them a payment link.
- ``hard``: the payment method no longer works (expired, lost, closed account): ask for another one.
- ``dispute``: the customer refused or disputed the payment: talk to them before anything else."""

import ast
import json

from frappe import _
from frappe.utils import add_days, add_months, get_first_day, getdate

SOFT = "soft"
AUTH = "auth"
HARD = "hard"
DISPUTE = "dispute"

# card response codes (ISO 8583 / CB, as Stancer and most acquirers report them)
CARD_CODES = {
	"05": (SOFT, "Do not honour"),
	"51": (SOFT, "Insufficient funds"),
	"61": (SOFT, "Withdrawal limit exceeded"),
	"65": (SOFT, "Too many payments on the card"),
	"75": (SOFT, "Too many PIN attempts"),
	"91": (SOFT, "Card issuer unavailable"),
	"96": (SOFT, "Payment system error"),
	"A1": (AUTH, "Customer authentication required"),
	"1A": (AUTH, "Customer authentication required"),
	"04": (HARD, "Card withdrawn by the bank"),
	"07": (HARD, "Card withdrawn by the bank"),
	"12": (HARD, "Transaction not allowed"),
	"14": (HARD, "Invalid card number"),
	"33": (HARD, "Card expired"),
	"41": (HARD, "Card reported lost"),
	"43": (HARD, "Card reported stolen"),
	"54": (HARD, "Card expired"),
	"57": (HARD, "Not allowed for this card"),
	"59": (HARD, "Suspected fraud"),
	"62": (HARD, "Card restricted"),
	"63": (HARD, "Security rules not met"),
	"R1": (DISPUTE, "Customer revoked this payment"),
	"R3": (DISPUTE, "Customer revoked every recurring payment"),
}

# decline codes of gateways that name them (Stripe, GoCardless, Braintree…)
NAMED_CODES = {
	"insufficient_funds": (SOFT, "Insufficient funds"),
	"do_not_honor": (SOFT, "Do not honour"),
	"generic_decline": (SOFT, "Declined by the bank"),
	"try_again_later": (SOFT, "Bank unavailable, try again later"),
	"processing_error": (SOFT, "Payment system error"),
	"authentication_required": (AUTH, "Customer authentication required"),
	"expired_card": (HARD, "Card expired"),
	"lost_card": (HARD, "Card reported lost"),
	"stolen_card": (HARD, "Card reported stolen"),
	"incorrect_number": (HARD, "Invalid card number"),
	"card_not_supported": (HARD, "Card not supported"),
	"fraudulent": (HARD, "Suspected fraud"),
	"mandate_cancelled": (HARD, "Mandate cancelled"),
	"bank_account_closed": (HARD, "Bank account closed"),
	"refer_to_payer": (DISPUTE, "Refused by the customer's bank: ask the customer"),
	"refund_requested": (DISPUTE, "Customer asked their bank for a refund"),
	"charged_back": (DISPUTE, "Customer disputed the payment"),
}

# SEPA direct debit return codes (EPC R-transactions)
SEPA_CODES = {
	"AM04": (SOFT, "Insufficient funds"),
	"MS03": (SOFT, "Refused by the bank, no reason given"),
	"AC01": (HARD, "Account number incorrect"),
	"AC04": (HARD, "Account closed"),
	"AC06": (HARD, "Account blocked"),
	"AC13": (HARD, "Account of a consumer, not allowed for B2B"),
	"AG01": (HARD, "Direct debit not allowed on this account"),
	"AG02": (HARD, "Invalid operation code"),
	"AM05": (HARD, "Duplicate collection"),
	"BE05": (HARD, "Creditor identifier unknown"),
	"FF01": (HARD, "Invalid file format"),
	"MD01": (DISPUTE, "No valid mandate"),
	"MD02": (HARD, "Mandate data missing or incorrect"),
	"MD06": (DISPUTE, "Customer asked their bank for a refund"),
	"MD07": (HARD, "Account holder deceased"),
	"MS02": (DISPUTE, "Refused by the customer"),
	"RC01": (HARD, "BIC incorrect"),
	"RR01": (HARD, "Regulatory reason"),
	"RR02": (HARD, "Regulatory reason"),
	"RR03": (HARD, "Regulatory reason"),
	"RR04": (HARD, "Regulatory reason"),
	"SL01": (HARD, "Blocked by the customer's bank"),
}

# where gateways put the decline code in the payload they send or return
CODE_KEYS = ("decline_code", "failure_code", "reason_code", "response", "response_code", "code", "cause")
MESSAGE_KEYS = ("failure_message", "description", "message", "reason")
NESTED_KEYS = ("last_payment_error", "details", "error", "outcome", "charge")


def parse_payload(value) -> dict:
	"""A stored gateway payload as a dict: JSON, or the Python repr older sessions were saved with."""
	if isinstance(value, dict):
		return value
	if not value or not isinstance(value, str):
		return {}
	for parser in (json.loads, ast.literal_eval):
		try:
			parsed = parser(value)
		except (ValueError, SyntaxError, TypeError):
			continue
		if isinstance(parsed, dict):
			return parsed
	return {}


def find_code(payload: dict) -> tuple[str | None, str | None]:
	"""``(code, message)`` from a gateway payload, looking one level into the usual nested objects."""
	candidates = [payload] + [payload[key] for key in NESTED_KEYS if isinstance(payload.get(key), dict)]
	code = message = None
	for candidate in candidates:
		code = code or next((str(candidate[key]) for key in CODE_KEYS if candidate.get(key)), None)
		message = message or next(
			(
				str(candidate[key])
				for key in MESSAGE_KEYS
				if isinstance(candidate.get(key), str) and candidate[key]
			),
			None,
		)
	return code, message


def describe(code: str | None, message: str | None = None, source: str | None = None) -> dict:
	"""``{code, label, kind, source}``: ``kind`` is ``soft``, ``auth``, ``hard``, ``dispute`` or
	``None`` when the code is unknown (then ``label`` is the gateway's own message, if any)."""
	code = (code or "").strip() or None
	kind, label = None, None
	if code:
		known = SEPA_CODES.get(code.upper()) or CARD_CODES.get(code.upper()) or NAMED_CODES.get(code.lower())
		if known:
			kind, label = known[0], _(known[1])
	if not label:
		label = message or (_("Code {0}").format(code) if code else _("No reason given by the gateway"))
	return {"code": code, "label": label, "kind": kind, "source": source}


def suggested_retry_date(reason: dict, failed_on=None):
	"""When to try the same payment method again (today at the earliest); ``None`` when a retry is
	pointless.

	Insufficient funds or a limit reached: after the 1st of next month (payday). Any other soft
	decline: three days later."""
	if reason.get("kind") != SOFT:
		return None
	failed_on = getdate(failed_on) if failed_on else getdate()
	if (reason.get("code") or "").upper() in ("51", "61", "65", "AM04") or reason.get(
		"code"
	) == "insufficient_funds":
		suggested = add_days(get_first_day(add_months(failed_on, 1)), 1)
	else:
		suggested = add_days(failed_on, 3)
	# a failure seen late is retried now, never on a date already past
	return max(suggested, getdate())


def can_re_present(reason: dict) -> bool:
	"""A returned debit goes in a new file only after a soft return: re-presenting a refused or
	disputed one under the same mandate is refused again and costs a second bank fee."""
	return reason.get("kind") in (SOFT, None)
