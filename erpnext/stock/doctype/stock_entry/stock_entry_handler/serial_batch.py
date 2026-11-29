from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, nowdate

from erpnext.manufacturing.doctype.bom.bom import get_backflush_based_on
from erpnext.stock.serial_batch_bundle import (
	SerialBatchCreation,
	get_serial_batch_list_from_item,
	get_serial_or_batch_items,
)
from erpnext.stock.utils import get_combine_datetime

from .base import BaseStockEntry


class StockEntrySABB(BaseStockEntry):
	def make_serial_and_batch_bundle_for_outward(self):
		serial_or_batch_items = get_serial_or_batch_items(self.doc.items)
		if not serial_or_batch_items:
			return

		serial_nos, batch_nos = self.get_serial_batch_fields_for_subcontracting_inward()
		already_picked_serial_nos = []
		already_picked_batches = frappe._dict()

		for row in self.doc.items:
			if row.use_serial_batch_fields or not row.s_warehouse:
				continue
			if row.item_code not in serial_or_batch_items:
				continue

			bundle_doc = self._create_or_update_bundle_for_row(
				row, serial_nos, batch_nos, already_picked_serial_nos, already_picked_batches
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

	def _create_or_update_bundle_for_row(
		self, row, serial_nos, batch_nos, already_picked_serial_nos, already_picked_batches
	):
		if is_bundle_resized(row):
			return SerialBatchCreation(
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

		if not row.serial_and_batch_bundle and frappe.get_single_value(
			"Stock Settings", "auto_create_serial_and_batch_bundle_for_outward"
		):
			return SerialBatchCreation(
				{
					"item_code": row.item_code,
					"warehouse": row.s_warehouse,
					"posting_datetime": get_combine_datetime(self.doc.posting_date, self.doc.posting_time),
					"voucher_type": self.doc.doctype,
					"voucher_detail_no": row.name,
					"qty": row.transfer_qty * -1,
					"ignore_serial_nos": already_picked_serial_nos,
					"already_picked_batches": already_picked_batches,
					"type_of_transaction": "Outward",
					"company": self.doc.company,
					"do_not_submit": True,
				}
			).make_serial_and_batch_bundle(
				serial_nos=serial_nos.get(row.name), batch_nos=batch_nos.get(row.name)
			)

		return None

	def get_serial_nos_and_batches_from_sres(self, scio_detail, only_pending=True):
		serial_nos, batch_nos = [], frappe._dict()

		table = frappe.qb.DocType("Stock Reservation Entry")
		child_table = frappe.qb.DocType("Serial and Batch Entry")
		query = (
			frappe.qb.from_(table)
			.join(child_table)
			.on(table.name == child_table.parent)
			.select(child_table.serial_no, child_table.batch_no, child_table.qty, child_table.delivered_qty)
			.where((table.docstatus == 1) & (table.voucher_detail_no == scio_detail))
		)

		if only_pending:
			query = query.where(child_table.qty != child_table.delivered_qty)
		else:
			query = query.where(child_table.delivered_qty > 0)

		for d in query.run(as_dict=True):
			if d.serial_no and d.serial_no not in serial_nos:
				serial_nos.append(d.serial_no)
			# @dokos: twin of SubcontractingInwardController.get_serial_nos_and_batches_from_sres;
			# this copy builds the bundle, so it must also sum only the pending batch qty (#60482)
			if d.batch_no:
				qty = d.qty - d.delivered_qty if only_pending else d.qty
				batch_nos[d.batch_no] = batch_nos.get(d.batch_no, 0) + qty

		return serial_nos, batch_nos

	def get_serial_batch_fields_for_subcontracting_inward(self):
		serial_nos, batch_nos = frappe._dict(), frappe._dict()
		if self.doc.purpose not in [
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
			for row in self.doc.items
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
		scio_details = list({row.scio_detail for row in self.doc.items if row.scio_detail})
		if not scio_details:
			return reserved

		table = frappe.qb.DocType("Stock Reservation Entry")
		child_table = frappe.qb.DocType("Serial and Batch Entry")
		only_pending = self.doc.purpose != "Subcontracting Return"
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
			for row in self.doc.items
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

	def get_available_reserved_materials(self):
		from erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry import (
			get_reserved_materials,
		)

		voucher_no = self.doc.work_order or self.doc.subcontracting_order
		reserved_entries = get_reserved_materials(voucher_no)
		if not reserved_entries:
			return {}

		itemwise_serial_batch_qty = frappe._dict()

		for d in reserved_entries:
			key = (d.item_code, d.warehouse)
			if key not in itemwise_serial_batch_qty:
				itemwise_serial_batch_qty[key] = frappe._dict(
					{
						"serial_no": [],
						"batch_no": defaultdict(float),
						"batchwise_sn": defaultdict(list),
					}
				)

			details = itemwise_serial_batch_qty[key]
			if d.batch_no:
				details.batch_no[d.batch_no] += d.qty
				if d.serial_no:
					details.batchwise_sn[d.batch_no].extend(d.serial_no.split("\n"))
			elif d.serial_no:
				details.serial_no.append(d.serial_no)

		return itemwise_serial_batch_qty

	def set_serial_batch_based_on_reservation(self):
		if self.doc.work_order and frappe.get_cached_value(
			"Work Order", self.doc.work_order, "reserve_stock"
		):
			skip_transfer = frappe.get_cached_value("Work Order", self.doc.work_order, "skip_transfer")
			backflush_based_on = get_backflush_based_on(self.doc.bom_no)

			if (
				self.doc.purpose not in ["Material Transfer for Manufacture"]
				and backflush_based_on != "BOM"
				and not skip_transfer
			):
				return

		reservation_entries = self.get_available_reserved_materials()
		if not reservation_entries:
			return

		new_items_to_add = []
		for d in self.doc.items:
			if d.serial_and_batch_bundle or d.serial_no or d.batch_no:
				continue

			key = (d.item_code, d.s_warehouse)
			if details := reservation_entries.get(key):
				self._apply_batch_reservation_to_item(d, details, new_items_to_add)
				d.use_serial_batch_fields = 1

		for new_row in new_items_to_add:
			self.doc.append("items", new_row)

		self._sort_and_reindex_items()

	def _apply_batch_reservation_to_item(self, d, details, new_items_to_add):
		original_qty = d.qty
		if batches := details.get("batch_no"):
			original_qty = self._distribute_batches_to_item(
				d, batches, details, new_items_to_add, original_qty
			)
		if details.get("serial_no"):
			d.serial_no = "\n".join(details.get("serial_no")[: cint(d.qty)])

	def _distribute_batches_to_item(self, d, batches, details, new_items_to_add, original_qty):
		# upstream #59755: cap each batch at the qty still to allocate, and split the
		# unallocated remainder of an already-batched row into a row without a batch
		for batch_no, qty in batches.items():
			if original_qty <= 0:
				break
			if qty <= 0:
				continue

			qty = min(qty, original_qty)
			if d.batch_no:
				new_row = frappe.copy_doc(d)
				# @dokos: the parent row is flagged only after the batch split.
				new_row.update({"name": None, "use_serial_batch_fields": 1})
				self._assign_reserved_batch(new_row, batches, details, batch_no, qty)
				new_items_to_add.append(new_row)
			else:
				self._assign_reserved_batch(d, batches, details, batch_no, qty)

			original_qty -= qty

		if original_qty > 0 and d.batch_no:
			new_row = frappe.copy_doc(d)
			new_row.update({"name": None, "batch_no": None, "serial_no": None, "qty": original_qty})
			new_items_to_add.append(new_row)

		return original_qty

	@staticmethod
	def _assign_reserved_batch(row, batches, details, batch_no, qty):
		row.batch_no = batch_no
		row.qty = qty
		batches[batch_no] -= qty
		if details.get("batchwise_sn"):
			row.serial_no = "\n".join(details.get("batchwise_sn")[batch_no][: cint(qty)])

	def _sort_and_reindex_items(self):
		sorted_items = sorted(self.doc.items, key=lambda x: x.item_code)
		if self.doc.purpose == "Manufacture":
			# ensure finished item at last
			sorted_items = sorted(sorted_items, key=lambda x: cstr(x.t_warehouse))

		for idx, row in enumerate(sorted_items, start=1):
			row.idx = idx

		self.doc.set("items", sorted_items)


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


def create_serial_and_batch_bundle(parent_doc, row, child, type_of_transaction=None):
	item_details = frappe.get_cached_value(
		"Item", child.item_code, ["has_serial_no", "has_batch_no"], as_dict=1
	)
	if not (item_details.has_serial_no or item_details.has_batch_no):
		return
	doc = _make_bundle_doc(parent_doc, child, type_of_transaction or "Inward")
	_populate_bundle_entries(doc, row, child)
	if not doc.entries:
		return None
	return doc.insert(ignore_permissions=True).name


def _make_bundle_doc(parent_doc, child, type_of_transaction):
	return frappe.get_doc(
		{
			"doctype": "Serial and Batch Bundle",
			"voucher_type": "Stock Entry",
			# @dokos: finished-good bundle creation lives in the purpose handler.
			"company": parent_doc.company,
			"item_code": child.item_code,
			"warehouse": child.warehouse,
			"type_of_transaction": type_of_transaction,
			"posting_date": parent_doc.posting_date,
			"posting_time": parent_doc.posting_time,
		}
	)


def _populate_bundle_entries(doc, row, child):
	precision = frappe.get_precision("Stock Entry Detail", "qty")
	if row.serial_nos and row.batches_to_be_consume:
		_append_serial_batch_entries(doc, row, child, precision)
	elif row.serial_nos:
		doc.has_serial_no = 1
		for serial_no in row.serial_nos:
			doc.append("entries", {"serial_no": serial_no, "warehouse": row.warehouse, "qty": -1})
	elif row.batches_to_be_consume:
		_append_batch_entries(doc, row)


def _append_serial_batch_entries(doc, row, child, precision):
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


def _append_batch_entries(doc, row):
	precision = frappe.get_precision("Serial and Batch Entry", "qty")
	doc.has_batch_no = 1
	for batch_no, qty in row.batches_to_be_consume.items():
		if flt(qty, precision) > 0:
			doc.append(
				"entries", {"batch_no": batch_no, "warehouse": row.warehouse, "qty": flt(qty, precision) * -1}
			)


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


@frappe.whitelist()
def get_expired_batch_items():
	frappe.has_permission("Batch", "read", throw=True)
	expired_batches = get_expired_batches()
	if not expired_batches:
		return []

	rows = _enrich_expired_batches_with_stock(expired_batches)
	permitted_warehouses = set(
		frappe.get_list(
			"Warehouse", filters={"name": ("in", list({row.warehouse for row in rows}))}, pluck="name"
		)
	)
	return [row for row in rows if row.warehouse in permitted_warehouses]


def _enrich_expired_batches_with_stock(expired_batches):
	from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import get_auto_batch_nos

	expired_batches_stock = get_auto_batch_nos(
		frappe._dict({"batch_no": list(expired_batches.keys()), "for_stock_levels": True})
	)
	for row in expired_batches_stock:
		row.update(expired_batches.get(row.batch_no))
	return expired_batches_stock


def get_expired_batches():
	data = frappe.get_list(
		"Batch",
		# @dokos: upstream #65145 lands in stock_entry.py; here it lives in the handler package.
		# get_available_batches(for_stock_levels=True) now counts disabled batches, so they must be
		# excluded here or the "expired batches" dialog lists disabled ones.
		filters=[["expiry_date", "<", nowdate()], ["expiry_date", "is", "set"], ["disabled", "=", 0]],
		fields=["item", "name as batch_no", "stock_uom"],
		limit_page_length=0,
	)

	if not data:
		return []

	expired_batches = frappe._dict()
	for row in data:
		expired_batches[row.batch_no] = row

	return expired_batches
