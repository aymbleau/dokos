# @dokos
"""Down payment (acompte) accounting service.

Encapsulates the Dokos down-payment behaviour that the erpnext-refactoring PR
dropped, re-homed onto the new service layer. Shared by Sales Invoice and
Purchase Invoice (via their GL composers).
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import flt, fmt_money

import erpnext


class DownPaymentService:
	def __init__(self, doc):
		self.doc = doc

	def validate_order(self) -> None:
		"""A down payment invoice is made against exactly one order: a Sales Order for a
		Sales Invoice, a Purchase Order for a Purchase Invoice. Returns are checked through
		the invoice they return against."""
		doc = self.doc
		if not doc.get("is_down_payment_invoice") or doc.get("is_return"):
			return

		order_doctype, order_field = (
			("Sales Order", "sales_order")
			if doc.doctype == "Sales Invoice"
			else ("Purchase Order", "purchase_order")
		)
		orders = {item.get(order_field) for item in doc.get("items")}
		if None in orders or "" in orders:
			frappe.throw(
				_("Down payment invoices must be made against a {0}.").format(_(order_doctype)),
				title=_("Missing {0}").format(_(order_doctype)),
			)
		if len(orders) > 1:
			frappe.throw(
				_("Down payment invoices can only be made against a single {0}.").format(_(order_doctype))
			)

	def warn_unpaid_down_payments(self) -> None:
		"""Warn when the invoice bills an order that still has an unpaid down payment invoice.

		A final invoice can only deduct a down payment through its payment. Until the down
		payment invoice is paid, the party owes both the down payment and the full final
		invoice."""
		doc = self.doc
		if doc.get("is_down_payment_invoice") or doc.get("is_return") or doc.docstatus != 0:
			return

		order_field = "sales_order" if doc.doctype == "Sales Invoice" else "purchase_order"
		orders = {item.get(order_field) for item in doc.get("items") if item.get(order_field)}
		if not orders:
			return

		invoice = frappe.qb.DocType(doc.doctype)
		invoice_item = frappe.qb.DocType(f"{doc.doctype} Item")
		unpaid = (
			frappe.qb.from_(invoice)
			.inner_join(invoice_item)
			.on(invoice_item.parent == invoice.name)
			.select(invoice.name, invoice_item[order_field], invoice.outstanding_amount, invoice.currency)
			.where(invoice.is_down_payment_invoice == 1)
			.where(invoice.docstatus == 1)
			.where(invoice.outstanding_amount > 0)
			.where(invoice_item[order_field].isin(list(orders)))
			.where(invoice.name != (doc.name or ""))
			.distinct()
		).run(as_dict=True)
		if not unpaid:
			return

		lines = "".join(
			"<li>{}</li>".format(
				_("{0} for {1}: {2} still to be paid").format(
					frappe.bold(row.name),
					frappe.bold(row[order_field]),
					fmt_money(row.outstanding_amount, currency=row.currency),
				)
			)
			for row in unpaid
		)
		frappe.msgprint(
			_(
				"The following down payment invoices are not fully paid. This invoice can only deduct a down payment once it is paid: until then, the amount is invoiced twice."
			)
			+ f"<ul>{lines}</ul>"
			+ _("Record the payment of the down payment first, then add it in the advances of this invoice."),
			title=_("Unpaid down payment"),
			indicator="orange",
		)

	def is_down_payment_return(self) -> bool:
		doc = self.doc
		return bool(
			doc.get("is_return")
			and doc.get("return_against")
			and frappe.db.get_value(doc.doctype, doc.return_against, "is_down_payment_invoice")
		)

	def make_final_invoice_entries(self, gl_entries):
		"""
		Adjust GL entries for the final invoice to reflect only the allocated portion
		of the down payment.

		Every GL line of the down payment invoice is scaled by the same ratio
		(allocated amount / amount on the party account) and reversed on the final
		invoice. A balanced booking scaled by a constant stays balanced, whatever the
		accounts it was split across (liability, VAT booked to a separate account,
		round off...).

		All allocations are first accumulated into per-account deltas. The deltas are
		applied to gl_entries only after the full loop, so that several partial
		allocations against the same down payment are summed before touching any entry.
		"""
		doc = self.doc
		party_account = doc.debit_to if doc.doctype == "Sales Invoice" else doc.credit_to
		party_acc_field = (
			"debit_in_account_currency" if doc.doctype == "Sales Invoice" else "credit_in_account_currency"
		)
		# {account: {"debit": Δ, "debit_in_account_currency": Δ, "credit": Δ, "credit_in_account_currency": Δ}}
		account_deltas: dict[str, dict] = {}
		# {account: (party_type, party, cost_center)} — copied from the down payment invoice's
		# own GL line, used to create new GL entry rows after the loop
		dp_account_templates: dict[str, tuple] = {}

		for d in doc.get("advances"):
			if not (
				flt(d.allocated_amount) > 0
				and d.reference_type == "Payment Entry"
				and bool(frappe.get_doc(d.reference_type, d.reference_name).run_method("is_down_payment"))
			):
				continue

			dp_invoice_gl_entries = self._get_down_payment_invoice_gl_entries(d.reference_name)
			if not dp_invoice_gl_entries:
				continue

			# Amount on the party account (always TTC): basis for the balance check and the ratio
			total_dp_amount_acc = sum(
				flt(entry[party_acc_field])
				for entry in dp_invoice_gl_entries
				if entry["account"] == party_account
			)
			if not total_dp_amount_acc:
				continue

			self._validate_remaining_balance(d, total_dp_amount_acc)

			# Each line carries its own company-currency amount, so scaling both currency
			# fields line by line needs no derived exchange rate.
			ratio = flt(d.allocated_amount) / total_dp_amount_acc
			for entry in dp_invoice_gl_entries:
				account = entry["account"]
				deltas = account_deltas.setdefault(
					account,
					{
						"debit": 0.0,
						"debit_in_account_currency": 0.0,
						"credit": 0.0,
						"credit_in_account_currency": 0.0,
					},
				)
				debit_acc = flt(entry["debit_in_account_currency"]) * ratio
				credit_acc = flt(entry["credit_in_account_currency"]) * ratio
				debit_comp = flt(entry["debit"]) * ratio
				credit_comp = flt(entry["credit"]) * ratio
				if account == party_account:
					# Reduce the receivable/payable on the side the down payment booked it
					deltas["debit"] -= debit_comp
					deltas["debit_in_account_currency"] -= debit_acc
					deltas["credit"] -= credit_comp
					deltas["credit_in_account_currency"] -= credit_acc
				else:
					# Reverse every other line (liability, VAT, round off...) to release its share
					deltas["debit"] += credit_comp
					deltas["debit_in_account_currency"] += credit_acc
					deltas["credit"] += debit_comp
					deltas["credit_in_account_currency"] += debit_acc
					# Copy party and cost center from the original line: GL validation rejects
					# a party on a non receivable/payable account (e.g. Round Off), and a P&L
					# account needs a cost center.
					dp_account_templates.setdefault(
						account, (entry.get("party_type"), entry.get("party"), entry.get("cost_center"))
					)

		self._add_missing_gl_entries(gl_entries, dp_account_templates)

		# Apply all accumulated deltas to gl_entries in a single pass
		for gl_entry in gl_entries:
			deltas = account_deltas.get(gl_entry["account"])
			if deltas:
				gl_entry["debit"] += deltas["debit"]
				gl_entry["debit_in_account_currency"] += deltas["debit_in_account_currency"]
				gl_entry["credit"] += deltas["credit"]
				gl_entry["credit_in_account_currency"] += deltas["credit_in_account_currency"]

	def _get_down_payment_invoice_gl_entries(self, payment_entry_name: str) -> list[dict]:
		"""GL entries of the down payment invoice(s) settled by a payment entry."""
		payment_entry = frappe.get_doc("Payment Entry", payment_entry_name)
		gl_entry_dt = frappe.qb.DocType("GL Entry")
		dp_invoice_gl_entries = []
		for ref in payment_entry.references:
			dp_invoice_gl_entries.extend(
				(
					frappe.qb.from_(gl_entry_dt)
					.select(
						"name",
						"account",
						"party_type",
						"party",
						"cost_center",
						"debit",
						"debit_in_account_currency",
						"credit",
						"credit_in_account_currency",
					)
					.where(gl_entry_dt.voucher_type == ref.reference_doctype)
					.where(gl_entry_dt.voucher_no == ref.reference_name)
					.where(gl_entry_dt.is_cancelled == 0)
					.for_update()
				).run(as_dict=1)
			)
		return dp_invoice_gl_entries

	def _validate_remaining_balance(self, advance, total_dp_amount_acc: float) -> None:
		"""The allocation can't exceed what other submitted invoices left on the down payment."""
		doc = self.doc
		advance_table = (
			"Sales Invoice Advance" if doc.doctype == "Sales Invoice" else "Purchase Invoice Advance"
		)
		adv_dt = frappe.qb.DocType(advance_table)
		par_dt = frappe.qb.DocType(doc.doctype)
		adv_query = (
			frappe.qb.from_(adv_dt)
			.inner_join(par_dt)
			.on(adv_dt.parent == par_dt.name)
			.select(Sum(adv_dt.allocated_amount))
			.where(adv_dt.reference_name == advance.reference_name)
			.where(adv_dt.reference_type == advance.reference_type)
			.where(par_dt.docstatus == 1)
			.where(par_dt.name != doc.name)
		)
		if advance.get("reference_row"):
			adv_query = adv_query.where(adv_dt.reference_row == advance.reference_row)
		already_allocated_acc = flt(adv_query.run()[0][0] or 0)

		remaining_balance = flt(total_dp_amount_acc) - flt(already_allocated_acc)
		if flt(advance.allocated_amount) > flt(remaining_balance):
			frappe.throw(
				_(
					"Allocated amount {0} for payment {1} exceeds the remaining down payment balance of {2}."
				).format(
					fmt_money(advance.allocated_amount, currency=doc.currency),
					frappe.bold(advance.reference_name),
					fmt_money(remaining_balance, currency=doc.currency),
				)
			)

	def _add_missing_gl_entries(self, gl_entries, dp_account_templates: dict[str, tuple]) -> None:
		"""Add an empty GL entry row for each replayed account the invoice doesn't book yet."""
		doc = self.doc
		for dp_acct, (party_type, party, cost_center) in dp_account_templates.items():
			if any(x["account"] == dp_acct for x in gl_entries):
				continue
			gl_entries.append(
				doc.get_gl_dict(
					{
						"account": dp_acct,
						"against": dp_acct,
						"party_type": party_type,
						"party": party,
						"cost_center": cost_center or erpnext.get_default_cost_center(doc.company),
						"accounting_journal": doc.accounting_journal,
					},
					doc.currency,
				)
			)
