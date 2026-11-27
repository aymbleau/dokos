import "./utils";
import "./stock_reservation";
import "./queries";
import "./sms_manager";
import "./utils/party";
import "./utils/draft_link_guard";
import "./utils/record_payment_dialog";
import "./controllers/stock_controller";
import "./utils/serial_no_batch_selector";
import "./utils/serial_batch_inline_editor";
import "./payment/payments";
import "./templates/visual_plant_floor_template.html";
import "./plant_floor_visual/visual_plant";
import "./templates/shop_floor_template.html";
import "./shop_floor/shop_floor";
import "./controllers/taxes_and_totals";
import "./controllers/transaction";
import "./controllers/quality_inspection_dialog";
import "./templates/item_selector.html";
import "./templates/booking_credit_dashboard.html";
import "./utils/item_selector";
import "./utils/item_catalog";
import "./help_links";
import "./sidebar_banners";
import "./templates/item_quick_entry.html";
import "./utils/contact_address_quick_entry";
import "./utils/customer_quick_entry";
import "./utils/supplier_quick_entry";
import "./utils/item_quick_entry";
// @dokos: Event Slot Booking quick entry (bookings app doctype, wired from erpnext).
// PR #58839 pasted its new item_quick_entry import ON this line instead of appending.
import "./utils/event_slot_booking_quick_entry"; // @dokos
import "./call_popup/call_popup";
import "./utils/dimension_tree_filter";
import "./utils/ledger_preview.js";
import "./utils/payment_ledger.js";
import "./utils/unreconcile.js";
import "./utils/item_close";
import "./utils/barcode_scanner";
import "./telephony";
import "./templates/call_link.html";
import "./bulk_transaction_processing";
import "./utils/crm_activities";
import "./templates/crm_activities.html";
import "./templates/crm_notes.html";
import "./controllers/accounts.js";
import "./utils/landed_taxes_and_charges_common.js";
import "./utils/sales_common.js";
import "./controllers/buying.js";
import "./financial_statements.js";
import "./projects/pm/ProjectManagementView.js";
import "./sales_trends_filters.js";
import "./purchase_trends_filters.js";
import "./stock_balance_report.js";
import "./subcontracting_inward_report_filters.js";
// @dokos: dokos entry points below — upstream ports append at the tail and have
// overwritten this block three times (PR #56309, PR #59321, PR #59395); keep new upstream
// imports above.
import "./utils/dokos_ui.js"; // @dokos: erpnext.dokos.ui façade — must load before every component below
import "./controllers/taxes_table_ui.js"; // @dokos
import "./utils/item_pricing_dashboard.js"; // @dokos
import "./utils/party_item_manager.js"; // @dokos
import "./controllers/down_payments.js"; // @dokos
import "./accounts/quick_payment_panel.js"; // @dokos
// @dokos: keep these 5 entry-point imports — PR #56309 (naming series → framework) dropped them
// alongside the legitimate removal of the naming_series entry, orphaning the bundled features.
import "./accounts/payment_request_panel.js"; // @dokos
import "./accounts/payment_collection.js"; // @dokos
import "./stock/supply_coverage.js"; // @dokos
import "./utils/receipt_dialog.js"; // @dokos

// import { sum } from 'frappe/public/utils/util.js'
