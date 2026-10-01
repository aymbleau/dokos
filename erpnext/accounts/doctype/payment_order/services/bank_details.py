# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the "Add bank details" fix of the Payment Order checks.

A row whose supplier account has no IBAN gets it (and its BIC) on that Bank Account. A row with
no account at all gets a new Bank Account for its supplier, made the supplier's default and set on
every row of that supplier still without an account (draft orders only: the rows of a submitted
order can't change)."""

import frappe
from frappe import _
from frappe.utils import cstr

from erpnext.accounts.sepa.file_builder import normalize_bic, normalize_iban


def set_reference_bank_details(
	payment_order: str,
	reference_row: str,
	iban: str,
	bic: str | None = None,
	bank: str | None = None,
) -> str:
	"""Record the IBAN/BIC of the beneficiary of a row; return the Bank Account name."""
	order = frappe.get_doc("Payment Order", payment_order)
	order.check_permission("read")
	row = next((row for row in order.references if row.name == reference_row), None)
	if not row:
		frappe.throw(_("Row {0} is not a row of Payment Order {1}").format(reference_row, order.name))
	if not row.supplier:
		frappe.throw(_("Row {0} has no supplier").format(row.idx))

	iban = validate_iban(iban)
	bic = normalize_bic(bic)

	if row.bank_account:
		_update_bank_account(row.bank_account, row.supplier, iban, bic)
		return row.bank_account

	if order.docstatus != 0:
		frappe.throw(_("The bank account of a submitted Payment Order can't be changed"))
	order.check_permission("write")
	bank_account = _create_supplier_bank_account(row.supplier, iban, bic, bank)
	for other in order.references:
		if other.supplier == row.supplier and not other.bank_account:
			other.bank_account = bank_account
	order.save()
	return bank_account


def validate_iban(iban: str) -> str:
	from schwifty import IBAN
	from schwifty.exceptions import SchwiftyException

	iban = normalize_iban(iban)
	try:
		IBAN(iban)
	except SchwiftyException as e:
		frappe.throw(
			_("{0} is not a valid IBAN: {1}").format(frappe.bold(iban), cstr(e)), title=_("Invalid IBAN")
		)
	return iban


def _update_bank_account(name: str, supplier: str, iban: str, bic: str) -> None:
	account = frappe.get_doc("Bank Account", name)
	account.check_permission("write")
	if account.is_company_account or (account.party and account.party != supplier):
		frappe.throw(
			_("Bank account {0} is not an account of supplier {1}").format(
				frappe.bold(name), frappe.bold(supplier)
			)
		)
	account.iban = iban
	if bic:
		account.swift_number = bic
	account.save()


def _create_supplier_bank_account(supplier: str, iban: str, bic: str, bank: str | None) -> str:
	frappe.has_permission("Bank Account", "create", throw=True)
	frappe.has_permission("Supplier", "write", supplier, throw=True)
	existing = frappe.db.get_value(
		"Bank Account", {"party_type": "Supplier", "party": supplier, "iban": iban, "disabled": 0}
	)
	if existing:
		account_name = existing
	else:
		account_name = _insert_supplier_bank_account(supplier, iban, bic, bank)
	frappe.db.set_value("Supplier", supplier, "default_bank_account", account_name)
	return account_name


def _insert_supplier_bank_account(supplier: str, iban: str, bic: str, bank: str | None) -> str:
	if not bank:
		frappe.throw(_("Select the bank of the new bank account"), title=_("Missing bank"))

	supplier_name = frappe.db.get_value("Supplier", supplier, "supplier_name") or supplier
	account = frappe.new_doc("Bank Account")
	account.update(
		{
			# the name is "<account name> - <bank>": the end of the IBAN keeps it unique
			"account_name": f"{supplier_name} {iban[-4:]}",
			"bank": bank,
			"party_type": "Supplier",
			"party": supplier,
			"iban": iban,
			"swift_number": bic,
			"is_default": 1,
		}
	)
	account.insert()
	return account.name
