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

		All allocations across every qualifying advance row are first accumulated into
		per-account delta dicts. The deltas are applied to gl_entries only after the
		full loop, so that multiple partial allocations against the same down payment
		account are summed correctly before touching any GL entry.
		"""
		doc = self.doc
		party_account = doc.debit_to if doc.doctype == "Sales Invoice" else doc.credit_to
		party_type = "Customer" if doc.doctype == "Sales Invoice" else "Supplier"
		party = doc.customer if doc.doctype == "Sales Invoice" else doc.supplier
		advance_table = (
			"Sales Invoice Advance" if doc.doctype == "Sales Invoice" else "Purchase Invoice Advance"
		)
		# Per-account accumulated deltas — applied to gl_entries after all advances are processed.
		account_deltas: dict[str, dict] = {}
		# {dp_account: (party_type, party)} — used to create new GL entry rows after the loop
		dp_account_templates: dict[str, tuple] = {}

		for d in doc.get("advances"):
			if not (
				flt(d.allocated_amount) > 0
				and d.reference_type == "Payment Entry"
				and bool(frappe.get_doc(d.reference_type, d.reference_name).run_method("is_down_payment"))
			):
				continue

			payment_entry = frappe.get_doc(d.reference_type, d.reference_name)
			gl_entry_dt = frappe.qb.DocType("GL Entry")

			# Fetch GL entries from the down payment invoice(s) referenced by the payment entry
			dp_invoice_gl_entries = []
			for ref in payment_entry.references:
				dp_invoice_gl_entries.extend(
					(
						frappe.qb.from_(gl_entry_dt)
						.select(
							"name",
							"account",
							"against",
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

			# Identify down payment accounts (deduplicated) — accounts listed "against"
			# the receivable/payable entry in the down payment invoice
			down_payment_accounts = list(
				{entry["against"] for entry in dp_invoice_gl_entries if entry["account"] == party_account}
			)

			if not down_payment_accounts:
				continue

			# Total amounts recorded on the party account (which is always TTC)
			total_dp_amount_acc = sum(
				flt(
					entry[
						"debit_in_account_currency"
						if doc.doctype == "Sales Invoice"
						else "credit_in_account_currency"
					]
				)
				for entry in dp_invoice_gl_entries
				if entry["account"] == party_account
			)
			total_dp_amount_comp = sum(
				flt(entry["debit" if doc.doctype == "Sales Invoice" else "credit"])
				for entry in dp_invoice_gl_entries
				if entry["account"] == party_account
			)

			if not total_dp_amount_acc:
				continue

			# Check remaining balance using the advance table directly.
			adv_dt = frappe.qb.DocType(advance_table)
			par_dt = frappe.qb.DocType(doc.doctype)
			adv_query = (
				frappe.qb.from_(adv_dt)
				.inner_join(par_dt)
				.on(adv_dt.parent == par_dt.name)
				.select(Sum(adv_dt.allocated_amount))
				.where(adv_dt.reference_name == d.reference_name)
				.where(adv_dt.reference_type == d.reference_type)
				.where(par_dt.docstatus == 1)
				.where(par_dt.name != doc.name)
			)
			if d.get("reference_row"):
				adv_query = adv_query.where(adv_dt.reference_row == d.reference_row)
			already_allocated_acc = flt(adv_query.run()[0][0] or 0)

			remaining_balance = flt(total_dp_amount_acc) - flt(already_allocated_acc)

			if flt(d.allocated_amount) > flt(remaining_balance):
				frappe.throw(
					_(
						"Allocated amount {0} for payment {1} exceeds the remaining down payment balance of {2}."
					).format(
						fmt_money(d.allocated_amount, currency=doc.currency),
						frappe.bold(d.reference_name),
						fmt_money(remaining_balance, currency=doc.currency),
					)
				)

			# Compute amounts to apply.
			allocated_acc = flt(d.allocated_amount)
			remaining_acc = flt(total_dp_amount_acc) - allocated_acc
			# Derive exchange rate from the party account entry (TTC amounts).
			_party_acc_field = (
				"debit_in_account_currency"
				if doc.doctype == "Sales Invoice"
				else "credit_in_account_currency"
			)
			_party_comp_field = "debit" if doc.doctype == "Sales Invoice" else "credit"
			party_entry = next((e for e in dp_invoice_gl_entries if e["account"] == party_account), None)
			if party_entry and flt(party_entry[_party_acc_field]):
				exchange_rate = flt(party_entry[_party_comp_field]) / flt(party_entry[_party_acc_field])
			else:
				exchange_rate = 1.0
			remaining_comp = remaining_acc * exchange_rate
			allocated_comp = flt(total_dp_amount_comp) - remaining_comp

			# Accumulate delta for the party account (receivable/payable): reduce the correct side.
			account_deltas.setdefault(
				party_account,
				{
					"debit": 0.0,
					"debit_in_account_currency": 0.0,
					"credit": 0.0,
					"credit_in_account_currency": 0.0,
				},
			)
			if doc.doctype == "Sales Invoice":
				account_deltas[party_account]["debit"] -= allocated_comp
				account_deltas[party_account]["debit_in_account_currency"] -= allocated_acc
			else:
				account_deltas[party_account]["credit"] -= allocated_comp
				account_deltas[party_account]["credit_in_account_currency"] -= allocated_acc

			# Accumulate delta for each down payment account: reverse direction.
			for dp_acct in down_payment_accounts:
				account_deltas.setdefault(
					dp_acct,
					{
						"debit": 0.0,
						"debit_in_account_currency": 0.0,
						"credit": 0.0,
						"credit_in_account_currency": 0.0,
					},
				)
				if doc.doctype == "Sales Invoice":
					account_deltas[dp_acct]["debit"] += allocated_comp
					account_deltas[dp_acct]["debit_in_account_currency"] += allocated_acc
				else:
					account_deltas[dp_acct]["credit"] += allocated_comp
					account_deltas[dp_acct]["credit_in_account_currency"] += allocated_acc

				dp_account_templates.setdefault(dp_acct, (party_type, party))

		# Add a new GL entry row for each down payment account not yet present in gl_entries
		for dp_acct, (pt, p) in dp_account_templates.items():
			if not any(x["account"] == dp_acct for x in gl_entries):
				gl_entries.append(
					doc.get_gl_dict(
						{
							"account": dp_acct,
							"against": dp_acct,
							"party_type": pt,
							"party": p,
							"accounting_journal": doc.accounting_journal,
						},
						doc.currency,
					)
				)

		# Apply all accumulated deltas to gl_entries in a single pass
		for gl_entry in gl_entries:
			deltas = account_deltas.get(gl_entry["account"])
			if deltas:
				gl_entry["debit"] += deltas["debit"]
				gl_entry["debit_in_account_currency"] += deltas["debit_in_account_currency"]
				gl_entry["credit"] += deltas["credit"]
				gl_entry["credit_in_account_currency"] += deltas["credit_in_account_currency"]
