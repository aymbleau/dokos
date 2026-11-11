# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Seed a site so the Cypress suite under `cypress/integration/` can run against it.

Invoked once per CI job (and once per local site) with::

    bench --site <site> execute erpnext.tests.ui_test_fixtures.make_fixtures

and then, once frappe.tests.ui_test_helpers.create_test_user has created the Cypress user::

    bench --site <site> execute erpnext.tests.ui_test_fixtures.align_test_user_timezone

Everything here is idempotent: re-running on a warm site must be a no-op.
"""

import frappe
from frappe.tests.utils import toggle_test_mode
from frappe.utils import getdate, nowdate

COMPANY = "UI Test Co"
COMPANY_ABBR = "UIT"
CURRENCY = "EUR"
COUNTRY = "France"

UI_TEST_USER = "frappe@example.com"  # frappe.tests.ui_test_helpers.UI_TEST_USER

ITEM = "ui_test_item"
SERVICE_ITEM = "ui_test_service_item"
CUSTOMER = "ui_test_customer"
SUPPLIER = "ui_test_supplier"
POS_PROFILE = "ui_test_pos_profile"
# @dokos: VAT templates of the down payment spec, prices excluding and including VAT (dokos/dokos#773)
VAT_ACCOUNT = "UI Test VAT 20%"
VAT_TEMPLATES = {"UI Test VAT 20% excluded": 0, "UI Test VAT 20% included": 1}


def make_fixtures():
	"""Entry point: bring the site to the state every spec assumes."""
	toggle_test_mode(True)

	if not frappe.is_setup_complete():
		complete_setup_wizard()

	force_setup_complete()
	relax_defaults()
	normalize_preset_names()

	make_items()
	make_parties()
	make_pos_profile()
	configure_down_payments()
	make_down_payment_tax_templates()  # @dokos

	frappe.db.commit()  # nosemgrep


def complete_setup_wizard():
	"""Run the erpnext setup wizard programmatically.

	Drives `install_fixtures.install` -> `install_company` -> `install_defaults`, which
	is what gives the site a chart of accounts, warehouses, price lists and global
	defaults. The fiscal year follows the current year so the suite does not rot.
	"""
	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	year = getdate(nowdate()).year

	setup_complete(
		{
			# English keeps preset record names ("All Item Groups", "Stores - UIT")
			# and desk labels stable for the specs' selectors.
			"language": "English",
			"email": "test@dokos.io",
			"full_name": "Test User",
			"password": "test",
			"country": COUNTRY,
			"timezone": "Europe/Paris",
			"currency": CURRENCY,
			"company_name": COMPANY,
			"company_abbr": COMPANY_ABBR,
			"chart_of_accounts": "Standard",
			"fy_start_date": f"{year}-01-01",
			"fy_end_date": f"{year}-12-31",
		}
	)


def force_setup_complete():
	"""Guarantee the desk considers setup complete.

	router.js redirects every navigation to /desk/setup-wizard whenever
	frappe.boot.setup_complete is falsy, and boot.setup_complete is
	frappe.is_setup_complete(), which is True only when every "frappe"/"erpnext"
	Installed Application row has is_setup_complete=1. The wizard's per-app stage hooks
	don't reliably flag the erpnext row on a freshly-built CI site, leaving setup
	incomplete and racing the Cypress navigation (the form loads, then redirects
	mid-test).
	"""
	for app_name in ("frappe", "erpnext"):
		if frappe.db.exists("Installed Application", {"app_name": app_name}):
			frappe.db.set_value("Installed Application", {"app_name": app_name}, "is_setup_complete", 1)

	frappe.db.set_single_value("System Settings", "setup_complete", 1)
	frappe.db.commit()  # nosemgrep
	frappe.clear_cache()


def relax_defaults():
	"""Give the Administrator every role and pin the defaults the specs assume.

	Deliberately *not* erpnext.setup.utils.set_defaults_for_tests(): that helper points
	the selling defaults at the ROOT Customer Group and Territory. The Python suite gets
	away with it because it always passes explicit values, but on a form those defaults
	land in the control and then fail validate_customer_group on save ("Cannot select a
	Group type Customer Group") — a user could never save a new Customer. It also
	inserts an unguarded Property Setter, so it cannot be re-run.
	"""
	from erpnext.setup.utils import enable_all_roles_and_domains

	enable_all_roles_and_domains()

	defaults = {
		"customer_group": leaf_node("Customer Group", "Commercial"),
		"territory": leaf_node("Territory", COUNTRY),
		# Let the bulk-transaction spec tag a batch of Sales Orders with one shared
		# po_no (its list filter) without tripping the one-SO-per-PO guard.
		"allow_against_multiple_purchase_orders": 1,
	}
	frappe.db.set_single_value("Selling Settings", defaults)
	for key, value in defaults.items():
		if value:
			frappe.db.set_default(key, value)

	# Round numbers keep the amount assertions in the transaction specs readable.
	system_settings = frappe.get_single("System Settings")
	system_settings.float_precision = "2"
	system_settings.currency_precision = "2"
	system_settings.save(ignore_permissions=True)

	# The specs all draw stock from a single shared item; allow it to go negative so a
	# late-running spec never fails on stock availability or zero-valuation warnings.
	frappe.db.set_single_value("Stock Settings", "allow_negative_stock", 1)

	# transaction.js::confirm_posting_date_change pops a blocking frappe.confirm whenever
	# the desk's today (frappe.datetime.get_today(), the *user's* time zone) differs from
	# the posting_date the server stamped (the *system* time zone). align_test_user_timezone
	# removes that gap, but a run straddling midnight would reopen it and the dialog would
	# hang every submit; nothing here asserts on that confirmation.
	frappe.db.set_single_value("Accounts Settings", "confirm_before_resetting_posting_date", 0)


def normalize_preset_names():
	"""Undo localised preset names that would break the specs' selectors.

	The wizard runs with language "English", but a site that was set up beforehand (or
	one whose presets were installed in French) carries translated root records.
	"""
	renames = {
		"Item Group": ("Tous les groupes d'articles", "All Item Groups"),
		"Customer Group": ("Tous les groupes de clients", "All Customer Groups"),
		"Territory": ("Tous les territoires", "All Territories"),
		"Supplier Group": ("Tous les groupes de fournisseurs", "All Supplier Groups"),
	}

	for doctype, (localized, canonical) in renames.items():
		if frappe.db.exists(doctype, localized) and not frappe.db.exists(doctype, canonical):
			frappe.rename_doc(doctype, localized, canonical, force=True)


def align_test_user_timezone():
	"""Put the Cypress user on the site's time zone.

	Separate entry point: it has to run *after*
	frappe.tests.ui_test_helpers.create_test_user, which hard-codes the user's time zone to
	Asia/Kolkata. frappe.datetime.get_today() resolves against boot.time_zone.user, so with
	the site on Europe/Paris the desk's "today" runs a day ahead of the server's from 18:30
	UTC onwards — enough to make every submitted transaction trip the posting-date
	confirmation and the POS declare its opening entry outdated. The suite would then be
	green in the morning and red in the evening.
	"""
	system_time_zone = frappe.db.get_single_value("System Settings", "time_zone")
	if not system_time_zone:
		return

	for user in (UI_TEST_USER, "Administrator"):
		if frappe.db.exists("User", user):
			frappe.db.set_value("User", user, "time_zone", system_time_zone)

	frappe.db.commit()  # nosemgrep
	frappe.clear_cache()


def leaf_node(doctype: str, preferred: str) -> str | None:
	"""A non-group node of a tree doctype: `preferred` when it exists, else any leaf.

	Group nodes can't be used on transactions, and picking "any leaf" without a
	preference makes the seeded defaults depend on row order.
	"""
	if frappe.db.exists(doctype, {"name": preferred, "is_group": 0}):
		return preferred

	return frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="name asc")


def stock_uom() -> str:
	default_uom = frappe.db.get_single_value("Stock Settings", "stock_uom")
	if default_uom and frappe.db.exists("UOM", default_uom):
		return default_uom

	return "Unit" if frappe.db.exists("UOM", "Unit") else "Nos"


def item_group() -> str:
	return frappe.db.get_value("Item Group", {"is_group": 1, "parent_item_group": ""}, "name")


def stores_warehouse() -> str | None:
	"""The company's default stock location.

	Company.create_default_warehouses stores warehouse_name through the session `_()`, so
	the record carries either the canonical English name or its translation depending on
	which session ran the wizard; try both before falling back to any leaf warehouse.
	"""
	for warehouse_name in dict.fromkeys(("Stores", frappe._("Stores"))):
		warehouse = frappe.db.get_value("Warehouse", {"warehouse_name": warehouse_name, "company": COMPANY})
		if warehouse:
			return warehouse

	return frappe.db.get_value("Warehouse", {"company": COMPANY, "is_group": 0}, "name")


def account_for(**filters) -> str | None:
	filters.setdefault("company", COMPANY)
	filters.setdefault("is_group", 0)
	return frappe.db.get_value("Account", filters, "name")


def make_items():
	"""A stock item with opening stock (so stock reports and the item dashboard have
	something to show) and a non-stock item for service-invoice flows."""
	uom = stock_uom()
	group = item_group()

	if not frappe.db.exists("Item", ITEM):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": ITEM,
				"item_name": "UI Test Item",
				"item_group": group,
				"stock_uom": uom,
				"is_stock_item": 1,
				# Large opening stock so the transaction specs, which all draw down this
				# one item, never deplete it and trip zero-valuation-rate warnings.
				"opening_stock": 100000,
				"valuation_rate": 50,
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)

	if not frappe.db.exists("Item", SERVICE_ITEM):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": SERVICE_ITEM,
				"item_name": "UI Test Service Item",
				"item_group": group,
				"stock_uom": uom,
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)

	price_list = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name")
	if price_list and not frappe.db.exists("Item Price", {"item_code": ITEM, "price_list": price_list}):
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": ITEM,
				"price_list": price_list,
				"price_list_rate": 100,
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)


def make_parties():
	if not frappe.db.exists("Customer", CUSTOMER):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": CUSTOMER,
				"customer_type": "Company",
				"customer_group": leaf_node("Customer Group", "Commercial"),
				"territory": leaf_node("Territory", COUNTRY),
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)

	if not frappe.db.exists("Supplier", SUPPLIER):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": SUPPLIER,
				"supplier_type": "Company",
				"supplier_group": leaf_node("Supplier Group", "Services"),
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)


def configure_down_payments():
	"""Point the dokos "Down Payment Invoice" flow at a real Income account.

	`Sales Invoice Item.income_account` is mandatory, and the down-payment item builder
	(`erpnext.down_payment.set_down_payment_lines`) copies it straight from
	`Company.default_advance_received_account` with no fallback, so the spec's invoice
	would fail to save on a bare "mandatory" error unrelated to the one it's checking.
	"""
	if frappe.db.get_value("Company", COMPANY, "default_advance_received_account"):
		return

	income_account = account_for(root_type="Income")
	if income_account:
		frappe.db.set_value("Company", COMPANY, "default_advance_received_account", income_account)


# @dokos: dokos/dokos#773
def make_down_payment_tax_templates():
	"""A 20% VAT account and two Sales Taxes and Charges Templates on it: one with prices
	excluding VAT, one with prices including VAT (`included_in_print_rate`)."""
	account = frappe.db.get_value(
		"Account", {"company": COMPANY, "account_name": VAT_ACCOUNT, "is_group": 0}, "name"
	)
	if not account:
		parent = frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 1, "account_type": "Tax"}, "name"
		) or frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 1, "root_type": "Liability"}, "name"
		)
		if not parent:
			frappe.log_error(title="UI test fixtures: no liability group, skipping VAT templates")
			return

		account = (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": VAT_ACCOUNT,
					"parent_account": parent,
					"company": COMPANY,
					"account_type": "Tax",
					"tax_rate": 20,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	cost_center = frappe.db.get_value("Cost Center", {"company": COMPANY, "is_group": 0}, "name")
	for title, included_in_print_rate in VAT_TEMPLATES.items():
		if frappe.db.exists("Sales Taxes and Charges Template", {"title": title, "company": COMPANY}):
			continue

		frappe.get_doc(
			{
				"doctype": "Sales Taxes and Charges Template",
				"title": title,
				"company": COMPANY,
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": account,
						"cost_center": cost_center,
						"description": "VAT 20%",
						"rate": 20,
						"included_in_print_rate": included_in_print_rate,
					}
				],
			}
		).insert(ignore_permissions=True)


def make_pos_profile():
	"""A POS Profile wired to this company's accounts.

	Deliberately not reusing test_pos_profile.make_pos_profile: that helper truncates
	POS Profile / POS Payment Method and is hard-wired to the _Test Company fixtures.
	"""
	if frappe.db.exists("POS Profile", POS_PROFILE):
		return

	warehouse = stores_warehouse()
	income_account = account_for(root_type="Income")
	expense_account = account_for(root_type="Expense")
	cash_account = account_for(account_type="Cash")
	cost_center = frappe.db.get_value("Cost Center", {"company": COMPANY, "is_group": 0}, "name")

	if not (warehouse and income_account and expense_account and cash_account and cost_center):
		frappe.log_error(title="UI test fixtures: incomplete company setup, skipping POS Profile")
		return

	# The Cash mode of payment needs a default account for this company before it can be
	# used on a POS Profile.
	if not frappe.db.exists("Mode of Payment Account", {"company": COMPANY, "parent": "Cash"}):
		mode_of_payment = frappe.get_doc("Mode of Payment", "Cash")
		mode_of_payment.append("accounts", {"company": COMPANY, "default_account": cash_account})
		mode_of_payment.save(ignore_permissions=True)

	frappe.get_doc(
		{
			"doctype": "POS Profile",
			"name": POS_PROFILE,
			"company": COMPANY,
			"currency": CURRENCY,
			"warehouse": warehouse,
			"income_account": income_account,
			"expense_account": expense_account,
			"write_off_account": expense_account,
			"write_off_cost_center": cost_center,
			"cost_center": cost_center,
			"customer": CUSTOMER,
			"payments": [{"mode_of_payment": "Cash", "default": 1}],
		}
	).insert(ignore_permissions=True, ignore_if_duplicate=True)
