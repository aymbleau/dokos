# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import json
import math
from collections import defaultdict

import frappe
from frappe import _
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.permissions import get_allowed_docs_for_doctype
from frappe.query_builder import Case, DocType
from frappe.query_builder.functions import Coalesce, IfNull, Max, NullIf, Sum
from frappe.utils import (
	cint,
	cstr,
	escape_html,
	flt,
	format_datetime,
	format_time,
	formatdate,
	get_link_to_form,
	nowdate,
)

import erpnext
from erpnext.accounts.general_ledger import process_gl_map
from erpnext.accounts.utils import get_account_currency
from erpnext.buying.utils import check_on_hold_or_closed_status
from erpnext.controllers.taxes_and_totals import init_landed_taxes_and_totals
from erpnext.manufacturing.doctype.bom.bom import (
	add_additional_cost,
	get_bom_items_as_dict,
	get_op_cost_from_sub_assemblies,
	get_secondary_items_from_sub_assemblies,
	validate_bom_no,
)
from erpnext.manufacturing.doctype.production_plan.work_order_quantities import (
	ProductionPlanWorkOrderQuantities,
)
from erpnext.manufacturing.doctype.work_order.work_order import get_allowed_transfer_qty
from erpnext.setup.doctype.brand.brand import get_brand_defaults
from erpnext.setup.doctype.item_group.item_group import get_item_group_defaults
from erpnext.stock.get_item_details import (
	ItemDetailsCtx,
	_get_bin_details,
	get_barcode_data,
	get_conversion_factor,
	get_default_cost_center,
)
from erpnext.stock.serial_batch_bundle import (
	SerialBatchCreation,
	get_batches_from_bundle,
	get_empty_batches_based_work_order,
	get_serial_batch_list_from_item,
	get_serial_or_batch_items,
)
from erpnext.stock.stock_ledger import (
	get_previous_sle,
	get_valuation_rate,
	make_sl_entries,
	run_pending_dimension_checks,
)
from erpnext.stock.utils import (
	_get_incoming_rate,
	check_company,
	get_bin,
	get_combine_datetime,
	get_valuation_method,
	validate_warehouse_company,
)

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


@frappe.request_cache
def get_sub_assembly_secondary_qty(bom_no, company) -> dict:
	"""Qty of each sub-assembly secondary row per finished good of the BOM."""
	qty = defaultdict(float)
	for d in get_secondary_items_from_sub_assemblies(bom_no, company, 1).values():
		qty[d.name] += flt(d.qty)

	return qty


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


	return qty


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

	book_expenses_added_to_stock = True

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
			item.update(_get_bin_details(item.item_code, item.s_warehouse or item.t_warehouse))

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

	def set_default_cost_center(self):
		for row in self.items:
			if not row.cost_center:
				row.cost_center = get_default_cost_center(
					row,
					row,
					get_item_group_defaults(row.item_code, self.company),
					get_brand_defaults(row.item_code, self.company),
					self.company,
				)

	def validate(self):
		self.validate_reference_companies()
		self.validate_row_reference_parents()
		if self.purpose_cls:
			self.purpose_cls(self).validate()

		self.validate_warehouses_company()
		self.validate_duplicate_serial_and_batch_bundle("items")
		self.validate_posting_time()
		self.validate_posting_datetime_with_outgoing_entry()
		if self.purpose == "Disassemble":
			self.validate_posting_datetime_with_source_entry()
		self.validate_purpose()
		self.validate_item()
		self.validate_customer_provided_item()
		self.set_transfer_qty()
		# @dokos: the purpose handler's validate() runs before validate_item() resets a stock UOM
		# row's conversion factor, so the BOM component check (upstream #68974) runs here instead.
		if self.purpose in ("Manufacture", "Material Transfer for Manufacture") and self.purpose_cls:
			self.purpose_cls(self).validate_component_and_quantities()
		self.validate_warehouse_of_sabb()
		self.validate_work_order()
		self.validate_qty_against_transferred_qty()
		self.validate_work_order_status_for_return()
		self.validate_job_card_for_semi_finished_goods()
		self.validate_returned_qty_within_work_order()
		self.validate_returned_fg_qty_within_job_card()
		self.validate_returned_qty_within_subcontracting_order()
		self.validate_alternative_items()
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

			if self.purpose == "Manufacture":
				self.validate_outputs_of_manufacture()

		# Disassembly rows are fully derived from the source manufacture entry / work order;
		# verify the posted stock quantities have not been tampered with (raw-material minting).
		# Must run after set_transfer_qty() so row.transfer_qty reflects qty * conversion_factor.
		if self.purpose == "Disassemble" and self.purpose_cls:
			self.purpose_cls(self).validate_disassembly_quantities()

		# A Return of Components is counted in stock UOM, so it also runs after set_transfer_qty().
		if self.purpose == "Material Transfer":
			MaterialTransferStockEntry(self).validate_returned_qty_within_subcontracting_order()

		self.validate_batch()
		self.validate_against_pick_list()
		self.validate_inspection()
		self.validate_fg_completed_qty()
		self.validate_uom_is_integer("uom", "qty")
		self.validate_uom_is_integer("stock_uom", "transfer_qty")
		self.validate_finished_good_qty_against_fg_completed_qty()
		self.validate_job_card_pending_production()
		self.validate_difference_account()
		self.validate_job_card_item()
		self.set_purpose_for_stock_entry()
		self.clean_serial_nos()
		self.remove_fg_completed_qty()
		if self.docstatus == 0:
			# @dokos: a draft takes its reserved serial nos / batch on each save (#69094); the bundles of
			# a submitted entry are made in before_submit by StockEntrySABB
			StockEntrySABB(self).get_serial_batch_fields_for_subcontracting_inward()
		self.validate_serialized_batch()
		self.calculate_rate_and_amount()
		self.validate_putaway_capacity()
		self.validate_closed_subcontracting_order()
		super().validate_subcontracting_inward()

	def remove_fg_completed_qty(self):
		if not self.from_bom and not self.work_order and self.fg_completed_qty:
			self.fg_completed_qty = 0.0

	def validate_reference_companies(self):
		for doctype, names in self.get_referenced_documents().items():
			if other_company_document := frappe.get_all(
				doctype,
				filters={"name": ("in", list(names)), "company": ("!=", self.company)},
				pluck="name",
				limit=1,
			):
				frappe.throw(
					_("{0} {1} does not belong to Company {2}").format(
						_(doctype), other_company_document[0], self.company
					)
				)

	def validate_row_reference_parents(self):
		for row_field, child_doctype, parent_field in (
			("pick_list_item", "Pick List Item", "pick_list"),
			("job_card_item", "Job Card Item", "job_card"),
		):
			names = {row.get(row_field) for row in self.items if row.get(row_field)}
			parent = self.get(parent_field) or ""
			if names and (
				other_parent_row := frappe.get_all(
					child_doctype,
					filters={"name": ("in", list(names)), "parent": ("!=", parent)},
					pluck="name",
					limit=1,
				)
			):
				frappe.throw(
					_("{0} {1} does not belong to {2} {3}").format(
						_(child_doctype),
						other_parent_row[0],
						_(self.meta.get_label(parent_field)),
						parent,
					)
				)

	def get_referenced_documents(self):
		references = defaultdict(set)
		for fieldname in (
			"work_order",
			"job_card",
			"pick_list",
			"purchase_order",
			"subcontracting_order",
			"subcontracting_inward_order",
			"outgoing_stock_entry",
			"source_stock_entry",
		):
			if name := self.get(fieldname):
				references[self.meta.get_options(fieldname)].add(name)

		for row in self.get("items"):
			if row.material_request:
				references["Material Request"].add(row.material_request)
			if row.against_stock_entry:
				references["Stock Entry"].add(row.against_stock_entry)

		return references

	def validate_finished_good_serial_batch_for_work_order(self):
		if not (
			self.work_order
			and self.pro_doc
			and self.pro_doc.get("track_semi_finished_goods") != 1
			and cint(
				frappe.db.get_single_value(
					"Manufacturing Settings", "make_serial_no_batch_from_work_order", cache=True
				)
			)
			and (self.pro_doc.has_serial_no or self.pro_doc.has_batch_no)
		):
			return

		for row in self.items:
			if not row.is_finished_item:
				continue

			if self.check_invalid_serial_batch_nos_for_finished_good_item(row):
				had_selection = row.serial_no or row.batch_no or row.serial_and_batch_bundle
				self.reset_serial_batch_on_fg_row(row)
				if had_selection:
					frappe.msgprint(
						_(
							"Row {0}: Serial/Batch has been reset to values linked with Work Order {1}"
							" because the previously selected serial/batch does not belong to this Work Order."
						).format(row.idx, frappe.bold(self.work_order))
					)

	def check_invalid_serial_batch_nos_for_finished_good_item(self, row) -> bool:
		from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos
		from erpnext.stock.serial_batch_bundle import get_batches_from_bundle, get_serial_nos_from_bundle

		if self.pro_doc.has_serial_no:
			serial_nos = get_serial_nos(row.serial_no) if row.serial_no else []
			if not serial_nos and row.serial_and_batch_bundle:
				serial_nos = get_serial_nos_from_bundle(row.serial_and_batch_bundle)
			if serial_nos:
				valid_serial_nos = frappe.get_all(
					"Serial No",
					filters={"name": ("in", serial_nos), "work_order": self.work_order},
					pluck="name",
				)
				return bool(set(serial_nos) - set(valid_serial_nos))
			else:
				return True

		if self.pro_doc.has_batch_no:
			batch_nos = [row.batch_no] if row.batch_no else []
			if not batch_nos and row.serial_and_batch_bundle:
				batch_nos = list(get_batches_from_bundle(row.serial_and_batch_bundle).keys())
			if batch_nos:
				valid_batch_nos = frappe.get_all(
					"Batch",
					filters={"name": ("in", batch_nos), "reference_name": self.work_order},
					pluck="name",
				)
				return bool(set(batch_nos) - set(valid_batch_nos))
			else:
				return True

	def reset_serial_batch_on_fg_row(self, row):
		# Runs before validate_item sets the conversion factor.
		conversion_factor = flt(row.conversion_factor) or (
			get_conversion_factor(row.item_code, row.uom)["conversion_factor"] if row.uom else 1
		)
		stock_qty = flt(flt(row.qty) * conversion_factor, row.precision("transfer_qty"))
		item_details = frappe._dict(
			{
				"item_code": row.item_code,
				"t_warehouse": row.t_warehouse,
				"qty": stock_qty,
			}
		)

		row.serial_no = None
		row.batch_no = None
		row.serial_and_batch_bundle = None

		if self.pro_doc.has_serial_no:
			self.set_serial_no_batch_for_finished_good()
		elif self.pro_doc.has_batch_no:
			self.set_batchwise_finished_goods(item_details, None, existing_row=row)

	def validate_repack_entry(self):
		if self.purpose != "Repack":
			return

		fg_items = {row.item_code: row for row in self.items if row.is_finished_item}

		if len(fg_items) > 1 and not all(row.set_basic_rate_manually for row in fg_items.values()):
			frappe.throw(
				_(
					"When there are multiple finished goods ({0}) in a Repack stock entry, the basic rate for all finished goods must be set manually. To set rate manually, enable the checkbox 'Set Basic Rate Manually' in the respective finished good row."
				).format(", ".join(fg_items)),
				title=_("Set Basic Rate Manually"),
			)

	def validate_raw_materials_exists(self):
		if self.purpose not in ["Manufacture", "Repack", "Disassemble"]:
			return

		if frappe.db.get_single_value("Manufacturing Settings", "material_consumption"):
			return

		raw_materials = []
		for row in self.items:
			if row.s_warehouse:
				raw_materials.append(row.item_code)

		if not raw_materials:
			frappe.throw(
				_(
					"At least one raw material item must be present in the stock entry for the type {0}"
				).format(bold(self.purpose)),
				title=_("Raw Materials Missing"),
			)

	def set_serial_batch_for_disassembly(self):
		if self.purpose != "Disassemble":
			return

		if self.get("source_stock_entry"):
			self._set_serial_batch_for_disassembly_from_stock_entry()
		else:
			self._set_serial_batch_for_disassembly_from_available_materials()

	def _set_serial_batch_for_disassembly_from_stock_entry(self):
		from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import (
			get_voucher_wise_serial_batch_from_bundle,
		)

		bundle_data = get_voucher_wise_serial_batch_from_bundle(voucher_no=[self.source_stock_entry])
		source_rows_by_name = {r.name: r for r in self.get_items_from_manufacture_stock_entry()}
		used = self.get_serial_batches_used_by_earlier_disassemblies()

		for row in self.items:
			if not row.ste_detail:
				continue

			source_row = source_rows_by_name.get(row.ste_detail)
			if not source_row:
				continue

			source_warehouse = source_row.s_warehouse or source_row.t_warehouse
			key = (source_row.item_code, source_warehouse, self.source_stock_entry)
			source_bundle = bundle_data.get(key, {})
			used_batch_qty = used.batch_qty[source_warehouse]

			batches = defaultdict(float)
			serial_nos = []

			if source_bundle.get("batch_nos"):
				# fill the row from the source batches in order, skipping qty earlier disassemblies moved
				precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")
				qty_remaining = row.transfer_qty
				for batch_no, batch_qty in source_bundle["batch_nos"].items():
					if qty_remaining <= 0:
						break
					available_qty = flt(abs(flt(batch_qty)) - used_batch_qty[batch_no], precision)
					if available_qty <= 0:
						continue
					batches[batch_no] = min(available_qty, qty_remaining)
					qty_remaining -= batches[batch_no]
			elif source_row.batch_no:
				batches[source_row.batch_no] = row.transfer_qty

			if source_bundle.get("serial_nos"):
				serial_nos = get_serial_nos(source_bundle["serial_nos"])
			elif source_row.serial_no:
				serial_nos = get_serial_nos(source_row.serial_no)

			serial_nos = [serial_no for serial_no in serial_nos if serial_no not in used.serial_nos][
				: int(row.transfer_qty)
			]

			self._set_serial_batch_bundle_for_disassembly_row(row, serial_nos, batches)

			# rows of the same item and warehouse share the source bundle
			used.serial_nos.update(serial_nos)
			for batch_no, qty in batches.items():
				used_batch_qty[batch_no] += qty

	def get_serial_batches_used_by_earlier_disassemblies(self) -> frappe._dict:
		"""Serial nos and batch qty by source warehouse that submitted disassemblies of the source entry
		already moved."""
		SE = frappe.qb.DocType("Stock Entry")
		SED = frappe.qb.DocType("Stock Entry Detail")
		SBE = frappe.qb.DocType("Serial and Batch Entry")
		source = frappe.qb.DocType("Stock Entry Detail").as_("source")
		rows = (
			frappe.qb.from_(SED)
			.join(SE)
			.on(SED.parent == SE.name)
			.join(source)
			.on(SED.ste_detail == source.name)
			.join(SBE)
			.on(SBE.parent == SED.serial_and_batch_bundle)
			.select(
				IfNull(NullIf(source.s_warehouse, ""), source.t_warehouse).as_("warehouse"),
				SBE.serial_no,
				SBE.batch_no,
				SBE.qty,
			)
			.where(
				(SE.source_stock_entry == self.source_stock_entry)
				& (SE.purpose == "Disassemble")
				& (SE.docstatus == 1)
				& (SE.name != self.name)
			)
			.run(as_dict=True)
		)

		used = frappe._dict(serial_nos=set(), batch_qty=defaultdict(lambda: defaultdict(float)))
		for row in rows:
			if row.serial_no:
				used.serial_nos.add(row.serial_no)
			if row.batch_no:
				used.batch_qty[row.warehouse][row.batch_no] += abs(flt(row.qty))
		return used

	def _set_serial_batch_for_disassembly_from_available_materials(self):
		available_materials = get_available_materials(self.work_order, self)
		for row in self.items:
			if row.serial_no or row.batch_no or row.serial_and_batch_bundle:
				continue

			key = (row.item_code, None) if row.t_warehouse else (row.item_code, row.s_warehouse)
			materials = available_materials.get((*key, None))
			if not materials:
				continue

			batches = defaultdict(float)
			serial_nos = []
			qty = row.transfer_qty
			precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")
			for batch_no, batch_qty in materials.batch_details.items():
				if qty <= 0:
					break

				batch_qty = flt(batch_qty, precision)
				if batch_qty <= 0:
					continue

				if batch_qty <= qty:
					batches[batch_no] = batch_qty
					qty = flt(qty - batch_qty, precision)
				else:
					batches[batch_no] = qty
					qty = 0

			if materials.serial_nos:
				serial_nos = materials.serial_nos[: int(row.transfer_qty)]

			self._set_serial_batch_bundle_for_disassembly_row(row, serial_nos, batches)

	def _set_serial_batch_bundle_for_disassembly_row(self, row, serial_nos, batches):
		if not serial_nos and not batches:
			return

		warehouse = row.s_warehouse or row.t_warehouse
		bundle_doc = SerialBatchCreation(
			{
				"item_code": row.item_code,
				"warehouse": warehouse,
				"posting_datetime": get_combine_datetime(self.posting_date, self.posting_time),
				"voucher_type": self.doctype,
				"voucher_no": self.name,
				"voucher_detail_no": row.name,
				"qty": row.transfer_qty,
				"type_of_transaction": "Inward" if row.t_warehouse else "Outward",
				"company": self.company,
				"do_not_submit": True,
			}
		).make_serial_and_batch_bundle(serial_nos=serial_nos, batch_nos=batches)

		row.serial_and_batch_bundle = bundle_doc.name
		row.use_serial_batch_fields = 0

		row.db_set(
			{
				"serial_and_batch_bundle": bundle_doc.name,
				"use_serial_batch_fields": 0,
			}
		)

	def on_submit(self):
		self.make_bundle_using_old_serial_batch_fields()
		if self.purpose_cls and hasattr(self.purpose_cls, "on_submit"):
			self.purpose_cls(self).on_submit()

		self.adjust_stock_reservation_entries_for_return()
		self.update_stock_reservation_entries()
		# Release the Work Order's own reservation for items being sent to the subcontractor
		# before the negative-stock guard runs in update_stock_ledger().
		self.update_wo_reservation_for_subcontracting()
		self.update_stock_ledger()
		# finished good serial / batch nos exist only after the stock ledger is posted
		set_fg_mapping_on_submit(self)
		self.make_stock_reserve_for_wip_and_fg()
		self.reserve_stock_for_subcontracting()
		self.update_subcontracting_order_status()
		self.update_pick_list_status()

		self.make_gl_entries()

		self.repost_future_sle_and_gle()
		self.update_project_consumed_material_cost()
		self.update_quality_inspection()
		super().on_submit_subcontracting_inward()

	def before_cancel(self):
		super().before_cancel()
		self.validate_reserved_stock_not_moved_on()

	def on_cancel(self):
		self.validate_asset_repair_is_cancelled()
		if self.purpose_cls and hasattr(self.purpose_cls, "on_cancel"):
			self.purpose_cls(self).on_cancel()

		self.delink_asset_repair_sabb()
		self.validate_closed_subcontracting_order()
		self.update_subcontract_order_supplied_items()
		self.update_consumed_qty_in_order()
		self.update_subcontracting_order_status()
		self.update_pick_list_status()
		self.cancel_stock_reserve_for_wip_and_fg()

		if self.work_order and self.purpose == "Material Consumption for Manufacture":
			self.validate_work_order_status()

		self.cancel_stock_reservation_entries_for_inward()
		self.cancel_stock_reservation_entries_for_subcontracting()
		self.update_stock_ledger()

		self.ignore_linked_doctypes = (
			"GL Entry",
			"Stock Ledger Entry",
			"Repost Item Valuation",
			"Serial and Batch Bundle",
			"Quality Inspection",
		)

		self.make_gl_entries_on_cancel()
		self.repost_future_sle_and_gle()
		self.update_project_consumed_material_cost()
		self.update_quality_inspection()
		self.adjust_stock_reservation_entries_for_return()
		self.update_stock_reservation_entries()
		# Recompute (now excludes this cancelled entry) so the freed reservation is restored.
		self.update_wo_reservation_for_subcontracting()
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

	def validate_asset_repair_is_cancelled(self):
		if self.asset_repair and frappe.db.get_value("Asset Repair", self.asset_repair, "docstatus") == 1:
			frappe.throw(
				_("Cancel Asset Repair {0} instead, it cancels this Stock Entry").format(
					get_link_to_form("Asset Repair", self.asset_repair)
				)
			)

	def delink_asset_repair_sabb(self):
		if not self.asset_repair:
			return

		for row in self.items:
			row.delink_asset_repair_sabb(self.asset_repair)

	def set_transfer_qty(self):
		self.validate_qty_is_not_zero()
		for item in self.get("items"):
			item.set_transfer_qty()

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
				# Finished Good Quantity is in the stock UOM
				fg_qty[d.item_code] += flt(d.transfer_qty)

		return fg_qty

	def _check_process_loss_qty(self, fg_qty):
		precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")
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

	def validate_posting_datetime_with_outgoing_entry(self):
		"""The stock-in takes the cost of the outgoing entry, so it cannot be posted before it."""
		from erpnext.stock.utils import get_combine_datetime

		if not self.outgoing_stock_entry:
			return

		outgoing = frappe.db.get_value(
			"Stock Entry", self.outgoing_stock_entry, ["posting_date", "posting_time"], as_dict=True
		)
		outgoing_datetime = get_combine_datetime(outgoing.posting_date, outgoing.posting_time)
		posting_datetime = get_combine_datetime(self.posting_date, self.posting_time)
		if posting_datetime >= outgoing_datetime:
			return

		# @dokos: frappe.bold — this module does not import upstream's bare `bold`.
		frappe.throw(
			_(
				"Posting Date and Time {0} cannot be before {1}, when Stock Entry {2} sent this material."
			).format(
				frappe.bold(format_datetime(posting_datetime)),
				frappe.bold(format_datetime(outgoing_datetime)),
				get_link_to_form("Stock Entry", self.outgoing_stock_entry),
			),
			title=_("Invalid Posting Date and Time"),
		)

	def validate_posting_datetime_with_source_entry(self):
		"""The components take the rates of the source manufacture entry, so it cannot be posted before it."""
		from erpnext.stock.utils import get_combine_datetime

		if not self.source_stock_entry:
			return

		source = frappe.db.get_value(
			"Stock Entry", self.source_stock_entry, ["posting_date", "posting_time"], as_dict=True
		)
		source_datetime = get_combine_datetime(source.posting_date, source.posting_time)
		posting_datetime = get_combine_datetime(self.posting_date, self.posting_time)
		if posting_datetime >= source_datetime:
			return

		# @dokos: frappe.bold and a local get_combine_datetime import — this module imports neither
		# upstream's bare `bold` nor get_combine_datetime at module level.
		frappe.throw(
			_(
				"Posting Date and Time {0} cannot be before {1}, when Stock Entry {2} manufactured this finished good."
			).format(
				frappe.bold(format_datetime(posting_datetime)),
				frappe.bold(format_datetime(source_datetime)),
				get_link_to_form("Stock Entry", self.source_stock_entry),
			),
			title=_("Invalid Posting Date and Time"),
		)

	def validate_warehouses_company(self):
		warehouses = {d.s_warehouse for d in self.get("items")} | {d.t_warehouse for d in self.get("items")}
		for warehouse in warehouses - {None, ""}:
			validate_warehouse_company(warehouse, self.company)

	def set_actual_qty(self):
		self.validate_warehouses_company()
		for d in self.get("items"):
			d.set_actual_qty(self.posting_date, self.posting_time)

	@frappe.whitelist()
	def get_stock_and_rate(self):
		self.check_source_documents_permission()
		self.set_work_order_details()
		if self.bom_no:
			erpnext.require_permission("BOM", self.bom_no)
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

		zero_valuation_items = []
		# Own-cost rows first, then sub-assembly percentage rows, inner BOMs first: their value is
		# deducted from the basis the outer BOMs' rows and the finished good split.
		finished_items_last = sorted(
			self.get("items"),
			key=lambda row: (
				cint(row.is_finished_item),
				cint(not self.is_costed_out(row)),
				cint(not is_costed_out_of_finished_item(row)),
				self.count_secondary_items_under(row),
			),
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
				d.basic_rate = self.get_basic_rate_for_repacked_items(
					self.get_finished_items_qty(), outgoing_items_cost
				)
				# Repack rate comes from consumed source-warehouse rows, not consumption entries
				has_derived_rate = any(item.s_warehouse for item in self.get("items"))

			if self.bom_no:
				d.basic_rate *= self.get_finished_good_cost_allocation_per() / 100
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
				# @dokos: retain the fork's incoming-rate dispatch when splitting a BOM allocation.
				secondary_items_qty = sum(
					flt(item.transfer_qty)
					for item in self.get("items")
					if item.bom_secondary_item == d.bom_secondary_item
					and not item.s_warehouse
					and not item.set_basic_rate_manually
					and not is_costed_out_of_finished_item(item)
				)
				if self.is_sub_assembly_secondary_item(d):
					allocation_basis = self.get_sub_assembly_component_cost(d)
				else:
					allocation_basis = secondary_items_cost_basis - self.get_costed_out_items_cost()
					# the basis automatic finished goods split: manual ones take their value first, down to zero
					if self.get_finished_items_qty() and allocation_basis > 0:
						allocation_basis = max(
							allocation_basis - self.get_manually_rated_finished_items()[1], 0
						)
				d.basic_rate = (allocation_basis * (cost_allocation_per / 100)) / secondary_items_qty
				has_derived_rate = True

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

	def validate_qty_against_transferred_qty(self):
		"""Once material is transferred to the Work Order, refuse to manufacture more than it covers,
		so BOM backflush does not take other orders' stock from the shared WIP warehouse."""
		wo = self.pro_doc
		if (
			self.purpose != "Manufacture"
			or not wo
			or wo.skip_transfer
			or wo.track_semi_finished_goods
			or wo.transfer_material_against == "Job Card"
			or not flt(wo.material_transferred_for_manufacturing)
		):
			return

		allowance_percentage = flt(
			frappe.db.get_single_value("Manufacturing Settings", "overproduction_percentage_for_work_order")
		)
		# lock on submit so concurrent Manufacture entries see each other's produced qty
		is_submitting = self.docstatus == 1
		if is_submitting and wo.production_plan:
			# plan row before Work Order, the order update_work_order_qty locks them in
			ProductionPlanWorkOrderQuantities(wo.production_plan).lock_plan_row(wo)

		transferred_qty, produced_qty, process_loss_qty = frappe.db.get_value(
			"Work Order",
			wo.name,
			["material_transferred_for_manufacturing", "produced_qty", "process_loss_qty"],
			for_update=is_submitting,
		)
		precision = self.precision("fg_completed_qty")
		allowed_qty = flt(
			flt(transferred_qty)
			+ flt(wo.qty) * allowance_percentage / 100
			- flt(produced_qty)
			- flt(process_loss_qty),
			precision,
		)
		if flt(self.fg_completed_qty, precision) > allowed_qty:
			frappe.throw(
				_(
					"For Quantity ({0}) cannot be more than {1}, the qty transferred to Work Order {2} that is not yet produced."
				).format(
					flt(self.fg_completed_qty, precision),
					allowed_qty,
					get_link_to_form("Work Order", self.work_order),
				)
			)

	def validate_work_order_status_for_return(self):
		if not (self.is_return and self.pro_doc) or self.pro_doc.status in ("Completed", "Closed"):
			return

		if self.job_card and frappe.db.get_value("Job Card", self.job_card, "docstatus") == 0:
			return

		frappe.throw(
			_(
				"Components can be returned only against a draft Job Card, or after Work Order {0} is Completed or Closed"
			).format(get_link_to_form("Work Order", self.work_order)),
			title=_("Work Order Not Finished"),
		)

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
					rate = _get_incoming_rate(args, raise_error_if_no_rate)
					if rate >= 0:
						d.basic_rate = rate

		returned_qty_by_item = self.get_returned_qty_by_item()
		if self.job_card:
			self.validate_returned_qty_within(
				returned_qty_by_item, "Job Card", self.job_card, self.get_returnable_qty(self.job_card)
			)

		self.validate_returned_qty_within(
			returned_qty_by_item, "Work Order", self.work_order, self.get_returnable_qty()
		)

	def validate_returned_qty_within(self, returned_qty_by_item, doctype, name, returnable_qty):
		for item_code, returned_qty in returned_qty_by_item.items():
			if flt(returned_qty, 6) > flt(returnable_qty[item_code], 6):
				frappe.throw(
					_(
						"Item {0}: cannot return {1} to the store, {2} {3} has only {4} of it left unconsumed."
					).format(
						frappe.bold(item_code),
						flt(returned_qty),
						_(doctype),
						get_link_to_form(doctype, name),
						flt(returnable_qty[item_code]),
					),
					title=_("Excess Return"),
				)

	def validate_returned_fg_qty_within_job_card(self):
		if not (self.is_return and self.job_card and self.purpose == "Material Transfer for Manufacture"):
			return

		transferred_qty = frappe.db.get_value("Job Card", self.job_card, "transferred_qty")
		if flt(self.fg_completed_qty, 6) > flt(transferred_qty, 6):
			frappe.throw(
				_(
					"Return quantity {0} is more than the quantity {1} transferred against Job Card {2}."
				).format(
					flt(self.fg_completed_qty),
					flt(transferred_qty),
					get_link_to_form("Job Card", self.job_card),
				),
				title=_("Excess Return"),
			)

	def validate_returned_qty_within_subcontracting_order(self):
		"""A Return of Components takes back at most what the order still has at the supplier."""
		if not (self.purpose == "Material Transfer" and self.is_return and self.get("subcontracting_order")):
			return

		order = frappe.get_doc("Subcontracting Order", self.subcontracting_order)
		qty_at_supplier = order.get_raw_material_qty_at_supplier()
		returned_qty = defaultdict(float)
		for row in self.items:
			precision = row.precision("transfer_qty")
			returned_qty[row.item_code] += flt(row.transfer_qty, precision)
			allowed_qty = flt(qty_at_supplier[row.item_code], precision)
			if flt(returned_qty[row.item_code], precision) > allowed_qty:
				frappe.throw(
					_(
						"Row #{0}: Only {1} of Item {2} can be returned against Subcontracting Order {3}"
					).format(row.idx, allowed_qty, row.item_code, order.name)
				)

	def get_returnable_qty(self, job_card=None) -> dict:
		from pypika import Case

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
		query = (
			frappe.qb.from_(detail)
			.inner_join(stock_entry)
			.on(stock_entry.name == detail.parent)
			.select(
				detail.item_code,
				Sum(Case().when(transferred, detail.transfer_qty).else_(-detail.transfer_qty)),
			)
			.where((stock_entry.work_order == self.work_order) & (stock_entry.docstatus == 1))
			.where(transferred | consumed)
			.groupby(detail.item_code)
		)
		if job_card:
			query = query.where(stock_entry.job_card == job_card)

		rows = query.run()

		return defaultdict(float, {item_code: flt(qty) for item_code, qty in rows})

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
		manual_cost = self.get_manually_rated_finished_items()[1]
		cost_left = outgoing_items_cost - self.get_costed_out_items_cost() - manual_cost
		if self.flags.via_repost:
			cost_left = max(cost_left, 0)

		return flt(cost_left / finished_item_qty) if finished_item_qty else 0.0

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
		return sum(flt(d.basic_amount) for d in self.get("items") if self.is_costed_out(d))

	def is_costed_out(self, row) -> bool:
		return is_costed_out_of_finished_item(row) or self.is_sub_assembly_secondary_item(row)

	def is_sub_assembly_secondary_item(self, row) -> bool:
		"""A secondary row of a sub-assembly BOM: it takes its share of that BOM's components,
		and the finished good and the top BOM's rows split what is left."""
		return bool(
			self.bom_no
			and row.bom_secondary_item
			and frappe.get_cached_value("BOM Secondary Item", row.bom_secondary_item, "parent") != self.bom_no
		)

	def get_sub_assembly_component_cost(self, row) -> float:
		"""Consumed cost of the components of the sub-assembly BOM the secondary row comes from.
		Scaled by the finished qty, not the row's qty, which process loss and whole-number UOMs change."""
		bom_no, qty_per_bom = frappe.get_cached_value(
			"BOM Secondary Item", row.bom_secondary_item, ["parent", "stock_qty"]
		)
		if not flt(qty_per_bom):
			return 0.0

		qty_per_finished_good = get_sub_assembly_secondary_qty(self.bom_no, self.company).get(
			row.bom_secondary_item, 0
		)
		boms_made = qty_per_finished_good * flt(self.fg_completed_qty) / flt(qty_per_bom)
		consumed_rates = self.get_consumed_rates()
		components = frappe.get_all(
			"BOM Explosion Item", filters={"parent": bom_no}, fields=["item_code", "stock_qty"]
		)
		component_cost = sum(
			flt(c.stock_qty) * boms_made * consumed_rates.get(c.item_code, 0) for c in components
		)
		sub_assemblies_made = boms_made * flt(frappe.get_cached_value("BOM", bom_no, "quantity"))
		# its own-cost rows can be worth more than its posted components: it then takes nothing
		return max(component_cost - self.get_secondary_items_cost_within(bom_no, sub_assemblies_made), 0)

	def get_consumed_rates(self) -> dict:
		"""Consumed value of each component per unit consumed, or per unit the entry's BOM needs when
		that is more, keyed by the BOM item it was consumed for. A sub-assembly's share of what the BOM
		needs then takes no more than the value posted, which rounding can make less than the need."""
		rows = self.get("items")
		if self.is_rm_cost_from_consumption_entries():
			rows = frappe.get_all(
				"Stock Entry Detail",
				filters={"parent": ("in", self.get_consumption_entries())},
				fields=["item_code", "original_item", "s_warehouse", "transfer_qty", "basic_amount"],
			)

		qty, value = defaultdict(float), defaultdict(float)
		for d in rows:
			if d.s_warehouse:
				item_code = d.original_item or d.item_code
				qty[item_code] += flt(d.transfer_qty)
				value[item_code] += flt(d.basic_amount)

		required = defaultdict(float)
		for d in get_bom_items_as_dict(self.bom_no, self.company, qty=self.fg_completed_qty).values():
			required[d.item_code] += flt(d.qty)

		return {
			item_code: value[item_code] / max(qty[item_code], required[item_code])
			for item_code in qty
			if qty[item_code]
		}

	def get_secondary_items_cost_within(self, bom_no, qty) -> float:
		"""Value of the BOM's Valuation Rate and Manual secondary rows, and of what its sub-assemblies
		make of every sub-assembly secondary row for qty of its item, which its percentages exclude."""
		qty_within = get_sub_assembly_secondary_qty(bom_no, self.company)
		qty_per_finished_good = get_sub_assembly_secondary_qty(self.bom_no, self.company)
		total = 0.0
		for d in self.get("items"):
			if qty_within.get(d.bom_secondary_item):
				# the finished good may also make the row through other sub-assemblies
				total_qty = qty_per_finished_good.get(d.bom_secondary_item, 0) * flt(self.fg_completed_qty)
				if total_qty:
					total += flt(d.basic_amount) * qty_within[d.bom_secondary_item] * qty / total_qty
			elif (
				d.bom_secondary_item
				and is_costed_out_of_finished_item(d)
				and frappe.get_cached_value("BOM Secondary Item", d.bom_secondary_item, "parent") == bom_no
			):
				total += flt(d.basic_amount)

		return total

	def count_secondary_items_under(self, row) -> int:
		"""Secondary rows under the BOM a sub-assembly secondary row comes from: fewer for inner BOMs."""
		if not self.is_sub_assembly_secondary_item(row):
			return 0

		bom_no = frappe.get_cached_value("BOM Secondary Item", row.bom_secondary_item, "parent")
		return len(get_sub_assembly_secondary_qty(bom_no, self.company))

	def get_finished_good_cost_allocation_per(self) -> float:
		secondary_rows = {
			d.bom_secondary_item for d in self.get("items") if d.bom_secondary_item and flt(d.transfer_qty)
		}
		if not secondary_rows:
			return 100.0

		allocated_per = frappe.get_all(
			"BOM Secondary Item",
			filters={"name": ("in", list(secondary_rows)), "parent": self.bom_no},
			pluck="cost_allocation_per",
		)
		return flt(100 - sum(flt(per) for per in allocated_per))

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

		return flt(cost_left / finished_item_qty) if finished_item_qty else 0.0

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

	def validate_posting_datetime_with_outgoing_entry(self):
		"""The stock-in takes the cost of the outgoing entry, so it cannot be posted before it."""
		from erpnext.stock.utils import get_combine_datetime

		if not self.outgoing_stock_entry:
			return

		outgoing = frappe.db.get_value(
			"Stock Entry", self.outgoing_stock_entry, ["posting_date", "posting_time"], as_dict=True
		)
		outgoing_datetime = get_combine_datetime(outgoing.posting_date, outgoing.posting_time)
		posting_datetime = get_combine_datetime(self.posting_date, self.posting_time)
		if posting_datetime >= outgoing_datetime:
			return

		frappe.throw(
			_(
				"Posting Date and Time {0} cannot be before {1}, when Stock Entry {2} sent this material."
			).format(
				bold(format_datetime(posting_datetime)),
				bold(format_datetime(outgoing_datetime)),
				get_link_to_form("Stock Entry", self.outgoing_stock_entry),
			),
			title=_("Invalid Posting Date and Time"),
		)

	def validate_posting_datetime_with_source_entry(self):
		"""The components take the rates of the source manufacture entry, so it cannot be posted before it."""
		if not self.source_stock_entry:
			return

		source = frappe.db.get_value(
			"Stock Entry", self.source_stock_entry, ["posting_date", "posting_time"], as_dict=True
		)
		source_datetime = get_combine_datetime(source.posting_date, source.posting_time)
		posting_datetime = get_combine_datetime(self.posting_date, self.posting_time)
		if posting_datetime >= source_datetime:
			return

		frappe.throw(
			_(
				"Posting Date and Time {0} cannot be before {1}, when Stock Entry {2} manufactured this finished good."
			).format(
				bold(format_datetime(posting_datetime)),
				bold(format_datetime(source_datetime)),
				get_link_to_form("Stock Entry", self.source_stock_entry),
			),
			title=_("Invalid Posting Date and Time"),
		)

	def validate_warehouses_company(self):
		warehouses = {d.s_warehouse for d in self.get("items")} | {d.t_warehouse for d in self.get("items")}
		for warehouse in warehouses - {None, ""}:
			validate_warehouse_company(warehouse, self.company)

		self.total_additional_costs = sum(flt(t.base_amount) for t in self.get("additional_costs"))

		for d in self.get("items"):
			d.additional_cost = 0

		for d, _account, _amount, base_amount in self.get_additional_cost_split():
			d.additional_cost = flt(d.additional_cost + base_amount, d.precision("additional_cost"))

	def validate_component_and_quantities(self):
		if self.purpose not in ["Manufacture", "Material Transfer for Manufacture"] or self.is_return:
			return

		precision = incoming_items[0].precision("additional_cost")
		weights = [flt(d.get(basis)) / total_basis for d in incoming_items]

		split = []
		for account, (amount, base_amount) in self.get_additional_costs_by_account().items():
			amounts = split_by_weights(amount, weights, precision)
			base_amounts = split_by_weights(base_amount, weights, precision)
			for d, row_amount, row_base_amount in zip(incoming_items, amounts, base_amounts, strict=True):
				split.append((d, account, row_amount, row_base_amount))

		return split

	def get_additional_costs_by_account(self) -> dict:
		"""(amount, base amount) of the additional costs per expense account."""
		costs = {}
		for cost in self.get("additional_costs"):
			amount, base_amount = costs.get(cost.expense_account, (0.0, 0.0))
			costs[cost.expense_account] = (amount + flt(cost.amount), base_amount + flt(cost.base_amount))

		precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")
		for item_code, bom_qty in get_bom_stock_qty_by_item(raw_materials).items():
			matched_items = self.get_matched_items(item_code)
			if not matched_items:
				frappe.throw(
					_("According to the BOM {0}, the Item '{1}' is missing in the stock entry.").format(
						get_link_to_form("BOM", self.bom_no), frappe.bold(item_code)
					),
					title=_("Missing Item"),
				)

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

	def _validate_no_excess_transfer(self):
		if self.get_backflush_based_on() == "Material Transferred for Manufacture":
			return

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
		self.check_source_documents_permission()
		self.set_work_order_details()
		if self.bom_no:
			erpnext.require_permission("BOM", self.bom_no)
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
		bom_cost_allocation_per = self.get_finished_good_cost_allocation_per() if self.bom_no else None

		secondary_items_cost_basis = self.get_secondary_items_cost_basis(outgoing_items_cost)

		items = []
		# Set basic rate for incoming items
		# Own-cost rows first, then sub-assembly percentage rows, inner BOMs first: their value is
		# deducted from the basis the outer BOMs' rows and the finished good split.
		finished_items_last = sorted(
			self.get("items"),
			key=lambda row: (
				cint(row.is_finished_item),
				cint(not self.is_costed_out(row)),
				cint(not is_costed_out_of_finished_item(row)),
				self.count_secondary_items_under(row),
			),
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

			has_derived_rate = False

			# a zero valued finished good takes no share of the cost, even before it has a rate
			if (
				d.allow_zero_valuation_rate
				and (d.basic_rate or d.is_finished_item)
				and self.purpose != "Receive from Customer"
			):
				if d.basic_rate:
					items.append(d.item_code)
				d.basic_rate = 0.0
			elif d.is_finished_item:
				if self.purpose == "Manufacture":
					# the cost is split over every finished good row, so a split row is not given all of it
					d.basic_rate = self.get_basic_rate_for_manufactured_item(
						self.get_finished_items_qty(), outgoing_items_cost, has_consumption_basis
					)
					has_derived_rate = has_consumption_basis or self.has_manually_rated_finished_items()
				elif self.purpose == "Repack":
					d.basic_rate = self.get_basic_rate_for_repacked_items(
						self.get_finished_items_qty(), outgoing_items_cost
					)
					# Repack rate comes from consumed source-warehouse rows, not consumption entries
					has_derived_rate = any(item.s_warehouse for item in self.get("items"))

				if self.bom_no:
					d.basic_rate *= bom_cost_allocation_per / 100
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
					secondary_items_qty = sum(
						flt(item.transfer_qty)
						for item in self.items
						if item.bom_secondary_item == d.bom_secondary_item
						and not item.s_warehouse
						and not item.set_basic_rate_manually
						and not is_costed_out_of_finished_item(item)
					)
					if self.is_sub_assembly_secondary_item(d):
						allocation_basis = self.get_sub_assembly_component_cost(d)
					else:
						allocation_basis = secondary_items_cost_basis - self.get_costed_out_items_cost()
						# the basis automatic finished goods split: manual ones take their value first, down to zero
						if self.get_finished_items_qty() and allocation_basis > 0:
							allocation_basis = max(
								allocation_basis - self.get_manually_rated_finished_items()[1], 0
							)
					d.basic_rate = (allocation_basis * (cost_allocation_per / 100)) / secondary_items_qty
					has_derived_rate = True

			# A rate of zero that was derived rather than left unset is a real cost. Falling back to
			# the item's valuation here would value free inputs, or an unallocated row, as output.
			if not d.basic_rate and not d.allow_zero_valuation_rate and not has_derived_rate:
				if self.is_new():
					raise_error_if_no_rate = False

				d.basic_rate = self.get_row_valuation_rate(d, raise_error_if_no_rate)

			# do not round off basic rate to avoid precision loss
			d.basic_rate = flt(d.basic_rate)
			d.basic_amount = flt(flt(d.transfer_qty) * flt(d.basic_rate), d.precision("basic_amount"))

		if items:
			message = ""

			if len(items) > 1:
				message = _(
					"Items rate has been updated to zero as Allow Zero Valuation Rate is checked for the following items: {0}"
				).format(", ".join(frappe.bold(item) for item in items))
			else:
				message = _(
					"Item rate has been updated to zero as Allow Zero Valuation Rate is checked for item {0}"
				).format(frappe.bold(items[0]))

			frappe.msgprint(message, alert=True)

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

	def set_rate_for_outgoing_items(self, reset_outgoing_rate=True, raise_error_if_no_rate=True):
		outgoing_items_cost = 0.0
		for d in self.get("items"):
			if d.s_warehouse:
				if reset_outgoing_rate:
					args = self.get_args_for_incoming_rate(d)
					rate = _get_incoming_rate(args, raise_error_if_no_rate)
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

	def get_finished_good_cost_allocation_per(self) -> float:
		secondary_rows = {
			d.bom_secondary_item for d in self.get("items") if d.bom_secondary_item and flt(d.transfer_qty)
		}
		if not secondary_rows:
			return 100.0

		allocated_per = frappe.get_all(
			"BOM Secondary Item",
			filters={"name": ("in", list(secondary_rows)), "parent": self.bom_no},
			pluck="cost_allocation_per",
		)
		return flt(100 - sum(flt(per) for per in allocated_per))

	def get_basic_rate_for_repacked_items(self, finished_item_qty, outgoing_items_cost):
		manual_cost = self.get_manually_rated_finished_items()[1]
		cost_left = outgoing_items_cost - self.get_costed_out_items_cost() - manual_cost
		if self.flags.via_repost:
			cost_left = max(cost_left, 0)

		return flt(cost_left / finished_item_qty) if finished_item_qty else 0.0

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
		return sum(flt(d.basic_amount) for d in self.get("items") if self.is_costed_out(d))

	def is_costed_out(self, row) -> bool:
		return is_costed_out_of_finished_item(row) or self.is_sub_assembly_secondary_item(row)

	def is_sub_assembly_secondary_item(self, row) -> bool:
		"""A secondary row of a sub-assembly BOM: it takes its share of that BOM's components,
		and the finished good and the top BOM's rows split what is left."""
		return bool(
			self.bom_no
			and row.bom_secondary_item
			and frappe.get_cached_value("BOM Secondary Item", row.bom_secondary_item, "parent") != self.bom_no
		)

	def get_sub_assembly_component_cost(self, row) -> float:
		"""Consumed cost of the components of the sub-assembly BOM the secondary row comes from.
		Scaled by the finished qty, not the row's qty, which process loss and whole-number UOMs change."""
		bom_no, qty_per_bom = frappe.get_cached_value(
			"BOM Secondary Item", row.bom_secondary_item, ["parent", "stock_qty"]
		)
		if not flt(qty_per_bom):
			return 0.0

		qty_per_finished_good = get_sub_assembly_secondary_qty(self.bom_no, self.company).get(
			row.bom_secondary_item, 0
		)
		boms_made = qty_per_finished_good * flt(self.fg_completed_qty) / flt(qty_per_bom)
		consumed_rates = self.get_consumed_rates()
		components = frappe.get_all(
			"BOM Explosion Item", filters={"parent": bom_no}, fields=["item_code", "stock_qty"]
		)
		component_cost = sum(
			flt(c.stock_qty) * boms_made * consumed_rates.get(c.item_code, 0) for c in components
		)
		sub_assemblies_made = boms_made * flt(frappe.get_cached_value("BOM", bom_no, "quantity"))
		# its own-cost rows can be worth more than its posted components: it then takes nothing
		return max(component_cost - self.get_secondary_items_cost_within(bom_no, sub_assemblies_made), 0)

	def get_consumed_rates(self) -> dict:
		"""Consumed value of each component per unit consumed, or per unit the entry's BOM needs when
		that is more, keyed by the BOM item it was consumed for. A sub-assembly's share of what the BOM
		needs then takes no more than the value posted, which rounding can make less than the need."""
		rows = self.get("items")
		if self.is_rm_cost_from_consumption_entries():
			rows = frappe.get_all(
				"Stock Entry Detail",
				filters={"parent": ("in", self.get_consumption_entries())},
				fields=["item_code", "original_item", "s_warehouse", "transfer_qty", "basic_amount"],
			)

		qty, value = defaultdict(float), defaultdict(float)
		for d in rows:
			if d.s_warehouse:
				item_code = d.original_item or d.item_code
				qty[item_code] += flt(d.transfer_qty)
				value[item_code] += flt(d.basic_amount)

		required = defaultdict(float)
		for d in get_bom_items_as_dict(self.bom_no, self.company, qty=self.fg_completed_qty).values():
			required[d.item_code] += flt(d.qty)

		return {
			item_code: value[item_code] / max(qty[item_code], required[item_code])
			for item_code in qty
			if qty[item_code]
		}

	def get_secondary_items_cost_within(self, bom_no, qty) -> float:
		"""Value of the BOM's Valuation Rate and Manual secondary rows, and of what its sub-assemblies
		make of every sub-assembly secondary row for qty of its item, which its percentages exclude."""
		qty_within = get_sub_assembly_secondary_qty(bom_no, self.company)
		qty_per_finished_good = get_sub_assembly_secondary_qty(self.bom_no, self.company)
		total = 0.0
		for d in self.get("items"):
			if qty_within.get(d.bom_secondary_item):
				# the finished good may also make the row through other sub-assemblies
				total_qty = qty_per_finished_good.get(d.bom_secondary_item, 0) * flt(self.fg_completed_qty)
				if total_qty:
					total += flt(d.basic_amount) * qty_within[d.bom_secondary_item] * qty / total_qty
			elif (
				d.bom_secondary_item
				and is_costed_out_of_finished_item(d)
				and frappe.get_cached_value("BOM Secondary Item", d.bom_secondary_item, "parent") == bom_no
			):
				total += flt(d.basic_amount)

		return total

	def count_secondary_items_under(self, row) -> int:
		"""Secondary rows under the BOM a sub-assembly secondary row comes from: fewer for inner BOMs."""
		if not self.is_sub_assembly_secondary_item(row):
			return 0

		bom_no = frappe.get_cached_value("BOM Secondary Item", row.bom_secondary_item, "parent")
		return len(get_sub_assembly_secondary_qty(bom_no, self.company))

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

		return flt(cost_left / finished_item_qty) if finished_item_qty else 0.0

	def distribute_additional_costs(self):
		# If no incoming items, set additional costs blank
		if not any(d.item_code for d in self.items if d.t_warehouse):
			self.additional_costs = []

		self.total_additional_costs = sum(flt(t.base_amount) for t in self.get("additional_costs"))

		for d in self.get("items"):
			d.additional_cost = 0

		for d, _account, _amount, base_amount in self.get_additional_cost_split():
			d.additional_cost = flt(d.additional_cost + base_amount, d.precision("additional_cost"))

	def get_additional_cost_split(self) -> list[tuple]:
		"""(row, expense account, amount, base amount) for each expense account's share of each
		incoming row. Shares are rounded so the rows and the accounts carry exactly the cost."""
		incoming_items, basis, total_basis = self.get_additional_cost_allocation()
		if not total_basis:
			return []

		precision = incoming_items[0].precision("additional_cost")
		weights = [flt(d.get(basis)) / total_basis for d in incoming_items]

		split = []
		for account, (amount, base_amount) in self.get_additional_costs_by_account().items():
			amounts = split_by_weights(amount, weights, precision)
			base_amounts = split_by_weights(base_amount, weights, precision)
			for d, row_amount, row_base_amount in zip(incoming_items, amounts, base_amounts, strict=True):
				split.append((d, account, row_amount, row_base_amount))

		return split

	def get_additional_costs_by_account(self) -> dict:
		"""(amount, base amount) of the additional costs per expense account."""
		costs = {}
		for cost in self.get("additional_costs"):
			amount, base_amount = costs.get(cost.expense_account, (0.0, 0.0))
			costs[cost.expense_account] = (amount + flt(cost.amount), base_amount + flt(cost.base_amount))

		return costs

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

	def make_serial_and_batch_bundle_for_outward(self):
		serial_or_batch_items = get_serial_or_batch_items(self.items)
		if not serial_or_batch_items:
			return

		serial_nos, batch_nos = self.set_serial_batch_fields_for_subcontracting_inward()

		if self.docstatus == 0:
			return

		already_picked_serial_nos = []
		already_picked_batches = frappe._dict()

		for row in self.items:
			if row.use_serial_batch_fields:
				continue

			if not row.s_warehouse:
				continue

			if row.item_code not in serial_or_batch_items:
				continue

			bundle_doc = None
			if is_bundle_resized(row):
				bundle_doc = SerialBatchCreation(
					{
						"item_code": row.item_code,
						"warehouse": row.s_warehouse,
						"serial_and_batch_bundle": row.serial_and_batch_bundle,
						"type_of_transaction": "Outward",
						"ignore_serial_nos": already_picked_serial_nos,
						"already_picked_batches": already_picked_batches,
						"qty": row.transfer_qty * -1,
					}
				).update_serial_and_batch_entries(
					serial_nos=serial_nos.get(row.name), batch_nos=batch_nos.get(row.name)
				)
			elif not row.serial_and_batch_bundle and frappe.get_single_value(
				"Stock Settings", "auto_create_serial_and_batch_bundle_for_outward"
			):
				bundle_doc = SerialBatchCreation(
					{
						"item_code": row.item_code,
						"warehouse": row.s_warehouse,
						"posting_datetime": get_combine_datetime(self.posting_date, self.posting_time),
						"voucher_type": self.doctype,
						"voucher_detail_no": row.name,
						"qty": row.transfer_qty * -1,
						"ignore_serial_nos": already_picked_serial_nos,
						"already_picked_batches": already_picked_batches,
						"type_of_transaction": "Outward",
						"company": self.company,
						"do_not_submit": True,
					}
				).make_serial_and_batch_bundle(
					serial_nos=serial_nos.get(row.name), batch_nos=batch_nos.get(row.name)
				)

			if not bundle_doc:
				continue

			for entry in bundle_doc.entries:
				if entry.serial_no:
					already_picked_serial_nos.append(entry.serial_no)
				if entry.batch_no:
					key = (entry.batch_no, bundle_doc.warehouse)
					picked = already_picked_batches.setdefault(
						key, frappe._dict(batch_no=entry.batch_no, warehouse=bundle_doc.warehouse, qty=0)
					)
					picked.qty += entry.qty

			row.serial_and_batch_bundle = bundle_doc.name

	def set_serial_batch_fields_for_subcontracting_inward(self):
		serial_nos, batch_nos = frappe._dict(), frappe._dict()
		if self.purpose not in [
			"Return Raw Material to Customer",
			"Subcontracting Delivery",
			"Subcontracting Return",
		]:
			return serial_nos, batch_nos

		reserved = self.get_reserved_entries_by_scio_detail()
		self.take_bundled_entries(reserved)
		# a resized bundle is picked again, so its row takes from reserved like a row without one
		rows = [
			(row, get_entered_serial_nos_and_batch(row))
			for row in self.items
			if not row.serial_and_batch_bundle or is_bundle_resized(row)
		]
		# rows with serial nos entered take first, then rows with a batch, so other rows do not take those
		for row, entered in sorted(rows, key=lambda pair: (not pair[1][0], not pair[1][1])):
			serial_nos_list, batch_nos_list = take_reserved_entries(
				reserved[row.scio_detail], row.transfer_qty, *entered
			)
			short_qty = flt(
				row.transfer_qty - (sum(batch_nos_list.values()) or len(serial_nos_list)),
				frappe.get_precision("Serial and Batch Entry", "qty"),
			)
			if any(entered) and short_qty > 0 and is_entered_taken(entered, serial_nos_list, batch_nos_list):
				# an earlier draft save filled these for a smaller qty, so top them up from the reserved entries
				more_serial_nos, more_batches = take_reserved_entries(reserved[row.scio_detail], short_qty)
				serial_nos_list += more_serial_nos
				for batch_no, qty in more_batches.items():
					batch_nos_list[batch_no] = batch_nos_list.get(batch_no, 0) + qty
				row.serial_no = row.batch_no = None

			if len(batch_nos_list) > 1:
				row.use_serial_batch_fields = 0

			if row.use_serial_batch_fields:
				if serial_nos_list and not row.serial_no:
					row.serial_no = "\n".join(serial_nos_list)
				if batch_nos_list and not row.batch_no:
					row.batch_no = next(iter(batch_nos_list.keys()))

			serial_nos[row.name], batch_nos[row.name] = serial_nos_list, batch_nos_list

		return serial_nos, batch_nos

	def get_reserved_entries_by_scio_detail(self):
		"""Reserved serial and batch entries of the inward order rows, with the qty each can still give."""
		reserved = defaultdict(list)
		scio_details = list({row.scio_detail for row in self.items if row.scio_detail})
		if not scio_details:
			return reserved

		table = frappe.qb.DocType("Stock Reservation Entry")
		child_table = frappe.qb.DocType("Serial and Batch Entry")
		only_pending = self.purpose != "Subcontracting Return"
		available = child_table.qty - child_table.delivered_qty if only_pending else child_table.delivered_qty
		query = (
			frappe.qb.from_(table)
			.join(child_table)
			.on(table.name == child_table.parent)
			.select(
				table.voucher_detail_no,
				child_table.serial_no,
				child_table.batch_no,
				available.as_("available"),
			)
			.where((table.docstatus == 1) & table.voucher_detail_no.isin(scio_details) & (available > 0))
			.orderby(table.creation)
			.orderby(child_table.idx)
		)

		for entry in query.run(as_dict=True):
			reserved[entry.voucher_detail_no].append(entry)

		return reserved

	def take_bundled_entries(self, reserved):
		"""Take from reserved what rows with a bundle of the row qty already hold."""
		rows = {
			row.serial_and_batch_bundle: row
			for row in self.items
			if row.serial_and_batch_bundle and not is_bundle_resized(row)
		}
		if not rows:
			return

		for entry in frappe.get_all(
			"Serial and Batch Entry",
			filters={"parent": ["in", list(rows)]},
			fields=["parent", "serial_no", "batch_no", "qty"],
			order_by="idx",
		):
			take_reserved_entries(
				reserved[rows[entry.parent].scio_detail],
				abs(entry.qty),
				[entry.serial_no] if entry.serial_no else None,
				entry.batch_no,
			)

	def validate_subcontract_order(self):
		"""Throw exception if more raw material is transferred against Subcontract Order than in
		the raw materials supplied table"""
		backflush_raw_materials_based_on = frappe.db.get_single_value(
			"Buying Settings", "backflush_raw_materials_of_subcontract_based_on"
		)

		qty_allowance = flt(frappe.db.get_single_value("Buying Settings", "over_transfer_allowance"))

		if not (self.purpose == "Send to Subcontractor" and self.get(self.subcontract_data.order_field)):
			return

		if backflush_raw_materials_based_on == "BOM":
			subcontract_order = frappe.get_doc(
				self.subcontract_data.order_doctype, self.get(self.subcontract_data.order_field)
			)
			qty_in_entry = defaultdict(float)
			for se_item in self.items:
				item_code = se_item.original_item or se_item.item_code
				precision = cint(frappe.db.get_default("float_precision")) or 3
				required_qty = sum(
					[
						flt(d.required_qty)
						for d in subcontract_order.supplied_items
						if d.rm_item_code == item_code
					]
				)

				total_allowed = required_qty + (required_qty * (qty_allowance / 100))

				if not required_qty:
					frappe.db.get_value(
						f"{self.subcontract_data.order_doctype} Item",
						{
							"parent": self.get(self.subcontract_data.order_field),
							"item_code": se_item.subcontracted_item,
						},
						"bom",
					)

					if se_item.allow_alternative_item:
						original_item_code = frappe.get_value(
							"Item Alternative", {"alternative_item_code": item_code}, "item_code"
						)

						required_qty = sum(
							[
								flt(d.required_qty)
								for d in subcontract_order.supplied_items
								if d.rm_item_code == original_item_code
							]
						)

						total_allowed = required_qty + (required_qty * (qty_allowance / 100))

				if not required_qty:
					frappe.throw(
						_("Item {0} not found in 'Raw Materials Supplied' table in {1} {2}").format(
							se_item.item_code,
							self.subcontract_data.order_doctype,
							self.get(self.subcontract_data.order_field),
						)
					)

				se = frappe.qb.DocType("Stock Entry")
				se_detail = frappe.qb.DocType("Stock Entry Detail")

				total_supplied = (
					frappe.qb.from_(se)
					.inner_join(se_detail)
					.on(se.name == se_detail.parent)
					.select(Sum(se_detail.transfer_qty))
					.where(
						(se.purpose == "Send to Subcontractor")
						& (se.docstatus == 1)
						& (Coalesce(NullIf(se_detail.original_item, ""), se_detail.item_code) == item_code)
						& (
							(
								(se.purchase_order == self.purchase_order)
								& (se_detail.po_detail == se_item.po_detail)
							)
							if self.subcontract_data.order_doctype == "Purchase Order"
							else (se.subcontracting_order == self.subcontracting_order)
						)
					)
				).run()[0][0] or 0

				total_returned = 0
				if self.subcontract_data.order_doctype == "Subcontracting Order":
					total_returned = (
						frappe.qb.from_(se)
						.inner_join(se_detail)
						.on(se.name == se_detail.parent)
						.select(Sum(se_detail.transfer_qty))
						.where(
							(se.purpose == "Material Transfer")
							& (se.docstatus == 1)
							& (se.is_return == 1)
							& (
								Coalesce(NullIf(se_detail.original_item, ""), se_detail.item_code)
								== item_code
							)
							& (se.subcontracting_order == self.subcontracting_order)
						)
					).run()[0][0] or 0

				transferred_qty = (
					total_supplied + qty_in_entry[item_code] + se_item.transfer_qty - total_returned
				)
				qty_in_entry[item_code] += se_item.transfer_qty

				if flt(transferred_qty, precision) > flt(total_allowed, precision):
					frappe.throw(
						_("Row #{0}: Item {1} cannot be transferred more than {2} against {3} {4}").format(
							se_item.idx,
							se_item.item_code,
							total_allowed,
							self.subcontract_data.order_doctype,
							self.get(self.subcontract_data.order_field),
						)
					)
				elif not se_item.get(self.subcontract_data.rm_detail_field):
					filters = {
						"parent": self.get(self.subcontract_data.order_field),
						"docstatus": 1,
						"rm_item_code": se_item.original_item or se_item.item_code,
						"main_item_code": se_item.subcontracted_item,
					}

					order_rm_detail = frappe.db.get_value(
						self.subcontract_data.order_supplied_items_field, filters, "name"
					)
					if order_rm_detail:
						se_item.db_set(self.subcontract_data.rm_detail_field, order_rm_detail)
					else:
						if not se_item.allow_alternative_item:
							frappe.throw(
								_(
									"Row {0}# Item {1} not found in 'Raw Materials Supplied' table in {2} {3}"
								).format(
									se_item.idx,
									se_item.item_code,
									self.subcontract_data.order_doctype,
									self.get(self.subcontract_data.order_field),
								)
							)
		elif backflush_raw_materials_based_on == "Material Transferred for Subcontract":
			finished_goods = self.get_order_finished_goods()
			finished_good_of_rows = self.get_finished_good_of_order_rows()
			rm_detail_field = self.subcontract_data.rm_detail_field
			for row in self.items:
				if not row.subcontracted_item:
					frappe.throw(
						_("Row {0}: Subcontracted Item is mandatory for the raw material {1}").format(
							row.idx, frappe.bold(row.item_code)
						)
					)

				if row.subcontracted_item not in finished_goods:
					frappe.throw(
						_("Row {0}: Subcontracted Item {1} is not a finished good of {2} {3}").format(
							row.idx,
							frappe.bold(row.subcontracted_item),
							self.subcontract_data.order_doctype,
							self.get(self.subcontract_data.order_field),
						)
					)

				if finished_good_of_rows.get(row.get(rm_detail_field)) != row.subcontracted_item:
					filters = {
						"parent": self.get(self.subcontract_data.order_field),
						"docstatus": 1,
						"rm_item_code": row.original_item or row.item_code,
						"main_item_code": row.subcontracted_item,
					}

					order_rm_detail = frappe.db.get_value(
						self.subcontract_data.order_supplied_items_field, filters, "name"
					)
					if order_rm_detail != row.get(rm_detail_field):
						row.db_set(rm_detail_field, order_rm_detail)

	def get_order_finished_goods(self):
		return set(
			frappe.get_all(
				f"{self.subcontract_data.order_doctype} Item",
				filters={"parent": self.get(self.subcontract_data.order_field)},
				pluck="item_code",
			)
		)

	def get_finished_good_of_order_rows(self):
		"""Finished good of each raw material row of the order."""
		return dict(
			frappe.get_all(
				self.subcontract_data.order_supplied_items_field,
				filters={"parent": self.get(self.subcontract_data.order_field)},
				fields=["name", "main_item_code"],
				as_list=True,
			)
		)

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

	def validate_outputs_of_manufacture(self):
		for d in self.get("items"):
			if d.t_warehouse and not d.s_warehouse and not d.is_finished_item and not d.secondary_item_type:
				frappe.throw(
					_(
						"Row #{0}: {1} is received but is neither the finished good nor a secondary item. Set its Secondary Item Type or remove the row."
					).format(d.idx, frappe.bold(d.item_code)),
					title=_("Unvalued Output"),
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

		make_sl_entries(
			source_entries, allow_negative_stock, via_landed_cost_voucher, defer_dimension_checks=True
		)
		if self.recalculate_for_bundles_picked_while_posting():
			valuation_rates = {d.name: flt(d.valuation_rate) for d in self.items}
			for sle in target_entries:
				sle.incoming_rate = valuation_rates[sle.voucher_detail_no]

		self.make_sl_entries(
			target_entries,
			allow_negative_stock=allow_negative_stock,
			via_landed_cost_voucher=via_landed_cost_voucher,
		)
		run_pending_dimension_checks(self.doctype, self.name)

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
				).format(get_link_to_form("Serial and Batch Bundle", serial_and_batch_bundle)),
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

		item_account_wise_additional_cost = {}
		for d, account, amount, base_amount in self.get_additional_cost_split():
			item_account_wise_additional_cost.setdefault((d.item_code, d.name), {})[account] = {
				"amount": amount,
				"base_amount": base_amount,
			}

		if item_account_wise_additional_cost:
			precision = self.get_debit_field_precision()

			for d in self.get("items"):
				for account, amount in item_account_wise_additional_cost.get(
					(d.item_code, d.name), {}
				).items():
					if not amount:
						continue

					amount["amount"] = flt(amount["amount"], precision)
					amount["base_amount"] = flt(amount["base_amount"], precision)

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

					if get_valuation_method(d.item_code, self.company) == "Standard Cost":
						gl_entries.append(
							self.get_gl_dict(
								{
									"account": d.expense_account,
									"against": account,
									"cost_center": d.cost_center,
									"remarks": self.get("remarks") or _("Accounting Entry for Stock"),
									"debit": flt(amount["base_amount"]),
								},
								item=d,
							)
						)
					else:
						gl_entries.append(
							self.get_gl_dict(
								{
									"account": d.expense_account,
									"against": account,
									"cost_center": d.cost_center,
									"remarks": self.get("remarks") or _("Accounting Entry for Stock"),
									"credit": -1
									* amount[
										"base_amount"
									],  # put it as negative credit instead of debit purposefully
								},
								item=d,
							)
						)

		self.set_gl_entries_for_landed_cost_voucher(gl_entries, inventory_account_map)

		if self.purpose in ("Repack", "Manufacture"):
			self.set_gl_entries_for_manufacturing_variance(gl_entries, inventory_account_map)
		elif self.purpose == "Material Receipt":
			self.set_gl_entries_for_receipt_variance(gl_entries)

		return process_gl_map(gl_entries, from_repost=frappe.flags.through_repost_item_valuation)

	def set_gl_entries_for_manufacturing_variance(self, gl_entries, inventory_account_map):
		"""For Standard Cost finished goods produced via Manufacture/Repack, stock is booked at the item's
		standard rate, while the entry consumes raw-material (plus additional/landed) cost. The difference
		is a manufacturing variance and is reclassified from the finished good's expense account to the
		Manufacturing Variance account (mirrors Purchase Price Variance on a Purchase Receipt)."""
		from erpnext.stock.doctype.item_standard_cost.item_standard_cost import (
			get_manufacturing_variance_account,
		)

		finished_goods = [d for d in self.get("items") if self.is_standard_cost_finished_good(d)]
		if not finished_goods:
			return

		precision = self.get_debit_field_precision()
		sle_map = self.get_stock_ledger_details()

		for d in finished_goods:
			variance = self.get_standard_cost_variance(d, sle_map, precision)
			if variance:
				account = get_manufacturing_variance_account(d.item_code, self.company)
				remarks = self.get("remarks") or _("Manufacturing Variance for {0}").format(d.item_code)
				self.append_standard_cost_variance_pair(
					gl_entries, d, variance, account, remarks, inventory_account_map
				)

	def set_gl_entries_for_receipt_variance(self, gl_entries):
		"""For a Standard Cost item received via Material Receipt, stock is booked at the item's standard
		rate while the row may carry a manually-set basic rate plus additional/landed cost. The gap
		between that intended cost and the standard value is a purchase price variance, reclassified from
		the item's expense account to the Purchase Price Variance account."""
		from erpnext.stock.doctype.item_standard_cost.item_standard_cost import (
			get_purchase_price_variance_account,
		)

		receipts = [d for d in self.get("items") if self.is_standard_cost_receipt(d)]
		if not receipts:
			return

		precision = self.get_debit_field_precision()
		sle_map = self.get_stock_ledger_details()

		for d in receipts:
			variance = self.get_standard_cost_variance(d, sle_map, precision)
			if variance:
				account = get_purchase_price_variance_account(d.item_code, self.company)
				remarks = self.get("remarks") or _("Purchase Price Variance for {0}").format(d.item_code)
				self.append_standard_cost_variance_pair(gl_entries, d, variance, account, remarks)

	def is_standard_cost_finished_good(self, item):
		return bool(
			item.is_finished_item
			and item.t_warehouse
			and get_valuation_method(item.item_code, self.company) == "Standard Cost"
		)

	def is_standard_cost_receipt(self, item):
		"""A plain Standard Cost receipt row: not a transfer, a finished good or a secondary item."""
		if not item.t_warehouse or item.s_warehouse:
			return False

		if item.get("is_finished_item") or item.get("secondary_item_type") or item.get("valuation_type"):
			return False

		return get_valuation_method(item.item_code, self.company) == "Standard Cost"

	def get_standard_cost_variance(self, item, sle_map, precision):
		"""Gap between the full computed incoming cost of a Standard Cost row (``amount``: basic or
		raw-material share plus additional cost and LCV) and the standard value actually booked into
		stock. Positive = cost more than standard (unfavorable)."""
		# Value actually booked into stock for this row = qty * standard rate.
		standard_value = sum(
			flt(sle.stock_value_difference) for sle in sle_map.get(item.name, []) if flt(sle.actual_qty) > 0
		)

		return flt(flt(item.amount) - standard_value, precision)

	def append_standard_cost_variance_pair(
		self, gl_entries, item, variance, variance_account, remarks, inventory_account_map=None
	):
		"""Reclassify ``variance`` from the item's expense account to the given variance account,
		restoring the expense account to the value it would carry without Standard Cost."""
		cost_center = item.cost_center or frappe.get_cached_value("Company", self.company, "cost_center")
		project = item.project or self.get("project")

		inventory_account = None
		if inventory_account_map:
			inventory_account = self.get_inventory_account_dict(item, inventory_account_map, "t_warehouse")[
				"account"
			]

		gl_entries.append(
			self.get_gl_dict(
				{
					"account": variance_account,
					"against": item.expense_account,
					"cost_center": cost_center,
					"remarks": remarks,
					"debit": variance,
					"project": project,
				},
				item=item,
			)
		)
		gl_entries.append(
			self.get_gl_dict(
				{
					"account": item.expense_account,
					"against": inventory_account or variance_account,
					"cost_center": cost_center,
					"remarks": remarks,
					"debit": -1 * variance,
					"project": project,
				},
				item=item,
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

	def is_new_entry_against_closed_work_order(self, pro_doc):
		return (
			pro_doc.status == "Closed"
			and self.docstatus == 1
			and not (self.purpose == "Material Transfer for Manufacture" and self.is_return)
			and self.purpose
			in ("Material Transfer for Manufacture", "Manufacture", "Material Consumption for Manufacture")
		)

	def update_work_order(self):
		def _validate_work_order(pro_doc):
			msg = ""
			if flt(pro_doc.docstatus) != 1:
				msg = _("Work Order {0} must be submitted").format(self.work_order)

			if pro_doc.status == "Stopped":
				msg = _("Transaction not allowed against stopped Work Order {0}").format(self.work_order)

			if self.is_new_entry_against_closed_work_order(pro_doc):
				msg = _("Transaction not allowed against closed Work Order {0}").format(self.work_order)

			if msg:
				frappe.throw(msg)

		if self.job_card:
			job_doc = frappe.get_doc("Job Card", self.job_card)
			if self.purpose != "Manufacture":
				job_doc.set_transferred_qty(update_status=True)
				job_doc.set_transferred_qty_in_job_card_item(self)
			else:
				job_doc.set_consumed_qty_in_job_card_item(self)
				job_doc.set_manufactured_qty()
				job_doc.update_work_order()

		if self.work_order:
			pro_doc = frappe.get_doc("Work Order", self.work_order)
			_validate_work_order(pro_doc)
			if pro_doc.production_plan:
				ProductionPlanWorkOrderQuantities(pro_doc.production_plan).lock_plan_row(pro_doc)

			if self.fg_completed_qty:
				if self.docstatus == 1:
					pro_doc.add_additional_items(self)
				else:
					pro_doc.remove_additional_items(self)

				pro_doc.run_method("update_work_order_qty")

			pro_doc.run_method("update_status")
			if self.fg_completed_qty and self.purpose == "Manufacture":
				pro_doc.run_method("update_planned_qty")
			if not pro_doc.operations:
				pro_doc.set_actual_dates()

	def update_disassembled_order(self):
		if not self.work_order:
			return
		if self.purpose == "Disassemble" and self.fg_completed_qty:
			pro_doc = frappe.get_doc("Work Order", self.work_order)
			pro_doc.run_method("update_disassembled_qty", self.fg_completed_qty, self._action == "cancel")

	def make_stock_reserve_for_wip_and_fg(self):
		if self.is_stock_reserve_for_work_order():
			pro_doc = frappe.get_doc("Work Order", self.work_order)
			if self.skips_finished_good_reservation(pro_doc):
				return

			pro_doc.set_reserved_qty_for_wip_and_fg(self)

	def skips_finished_good_reservation(self, pro_doc) -> bool:
		return self.purpose == "Manufacture" and not (
			pro_doc.sales_order
			or self.job_card
			or pro_doc.production_plan_sub_assembly_item
			or pro_doc.subcontracting_inward_order
		)

	@property
	def is_reserved_components_return(self) -> bool:
		"""A Return of Components against a Subcontracting Order that reserves stock."""
		return bool(
			self.is_return
			and self.purpose == "Material Transfer"
			and self.subcontracting_order
			and frappe.get_value("Subcontracting Order", self.subcontracting_order, "reserve_stock")
		)

	def reserve_stock_for_subcontracting(self):
		if self.purpose == "Send to Subcontractor" and frappe.get_value(
			"Subcontracting Order", self.subcontracting_order, "reserve_stock"
		):
			items = self.get_subcontracting_reservation_items()
		elif self.is_reserved_components_return:
			items = self.get_returned_components_to_reserve()
		else:
			return

		# no items would reserve every supplied item of the order
		if not items:
			return

		order = frappe.get_doc("Subcontracting Order", self.subcontracting_order)
		# the order takes one request per supplied item, so each warehouse goes separately
		for warehouse in {item.warehouse for item in items}:
			order.make_raw_material_reservations(
				items=[item for item in items if item.warehouse == warehouse], stock_entry=self.name
			)

	def get_subcontracting_reservation_items(self) -> list:
		"""Qty and bundles of the entry per Subcontracting Order supplied item and target warehouse, to reserve there."""
		items = {}
		for item in self.items:
			if not item.sco_rm_detail:
				continue

			key = (item.sco_rm_detail, item.t_warehouse)
			if key in items:
				items[key].qty_to_reserve += item.transfer_qty
				items[key].serial_and_batch_bundles.append(item.serial_and_batch_bundle)
			else:
				items[key] = frappe._dict(
					{
						"name": item.sco_rm_detail,
						"qty_to_reserve": item.transfer_qty,
						"warehouse": item.t_warehouse,
						"reference_voucher_detail_no": item.name,
						"serial_and_batch_bundles": [item.serial_and_batch_bundle],
					}
				)

		return list(items.values())

	def get_returned_components_to_reserve(self) -> list:
		"""Returned components, up to what the order's reservations do not hold yet; the rest is released."""
		from erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry import (
			get_sre_held_qty_for_voucher_detail_nos,
		)

		items = self.get_subcontracting_reservation_items()
		if not items:
			return []

		held_qty = get_sre_held_qty_for_voucher_detail_nos([item.name for item in items])
		required_qty = dict(
			frappe.get_all(
				"Subcontracting Order Supplied Item",
				filters={"name": ("in", [item.name for item in items])},
				fields=["name", "required_qty"],
				as_list=True,
			)
		)
		needed_qty = {name: flt(qty) - held_qty.get(name, 0) for name, qty in required_qty.items()}
		precision = frappe.get_precision("Stock Reservation Entry", "reserved_qty")
		for item in items:
			item.qty_to_reserve = flt(max(min(item.qty_to_reserve, needed_qty[item.name]), 0), precision)
			needed_qty[item.name] -= item.qty_to_reserve

		return [item for item in items if item.qty_to_reserve > 0]

	def validate_reserved_stock_not_moved_on(self):
		"""Cancelling an entry whose reserved stock a later entry moved on would leave both entries' reservations."""
		if (
			self.purpose == "Send to Subcontractor" or self.is_reserved_components_return
		) and frappe.db.exists(
			"Stock Reservation Entry",
			{
				"docstatus": 1,
				"from_voucher_type": "Stock Entry",
				"from_voucher_no": self.name,
				"transferred_qty": (">", 0),
			},
		):
			frappe.throw(
				_("A later entry against {0} moved the stock this entry reserved. Cancel it first.").format(
					get_link_to_form("Subcontracting Order", self.subcontracting_order)
				)
			)

	def cancel_stock_reservation_entries_for_subcontracting(self):
		from erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry import (
			cancel_stock_reservation_entries,
		)

		if self.purpose == "Send to Subcontractor" or self.is_reserved_components_return:
			cancel_stock_reservation_entries(
				from_voucher_type="Stock Entry", from_voucher_no=self.name, notify=False
			)

	def cancel_stock_reserve_for_wip_and_fg(self):
		if self.is_stock_reserve_for_work_order():
			pro_doc = frappe.get_doc("Work Order", self.work_order)
			if self.skips_finished_good_reservation(pro_doc):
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

	def update_wo_reservation_for_subcontracting(self):
		# A "Send to Subcontractor" entry never keeps its `work_order` (validate clears it for this
		# purpose), so the owning Work Order is derived from the Subcontracting Order / Purchase Order
		# that raised the transfer. Each such Work Order that reserves stock gets its reservation for
		# the sent items released, so the negative-stock guard stops blocking the consumption.
		if self.purpose != "Send to Subcontractor":
			return

		for wo_name in self.get_reserved_work_orders_for_subcontracting():
			frappe.get_doc("Work Order", wo_name).release_reserved_qty_for_subcontract_transfer()

	def get_reserved_work_orders_for_subcontracting(self):
		job_cards = set()
		if self.subcontracting_order:
			job_cards.update(
				frappe.get_all(
					"Subcontracting Order Item",
					filters={"parent": self.subcontracting_order},
					pluck="job_card",
				)
			)
		if self.purchase_order:
			job_cards.update(
				frappe.get_all(
					"Purchase Order Item", filters={"parent": self.purchase_order}, pluck="job_card"
				)
			)

		job_cards = {jc for jc in job_cards if jc}
		if not job_cards:
			return []

		work_orders = frappe.get_all(
			"Job Card", filters={"name": ["in", list(job_cards)]}, pluck="work_order"
		)

		reserved_work_orders = []
		for work_order in set(work_orders):
			if not work_order:
				continue

			if frappe.get_cached_value("Work Order", work_order, "reserve_stock"):
				reserved_work_orders.append(work_order)

		return reserved_work_orders

	@frappe.whitelist()
	def get_item_details(self, args: ItemDetailsCtx = None, for_update: bool = False):
		item = frappe.qb.DocType("Item")
		item_default = frappe.qb.DocType("Item Default")

		query = (
			frappe.qb.from_(item)
			.left_join(item_default)
			.on((item.name == item_default.parent) & (item_default.company == self.company))
			.select(
				item.name,
				item.stock_uom,
				item.description,
				item.image,
				item.item_name,
				item.item_group,
				item.has_batch_no,
				item.sample_quantity,
				item.has_serial_no,
				item.allow_alternative_item,
				item_default.expense_account,
				item_default.buying_cost_center,
			)
			.where(
				(item.name == args.get("item_code"))
				& (item.disabled == 0)
				& (
					(item.end_of_life.isnull())
					| (item.end_of_life < "1900-01-01")
					| (item.end_of_life > nowdate())
				)
			)
		)
		item = query.run(as_dict=True)

		if not item:
			frappe.throw(
				_("Item {0} is not active or end of life has been reached").format(args.get("item_code"))
			)

		item = item[0]
		item_group_defaults = get_item_group_defaults(item.name, self.company)
		brand_defaults = get_brand_defaults(item.name, self.company)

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
			}
		)

		if self.purpose == "Send to Subcontractor":
			ret["allow_alternative_item"] = item.allow_alternative_item
		elif self.work_order and self.purpose in WORK_ORDER_ALTERNATIVE_ITEM_PURPOSES:
			ret["allow_alternative_item"] = cint(
				item.allow_alternative_item
				and frappe.db.get_value("Work Order", self.work_order, "allow_alternative_item")
			)

		# update uom
		if args.get("uom") and for_update:
			ret.update(get_uom_details(args.get("item_code"), args.get("uom"), args.get("qty")))

		if self.purpose == "Material Issue":
			ret["expense_account"] = item.get("expense_account") or item_group_defaults.get("expense_account")
		elif self.purpose in ("Subcontracting Delivery", "Subcontracting Return"):
			ret["expense_account"] = frappe.get_cached_value(
				"Company", self.company, "default_expense_account"
			)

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

		args["posting_date"] = self.posting_date
		args["posting_time"] = self.posting_time

		stock_and_rate = get_warehouse_details(args) if args.get("warehouse") else {}
		ret.update(stock_and_rate)

		if (
			self.purpose == "Send to Subcontractor"
			and self.get(self.subcontract_data.order_field)
			and args.get("item_code")
		):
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

		barcode_data = get_barcode_data(item_code=item.name)
		if barcode_data and len(barcode_data.get(item.name)) == 1:
			ret["barcode"] = barcode_data.get(item.name)[0]

		return ret

	@frappe.whitelist()
	def set_items_for_stock_in(self):
		self.items = []

		if self.outgoing_stock_entry and self.purpose == "Material Transfer":
			erpnext.require_permission("Stock Entry", self.outgoing_stock_entry)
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

		make_sl_entries(
			source_entries, allow_negative_stock, via_landed_cost_voucher, defer_dimension_checks=True
		)
		if self.recalculate_for_bundles_picked_while_posting():
			valuation_rates = {d.name: flt(d.valuation_rate) for d in self.items}
			for sle in target_entries:
				sle.incoming_rate = valuation_rates[sle.voucher_detail_no]

		self.make_sl_entries(
			target_entries,
			allow_negative_stock=allow_negative_stock,
			via_landed_cost_voucher=via_landed_cost_voucher,
		)
		run_pending_dimension_checks(self.doctype, self.name)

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

			self.add_to_stock_entry_detail(secondary_items, bom_no=self.bom_no)

		# Finished goods
		self.load_items_from_bom()

	def get_items_from_manufacture_stock_entry(self):
		SE = frappe.qb.DocType("Stock Entry")
		SED = frappe.qb.DocType("Stock Entry Detail")
		query = frappe.qb.from_(SED).join(SE).on(SED.parent == SE.name).where(SE.docstatus == 1)

		common_fields = [
			SED.item_code,
			SED.item_name,
			SED.description,
			SED.stock_uom,
			SED.uom,
			SED.conversion_factor,
			SED.is_finished_item,
			SED.secondary_item_type,
			SED.valuation_type,
			SED.bom_secondary_item,
			SED.batch_no,
			SED.serial_no,
			SED.use_serial_batch_fields,
			SED.s_warehouse,
			SED.t_warehouse,
			SED.bom_no,
		]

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

			# @dokos: preserve transfer bundle creation; reservations live in StockEntrySABB.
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

		item_account_wise_additional_cost = self._build_additional_cost_per_item_account()

		if item_account_wise_additional_cost:
			self._append_additional_cost_gl_entries(gl_entries, item_account_wise_additional_cost)

		self.set_gl_entries_for_landed_cost_voucher(gl_entries, inventory_account_map)

		if self.purpose in ("Repack", "Manufacture"):
			self.set_gl_entries_for_manufacturing_variance(gl_entries, inventory_account_map)
		elif self.purpose == "Material Receipt":
			self.set_gl_entries_for_receipt_variance(gl_entries)

		return process_gl_map(gl_entries, from_repost=frappe.flags.through_repost_item_valuation)

	def _build_additional_cost_per_item_account(self):
		item_account_wise_additional_cost = {}
		for d, account, amount, base_amount in self.get_additional_cost_split():
			item_account_wise_additional_cost.setdefault((d.item_code, d.name), {})[account] = {
				"amount": amount,
				"base_amount": base_amount,
			}

		self.set_serial_batch_from_reserved_entry()
		self.set_secondary_items()
		self.set_secondary_items_from_job_card()
		self.set_actual_qty()
		self.validate_customer_provided_item()
		self.calculate_rate_and_amount(raise_error_if_no_rate=False)

	def _append_additional_cost_gl_entries(self, gl_entries, item_account_wise_additional_cost):
		precision = self.get_debit_field_precision()

		for d in self.get("items"):
			for account, amount in item_account_wise_additional_cost.get((d.item_code, d.name), {}).items():
				if not amount:
					continue

				amount["amount"] = flt(amount["amount"], precision)
				amount["base_amount"] = flt(amount["base_amount"], precision)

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

				if get_valuation_method(d.item_code, self.company) == "Standard Cost":
					gl_entries.append(
						self.get_gl_dict(
							{
								"account": d.expense_account,
								"against": account,
								"cost_center": d.cost_center,
								"remarks": self.get("remarks") or _("Accounting Entry for Stock"),
								"debit": flt(amount["base_amount"]),
							},
							item=d,
						)
					)
				else:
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

	def set_gl_entries_for_manufacturing_variance(self, gl_entries, inventory_account_map):
		"""For Standard Cost finished goods produced via Manufacture/Repack, stock is booked at the item's
		standard rate, while the entry consumes raw-material (plus additional/landed) cost. The difference
		is a manufacturing variance and is reclassified from the finished good's expense account to the
		Manufacturing Variance account (mirrors Purchase Price Variance on a Purchase Receipt)."""
		from erpnext.stock.doctype.item_standard_cost.item_standard_cost import (
			get_manufacturing_variance_account,
		)

		finished_goods = [d for d in self.get("items") if self.is_standard_cost_finished_good(d)]
		if not finished_goods:
			return

		precision = self.get_debit_field_precision()
		sle_map = self.get_stock_ledger_details()

		for d in finished_goods:
			variance = self.get_standard_cost_variance(d, sle_map, precision)
			if variance:
				account = get_manufacturing_variance_account(d.item_code, self.company)
				remarks = self.get("remarks") or _("Manufacturing Variance for {0}").format(d.item_code)
				self.append_standard_cost_variance_pair(
					gl_entries, d, variance, account, remarks, inventory_account_map
				)

	def set_gl_entries_for_receipt_variance(self, gl_entries):
		"""For a Standard Cost item received via Material Receipt, stock is booked at the item's standard
		rate while the row may carry a manually-set basic rate plus additional/landed cost. The gap
		between that intended cost and the standard value is a purchase price variance, reclassified from
		the item's expense account to the Purchase Price Variance account."""
		from erpnext.stock.doctype.item_standard_cost.item_standard_cost import (
			get_purchase_price_variance_account,
		)

		receipts = [d for d in self.get("items") if self.is_standard_cost_receipt(d)]
		if not receipts:
			return

		precision = self.get_debit_field_precision()
		sle_map = self.get_stock_ledger_details()

		for d in receipts:
			variance = self.get_standard_cost_variance(d, sle_map, precision)
			if variance:
				account = get_purchase_price_variance_account(d.item_code, self.company)
				remarks = self.get("remarks") or _("Purchase Price Variance for {0}").format(d.item_code)
				self.append_standard_cost_variance_pair(gl_entries, d, variance, account, remarks)

	def set_secondary_items(self):
		if self.purpose in ["Manufacture", "Repack"]:
			secondary_items_dict = self.get_bom_secondary_items()
			for item in secondary_items_dict.values():
				item["to_warehouse"] = self.get_secondary_item_warehouse(item.secondary_item_type)

		if item.get("is_finished_item") or item.get("secondary_item_type") or item.get("valuation_type"):
			return False

	def get_secondary_item_warehouse(self, secondary_item_type):
		if secondary_item_type == "Scrap" and self.pro_doc and self.pro_doc.get("scrap_warehouse"):
			return self.pro_doc.scrap_warehouse
		return self.to_warehouse

	def get_bom_secondary_items(self):
		"""Skip the BOM estimate of a secondary item whose actual qty the Job Cards recorded."""
		secondary_items = self.get_secondary_items(self.fg_completed_qty)
		if self.purpose != "Manufacture":
			return secondary_items

		recorded = {(row.item_code, row.secondary_item_type) for row in self.get_job_card_secondary_items()}
		return {
			key: row
			for key, row in secondary_items.items()
			if (row.item_code, row.secondary_item_type) not in recorded
		}

	def set_process_loss_qty(self):
		from erpnext.manufacturing.doctype.work_order.work_order import get_upstream_process_loss

	def get_standard_cost_variance(self, item, sle_map, precision):
		"""Gap between the full computed incoming cost of a Standard Cost row (``amount``: basic or
		raw-material share plus additional cost and LCV) and the standard value actually booked into
		stock. Positive = cost more than standard (unfavorable)."""
		# Value actually booked into stock for this row = qty * standard rate.
		standard_value = sum(
			flt(sle.stock_value_difference) for sle in sle_map.get(item.name, []) if flt(sle.actual_qty) > 0
		)

		return flt(flt(item.amount) - standard_value, precision)

	def append_standard_cost_variance_pair(
		self, gl_entries, item, variance, variance_account, remarks, inventory_account_map=None
	):
		"""Reclassify ``variance`` from the item's expense account to the given variance account,
		restoring the expense account to the value it would carry without Standard Cost."""
		cost_center = item.cost_center or frappe.get_cached_value("Company", self.company, "cost_center")
		project = item.project or self.get("project")

		inventory_account = None
		if inventory_account_map:
			inventory_account = self.get_inventory_account_dict(item, inventory_account_map, "t_warehouse")[
				"account"
			]

		gl_entries.append(
			self.get_gl_dict(
				{
					"account": variance_account,
					"against": item.expense_account,
					"cost_center": cost_center,
					"remarks": remarks,
					"debit": variance,
					"project": project,
				},
				item=item,
			)
		)
		gl_entries.append(
			self.get_gl_dict(
				{
					"account": item.expense_account,
					"against": inventory_account or variance_account,
					"cost_center": cost_center,
					"remarks": remarks,
					"debit": -1 * variance,
					"project": project,
				},
				item=item,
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
			if self.skips_finished_good_reservation(pro_doc):
				return

			pro_doc.set_reserved_qty_for_wip_and_fg(self)

	def skips_finished_good_reservation(self, pro_doc) -> bool:
		return self.purpose == "Manufacture" and not (
			pro_doc.sales_order
			or self.job_card
			or pro_doc.production_plan_sub_assembly_item
			or pro_doc.subcontracting_inward_order
		)

	def update_wo_reservation_for_subcontracting(self):
		# A "Send to Subcontractor" entry never keeps its `work_order` (validate clears it for this
		# purpose), so the owning Work Order is derived from the Subcontracting Order / Purchase Order
		# that raised the transfer. Each such Work Order that reserves stock gets its reservation for
		# the sent items released, so the negative-stock guard stops blocking the consumption.
		if self.purpose != "Send to Subcontractor":
			return

		for wo_name in self.get_reserved_work_orders_for_subcontracting():
			frappe.get_doc("Work Order", wo_name).release_reserved_qty_for_subcontract_transfer()

	def get_reserved_work_orders_for_subcontracting(self):
		job_cards = set()
		if self.subcontracting_order:
			job_cards.update(
				frappe.get_all(
					"Subcontracting Order Item",
					filters={"parent": self.subcontracting_order},
					pluck="job_card",
				)
			)
		if self.purchase_order:
			job_cards.update(
				frappe.get_all(
					"Purchase Order Item", filters={"parent": self.purchase_order}, pluck="job_card"
				)
			)

		job_cards = {jc for jc in job_cards if jc}
		if not job_cards:
			return []

		work_orders = frappe.get_all(
			"Job Card", filters={"name": ["in", list(job_cards)]}, pluck="work_order"
		)

	def add_batchwise_finished_good(self, batches, args, item, existing_row=None):
		qty = flt(args.get("qty"))
		row = frappe._dict({"batches_to_be_consume": defaultdict(float)})

			if frappe.get_cached_value("Work Order", work_order, "reserve_stock"):
				reserved_work_orders.append(work_order)

		return reserved_work_orders

	@property
	def is_reserved_components_return(self) -> bool:
		"""A Return of Components against a Subcontracting Order that reserves stock."""
		return bool(
			self.is_return
			and self.purpose == "Material Transfer"
			and self.subcontracting_order
			and frappe.get_value("Subcontracting Order", self.subcontracting_order, "reserve_stock")
		)

	@frappe.whitelist()
	def reserve_stock_for_subcontracting(self):
		if self.purpose == "Send to Subcontractor" and frappe.get_value(
			"Subcontracting Order", self.subcontracting_order, "reserve_stock"
		):
			items = self.get_subcontracting_reservation_items()
		elif self.is_reserved_components_return:
			items = self.get_returned_components_to_reserve()
		else:
			return

		# no items would reserve every supplied item of the order
		if not items:
			return

		order = frappe.get_doc("Subcontracting Order", self.subcontracting_order)
		# the order takes one request per supplied item, so each warehouse goes separately
		for warehouse in {item.warehouse for item in items}:
			order.make_raw_material_reservations(
				items=[item for item in items if item.warehouse == warehouse], stock_entry=self.name
			)

	def get_subcontracting_reservation_items(self) -> list:
		"""Qty and bundles of the entry per Subcontracting Order supplied item and target warehouse, to reserve there."""
		items = {}
		for item in self.items:
			if not item.sco_rm_detail:
				continue

			key = (item.sco_rm_detail, item.t_warehouse)
			if key in items:
				items[key].qty_to_reserve += item.transfer_qty
				items[key].serial_and_batch_bundles.append(item.serial_and_batch_bundle)
			else:
				items[key] = frappe._dict(
					{
						"name": item.sco_rm_detail,
						"qty_to_reserve": item.transfer_qty,
						"warehouse": item.t_warehouse,
						"reference_voucher_detail_no": item.name,
						"serial_and_batch_bundles": [item.serial_and_batch_bundle],
					}
				)

		return list(items.values())

	def get_returned_components_to_reserve(self) -> list:
		"""Returned components, up to what the order's reservations do not hold yet; the rest is released."""
		from erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry import (
			get_sre_held_qty_for_voucher_detail_nos,
		)

		items = self.get_subcontracting_reservation_items()
		if not items:
			return []

		held_qty = get_sre_held_qty_for_voucher_detail_nos([item.name for item in items])
		required_qty = dict(
			frappe.get_all(
				"Subcontracting Order Supplied Item",
				filters={"name": ("in", [item.name for item in items])},
				fields=["name", "required_qty"],
				as_list=True,
			)
		)
		needed_qty = {name: flt(qty) - held_qty.get(name, 0) for name, qty in required_qty.items()}
		precision = frappe.get_precision("Stock Reservation Entry", "reserved_qty")
		for item in items:
			item.qty_to_reserve = flt(max(min(item.qty_to_reserve, needed_qty[item.name]), 0), precision)
			needed_qty[item.name] -= item.qty_to_reserve

		return [item for item in items if item.qty_to_reserve > 0]

	def validate_reserved_stock_not_moved_on(self):
		"""Cancelling an entry whose reserved stock a later entry moved on would leave both entries' reservations."""
		if (
			self.purpose == "Send to Subcontractor" or self.is_reserved_components_return
		) and frappe.db.exists(
			"Stock Reservation Entry",
			{
				"docstatus": 1,
				"from_voucher_type": "Stock Entry",
				"from_voucher_no": self.name,
				"transferred_qty": (">", 0),
			},
		):
			frappe.throw(
				_("A later entry against {0} moved the stock this entry reserved. Cancel it first.").format(
					get_link_to_form("Subcontracting Order", self.subcontracting_order)
				)
			)

		# net of the BOM's rounded loss qty, as BOM costing counts it; that loss can take the whole qty
		precision = frappe.get_precision("Stock Entry Detail", "qty")
		for item in item_dict.values():
			item.from_warehouse = ""
			item.qty = flt(item.qty - flt(item.process_loss_qty), precision)

		return {key: item for key, item in item_dict.items() if item.qty > 0}

	def set_secondary_items_from_job_card(self):
		if self.purpose not in ["Manufacture", "Repack"]:
			return

		item_dict = {}
		precision = frappe.get_precision("Stock Entry Detail", "qty")
		rows = [row for row in self.get_secondary_items_from_job_card() if flt(row.stock_qty, precision) > 0]
		bom_rows = self.get_bom_secondary_item_details(rows)
		for row in rows:
			bom_row = bom_rows.get(row.bom_secondary_item, frappe._dict())
			entry = frappe._dict(
				{
					"item_code": row.item_code,
					"uom": row.stock_uom,
					"stock_uom": row.stock_uom,
					"from_warehouse": "",
					"qty": row.stock_qty,
					"conversion_factor": 1,
					"secondary_item_type": row.secondary_item_type,
					"valuation_type": bom_row.get("valuation_type"),
					"item_name": row.item_name,
					"description": row.description,
					"bom_secondary_item": row.bom_secondary_item,
					"to_warehouse": self.get_secondary_item_warehouse(row.secondary_item_type),
				}
			)

	def cancel_stock_reserve_for_wip_and_fg(self):
		if self.is_stock_reserve_for_work_order():
			pro_doc = frappe.get_doc("Work Order", self.work_order)
			if self.skips_finished_good_reservation(pro_doc):
				return

			pro_doc.cancel_reserved_qty_for_wip_and_fg(self)

	def get_job_card_secondary_items(self):
		if not hasattr(self, "pro_doc"):
			self.pro_doc = None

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

		return other.run(as_dict=1)

	def get_secondary_items_from_job_card(self):
		other = self.get_job_card_secondary_items()
		if not other:
			return []

		ret = self._build_item_ret(args, item, item_group_defaults, brand_defaults, for_update)
		self._apply_account_defaults(ret)

		# overproduction past the Job Card's completed qty has no recorded output left
		if flt(pending_qty, self.precision("fg_completed_qty")) <= 0:
			return []

		used_secondary_items = self.get_used_secondary_items()
		for row in other:
			key = get_secondary_item_key(row)
			row.stock_qty -= flt(used_secondary_items.get(key))
			row.stock_qty = (row.stock_qty) * flt(self.fg_completed_qty) / flt(pending_qty)

		if self.purpose == "Send to Subcontractor":
			self._resolve_subcontract_item(args, ret)

		barcode_data = get_barcode_data(item_code=item.name)
		if barcode_data and len(barcode_data.get(item.name)) == 1:
			ret["barcode"] = barcode_data.get(item.name)[0]

		return ret

	def _fetch_item_data(self, args):
		item_dt = frappe.qb.DocType("Item")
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
			wo_qty_to_produce = flt(work_order_qty) - flt(wo.produced_qty) - flt(wo.process_loss_qty)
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

		return result[0]

	def add_transfered_raw_materials_in_items(self) -> None:
		available_materials = get_available_materials(
			self.work_order, job_card=self.job_card if self.is_return else None
		)
		wo_data = frappe.db.get_value(
			"Work Order",
			self.work_order,
			[
				"qty",
				"produced_qty",
				"process_loss_qty",
				"material_transferred_for_manufacturing as trans_qty",
				"transfer_material_against",
			],
			as_dict=1,
		)

		transferred_qty = flt(wo_data.trans_qty)
		pending_qty_to_mfg = transferred_qty - flt(wo_data.produced_qty) - flt(wo_data.process_loss_qty)
		fg_completed_qty = flt(self.fg_completed_qty)
		fg_precision = self.precision("fg_completed_qty")
		if not self.is_return and (flt(pending_qty_to_mfg, fg_precision) <= 0 or not fg_completed_qty):
			return

		precision = frappe.get_precision("Stock Entry Detail", "qty")
		for key, row in available_materials.items():
			qty = flt(row.qty)
			if not self.is_return:
				pending_qty, covered_qty = self.get_material_pending_qty(
					key, available_materials, wo_data, pending_qty_to_mfg
				)
				if flt(covered_qty - fg_completed_qty, fg_precision) <= 0:
					# an entry for all that is pending consumes what is left
					pending_qty = fg_completed_qty

				# drop float noise only, so 7.000000000000001 is not ceiled to 8 and 0.004 still is to 1
				qty = flt(flt(row.qty) * fg_completed_qty / pending_qty, 9)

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

	def get_material_pending_qty(self, key, available_materials, wo_data, pending_qty_to_mfg):
		"""Qty the material left in WIP is for, and the part of it that is ready to manufacture."""
		transferred_qty = flt(wo_data.trans_qty)
		if wo_data.transfer_material_against == "Job Card":
			pending_qty = self.get_job_card_material_pending_qty(key, available_materials, transferred_qty)
			return pending_qty, pending_qty

		# a material is only covered by the entries that consumed it
		pending_qty = transferred_qty - sum(available_materials[key].consumed_for.values())
		return pending_qty, min(pending_qty_to_mfg, pending_qty)

	def get_job_card_material_pending_qty(self, key, available_materials, transferred_qty):
		"""The Work Order's transferred qty follows the completed operations, not the moved material,
		so use the item's moved share of its required qty, over its alternatives and warehouses."""
		item_code = key[2] or key[0]
		consumed_for = {}
		for material_key, row in available_materials.items():
			if (material_key[2] or material_key[0]) == item_code:
				consumed_for.update(row.consumed_for)

		# material moved in excess is spread over the order qty
		transferred_for_qty = min(
			self.get_material_transferred_for_qty(item_code), max(flt(self.pro_doc.qty), transferred_qty)
		)
		return transferred_for_qty - sum(consumed_for.values())

	def get_material_transferred_for_qty(self, item_code):
		"""Finished goods qty the item moved to WIP is for, as its share of the required qty."""
		required_qty = sum(
			flt(d.required_qty) for d in self.pro_doc.required_items if d.item_code == item_code
		)
		if not required_qty:
			return flt(self.pro_doc.qty)

		return self.transferred_qty_by_item[item_code] * flt(self.pro_doc.qty) / required_qty

	@cached_property
	def transferred_qty_by_item(self):
		stock_entry = frappe.qb.DocType("Stock Entry")
		stock_entry_detail = frappe.qb.DocType("Stock Entry Detail")
		rows = (
			frappe.qb.from_(stock_entry)
			.inner_join(stock_entry_detail)
			.on(stock_entry.name == stock_entry_detail.parent)
			.select(
				stock_entry_detail.item_code,
				stock_entry_detail.original_item,
				stock_entry_detail.transfer_qty,
			)
			.where(
				(stock_entry.work_order == self.work_order)
				& (stock_entry.purpose == "Material Transfer for Manufacture")
				& (stock_entry.is_return == 0)
				& (stock_entry.docstatus == 1)
			)
		).run(as_dict=True)

		qty = defaultdict(float)
		for row in rows:
			qty[row.original_item or row.item_code] += flt(row.transfer_qty)

		return qty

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

		if args.get("uom") and for_update:
			ret.update(get_uom_details(args.get("item_code"), args.get("uom"), args.get("qty")))

		if self.purpose == "Material Issue":
			ret["expense_account"] = item.get("expense_account") or item_group_defaults.get("expense_account")
		elif self.purpose in ("Subcontracting Delivery", "Subcontracting Return"):
			ret["expense_account"] = frappe.get_cached_value(
				"Company", self.company, "default_expense_account"
			)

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
			erpnext.require_permission("Stock Entry", self.outgoing_stock_entry)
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

		if self.job_card and self.purpose == "Manufacture":
			frappe.throw(
				_(
					"Items of this Stock Entry come from Job Card {0}. Use Record Output on the Job Card instead of Get Items."
				).format(frappe.bold(self.job_card))
			)

		self.check_source_documents_permission()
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
		from erpnext.manufacturing.doctype.work_order.work_order import get_upstream_process_loss

		if self.purpose not in ("Manufacture", "Repack"):
			return

		precision = self.precision("process_loss_qty")
		process_loss_qty = self.get_pending_process_loss_qty()
		if process_loss_qty and flt(self.process_loss_qty, precision) != flt(process_loss_qty, precision):
			self.process_loss_qty = flt(process_loss_qty, precision)

			frappe.msgprint(_("The Process Loss Qty has reset as per job cards Process Loss Qty"), alert=True)

		has_upstream_loss = self.work_order and get_upstream_process_loss(
			frappe.get_doc("Work Order", self.work_order)
		)
		if not self.process_loss_percentage and not self.process_loss_qty and not has_upstream_loss:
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

		if self.docstatus == 1:
			from erpnext.manufacturing.doctype.job_card.job_card import (
				validate_job_card_submitted_for_manufacture,
			)

			validate_job_card_submitted_for_manufacture(job_card)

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
		belongs to one, else the unbooked portion of the cumulative operation loss on the work order."""
		from erpnext.manufacturing.doctype.work_order.work_order import get_upstream_process_loss

		if self.job_card:
			job_card = frappe.get_doc("Job Card", self.job_card)
			return max(flt(job_card.process_loss_qty) - flt(job_card.get_consumed_process_loss()), 0)

		if self.work_order:
			work_order = frappe.get_doc("Work Order", self.work_order)
			return max(get_upstream_process_loss(work_order) - flt(work_order.process_loss_qty), 0)

		return 0

	def check_source_documents_permission(self):
		# @dokos: shared by get_items (purpose handlers) and get_stock_and_rate.
		for doctype, name in (
			("Work Order", self.work_order),
			("BOM", self.bom_no),
			("Stock Entry", self.source_stock_entry),
		):
			if name:
				erpnext.require_permission(doctype, name)

		# The BOM actually read is the Work Order's, not the (client supplied) bom_no.
		if self.work_order and self.pro_doc and self.pro_doc.bom_no:
			erpnext.require_permission("BOM", self.pro_doc.bom_no)

	def set_work_order_details(self):
		if self.work_order:
			# common validations
			if self.pro_doc and not self.pro_doc.track_semi_finished_goods:
				self.bom_no = self.pro_doc.bom_no
			else:
				# invalid work order
				self.work_order = None

	def get_bom_raw_materials(self, qty):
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

		return item_dict

	def validate_against_pick_list(self):
		# @dokos: imported here like stock_entry_handler.material_transfer does (no module-level
		# work_order import in stock_entry.py).
		from erpnext.manufacturing.doctype.work_order.work_order import get_allowed_transfer_qty

		pick_list_items = {d.pick_list_item for d in self.items if d.pick_list_item}
		if not pick_list_items or self.is_return:
			return

		picked_rows = {
			row.name: row
			for row in frappe.get_all(
				"Pick List Item",
				filters={"name": ("in", list(pick_list_items))},
				fields=["name", "item_code", "warehouse", "picked_qty", "transferred_qty"],
			)
		}
		precision = frappe.get_precision("Pick List Item", "transferred_qty")
		transfer_qty = defaultdict(float)
		for d in self.items:
			picked_row = picked_rows.get(d.pick_list_item)
			if not picked_row:
				continue

			# validate_alternative_items checks original_item only for these entries
			is_work_order_alternative = (
				self.work_order
				and self.purpose in WORK_ORDER_ALTERNATIVE_ITEM_PURPOSES
				and d.original_item == picked_row.item_code
			)
			if d.item_code != picked_row.item_code and not is_work_order_alternative:
				frappe.throw(
					_("Row #{0}: Item {1} is not the item {2} picked in {3}.").format(
						d.idx, frappe.bold(d.item_code), frappe.bold(picked_row.item_code), self.pick_list
					)
				)

			if d.s_warehouse and d.s_warehouse != picked_row.warehouse:
				frappe.throw(
					_("Row #{0}: Item {1} was picked from {2}, not {3}.").format(
						d.idx,
						frappe.bold(d.item_code),
						frappe.bold(picked_row.warehouse),
						frappe.bold(d.s_warehouse),
					)
				)

			transfer_qty[d.pick_list_item] += flt(d.transfer_qty)
			transferred_qty = flt(flt(picked_row.transferred_qty) + transfer_qty[d.pick_list_item], precision)
			allowed_qty = flt(
				get_allowed_transfer_qty(picked_row.picked_qty) if self.work_order else picked_row.picked_qty,
				precision,
			)
			if transferred_qty > allowed_qty:
				frappe.throw(
					_("Row #{0}: Item {1} is transferred more than the {2} allowed in {3}.").format(
						d.idx, frappe.bold(d.item_code), allowed_qty, self.pick_list
					)
				)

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

	def update_consumed_qty_in_order(self):
		"""Count the order's consumption again on the transfers left, and block a cancel that leaves some unsupplied."""
		order = self.get(self.subcontract_data.order_field)
		if not (self.purpose == "Send to Subcontractor" and order):
			return

		self.validate_reservation_is_not_consumed(order)
		# one cancel of the order's transfers at a time
		order_doc = frappe.get_doc(self.subcontract_data.order_doctype, order, for_update=True)
		order_doc.set_consumed_qty_in_subcontract_order()
		self.validate_consumed_batches_are_supplied(order_doc)

		item_codes = list({row.item_code for row in self.items})
		net_qty_sent = self.get_net_qty_sent(order, item_codes)
		consumed_qty = get_consumed_qty_by_item(order, item_codes)
		precision = frappe.get_precision(self.subcontract_data.order_supplied_items_field, "consumed_qty")
		for item_code in item_codes:
			qty = flt(consumed_qty.get(item_code, 0) - net_qty_sent.get(item_code, 0), precision)
			if qty > 0:
				frappe.throw(
					_(
						"Cannot cancel: {0} {1} would then supply {2} less of Item {3} than its receipts already consumed and its returns took back."
					).format(self.subcontract_data.order_doctype, order, qty, item_code)
				)

	def validate_consumed_batches_are_supplied(self, order_doc):
		"""The order's other transfers must still supply what its receipts consumed of the batches this entry sent."""
		batches = self.get_batches_sent()
		precision = frappe.get_precision(self.subcontract_data.order_supplied_items_field, "consumed_qty")
		for (item_code, batch_no), qty in order_doc.get("unsupplied_batch_qty", default={}).items():
			qty = flt(qty, precision)
			if batch_no in batches and qty > 0:
				frappe.throw(
					_(
						"Cannot cancel: {0} {1} would then supply {2} less of Batch {3} of Item {4} than its receipts already consumed."
					).format(order_doc.doctype, order_doc.name, qty, batch_no, item_code)
				)

	def get_batches_sent(self):
		"""Batches this entry sent to the supplier."""
		bundles = [row.serial_and_batch_bundle for row in self.items if row.serial_and_batch_bundle]
		return {row.batch_no for row in self.items if row.batch_no} | set(get_batches_from_bundle(bundles))

	def validate_reservation_is_not_consumed(self, order):
		"""Receipts keep the supplier warehouse reservation of this entry they consumed; the cancel cannot move it to another."""
		if frappe.db.exists(
			"Stock Reservation Entry",
			{
				"from_voucher_type": "Stock Entry",
				"from_voucher_no": self.name,
				"docstatus": 1,
				"consumed_qty": (">", 0),
			},
		):
			frappe.throw(
				_(
					"Cannot cancel: receipts of {0} {1} already consumed the stock this entry reserved at the supplier. Cancel those receipts first."
				).format(self.subcontract_data.order_doctype, order)
			)

	def get_net_qty_sent(self, order, item_codes):
		"""Net qty of each item the order's transfers and their returns still supply."""
		se = frappe.qb.DocType("Stock Entry")
		se_detail = frappe.qb.DocType("Stock Entry Detail")
		qty = Case().when(se.is_return == 1, -se_detail.transfer_qty).else_(se_detail.transfer_qty)
		rows = (
			frappe.qb.from_(se)
			.inner_join(se_detail)
			.on(se.name == se_detail.parent)
			.select(se_detail.item_code, Sum(qty))
			.where(
				(se.docstatus == 1)
				& (se[self.subcontract_data.order_field] == order)
				& se_detail.item_code.isin(item_codes)
				& (
					(se.purpose == "Send to Subcontractor")
					| ((se.purpose == "Material Transfer") & (se.is_return == 1))
				)
			)
			.groupby(se_detail.item_code)
		).run()

		return dict(rows)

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

	def get_stock_in_transferred_qty(self):
		rows = [d for d in self.items if d.against_stock_entry and d.ste_detail]
		if not rows:
			return {}, []

		ste_details = [d.ste_detail for d in rows]
		outward_rows = get_outward_rows(ste_details)
		transferred_qty_map = get_transferred_qty_map(ste_details)
		stock_entries = {}
		for d in rows:
			transferred_qty = flt(transferred_qty_map.get(d.ste_detail))
			outward_row = outward_rows.get(d.ste_detail, frappe._dict())
			if d.docstatus == 1 and transferred_qty > flt(outward_row.transfer_qty):
				frappe.throw(
					_("Row {0}: Transferred quantity cannot be greater than the requested quantity.").format(
						d.idx
					)
				)

			stock_entries[(d.against_stock_entry, d.ste_detail)] = transferred_qty

		return stock_entries, ste_details

	def update_transferred_qty(self):
		if self.purpose == "Material Transfer" and self.outgoing_stock_entry:
			stock_entries, stock_entries_child_list = self.get_stock_in_transferred_qty()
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


def is_bundle_resized(row):
	"""The row has a bundle whose total qty is not the row qty."""
	return bool(row.serial_and_batch_bundle) and abs(row.transfer_qty) != abs(
		frappe.get_cached_value("Serial and Batch Bundle", row.serial_and_batch_bundle, "total_qty")
	)


def get_entered_serial_nos_and_batch(row):
	"""Serial nos and batch entered on a row that uses the serial and batch fields."""
	if not row.use_serial_batch_fields:
		return None, None

	serial_nos, batches = get_serial_batch_list_from_item(row)
	return serial_nos or None, batches[0] if batches else None


def is_entered_taken(entered, serial_nos_list, batch_nos_list):
	"""Every entered serial no, or the entered batch, was taken from the reserved entries."""
	serial_nos, batch_no = entered
	if serial_nos:
		return set(serial_nos) <= set(serial_nos_list)
	return batch_no in batch_nos_list


def take_reserved_entries(entries, qty, serial_nos=None, batch_no=None):
	"""Take serial nos and batch qty up to qty from reserved entries, only of serial_nos / batch_no if given."""
	taken_serial_nos, taken_batches = [], frappe._dict()
	precision = frappe.get_precision("Serial and Batch Entry", "qty")
	for entry in entries:
		if flt(qty, precision) <= 0:
			break
		if flt(entry.available, precision) <= 0 or entry.serial_no in taken_serial_nos:
			continue
		if (serial_nos and entry.serial_no not in serial_nos) or (batch_no and entry.batch_no != batch_no):
			continue

		entry_qty = min(entry.available, qty)
		entry.available -= entry_qty
		qty -= entry_qty
		if entry.serial_no:
			taken_serial_nos.append(entry.serial_no)
		if entry.batch_no:
			taken_batches[entry.batch_no] = taken_batches.get(entry.batch_no, 0) + entry_qty

	return taken_serial_nos, taken_batches


def split_by_weights(amount: float, weights: list[float], precision: int) -> list[float]:
	"""`amount` split by `weights`. Rounds the running total, so the shares add up to `amount`
	and a row with no weight gets nothing."""
	shares, previous_total, cumulative_weight = [], 0.0, 0.0
	for weight in weights:
		cumulative_weight += weight
		total = flt(amount * cumulative_weight, precision)
		shares.append(flt(total - previous_total, precision))
		previous_total = total

	return shares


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


def split_by_weights(amount: float, weights: list[float], precision: int) -> list[float]:
	"""`amount` split by `weights`. Rounds the running total, so the shares add up to `amount`
	and a row with no weight gets nothing."""
	shares, previous_total, cumulative_weight = [], 0.0, 0.0
	for weight in weights:
		cumulative_weight += weight
		total = flt(amount * cumulative_weight, precision)
		shares.append(flt(total - previous_total, precision))
		previous_total = total

	return shares


@frappe.whitelist()
def make_stock_in_entry(source_name: str, target_doc: str | dict | Document | None = None):
	qty_precision = frappe.get_precision("Stock Entry Detail", "transfer_qty")

	def get_remaining_transfer_qty(source_doc):
		remaining_qty = flt(source_doc.transfer_qty) - flt(source_doc.transferred_qty)
		return flt(remaining_qty, qty_precision)

	def set_missing_values(source, target):
		target.stock_entry_type = "Material Transfer"
		target.add_to_transit = 0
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
		target_doc.qty = get_remaining_qty_in_row_uom(source_doc)
		map_target_dimensions_to_source(source_doc, target_doc)

	def map_target_dimensions_to_source(source_doc, target_doc):
		# the stock sits in transit with the outward entry's target dimensions,
		# so the end transit entry must take it out from there
		from erpnext.stock.doctype.inventory_dimension.inventory_dimension import get_inventory_dimensions

		for dimension in get_inventory_dimensions():
			fieldname = dimension.source_fieldname
			if fieldname.startswith("to_") or not target_doc.meta.has_field(f"to_{fieldname}"):
				continue

			target_doc.set(fieldname, source_doc.get(f"to_{fieldname}"))
			target_doc.set(f"to_{fieldname}", None)

	def get_remaining_qty_in_row_uom(source_doc):
		remaining_qty = get_remaining_transfer_qty(source_doc)
		conversion_factor = flt(source_doc.conversion_factor)
		qty = flt(
			flt(source_doc.qty) - flt(source_doc.transferred_qty) / conversion_factor,
			source_doc.precision("qty"),
		)
		if flt(qty * conversion_factor, qty_precision) == remaining_qty:
			return qty

		return remaining_qty / conversion_factor

	doclist = get_mapped_doc(
		"Stock Entry",
		source_name,
		{
			"Stock Entry": {
				"doctype": "Stock Entry",
				"field_map": {"name": "outgoing_stock_entry"},
				"validation": {
					"docstatus": ["=", 1],
					"purpose": ["=", "Material Transfer"],
					"add_to_transit": ["=", 1],
				},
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
	if filters.get("purpose") == "Disassemble":
		return query.where(work_order.produced_qty > work_order.disassembled_qty).run()
	return query.where(work_order.qty > work_order.produced_qty).run()


@frappe.whitelist()
def get_work_order_details(work_order: str, company: str, purpose: str | None = None):
	work_order = frappe.get_doc("Work Order", work_order)
	work_order.check_permission("read")

	return {
		"from_bom": 1,
		"bom_no": work_order.bom_no,
		"use_multi_level_bom": work_order.use_multi_level_bom,
		"wip_warehouse": work_order.wip_warehouse,
		"fg_warehouse": work_order.fg_warehouse,
		"fg_completed_qty": get_pending_fg_qty(work_order, purpose),
	}


def get_pending_fg_qty(work_order, purpose):
	"""Default Finished Good Quantity of a new entry of this purpose for the Work Order."""
	if purpose == "Disassemble":
		qty = flt(work_order.produced_qty) - flt(work_order.disassembled_qty)
	elif purpose == "Material Transfer for Manufacture":
		qty = flt(work_order.qty) - flt(work_order.material_transferred_for_manufacturing)
	elif purpose == "Manufacture":
		transferred_qty = (
			0 if work_order.skip_transfer else flt(work_order.material_transferred_for_manufacturing)
		)
		# extra material transferred is no allowance to produce more
		planned_qty = min(transferred_qty or flt(work_order.qty), flt(work_order.qty))
		qty = planned_qty - flt(work_order.produced_qty) - flt(work_order.process_loss_qty)
	else:
		qty = flt(work_order.qty) - flt(work_order.produced_qty)

	return max(flt(qty, work_order.precision("qty")), 0)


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


def uses_sub_assembly_operating_cost(work_order, bom_no):
	return bool(
		bom_no
		and frappe.db.get_single_value(
			"Manufacturing Settings", "set_op_cost_and_secondary_items_from_sub_assemblies"
		)
		and frappe.get_cached_value("Work Order", work_order.name, "use_multi_level_bom")
	)


def get_remaining_operating_cost(work_order=None, bom_no=None):
	remaining_operating_cost = 0
	if work_order:
		if uses_sub_assembly_operating_cost(work_order, bom_no):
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
		bom = frappe.db.get_value("BOM", bom_no, ["base_operating_cost", "quantity"], as_dict=1)
		if bom.quantity:
			remaining_operating_cost = flt(bom.base_operating_cost) / flt(bom.quantity)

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
	stock_uom_by_item = {}
	for key, details in raw_materials.items():
		item_code = key[0] if isinstance(key, tuple) else key
		stock_qty = flt(details.get("qty")) * (flt(details.get("conversion_factor")) or 1)
		stock_qty_by_item[item_code] = stock_qty_by_item.get(item_code, 0.0) + stock_qty
		stock_uom_by_item[item_code] = details.get("stock_uom")

	# a whole number stock UOM is consumed in whole units
	return {
		item_code: ceil_qty_if_uom_has_whole_number(stock_qty, stock_uom_by_item[item_code])
		for item_code, stock_qty in stock_qty_by_item.items()
	}


def ceil_qty_if_uom_has_whole_number(qty, stock_uom):
	if cint(frappe.get_cached_value("UOM", stock_uom, "must_be_whole_number")):
		# rounding to 9 decimals first keeps float noise (0.07 * 100) from adding a unit
		qty = frappe.utils.ceil(flt(qty, 9))

	return qty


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


@frappe.whitelist()  # nosemgrep  (overusing-args: pre-existing signature, resurfaced by the diff scan)
def get_warehouse_details(args: str | dict):
	if isinstance(args, str):
		args = json.loads(args)

	args = frappe._dict(args)

	# Restored explicitly: inherited from get_incoming_rate until it was split into a guarded wrapper
	# and the unguarded _get_incoming_rate this now calls. `select` -- desk roles hold no Item read.
	frappe.has_permission("Item", ptype="select", throw=True)
	frappe.has_permission("Stock Entry", "read", throw=True)
	if args.warehouse:
		check_stock_entry_warehouse_permission(args.warehouse)
	check_company(args.get("company"))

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
			"basic_rate": _get_incoming_rate(args),
		}
	return ret


def check_stock_entry_warehouse_permission(warehouse: str) -> None:
	user_permissions = get_user_permissions()
	company = frappe.get_cached_value("Warehouse", warehouse, "company")
	for doctype, name in (("Warehouse", warehouse), ("Company", company)):
		allowed_docs = get_allowed_docs_for_doctype(user_permissions.get(doctype, []), "Stock Entry")
		if allowed_docs and name not in allowed_docs:
			frappe.throw(_("Not permitted for {0}").format(name), frappe.PermissionError)


@frappe.whitelist()
def validate_sample_quantity(
	item_code: str, sample_quantity: int, qty: float, company: str, batch_no: str | None = None
):
	if cint(qty) < cint(sample_quantity):
		frappe.throw(
			_("Sample quantity {0} cannot be more than received quantity {1}").format(sample_quantity, qty)
		)
	retention_warehouse = get_sample_retention_warehouse(company)
	retainted_qty = 0
	if batch_no:
		retainted_qty = get_batch_qty(batch_no, retention_warehouse, item_code)
	max_retain_qty = frappe.get_value("Item", item_code, "sample_quantity")
	if retainted_qty >= max_retain_qty:
		frappe.msgprint(
			_(
				"Maximum Samples - {0} have already been retained for Batch {1} and Item {2} in Batch {3}."
			).format(retainted_qty, batch_no, item_code, batch_no),
			alert=True,
		)
		sample_quantity = 0
	qty_diff = max_retain_qty - retainted_qty
	if cint(sample_quantity) > cint(qty_diff):
		if batch_no:
			message = _("Maximum Samples - {0} can be retained for Batch {1} and Item {2}.").format(
				max_retain_qty, batch_no, item_code
			)
		else:
			message = _("Maximum Samples - {0} can be retained for Item {1}.").format(
				max_retain_qty, item_code
			)
		frappe.msgprint(message, alert=True)
		sample_quantity = qty_diff
	return sample_quantity


def get_sample_retention_warehouse(company: str) -> str:
	# `company` arrives from whitelisted callers, so it decides which company's stock gets read.
	frappe.has_permission("Company", "read", company, throw=True)

	warehouse = frappe.get_cached_value("Company", company, "sample_retention_warehouse")
	if not warehouse:
		frappe.throw(
			_("Please set {0} in Company {1} to retain samples.").format(
				bold(_("Sample Retention Warehouse")), bold(company)
			),
			title=_("Sample Retention Warehouse Missing"),
		)
	return warehouse


def get_supplied_items(
	subcontract_order, rm_detail_field="sco_rm_detail", subcontract_order_field="subcontracting_order"
):
	fields = [
		"`tabStock Entry Detail`.`transfer_qty`",
		"`tabStock Entry`.`is_return`",
		f"`tabStock Entry Detail`.`{rm_detail_field}`",
		"`tabStock Entry Detail`.`item_code`",
	]

	filters = [
		["Stock Entry", "docstatus", "=", 1],
		["Stock Entry", subcontract_order_field, "=", subcontract_order],
	]

	supplied_item_details = {}
	for row in frappe.get_all("Stock Entry", fields=fields, filters=filters):
		if not row.get(rm_detail_field):
			continue

		key = row.get(rm_detail_field)
		if key not in supplied_item_details:
			supplied_item_details.setdefault(
				key, frappe._dict({"supplied_qty": 0, "returned_qty": 0, "total_supplied_qty": 0})
			)

		supplied_item = supplied_item_details[key]

		if row.is_return:
			supplied_item.returned_qty += row.transfer_qty
		else:
			supplied_item.supplied_qty += row.transfer_qty

		supplied_item.total_supplied_qty = flt(supplied_item.supplied_qty) - flt(supplied_item.returned_qty)

	return supplied_item_details


@frappe.whitelist()
def get_items_from_subcontract_order(source_name, target_doc=None):
	from erpnext.controllers.subcontracting_controller import make_rm_stock_entry

	if isinstance(target_doc, str):
		target_doc = frappe.get_doc(json.loads(target_doc))

	order_doctype = "Purchase Order" if target_doc.purchase_order else "Subcontracting Order"
	target_doc = make_rm_stock_entry(
		subcontract_order=source_name, order_doctype=order_doctype, target_doc=target_doc
	)

	return target_doc


def get_available_materials(work_order, stock_entry_doc=None, job_card=None) -> dict:
	data = get_stock_entry_data(work_order, stock_entry_doc=stock_entry_doc, job_card=job_card)
	is_disassemble = stock_entry_doc and stock_entry_doc.purpose == "Disassemble"

	available_materials = {}
	for row in data:
		key = (row.item_code, row.warehouse)
		if row.purpose != "Material Transfer for Manufacture" or row.is_return:
			key = (row.item_code, row.s_warehouse)

		if is_disassemble:
			key = _get_disassembly_material_key(row)

		key = (*key, None if is_disassemble else (row.original_item or None))

		if (row.purpose == "Material Transfer for Manufacture" and not row.is_return) or (
			is_disassemble and row.purpose == "Manufacture"
		):
			item_data = _get_available_material(available_materials, key, row)
			item_data.qty += row.qty
			if row.batch_no:
				item_data.batch_details[row.batch_no] += row.qty

			elif row.batch_nos:
				for batch_no, qty in row.batch_nos.items():
					item_data.batch_details[batch_no] += abs(qty)

			if row.serial_no:
				item_data.serial_nos.extend(get_serial_nos(row.serial_no))
				item_data.serial_nos.sort()

			elif row.serial_nos:
				item_data.serial_nos.extend(get_serial_nos(row.serial_nos))
				item_data.serial_nos.sort()
		else:
			# Consume raw material qty in case of 'Manufacture' or 'Material Consumption for Manufacture'
			buckets = _get_consumption_buckets(available_materials, key) or [
				_get_available_material(available_materials, key, row)
			]
			available_qty = [bucket.qty for bucket in buckets]
			_deduct_consumed_material(buckets, row)
			if row.purpose != "Material Transfer for Manufacture":
				for bucket, qty in zip(buckets, available_qty, strict=True):
					if bucket.qty != qty:
						bucket.consumed_for[row.name] = flt(row.fg_completed_qty)

	return available_materials


def _get_disassembly_material_key(row):
	"""Components can return to a warehouse other than the one they were consumed from, so they
	match by item. Finished and secondary items match by the warehouse they are in."""
	if row.purpose == "Manufacture":
		is_component = bool(row.s_warehouse)
	else:
		is_component = not row.s_warehouse

	if is_component:
		return (row.item_code, None)
	return (row.item_code, row.s_warehouse or row.warehouse)


def _get_available_material(available_materials, key, row):
	if key not in available_materials:
		available_materials[key] = frappe._dict(
			{
				"item_details": row,
				"batch_details": defaultdict(float),
				"qty": 0,
				"serial_nos": [],
				"consumed_for": {},
			}
		)

	return available_materials[key]


def _get_consumption_buckets(available_materials, key):
	if key[2] and key in available_materials:
		return [available_materials[key]]

	buckets = [available_materials[key]] if key in available_materials else []
	buckets.extend(
		bucket
		for material_key, bucket in available_materials.items()
		if material_key[:2] == key[:2] and material_key != key
	)
	return buckets


def _deduct_consumed_material(buckets, row):
	consumed_qty = flt(row.qty)
	batches = (
		{row.batch_no: flt(row.qty)}
		if row.batch_no
		else {batch_no: abs(flt(qty)) for batch_no, qty in (row.batch_nos or {}).items()}
	)
	for batch_no, batch_qty in batches.items():
		_deduct_consumed_batch_qty(buckets, batch_no, batch_qty)
		consumed_qty -= batch_qty

	for serial_no in get_serial_nos(row.serial_no or row.serial_nos):
		bucket = next((bucket for bucket in buckets if serial_no in bucket.serial_nos), None)
		if not bucket:
			continue

		bucket.serial_nos.remove(serial_no)
		if not batches:
			bucket.qty -= 1
			consumed_qty -= 1

	_deduct_consumed_qty(buckets, consumed_qty)


def _deduct_consumed_qty(buckets, consumed_qty):
	for bucket in buckets[:-1]:
		deducted = min(max(flt(bucket.qty), 0.0), consumed_qty)
		bucket.qty -= deducted
		consumed_qty -= deducted

	buckets[-1].qty -= consumed_qty


def _deduct_consumed_batch_qty(buckets, batch_no, consumed_qty):
	holders = [bucket for bucket in buckets if batch_no in bucket.batch_details] or buckets[-1:]
	for bucket in holders[:-1]:
		deducted = min(max(flt(bucket.batch_details[batch_no]), 0.0), consumed_qty)
		bucket.batch_details[batch_no] -= deducted
		bucket.qty -= deducted
		consumed_qty -= deducted

	holders[-1].batch_details[batch_no] -= consumed_qty
	holders[-1].qty -= consumed_qty


def get_stock_entry_data(work_order, stock_entry_doc=None, job_card=None):
	from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import (
		get_voucher_wise_serial_batch_from_bundle,
	)

	stock_entry = frappe.qb.DocType("Stock Entry")
	stock_entry_detail = frappe.qb.DocType("Stock Entry Detail")

	data = (
		frappe.qb.from_(stock_entry)
		.from_(stock_entry_detail)
		.select(
			stock_entry_detail.item_name,
			stock_entry_detail.original_item,
			stock_entry_detail.item_code,
			stock_entry_detail.transfer_qty.as_("qty"),
			(stock_entry_detail.t_warehouse).as_("warehouse"),
			(stock_entry_detail.s_warehouse).as_("s_warehouse"),
			stock_entry_detail.description,
			stock_entry_detail.stock_uom,
			stock_entry_detail.expense_account,
			stock_entry_detail.cost_center,
			stock_entry_detail.serial_and_batch_bundle,
			stock_entry_detail.batch_no,
			stock_entry_detail.serial_no,
			stock_entry.purpose,
			stock_entry.is_return,
			stock_entry.name,
			stock_entry.fg_completed_qty,
		)
		.where(
			(stock_entry.name == stock_entry_detail.parent)
			& (stock_entry.work_order == work_order)
			& (stock_entry.docstatus == 1)
		)
		.orderby(stock_entry.creation, stock_entry.name, stock_entry_detail.item_code, stock_entry_detail.idx)
	)

	if stock_entry_doc and stock_entry_doc.purpose == "Disassemble":
		data = data.where(
			stock_entry.purpose.isin(
				[
					"Disassemble",
					"Manufacture",
				]
			)
		)

		data = data.where(stock_entry.name != stock_entry_doc.name)
	else:
		data = data.where(
			stock_entry.purpose.isin(
				[
					"Manufacture",
					"Material Consumption for Manufacture",
					"Material Transfer for Manufacture",
				]
			)
		)

		data = data.where(stock_entry_detail.s_warehouse.isnotnull())

	if job_card:
		data = data.where(stock_entry.job_card == job_card)

	data = data.run(as_dict=1)

	if not data:
		return []

	voucher_nos = [row.get("name") for row in data if row.get("name")]
	if voucher_nos:
		bundle_data = get_voucher_wise_serial_batch_from_bundle(voucher_no=voucher_nos)
		for row in data:
			key = (row.item_code, row.warehouse, row.name)
			if row.purpose != "Material Transfer for Manufacture" or row.is_return:
				key = (row.item_code, row.s_warehouse, row.name)

			if stock_entry_doc and stock_entry_doc.purpose == "Disassemble":
				key = (row.item_code, row.s_warehouse or row.warehouse, row.name)

			if bundle_data.get(key):
				row.update(bundle_data.get(key))

	return data


def create_serial_and_batch_bundle(parent_doc, row, child, type_of_transaction=None):
	item_details = frappe.get_cached_value(
		"Item", child.item_code, ["has_serial_no", "has_batch_no"], as_dict=1
	)

	if not (item_details.has_serial_no or item_details.has_batch_no):
		return

	if not type_of_transaction:
		type_of_transaction = "Inward"

	doc = frappe.get_doc(
		{
			"doctype": "Serial and Batch Bundle",
			"voucher_type": "Stock Entry",
			"company": parent_doc.company,
			"item_code": child.item_code,
			"warehouse": child.warehouse,
			"type_of_transaction": type_of_transaction,
			"posting_date": parent_doc.posting_date,
			"posting_time": parent_doc.posting_time,
		}
	)

	precision = frappe.get_precision("Stock Entry Detail", "qty")
	if row.serial_nos and row.batches_to_be_consume:
		doc.has_serial_no = 1
		doc.has_batch_no = 1
		batchwise_serial_nos = get_batchwise_serial_nos(child.item_code, row)
		for batch_no, qty in row.batches_to_be_consume.items():
			while flt(qty, precision) > 0:
				qty -= 1
				doc.append(
					"entries",
					{
						"batch_no": batch_no,
						"serial_no": batchwise_serial_nos.get(batch_no).pop(0),
						"warehouse": row.warehouse,
						"qty": -1,
					},
				)

	elif row.serial_nos:
		doc.has_serial_no = 1
		for serial_no in row.serial_nos:
			doc.append("entries", {"serial_no": serial_no, "warehouse": row.warehouse, "qty": -1})

	elif row.batches_to_be_consume:
		precision = frappe.get_precision("Serial and Batch Entry", "qty")
		doc.has_batch_no = 1
		for batch_no, qty in row.batches_to_be_consume.items():
			if flt(qty, precision) > 0:
				qty = flt(qty, precision)
				doc.append("entries", {"batch_no": batch_no, "warehouse": row.warehouse, "qty": qty * -1})

	if not doc.entries:
		return None

	return doc.insert(ignore_permissions=True).name


def get_batchwise_serial_nos(item_code, row):
	batchwise_serial_nos = {}

	for batch_no in row.batches_to_be_consume:
		serial_nos = frappe.get_all(
			"Serial No",
			filters={"item_code": item_code, "batch_no": batch_no, "name": ("in", row.serial_nos)},
		)

		if serial_nos:
			batchwise_serial_nos[batch_no] = sorted([serial_no.name for serial_no in serial_nos])

	return batchwise_serial_nos


def get_transferred_qty(material_request):
	from pypika import Case

	se = DocType("Stock Entry")
	sed = DocType("Stock Entry Detail")
	completed_qty = Case().when(se.add_to_transit == 1, sed.transferred_qty).else_(sed.transfer_qty)

	query = (
		frappe.qb.from_(sed)
		.inner_join(se)
		.on(se.name == sed.parent)
		.select(
			Sum(sed.transfer_qty).as_("transfer_qty"),
			Sum(completed_qty).as_("transferred_qty"),
		)
		.where((sed.material_request == material_request) & (sed.docstatus == 1))
	).run(as_dict=True)

	return query[0]


def get_previous_operation_output_sn_batch(work_order, item_code, warehouse):
	"""Serial nos / batches that an earlier operation produced for ``item_code`` (a
	semi-finished good) and are still available in ``warehouse`` -- i.e. produced by a
	prior operation's Manufacture entry minus whatever later entries already pulled out
	of that warehouse. Returns an empty result for ordinary raw materials."""
	result = frappe._dict(serial_nos=[], batches=defaultdict(float))
	if not (work_order and item_code and warehouse):
		return result

	if not frappe.db.exists("Work Order Operation", {"parent": work_order, "finished_good": item_code}):
		return result

	item_details = frappe.get_cached_value("Item", item_code, ["has_serial_no", "has_batch_no"], as_dict=1)
	if not item_details or not (item_details.has_serial_no or item_details.has_batch_no):
		return result

	produced = _get_operation_sn_batch(work_order, item_code, warehouse, produced=True)
	consumed = _get_operation_sn_batch(work_order, item_code, warehouse, produced=False)

	for serial_no in produced.serial_nos:
		if serial_no not in consumed.serial_nos:
			result.serial_nos.append(serial_no)

	for batch_no, qty in produced.batches.items():
		available = flt(qty) - flt(consumed.batches.get(batch_no))
		if available > 0:
			result.batches[batch_no] = available

	return result


def _get_operation_sn_batch(work_order, item_code, warehouse, produced=True):
	bundles = _get_operation_bundles(work_order, item_code, warehouse, produced)
	result = frappe._dict(serial_nos=[], batches=defaultdict(float))
	if not bundles:
		return result

	sbe = frappe.qb.DocType("Serial and Batch Entry")
	entries = (
		frappe.qb.from_(sbe)
		.select(sbe.serial_no, sbe.batch_no, sbe.qty)
		.where((sbe.parent.isin(bundles)) & (sbe.is_cancelled == 0))
		.orderby(sbe.parent)
		.orderby(sbe.idx)
	).run(as_dict=True)

	for row in entries:
		if row.serial_no:
			result.serial_nos.append(row.serial_no)
		if row.batch_no:
			result.batches[row.batch_no] += abs(flt(row.qty))

	return result


def _get_operation_bundles(work_order, item_code, warehouse, produced):
	se = frappe.qb.DocType("Stock Entry")
	sed = frappe.qb.DocType("Stock Entry Detail")
	warehouse_field = sed.t_warehouse if produced else sed.s_warehouse

	query = (
		frappe.qb.from_(se)
		.inner_join(sed)
		.on(sed.parent == se.name)
		.select(sed.serial_and_batch_bundle)
		.where(
			(se.work_order == work_order)
			& (se.docstatus == 1)
			& (sed.item_code == item_code)
			& (warehouse_field == warehouse)
			& (sed.serial_and_batch_bundle.isnotnull())
		)
	)
	if produced:
		query = query.where((se.purpose == "Manufacture") & (sed.is_finished_item == 1))

	return [row[0] for row in query.run()]


def _cap_pool_to_qty(pool, qty):
	"""Trim the available serial/batch pool to at most ``qty`` (fill what's available)."""
	serial_nos, batches = [], frappe._dict()
	if pool.serial_nos:
		serial_nos = pool.serial_nos[: cint(qty)]
	elif pool.batches:
		remaining = flt(qty)
		for batch_no, batch_qty in pool.batches.items():
			if remaining <= 0:
				break
			use = min(flt(batch_qty), remaining)
			batches[batch_no] = use
			remaining -= use
	return serial_nos, batches


def set_previous_operation_serial_batch(parent_doc, row):
	"""Auto-pull serial nos / batches produced by a previous operation onto a
	consumption / transfer-out ``row`` of a Stock Entry, filling what is available and
	leaving any shortfall blank for the user. No-op for ordinary raw materials or when
	the row already carries serial/batch."""
	warehouse = row.get("s_warehouse") or row.get("from_warehouse")
	qty = flt(row.get("qty")) * flt(row.get("conversion_factor") or 1)

	if not parent_doc.get("work_order") or not warehouse or qty <= 0:
		return
	if row.get("serial_and_batch_bundle") or row.get("serial_no") or row.get("batch_no"):
		return

	pool = get_previous_operation_output_sn_batch(parent_doc.work_order, row.item_code, warehouse)
	serial_nos, batches = _cap_pool_to_qty(pool, qty)
	if not serial_nos and not batches:
		return

	bundle = SerialBatchCreation(
		{
			"item_code": row.item_code,
			"warehouse": warehouse,
			"posting_datetime": get_combine_datetime(parent_doc.posting_date, parent_doc.posting_time),
			"voucher_type": "Stock Entry",
			"company": parent_doc.company,
			"type_of_transaction": "Outward",
			"qty": flt(qty),
			"serial_nos": serial_nos,
			"batches": batches,
			"do_not_submit": True,
		}
	).make_serial_and_batch_bundle()

	if bundle and bundle.get("name"):
		row.serial_and_batch_bundle = bundle.name
		row.use_serial_batch_fields = 0


@frappe.whitelist()
def get_fg_mapping(stock_entry: str):
	doc = get_stock_entry_for_fg_mapping(stock_entry, "read")

	return {
		"fg_values": get_fg_values(doc.name),
		"raw_materials": get_raw_material_entries(doc.name),
	}


@frappe.whitelist()
def set_fg_mapping(stock_entry: str, mapping: str | dict):
	"""Link raw material serial / batch entries to the finished good serial / batch they went into.

	mapping: {raw material Serial and Batch Entry name: target}, where target is
	{"fg_field": "fg_serial_no" / "fg_batch_no", "value": ...}, or just the value when it is unambiguous
	"""
	doc = get_stock_entry_for_fg_mapping(stock_entry, "write")
	mapping = frappe.parse_json(mapping) or {}
	if not isinstance(mapping, dict):
		frappe.throw(_("Mapping must be a dictionary of raw material entries to finished goods"))

	fg_targets = {(row.fg_field, row.value) for row in get_fg_values(doc.name)}
	if not fg_targets:
		frappe.throw(_("{0} has no serial / batch tracked finished good").format(doc.name))

	# only bundle rows that belong to this entry can be changed: draft rows before submit, and after submit
	# only the rows left unmapped, as auto created bundles get their raw material rows on submit
	# rows are locked after submit, so a mapping saved meanwhile by someone else is seen and reported
	is_submitted = doc.docstatus == 1
	raw_materials = {
		row.name: row
		for row in get_raw_material_entries(doc.name, draft_only=not is_submitted, for_update=is_submitted)
	}

	entries_by_fg_target = defaultdict(list)
	for entry_name, target in mapping.items():
		row = raw_materials.get(entry_name)
		if not row:
			frappe.throw(
				_("Row {0} is not a raw material serial / batch entry of {1}").format(
					frappe.bold(escape_html(cstr(entry_name))), doc.name
				)
			)

		fg_target = get_fg_target(target, fg_targets, doc.name)
		if is_submitted:
			if row.fg_serial_no or row.fg_batch_no:
				frappe.throw(
					_(
						"Raw material {0} is already mapped and can't be changed after {1} is submitted"
					).format(frappe.bold(row.serial_no or row.batch_no), doc.name)
				)

			if not fg_target[1]:
				continue

		entries_by_fg_target[fg_target].append(entry_name)

	sabe = frappe.qb.DocType("Serial and Batch Entry")
	for (fg_field, fg_value), entry_names in entries_by_fg_target.items():
		query = (
			frappe.qb.update(sabe)
			.set(sabe.fg_serial_no, fg_value if fg_field == "fg_serial_no" else None)
			.set(sabe.fg_batch_no, fg_value if fg_field == "fg_batch_no" else None)
			.where(sabe.name.isin(entry_names))
		)

		if is_submitted:
			query = query.where(
				(Coalesce(sabe.fg_serial_no, "") == "") & (Coalesce(sabe.fg_batch_no, "") == "")
			)

		query.run()


def set_fg_mapping_on_submit(doc):
	"""Check the draft mapping and map the remaining raw materials to finished goods, in order.

	Serialized raw materials are spread across the finished goods in proportion to their qty. A batch raw
	material is only mapped when there is a single finished good, otherwise it stays linked to all of them.
	The order based mapping can be turned off in Stock Settings; the mapping entered in draft is always kept.
	"""
	if doc.purpose not in ("Manufacture", "Repack"):
		return

	fg_values = get_fg_values(doc.name)
	fg_targets = [(row.fg_field, row.value) for row in fg_values]
	raw_materials = get_raw_material_entries(doc.name)
	if not fg_targets or not raw_materials:
		return

	# a finished good batch of 3 takes three times the raw material serials of a single finished good serial
	fg_qty = {(row.fg_field, row.value): row.qty or 1 for row in fg_values}

	rows_by_item = defaultdict(list)
	for row in raw_materials:
		target = ("fg_serial_no", row.fg_serial_no) if row.fg_serial_no else ("fg_batch_no", row.fg_batch_no)
		if target[1] and target not in fg_targets:
			frappe.throw(
				_("Raw material {0} is mapped to {1}, which is not a finished good of this entry").format(
					frappe.bold(row.serial_no or row.batch_no), frappe.bold(target[1])
				)
			)

		row.fg_target = target if target[1] else None
		rows_by_item[row.item_code].append(row)

	if not frappe.get_single_value("Stock Settings", "auto_map_raw_materials_to_finished_goods"):
		return

	entries_by_fg_target = defaultdict(list)
	for rows in rows_by_item.values():
		per_fg = get_fg_quotas(len(rows), fg_targets, fg_qty)
		mapped_count = defaultdict(int)
		for row in rows:
			if row.fg_target:
				mapped_count[row.fg_target] += 1

		for row in rows:
			if row.fg_target or (len(fg_targets) > 1 and not row.serial_no):
				continue

			target = next((t for t in fg_targets if mapped_count[t] < per_fg[t]), None)
			if target:
				mapped_count[target] += 1
				entries_by_fg_target[target].append(row.name)

	sabe = frappe.qb.DocType("Serial and Batch Entry")
	for (fg_field, fg_value), entry_names in entries_by_fg_target.items():
		(frappe.qb.update(sabe).set(sabe[fg_field], fg_value).where(sabe.name.isin(entry_names))).run()


def get_fg_quotas(count, fg_targets, fg_qty):
	"""Split count raw materials across the finished goods by their qty, so the quotas add up to count.

	Each finished good gets its whole share, and what is left goes to the largest remainders, the first
	finished good winning a tie.
	"""
	total_qty = sum(fg_qty[target] for target in fg_targets)
	shares = {target: flt(count * fg_qty[target] / total_qty, 6) for target in fg_targets}
	quotas = {target: math.floor(share) for target, share in shares.items()}

	by_remainder = sorted(fg_targets, key=lambda target: shares[target] - quotas[target], reverse=True)
	for target in by_remainder[: count - sum(quotas.values())]:
		quotas[target] += 1

	return quotas


def get_fg_target(target, fg_targets, stock_entry):
	"""Resolve a mapping target to (fg_field, value); (None, None) clears the mapping."""
	if isinstance(target, dict):
		fg_field, value = target.get("fg_field"), target.get("value")
	else:
		fg_field, value = None, target

	if not value:
		return None, None

	matches = [(field, val) for field, val in fg_targets if val == value and fg_field in (None, field)]
	if not matches:
		frappe.throw(
			_("{0} is not a finished good serial / batch produced by {1}").format(
				frappe.bold(escape_html(cstr(value))), stock_entry
			)
		)

	if len(matches) > 1:
		frappe.throw(
			_("{0} is both a finished good serial no and batch no in {1}, please specify which one").format(
				frappe.bold(escape_html(cstr(value))), stock_entry
			)
		)

	return matches[0]


def get_stock_entry_for_fg_mapping(stock_entry, permission_type):
	doc = frappe.get_doc("Stock Entry", stock_entry)
	doc.check_permission(permission_type)
	# changing a submitted entry also needs submit permission, as for any update after submit
	if permission_type == "write" and doc.docstatus == 1:
		doc.check_permission("submit")

	if doc.purpose not in ("Manufacture", "Repack"):
		frappe.throw(_("Finished good mapping is only allowed for Manufacture and Repack entries"))

	# mapped on draft, then fixed on submit; raw materials left unmapped can still be mapped after submit
	if doc.docstatus == 2:
		frappe.throw(_("Finished good mapping can't be changed for a cancelled entry"))

	return doc


def get_fg_values(stock_entry):
	"""Serial nos of serialized finished goods and batch nos of the other batch tracked finished goods."""
	sed = frappe.qb.DocType("Stock Entry Detail")
	sabb = frappe.qb.DocType("Serial and Batch Bundle")
	sabe = frappe.qb.DocType("Serial and Batch Entry")

	fg_entries = (
		frappe.qb.from_(sed)
		.inner_join(sabb)
		.on(sed.serial_and_batch_bundle == sabb.name)
		.inner_join(sabe)
		.on(sabb.name == sabe.parent)
		.select(sed.name.as_("detail_name"), sed.item_code, sabe.serial_no, sabe.batch_no, sabe.qty)
		.where(
			(sed.parent == stock_entry)
			& (sed.is_finished_item == 1)
			& (Coalesce(sed.t_warehouse, "") != "")
			& get_own_bundle_condition(sabb, stock_entry)
		)
		.orderby(sed.idx)
		.orderby(sabe.idx)
	).run(as_dict=True)

	serialized_rows = {row.detail_name for row in fg_entries if row.serial_no}

	fg_values = {}
	for row in fg_entries:
		if row.detail_name in serialized_rows:
			value, fg_field = row.serial_no, "fg_serial_no"
		else:
			value, fg_field = row.batch_no, "fg_batch_no"

		# a serial no and a batch no can share a name, so keep them apart
		if not value:
			continue

		if (fg_field, value) not in fg_values:
			fg_values[(fg_field, value)] = frappe._dict(
				value=value, fg_field=fg_field, item_code=row.item_code, qty=0.0
			)

		fg_values[(fg_field, value)].qty += abs(flt(row.qty))

	return list(fg_values.values())


def get_raw_material_entries(stock_entry, draft_only=False, for_update=False):
	sed = frappe.qb.DocType("Stock Entry Detail")
	sabb = frappe.qb.DocType("Serial and Batch Bundle")
	sabe = frappe.qb.DocType("Serial and Batch Entry")

	query = (
		frappe.qb.from_(sed)
		.inner_join(sabb)
		.on(sed.serial_and_batch_bundle == sabb.name)
		.inner_join(sabe)
		.on(sabb.name == sabe.parent)
		.select(
			sabe.name,
			sed.item_code,
			sed.item_name,
			sabe.serial_no,
			sabe.batch_no,
			sabe.qty,
			sabe.fg_serial_no,
			sabe.fg_batch_no,
		)
		.where(
			(sed.parent == stock_entry)
			& (sed.is_finished_item == 0)
			& (Coalesce(sed.s_warehouse, "") != "")
			& (Coalesce(sed.t_warehouse, "") == "")
			& get_own_bundle_condition(sabb, stock_entry)
		)
		.orderby(sed.idx)
		.orderby(sabe.idx)
	)

	if draft_only:
		query = query.where((sabb.docstatus == 0) & (sabe.docstatus == 0))

	if for_update:
		query = query.for_update()

	return query.run(as_dict=True)


def get_own_bundle_condition(sabb, stock_entry):
	"""Bundles of this stock entry; a draft bundle is linked to its voucher only when the voucher is saved."""
	return (sabb.voucher_type == "Stock Entry") & (Coalesce(sabb.voucher_no, "").isin(["", stock_entry]))


def get_consumed_qty_by_item(order, item_codes):
	"""Qty of each item the order's subcontracting receipts consumed, net of their returns."""
	supplied_item = frappe.qb.DocType("Subcontracting Receipt Supplied Item")
	receipt_item = frappe.qb.DocType("Subcontracting Receipt Item")
	rows = (
		frappe.qb.from_(supplied_item)
		.inner_join(receipt_item)
		.on(receipt_item.name == supplied_item.reference_name)
		.select(supplied_item.rm_item_code, Sum(supplied_item.consumed_qty))
		.where(
			(supplied_item.docstatus == 1)
			& (receipt_item.subcontracting_order == order)
			& supplied_item.rm_item_code.isin(item_codes)
		)
		.groupby(supplied_item.rm_item_code)
	).run()

	return dict(rows)
