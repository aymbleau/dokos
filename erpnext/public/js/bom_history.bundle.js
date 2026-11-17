import { BOMSidebarHistory } from "./bom_history/bom_sidebar";
import { DesignHistoryView } from "./bom_history/design_history";
import { render_timeline } from "./bom_history/timeline";

frappe.provide("erpnext.manufacturing");

erpnext.manufacturing.BOMSidebarHistory = BOMSidebarHistory;
erpnext.manufacturing.DesignHistoryView = DesignHistoryView;
erpnext.manufacturing.render_bom_timeline = render_timeline;
