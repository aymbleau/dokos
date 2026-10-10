# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import json
from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.query_builder.functions import Sum
from frappe.utils import (
	cint,
	cstr,
	flt,
	get_link_to_form,
	nowdate,
)

import erpnext
from erpnext.accounts.general_ledger import process_gl_map
from erpnext.accounts.utils import get_account_currency
from erpnext.buying.utils import check_on_hold_or_closed_status
from erpnext.controllers.taxes_and_totals import init_landed_taxes_and_totals
from erpnext.manufacturing.doctype.bom.bom import (
	get_op_cost_from_sub_assemblies,
	validate_bom_no,
)
from erpnext.setup.doctype.brand.brand import get_brand_defaults
from erpnext.setup.doctype.item_group.item_group import get_item_group_defaults
from erpnext.stock.get_item_details import (
	ItemDetailsCtx,
	get_barcode_data,
	get_bin_details,
	get_conversion_factor,
	get_default_cost_center,
)
from erpnext.stock.stock_ledger import get_previous_sle, get_valuation_rate, make_sl_entries
from erpnext.stock.utils import get_combine_datetime, get_incoming_rate

from .stock_entry_handler.disassemble import DisassembleStockEntry
from .stock_entry_handler.manufacturing import (
	ManufactureStockEntry,
	MaterialConsumptionForManufactureStockEntry,
	RepackStockEntry,
)
from .stock_entry_handler.material_receipt_issue import MaterialIssueStockEntry, MaterialReceiptStockEntry
from .stock_entry_handler.material_transfer import (
	MaterialRequestStockEntry,
	MaterialTransferForManufactureStockEntry,
	MaterialTransferStockEntry,
)
from .stock_entry_handler.serial_batch import StockEntrySABB
from .stock_entry_handler.subcontracting import SendToSubcontractorStockEntry


class FinishedGoodError(frappe.ValidationError):
	pass


class IncorrectValuationRateError(frappe.ValidationError):
	pass


class MaxSampleAlreadyRetainedError(frappe.ValidationError):
	pass


from erpnext.controllers.stock_controller import StockController
from erpnext.controllers.subcontracting_inward_controller import SubcontractingInwardController

form_grid_templates = {"items": "templates/form_grid/stock_entry_grid.html"}


def is_costed_out_of_finished_item(row) -> bool:
	"""Whether the row takes its value out of the finished good instead of adding to it.

	A secondary item that is not linked to a BOM has no cost allocation of its own, so it is
	valued the way the legacy scrap item was: its cost is deducted from the finished good.
	"""
	return bool(
		row.valuation_type in ("Valuation Rate", "Manual")
		or (row.secondary_item_type and not row.bom_secondary_item)
	)


def get_secondary_item_key(row):
	"""Identity of a secondary output: its BOM row when linked, else (item, type).

	Grouping only by (item, type) would merge rows that different BOMs of the same work
	order produce, and one BOM row's percentage or valuation mode would then govern the
	other BOMs' quantities too."""
	if row.get("bom_secondary_item"):
		return row.bom_secondary_item

	return (
		row.item_code,
		row.secondary_item_type or ("Scrap" if row.get("valuation_type") == "Valuation Rate" else ""),
	)


def _qty_tolerance(precision: int) -> float:
	"""One unit at the column's precision -- absorbs float rounding without letting a real
	(whole-unit) quantity divergence slip through."""
	return 1.0 / (10**precision)


WORK_ORDER_ALTERNATIVE_ITEM_PURPOSES = (
	"Material Transfer for Manufacture",
	"Manufacture",
	"Material Consumption for Manufacture",
)


class StockEntry(StockController, SubcontractingInwardController):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.stock.doctype.landed_cost_taxes_and_charges.landed_cost_taxes_and_charges import (
			LandedCostTaxesandCharges,
		)
		from erpnext.stock.doctype.stock_entry_detail.stock_entry_detail import StockEntryDetail

		add_to_transit: DF.Check
		additional_costs: DF.Table[LandedCostTaxesandCharges]
		address_display: DF.TextEditor | None
		amended_from: DF.Link | None
		apply_putaway_rule: DF.Check
		asset_repair: DF.Link | None
		bom_no: DF.Link | None
		company: DF.Link
		credit_note: DF.Link | None
		delivery_note_no: DF.Link | None
		fg_completed_qty: DF.Float
		from_bom: DF.Check
		from_warehouse: DF.Link | None
		inspection_required: DF.Check
		is_additional_transfer_entry: DF.Check
		is_opening: DF.Literal["No", "Yes"]
		is_return: DF.Check
		items: DF.Table[StockEntryDetail]
		job_card: DF.Link | None
		last_scanned_warehouse: DF.Link | None
		letter_head: DF.Link | None
		naming_series: DF.Literal["MAT-STE-.YYYY.-"]
		outgoing_stock_entry: DF.Link | None
		per_transferred: DF.Percent
		pick_list: DF.Link | None
		posting_date: DF.Date | None
		posting_time: DF.Time | None
		process_loss_percentage: DF.Percent
		process_loss_qty: DF.Float
		project: DF.Link | None
		purchase_order: DF.Link | None
		purchase_receipt_no: DF.Link | None
		purpose: DF.Literal[
			"Material Issue",
			"Material Receipt",
			"Material Transfer",
			"Material Transfer for Manufacture",
			"Material Consumption for Manufacture",
			"Manufacture",
			"Repack",
			"Send to Subcontractor",
			"Disassemble",
			"Receive from Customer",
			"Return Raw Material to Customer",
			"Subcontracting Delivery",
			"Subcontracting Return",
		]
		remarks: DF.Text | None
		sales_invoice_no: DF.Link | None
		scan_barcode: DF.Data | None
		select_print_heading: DF.Link | None
		set_posting_time: DF.Check
		source_address_display: DF.TextEditor | None
		source_stock_entry: DF.Link | None
		source_warehouse_address: DF.Link | None
		stock_entry_type: DF.Link
		subcontracting_inward_order: DF.Link | None
		subcontracting_order: DF.Link | None
		supplier: DF.Link | None
		supplier_address: DF.Link | None
		supplier_name: DF.Data | None
		target_address_display: DF.TextEditor | None
		target_warehouse_address: DF.Link | None
		to_warehouse: DF.Link | None
		total_additional_costs: DF.Currency
		total_amount: DF.Currency
		total_incoming_value: DF.Currency
		total_outgoing_value: DF.Currency
		use_multi_level_bom: DF.Check
		value_difference: DF.Currency
		work_order: DF.Link | None
	# end: auto-generated types

	def __setattr__(self, name, value):
		super().__setattr__(name, value)
		if name == "purpose":
			self._configure_purpose_class()

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		# @dokos: the __setattr__ hook above only fires on real attribute assignment
		# (`doc.purpose = ...`). BaseDocument.update() writes straight into self.__dict__
		# ("logic in the set method is re-implemented here for perf"), so a doc built from a
		# dict or loaded from the DB never triggers it. Configure it once here, after
		# super().__init__() has loaded every field, or purpose_cls is missing entirely and
		# before_validate/validate/on_submit/on_cancel raise AttributeError.
		self._configure_purpose_class()

		self.status_updater = [
			{
				"source_dt": "Stock Entry Detail",
				"target_dt": "Pick List Item",
				"join_field": "pick_list_item",
				"target_field": "transferred_qty",
				"source_field": "transfer_qty",
			}
		]
		if self.purchase_order:
			self.subcontract_data = frappe._dict(
				{
					"order_doctype": "Purchase Order",
					"order_field": "purchase_order",
					"rm_detail_field": "po_detail",
					"order_supplied_items_field": "Purchase Order Item Supplied",
				}
			)
		elif self.subcontracting_inward_order:
			self.subcontract_data = frappe._dict(
				{
					"order_doctype": "Subcontracting Inward Order",
					"order_field": "subcontracting_inward_order",
					"rm_detail_field": "scio_detail",
					"order_received_items_field": "Subcontracting Inward Order Received Item",
				}
			)
		else:
			self.subcontract_data = frappe._dict(
				{
					"order_doctype": "Subcontracting Order",
					"order_field": "subcontracting_order",
					"rm_detail_field": "sco_rm_detail",
					"order_supplied_items_field": "Subcontracting Order Supplied Item",
				}
			)

	def _configure_purpose_class(self):
		purpose_map = {
			"Manufacture": ManufactureStockEntry,
			"Repack": RepackStockEntry,
			"Material Transfer": MaterialTransferStockEntry,
			"Material Transfer for Manufacture": MaterialTransferForManufactureStockEntry,
			"Material Consumption for Manufacture": MaterialConsumptionForManufactureStockEntry,
			"Disassemble": DisassembleStockEntry,
			"Send to Subcontractor": SendToSubcontractorStockEntry,
			"Material Issue": MaterialIssueStockEntry,
			"Material Receipt": MaterialReceiptStockEntry,
		}

		self.purpose_cls = purpose_map.get(self.purpose)

		if self.purpose == "Material Transfer" and self.transfer_for_material_request():
			self.purpose_cls = MaterialRequestStockEntry

	def transfer_for_material_request(self):
		if self.outgoing_stock_entry and frappe.get_all(
			"Stock Entry Detail",
			filters={"parent": self.outgoing_stock_entry, "material_request": ("is", "set")},
			pluck="name",
		):
			return True

		for item in self.items:
			if item.material_request:
				return True

	def onload(self):
		self.update_items_from_bin_details()

	def before_print(self, settings=None):
		super().before_print(settings)
		self.update_items_from_bin_details()

	def update_items_from_bin_details(self):
		for item in self.get("items"):
			item.update(get_bin_details(item.item_code, item.s_warehouse or item.t_warehouse))

	def before_insert(self):
		if self.subcontracting_order and frappe.get_cached_value(
			"Subcontracting Order", self.subcontracting_order, "reserve_stock"
		):
			self.set_serial_batch_from_reserved_entry()

	def before_validate(self):
		from erpnext.stock.doctype.putaway_rule.putaway_rule import _apply_putaway_rule

		if self.purpose_cls and hasattr(self.purpose_cls, "before_validate"):
			self.purpose_cls(self).before_validate()

		self.set_default_cost_center()

		apply_rule = self.apply_putaway_rule and (self.purpose in ["Material Transfer", "Material Receipt"])

		if self.get("items") and apply_rule:
			# @dokos: the putaway rule returns a rebuilt (deep-copied) table, it does not mutate rows in place (dokos!9526)
			if items := _apply_putaway_rule(
				self.doctype, self.get("items"), self.company, purpose=self.purpose
			):
				self.items = items

		if self.project:
			for item in self.items:
				if not item.project:
					item.project = self.project

		self.set_allow_alternative_item()

	def set_allow_alternative_item(self):
		"""Raw materials of a work order can be swapped only when both the work order and the item allow it."""
		if not self.work_order or self.purpose not in WORK_ORDER_ALTERNATIVE_ITEM_PURPOSES:
			return

		wo_allows_alternative_item = frappe.db.get_value(
			"Work Order", self.work_order, "allow_alternative_item"
		)
		for row in self.items:
			if not row.s_warehouse or row.is_finished_item:
				continue

			row.allow_alternative_item = cint(
				wo_allows_alternative_item
				and frappe.get_cached_value(
					"Item", row.original_item or row.item_code, "allow_alternative_item"
				)
			)

	def validate(self):
		if self.purpose_cls:
			self.purpose_cls(self).validate()

		self.validate_duplicate_serial_and_batch_bundle("items")
		self.validate_posting_time()
		self.validate_item()
		self.validate_customer_provided_item()
		self.set_transfer_qty()
		self.validate_uom_is_integer("uom", "qty")
		self.validate_uom_is_integer("stock_uom", "transfer_qty")
		self.validate_warehouse_of_sabb()
		self.validate_source_stock_entry()
		self.validate_bom()
		self.set_process_loss_qty()
		self.validate_purchase_order()
		self.validate_company_in_accounting_dimension()

		if self.purpose in ("Manufacture", "Repack"):
			self.mark_finished_and_secondary_items()
			self.set_bomless_secondary_valuation_types()
			if not self.job_card:
				self.validate_finished_goods()
			else:
				self.validate_job_card_fg_item()

		# Disassembly rows are fully derived from the source manufacture entry / work order;
		# verify the posted stock quantities have not been tampered with (raw-material minting).
		# Must run after set_transfer_qty() so row.transfer_qty reflects qty * conversion_factor.
		if self.purpose == "Disassemble" and self.purpose_cls:
			self.purpose_cls(self).validate_disassembly_quantities()

		self.validate_batch()
		self.validate_inspection()
		self.validate_fg_completed_qty()
		self.validate_finished_good_qty_against_fg_completed_qty()
		self.validate_job_card_pending_production()
		self.validate_difference_account()
		self.validate_job_card_item()
		self.set_purpose_for_stock_entry()
		self.clean_serial_nos()
		self.remove_fg_completed_qty()
		self.validate_serialized_batch()
		self.calculate_rate_and_amount()
		self.validate_putaway_capacity()
		self.validate_closed_subcontracting_order()
		super().validate_subcontracting_inward()

	def remove_fg_completed_qty(self):
		if not self.from_bom and self.fg_completed_qty:
			self.fg_completed_qty = 0.0

	def before_submit(self):
		StockEntrySABB(self).make_serial_and_batch_bundle_for_outward()

	def on_submit(self):
		if self.purpose_cls and hasattr(self.purpose_cls, "on_submit"):
			self.purpose_cls(self).on_submit()

		self.make_bundle_using_old_serial_batch_fields()
		self.adjust_stock_reservation_entries_for_return()
		self.update_stock_reservation_entries()
		self.update_stock_ledger()
		self.make_stock_reserve_for_wip_and_fg()
		self.reserve_stock_for_subcontracting()
		self.update_subcontracting_order_status()
		self.update_pick_list_status()

		self.make_gl_entries()

		self.repost_future_sle_and_gle()
		self.update_cost_in_project()
		self.update_quality_inspection()
		super().on_submit_subcontracting_inward()

	def on_cancel(self):
		if self.purpose_cls and hasattr(self.purpose_cls, "on_cancel"):
			self.purpose_cls(self).on_cancel()

		self.delink_asset_repair_sabb()
		self.validate_closed_subcontracting_order()
		self.update_subcontracting_order_status()
		self.update_pick_list_status()
		self.cancel_stock_reserve_for_wip_and_fg()

		if self.work_order and self.purpose == "Material Consumption for Manufacture":
			self.validate_work_order_status()

		self.cancel_stock_reservation_entries_for_inward()
		self.update_stock_ledger()

		self.ignore_linked_doctypes = (
			"GL Entry",
			"Stock Ledger Entry",
			"Repost Item Valuation",
			"Serial and Batch Bundle",
		)

		self.make_gl_entries_on_cancel()
		self.repost_future_sle_and_gle()
		self.update_cost_in_project()
		self.update_quality_inspection()
		self.adjust_stock_reservation_entries_for_return()
		self.update_stock_reservation_entries()
		self.delete_auto_created_batches()
		self.delete_linked_stock_entry()
		super().on_cancel_subcontracting_inward()

	def on_update(self):
		super().on_update()
		self.set_serial_and_batch_bundle()

	def validate_job_card_fg_item(self):
		if not self.job_card:
			return

		job_card = frappe.db.get_value(
			"Job Card", self.job_card, ["finished_good", "manufactured_qty"], as_dict=1
		)

		for row in self.items:
			if row.is_finished_item and row.item_code != job_card.finished_good:
				frappe.throw(_("Row #{0}: Finished Good must be {1}").format(row.idx, job_card.finished_good))

	def validate_job_card_item(self):
		if not self.job_card or self.purpose == "Manufacture":
			return

		if cint(frappe.db.get_single_value("Manufacturing Settings", "job_card_excess_transfer")):
			return

		for row in self.items:
			if row.job_card_item or not row.s_warehouse:
				continue

			msg = f"""Row #{row.idx}: The job card item reference
				is missing. Kindly create the stock entry
				from the job card. If you have added the row manually
				then you won't be able to add job card item reference."""

			frappe.throw(_(msg))

	def validate_work_order_status(self):
		pro_doc = frappe.get_doc("Work Order", self.work_order)
		if pro_doc.status == "Completed":
			frappe.throw(_("Cannot cancel transaction for Completed Work Order."))

	def delete_linked_stock_entry(self):
		if self.purpose == "Send to Warehouse":
			for d in frappe.get_all(
				"Stock Entry",
				filters={
					"docstatus": 0,
					"outgoing_stock_entry": self.name,
					"purpose": "Receive at Warehouse",
				},
			):
				frappe.delete_doc("Stock Entry", d.name)

	def delink_asset_repair_sabb(self):
		if not self.asset_repair:
			return

		for row in self.items:
			row.delink_asset_repair_sabb(self.asset_repair)

	def set_transfer_qty(self):
		self.validate_qty_is_not_zero()
		for item in self.get("items"):
			item.set_transfer_qty()

	def update_cost_in_project(self):
		if self.work_order and not frappe.db.get_value(
			"Work Order", self.work_order, "update_consumed_material_cost_in_project"
		):
			return

		projects = set(item.project for item in self.items if item.project)
		for project in projects:
			project_doc = frappe.get_doc("Project", project)
			project_doc.set_consumed_material_cost()
			project_doc.save(ignore_permissions=True)

	def validate_item(self):
		for item in self.get("items"):
			item_details = self.get_item_details(
				frappe._dict(
					{
						"item_code": item.item_code,
						"company": self.company,
						"project": self.project,
						"uom": item.uom,
						"s_warehouse": item.s_warehouse,
						"is_finished_item": item.is_finished_item,
					}
				),
				for_update=True,
			)

			item.validate_and_update_item_details(item_details, self.company, self.purpose)

			if self.purpose == "Manufacture":
				item.set("expense_account", item_details.get("expense_account"))

	def validate_fg_completed_qty(self):
		if self.purpose != "Manufacture" or not self.from_bom:
			return
		fg_qty = self._aggregate_fg_qty()
		if fg_qty:
			self._check_process_loss_qty(fg_qty)

	def _aggregate_fg_qty(self):
		fg_qty = defaultdict(float)
		for d in self.items:
			if d.is_finished_item:
				fg_qty[d.item_code] += flt(d.qty)
		return fg_qty

	def _check_process_loss_qty(self, fg_qty):
		precision = frappe.get_precision("Stock Entry Detail", "qty")
		fg_item = next(iter(fg_qty.keys()))
		fg_item_qty = flt(fg_qty[fg_item], precision)
		fg_completed_qty = flt(self.fg_completed_qty, precision)
		for d in self.items:
			if fg_qty.get(d.item_code):
				self._validate_fg_qty_with_process_loss(d, fg_item_qty, fg_completed_qty, precision)

	def _validate_fg_qty_with_process_loss(self, d, fg_item_qty, fg_completed_qty, precision):
		if (fg_completed_qty - fg_item_qty) > 0:
			self.process_loss_qty = fg_completed_qty - fg_item_qty
		if not self.process_loss_qty:
			return
		if fg_completed_qty != (flt(fg_item_qty, precision) + flt(self.process_loss_qty, precision)):
			frappe.throw(
				_(
					"Since there is a process loss of {0} units for the finished good {1}, you should reduce the quantity by {0} units for the finished good {1} in the Items Table."
				).format(frappe.bold(self.process_loss_qty), frappe.bold(d.item_code))
			)

	def validate_finished_good_qty_against_fg_completed_qty(self):
		if self.purpose not in ("Manufacture", "Repack"):
			return

		if not (self.from_bom and self.bom_no):
			return

		precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")
		finished_qty = flt(self.get_bom_item_finished_qty(), precision)
		fg_completed_qty = flt(self.fg_completed_qty, precision)

		# raw materials are fetched and consumed for Finished Good Quantity, so making more than
		# that would book finished goods without the material (and value) behind them
		if finished_qty > fg_completed_qty:
			frappe.throw(
				_(
					"The finished good rows receive {0}, which is more than the Finished Good Quantity {1}. Set Finished Good Quantity to {0} and get the items again, or reduce the finished good rows."
				).format(frappe.bold(finished_qty), frappe.bold(fg_completed_qty)),
				title=_("Finished Good Quantity Exceeded"),
				exc=FinishedGoodError,
			)

	def get_bom_item_finished_qty(self):
		"""Received stock qty of the BOM item and its variants. Other Repack outputs do not count."""
		bom_item = frappe.get_cached_value("BOM", self.bom_no, "item")
		return sum(
			flt(row.transfer_qty)
			for row in self.items
			if row.is_finished_item
			and row.t_warehouse
			and not row.s_warehouse
			and bom_item in (row.item_code, frappe.get_cached_value("Item", row.item_code, "variant_of"))
		)

	def validate_difference_account(self):
		if not cint(erpnext.is_perpetual_inventory_enabled(self.company)):
			return

		for d in self.get("items"):
			# @dokos: the difference-account checks live on the Stock Entry Detail child
			# controller (StockEntryDetail.validate_expense_account), not inline here as
			# upstream keeps them. Do not re-inline upstream's body: it reaches for
			# OpeningEntryAccountError / bold, which this module does not import.
			d.validate_expense_account(self.is_opening, self.purpose)

	def validate_source_stock_entry(self):
		if not self.get("source_stock_entry"):
			return

		if self.work_order:
			source_wo = frappe.db.get_value("Stock Entry", self.source_stock_entry, "work_order")
			if source_wo and source_wo != self.work_order:
				frappe.throw(
					_(
						"Source Stock Entry {0} belongs to Work Order {1}, not {2}. Please use a manufacture entry from the same Work Order."
					).format(self.source_stock_entry, source_wo, self.work_order),
					title=_("Work Order Mismatch"),
				)

	def set_actual_qty(self):
		for d in self.get("items"):
			d.set_actual_qty(self.posting_date, self.posting_time)

	@frappe.whitelist()
	def get_stock_and_rate(self):
		self.set_work_order_details()
		self.set_transfer_qty()
		self.set_actual_qty()
		self.calculate_rate_and_amount()

	def calculate_rate_and_amount(self, reset_outgoing_rate=True, raise_error_if_no_rate=True):
		self.set_basic_rate(reset_outgoing_rate, raise_error_if_no_rate)
		init_landed_taxes_and_totals(self)
		self.distribute_additional_costs()
		self.update_valuation_rate()
		self.set_total_incoming_outgoing_value()
		self.set_total_amount()

	def set_basic_rate(self, reset_outgoing_rate=True, raise_error_if_no_rate=True):
		"""Set rate for outgoing, secondary and finished items."""
		outgoing_items_cost = self.set_rate_for_outgoing_items(reset_outgoing_rate, raise_error_if_no_rate)
		raise_error_if_no_rate = raise_error_if_no_rate and not self.is_new()

		has_consumption_basis = self.has_consumption_basis()
		secondary_items_cost_basis = self.get_secondary_items_cost_basis(outgoing_items_cost)

		transit_warehouses = set(
			frappe.get_all(
				"Warehouse",
				filters={
					"name": ("in", list(target_warehouses)),
					"warehouse_type": "Transit",
					"company": self.company,
				},
				pluck="name",
			)
		)

		if self.to_warehouse and self.to_warehouse not in transit_warehouses:
			frappe.throw(
				_(
					"Default Target Warehouse {0} must be a Transit warehouse when Add to Transit is enabled."
				).format(frappe.bold(self.to_warehouse))
			)

		for row in self.items:
			if row.t_warehouse and row.t_warehouse not in transit_warehouses:
				frappe.throw(
					_(
						"Row #{0}: Target Warehouse {1} must be a Transit warehouse when Add to Transit is enabled."
					).format(row.idx, frappe.bold(row.t_warehouse))
				)

	def validate_work_order(self):
		if self.purpose in (
			"Manufacture",
			"Material Transfer for Manufacture",
			"Material Consumption for Manufacture",
			"Disassemble",
		):
			# check if work order is entered

			if (
				(self.purpose == "Manufacture" or self.purpose == "Material Consumption for Manufacture")
				and self.work_order
				and frappe.get_cached_value("Work Order", self.work_order, "track_semi_finished_goods") != 1
			):
				if not self.fg_completed_qty:
					frappe.throw(_("For Quantity (Manufactured Qty) is mandatory"))
				self.check_if_operations_completed()
				self.check_duplicate_entry_for_work_order()
		elif self.purpose != "Material Transfer":
			self.work_order = None

	def validate_work_order_status_for_return(self):
		if not (self.is_return and self.pro_doc) or self.pro_doc.status in ("Completed", "Closed"):
			return

		frappe.throw(
			_("Components can be returned only after Work Order {0} is Completed or Closed").format(
				get_link_to_form("Work Order", self.work_order)
			),
			title=_("Work Order Not Finished"),
		)

	def validate_source_stock_entry(self):
		if not self.get("source_stock_entry"):
			return

		if self.work_order:
			source_wo = frappe.db.get_value("Stock Entry", self.source_stock_entry, "work_order")
			if source_wo and source_wo != self.work_order:
				frappe.throw(
					_(
						"Source Stock Entry {0} belongs to Work Order {1}, not {2}. Please use a manufacture entry from the same Work Order."
					).format(self.source_stock_entry, source_wo, self.work_order),
					title=_("Work Order Mismatch"),
				)

		from erpnext.manufacturing.doctype.work_order.work_order import get_disassembly_available_qty

		available_qty = get_disassembly_available_qty(self.source_stock_entry, self.name)

		if flt(self.fg_completed_qty) > available_qty:
			frappe.throw(
				_(
					"Cannot disassemble {0} qty against Stock Entry {1}. Only {2} qty available to disassemble."
				).format(
					self.fg_completed_qty,
					self.source_stock_entry,
					available_qty,
				),
				title=_("Excess Disassembly"),
			)

	def validate_disassembly_quantities(self):
		self.validate_finished_good_consumption()
		self.validate_materials_against_source()

	def validate_finished_good_consumption(self):
		"""The finished good consumed (in stock UOM) must equal the quantity to disassemble."""
		precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")
		tolerance = _qty_tolerance(precision)

		fg_stock_qty = sum(flt(row.transfer_qty) for row in self.items if row.is_finished_item)
		fg_completed_qty = flt(self.fg_completed_qty)

		if abs(flt(fg_stock_qty, precision) - flt(fg_completed_qty, precision)) > tolerance:
			frappe.throw(
				_(
					"Finished good quantity being consumed ({0} in stock UOM) must equal the quantity "
					"to disassemble ({1}). Do not change the UOM, conversion factor or quantity of the "
					"finished good row."
				).format(flt(fg_stock_qty, precision), flt(fg_completed_qty, precision)),
				title=_("Invalid Disassembly Quantity"),
			)

	def validate_materials_against_source(self):
		"""Every non-finished-good row's posted stock qty must equal the source qty x scale."""
		scale_factor = self._get_disassembly_scale_factor()
		if not scale_factor:
			# Standalone BOM disassembly: no source entry to scale against. The finished-good
			# invariant above still applies; raw-material amounts come from the BOM.
			return

		source_rows = self.get_items_from_manufacture_stock_entry()
		source_by_name = {row.name: row for row in source_rows if row.get("name")}
		source_by_item = defaultdict(float)
		for row in source_rows:
			source_by_item[row.item_code] += flt(row.transfer_qty)

		precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")
		tolerance = _qty_tolerance(precision)

		for row in self.items:
			if row.is_finished_item:
				continue  # covered by validate_finished_good_consumption

			if row.ste_detail and row.ste_detail in source_by_name:
				expected = flt(source_by_name[row.ste_detail].transfer_qty) * scale_factor
			elif row.item_code in source_by_item:
				expected = source_by_item[row.item_code] * scale_factor
			else:
				frappe.throw(
					_(
						"Row #{0}: Item {1} is not part of the source manufacture entry and cannot be "
						"added to this disassembly."
					).format(row.idx, frappe.bold(row.item_code)),
					title=_("Invalid Disassembly Item"),
				)

			if abs(flt(row.transfer_qty, precision) - flt(expected, precision)) > tolerance:
				frappe.throw(
					_(
						"Row #{0}: Item {1} quantity ({2} in stock UOM) does not match the quantity "
						"derived from the source ({3}). Do not change the UOM, conversion factor or "
						"quantity of disassembly rows."
					).format(
						row.idx,
						frappe.bold(row.item_code),
						flt(row.transfer_qty, precision),
						flt(expected, precision),
					),
					title=_("Invalid Disassembly Quantity"),
				)

	def _get_disassembly_scale_factor(self) -> float:
		disassemble_qty = flt(self.fg_completed_qty)
		if self.source_stock_entry:
			source_fg_qty = flt(
				frappe.db.get_value("Stock Entry", self.source_stock_entry, "fg_completed_qty")
			)
		elif self.work_order:
			source_fg_qty = flt(frappe.db.get_value("Work Order", self.work_order, "produced_qty"))
		else:
			return 0.0

		if not source_fg_qty:
			return 0.0

		return disassemble_qty / source_fg_qty

	def check_if_operations_completed(self):
		"""Check if Time Sheets are completed against before manufacturing to capture operating costs."""
		prod_order = frappe.get_doc("Work Order", self.work_order)
		allowance_percentage = flt(
			frappe.db.get_single_value("Manufacturing Settings", "overproduction_percentage_for_work_order")
		)

		for d in prod_order.get("operations"):
			total_completed_qty = flt(self.fg_completed_qty) + flt(prod_order.produced_qty)
			completed_qty = (
				d.completed_qty + d.process_loss_qty + (allowance_percentage / 100 * d.completed_qty)
			)
			if flt(total_completed_qty, self.precision("fg_completed_qty")) > flt(
				completed_qty, self.precision("fg_completed_qty")
			):
				job_card = frappe.db.get_value("Job Card", {"operation_id": d.name}, "name")
				if not job_card:
					frappe.throw(
						_("Work Order {0}: Job Card not found for the operation {1}").format(
							self.work_order, d.operation
						)
					)

				work_order_link = get_link_to_form("Work Order", self.work_order)
				job_card_link = get_link_to_form("Job Card", job_card)
				frappe.throw(
					_(
						"Row #{0}: Operation {1} is not completed for {2} qty of finished goods in Work Order {3}. Please update operation status via Job Card {4}."
					).format(
						d.idx,
						frappe.bold(d.operation),
						frappe.bold(total_completed_qty),
						work_order_link,
						job_card_link,
					),
					OperationsNotCompleteError,
				)

	def check_duplicate_entry_for_work_order(self):
		other_ste = [
			t[0]
			for t in frappe.db.get_values(
				"Stock Entry",
				{
					"work_order": self.work_order,
					"purpose": self.purpose,
					"docstatus": ["!=", 2],
					"name": ["!=", self.name],
				},
				"name",
			)
		]

		if other_ste:
			production_item, qty = frappe.db.get_value(
				"Work Order", self.work_order, ["production_item", "qty"]
			)
			args = [*other_ste, production_item]
			fg_qty_already_entered = frappe.db.sql(
				"""select sum(transfer_qty)
				from `tabStock Entry Detail`
				where parent in ({})
					and item_code = {}
					and ifnull(s_warehouse,'')='' """.format(", ".join(["%s" * len(other_ste)]), "%s"),
				args,
			)[0][0]
			if fg_qty_already_entered and fg_qty_already_entered >= qty:
				frappe.throw(
					_("Stock Entries already created for Work Order {0}: {1}").format(
						self.work_order, ", ".join(other_ste)
					),
					DuplicateEntryForWorkOrderError,
				)

	def set_actual_qty(self):
		from erpnext.stock.stock_ledger import is_negative_stock_allowed

		for d in self.get("items"):
			allow_negative_stock = is_negative_stock_allowed(item_code=d.item_code)
			previous_sle = get_previous_sle(
				{
					"item_code": d.item_code,
					"warehouse": d.s_warehouse or d.t_warehouse,
					"posting_date": self.posting_date,
					"posting_time": self.posting_time,
				}
			)

			# get actual stock at source warehouse
			d.actual_qty = previous_sle.get("qty_after_transaction") or 0

			# validate qty during submit
			if (
				d.docstatus == 1
				and d.s_warehouse
				and not allow_negative_stock
				and flt(d.actual_qty, d.precision("actual_qty"))
				< flt(d.transfer_qty, d.precision("actual_qty"))
			):
				frappe.throw(
					_(
						"Row {0}: Quantity not available for {4} in warehouse {1} at posting time of the entry ({2} {3})"
					).format(
						d.idx,
						frappe.bold(d.s_warehouse),
						formatdate(self.posting_date),
						format_time(self.posting_time),
						frappe.bold(d.item_code),
					)
					+ "<br><br>"
					+ _("Available quantity is {0}, you need {1}").format(
						frappe.bold(flt(d.actual_qty, d.precision("actual_qty"))), frappe.bold(d.transfer_qty)
					),
					NegativeStockError,
					title=_("Insufficient Stock"),
				)

	def validate_component_and_quantities(self):
		if self.purpose not in ["Manufacture", "Material Transfer for Manufacture"]:
			return

		if not self.fg_completed_qty:
			if self.work_order and self.purpose == "Material Transfer for Manufacture":
				self._validate_no_excess_transfer()
			return

		if not frappe.db.get_single_value("Manufacturing Settings", "validate_components_quantities_per_bom"):
			return

		raw_materials = self.get_bom_raw_materials(self.fg_completed_qty, split_alternative_items=False)

		precision = frappe.get_precision("Stock Entry Detail", "qty")
		for item_code, bom_qty in get_bom_stock_qty_by_item(raw_materials).items():
			matched_items = self.get_matched_items(item_code)
			if not matched_items:
				frappe.throw(
					_("According to the BOM {0}, the Item '{1}' is missing in the stock entry.").format(
						get_link_to_form("BOM", self.bom_no), frappe.bold(item_code)
					),
					title=_("Missing Item"),
				)

			if flt(bom_qty, precision) != flt(sum(flt(d.transfer_qty) for d in matched_items), precision):
				frappe.throw(
					_(
						"For the item {0}, the consumed quantity should be {1} according to the BOM {2}."
					).format(
						frappe.bold(item_code), flt(bom_qty, precision), get_link_to_form("BOM", self.bom_no)
					),
					title=_("Incorrect Component Quantity"),
				)

	def _validate_no_excess_transfer(self):
		if self.is_return:
			return

		if (
			frappe.db.get_single_value("Manufacturing Settings", "backflush_raw_materials_based_on")
			== "Material Transferred for Manufacture"
		):
			return

		wo = self.pro_doc
		if not wo:
			return

		pending_by_item = {}
		for r in wo.required_items:
			pending_by_item[r.item_code] = (
				pending_by_item.get(r.item_code, 0.0) + flt(r.required_qty) - flt(r.transferred_qty)
			)

		transfer_by_item = {}
		first_row_by_item = {}
		for item in self.items:
			if not item.s_warehouse:
				continue

			key = item.original_item or item.item_code
			if key not in pending_by_item:
				continue

			transfer_by_item[key] = transfer_by_item.get(key, 0.0) + flt(item.qty)
			first_row_by_item.setdefault(key, item)

		for key, transfer_qty in transfer_by_item.items():
			item = first_row_by_item[key]
			precision = item.precision("qty")
			transfer_qty = flt(transfer_qty, precision)
			pending_qty = max(0.0, flt(pending_by_item[key], precision))
			if transfer_qty > pending_qty:
				frappe.throw(
					_(
						"Row #{0}: Cannot transfer {1} {2} of Item {3}. "
						"Maximum transferable quantity is {4} {2}."
					).format(
						item.idx,
						transfer_qty,
						item.uom,
						frappe.bold(item.item_code),
						pending_qty,
					),
					title=_("Excess Material Transfer"),
				)

	def validate_same_source_target_warehouse_during_material_transfer(self):
		"""
		Validate Material Transfer entries where source and target warehouses are identical.

		For Material Transfer purpose, if an item has the same source and target warehouse,
		require that at least one inventory dimension (if configured) differs between source
		and target to ensure a meaningful transfer is occurring.

		Raises:
		frappe.ValidationError: If warehouses are same and no inventory dimensions differ
		"""

		if frappe.get_single_value("Stock Settings", "validate_material_transfer_warehouses"):
			from erpnext.stock.doctype.inventory_dimension.inventory_dimension import get_inventory_dimensions

			inventory_dimensions = get_inventory_dimensions()
			if self.purpose == "Material Transfer":
				for item in self.items:
					if cstr(item.s_warehouse) == cstr(item.t_warehouse):
						if not inventory_dimensions:
							frappe.throw(
								_(
									"Row #{0}: Source and Target Warehouse cannot be the same for Material Transfer"
								).format(item.idx),
								title=_("Invalid Source and Target Warehouse"),
							)
						else:
							difference_found = False
							for dimension in inventory_dimensions:
								fieldname = (
									dimension.source_fieldname
									if dimension.source_fieldname.startswith("to_")
									else f"to_{dimension.source_fieldname}"
								)
								if (
									item.get(dimension.source_fieldname)
									and item.get(fieldname)
									and item.get(dimension.source_fieldname) != item.get(fieldname)
								):
									difference_found = True
									break
							if not difference_found:
								frappe.throw(
									_(
										"Row #{0}: Source, Target Warehouse and Inventory Dimensions cannot be the exact same for Material Transfer"
									).format(item.idx),
									title=_("Invalid Source and Target Warehouse"),
								)

	def get_matched_items(self, item_code):
		"""Raw material rows consumed against the BOM item, including its alternatives."""
		items = [item for item in self.items if item.s_warehouse]
		return [
			row
			for row in items or self.get_consumed_items()
			if (row.original_item or row.item_code) == item_code
		]

	def get_consumed_items(self):
		"""Get all raw materials consumed through consumption entries"""
		parent = frappe.qb.DocType("Stock Entry")
		child = frappe.qb.DocType("Stock Entry Detail")

		query = (
			frappe.qb.from_(parent)
			.join(child)
			.on(parent.name == child.parent)
			.select(
				child.item_code,
				Sum(child.qty).as_("qty"),
				Sum(child.transfer_qty).as_("transfer_qty"),
				child.original_item,
			)
			.where(
				(parent.docstatus == 1)
				& (parent.purpose == "Material Consumption for Manufacture")
				& (parent.work_order == self.work_order)
			)
			.groupby(child.item_code, child.original_item)
		)

		return query.run(as_dict=True)

	@frappe.whitelist()
	def get_stock_and_rate(self):
		"""
		Updates rate and availability of all the items.
		Called from Update Rate and Availability button.
		"""
		self.set_work_order_details()
		self.set_transfer_qty()
		self.set_actual_qty()
		self.calculate_rate_and_amount()

	def calculate_rate_and_amount(self, reset_outgoing_rate=True, raise_error_if_no_rate=True):
		self.set_basic_rate(reset_outgoing_rate, raise_error_if_no_rate)
		init_landed_taxes_and_totals(self)
		self.distribute_additional_costs()
		self.update_valuation_rate()
		self.set_total_incoming_outgoing_value()
		self.set_total_amount()

	def set_basic_rate(self, reset_outgoing_rate=True, raise_error_if_no_rate=True):
		"""
		Set rate for outgoing, secondary and finished items
		"""
		# Set rate for outgoing items
		outgoing_items_cost = self.set_rate_for_outgoing_items(reset_outgoing_rate, raise_error_if_no_rate)
		has_consumption_basis = self.has_consumption_basis()

		secondary_items_cost_basis = self.get_secondary_items_cost_basis(outgoing_items_cost)

		items = []
		# Set basic rate for incoming items
		# Own-cost rows first: their value is deducted from the basis the percentage
		# allocated rows and the finished good split, so it must be known before those.
		finished_items_last = sorted(
			self.get("items"),
			key=lambda row: (cint(row.is_finished_item), cint(not is_costed_out_of_finished_item(row))),
		)
		for d in finished_items_last:
			if d.s_warehouse or d.set_basic_rate_manually:
				if d.set_basic_rate_manually:
					d.basic_amount = flt(flt(d.transfer_qty) * flt(d.basic_rate), d.precision("basic_amount"))
				continue

			# Zero-qty secondary items carry no inventory value; skip rate calculation
			if d.secondary_item_type and flt(d.transfer_qty) == 0:
				d.basic_rate = 0.0
				d.basic_amount = 0.0
				continue

			self._set_incoming_item_rate(
				d,
				outgoing_items_cost,
				secondary_items_cost_basis,
				has_consumption_basis,
				raise_error_if_no_rate,
				zero_valuation_items,
			)

		if zero_valuation_items:
			self._notify_zero_valuation_rate(zero_valuation_items)

	def _set_incoming_item_rate(
		self,
		d,
		outgoing_items_cost,
		secondary_items_cost_basis,
		has_consumption_basis,
		raise_error_if_no_rate,
		zero_valuation_items,
	):
		has_derived_rate = False

		# a zero valued finished good takes no share of the cost, even before it has a rate
		if (
			d.allow_zero_valuation_rate
			and (d.basic_rate or d.is_finished_item)
			and self.purpose != "Receive from Customer"
		):
			if d.basic_rate:
				zero_valuation_items.append(d.item_code)
			d.basic_rate = 0.0
		elif d.is_finished_item:
			if self.purpose == "Manufacture":
				# the cost is split over every finished good row, so a split row is not given all of it
				d.basic_rate = self.get_basic_rate_for_manufactured_item(
					self.get_finished_items_qty(), outgoing_items_cost, has_consumption_basis
				)
				has_derived_rate = has_consumption_basis or self.has_manually_rated_finished_items()
			elif self.purpose == "Repack":
				d.basic_rate = self.get_basic_rate_for_repacked_items(d.transfer_qty, outgoing_items_cost)
				# Repack rate comes from consumed source-warehouse rows, not consumption entries
				has_derived_rate = any(item.s_warehouse for item in self.get("items"))

			if self.bom_no:
				d.basic_rate *= frappe.get_value("BOM", self.bom_no, "cost_allocation_per") / 100
		elif is_costed_out_of_finished_item(d):
			# Recomputed every time: a rate fetched before the target warehouse was set
			# must not stick to the row.
			d.basic_rate = self.get_row_valuation_rate(d, raise_error_if_no_rate)
			has_derived_rate = True
		elif d.secondary_item_type and d.bom_secondary_item:
			cost_allocation_per = flt(
				frappe.get_value("BOM Secondary Item", d.bom_secondary_item, "cost_allocation_per")
			)
			if flt(d.transfer_qty):
				allocation_basis = secondary_items_cost_basis - self.get_costed_out_items_cost()
				d.basic_rate = (allocation_basis * (cost_allocation_per / 100)) / d.transfer_qty
				has_derived_rate = True

		# A rate of zero that was derived rather than left unset is a real cost. Falling back to
		# the item's valuation here would value free inputs, or an unallocated row, as output.
		if not d.basic_rate and not d.allow_zero_valuation_rate and not has_derived_rate:
			d.basic_rate = self.get_row_valuation_rate(d, raise_error_if_no_rate)

		# do not round off basic rate to avoid precision loss
		d.basic_rate = flt(d.basic_rate)
		d.basic_amount = flt(flt(d.transfer_qty) * flt(d.basic_rate), d.precision("basic_amount"))

	def get_row_valuation_rate(self, d, raise_error_if_no_rate):
		return get_valuation_rate(
			d.item_code,
			d.t_warehouse,
			self.doctype,
			self.name,
			d.allow_zero_valuation_rate,
			currency=erpnext.get_company_currency(self.company),
			company=self.company,
			raise_error_if_no_rate=raise_error_if_no_rate,
			batch_no=d.batch_no,
			serial_and_batch_bundle=d.serial_and_batch_bundle,
			posting_datetime=get_combine_datetime(self.posting_date, self.posting_time),
			creation=self.first_sle_creation,
		)

	@property
	def first_sle_creation(self):
		"""Creation of this entry's earliest ledger entry, if it has posted any yet."""
		return frappe.db.get_value(
			"Stock Ledger Entry",
			{"voucher_no": self.name, "voucher_type": self.doctype, "is_cancelled": 0},
			"creation",
			order_by="creation asc",
		)

	def _notify_zero_valuation_rate(self, items):
		if len(items) > 1:
			message = _(
				"Items rate has been updated to zero as Allow Zero Valuation Rate is checked for the following items: {0}"
			).format(", ".join(frappe.bold(item) for item in items))
		else:
			message = _(
				"Item rate has been updated to zero as Allow Zero Valuation Rate is checked for item {0}"
			).format(frappe.bold(items[0]))

		frappe.msgprint(message, alert=True)

	def set_rate_for_outgoing_items(self, reset_outgoing_rate=True, raise_error_if_no_rate=True):
		outgoing_items_cost = 0.0
		for d in self.get("items"):
			if d.s_warehouse:
				if reset_outgoing_rate:
					args = self.get_args_for_incoming_rate(d)
					rate = get_incoming_rate(args, raise_error_if_no_rate)
					if rate >= 0:
						d.basic_rate = rate

				d.basic_amount = flt(flt(d.transfer_qty) * flt(d.basic_rate), d.precision("basic_amount"))
				if not d.t_warehouse:
					outgoing_items_cost += flt(d.basic_amount)

		return outgoing_items_cost

	def get_args_for_incoming_rate(self, item):
		return frappe._dict(
			{
				"item_code": item.item_code,
				"warehouse": item.s_warehouse or item.t_warehouse,
				"posting_date": self.posting_date,
				"posting_time": self.posting_time,
				"qty": item.s_warehouse and -1 * flt(item.transfer_qty) or flt(item.transfer_qty),
				"voucher_type": self.doctype,
				"voucher_no": self.name,
				"company": self.company,
				"allow_zero_valuation": item.allow_zero_valuation_rate,
				"serial_and_batch_bundle": item.serial_and_batch_bundle,
				"voucher_detail_no": item.name,
				"batch_no": item.batch_no,
				"serial_no": item.serial_no,
			}
		)

	def get_finished_items_qty(self) -> float:
		"""Qty of the received finished good rows whose rate is derived from the consumed cost.
		Manual and zero valued rows take no share, so the others carry the whole cost."""
		return sum(
			flt(d.transfer_qty)
			for d in self.get("items")
			if d.is_finished_item
			and d.t_warehouse
			and not d.s_warehouse
			and not d.set_basic_rate_manually
			and not d.allow_zero_valuation_rate
		)

	def has_manually_rated_finished_items(self) -> bool:
		"""Whether hand rated finished goods took part of the cost, so a zero left for the rest is real."""
		return self.get_manually_rated_finished_items()[1] > 0

	def get_manually_rated_finished_items(self) -> tuple[float, float]:
		"""Qty and value of the received finished good rows whose rate was set by hand."""
		rows = [
			d
			for d in self.get("items")
			if d.is_finished_item and d.t_warehouse and not d.s_warehouse and d.set_basic_rate_manually
		]
		return (
			sum(flt(d.transfer_qty) for d in rows),
			sum(flt(d.transfer_qty) * flt(d.basic_rate) for d in rows),
		)

	def get_basic_rate_for_repacked_items(self, finished_item_qty, outgoing_items_cost):
		outgoing_items_cost -= self.get_costed_out_items_cost()

		finished_items = [
			d.item_code for d in self.get("items") if d.is_finished_item and not d.set_basic_rate_manually
		]
		if len(finished_items) == 1:
			return flt(outgoing_items_cost / finished_item_qty)
		else:
			unique_finished_items = set(finished_items)
			if unique_finished_items:
				total_fg_qty = sum(
					[
						flt(d.transfer_qty)
						for d in self.items
						if d.is_finished_item and not d.set_basic_rate_manually
					]
				)
				return flt(outgoing_items_cost / total_fg_qty)

	def has_consumption_basis(self) -> bool:
		"""Whether the cost of the consumed items is known, even when that cost is zero."""
		if any(d.s_warehouse for d in self.get("items")):
			return True

		return self.is_rm_cost_from_consumption_entries()

	def is_rm_cost_from_consumption_entries(self) -> bool:
		settings = frappe.get_single("Manufacturing Settings")
		if settings.material_consumption and settings.get_rm_cost_from_consumption_entry and self.work_order:
			return bool(self.get_consumption_entries())

		return False

	def get_consumption_entries(self) -> list[str]:
		# Cached: queried in both has_consumption_basis() and get_basic_rate_for_manufactured_item()
		if getattr(self, "_consumption_entries", None) is None:
			self._consumption_entries = frappe.get_all(
				"Stock Entry",
				filters={
					"docstatus": 1,
					"work_order": self.work_order,
					"purpose": "Material Consumption for Manufacture",
				},
				pluck="name",
			)
		return self._consumption_entries

	def set_bomless_secondary_valuation_types(self):
		"""Secondary rows without a BOM link choose their own costing: valuation rate or manual.

		There is no percentage to allocate without a BOM row, so % of Component Cost is rejected."""
		for d in self.get("items"):
			if d.bom_secondary_item:
				continue

			if not d.secondary_item_type:
				if d.valuation_type:
					d.valuation_type = ""
					d.set_basic_rate_manually = 0
				continue

			if d.valuation_type == "% of Component Cost":
				frappe.throw(
					_(
						"Row #{0}: % of Component Cost needs a BOM secondary item. Choose Valuation Rate or Manual for {1}."
					).format(d.idx, frappe.bold(d.item_code))
				)

			if not d.valuation_type:
				d.valuation_type = "Valuation Rate"

			d.set_basic_rate_manually = cint(d.valuation_type == "Manual")

	def get_costed_out_items_cost(self) -> float:
		"""Total value of the rows that are deducted from the cost the other incoming rows split."""
		return sum(flt(d.basic_amount) for d in self.get("items") if is_costed_out_of_finished_item(d))

	def get_secondary_items_cost_basis(self, outgoing_items_cost) -> float:
		"""The cost a BOM allocation splits: the consumed rows, or the entry that replaced them."""
		if outgoing_items_cost or self.purpose != "Manufacture" or not self.work_order:
			return outgoing_items_cost

		settings = frappe.get_single("Manufacturing Settings")
		if not (settings.material_consumption and settings.get_rm_cost_from_consumption_entry):
			return outgoing_items_cost

		if not self.get_consumption_entries():
			return outgoing_items_cost

		return self._fetch_consumption_entry_cost()

	def get_basic_rate_for_manufactured_item(
		self, finished_item_qty, outgoing_items_cost=0, has_consumption_basis=False
	) -> float:
		settings = frappe.get_single("Manufacturing Settings")
		scrap_items_cost = self.get_costed_out_items_cost()
		manual_qty, manual_cost = self.get_manually_rated_finished_items()

		if settings.material_consumption:
			outgoing_items_cost = self._get_rm_cost_for_manufacture(
				settings, finished_item_qty + manual_qty, outgoing_items_cost, has_consumption_basis
			)

		cost_left = outgoing_items_cost - scrap_items_cost - manual_cost
		if self.flags.via_repost:
			cost_left = max(cost_left, 0)

		return flt(cost_left / finished_item_qty)

	def _get_rm_cost_for_manufacture(
		self, settings, finished_item_qty, outgoing_items_cost, has_consumption_basis=False
	):
		if settings.get_rm_cost_from_consumption_entry and self.work_order:
			# Validate only if Material Consumption Entry exists for the Work Order.
			if self.get_consumption_entries():
				self._validate_no_raw_materials_in_manufacture_entry(settings)
				self._validate_single_manufacture_entry()
				return self._fetch_consumption_entry_cost()
		# Estimate from the BOM only when nothing was consumed. A consumed cost of zero is a
		# real cost, so substituting BOM rates would value free inputs as output.
		elif not outgoing_items_cost and not has_consumption_basis:
			bom_items = self.get_bom_raw_materials(finished_item_qty)
			outgoing_items_cost = sum([flt(row.qty) * flt(row.rate) for row in bom_items.values()])

		return outgoing_items_cost

	def _validate_no_raw_materials_in_manufacture_entry(self, settings):
		for item in self.items:
			if not item.is_finished_item and not item.secondary_item_type and not item.valuation_type:
				label = frappe.get_meta(settings.doctype).get_label("get_rm_cost_from_consumption_entry")
				frappe.throw(
					_(
						"Row {0}: As {1} is enabled, raw materials cannot be added to {2} entry. Use {3} entry to consume raw materials."
					).format(
						item.idx,
						frappe.bold(label),
						frappe.bold(_("Manufacture")),
						frappe.bold(_("Material Consumption for Manufacture")),
					)
				)

	def _validate_single_manufacture_entry(self):
		if frappe.db.exists(
			"Stock Entry",
			{
				"docstatus": 1,
				"work_order": self.work_order,
				"purpose": "Manufacture",
				"name": ("!=", self.name),
			},
		):
			frappe.throw(
				_("Only one {0} entry can be created against the Work Order {1}").format(
					frappe.bold(_("Manufacture")), frappe.bold(self.work_order)
				)
			)

	def _fetch_consumption_entry_cost(self):
		SE = frappe.qb.DocType("Stock Entry")
		SE_ITEM = frappe.qb.DocType("Stock Entry Detail")

		return (
			frappe.qb.from_(SE)
			.left_join(SE_ITEM)
			.on(SE.name == SE_ITEM.parent)
			.select(Sum(SE_ITEM.valuation_rate * SE_ITEM.transfer_qty))
			.where(
				(SE.docstatus == 1)
				& (SE.work_order == self.work_order)
				& (SE.purpose == "Material Consumption for Manufacture")
			)
		).run()[0][0] or 0

	def get_basic_rate_for_manufactured_item(
		self, finished_item_qty, outgoing_items_cost=0, has_consumption_basis=False
	) -> float:
		settings = frappe.get_single("Manufacturing Settings")
		scrap_items_cost = self.get_costed_out_items_cost()
		manual_qty, manual_cost = self.get_manually_rated_finished_items()

		if settings.material_consumption:
			if settings.get_rm_cost_from_consumption_entry and self.work_order:
				# Validate only if Material Consumption Entry exists for the Work Order.
				if self.get_consumption_entries():
					for item in self.items:
						if (
							not item.is_finished_item
							and not item.secondary_item_type
							and not item.valuation_type
						):
							label = frappe.get_meta(settings.doctype).get_label(
								"get_rm_cost_from_consumption_entry"
							)
							frappe.throw(
								_(
									"Row {0}: As {1} is enabled, raw materials cannot be added to {2} entry. Use {3} entry to consume raw materials."
								).format(
									item.idx,
									frappe.bold(label),
									frappe.bold(_("Manufacture")),
									frappe.bold(_("Material Consumption for Manufacture")),
								)
							)

					if frappe.db.exists(
						"Stock Entry",
						{
							"docstatus": 1,
							"work_order": self.work_order,
							"purpose": "Manufacture",
							"name": ("!=", self.name),
						},
					):
						frappe.throw(
							_("Only one {0} entry can be created against the Work Order {1}").format(
								frappe.bold(_("Manufacture")), frappe.bold(self.work_order)
							)
						)

					outgoing_items_cost = self._fetch_consumption_entry_cost()

			# Estimate from the BOM only when nothing was consumed. A consumed cost of zero is a
			# real cost, so substituting BOM rates would value free inputs as output.
			elif not outgoing_items_cost and not has_consumption_basis:
				bom_items = self.get_bom_raw_materials(
					finished_item_qty + manual_qty, split_alternative_items=False
				)
				outgoing_items_cost = sum([flt(row.qty) * flt(row.rate) for row in bom_items.values()])

		cost_left = outgoing_items_cost - scrap_items_cost - manual_cost
		if self.flags.via_repost:
			cost_left = max(cost_left, 0)

		return flt(cost_left / finished_item_qty)

	def distribute_additional_costs(self):
		# If no incoming items, set additional costs blank
		if not any(d.item_code for d in self.items if d.t_warehouse):
			self.additional_costs = []

		self.total_additional_costs = sum(flt(t.base_amount) for t in self.get("additional_costs"))

		incoming_items, basis, total_basis = self.get_additional_cost_allocation()

		for d in self.get("items"):
			d.additional_cost = 0

		if not total_basis:
			return

		for d in incoming_items:
			d.additional_cost = (flt(d.get(basis)) / total_basis) * self.total_additional_costs

	def get_additional_cost_allocation(self):
		if self.purpose in ("Repack", "Manufacture"):
			incoming_items = [d for d in self.get("items") if d.is_finished_item]
		else:
			incoming_items = [d for d in self.get("items") if d.t_warehouse]

		total_basic_amount = sum(flt(d.basic_amount) for d in incoming_items)
		if total_basic_amount:
			return incoming_items, "basic_amount", total_basic_amount

		return incoming_items, "transfer_qty", sum(flt(d.transfer_qty) for d in incoming_items)

	def update_valuation_rate(self, reset_outgoing_rate=True):
		for d in self.get("items"):
			if not reset_outgoing_rate and d.s_warehouse:
				continue

			if d.transfer_qty:
				d.amount = flt(
					flt(flt(d.basic_amount) + flt(d.additional_cost) + flt(d.landed_cost_voucher_amount)),
					d.precision("amount"),
				)
				# Do not round off valuation rate to avoid precision loss
				d.valuation_rate = flt(d.basic_rate) + (
					flt(flt(d.additional_cost) + flt(d.landed_cost_voucher_amount)) / flt(d.transfer_qty)
				)

	def set_total_incoming_outgoing_value(self):
		self.total_incoming_value = self.total_outgoing_value = 0.0
		for d in self.get("items"):
			if d.t_warehouse:
				self.total_incoming_value += flt(d.amount)
			if d.s_warehouse:
				self.total_outgoing_value += flt(d.amount)

		self.value_difference = self.total_incoming_value - self.total_outgoing_value

	def set_total_amount(self):
		self.total_amount = None
		if self.purpose not in ["Manufacture", "Repack"]:
			self.total_amount = sum([flt(item.amount) for item in self.get("items")])

	def set_stock_entry_type(self):
		if self.purpose:
			self.stock_entry_type = frappe.get_cached_value(
				"Stock Entry Type", {"purpose": self.purpose, "is_standard": 1}, "name"
			)

	def set_purpose_for_stock_entry(self):
		if self.stock_entry_type and not self.purpose:
			self.purpose = frappe.get_cached_value("Stock Entry Type", self.stock_entry_type, "purpose")

	def validate_bom(self):
		for d in self.get("items"):
			if d.bom_no and d.is_finished_item:
				item_code = d.original_item or d.item_code
				validate_bom_no(item_code, d.bom_no)

	def validate_purchase_order(self):
		if self.purpose == "Send to Subcontractor" and self.get("purchase_order"):
			is_old_subcontracting_flow = frappe.db.get_value(
				"Purchase Order", self.purchase_order, "is_old_subcontracting_flow"
			)

			if not is_old_subcontracting_flow:
				frappe.throw(
					_("Please select Subcontracting Order instead of Purchase Order {0}").format(
						self.purchase_order
					)
				)

	def validate_closed_subcontracting_order(self):
		order = self.get("subcontracting_order") or self.get("subcontracting_inward_order")
		if order:
			check_on_hold_or_closed_status(
				"Subcontracting Order" if self.get("subcontracting_order") else "Subcontracting Inward Order",
				order,
			)

	def mark_finished_and_secondary_items(self):
		if self.purpose != "Repack" and any(
			[d.item_code for d in self.items if (d.is_finished_item and d.t_warehouse)]
		):
			return

		finished_item = self.get_finished_item()

		if not finished_item and self.purpose == "Manufacture":
			# In case of independent Manufacture entry, don't auto set
			# user must decide and set
			return

		for d in self.items:
			if d.t_warehouse and not d.s_warehouse:
				if d.secondary_item_type or d.valuation_type:
					d.is_finished_item = 0
				elif self.purpose == "Repack" or d.item_code == finished_item:
					d.is_finished_item = 1
			else:
				d.is_finished_item = 0
				d.secondary_item_type = ""

	def get_finished_item(self):
		finished_item = None
		if self.work_order:
			finished_item = frappe.db.get_value("Work Order", self.work_order, "production_item")
		elif self.bom_no:
			finished_item = frappe.db.get_value("BOM", self.bom_no, "item")

		return finished_item

	def validate_finished_goods(self):
		"""
		1. Check if FG exists (mfg, repack)
		2. Check if Multiple FG Items are present (mfg)
		3. Check FG Item and Qty against WO if present (mfg)
		"""
		production_item, wo_qty, finished_items = None, 0, []
		if self.work_order:
			wo_details = frappe.db.get_value("Work Order", self.work_order, ["production_item", "qty"])
			if wo_details:
				production_item, wo_qty = wo_details

		for d in self.get("items"):
			if d.is_finished_item:
				if not self.work_order:
					# Independent MFG Entry/ Repack Entry, no WO to match against
					finished_items.append(d.item_code)
					continue

				if d.item_code != production_item:
					frappe.throw(
						_("Finished Item {0} does not match with Work Order {1}").format(
							d.item_code, self.work_order
						)
					)

				finished_items.append(d.item_code)

		if not finished_items:
			frappe.throw(
				msg=_("There must be atleast 1 Finished Good in this Stock Entry").format(self.name),
				title=_("Missing Finished Good"),
				exc=FinishedGoodError,
			)

		if self.purpose == "Manufacture":
			if len(set(finished_items)) > 1:
				frappe.throw(
					msg=_("Multiple items cannot be marked as finished item"),
					title=_("Note"),
					exc=FinishedGoodError,
				)

			allowance_percentage = flt(
				frappe.db.get_single_value(
					"Manufacturing Settings", "overproduction_percentage_for_work_order"
				)
			)
			allowed_qty = wo_qty + ((allowance_percentage / 100) * wo_qty)

			# No work order could mean independent Manufacture entry, if so skip validation
			if self.work_order and self.fg_completed_qty > allowed_qty:
				frappe.throw(
					_("For quantity {0} should not be greater than allowed quantity {1}").format(
						flt(self.fg_completed_qty), allowed_qty
					)
				)

	def update_stock_ledger(self, allow_negative_stock=False, via_landed_cost_voucher=False):
		"""On submit, post the source legs, recalculate once for bundles picked while posting them,
		then post the target legs. Only the second call updates batch qty, for the whole voucher."""
		source_entries, target_entries = [], []
		finished_item_row = self.get_finished_item_row()
		self.get_sle_for_source_warehouse(source_entries, finished_item_row)
		self.get_sle_for_target_warehouse(target_entries, finished_item_row)

		if self.docstatus == 2:
			self.make_sl_entries(
				(source_entries + target_entries)[::-1],
				allow_negative_stock=allow_negative_stock,
				via_landed_cost_voucher=via_landed_cost_voucher,
			)
			return

		make_sl_entries(source_entries, allow_negative_stock, via_landed_cost_voucher)
		if self.recalculate_for_bundles_picked_while_posting():
			valuation_rates = {d.name: flt(d.valuation_rate) for d in self.items}
			for sle in target_entries:
				sle.incoming_rate = valuation_rates[sle.voucher_detail_no]

		self.make_sl_entries(
			target_entries,
			allow_negative_stock=allow_negative_stock,
			via_landed_cost_voucher=via_landed_cost_voucher,
		)

	def recalculate_for_bundles_picked_while_posting(self) -> bool:
		"""Reload first: posting wrote the picked bundles and their outgoing rates to the rows."""
		if not frappe.db.exists(
			"Stock Ledger Entry",
			{
				"voucher_type": self.doctype,
				"voucher_no": self.name,
				"actual_qty": ("<", 0),
				"auto_created_serial_and_batch_bundle": 1,
				"is_cancelled": 0,
			},
		):
			return False

		self.reload()
		self.calculate_rate_and_amount(reset_outgoing_rate=False, raise_error_if_no_rate=False)
		self.db_update_all()
		return True

	def get_finished_item_row(self):
		finished_item_row = None
		if self.purpose in ("Manufacture", "Repack"):
			for d in self.get("items"):
				if d.is_finished_item:
					finished_item_row = d

		return finished_item_row

	def validate_serial_batch_bundle_type(self, serial_and_batch_bundle):
		if (
			frappe.db.get_value("Serial and Batch Bundle", serial_and_batch_bundle, "type_of_transaction")
			!= "Outward"
		):
			frappe.throw(
				_(
					"The Serial and Batch Bundle {0} is not valid for this transaction. The 'Type of Transaction' should be 'Outward' instead of 'Inward' in Serial and Batch Bundle {0}"
				).format(get_link_to_form(_("Serial and Batch Bundle"), serial_and_batch_bundle)),
				title=_("Invalid Serial and Batch Bundle"),
			)

	def get_sle_for_source_warehouse(self, sl_entries, finished_item_row):
		for d in self.get("items"):
			if cstr(d.s_warehouse):
				if d.serial_and_batch_bundle and self.docstatus == 1:
					self.validate_serial_batch_bundle_type(d.serial_and_batch_bundle)

				sle = self.get_sl_entries(
					d,
					{
						"warehouse": cstr(d.s_warehouse),
						"actual_qty": -flt(d.transfer_qty),
						"incoming_rate": 0,
					},
				)
				if cstr(d.t_warehouse):
					sle.dependant_sle_voucher_detail_no = d.name
				elif finished_item_row and (
					finished_item_row.item_code != d.item_code
					or finished_item_row.t_warehouse != d.s_warehouse
				):
					sle.dependant_sle_voucher_detail_no = finished_item_row.name

				if sle.serial_and_batch_bundle and self.docstatus == 2:
					bundle_id = frappe.get_cached_value(
						"Serial and Batch Bundle",
						{
							"voucher_detail_no": d.name,
							"voucher_no": self.name,
							"is_cancelled": 0,
							"type_of_transaction": "Outward",
						},
						"name",
					)

					if bundle_id:
						sle.serial_and_batch_bundle = bundle_id

				sl_entries.append(sle)

	def make_serial_and_batch_bundle_for_transfer(self):
		ids = frappe._dict(
			frappe.get_all(
				"Stock Entry Detail",
				fields=["name", "serial_and_batch_bundle"],
				filters={"parent": self.outgoing_stock_entry, "serial_and_batch_bundle": ("is", "set")},
				as_list=1,
			)
		)

		if not ids:
			return

		for d in self.get("items"):
			serial_and_batch_bundle = ids.get(d.ste_detail)
			if not serial_and_batch_bundle:
				continue

			d.serial_and_batch_bundle = self.make_package_for_transfer(
				serial_and_batch_bundle, d.s_warehouse, "Outward", do_not_submit=True
			)

	def get_sle_for_target_warehouse(self, sl_entries, finished_item_row):
		for d in self.get("items"):
			if cstr(d.t_warehouse):
				sle = self.get_sl_entries(
					d,
					{
						"warehouse": cstr(d.t_warehouse),
						"actual_qty": flt(d.transfer_qty),
						"incoming_rate": flt(d.valuation_rate),
					},
				)

				# every finished good row takes its rate from the consumed cost, not only the last one
				if cstr(d.s_warehouse) or (finished_item_row and d.is_finished_item):
					sle.recalculate_rate = 1

				allowed_types = [
					"Material Transfer",
					"Send to Subcontractor",
					"Material Transfer for Manufacture",
				]

				if self.purpose in allowed_types and d.serial_and_batch_bundle and self.docstatus == 1:
					sle.serial_and_batch_bundle = self.make_package_for_transfer(
						d.serial_and_batch_bundle, d.t_warehouse
					)

				if sle.serial_and_batch_bundle and self.docstatus == 2:
					bundle_id = frappe.get_cached_value(
						"Serial and Batch Bundle",
						{
							"voucher_detail_no": d.name,
							"voucher_no": self.name,
							"is_cancelled": 0,
							"type_of_transaction": "Inward",
						},
						"name",
					)

					if sle.serial_and_batch_bundle != bundle_id:
						sle.serial_and_batch_bundle = bundle_id

				sl_entries.append(sle)

	def get_gl_entries(self, inventory_account_map):
		gl_entries = super().get_gl_entries(inventory_account_map)

		incoming_items, basis, divide_based_on = self.get_additional_cost_allocation()

		item_account_wise_additional_cost = self._build_additional_cost_per_item_account(
			incoming_items, basis, divide_based_on
		)

		if item_account_wise_additional_cost:
			self._append_additional_cost_gl_entries(gl_entries, item_account_wise_additional_cost)

		self.set_gl_entries_for_landed_cost_voucher(gl_entries, inventory_account_map)
		return process_gl_map(gl_entries, from_repost=frappe.flags.through_repost_item_valuation)

	def _build_additional_cost_per_item_account(self, incoming_items, basis, divide_based_on):
		item_account_wise_additional_cost = {}

		for t in self.get("additional_costs"):
			if not divide_based_on:
				continue
			for d in incoming_items:
				item_account_wise_additional_cost.setdefault((d.item_code, d.name), {})
				item_account_wise_additional_cost[(d.item_code, d.name)].setdefault(
					t.expense_account, {"amount": 0.0, "base_amount": 0.0}
				)

				multiply_based_on = flt(d.get(basis))
				entry = item_account_wise_additional_cost[(d.item_code, d.name)][t.expense_account]
				entry["amount"] += flt(t.amount * multiply_based_on) / divide_based_on
				entry["base_amount"] += flt(t.base_amount * multiply_based_on) / divide_based_on

		return item_account_wise_additional_cost

	def _append_additional_cost_gl_entries(self, gl_entries, item_account_wise_additional_cost):
		for d in self.get("items"):
			for account, amount in item_account_wise_additional_cost.get((d.item_code, d.name), {}).items():
				if not amount:
					continue

				gl_entries.append(
					self.get_gl_dict(
						{
							"account": account,
							"against": d.expense_account,
							"cost_center": d.cost_center,
							"remarks": self.get("remarks") or _("Accounting Entry for Stock"),
							"credit_in_account_currency": flt(amount["amount"]),
							"credit": flt(amount["base_amount"]),
						},
						item=d,
					)
				)

				gl_entries.append(
					self.get_gl_dict(
						{
							"account": d.expense_account,
							"against": account,
							"cost_center": d.cost_center,
							"remarks": self.get("remarks") or _("Accounting Entry for Stock"),
							"credit": -1 * amount["base_amount"],  # negative credit instead of debit
						},
						item=d,
					)
				)

	def set_gl_entries_for_landed_cost_voucher(self, gl_entries, inventory_account_map):
		from erpnext.stock.doctype.landed_cost_voucher.landed_cost_voucher import (
			get_custom_dimension_overrides,
		)

		landed_cost_entries = self.get_item_account_wise_lcv_entries()
		if not landed_cost_entries:
			return

		for item in self.get("items"):
			if item.s_warehouse:
				continue

			for entry in landed_cost_entries.get((item.item_code, item.name), []):
				if not (entry.amount or entry.base_amount):
					continue

				account_currency = get_account_currency(entry.expense_account)
				credit_amount = (
					flt(entry.base_amount)
					if (entry.base_amount or account_currency != self.company_currency)
					else flt(entry.amount)
				)

				_inv_dict = self.get_inventory_account_dict(item, inventory_account_map, "t_warehouse")
				gl_dict = self.get_gl_dict(
					{
						"account": entry.expense_account,
						"against": _inv_dict["account"],
						"cost_center": entry.dimensions.cost_center or item.cost_center,
						"debit": 0.0,
						"credit": credit_amount,
						"remarks": _("Accounting Entry for LCV in Stock Entry {0}").format(self.name),
						"credit_in_account_currency": flt(entry.amount),
						"account_currency": account_currency,
						"project": entry.dimensions.project or item.project,
					},
					item=item,
				)
				gl_dict.update(get_custom_dimension_overrides(entry))
				gl_entries.append(gl_dict)

				# Reclass leg: keeps the item's dimensions so it nets against the base item entry
				# posted to the same expense account.
				account_currency = get_account_currency(item.expense_account)

				gl_entries.append(
					self.get_gl_dict(
						{
							"account": item.expense_account,
							"against": _inv_dict["account"],
							"cost_center": item.cost_center,
							"debit": 0.0,
							"credit": credit_amount * -1,
							"remarks": _("Accounting Entry for LCV in Stock Entry {0}").format(self.name),
							"debit_in_account_currency": flt(entry.amount),
							"account_currency": account_currency,
							"project": item.project,
						},
						item=item,
					)
				)

	@property
	def pro_doc(self):
		if not getattr(self, "_wo_doc", None):
			if self.work_order:
				self._wo_doc = frappe.get_doc("Work Order", self.work_order)
		return getattr(self, "_wo_doc", None)

	def make_stock_reserve_for_wip_and_fg(self):
		if self.is_stock_reserve_for_work_order():
			pro_doc = frappe.get_doc("Work Order", self.work_order)
			if (
				self.purpose == "Manufacture"
				and not pro_doc.sales_order
				and not self.job_card
				and not pro_doc.production_plan_sub_assembly_item
				and not pro_doc.subcontracting_inward_order
			):
				return

			pro_doc.set_reserved_qty_for_wip_and_fg(self)

	def reserve_stock_for_subcontracting(self):
		if self.purpose == "Send to Subcontractor" and frappe.get_value(
			"Subcontracting Order", self.subcontracting_order, "reserve_stock"
		):
			items = {}
			for item in self.items:
				if item.sco_rm_detail in items:
					items[item.sco_rm_detail].qty_to_reserve += item.transfer_qty
					items[item.sco_rm_detail].serial_and_batch_bundles.append(item.serial_and_batch_bundle)
				else:
					items[item.sco_rm_detail] = frappe._dict(
						{
							"name": item.sco_rm_detail,
							"qty_to_reserve": item.transfer_qty,
							"warehouse": item.t_warehouse,
							"reference_voucher_detail_no": item.name,
							"serial_and_batch_bundles": [item.serial_and_batch_bundle],
						}
					)

			frappe.get_doc("Subcontracting Order", self.subcontracting_order).reserve_raw_materials(
				items=items.values(), stock_entry=self.name
			)

	def cancel_stock_reserve_for_wip_and_fg(self):
		if self.is_stock_reserve_for_work_order():
			pro_doc = frappe.get_doc("Work Order", self.work_order)
			if (
				self.purpose == "Manufacture"
				and not pro_doc.sales_order
				and not pro_doc.production_plan_sub_assembly_item
			):
				return

			pro_doc.cancel_reserved_qty_for_wip_and_fg(self)

	def is_stock_reserve_for_work_order(self):
		if (
			self.work_order
			and self.purpose in ["Material Transfer for Manufacture", "Manufacture"]
			and frappe.get_cached_value("Work Order", self.work_order, "reserve_stock")
		):
			return True

		return False

	def before_sl_preview(self):
		self.release_work_order_reservation_for_preview()

	def before_gl_preview(self):
		self.release_work_order_reservation_for_preview()

	def release_work_order_reservation_for_preview(self):
		"""Releases the Work Order's own reservation as submit does, inside the rolled-back preview."""
		if not self.is_stock_reserve_for_work_order():
			return

		self.db_set("docstatus", 1, update_modified=False)
		frappe.get_doc("Work Order", self.work_order).update_required_items()

	@frappe.whitelist()
	def get_item_details(self, args: ItemDetailsCtx | None = None, for_update: bool = False):
		item = self._fetch_item_data(args)
		item_group_defaults = get_item_group_defaults(item.name, self.company)
		brand_defaults = get_brand_defaults(item.name, self.company)

		ret = self._build_item_ret(args, item, item_group_defaults, brand_defaults, for_update)
		self._apply_account_defaults(ret)

		args["posting_date"] = self.posting_date
		args["posting_time"] = self.posting_time
		ret.update(get_warehouse_details(args) if args.get("warehouse") else {})

		if self.purpose == "Send to Subcontractor":
			self._resolve_subcontract_item(args, ret)

		barcode_data = get_barcode_data(item_code=item.name)
		if barcode_data and len(barcode_data.get(item.name)) == 1:
			ret["barcode"] = barcode_data.get(item.name)[0]

		return ret

	@frappe.whitelist()
	def get_item_details(self, args: ItemDetailsCtx = None, for_update: bool = False):
		item = frappe.qb.DocType("Item")
		item_default = frappe.qb.DocType("Item Default")

		result = (
			frappe.qb.from_(item_dt)
			.left_join(item_default)
			.on((item_dt.name == item_default.parent) & (item_default.company == self.company))
			.select(
				item_dt.name,
				item_dt.stock_uom,
				item_dt.description,
				item_dt.image,
				item_dt.is_stock_item,
				item_dt.item_name,
				item_dt.item_group,
				item_dt.has_batch_no,
				item_dt.sample_quantity,
				item_dt.has_serial_no,
				item_dt.allow_alternative_item,
				item_default.expense_account,
				item_default.buying_cost_center,
			)
			.where(
				(item_dt.name == args.get("item_code"))
				& (item_dt.disabled == 0)
				& (
					(item_dt.end_of_life.isnull())
					| (item_dt.end_of_life < "1900-01-01")
					| (item_dt.end_of_life > nowdate())
				)
			)
		).run(as_dict=True)

		if not result:
			frappe.throw(
				_("Item {0} is not active or end of life has been reached").format(args.get("item_code"))
			)

		return result[0]

	def _build_item_ret(self, args, item, item_group_defaults, brand_defaults, for_update):
		ret = frappe._dict(
			{
				"uom": item.stock_uom,
				"stock_uom": item.stock_uom,
				"description": item.description,
				"image": item.image,
				"item_name": item.item_name,
				"cost_center": get_default_cost_center(
					args, item, item_group_defaults, brand_defaults, self.company
				),
				"qty": args.get("qty"),
				"transfer_qty": args.get("qty"),
				"conversion_factor": 1,
				"actual_qty": 0,
				"basic_rate": 0,
				"has_serial_no": item.has_serial_no,
				"has_batch_no": item.has_batch_no,
				"sample_quantity": item.sample_quantity,
				"expense_account": item.expense_account or item_group_defaults.get("expense_account"),
				"is_stock_item": item.is_stock_item,
			}
		)

		if self.purpose == "Send to Subcontractor":
			ret["allow_alternative_item"] = item.allow_alternative_item
		elif self.work_order and self.purpose in WORK_ORDER_ALTERNATIVE_ITEM_PURPOSES:
			ret["allow_alternative_item"] = cint(
				item.allow_alternative_item
				and frappe.db.get_value("Work Order", self.work_order, "allow_alternative_item")
			)

		if args.get("uom") and for_update:
			ret.update(get_uom_details(args.get("item_code"), args.get("uom"), args.get("qty")))

		if self.purpose == "Material Issue":
			ret["expense_account"] = item.get("expense_account") or item_group_defaults.get("expense_account")

		return ret

	def _apply_account_defaults(self, ret):
		if not ret.get("expense_account"):
			ret["expense_account"] = frappe.get_cached_value(
				"Company", self.company, "stock_adjustment_account"
			)

		for company_field, field in {
			"stock_adjustment_account": "expense_account",
			"cost_center": "cost_center",
		}.items():
			if not ret.get(field):
				ret[field] = frappe.get_cached_value("Company", self.company, company_field)

	def _resolve_subcontract_item(self, args, ret):
		if not (self.get(self.subcontract_data.order_field) and args.get("item_code")):
			return

		subcontract_items = frappe.get_all(
			self.subcontract_data.order_supplied_items_field,
			{
				"parent": self.get(self.subcontract_data.order_field),
				"rm_item_code": args.get("item_code"),
			},
			"main_item_code",
		)

		if subcontract_items and len(subcontract_items) == 1:
			ret["subcontracted_item"] = subcontract_items[0].main_item_code

	@frappe.whitelist()
	def set_items_for_stock_in(self):
		self.items = []

		if self.outgoing_stock_entry and self.purpose == "Material Transfer":
			doc = frappe.get_doc("Stock Entry", self.outgoing_stock_entry)

			if doc.per_transferred == 100:
				frappe.throw(_("Goods are already received against the outward entry {0}").format(doc.name))

			for d in doc.items:
				self.append(
					"items",
					{
						"s_warehouse": d.t_warehouse,
						"item_code": d.item_code,
						"qty": d.qty,
						"uom": d.uom,
						"against_stock_entry": d.parent,
						"ste_detail": d.name,
						"stock_uom": d.stock_uom,
						"conversion_factor": d.conversion_factor,
					},
				)

	@frappe.whitelist()
	def get_items(self):
		if self.pick_list:
			return

		self.set("items", [])
		if self.purpose_cls and hasattr(self.purpose_cls, "add_items"):
			self.purpose_cls(self).add_items()

		self.set_serial_batch_from_reserved_entry()
		self.set_actual_qty()
		self.validate_customer_provided_item()
		self.calculate_rate_and_amount(raise_error_if_no_rate=False)

	def set_serial_batch_from_reserved_entry(self):
		StockEntrySABB(self).set_serial_batch_based_on_reservation()

	def set_process_loss_qty(self):
		if self.purpose not in ("Manufacture", "Repack"):
			return

		precision = self.precision("process_loss_qty")
		process_loss_qty = self.get_pending_process_loss_qty()
		if process_loss_qty and flt(self.process_loss_qty, precision) != flt(process_loss_qty, precision):
			self.process_loss_qty = flt(process_loss_qty, precision)

			frappe.msgprint(_("The Process Loss Qty has reset as per job cards Process Loss Qty"), alert=True)

		if not self.process_loss_percentage and not self.process_loss_qty:
			self.process_loss_percentage = frappe.get_cached_value(
				"BOM", self.bom_no, "process_loss_percentage"
			)

		if self.process_loss_percentage and not self.process_loss_qty:
			self.process_loss_qty = flt(
				(flt(self.fg_completed_qty) * flt(self.process_loss_percentage)) / 100
			)
		elif self.process_loss_qty and self.fg_completed_qty:
			# re-derive the percentage on every pass: when fg_completed_qty changes, a
			# percentage computed against the previous quantity is stale. Guarding on
			# fg_completed_qty (rather than on an empty percentage) also avoids a
			# ZeroDivisionError when the quantity has not been entered yet.
			self.process_loss_percentage = flt(
				(flt(self.process_loss_qty) / flt(self.fg_completed_qty)) * 100
			)

	def validate_job_card_pending_production(self):
		"""A draft created before other entries were submitted must not book more than the job
		card still has left; without this, a stale draft over-produces the finished good."""
		if self.purpose != "Manufacture" or not self.job_card:
			return

		if self._action == "update_after_submit":
			return

		job_card = frappe.get_doc("Job Card", self.job_card)
		if job_card.is_corrective_job_card or job_card.is_subcontracted:
			return

		precision = frappe.get_precision("Stock Entry Detail", "qty")
		pending_qty = flt(
			flt(job_card.for_quantity)
			- flt(job_card.pending_qty)
			- flt(job_card.manufactured_qty)
			- flt(job_card.get_consumed_process_loss()),
			precision,
		)
		finished_qty = flt(sum(flt(d.transfer_qty) for d in self.items if d.is_finished_item), precision)
		entry_qty = flt(finished_qty + flt(self.process_loss_qty), precision)

		if entry_qty > pending_qty:
			item_code = job_card.finished_good or job_card.production_item
			uom = frappe.get_cached_value("Item", item_code, "stock_uom")
			frappe.throw(
				_(
					"The Job Card {0} has only {1} left to produce, but this entry books {2} ({3} finished goods and {4} process loss). Cancel or update its other manufacture entries first."
				).format(
					frappe.bold(self.job_card),
					frappe.bold(f"{pending_qty} {uom}"),
					frappe.bold(f"{entry_qty} {uom}"),
					f"{finished_qty} {uom}",
					f"{flt(self.process_loss_qty, precision)} {uom}",
				)
			)

	def get_pending_process_loss_qty(self):
		"""Loss this entry should still book: the job card's unbooked loss when the entry
		belongs to one, else the unbooked portion of the largest operation loss on the work order."""
		if self.job_card:
			job_card = frappe.get_doc("Job Card", self.job_card)
			return max(flt(job_card.process_loss_qty) - flt(job_card.get_consumed_process_loss()), 0)

		if self.work_order:
			data = frappe.get_all(
				"Work Order Operation",
				filters={"parent": self.work_order},
				fields=[{"MAX": "process_loss_qty", "as": "process_loss_qty"}],
			)
			max_operation_loss = flt(data[0].process_loss_qty) if data else 0
			booked_loss = flt(frappe.db.get_value("Work Order", self.work_order, "process_loss_qty"))
			return max(max_operation_loss - booked_loss, 0)

		return 0

	def set_work_order_details(self):
		if self.work_order:
			# common validations
			if self.pro_doc and not self.pro_doc.track_semi_finished_goods:
				self.bom_no = self.pro_doc.bom_no
			else:
				# invalid work order
				self.work_order = None

	def load_items_from_bom(self):
		if self.work_order:
			item_code = self.pro_doc.production_item
			to_warehouse = self.pro_doc.fg_warehouse
		else:
			item_code = frappe.db.get_value("BOM", self.bom_no, "item")
			to_warehouse = self.to_warehouse

		item = get_item_defaults(item_code, self.company)

		if not self.work_order and not to_warehouse:
			# in case of BOM
			to_warehouse = item.get("default_warehouse")

		expense_account = item.get("expense_account")
		if not expense_account:
			expense_account = frappe.get_cached_value("Company", self.company, "stock_adjustment_account")

		args = {
			"to_warehouse": to_warehouse,
			"from_warehouse": "",
			"qty": flt(self.fg_completed_qty) - flt(self.process_loss_qty),
			"item_name": item.item_name,
			"description": item.description,
			"stock_uom": item.stock_uom,
			"expense_account": expense_account,
			"cost_center": item.get("buying_cost_center"),
			"is_finished_item": 1,
			"sample_quantity": item.get("sample_quantity"),
		}

		if self.purpose == "Disassemble":
			args.update(
				{
					"from_warehouse": self.from_warehouse,
					"to_warehouse": "",
					"qty": flt(self.fg_completed_qty),
				}
			)

		if (
			self.work_order
			and self.pro_doc.has_batch_no
			and not self.pro_doc.has_serial_no
			and cint(
				frappe.db.get_single_value(
					"Manufacturing Settings", "make_serial_no_batch_from_work_order", cache=True
				)
			)
		):
			self.set_batchwise_finished_goods(args, item)
		else:
			self.add_finished_goods(args, item)

	def set_batchwise_finished_goods(self, args, item, existing_row=None):
		batches = get_empty_batches_based_work_order(self.work_order, self.pro_doc.production_item)

		if not batches:
			if not existing_row:
				self.add_finished_goods(args, item)
		else:
			self.add_batchwise_finished_good(batches, args, item, existing_row=existing_row)

	def add_batchwise_finished_good(self, batches, args, item, existing_row=None):
		qty = flt(self.fg_completed_qty)
		row = frappe._dict({"batches_to_be_consume": defaultdict(float)})

		self.update_batches_to_be_consume(batches, row, qty)

		if not row.batches_to_be_consume:
			return

		_id = create_serial_and_batch_bundle(
			self,
			row,
			frappe._dict(
				{
					"item_code": self.pro_doc.production_item,
					"warehouse": args.get("to_warehouse"),
				}
			),
		)
		if existing_row:
			existing_row.serial_and_batch_bundle = _id
			existing_row.use_serial_batch_fields = 0
		else:
			args["serial_and_batch_bundle"] = _id
			args["use_serial_batch_fields"] = 0
			self.add_finished_goods(args, item)

	def add_finished_goods(self, args, item):
		self.add_to_stock_entry_detail({item.name: args}, bom_no=self.bom_no)

	def get_bom_raw_materials(self, qty, split_alternative_items=True):
		from erpnext.manufacturing.doctype.bom.bom import get_bom_items_as_dict

		# item dict = { item_code: {qty, description, stock_uom} }
		item_dict = get_bom_items_as_dict(
			self.bom_no,
			self.company,
			qty=qty,
			fetch_exploded=self.use_multi_level_bom,
			fetch_qty_in_stock_uom=False,
		)

		for item in item_dict.values():
			# if source warehouse presents in BOM set from_warehouse as bom source_warehouse
			if item["allow_alternative_item"]:
				item["allow_alternative_item"] = frappe.db.get_value(
					"Work Order", self.work_order, "allow_alternative_item"
				)

			skip_transfer, from_wip_warehouse = (
				frappe.get_value("Work Order", self.work_order, ["skip_transfer", "from_wip_warehouse"])
				if self.work_order
				else [None, None]
			)

			item.from_warehouse = (
				frappe.get_value(
					"Work Order Item",
					{"parent": self.work_order, "item_code": item.item_code},
					"source_warehouse",
				)
				if skip_transfer and not from_wip_warehouse
				else self.from_warehouse or item.source_warehouse or item.default_warehouse
			)

		if self.work_order and split_alternative_items:
			self.split_alternative_items(item_dict)

		return item_dict

	def split_alternative_items(self, item_dict):
		"""Split each raw material across the item and the alternatives transferred against it."""
		alternative_items = get_alternative_items_for_work_order(
			self.work_order,
			[item.item_code for item in item_dict.values()],
			exclude_stock_entry=None if self.is_new() else self.name,
		)
		if not alternative_items:
			return

		items = list(item_dict.items())
		item_dict.clear()
		for key, item in items:
			original_item = item.get("item_code") or key
			materials = alternative_items.get(original_item)
			split = split_qty_by_alternative_items(item.qty, materials) if materials else []
			if not split:
				item_dict[key] = item
				continue

			conversion_factor = flt(item.get("conversion_factor")) or 1
			for material, qty in split:
				if not material.original_item:
					item_dict[key] = frappe._dict(item, qty=qty)
					continue

				item_dict[(material.item_code, *(key if isinstance(key, tuple) else (key,)))] = frappe._dict(
					item,
					item_code=material.item_code,
					item_name=material.item_name,
					description=material.description,
					stock_uom=material.stock_uom,
					uom=material.stock_uom,
					conversion_factor=1,
					qty=flt(qty * conversion_factor, frappe.get_precision("Stock Entry Detail", "qty")),
					original_item=original_item,
					allow_alternative_item=1,
				)

	def get_secondary_items(self, qty):
		from erpnext.manufacturing.doctype.bom.bom import get_bom_items_as_dict

		if (
			frappe.db.get_single_value(
				"Manufacturing Settings", "set_op_cost_and_secondary_items_from_sub_assemblies"
			)
			and self.work_order
			and frappe.get_cached_value("Work Order", self.work_order, "use_multi_level_bom")
		):
			item_dict = get_secondary_items_from_sub_assemblies(self.bom_no, self.company, qty)
		else:
			# item dict = { item_code: {qty, description, stock_uom} }
			item_dict = (
				get_bom_items_as_dict(
					self.bom_no, self.company, qty=qty, fetch_exploded=0, fetch_secondary_items=1
				)
				or {}
			)

		for item in item_dict.values():
			item.from_warehouse = ""

	def update_quality_inspection(self):
		if self.inspection_required:
			reference_type = reference_name = ""
			if self.docstatus == 1:
				reference_name = self.name
				reference_type = "Stock Entry"

			for d in self.items:
				if d.quality_inspection:
					frappe.db.set_value(
						"Quality Inspection",
						d.quality_inspection,
						{"reference_type": reference_type, "reference_name": reference_name},
					)

	def update_subcontracting_order_status(self):
		if self.subcontracting_order and self.purpose in ["Send to Subcontractor", "Material Transfer"]:
			from erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order import (
				update_subcontracting_order_status,
			)

			update_subcontracting_order_status(self.subcontracting_order)

	def update_pick_list_status(self):
		from erpnext.stock.doctype.pick_list.pick_list import update_pick_list_status

		if self.pick_list:
			self.update_qty()

		update_pick_list_status(self.pick_list)

	def set_missing_values(self):
		"Updates rate and availability of all the items of mapped doc."
		self.set_transfer_qty()
		self.set_actual_qty()
		self.calculate_rate_and_amount()


@frappe.whitelist()
def make_stock_in_entry(source_name: str, target_doc: str | Document | None = None):
	qty_precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")

	def get_remaining_transfer_qty(source_doc):
		remaining_qty = flt(source_doc.transfer_qty) - flt(source_doc.transferred_qty)
		return flt(remaining_qty, qty_precision)

	def set_missing_values(source, target):
		target.stock_entry_type = "Material Transfer"
		target.set_missing_values()

		if not frappe.get_single_value("Stock Settings", "use_serial_batch_fields"):
			target.make_serial_and_batch_bundle_for_transfer()

	def update_item(source_doc, target_doc, source_parent):
		target_doc.t_warehouse = ""

		if source_doc.material_request_item and source_doc.material_request:
			add_to_transit = frappe.db.get_value("Stock Entry", source_name, "add_to_transit")
			if add_to_transit:
				warehouse = frappe.get_value(
					"Material Request Item", source_doc.material_request_item, "warehouse"
				)
				target_doc.t_warehouse = warehouse

		target_doc.s_warehouse = source_doc.t_warehouse
		target_doc.qty = get_remaining_transfer_qty(source_doc) / flt(source_doc.conversion_factor)

	doclist = get_mapped_doc(
		"Stock Entry",
		source_name,
		{
			"Stock Entry": {
				"doctype": "Stock Entry",
				"field_map": {"name": "outgoing_stock_entry"},
				"validation": {"docstatus": ["=", 1]},
			},
			"Stock Entry Detail": {
				"doctype": "Stock Entry Detail",
				"field_map": {
					"name": "ste_detail",
					"parent": "against_stock_entry",
					"serial_no": "serial_no",
					"batch_no": "batch_no",
				},
				"postprocess": update_item,
				"condition": lambda doc: get_remaining_transfer_qty(doc) > 0,
			},
		},
		target_doc,
		set_missing_values,
	)

		StockEntry = frappe.qb.DocType("Stock Entry")
		StockEntryDetail = frappe.qb.DocType("Stock Entry Detail")
		query = (
			frappe.qb.from_(StockEntry)
			.inner_join(StockEntryDetail)
			.on(StockEntryDetail.parent == StockEntry.name)
			.select(
				StockEntryDetail.item_code,
				StockEntryDetail.secondary_item_type,
				StockEntryDetail.valuation_type,
				StockEntryDetail.qty,
				StockEntryDetail.bom_secondary_item,
			)
			.where(
				(StockEntry.work_order == self.work_order)
				& (
					(StockEntryDetail.secondary_item_type.isnotnull())
					| (Coalesce(StockEntryDetail.valuation_type, "") != "")
				)
				& (StockEntry.docstatus == 1)
				& (StockEntry.purpose.isin(["Repack", "Manufacture"]))
			)
		)
		if self.job_card:
			query = query.where(StockEntry.job_card == self.job_card)

		for row in query.run(as_dict=1):
			used_secondary_items[get_secondary_item_key(row)] += row.qty

		return used_secondary_items

	def get_unconsumed_raw_materials(self):
		wo = frappe.get_doc("Work Order", self.work_order)
		wo_items = frappe.get_all(
			"Work Order Item",
			filters={"parent": self.work_order},
			fields=["item_code", "source_warehouse", "required_qty", "consumed_qty", "transferred_qty"],
		)

		work_order_qty = wo.material_transferred_for_manufacturing or wo.qty
		alternative_items = get_alternative_items_for_work_order(
			self.work_order,
			[item.item_code for item in wo_items],
			exclude_stock_entry=None if self.is_new() else self.name,
		)
		for item in wo_items:
			item_account_details = get_item_defaults(item.item_code, self.company)
			# Take into account consumption if there are any.

			wo_item_qty = item.transferred_qty or item.required_qty

			wo_qty_unconsumed = flt(wo_item_qty) - flt(item.consumed_qty)
			wo_qty_to_produce = flt(work_order_qty) - flt(wo.produced_qty)
			bom_qty_per_unit = item.required_qty / wo.qty  # per-unit BOM qty

			req_qty_each = (wo_qty_unconsumed) / (wo_qty_to_produce or 1)
			req_qty_each = min(req_qty_each, bom_qty_per_unit)

			qty = req_qty_each * flt(self.fg_completed_qty)

			if qty > 0:
				item_row = {
					"from_warehouse": wo.wip_warehouse or item.source_warehouse,
					"to_warehouse": "",
					"qty": qty,
					"item_name": item.item_name,
					"description": item.description,
					"stock_uom": item_account_details.stock_uom,
					"expense_account": item_account_details.get("expense_account"),
					"cost_center": item_account_details.get("buying_cost_center"),
				}

				materials = alternative_items.get(item.item_code)
				split = split_qty_by_alternative_items(qty, materials) if materials else []
				if not split:
					self.add_to_stock_entry_detail({item.item_code: item_row})
					continue

				for material, material_qty in split:
					if not material.original_item:
						self.add_to_stock_entry_detail({item.item_code: {**item_row, "qty": material_qty}})
						continue

					self.add_to_stock_entry_detail(
						{
							(material.item_code, item.item_code): {
								**item_row,
								"item_code": material.item_code,
								"item_name": material.item_name,
								"description": material.description,
								"stock_uom": material.stock_uom,
								"uom": material.stock_uom,
								"qty": material_qty,
								"original_item": item.item_code,
								"allow_alternative_item": 1,
								"expense_account": None,
								"cost_center": None,
							}
						}
					)

	def add_transfered_raw_materials_in_items(self) -> None:
		available_materials = get_available_materials(self.work_order)
		wo_data = frappe.db.get_value(
			"Work Order",
			self.work_order,
			["qty", "produced_qty", "material_transferred_for_manufacturing as trans_qty"],
			as_dict=1,
		)

		precision = frappe.get_precision("Stock Entry Detail", "qty")
		for _key, row in available_materials.items():
			remaining_qty_to_produce = flt(wo_data.trans_qty) - flt(wo_data.produced_qty)
			if remaining_qty_to_produce <= 0 and not self.is_return:
				continue

			qty = flt(row.qty)
			if not self.is_return:
				qty = (flt(row.qty) * flt(self.fg_completed_qty)) / remaining_qty_to_produce

			item = row.item_details
			if cint(frappe.get_cached_value("UOM", item.stock_uom, "must_be_whole_number")):
				qty = frappe.utils.ceil(qty)

			if row.batch_details:
				row.batches_to_be_consume = defaultdict(float)
				batches = self.get_batches_to_consume(row, qty)
				self.update_batches_to_be_consume(batches, row, qty)

			elif row.serial_nos:
				serial_nos = row.serial_nos[0 : cint(qty)]
				row.serial_nos = serial_nos

			if flt(qty, precision) != 0.0:
				self.update_item_in_stock_entry_detail(row, item, qty)

	def get_batches_to_consume(self, row, qty):
		"""Batch qty not reserved by other vouchers when it covers the qty, else the transferred batches."""
		if not frappe.get_single_value("Stock Settings", "enable_stock_reservation"):
			return row.batch_details

		unreserved_qty = self.get_unreserved_batch_qty(row)
		batches = {
			batch_no: min(batch_qty, unreserved_qty[batch_no])
			for batch_no, batch_qty in row.batch_details.items()
			if batch_qty > 0 and batch_no in unreserved_qty
		}
		precision = frappe.get_precision("Stock Entry Detail", "qty")
		if flt(sum(batches.values()), precision) >= flt(qty, precision):
			return batches

		return row.batch_details

	def get_unreserved_batch_qty(self, row):
		from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import get_auto_batch_nos

		batches = get_auto_batch_nos(
			frappe._dict(
				item_code=row.item_details.item_code,
				warehouse=row.item_details.warehouse,
				batch_no=list(row.batch_details),
				posting_date=self.posting_date,
				posting_time=self.posting_time,
				ignore_voucher_nos=self.work_order_reservations,
			)
		)
		return {batch.batch_no: batch.qty for batch in batches}

	@cached_property
	def work_order_reservations(self):
		return frappe.get_all(
			"Stock Reservation Entry",
			filters={"voucher_type": "Work Order", "voucher_no": self.work_order, "docstatus": 1},
			pluck="name",
		)

	def update_batches_to_be_consume(self, batches, row, qty):
		qty_to_be_consumed = qty
		batches = sorted(batches.items(), key=lambda x: x[0])

		for batch_no, batch_qty in batches:
			if qty_to_be_consumed <= 0 or batch_qty <= 0:
				continue

			if batch_qty > qty_to_be_consumed:
				batch_qty = qty_to_be_consumed

			row.batches_to_be_consume[batch_no] += batch_qty

			if batch_no and row.serial_nos:
				serial_nos = self.get_serial_nos_based_on_transferred_batch(batch_no, row.serial_nos)
				serial_nos = serial_nos[0 : cint(batch_qty)]

				# remove consumed serial nos from list
				for sn in serial_nos:
					row.serial_nos.remove(sn)

			if "batch_details" in row:
				row.batch_details[batch_no] -= batch_qty

			qty_to_be_consumed -= batch_qty

	def update_item_in_stock_entry_detail(self, row, item, qty) -> None:
		if not qty:
			return

		use_serial_batch_fields = frappe.get_single_value("Stock Settings", "use_serial_batch_fields")

		ste_item_details = {
			"from_warehouse": item.warehouse,
			"to_warehouse": "",
			"qty": qty,
			"item_name": item.item_name,
			"serial_and_batch_bundle": create_serial_and_batch_bundle(self, row, item, "Outward")
			if not use_serial_batch_fields
			else "",
			"description": item.description,
			"stock_uom": item.stock_uom,
			"expense_account": item.expense_account,
			"cost_center": item.buying_cost_center,
			"original_item": item.original_item,
			"serial_no": "\n".join(row.serial_nos)
			if row.serial_nos and not row.batches_to_be_consume
			else "",
			"use_serial_batch_fields": use_serial_batch_fields,
		}

		if self.is_return:
			ste_item_details["to_warehouse"] = item.s_warehouse

		if use_serial_batch_fields and not row.serial_no and row.batches_to_be_consume:
			for batch_no, batch_qty in row.batches_to_be_consume.items():
				ste_item_details.update(
					{
						"batch_no": batch_no,
						"qty": batch_qty,
					}
				)

				if row.serial_nos:
					serial_nos = row.serial_nos[0 : cint(batch_qty)]
					ste_item_details["serial_no"] = "\n".join(serial_nos)

					row.serial_nos = [sn for sn in row.serial_nos if sn not in serial_nos]

				self.add_to_stock_entry_detail({item.item_code: ste_item_details})
		else:
			self.add_to_stock_entry_detail({item.item_code: ste_item_details})

	@staticmethod
	def get_serial_nos_based_on_transferred_batch(batch_no, serial_nos) -> list:
		serial_nos = frappe.get_all(
			"Serial No",
			filters={"batch_no": batch_no, "name": ("in", serial_nos), "warehouse": ("is", "not set")},
			order_by="creation",
		)

		return [d.name for d in serial_nos]

	def get_pending_raw_materials(self, backflush_based_on=None):
		"""
		issue (item quantity) that is pending to issue or desire to transfer,
		whichever is less
		"""
		item_dict = self.get_pro_order_required_items(backflush_based_on)

		max_qty = flt(self.pro_doc.qty)

		allow_overproduction = False
		overproduction_percentage = flt(
			frappe.db.get_single_value("Manufacturing Settings", "overproduction_percentage_for_work_order")
		)

		transfer_extra_materials_percentage = flt(
			frappe.db.get_single_value("Manufacturing Settings", "transfer_extra_materials_percentage")
		)

		to_transfer_qty = flt(self.pro_doc.material_transferred_for_manufacturing) + flt(
			self.fg_completed_qty
		)
		transfer_limit_qty = max_qty + ((max_qty * overproduction_percentage) / 100)
		if transfer_extra_materials_percentage:
			transfer_limit_qty = max_qty + ((max_qty * transfer_extra_materials_percentage) / 100)

		if transfer_limit_qty >= to_transfer_qty:
			allow_overproduction = True

		for item, item_details in item_dict.items():
			pending_to_issue = flt(item_details.required_qty) - flt(item_details.transferred_qty)
			desire_to_transfer = flt(self.fg_completed_qty) * flt(item_details.required_qty) / max_qty

			if (
				desire_to_transfer <= pending_to_issue
				or (desire_to_transfer > 0 and backflush_based_on == "Material Transferred for Manufacture")
				or allow_overproduction
			):
				# "No need for transfer but qty still pending to transfer" case can occur
				# when transferring multiple RM in different Stock Entries
				item_dict[item]["qty"] = desire_to_transfer if (desire_to_transfer > 0) else pending_to_issue
			elif pending_to_issue > 0:
				item_dict[item]["qty"] = pending_to_issue
			else:
				item_dict[item]["qty"] = 0

		# delete items with 0 qty
		list_of_items = list(item_dict.keys())
		for item in list_of_items:
			if not item_dict[item]["qty"]:
				del item_dict[item]

		# show some message
		if not len(item_dict):
			frappe.msgprint(_("""All items have already been transferred for this Work Order."""))

		return item_dict

	def get_pro_order_required_items(self, backflush_based_on=None):
		"""
		Gets Work Order Required Items only if Stock Entry purpose is **Material Transferred for Manufacture**.
		"""
		item_dict, job_card_items = frappe._dict(), []
		work_order = frappe.get_doc("Work Order", self.work_order)

		consider_job_card = work_order.transfer_material_against == "Job Card" and self.get("job_card")
		if consider_job_card:
			job_card_items = self.get_job_card_item_codes(self.get("job_card"))

		if not frappe.db.get_value("Warehouse", work_order.wip_warehouse, "is_group"):
			wip_warehouse = work_order.wip_warehouse
		else:
			wip_warehouse = None

		transfer_extra_materials_percentage = flt(
			frappe.db.get_single_value("Manufacturing Settings", "transfer_extra_materials_percentage")
		)

		for d in work_order.get("required_items"):
			if consider_job_card and (d.item_code not in job_card_items):
				continue

			additional_qty = 0.0
			if transfer_extra_materials_percentage:
				additional_qty = transfer_extra_materials_percentage * flt(d.required_qty) / 100

			transfer_pending = flt(d.required_qty) > flt(d.transferred_qty)
			if additional_qty:
				transfer_pending = (flt(d.required_qty) + additional_qty) > flt(d.transferred_qty)

			can_transfer = transfer_pending or (backflush_based_on == "Material Transferred for Manufacture")

			if not can_transfer:
				continue

			if d.include_item_in_manufacturing:
				item_row = d.as_dict()
				item_row["idx"] = len(item_dict) + 1

				if consider_job_card:
					job_card_item = frappe.db.get_value(
						"Job Card Item", {"item_code": d.item_code, "parent": self.get("job_card")}
					)
					item_row["job_card_item"] = job_card_item or None

				if d.source_warehouse and not frappe.db.get_value(
					"Warehouse", d.source_warehouse, "is_group"
				):
					item_row["from_warehouse"] = d.source_warehouse

				item_row["to_warehouse"] = wip_warehouse
				item_row["allow_alternative_item"] = cint(
					work_order.allow_alternative_item
					and frappe.get_cached_value("Item", d.item_code, "allow_alternative_item")
				)

				item_dict.setdefault(d.item_code, item_row)

		return item_dict

	def get_job_card_item_codes(self, job_card=None):
		if not job_card:
			return []

		job_card_items = frappe.get_all(
			"Job Card Item", filters={"parent": job_card}, fields=["item_code"], distinct=True
		)
		return [d.item_code for d in job_card_items]

	def add_to_stock_entry_detail(self, item_dict, bom_no=None):
		precision = frappe.get_precision("Stock Entry Detail", "qty")
		for d in item_dict:
			item_row = item_dict[d]

			child_qty = flt(item_row["qty"], precision)
			if (
				not self.is_return
				and child_qty <= 0
				and not item_row.get("secondary_item_type")
				and not item_row.get("valuation_type")
			):
				if self.purpose not in ["Receive from Customer", "Send to Subcontractor"]:
					continue

			se_child = self.append("items")
			stock_uom = item_row.get("stock_uom") or frappe.db.get_value("Item", d, "stock_uom")
			se_child.s_warehouse = item_row.get("from_warehouse")
			se_child.t_warehouse = item_row.get("to_warehouse")
			se_child.item_code = item_row.get("item_code") or cstr(d)
			se_child.uom = item_row["uom"] if item_row.get("uom") else stock_uom
			se_child.stock_uom = stock_uom
			se_child.qty = child_qty if child_qty > 0 else 0
			se_child.allow_alternative_item = item_row.get("allow_alternative_item", 0)
			se_child.subcontracted_item = item_row.get("main_item_code")
			se_child.cost_center = item_row.get("cost_center") or get_default_cost_center(
				item_row, company=self.company
			)
			se_child.is_finished_item = item_row.get("is_finished_item", 0)
			se_child.po_detail = item_row.get("po_detail")
			se_child.sco_rm_detail = item_row.get("sco_rm_detail")
			se_child.scio_detail = item_row.get("scio_detail")
			se_child.sample_quantity = item_row.get("sample_quantity", 0)
			se_child.secondary_item_type = item_row.get("secondary_item_type")
			se_child.valuation_type = item_row.get("valuation_type")
			if item_row.get("valuation_type") == "Manual":
				se_child.set_basic_rate_manually = 1
				se_child.basic_rate = flt(item_row.get("manual_rate"))
			se_child.bom_secondary_item = item_row.get("name") or item_row.get("bom_secondary_item")

			for field in [
				self.subcontract_data.rm_detail_field,
				"original_item",
				"expense_account",
				"description",
				"item_name",
				"serial_and_batch_bundle",
				"allow_zero_valuation_rate",
				"use_serial_batch_fields",
				"batch_no",
				"serial_no",
			]:
				if item_row.get(field):
					se_child.set(field, item_row.get(field))

			if se_child.s_warehouse is None:
				se_child.s_warehouse = self.from_warehouse
			if se_child.t_warehouse is None:
				se_child.t_warehouse = self.to_warehouse

			# in stock uom
			se_child.conversion_factor = flt(item_row.get("conversion_factor")) or 1
			se_child.transfer_qty = flt(
				item_row["qty"] * se_child.conversion_factor, se_child.precision("qty")
			)

			se_child.bom_no = bom_no  # to be assigned for finished item
			se_child.job_card_item = item_row.get("job_card_item") if self.get("job_card") else None

	def validate_with_material_request(self):
		for item in self.get("items"):
			material_request = item.material_request or None
			material_request_item = item.material_request_item or None
			if self.purpose == "Material Transfer" and self.outgoing_stock_entry:
				parent_se = frappe.get_value(
					"Stock Entry Detail",
					item.ste_detail,
					["material_request", "material_request_item"],
					as_dict=True,
				)
				if parent_se:
					material_request = parent_se.material_request
					material_request_item = parent_se.material_request_item

			if material_request:
				mreq_item = frappe.db.get_value(
					"Material Request Item",
					{"name": material_request_item, "parent": material_request},
					["item_code", "warehouse", "idx"],
					as_dict=True,
				)
				if mreq_item.item_code != item.item_code:
					frappe.throw(
						_("Item for row {0} does not match Material Request").format(item.idx),
						frappe.MappingMismatchError,
					)
				elif self.purpose == "Material Transfer" and self.add_to_transit:
					continue

	def validate_batch(self):
		if self.purpose in [
			"Material Transfer for Manufacture",
			"Manufacture",
			"Repack",
			"Send to Subcontractor",
		]:
			for item in self.get("items"):
				if item.batch_no:
					disabled = frappe.db.get_value("Batch", item.batch_no, "disabled")
					if disabled == 0:
						expiry_date = frappe.db.get_value("Batch", item.batch_no, "expiry_date")
						if expiry_date:
							if getdate(self.posting_date) > getdate(expiry_date):
								frappe.throw(
									_("Batch {0} of Item {1} has expired.").format(
										item.batch_no, item.item_code
									)
								)
					else:
						frappe.throw(
							_("Batch {0} of Item {1} is disabled.").format(item.batch_no, item.item_code)
						)

	def update_subcontract_order_supplied_items(self):
		if self.get(self.subcontract_data.order_field) and (
			self.purpose in ["Send to Subcontractor", "Material Transfer"] or self.is_return
		):
			# Get Subcontract Order Supplied Items Details
			order_supplied_items = frappe.db.get_all(
				self.subcontract_data.order_supplied_items_field,
				filters={"parent": self.get(self.subcontract_data.order_field)},
				fields=["name", "rm_item_code", "reserve_warehouse"],
			)

			# Get Items Supplied in Stock Entries against Subcontract Order
			supplied_items = get_supplied_items(
				self.get(self.subcontract_data.order_field),
				self.subcontract_data.rm_detail_field,
				self.subcontract_data.order_field,
			)

			for row in order_supplied_items:
				key, item = row.name, {}
				if not supplied_items.get(key):
					# no stock transferred against Subcontract Order Supplied Items row
					item = {"supplied_qty": 0, "returned_qty": 0, "total_supplied_qty": 0}
				else:
					item = supplied_items.get(key)

				frappe.db.set_value(self.subcontract_data.order_supplied_items_field, row.name, item)

			# RM Item-Reserve Warehouse Dict
			item_wh = {x.get("rm_item_code"): x.get("reserve_warehouse") for x in order_supplied_items}

			for d in self.get("items"):
				# Update reserved sub contracted quantity in bin based on Supplied Item Details and
				item_code = d.get("original_item") or d.get("item_code")
				reserve_warehouse = item_wh.get(item_code)
				if not (reserve_warehouse and item_code):
					continue
				stock_bin = get_bin(item_code, reserve_warehouse)
				stock_bin.update_reserved_qty_for_sub_contracting()

	def update_transferred_qty(self):
		if self.purpose == "Material Transfer" and self.outgoing_stock_entry:
			stock_entries = {}
			stock_entries_child_list = []
			for d in self.items:
				if not (d.against_stock_entry and d.ste_detail):
					continue

				stock_entries_child_list.append(d.ste_detail)
				transferred_qty = frappe.get_all(
					"Stock Entry Detail",
					fields=[{"SUM": "transfer_qty", "as": "qty"}],
					filters={
						"against_stock_entry": d.against_stock_entry,
						"ste_detail": d.ste_detail,
						"docstatus": 1,
					},
				)

				if d.docstatus == 1:
					transfer_qty = frappe.get_value("Stock Entry Detail", d.ste_detail, "transfer_qty")

					if transferred_qty and transferred_qty[0]:
						if transferred_qty[0].qty > transfer_qty:
							frappe.throw(
								_(
									"Row {0}: Transferred quantity cannot be greater than the requested quantity."
								).format(d.idx)
							)

				stock_entries[(d.against_stock_entry, d.ste_detail)] = (
					transferred_qty[0].qty if transferred_qty and transferred_qty[0] else 0.0
				) or 0.0

			if not stock_entries:
				return None

			cond = ""
			for data, transferred_qty in stock_entries.items():
				cond += """ WHEN (parent = {} and name = {}) THEN {}
					""".format(
					frappe.db.escape(data[0]),
					frappe.db.escape(data[1]),
					transferred_qty,
				)

			if stock_entries_child_list:
				frappe.db.sql(
					""" UPDATE `tabStock Entry Detail`
					SET
						transferred_qty = CASE {cond} END
					WHERE
						name in ({ste_details}) """.format(
						cond=cond, ste_details=",".join(["%s"] * len(stock_entries_child_list))
					),
					tuple(stock_entries_child_list),
				)

			args = {
				"source_dt": "Stock Entry Detail",
				"target_field": "transferred_qty",
				"target_ref_field": "transfer_qty",
				"target_dt": "Stock Entry Detail",
				"join_field": "ste_detail",
				"target_parent_dt": "Stock Entry",
				"target_parent_field": "per_transferred",
				"source_field": "transfer_qty",
				"percent_join_field": "against_stock_entry",
			}

			self._update_percent_field_in_targets(args, update_modified=True)

	def update_quality_inspection(self):
		if self.inspection_required:
			reference_type = reference_name = ""
			if self.docstatus == 1:
				reference_name = self.name
				reference_type = "Stock Entry"

			for d in self.items:
				if d.quality_inspection:
					frappe.db.set_value(
						"Quality Inspection",
						d.quality_inspection,
						{"reference_type": reference_type, "reference_name": reference_name},
					)

	def set_material_request_transfer_status(self, status):
		material_requests = []
		if self.outgoing_stock_entry:
			parent_se = frappe.get_value("Stock Entry", self.outgoing_stock_entry, "add_to_transit")

		for item in self.items:
			material_request = item.get("material_request")
			if self.purpose == "Material Transfer" and material_request not in material_requests:
				if self.outgoing_stock_entry and parent_se:
					material_request = frappe.get_value(
						"Stock Entry Detail", item.ste_detail, "material_request"
					)

			if material_request and material_request not in material_requests:
				material_requests.append(material_request)
				request_status = status
				if request_status == "Completed":
					qty = get_transferred_qty(material_request)
					if qty.get("transfer_qty") > qty.get("transferred_qty"):
						request_status = "In Transit"

				frappe.db.set_value("Material Request", material_request, "transfer_status", request_status)

	def set_serial_no_batch_for_finished_good(self):
		if not (
			(self.pro_doc.has_serial_no or self.pro_doc.has_batch_no)
			and frappe.db.get_single_value("Manufacturing Settings", "make_serial_no_batch_from_work_order")
		):
			return

		for d in self.items:
			if (
				d.is_finished_item
				and d.item_code == self.pro_doc.production_item
				and not d.serial_and_batch_bundle
			):
				serial_nos = self.get_available_serial_nos()
				if serial_nos:
					row = frappe._dict({"serial_nos": serial_nos[0 : cint(d.qty)]})

					id = create_serial_and_batch_bundle(
						self,
						row,
						frappe._dict(
							{
								"item_code": d.item_code,
								"warehouse": d.t_warehouse,
							}
						),
					)

					d.serial_and_batch_bundle = id
					d.use_serial_batch_fields = 0

	def get_available_serial_nos(self) -> list[str]:
		serial_nos = []
		data = frappe.get_all(
			"Serial No",
			filters={
				"item_code": self.pro_doc.production_item,
				"warehouse": ("is", "not set"),
				"status": "Inactive",
				"work_order": self.pro_doc.name,
			},
			fields=["name"],
			order_by="creation asc",
		)

		for row in data:
			serial_nos.append(row.name)

		return serial_nos

	def update_subcontracting_order_status(self):
		if self.subcontracting_order and self.purpose in ["Send to Subcontractor", "Material Transfer"]:
			from erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order import (
				set_subcontracting_order_status,
			)

			# Trusted submit/cancel flow — a Stock operation must not require Subcontracting Order
			# write permission, so use the no-check internal helper (not the whitelisted boundary).
			set_subcontracting_order_status(self.subcontracting_order)

	def update_pick_list_status(self):
		from erpnext.stock.doctype.pick_list.pick_list import update_pick_list_status

		if self.pick_list:
			self.update_qty()

		update_pick_list_status(self.pick_list)

	def set_missing_values(self):
		"Updates rate and availability of all the items of mapped doc."
		self.set_transfer_qty()
		self.set_actual_qty()
		self.calculate_rate_and_amount()


@frappe.whitelist()
def move_sample_to_retention_warehouse(company, items):
	from erpnext.stock.serial_batch_bundle import (
		SerialBatchCreation,
		get_batch_nos,
	)

	if isinstance(items, str):
		items = json.loads(items)

	retention_warehouse = get_sample_retention_warehouse(company)
	stock_entry = frappe.new_doc("Stock Entry")
	stock_entry.company = company
	stock_entry.purpose = "Material Transfer"
	stock_entry.set_stock_entry_type()
	for item in items:
		if item.get("sample_quantity") and item.get("serial_and_batch_bundle"):
			warehouse = item.get("t_warehouse") or item.get("warehouse")
			total_qty = 0
			cls_obj = SerialBatchCreation(
				{
					"type_of_transaction": "Outward",
					"serial_and_batch_bundle": item.get("serial_and_batch_bundle"),
					"item_code": item.get("item_code"),
					"warehouse": warehouse,
					"do_not_save": True,
				}
			)
			sabb = cls_obj.duplicate_package()
			batches = get_batch_nos(item.get("serial_and_batch_bundle"))
			sabe_list = []
			for batch_no in batches.keys():
				sample_quantity = validate_sample_quantity(
					item.get("item_code"),
					item.get("sample_quantity"),
					item.get("transfer_qty") or item.get("qty"),
					company,
					batch_no,
				)

				sabe = next(item for item in sabb.entries if item.batch_no == batch_no)
				if sample_quantity:
					if sabb.has_serial_no:
						new_sabe = [
							entry
							for entry in sabb.entries
							if entry.batch_no == batch_no
							and frappe.db.exists(
								"Serial No", {"name": entry.serial_no, "warehouse": warehouse}
							)
						][: int(sample_quantity)]
						sabe_list.extend(new_sabe)
						total_qty += len(new_sabe)
					else:
						total_qty += sample_quantity
						sabe.qty = sample_quantity
				else:
					sabb.entries.remove(sabe)

			if total_qty:
				if sabe_list:
					sabb.entries = sabe_list
				sabb.save()

				stock_entry.append(
					"items",
					{
						"item_code": item.get("item_code"),
						"s_warehouse": warehouse,
						"t_warehouse": retention_warehouse,
						"qty": total_qty,
						"basic_rate": item.get("valuation_rate"),
						"uom": item.get("uom"),
						"stock_uom": item.get("stock_uom"),
						"conversion_factor": item.get("conversion_factor") or 1.0,
						"serial_and_batch_bundle": sabb.name,
					},
				)
	if stock_entry.get("items"):
		return stock_entry.as_dict()


@frappe.whitelist()
def make_stock_in_entry(source_name, target_doc=None):
	qty_precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")

	def get_remaining_transfer_qty(source_doc):
		remaining_qty = flt(source_doc.transfer_qty) - flt(source_doc.transferred_qty)
		return flt(remaining_qty, qty_precision)

	def set_missing_values(source, target):
		target.stock_entry_type = "Material Transfer"
		target.set_missing_values()

		if not frappe.get_single_value("Stock Settings", "use_serial_batch_fields"):
			target.make_serial_and_batch_bundle_for_transfer()

	def update_item(source_doc, target_doc, source_parent):
		target_doc.t_warehouse = ""

		if source_doc.material_request_item and source_doc.material_request:
			add_to_transit = frappe.db.get_value("Stock Entry", source_name, "add_to_transit")
			if add_to_transit:
				warehouse = frappe.get_value(
					"Material Request Item", source_doc.material_request_item, "warehouse"
				)
				target_doc.t_warehouse = warehouse

		target_doc.s_warehouse = source_doc.t_warehouse
		target_doc.qty = get_remaining_transfer_qty(source_doc) / flt(source_doc.conversion_factor)

	doclist = get_mapped_doc(
		"Stock Entry",
		source_name,
		{
			"Stock Entry": {
				"doctype": "Stock Entry",
				"field_map": {"name": "outgoing_stock_entry"},
				"validation": {"docstatus": ["=", 1]},
			},
			"Stock Entry Detail": {
				"doctype": "Stock Entry Detail",
				"field_map": {
					"name": "ste_detail",
					"parent": "against_stock_entry",
					"serial_no": "serial_no",
					"batch_no": "batch_no",
				},
				"postprocess": update_item,
				"condition": lambda doc: get_remaining_transfer_qty(doc) > 0,
			},
		},
		target_doc,
		set_missing_values,
	)

	return doclist


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_pending_work_orders(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
) -> list:
	work_order = frappe.qb.DocType("Work Order")
	query = frappe.qb.get_query(
		"Work Order",
		fields=["name", "production_item"],
		filters={
			"docstatus": 1,
			"company": filters.get("company"),
			"name": ("like", f"%{txt}%"),
		},
		order_by="name",
		limit=cint(page_len),
		offset=cint(start),
		ignore_permissions=False,
	)
	return query.where(work_order.qty > work_order.produced_qty).run()


@frappe.whitelist()
def get_work_order_details(work_order: str, company: str):
	work_order = frappe.get_doc("Work Order", work_order)
	work_order.check_permission("read")
	pending_qty_to_produce = flt(work_order.qty) - flt(work_order.produced_qty)

	return {
		"from_bom": 1,
		"bom_no": work_order.bom_no,
		"use_multi_level_bom": work_order.use_multi_level_bom,
		"wip_warehouse": work_order.wip_warehouse,
		"fg_warehouse": work_order.fg_warehouse,
		"fg_completed_qty": pending_qty_to_produce,
	}


def get_consumed_operating_cost(wo_name, bom_no, operation_id):
	table = frappe.qb.DocType("Stock Entry")
	child_table = frappe.qb.DocType("Landed Cost Taxes and Charges")
	query = (
		frappe.qb.from_(child_table)
		.join(table)
		.on(child_table.parent == table.name)
		.select(
			Sum(child_table.amount).as_("consumed_cost"),
			Sum(child_table.qty).as_("consumed_qty"),
			child_table.operating_component,
		)
		.where(
			(table.docstatus == 1)
			& (table.work_order == wo_name)
			& (table.purpose == "Manufacture")
			& (table.bom_no == bom_no)
			& (child_table.has_operating_cost == 1)
			& (child_table.operation_id == operation_id)
		)
		.groupby(child_table.operation_id, child_table.operating_component)
	)
	return query.run(as_dict=True)


def get_remaining_operating_cost(work_order=None, bom_no=None):
	remaining_operating_cost = 0
	if work_order:
		if (
			bom_no
			and frappe.db.get_single_value(
				"Manufacturing Settings", "set_op_cost_and_secondary_items_from_sub_assemblies"
			)
			and frappe.get_cached_value("Work Order", work_order.name, "use_multi_level_bom")
		):
			return get_op_cost_from_sub_assemblies(bom_no)

		if not bom_no:
			bom_no = work_order.bom_no

		for d in work_order.get("operations"):
			consumed_op_cost = get_consumed_operating_cost(work_order.name, bom_no, d.name) or []
			cost = 0
			for row in consumed_op_cost:
				cost += flt(row.consumed_cost)

			if flt(d.completed_qty):
				remaining_operating_cost += flt(d.actual_operating_cost - cost)
			elif work_order.qty:
				remaining_operating_cost += flt(d.planned_operating_cost) / flt(work_order.qty)

	# Get operating cost from BOM if not found in work_order.
	if not remaining_operating_cost and bom_no:
		bom = frappe.db.get_value("BOM", bom_no, ["operating_cost", "quantity"], as_dict=1)
		if bom.quantity:
			remaining_operating_cost = flt(bom.operating_cost) / flt(bom.quantity)

	return remaining_operating_cost


def get_used_alternative_items(
	subcontract_order=None, subcontract_order_field="subcontracting_order", work_order=None
):
	cond = ""

	if subcontract_order:
		cond = f"and ste.purpose = 'Send to Subcontractor' and ste.{subcontract_order_field} = '{subcontract_order}'"
	elif work_order:
		cond = f"and ste.purpose = 'Material Transfer for Manufacture' and ste.work_order = '{work_order}'"

	if not cond:
		return {}

	used_alternative_items = {}
	data = frappe.db.sql(
		f""" select sted.original_item, sted.uom, sted.conversion_factor,
			sted.item_code, sted.item_name, sted.conversion_factor,sted.stock_uom, sted.description
		from
			`tabStock Entry` ste, `tabStock Entry Detail` sted
		where
			sted.parent = ste.name and ste.docstatus = 1 and sted.original_item !=  sted.item_code
			{cond} """,
		as_dict=1,
	)

	for d in data:
		used_alternative_items[d.original_item] = d

	return used_alternative_items


def get_bom_stock_qty_by_item(raw_materials):
	stock_qty_by_item = {}
	for key, details in raw_materials.items():
		item_code = key[0] if isinstance(key, tuple) else key
		stock_qty = flt(details.get("qty")) * (flt(details.get("conversion_factor")) or 1)
		stock_qty_by_item[item_code] = stock_qty_by_item.get(item_code, 0.0) + stock_qty

	return stock_qty_by_item


def get_alternative_items_for_work_order(work_order, item_codes, exclude_stock_entry=None):
	"""Items transferred against each work order item, for the items that had an alternative transferred.

	Returns {original_item: [details]} where each detail carries the qty still available in WIP
	(transferred - returned - consumed) and the qty transferred, both in stock UOM.
	"""
	item_codes = set(item_codes or [])
	if not work_order or not item_codes:
		return {}

	ste = frappe.qb.DocType("Stock Entry")
	sted = frappe.qb.DocType("Stock Entry Detail")
	transfers = (
		frappe.qb.from_(sted)
		.inner_join(ste)
		.on(sted.parent == ste.name)
		.select(
			sted.item_code,
			sted.original_item,
			Max(sted.item_name).as_("item_name"),
			Max(sted.description).as_("description"),
			Max(sted.stock_uom).as_("stock_uom"),
			Sum(sted.transfer_qty).as_("transferred_qty"),
		)
		.where(
			(ste.work_order == work_order)
			& (ste.purpose == "Material Transfer for Manufacture")
			& (ste.is_return == 0)
			& (ste.docstatus == 1)
			& (sted.t_warehouse.isnotnull())
			& (sted.item_code.isin(list(item_codes)) | sted.original_item.isin(list(item_codes)))
		)
		.groupby(sted.item_code, sted.original_item)
	).run(as_dict=1)

	alternative_items = {}
	for row in transfers:
		original_item = row.original_item or row.item_code
		if original_item not in item_codes:
			continue

		alternative_items.setdefault(original_item, []).append(
			frappe._dict(
				item_code=row.item_code,
				item_name=row.item_name,
				description=row.description,
				stock_uom=row.stock_uom,
				original_item=original_item if original_item != row.item_code else None,
				transferred_qty=flt(row.transferred_qty),
				available_qty=flt(row.transferred_qty),
			)
		)

	# keep only the items for which an alternative was actually transferred
	alternative_items = {
		original_item: materials
		for original_item, materials in alternative_items.items()
		if any(d.original_item for d in materials)
	}
	if not alternative_items:
		return {}

	materials = {
		(d.item_code, original_item): d for original_item, rows in alternative_items.items() for d in rows
	}
	query = (
		frappe.qb.from_(sted)
		.inner_join(ste)
		.on(sted.parent == ste.name)
		.select(sted.item_code, sted.original_item, Sum(sted.transfer_qty).as_("qty"))
		.where(
			(ste.work_order == work_order)
			& (ste.docstatus == 1)
			& (sted.s_warehouse.isnotnull())
			& (
				ste.purpose.isin(["Manufacture", "Material Consumption for Manufacture"])
				| ((ste.purpose == "Material Transfer for Manufacture") & (ste.is_return == 1))
			)
			& sted.item_code.isin(list({key[0] for key in materials}))
		)
		.groupby(sted.item_code, sted.original_item)
	)
	if exclude_stock_entry:
		query = query.where(ste.name != exclude_stock_entry)

	for row in query.run(as_dict=1):
		if material := materials.get((row.item_code, row.original_item or row.item_code)):
			material.available_qty -= flt(row.qty)

	return alternative_items


def split_qty_by_alternative_items(qty, materials):
	"""Split the qty of an item across the item and its alternatives in the ratio they were transferred,
	so each line consumes what actually sits in the WIP warehouse. Returns [(material, qty)]."""
	available = [max(flt(d.available_qty), 0.0) for d in materials]
	if not sum(available):
		# everything transferred is already used up (overproduction), keep the transferred ratio
		available = [max(flt(d.transferred_qty), 0.0) for d in materials]

	total = sum(available)
	if not total:
		return []

	precision = frappe.get_precision("Stock Entry Detail", "qty")
	pending_qty = flt(qty)
	last_idx = max(idx for idx, material_qty in enumerate(available) if material_qty)
	split = []
	for idx, material in enumerate(materials):
		if not available[idx]:
			continue

		material_qty = (
			pending_qty
			if idx == last_idx
			else min(flt(flt(qty) * available[idx] / total, precision), pending_qty)
		)
		pending_qty -= material_qty
		if flt(material_qty, precision) > 0:
			split.append((material, flt(material_qty, precision)))

	return split


def get_valuation_rate_for_finished_good_entry(work_order):
	work_order_qty = flt(
		frappe.get_cached_value("Work Order", work_order, "material_transferred_for_manufacturing")
	)

	field = "(SUM(total_outgoing_value) / %s) as valuation_rate" % (work_order_qty)

	stock_data = frappe.get_all(
		"Stock Entry",
		fields=field,
		filters={
			"docstatus": 1,
			"purpose": "Material Transfer for Manufacture",
			"work_order": work_order,
		},
	)

	if stock_data:
		return stock_data[0].valuation_rate


@frappe.whitelist()
def get_uom_details(item_code: str, uom: str, qty: float | None):
	"""Returns dict `{"conversion_factor": [value], "transfer_qty": qty * [value]}`
	:param args: dict with `item_code`, `uom` and `qty`"""
	conversion_factor = get_conversion_factor(item_code, uom).get("conversion_factor")

	if not conversion_factor:
		frappe.msgprint(_("UOM conversion factor required for UOM: {0} in Item: {1}").format(uom, item_code))
		ret = {"uom": ""}
	else:
		ret = {
			"conversion_factor": flt(conversion_factor),
			"transfer_qty": flt(qty) * flt(conversion_factor),
		}
	return ret


@frappe.whitelist()
def get_warehouse_details(args: str | dict):
	if isinstance(args, str):
		args = json.loads(args)

	args = frappe._dict(args)

	ret = {}
	if args.warehouse and args.item_code:
		args.update(
			{
				"posting_date": args.posting_date,
				"posting_time": args.posting_time,
			}
		)
		ret = {
			"actual_qty": get_previous_sle(args).get("qty_after_transaction") or 0,
			"basic_rate": get_incoming_rate(args),
		}
	return ret
