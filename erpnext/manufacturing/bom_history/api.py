# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe

from erpnext.manufacturing.bom_history.bom_history import BOMHistory
from erpnext.manufacturing.bom_history.changes import get_bom_changes
from erpnext.manufacturing.bom_history.child_boms import ChildBOMTree
from erpnext.manufacturing.bom_history.design_history import DesignHistory


@frappe.whitelist()
def get_bom_history(bom: str) -> dict:
	frappe.has_permission("BOM", "read", doc=bom, throw=True)
	history = BOMHistory(bom)
	return {
		"events": history.get_events(),
		"child_boms": ChildBOMTree(bom).get(),
		"changes": get_bom_changes(bom, history.bom.bom_creator),
	}


@frappe.whitelist()
def get_design_history(bom_creator: str) -> dict:
	frappe.has_permission("BOM Creator", "read", doc=bom_creator, throw=True)
	return DesignHistory(bom_creator).get()
