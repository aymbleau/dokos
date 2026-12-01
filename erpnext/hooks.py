from frappe import N_

app_name = "erpnext"
app_title = "Dokos"
app_publisher = "Dokos SAS"
app_description = """ERP made simple"""
app_email = "hello@dokos.io"
app_license = "GNU General Public License (v3)"
source_link = "https://gitlab.com/dokos/dokos"  # @dokos: dokos repo, not upstream frappe/erpnext (workspace exports run on a stock instance re-clobber this)
app_logo_url = "/assets/erpnext/images/dokos_logo.svg"  # @dokos: dokos logo (erpnext-logo.svg does not exist in this fork)
app_home = "/desk/home"

develop_version = "6.x.x-develop"
# `payments` is an *optional* integration, not a requirement: ERPNext installs and runs without it,
# and wires itself up automatically when it is present. Every `payments` import in erpnext is
# therefore lazy and guarded — see erpnext/tests/test_optional_payments.py.

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": "/assets/erpnext/images/dokos_logo.svg",  # @dokos: erpnext-logo.svg does not exist in this fork
		"title": app_title,
		"route": app_home,
		# @dokos: marked for extraction; frappe.apps.get_apps translates it
		"setup_wizard_text": N_("Let's give your business a home."),
		"has_permission": "erpnext.check_app_permission",
		"sequence_id": 1,
	}
]

# Modules that are only accessible via code and not via the UI. These modules are not shown in the sidebar or in the modules list.
code_only_modules = {
	# Integrations and Utilities are a handful of settings and tools each, so they sit in the Setup
	# sidebar with the rest of the configuration rather than taking two places in the dock.
	"ERPNext Integrations": ["Setup"],
	"Utilities": ["Setup"],
	"Telephony": ["Setup"],
	# Its one doctype, Communication Medium, describes how a call reaches someone, so it sits in
	# the Integrations section beside the call settings rather than in a shell of its own.
	"Communication": ["Setup"],
	"EDI": ["Setup"],
	"Bulk Transaction": ["Setup"],
	# Subcontracting is sending work out to be manufactured, so its orders and receipts live in the
	# Manufacturing sidebar.
	"Subcontracting": ["Manufacturing"],
	# Its records are country-specific tax settings and returns, so they sit with the rest of the
	# tax setup and reports in Accounts.
	"Regional": ["Accounts"],
	# Maintenance schedules and visits are after-sales upkeep of what was sold, so they live in a
	# Maintenance section of the Quality sidebar.
	"Maintenance": ["Quality Management"],
}

develop_version = "17.x.x-develop"

app_include_js = "erpnext.bundle.js"
app_include_css = "erpnext.bundle.css"
web_include_css = "erpnext-web.bundle.css"
email_css = "email_erpnext.bundle.css"

app_include_icons = [
	"/assets/erpnext/icons/pos-icons.svg",
	"/assets/erpnext/icons/module-icons.svg",
]

web_include_icons = [
	"/assets/erpnext/icons/pos-icons.svg",
]

doctype_js = {
	"Address": "public/js/address.js",
	"Customer": [
		"public/js/party_overview.js",
		"public/js/customer_overview.js",
		"public/js/party_items.js",
	],
	"Supplier": [
		"public/js/party_overview.js",
		"public/js/supplier_overview.js",
		"public/js/party_items.js",
	],
	"Sales Order": "public/js/sales_order_proforma.js",  # @dokos
	# @dokos: the _ui façade must load FIRST — the overlay calls erpnext.dokos.je_ui at render
	# time. It is a separate file so the overlay stays byte-identical across branches; only the
	# façade changes when the host framework does (v5-dev ships no Espresso components).
	"Journal Entry": [
		"public/js/accounts/journal_entry_ledger_ui.js",
		"public/js/accounts/journal_entry_ledger.js",
	],
	# @dokos: same façade-first ordering as Journal Entry — the wizard calls erpnext.dokos.pe_ui
	# at render time, so the primitives must be defined before it loads.
	"Payment Entry": [
		"public/js/accounts/payment_entry_wizard_ui.js",
		"public/js/accounts/payment_entry_wizard.js",
	],
	"Communication": "public/js/communication.js",
	"Newsletter": "public/js/newsletter.js",
	"Payment Gateway": "public/js/payment_gateway.js",
	"Contact": "public/js/contact.js",
	"Work Order": "public/js/manufacturing/work_order_operator_dashboard.js",  # @dokos
	# @dokos: Payment Order progress strip, checks and bank actions; "Create > Payment Order"
	"Payment Order": "accounts/doctype/payment_order/payment_order_dokos.js",
	# @dokos: "Create > Trade Bill" on both invoices
	"Purchase Invoice": [
		"accounts/doctype/purchase_invoice/purchase_invoice_dokos.js",
		"public/js/accounts/trade_bill_from_invoice.js",
	],
	"Sales Invoice": "public/js/accounts/trade_bill_from_invoice.js",  # @dokos
	"France Tax Declaration Preparation": "public/js/regional/france/declaration_controls.js",  # @dokos
	"France Intra-EU Declaration": "public/js/regional/france/declaration_controls.js",  # @dokos
	"Customize Form": "public/js/customize_form_precision.js",  # @dokos: precision mismatch warning
}
# @dokos: VIES check on the Customer form, appended so that the upstream "Customer" entry stays as it is.
# The upstream entry is a string or a list (a list since PR #60554): flatten it, because the framework
# reads each hook value as a list of paths and fails on a nested list (408bcf4bc70).
_customer_js = doctype_js["Customer"]  # @dokos
doctype_js["Customer"] = [  # @dokos
	*(_customer_js if isinstance(_customer_js, list) else [_customer_js]),
	"public/js/regional/france/customer_vies.js",
]
doctype_list_js = {
	"Code List": [
		"edi/doctype/code_list/code_list_import.js",
	],
	"Common Code": [
		"edi/doctype/code_list/code_list_import.js",
	],
	# @dokos: "Pay selected" → draft Payment Order
	"Purchase Invoice": "accounts/doctype/purchase_invoice/purchase_invoice_list_dokos.js",
}

doctype_css = {
	"Event": "public/css/event.css",
	"France Tax Declaration Preparation": "public/js/regional/france/declaration_controls.css",  # @dokos
	"France Intra-EU Declaration": "public/js/regional/france/declaration_controls.css",  # @dokos
}

page_js = {"print": "public/js/print.js"}

extend_doctype_class = {"Address": "erpnext.accounts.custom.address.ERPNextAddress"}

override_whitelisted_methods = {
	"frappe.www.contact.send_message": "erpnext.templates.utils.send_message",
	"erpnext.accounts.doctype.accounting_dimension.accounting_dimension.get_dimensions": "erpnext.accounts.doctype.accounting_dimension.accounting_dimension.get_dimensions_for_user",
	# @dokos: inviting a contact as user makes them a portal user of its customer
	"frappe.contacts.doctype.contact.contact.invite_user": "erpnext.portal.contact_invitation.invite_user",
}

welcome_email = "erpnext.setup.utils.welcome_email"

# setup wizard
setup_wizard_requires = "assets/erpnext/js/setup_wizard.js"
setup_wizard_stages = "erpnext.setup.setup_wizard.setup_wizard.get_setup_stages"

before_install = [  # @dokos
	"erpnext.setup.install.check_frappe_version",
]

after_install = "erpnext.setup.install.after_install"

# @dokos: one list for both hooks. A second `after_migrate = ...` line replaces the first one without
# an error. The Pappers hook re-anchors the "Public Information" tab on Customer/Supplier after every
# migrate; without it, the tab merges into a standard tab on affected installs.
after_migrate = [  # @dokos
	"erpnext.regional.france.pappers.api.after_migrate",  # @dokos
	"erpnext.setup.doctype.territory.territory.restrict_customer_territory_permissions",
]

after_app_install = "erpnext.setup.install.after_app_install"
after_app_uninstall = "erpnext.setup.install.after_app_uninstall"

# patches that must stop the migration when they fail, even with `bench migrate --skip-failing`
never_skip_patches = [
	"erpnext.patches.v16_0.update_serial_batch_entries",
	"erpnext.patches.v16_0.move_sub_assembly_rate_setting_to_bom_item",
]

# @dokos: forms that get a "Receipts" drawer (apps append their own doctypes).
receipt_drawer_doctypes = [
	"Bank Transaction",
	"Payment Entry",
	"Sales Invoice",
	"Purchase Invoice",
	"Journal Entry",
]

# @dokos: called as method(bank_transaction, file) when a receipt is uploaded for a bank transaction
bank_transaction_receipt_received = []

boot_session = "erpnext.startup.boot.boot_session"
notification_config = "erpnext.startup.notifications.get_notification_config"
get_help_messages = "erpnext.utilities.activation.get_help_messages"
filters_config = "erpnext.startup.filters.get_filters_config"
additional_print_settings = "erpnext.controllers.print_settings.get_print_settings"

# @dokos: the "Needs action" count beside the Payments link
sidebar_item_counts = {
	"Page": {
		"payments-hub": "erpnext.accounts.payments_hub.needs_action.get_sidebar_count",
	},
}

treeviews = [
	"Account",
	"Cost Center",
	"Warehouse",
	"Item Group",
	"Customer Group",
	"Supplier Group",
	"Sales Person",
	"Territory",
	"Supplier Group",
	"Bank Transaction Category",  # @dokos
]

jinja = {
	"methods": [
		"erpnext.stock.serial_batch_bundle.get_serial_or_batch_nos",
		"erpnext.setup.doctype.email_digest.digest_email.render_digest_email",  # @dokos
		"erpnext.setup.doctype.email_digest.digest_email.get_digest_facts",  # @dokos
	],
	"filters": [
		"frappe.contacts.doctype.address.address.get_condensed_address",
	],
}

webform_list_context = "erpnext.controllers.website_list_for_contact.get_webform_list_context"

calendars = [
	"Task",
	"Work Order",
	"Sales Order",
	"Holiday List",
	"Event Slot",
	"Event Slot Booking",
	"ToDo",
]

fullcalendar_scheduler_licence_key = "GPL-My-Project-Is-Open-Source"

standard_help_items = [
	{
		"item_label": "Documentation",
		"item_type": "Route",
		"route": "https://doc.dokos.io",
		"is_standard": 1,
	},
	{
		"item_label": "Community",
		"item_type": "Route",
		"route": "https://community.dokos.io",
		"is_standard": 1,
	},
	{
		"item_label": "Report an issue",
		"item_type": "Route",
		"route": "https://gitlab.com/dokos/dokos/issues",
		"is_standard": 1,
	},
]

website_generators = ["BOM", "Sales Partner"]

website_context = {
	"favicon": "/assets/erpnext/images/favicon.png",
	"splash_image": "/assets/erpnext/images/dokos_logo.svg",
}

# nosemgrep
website_route_rules = [
	{"from_route": "/orders", "to_route": "Sales Order"},
	{
		"from_route": "/orders/<path:name>",
		"to_route": "order",
		"defaults": {"doctype": "Sales Order", "parents": [{"label": "Orders", "route": "orders"}]},
	},
	{"from_route": "/invoices", "to_route": "Sales Invoice"},
	{
		"from_route": "/invoices/<path:name>",
		"to_route": "order",
		"defaults": {
			"doctype": "Sales Invoice",
			"parents": [{"label": "Invoices", "route": "invoices"}],
		},
	},
	{"from_route": "/supplier-quotations", "to_route": "Supplier Quotation"},
	{
		"from_route": "/supplier-quotations/<path:name>",
		"to_route": "order",
		"defaults": {
			"doctype": "Supplier Quotation",
			"parents": [{"label": "Supplier Quotation", "route": "supplier-quotations"}],
		},
	},
	{"from_route": "/purchase-orders", "to_route": "Purchase Order"},
	{
		"from_route": "/purchase-orders/<path:name>",
		"to_route": "order",
		"defaults": {
			"doctype": "Purchase Order",
			"parents": [{"label": "Purchase Order", "route": "purchase-orders"}],
		},
	},
	{
		"from_route": "/purchase-orders/<path:name>",
		"to_route": "order",
		"defaults": {
			"doctype": "Purchase Order",
			"parents": [{"label": "Purchase Order", "route": "purchase-orders"}],
		},
	},
	{"from_route": "/purchase-invoices", "to_route": "Purchase Invoice"},
	{
		"from_route": "/purchase-invoices/<path:name>",
		"to_route": "order",
		"defaults": {
			"doctype": "Purchase Invoice",
			"parents": [{"label": "Purchase Invoice", "route": "purchase-invoices"}],
		},
	},
	{"from_route": "/quotations", "to_route": "Quotation"},
	{
		"from_route": "/quotations/<path:name>",
		"to_route": "order",
		"defaults": {
			"doctype": "Quotation",
			"parents": [{"label": "Quotations", "route": "quotations"}],
		},
	},
	{"from_route": "/shipments", "to_route": "Delivery Note"},
	{
		"from_route": "/shipments/<path:name>",
		"to_route": "order",
		"defaults": {
			"doctype": "Delivery Note",
			"parents": [{"label": "Shipments", "route": "shipments"}],
		},
	},
	{"from_route": "/rfq", "to_route": "Request for Quotation"},
	{
		"from_route": "/rfq/<path:name>",
		"to_route": "rfq",
		"defaults": {
			"doctype": "Request for Quotation",
			"parents": [{"label": "Request for Quotation", "route": "rfq"}],
		},
	},
	{"from_route": "/boms", "to_route": "BOM"},
	{"from_route": "/timesheets", "to_route": "Timesheet"},
	{"from_route": "/material-requests", "to_route": "Material Request"},
	{
		"from_route": "/material-requests/<path:name>",
		"to_route": "material_request_info",
		"defaults": {
			"doctype": "Material Request",
			"parents": [{"label": "Material Request", "route": "material-requests"}],
		},
	},
	{"from_route": "/project", "to_route": "Project"},
	{"from_route": "/tasks", "to_route": "Task"},
	{"from_route": "/banking/<path:app_path>", "to_route": "banking"},
	{
		"from_route": "/subscriptions/<path:name>",
		"to_route": "subscription",
		"defaults": {
			"doctype": "Subscription",
			"parents": [{"label": "Subscriptions", "route": "subscription"}],
		},
	},
]

standard_portal_menu_items = [
	{"title": "Projects", "route": "/project", "reference_doctype": "Project", "role": "Customer"},
	{
		"title": "Request for Quotations",
		"route": "/rfq",
		"reference_doctype": "Request for Quotation",
		"role": "Supplier",
	},
	{
		"title": "Supplier Quotation",
		"route": "/supplier-quotations",
		"reference_doctype": "Supplier Quotation",
		"role": "Supplier",
	},
	{
		"title": "Purchase Orders",
		"route": "/purchase-orders",
		"reference_doctype": "Purchase Order",
		"role": "Supplier",
	},
	{
		"title": "Purchase Invoices",
		"route": "/purchase-invoices",
		"reference_doctype": "Purchase Invoice",
		"role": "Supplier",
	},
	{
		"title": "Quotations",
		"route": "/quotations",
		"reference_doctype": "Quotation",
		"role": "Customer",
	},
	{
		"title": "Orders",
		"route": "/orders",
		"reference_doctype": "Sales Order",
		"role": "Customer",
	},
	{
		"title": "Invoices",
		"route": "/invoices",
		"reference_doctype": "Sales Invoice",
		"role": "Customer",
	},
	{
		"title": "Shipments",
		"route": "/shipments",
		"reference_doctype": "Delivery Note",
		"role": "Customer",
	},
	{"title": "Issues", "route": "/issues", "reference_doctype": "Issue", "role": "Customer"},
	{"title": "Addresses", "route": "/addresses", "reference_doctype": "Address", "role": "Customer"},
	{
		"title": "Timesheets",
		"route": "/timesheets",
		"reference_doctype": "Timesheet",
		"role": "Customer",
	},
	{
		"title": "Material Request",
		"route": "/material-requests",
		"reference_doctype": "Material Request",
		"role": "Customer",
	},
	{"title": "Appointment Booking", "route": "/book_appointment"},
	{
		"title": "Subscriptions",
		"route": "/subscriptions",
		"reference_doctype": "Subscription",
		"role": "Customer",
	},
]

sounds = [
	{"name": "incoming-call", "src": "/assets/erpnext/sounds/incoming-call.mp3", "volume": 0.2},
	{"name": "call-disconnect", "src": "/assets/erpnext/sounds/call-disconnect.mp3", "volume": 0.2},
	{"name": "numpad-touch", "src": "/assets/erpnext/sounds/numpad-touch.mp3", "volume": 0.8},
]

active_record_filters = {"Employee": [["Employee", "status", "=", "Active"]]}  # @dokos

permission_query_conditions = {
	"Employee": "erpnext.setup.doctype.employee.employee.get_permission_query_conditions",
	"Asset Activity": "erpnext.assets.doctype.asset_activity.asset_activity.get_permission_query_conditions",
	"Contract": "erpnext.crm.doctype.contract.contract.get_permission_query_conditions",
	"Item": "erpnext.stock.doctype.company_restriction.company_restriction.get_permission_query_conditions",
	"Customer": "erpnext.stock.doctype.company_restriction.company_restriction.get_permission_query_conditions",
	"Supplier": "erpnext.stock.doctype.company_restriction.company_restriction.get_permission_query_conditions",
	"Voice Call Settings": "erpnext.telephony.doctype.voice_call_settings.voice_call_settings.get_permission_query_conditions",
	"Call Log": "erpnext.telephony.doctype.call_log.call_log.get_permission_query_conditions",
	"Activity Cost": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"Asset Maintenance Log": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"Asset Shift Allocation": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"Bank Guarantee": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"Delivery Schedule Item": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"Packing Slip": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"Process Payment Reconciliation Log": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"Process Period Closing Voucher": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"Project Update": "erpnext.controllers.linked_company_permission.get_permission_query_conditions",
	"*": "erpnext.stock.doctype.company_restriction.company_restriction.get_inherited_permission_query_conditions",
}

has_permission = {
	"Employee": "erpnext.setup.doctype.employee.employee.has_permission",
	"Asset Activity": "erpnext.assets.doctype.asset_activity.asset_activity.has_permission",
	"Contract": "erpnext.crm.doctype.contract.contract.has_permission",
	"Item": "erpnext.stock.doctype.company_restriction.company_restriction.has_permission",
	"Customer": "erpnext.stock.doctype.company_restriction.company_restriction.has_permission",
	"Supplier": "erpnext.stock.doctype.company_restriction.company_restriction.has_permission",
	"Voice Call Settings": "erpnext.telephony.doctype.voice_call_settings.voice_call_settings.has_permission",
	"Call Log": "erpnext.telephony.doctype.call_log.call_log.has_permission",
	"Activity Cost": "erpnext.controllers.linked_company_permission.has_permission",
	"Asset Maintenance Log": "erpnext.controllers.linked_company_permission.has_permission",
	"Asset Shift Allocation": "erpnext.controllers.linked_company_permission.has_permission",
	"Bank Guarantee": "erpnext.controllers.linked_company_permission.has_permission",
	"Delivery Schedule Item": "erpnext.controllers.linked_company_permission.has_permission",
	"Packing Slip": "erpnext.controllers.linked_company_permission.has_permission",
	"Process Payment Reconciliation Log": "erpnext.controllers.linked_company_permission.has_permission",
	"Process Period Closing Voucher": "erpnext.controllers.linked_company_permission.has_permission",
	"Project Update": "erpnext.controllers.linked_company_permission.has_permission",
	"*": "erpnext.stock.doctype.company_restriction.company_restriction.has_inherited_permission",
}

has_website_permission = {
	"Sales Order": "erpnext.controllers.website_list_for_contact.has_website_permission",
	"Quotation": "erpnext.controllers.website_list_for_contact.has_website_permission",
	"Sales Invoice": "erpnext.controllers.website_list_for_contact.has_website_permission",
	"Supplier Quotation": "erpnext.controllers.website_list_for_contact.has_website_permission",
	"Purchase Order": "erpnext.controllers.website_list_for_contact.has_website_permission",
	"Purchase Invoice": "erpnext.controllers.website_list_for_contact.has_website_permission",
	"Material Request": "erpnext.controllers.website_list_for_contact.has_website_permission",
	"Delivery Note": "erpnext.controllers.website_list_for_contact.has_website_permission",
	"Issue": "erpnext.support.doctype.issue.issue.has_website_permission",
	"Timesheet": "erpnext.controllers.website_list_for_contact.has_website_permission",
}


period_closing_doctypes = [
	"Sales Invoice",
	"Purchase Invoice",
	"Journal Entry",
	"Bank Clearance",
	"Stock Entry",
	"Dunning",
	"Invoice Discounting",
	"Payment Entry",
	"Period Closing Voucher",
	"Process Deferred Accounting",
	"Asset",
	"Asset Capitalization",
	"Asset Repair",
	"Delivery Note",
	"Landed Cost Voucher",
	"Purchase Receipt",
	"Stock Reconciliation",
	"Subcontracting Receipt",
	"Adjustment Entry",  # @dokos
]

# @dokos
# Documents a payment can be made *for* — implement the payments app's PaymentReferenceDocument
# protocol (on_payment_paid / on_payment_failed / get_tx_data). Consumed by payments.controllers.
payment_reference_doctypes = {
	"Payment Request": "erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest"
}

sqlite_search = ["erpnext.stock.doctype.item.item_search.ItemSearch"]

doc_events = {
	"*": {
		"validate": [
			"erpnext.support.doctype.service_level_agreement.service_level_agreement.apply",
			# @dokos: upstream also hooks
			# transaction_deletion_record.check_for_running_deletion_job here — the
			# "Transaction Deletion Record" doctype is deliberately removed in Dokos
			# (commit cdba81bb4d), so that handler must NOT be registered: doc_events["*"]
			# resolves on *every* document validate and would raise ModuleNotFoundError.
			"erpnext.stock.doctype.company_restriction.company_restriction.validate_transaction_company",
		],
	},
	tuple(period_closing_doctypes): {
		"validate": "erpnext.accounts.doctype.accounting_period.accounting_period.validate_accounting_period_on_doc_save",
	},
	("Item", "Customer", "Supplier"): {
		"validate": "erpnext.stock.doctype.company_restriction.company_restriction.validate_allowed_companies",
	},
	("Sales Invoice", "Purchase Invoice", "POS Invoice"): {  # @dokos: name_after_submit renames
		"after_rename": "erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle.rename_serial_and_batch_entries",  # @dokos
	},  # @dokos
	"User": {
		"after_insert": "frappe.contacts.doctype.contact.contact.update_contact",
		"validate": "erpnext.setup.doctype.employee.employee.validate_employee_role",
		"on_update": "erpnext.portal.utils.set_default_role",
	},
	"Communication": {
		"on_update": [
			"erpnext.support.doctype.service_level_agreement.service_level_agreement.on_communication_update",
			"erpnext.support.doctype.issue.issue.set_first_response_time",
			"erpnext.support.doctype.issue.issue.reopen_issue_without_sla",
		],
		"after_insert": [
			"erpnext.crm.utils.link_communications_with_prospect",
			"erpnext.crm.utils.update_modified_timestamp",
		],
	},
	"Event": {
		"after_insert": "erpnext.crm.utils.link_events_with_prospect",
	},
	"Contact Us Settings": {
		"on_update": "erpnext.crm.utils.disable_opportunity_creation_on_contact_us_disabled",
	},
	"Sales Invoice": {
		"on_submit": [
			"erpnext.regional.italy.utils.sales_invoice_on_submit",
			"erpnext.accounts.doctype.subscription.subscription.update_subscription_state",  # @dokos
			"erpnext.accounts.doctype.subscription.subscription.reopen_credited_future_period",  # @dokos
		],
		"before_cancel": "erpnext.regional.france.intra_eu.lock.check_sales_invoice_before_cancel",  # @dokos
		"on_cancel": [
			"erpnext.regional.italy.utils.sales_invoice_on_cancel",
		],
		# "on_trash": "erpnext.regional.check_deletion_permission", @dokos: not needed
	},
	"Purchase Invoice": {
		"validate": [
			"erpnext.regional.united_arab_emirates.utils.update_grand_total_for_rcm",
			"erpnext.regional.united_arab_emirates.utils.validate_returns",
		]
	},
	"Payment Entry": {
		# "on_trash": "erpnext.regional.check_deletion_permission", @dokos: not needed
		# @dokos: a payment changes the customer figures of the Payments Hub risk score
		"on_submit": "erpnext.accounts.payments_hub.risk.clear_cache",
		"on_cancel": "erpnext.accounts.payments_hub.risk.clear_cache",
	},
	# @dokos: payment requests and reminders change the Payments Hub risk score
	"Payment Request": {
		"on_submit": "erpnext.accounts.payments_hub.risk.clear_cache",
		"on_cancel": "erpnext.accounts.payments_hub.risk.clear_cache",
	},
	"Dunning": {
		"on_submit": "erpnext.accounts.payments_hub.risk.clear_cache",
		"on_cancel": "erpnext.accounts.payments_hub.risk.clear_cache",
	},
	# @dokos: a transfer file waiting for approval shows at once in an open Payments Hub
	"Payment Order": {
		"on_submit": "erpnext.accounts.payments_hub.live.on_payment_order_submit",
	},
	"Journal Entry": {  # @dokos
		# The VAT return / VAT payment entries a declaration generates post on the control
		# accounts; stamping them the moment they hit the ledger keeps the next declaration
		# from picking them up and cancelling the period out.
		"on_submit": "erpnext.regional.doctype.france_tax_declaration_preparation.france_tax_declaration_preparation.stamp_vat_return_journal_entry",
	},
	"Company": {
		"after_rename": "erpnext.regional.rename_vat_settings",
	},
	"Address": {
		"validate": [
			"erpnext.regional.italy.utils.set_state_code",
		]
	},
	"Contact": {
		"on_trash": "erpnext.support.doctype.issue.issue.update_issue",
		"on_update": [
			"erpnext.telephony.doctype.call_log.call_log.link_existing_conversations",
			# @dokos: a portal contact's user gets the role profile of its Customer / Supplier
			"erpnext.portal.utils.update_contact_user_roles",
		],
		"validate": ["erpnext.crm.utils.update_lead_phone_numbers"],
	},
	"Lead": {
		"on_update": "erpnext.telephony.doctype.call_log.call_log.link_existing_conversations",
	},
	"Email Unsubscribe": {
		"after_insert": "erpnext.crm.doctype.email_campaign.email_campaign.unsubscribe_recipient"
	},
	"Supplier": {
		"on_update": "erpnext.regional.france.extensions.supplier.on_update",
		"validate": "erpnext.regional.france.extensions.supplier.validate",
	},
	"Customer": {
		"on_update": "erpnext.regional.france.extensions.customer.on_update",
		"validate": "erpnext.regional.france.extensions.customer.validate",
	},
	"Item": {"validate": "erpnext.regional.france.extensions.item.validate"},  # @dokos
	"Global Defaults": {"on_update": "erpnext.regional.france.pappers.api.setup_pappers"},
	"File": {  # @dokos: a file on a bank transaction or a reconciled document justifies its receipt
		"after_insert": "erpnext.accounts.receipt_status.on_file_change",  # @dokos
		"on_trash": "erpnext.accounts.receipt_status.on_file_change",  # @dokos
	},  # @dokos
	"Period Closing Voucher": {
		"on_submit": "erpnext.regional.france.utils.on_closing_voucher_submission",
		# @dokos: the periods of the year without a declared French VAT return
		"validate": "erpnext.regional.france.vat_lock.warn_undeclared_periods",
	},
}

# function should expect the variable and doc as arguments
naming_series_variables_list = ["FY", "TFY", "ABBR", "MM", "DD", "YY", "YYYY", "JJJ", "WW"]
naming_series_variables = {
	variable: "erpnext.accounts.utils.parse_naming_series_variable"
	for variable in naming_series_variables_list
}

auto_cancel_exempted_doctypes = [
	# On cancel event Payment Entry will be exempted and all linked submittable doctype will get cancelled.
	# to maintain data integrity we exempted payment entry. it will un-link when sales invoice get cancelled.
	# if payment entry not in auto cancel exempted doctypes it will cancel payment entry.
	"Payment Entry",
	# Reverse ledger entries are created instead to ensure ledger immutability.
	"GL Entry",
	"Stock Ledger Entry",
	"Payment Ledger Entry",
	"Advance Payment Ledger Entry",
	# May be linked to Period Closing Voucher, but cancelled with custom logic in PCV.
	# This is better to avoid stale docs when cancelling PCV from backend.
	"Account Closing Balance",
]

scheduler_events = {
	"cron": {
		"0/5 * * * *": [
			"erpnext.manufacturing.doctype.bom_update_log.bom_update_log.resume_bom_cost_update_jobs",
			"erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.run_parallel_reposting",
		],
		# Hourly but offset by 30 minutes
		"30 * * * *": [
			"erpnext.accounts.doctype.gl_entry.gl_entry.rename_gle_sle_docs",
		],
		# Daily but offset by 45 minutes
		"45 0 * * *": [],
		# @dokos: weekly project health, on Monday morning (first day of the work week)
		"0 6 * * 1": [
			"erpnext.projects.doctype.project_status_update.project_status_update.record_week",  # @dokos
		],
		# @dokos: Payments Hub, the card payments retried on the date chosen, then the daily digest
		"0 7 * * *": ["erpnext.accounts.payments_hub.follow_up.run_scheduled_retries"],
		"0 8 * * *": ["erpnext.accounts.payments_hub.digest.send_daily_digest"],
	},
	"hourly": [
		"erpnext.projects.doctype.project.project.hourly_reminder",
		"erpnext.support.doctype.service_level_agreement.service_level_agreement.fail_overdue_agreements",
	],
	"hourly_long": [],
	"hourly_maintenance": [
		"erpnext.crm.doctype.appointment.appointment.handle_expired_unverified_appointments",
		"erpnext.stock.doctype.repost_item_valuation.repost_item_valuation.repost_entries",
		"erpnext.utilities.bulk_transaction.retry",
		"erpnext.projects.doctype.project.project.collect_project_status",
		"erpnext.projects.doctype.project.project.project_status_update_reminder",
		"erpnext.erpnext_integrations.doctype.plaid_settings.plaid_settings.automatic_synchronization",
		"erpnext.utilities.doctype.video.video.update_youtube_data",
		"erpnext.crm.doctype.email_campaign.email_campaign.send_email_to_leads_or_contacts_hourly",  # @dokos
		"erpnext.accounts.doctype.subscription.subscription.update_grand_total",  # @dokos
		"erpnext.accounts.doctype.subscription.subscription.process_all",  # @dokos
		"erpnext.accounts.doctype.bank_transaction_rule.bank_transaction_rule.scheduler_run_rule_evaluation",
	],
	"daily": [
		"erpnext.accounts.cash_flow_forecast.alerts.check_thresholds",  # @dokos
		"erpnext.accounts.cash_flow_forecast.tax_obligations.refresh_all_tax_payments",  # @dokos
		"erpnext.accounts.doctype.bank_transaction.receipt_mail.send_receipt_reminders",  # @dokos
	],
	"daily_long": [
		# @dokos — MyUnisoft, ordered: entries out, entries in (staged for review only), then
		# their attachments, then the reconciliation that judges the day's result on both
		# directions.
		"erpnext.regional.france.integrations.myunisoft.tasks.sync_entries",
		"erpnext.regional.france.integrations.myunisoft.tasks.push_attachments",
		"erpnext.regional.france.integrations.myunisoft.tasks.stage_imports",
		"erpnext.regional.france.integrations.myunisoft.tasks.reconcile",
		"erpnext.regional.france.integrations.myunisoft.tasks.run_all_health_checks",
	],
	"daily_maintenance": [
		"erpnext.support.doctype.issue.issue.auto_close_tickets",
		"erpnext.crm.doctype.opportunity.opportunity.auto_close_opportunity",
		"erpnext.controllers.accounts_controller.update_invoice_status",
		"erpnext.selling.doctype.sales_order.payment_collection.refresh_overdue_collections",  # @dokos
		"erpnext.accounts.doctype.fiscal_year.fiscal_year.auto_create_fiscal_year",
		"erpnext.projects.doctype.task.task.set_tasks_as_overdue",
		"erpnext.stock.doctype.serial_no.serial_no.update_maintenance_status",
		"erpnext.buying.doctype.supplier_scorecard.supplier_scorecard.refresh_scorecards",
		"erpnext.setup.doctype.company.company.cache_companies_monthly_sales_history",
		"erpnext.assets.doctype.asset.asset.update_maintenance_status",
		"erpnext.assets.doctype.asset.asset.make_post_gl_entry",
		"erpnext.crm.doctype.contract.contract.update_status_for_contracts",
		"erpnext.projects.doctype.project.project.send_project_status_email_to_users",
		"erpnext.quality_management.doctype.quality_review.quality_review.review",
		"erpnext.support.doctype.service_level_agreement.service_level_agreement.check_agreement_status",
		"erpnext.crm.doctype.email_campaign.email_campaign.set_email_campaign_status",
		"erpnext.selling.doctype.quotation.quotation.set_expired_status",
		"erpnext.buying.doctype.supplier_quotation.supplier_quotation.set_expired_status",
		"erpnext.accounts.doctype.process_statement_of_accounts.process_statement_of_accounts.send_auto_email",
		"erpnext.accounts.utils.auto_create_exchange_rate_revaluation_daily",
		"erpnext.accounts.doctype.adjustment_entry.adjustment_entry.reverse_adjustment_entries",
		"erpnext.accounts.utils.run_ledger_health_checks",
		"erpnext.assets.doctype.asset_maintenance_log.asset_maintenance_log.update_asset_maintenance_log_status",
		"erpnext.stock.reorder_item.reorder_item",
		# "erpnext.accounts.doctype.process_subscription.process_subscription.create_subscription_process",  # @dokos
		"erpnext.setup.doctype.email_digest.email_digest.send",
		"erpnext.manufacturing.doctype.bom_update_tool.bom_update_tool.auto_update_latest_price_in_all_boms",
		"erpnext.projects.doctype.project.project.update_project_sales_billing",
		"erpnext.crm.utils.open_leads_opportunities_based_on_todays_event",
		"erpnext.assets.doctype.asset.depreciation.post_depreciation_entries",
	],
	"weekly": [
		"erpnext.accounts.utils.auto_create_exchange_rate_revaluation_weekly",
		"erpnext.stock.stock_ledger_audit.audit_stock_ledger_entries",
		"erpnext.accounts.cash_flow_forecast.snapshot.take_snapshots",  # @dokos
		"erpnext.accounts.cash_flow_forecast.recurring_patterns.propose_rules_for_all_companies",  # @dokos
	],
	"monthly": [  # @dokos
		"erpnext.regional.france.intra_eu.reminders.send_reminders",  # @dokos
	],  # @dokos
	"monthly_long": [
		"erpnext.accounts.deferred_revenue.process_deferred_accounting",
		"erpnext.accounts.utils.auto_create_exchange_rate_revaluation_monthly",
	],
}

email_brand_image = "assets/erpnext/images/dokos_logo.svg"

default_mail_footer = """
	<span>
		Sent via
		<a class="text-muted" href="https://dokos.io?source=via_email_footer" target="_blank">
			Dokos
		</a>
	</span>
"""

get_translated_dict = {("doctype", "Global Defaults"): "frappe.geo.country_info.get_translated_dict"}

bot_parsers = [
	"erpnext.utilities.bot.FindItemBot",
]

get_site_info = "erpnext.utilities.get_site_info"

payment_gateway_enabled = "erpnext.accounts.utils.create_payment_gateway_account"

communication_doctypes = ["Customer", "Supplier"]

advance_payment_receivable_doctypes = ["Sales Order"]
advance_payment_payable_doctypes = ["Purchase Order"]

invoice_doctypes = ["Sales Invoice", "Purchase Invoice"]

bank_reconciliation_doctypes = [
	"Payment Entry",
	"Journal Entry",
	"Purchase Invoice",
	"Sales Invoice",
]

accounting_dimension_doctypes = [
	"GL Entry",
	"Payment Ledger Entry",
	"Sales Invoice",
	"Purchase Invoice",
	"Payment Entry",
	"Asset",
	"Stock Entry",
	"Budget",
	"Delivery Note",
	"Sales Invoice Item",
	"Purchase Invoice Item",
	"Purchase Order Item",
	"Sales Order Item",
	"Journal Entry Account",
	"Journal Entry Template Account",
	"Material Request Item",
	"Delivery Note Item",
	"Purchase Receipt Item",
	"Stock Entry Detail",
	"Payment Entry Deduction",
	"Sales Taxes and Charges",
	"Purchase Taxes and Charges",
	"Shipping Rule",
	"Landed Cost Item",
	"Landed Cost Taxes and Charges",
	"Asset Value Adjustment",
	"Asset Repair",
	"Loyalty Program",
	"Stock Reconciliation",
	"POS Profile",
	"Opening Invoice Creation Tool",
	"Opening Invoice Creation Tool Item",
	"Subscription",
	"Subscription Plan",
	"Subscription Plan Detail",  # @dokos
	"POS Invoice",
	"POS Invoice Item",
	"Purchase Order",
	"Purchase Receipt",
	"Sales Order",
	"Subcontracting Order",
	"Subcontracting Order Item",
	"Subcontracting Receipt",
	"Subcontracting Receipt Item",
	"Account Closing Balance",
	"Supplier Quotation",
	"Supplier Quotation Item",
	"Request for Quotation Item",
	"Payment Reconciliation",
	"Payment Reconciliation Allocation",
	"Payment Request",
	"Asset Movement Item",
	"Asset Depreciation Schedule",
	"Advance Taxes and Charges",
]

subscription_doctypes = ["Sales Invoice", "Purchase Invoice", "Payment Request", "POS Invoice"]

# @dokos: apps that follow the tax calendar append dotted paths here; each one is
# called as ``listener(tax_payment_doc, event)`` when a Tax Payment is inserted,
# updated or deleted (``event`` is "insert", "update" or "delete").
# etransactions uses it to keep the closing checklist of the period in sync, so
# erpnext never has to import it.
tax_obligation_listeners = []

# @dokos: apps that add columns to the computation lines of the French intra-EU declarations
# (DES, état récapitulatif TVA) append dotted paths here; each one is called at each preparation as
# ``extension(declaration, computation_lines)`` and returns
# ``{"columns": [{"fieldname", "label"}], "values": {source_row: {fieldname: value}}}``.
# See erpnext.regional.france.intra_eu.extensions.
france_intra_eu_line_extensions = []  # @dokos

get_matching_queries = (
	"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.get_matching_queries"
)

get_amounts_not_reflected_in_system_for_bank_reconciliation_statement = "erpnext.accounts.report.bank_reconciliation_statement.bank_reconciliation_statement.get_amounts_not_reflected_in_system_for_bank_reconciliation_statement"

get_payment_entries_for_bank_clearance = (
	"erpnext.accounts.doctype.bank_clearance.bank_clearance.get_payment_entries_for_bank_clearance"
)

get_entries_for_bank_clearance_summary = "erpnext.accounts.report.bank_clearance_summary.bank_clearance_summary.get_entries_for_bank_clearance_summary"

get_entries_for_bank_reconciliation_statement = "erpnext.accounts.report.bank_reconciliation_statement.bank_reconciliation_statement.get_entries_for_bank_reconciliation_statement"

authorized_modes_of_payment = (
	"erpnext.accounts.doctype.mode_of_payment.mode_of_payment.get_authorized_modes_of_payment"
)

regional_overrides = {
	"France": {
		"erpnext.tests.test_regional.test_method": "erpnext.regional.france.utils.test_method",
		"erpnext.accounts.utils.get_payment_gateway_account_placement": "erpnext.regional.france.payment_gateways.get_payment_gateway_account_placement",  # @dokos
		# PCG balance sheet: the shared report drives it through these extension points
		# instead of a fork of execute()
		"erpnext.accounts.report.balance_sheet.balance_sheet.build_balance_sheet_period_list": "erpnext.regional.france.financial_statements.build_balance_sheet_period_list",
		"erpnext.accounts.report.balance_sheet.balance_sheet.get_section_order": "erpnext.regional.france.financial_statements.get_section_order",
		"erpnext.accounts.report.financial_statements.load_accounts": "erpnext.regional.france.financial_statements.load_accounts",
		"erpnext.accounts.report.financial_statements.apply_regional_reclassification": "erpnext.regional.france.balance_sheet_presentation.apply_reclassification",
		"erpnext.accounts.doctype.financial_report_template.financial_report_engine.include_account_in_row": "erpnext.regional.france.financial_statements.include_account_in_row",
		"erpnext.accounts.doctype.financial_report_template.financial_report_engine.extend_template_period_list": "erpnext.regional.france.financial_statements.extend_template_period_list",  # @dokos
		"erpnext.accounts.doctype.financial_report_template.financial_report_engine.complete_account_data": "erpnext.regional.france.financial_statements.complete_account_data",  # @dokos
		"erpnext.accounts.report.profit_and_loss_statement.profit_and_loss_statement.execute": "erpnext.regional.france.report.profit_and_loss.profit_and_loss.execute",
		"erpnext.accounts.report.trial_balance.trial_balance.execute": "erpnext.regional.france.report.trial_balance.trial_balance.execute",
		"erpnext.accounts.report.trial_balance.trial_balance.execute_snapshot_report": "erpnext.regional.france.report.trial_balance.trial_balance.execute_snapshot_report",
		"erpnext.accounts.doctype.payment_entry.payment_entry.add_regional_taxes": "erpnext.regional.france.extensions.payment_entry.add_regional_taxes",
		"erpnext.assets.doctype.asset_depreciation_schedule.deppreciation_schedule_controller.regional_get_total_days": "erpnext.regional.france.assets.get_total_days",
		"erpnext.assets.doctype.asset_depreciation_schedule.deppreciation_schedule_controller.regional_get_pro_rata_amt": "erpnext.regional.france.assets.get_pro_rata_amt",
		"erpnext.controllers.taxes_and_totals.update_itemised_tax_data": "erpnext.regional.france.taxes.update_itemised_tax_data",
		"erpnext.controllers.taxes_and_totals.get_itemised_tax_breakup_taxes": "erpnext.regional.france.taxes.get_itemised_tax_breakup_taxes",
	},
	"United Arab Emirates": {
		"erpnext.controllers.taxes_and_totals.update_itemised_tax_data": "erpnext.regional.united_arab_emirates.utils.update_itemised_tax_data",
		"erpnext.accounts.doctype.purchase_invoice.purchase_invoice.make_regional_gl_entries": "erpnext.regional.united_arab_emirates.utils.make_regional_gl_entries",
	},
	"Saudi Arabia": {
		"erpnext.controllers.taxes_and_totals.update_itemised_tax_data": "erpnext.regional.united_arab_emirates.utils.update_itemised_tax_data"
	},
	"Italy": {
		"erpnext.controllers.taxes_and_totals.update_itemised_tax_data": "erpnext.regional.italy.utils.update_itemised_tax_data",
		"erpnext.controllers.accounts_controller.validate_regional": "erpnext.regional.italy.utils.sales_invoice_validate",
	},
	"Switzerland": {
		"erpnext.accounts.page.bank_reconciliation.auto_bank_reconciliation.regional_reconciliation": "erpnext.regional.switzerland.utils.regional_reconciliation"
	},
	"Algeria": {
		# Algeria shares the French PCG presentation; regional/algeria/setup.py installs
		# the same Account custom fields. Keep this block in step with the France one.
		"erpnext.accounts.report.balance_sheet.balance_sheet.build_balance_sheet_period_list": "erpnext.regional.france.financial_statements.build_balance_sheet_period_list",
		"erpnext.accounts.report.balance_sheet.balance_sheet.get_section_order": "erpnext.regional.france.financial_statements.get_section_order",
		"erpnext.accounts.report.financial_statements.load_accounts": "erpnext.regional.france.financial_statements.load_accounts",
		"erpnext.accounts.report.financial_statements.apply_regional_reclassification": "erpnext.regional.france.balance_sheet_presentation.apply_reclassification",
		"erpnext.accounts.doctype.financial_report_template.financial_report_engine.include_account_in_row": "erpnext.regional.france.financial_statements.include_account_in_row",
		"erpnext.accounts.doctype.financial_report_template.financial_report_engine.extend_template_period_list": "erpnext.regional.france.financial_statements.extend_template_period_list",  # @dokos
		"erpnext.accounts.doctype.financial_report_template.financial_report_engine.complete_account_data": "erpnext.regional.france.financial_statements.complete_account_data",  # @dokos
	},
}
user_data_fields = [
	{
		"doctype": "Lead",
		"filter_by": "email_id",
		"redact_fields": ["phone", "mobile_no", "fax", "website", "lead_name"],
	},
	{
		"doctype": "Opportunity",
		"filter_by": "contact_email",
		"redact_fields": ["contact_mobile", "contact_display", "customer_name"],
	},
]


# ERPNext doctypes for Global Search
global_search_doctypes = {
	"Default": [
		{"doctype": "Customer", "index": 0},
		{"doctype": "Supplier", "index": 1},
		{"doctype": "Item", "index": 2},
		{"doctype": "Sales Invoice", "index": 3},
		{"doctype": "Purchase Invoice", "index": 4},
		{"doctype": "Sales Order", "index": 5},
		{"doctype": "Purchase Order", "index": 6},
		{"doctype": "Quotation", "index": 7},
		{"doctype": "Delivery Note", "index": 8},
		{"doctype": "Purchase Receipt", "index": 9},
		{"doctype": "Payment Entry", "index": 10},
		{"doctype": "Journal Entry", "index": 11},
		{"doctype": "Lead", "index": 12},
		{"doctype": "Opportunity", "index": 13},
		{"doctype": "Supplier Quotation", "index": 14},
		{"doctype": "Material Request", "index": 15},
		{"doctype": "Stock Entry", "index": 16},
		{"doctype": "Work Order", "index": 17},
		{"doctype": "BOM", "index": 18},
		{"doctype": "Project", "index": 19},
		{"doctype": "Task", "index": 20},
		{"doctype": "Issue", "index": 21},
		{"doctype": "Asset", "index": 22},
		{"doctype": "Serial No", "index": 23},
		{"doctype": "Batch", "index": 24},
		{"doctype": "Employee", "index": 25},
	],
}

ignore_links_on_delete = [
	"Asset Activity",
	"Tax Withholding Entry",
	# @dokos: a VAT declaration only *reports* the entries it consumed, it is not a dependency
	# of the vouchers it read. Letting its detail rows raise LinkExistsError would replace the
	# explicit French message of check_vat_declaration_before_cancel() (credit note vs
	# cancellation, with the declaration name) by a generic "cannot cancel, it is linked".
	"France Tax Declaration Preparation",
	# @dokos: an intra-EU declaration reports the invoices it read; the same reasoning applies
	"France Intra-EU Declaration",  # @dokos
]

additional_timeline_content = {"*": ["erpnext.telephony.doctype.call_log.call_log.get_linked_call_logs"]}


extend_bootinfo = [
	"erpnext.support.doctype.service_level_agreement.service_level_agreement.add_sla_doctypes",
	"erpnext.startup.boot.bootinfo",
]


# @dokos: the providers shown on the Accounting integrations page, in tab order.
accounting_integration_providers = [
	"erpnext.regional.france.integrations.myunisoft.provider.MyUnisoftProvider",
	"erpnext.regional.france.integrations.pennylane.provider.PennylaneProvider",
]

default_log_clearing_doctypes = {
	"Repost Item Valuation": 60,
	"MyUnisoft Entry Sync": 120,  # @dokos
	"MyUnisoft Import Log": 120,  # @dokos
	"Accounting Integration Log": 180,  # @dokos
}

export_python_type_annotations = True

# Send non-GET requests for ERPNext's endpoints as native `application/json`
# bodies instead of form-encoded, per-key JSON-stringified values.
use_json_request_body = True

fields_for_group_similar_items = ["qty", "amount"]

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
ignore_translatable_strings_from = ["frappe"]
require_type_annotated_api_methods = True

repost_allowed_doctypes = [
	"Sales Invoice",
	"Purchase Invoice",
	"Journal Entry",
	"Payment Entry",
	"Purchase Receipt",
]


# Data Import
# -----------
# Import a Customer or Supplier with its contacts and addresses in one file.
data_import_providers = {
	"Customer": "erpnext.utilities.party_import_provider.PartyImportProvider",
	"Supplier": "erpnext.utilities.party_import_provider.PartyImportProvider",
}

# Expose method source code through the API discovery endpoints. Safe for open
# source apps and helps API clients understand what a method does.
expose_discovery_source = True

# Financial Report Template
# -------------------------
# Methods that "Custom API" rows of a Financial Report Template can call, as exact dotted paths.
# A method must also be whitelisted and permit GET. It runs as the user who runs the report,
# so it must check that user's permissions and must not change data.
# financial_report_template_methods = ["my_app.financial_reports.get_kpi_data"]
financial_report_template_methods = []
