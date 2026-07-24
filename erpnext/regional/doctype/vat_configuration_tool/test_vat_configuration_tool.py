# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import flt, nowdate

from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company VATMIG"
ABBR = "_TVM"

# A second company with VAT accounts but no taxes and charges template at all.
ZERO_COMPANY = "_Test Company VATZERO"
ZERO_ABBR = "_TVZ"


class TestVATConfigurationTool(ERPNextTestSuite):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from erpnext.regional.france.setup import make_custom_fields

		make_custom_fields()

	def test_full_migration_flow(self):
		self._make_fixtures()
		tool = frappe.get_doc("VAT Configuration Tool")
		tool.company = COMPANY
		tool.analysis_period_months = 12
		tool.set("tax_categories", [])
		tool.set("country_mappings", [])
		tool.set("group_mappings", [])
		tool.set("item_tax_templates", [])
		tool.set("item_group_taxes", [])
		tool.set("determination", [])
		tool.overwrite_existing_party_tax_category = 0

		# --- Analysis
		result = tool.run_analysis()
		self.assertFalse(result["enqueued"])
		analysis = frappe.parse_json(tool.analysis_results)

		rates = {row["rate"] for row in analysis["vat_rates"]}
		self.assertTrue({20.0, 5.5}.issubset(rates))
		self.assertEqual(analysis["party_countries"]["France"]["classification"], "Domestic")
		self.assertEqual(analysis["party_countries"]["Germany"]["classification"], "EU")
		self.assertEqual(analysis["party_countries"]["United States"]["classification"], "Export")

		ttc_shares = {
			(row["group_type"], row["party_group"]): row["ttc_share"] for row in analysis["group_ttc"]
		}
		self.assertEqual(ttc_shares[("Customer Group", "_Test VATMIG Particuliers")], 100)

		sales_templates = analysis["templates"]["Sales"]
		self.assertTrue(sales_templates[f"_Test VATMIG TVA 20% TTC - {ABBR}"]["vat_inclusive"])
		self.assertFalse(sales_templates[f"_Test VATMIG TVA 20% - {ABBR}"]["vat_inclusive"])

		# --- Step 1: Tax categories
		tool.propose_tax_categories()
		proposed_names = {row.proposed_name for row in tool.tax_categories}
		self.assertEqual(proposed_names, {"National", "EU", "Outside EU / Export", "National - TTC"})

		tool.apply_tax_categories()
		for row in tool.tax_categories:
			self.assertIn(row.status, ("Created", "Already exists"))
			self.assertTrue(frappe.db.exists("Tax Category", row.existing_tax_category))

		# Idempotency
		categories_before = frappe.db.count("Tax Category")
		tool.apply_tax_categories()
		self.assertEqual(frappe.db.count("Tax Category"), categories_before)

		# --- Step 2: Countries and parties
		tool.propose_country_mappings()
		mappings = {row.country: row.tax_category for row in tool.country_mappings}
		self.assertEqual(mappings["France"], "National")
		self.assertEqual(mappings["Germany"], "EU")
		self.assertEqual(mappings["United States"], "Outside EU / Export")

		group_mappings = {
			(row.group_type, row.party_group): row.tax_category_override for row in tool.group_mappings
		}
		self.assertEqual(group_mappings[("Customer Group", "_Test VATMIG Particuliers")], "National - TTC")

		tool.apply_country_mappings()
		self.assertEqual(frappe.db.get_value("Country", "France", "default_tax_category"), "National")

		# fetch_from on a new address, fetch_if_empty preserves explicit values
		fetch_customer = self._make_customer("_Test VATMIG Customer Fetch", "_Test VATMIG Pros")
		fetched_address = self._make_address("_Test VATMIG Fetched", "Germany", "Customer", fetch_customer)
		self.assertEqual(fetched_address.tax_category, "EU")
		manual_category = self._make_tax_category("_Test VATMIG Manual")
		manual_address = self._make_address(
			"_Test VATMIG Manual", "Germany", "Customer", fetch_customer, tax_category=manual_category
		)
		self.assertEqual(manual_address.tax_category, manual_category)

		# --- Bulk party assignment
		tool.apply_party_assignments()
		tool.reload()
		self.assertEqual(frappe.db.get_value("Customer", self.fr_pro_customer, "tax_category"), "National")
		self.assertEqual(
			frappe.db.get_value("Customer", self.fr_b2c_customer, "tax_category"), "National - TTC"
		)
		self.assertEqual(frappe.db.get_value("Customer", self.de_customer, "tax_category"), "EU")
		self.assertEqual(
			frappe.db.get_value("Customer", self.us_customer, "tax_category"), "Outside EU / Export"
		)
		self.assertEqual(frappe.db.get_value("Supplier", self.fr_supplier, "tax_category"), "National")
		self.assertEqual(frappe.db.get_value("Address", self.de_address, "tax_category"), "EU")
		# Addresses of parties with a group override carry the override too,
		# since the address tax category wins on transactions
		self.assertEqual(
			frappe.db.get_value("Address", self.fr_b2c_address, "tax_category"), "National - TTC"
		)
		# Explicit values are preserved without the overwrite flag
		self.assertEqual(frappe.db.get_value("Address", manual_address.name, "tax_category"), manual_category)

		# --- Step 3: Item taxes
		tool.propose_item_taxes()
		templates_by_rate = {row.tax_rate: row for row in tool.item_tax_templates}
		self.assertIn(20.0, templates_by_rate)
		self.assertIn(5.5, templates_by_rate)
		self.assertIn(0.0, templates_by_rate)
		self.assertEqual(templates_by_rate[20.0].sales_account, self.vat_20_account)
		self.assertEqual(templates_by_rate[20.0].purchase_account, self.vat_purchase_account)

		tool.apply_item_tax_templates()
		template_20 = frappe.db.get_value(
			"Item Tax Template", {"title": templates_by_rate[20.0].template_name, "company": COMPANY}
		)
		self.assertTrue(template_20)
		template_20_doc = frappe.get_doc("Item Tax Template", template_20)
		self.assertEqual(
			{(row.tax_type, row.tax_rate) for row in template_20_doc.taxes},
			{(self.vat_20_account, 20.0), (self.vat_purchase_account, 20.0)},
		)
		# The 0% template covers every VAT account found
		template_0 = frappe.db.get_value(
			"Item Tax Template", {"title": templates_by_rate[0.0].template_name, "company": COMPANY}
		)
		template_0_doc = frappe.get_doc("Item Tax Template", template_0)
		self.assertEqual(
			{row.tax_type for row in template_0_doc.taxes},
			{self.vat_20_account, self.vat_55_account, self.vat_purchase_account},
		)

		tool.propose_item_group_taxes()
		proposals = {
			(row.item_group, row.tax_category): row.item_tax_template for row in tool.item_group_taxes
		}
		self.assertEqual(proposals[("_Test VATMIG Produits", "National")], template_20)
		self.assertEqual(proposals[("_Test VATMIG Produits", "EU")], template_0)
		food_template = frappe.db.get_value(
			"Item Tax Template", {"title": templates_by_rate[5.5].template_name, "company": COMPANY}
		)
		self.assertEqual(proposals[("_Test VATMIG Alimentaire", "National")], food_template)

		tool.apply_item_group_taxes()
		item_group_doc = frappe.get_doc("Item Group", "_Test VATMIG Produits")
		covered = {row.tax_category: row.item_tax_template for row in item_group_doc.taxes}
		self.assertEqual(covered["National"], template_20)
		self.assertEqual(covered["Outside EU / Export"], template_0)

		# Item level resolution through the item group cascade
		from erpnext.stock.get_item_details import get_item_tax_template

		resolved = get_item_tax_template(
			frappe._dict(
				{
					"item_code": self.std_item,
					"company": COMPANY,
					"tax_category": "EU",
					"doctype": "Sales Invoice",
					"posting_date": nowdate(),
				}
			)
		)
		self.assertEqual(resolved, template_0)

		# --- Step 4: Determination
		# Before any determination exists, diagnostics flag the unresolved categories
		diagnostics = tool.run_diagnostics()
		self.assertIn("No taxes template can be determined", diagnostics)

		tool.propose_determination()
		self.assertEqual(len(tool.determination), 8)  # 4 categories x Sales / Purchase
		mechanisms = {(row.tax_category, row.tax_type): row.mechanism for row in tool.determination}
		# One template can only carry one tax category: the dominant template is
		# tagged for National, EU and Export get Tax Rules; the TTC variant is a
		# dedicated copy, so it can carry its own tag.
		self.assertEqual(mechanisms[("National", "Sales")], "Template Tax Category")
		self.assertEqual(mechanisms[("National - TTC", "Sales")], "Template Tax Category")
		self.assertEqual(mechanisms[("EU", "Sales")], "Tax Rule")
		self.assertEqual(mechanisms[("Outside EU / Export", "Sales")], "Tax Rule")
		ttc_rows = [row for row in tool.determination if row.tax_category == "National - TTC"]
		self.assertTrue(any(row.needs_ttc_variant for row in ttc_rows if row.tax_type == "Sales"))

		tool.apply_determination()
		# National is carried by the templates themselves, without any Tax Rule
		self.assertEqual(
			frappe.db.get_value("Sales Taxes and Charges Template", self.sales_template_20, "tax_category"),
			"National",
		)
		self.assertEqual(
			frappe.db.get_value(
				"Purchase Taxes and Charges Template", self.purchase_template, "tax_category"
			),
			"National",
		)
		self.assertFalse(frappe.db.exists("Tax Rule", {"tax_category": "National", "company": COMPANY}))
		# The TTC variant is a tagged copy with VAT inclusive rows
		variant_name = frappe.db.get_value(
			"Sales Taxes and Charges Template",
			{"tax_category": "National - TTC", "company": COMPANY},
		)
		self.assertTrue(variant_name)
		variant = frappe.get_doc("Sales Taxes and Charges Template", variant_name)
		self.assertTrue(variant.title.endswith(" - TTC"))
		self.assertTrue(all(row.included_in_print_rate for row in variant.taxes))
		# EU and Export share the dominant template, so they need Tax Rules
		self.assertTrue(
			frappe.db.exists("Tax Rule", {"tax_type": "Sales", "tax_category": "EU", "company": COMPANY})
		)

		# The webshop must not hijack the desk rules (use_for_shopping_cart stays 0)
		self.assertFalse(frappe.db.exists("Tax Rule", {"company": COMPANY, "use_for_shopping_cart": 1}))

		# Party details resolve the tax category and template end to end
		from erpnext.accounts.party import _get_party_details

		party_details = _get_party_details(
			party=self.de_customer,
			party_type="Customer",
			company=COMPANY,
			posting_date=nowdate(),
			doctype="Sales Invoice",
		)
		self.assertEqual(party_details.get("tax_category"), "EU")
		self.assertEqual(party_details.get("taxes_and_charges"), self.sales_template_20)

		# The TTC customer resolves through the template tag, without any Tax Rule
		ttc_party_details = _get_party_details(
			party=self.fr_b2c_customer,
			party_type="Customer",
			company=COMPANY,
			posting_date=nowdate(),
			doctype="Sales Invoice",
		)
		self.assertEqual(ttc_party_details.get("tax_category"), "National - TTC")
		self.assertEqual(ttc_party_details.get("taxes_and_charges"), variant_name)

		# Diagnostics no longer report unresolved categories for the managed set
		resolution = tool._get_live_determination(["National", "EU", "Outside EU / Export", "National - TTC"])
		issues = tool._get_determination_issues(resolution)
		unresolved = [row for row in issues if any(flag["severity"] == "error" for flag in row["flags"])]
		self.assertFalse(unresolved)
		diagnostics = tool.run_diagnostics()
		self.assertIn("Template Tax Category", diagnostics)

		# --- Step 5: Overview
		overview = tool.render_overview()
		self.assertIn("National", overview)
		self.assertIn("_Test VATMIG Produits", overview)
		self.assertIn("Germany", overview)

	def test_zero_rate_template_without_any_taxes_template(self):
		"""A company with VAT accounts but no taxes and charges template yet.

		The analysis only sees accounts already used on a taxes and charges
		template, so it reports none. The 0% row must still be proposed with an
		account and must create a usable template — Item Tax Template rejects a
		template with no tax row, which used to abort the whole step.
		"""
		self._make_company(ZERO_COMPANY, ZERO_ABBR)
		self._make_vat_accounts(ZERO_COMPANY, ZERO_ABBR)

		tool = frappe.get_doc("VAT Configuration Tool")
		tool.company = ZERO_COMPANY
		tool.analysis_period_months = 12
		tool.set("item_tax_templates", [])
		tool.run_analysis()

		analysis = frappe.parse_json(tool.analysis_results)
		self.assertFalse(analysis["vat_accounts"]["Sales"])
		self.assertFalse(analysis["vat_accounts"]["Purchase"])

		tool.propose_item_taxes()
		zero_rows = [row for row in tool.item_tax_templates if flt(row.tax_rate) == 0]
		self.assertEqual(len(zero_rows), 1)
		self.assertTrue(zero_rows[0].sales_account, "the 0% row was proposed with no sales account")
		self.assertTrue(zero_rows[0].purchase_account, "the 0% row was proposed with no purchase account")

		tool.apply_item_tax_templates()
		zero_row = next(row for row in tool.item_tax_templates if flt(row.tax_rate) == 0)
		self.assertEqual(zero_row.status, "Created")

		template = frappe.get_doc("Item Tax Template", zero_row.existing_template)
		self.assertTrue(template.taxes)
		self.assertTrue(all(flt(row.tax_rate) == 0 for row in template.taxes))

	def test_item_tax_template_without_account_is_skipped_not_fatal(self):
		"""A row we cannot resolve an account for must not abort the batch."""
		self._make_company(ZERO_COMPANY, ZERO_ABBR)
		self._make_vat_accounts(ZERO_COMPANY, ZERO_ABBR)

		tool = frappe.get_doc("VAT Configuration Tool")
		tool.company = ZERO_COMPANY
		tool.analysis_period_months = 12
		tool.run_analysis()
		tool.set("item_tax_templates", [])
		tool.append(
			"item_tax_templates",
			{
				"template_name": "_Test VATZERO Orphan 8.5%",
				"tax_rate": 8.5,
				"company": ZERO_COMPANY,
				"create": 1,
				"status": "Proposed",
			},
		)
		tool.save()

		tool.apply_item_tax_templates()

		self.assertEqual(tool.item_tax_templates[0].status, "Skipped")
		self.assertFalse(
			frappe.db.exists(
				"Item Tax Template", {"title": "_Test VATZERO Orphan 8.5%", "company": ZERO_COMPANY}
			)
		)

	def test_item_save_alert_and_optout(self):
		category = self._make_tax_category("_Test VATMIG Alert Category")
		self._make_minimal_tax_rule(category)

		frappe.clear_messages()
		item = self._make_item("_Test VATMIG Alert Item", "All Item Groups")
		self.assertTrue(self._has_coverage_alert())

		with self.change_settings("Accounts Settings", {"disable_item_tax_category_alerts": 1}):
			frappe.clear_messages()
			item.description = "Updated"
			item.save()
			self.assertFalse(self._has_coverage_alert())

	def _has_coverage_alert(self) -> bool:
		return any(
			"No Item Tax Template is defined" in (message.get("message") or "")
			for message in frappe.get_message_log()
		)

	# ----------------------------------------------------------------------
	# Fixtures
	# ----------------------------------------------------------------------
	def _make_fixtures(self):
		self._make_company()
		self._make_vat_accounts()
		self._make_taxes_templates()
		self._make_parties()
		self._make_items()
		self._make_invoices()

	def _make_company(self, company: str = COMPANY, abbr: str = ABBR):
		if frappe.db.exists("Company", company):
			return
		doc = frappe.new_doc("Company")
		doc.company_name = company
		doc.abbr = abbr
		doc.country = "France"
		doc.default_currency = "EUR"
		doc.chart_of_accounts = "Standard"
		doc.insert(ignore_permissions=True)

	def _make_vat_accounts(self, company: str = COMPANY, abbr: str = ABBR):
		self.vat_20_account = self._make_account("TVA collectée 20%", "44571", 20, company, abbr)
		self.vat_55_account = self._make_account("TVA collectée 5.5%", "44572", 5.5, company, abbr)
		self.vat_purchase_account = self._make_account("TVA déductible 20%", "44566", 20, company, abbr)

	def _make_account(
		self,
		account_name: str,
		account_number: str,
		tax_rate: float,
		company: str = COMPANY,
		abbr: str = ABBR,
	) -> str:
		existing = frappe.db.exists("Account", {"account_name": account_name, "company": company})
		if existing:
			return existing
		account = frappe.new_doc("Account")
		account.account_name = account_name
		account.account_number = account_number
		account.account_type = "Tax"
		account.tax_rate = tax_rate
		account.parent_account = f"Duties and Taxes - {abbr}"
		account.company = company
		account.insert()
		return account.name

	def _make_taxes_templates(self):
		self.sales_template_20 = self._make_taxes_template(
			"Sales Taxes and Charges Template", "_Test VATMIG TVA 20%", self.vat_20_account, 20
		)
		self.sales_template_55 = self._make_taxes_template(
			"Sales Taxes and Charges Template", "_Test VATMIG TVA 5.5%", self.vat_55_account, 5.5
		)
		self.sales_template_ttc = self._make_taxes_template(
			"Sales Taxes and Charges Template",
			"_Test VATMIG TVA 20% TTC",
			self.vat_20_account,
			20,
			included_in_print_rate=1,
		)
		self.purchase_template = self._make_taxes_template(
			"Purchase Taxes and Charges Template",
			"_Test VATMIG TVA déductible",
			self.vat_purchase_account,
			20,
		)

	def _make_taxes_template(
		self, doctype: str, title: str, account: str, rate: float, included_in_print_rate: int = 0
	) -> str:
		existing = frappe.db.exists(doctype, {"title": title, "company": COMPANY})
		if existing:
			return existing
		template = frappe.new_doc(doctype)
		template.title = title
		template.company = COMPANY
		row = {
			"charge_type": "On Net Total",
			"account_head": account,
			"rate": rate,
			"description": title,
			"included_in_print_rate": included_in_print_rate,
		}
		if doctype == "Purchase Taxes and Charges Template":
			row["category"] = "Total"
			row["add_deduct_tax"] = "Add"
		template.append("taxes", row)
		template.insert()
		return template.name

	def _make_parties(self):
		self._make_party_group("Customer Group", "_Test VATMIG Particuliers", "All Customer Groups")
		self._make_party_group("Customer Group", "_Test VATMIG Pros", "All Customer Groups")
		self._make_party_group("Supplier Group", "_Test VATMIG Fournisseurs", "All Supplier Groups")

		self.fr_pro_customer = self._make_customer("_Test VATMIG Customer FR Pro", "_Test VATMIG Pros")
		self.fr_b2c_customer = self._make_customer(
			"_Test VATMIG Customer FR B2C", "_Test VATMIG Particuliers"
		)
		self.de_customer = self._make_customer("_Test VATMIG Customer DE", "_Test VATMIG Pros")
		self.us_customer = self._make_customer("_Test VATMIG Customer US", "_Test VATMIG Pros")
		self.fr_supplier = self._make_supplier("_Test VATMIG Supplier FR", "_Test VATMIG Fournisseurs")

		self._make_address("_Test VATMIG FR Pro", "France", "Customer", self.fr_pro_customer)
		self.fr_b2c_address = self._make_address(
			"_Test VATMIG FR B2C", "France", "Customer", self.fr_b2c_customer
		).name
		self.de_address = self._make_address("_Test VATMIG DE", "Germany", "Customer", self.de_customer).name
		self._make_address("_Test VATMIG US", "United States", "Customer", self.us_customer)
		self._make_address("_Test VATMIG Supplier FR", "France", "Supplier", self.fr_supplier)

	def _make_party_group(self, doctype: str, name: str, parent: str):
		if frappe.db.exists(doctype, name):
			return
		group = frappe.new_doc(doctype)
		group.set("customer_group_name" if doctype == "Customer Group" else "supplier_group_name", name)
		group.set("parent_customer_group" if doctype == "Customer Group" else "parent_supplier_group", parent)
		group.is_group = 0
		group.insert()

	def _make_customer(self, name: str, customer_group: str) -> str:
		if frappe.db.exists("Customer", name):
			return name
		customer = frappe.new_doc("Customer")
		customer.customer_name = name
		customer.customer_group = customer_group
		customer.territory = "All Territories"
		customer.insert()
		return customer.name

	def _make_supplier(self, name: str, supplier_group: str) -> str:
		if frappe.db.exists("Supplier", name):
			return name
		supplier = frappe.new_doc("Supplier")
		supplier.supplier_name = name
		supplier.supplier_group = supplier_group
		supplier.insert()
		return supplier.name

	def _make_address(
		self, title: str, country: str, link_doctype: str, link_name: str, tax_category: str | None = None
	):
		address = frappe.new_doc("Address")
		address.address_title = title
		address.address_type = "Billing"
		address.address_line1 = "1 rue du Test"
		address.city = "Testville"
		address.country = country
		address.is_primary_address = 1
		if tax_category:
			address.tax_category = tax_category
		address.append("links", {"link_doctype": link_doctype, "link_name": link_name})
		address.insert()
		return address

	def _make_tax_category(self, title: str) -> str:
		if frappe.db.exists("Tax Category", {"title": title}):
			return frappe.db.exists("Tax Category", {"title": title})
		category = frappe.new_doc("Tax Category")
		category.title = title
		category.insert()
		return category.name

	def _make_items(self):
		self._make_item_group("_Test VATMIG Produits")
		self._make_item_group("_Test VATMIG Alimentaire")
		self.std_item = self._make_item("_Test VATMIG Item Std", "_Test VATMIG Produits").name
		self.food_item = self._make_item("_Test VATMIG Item Food", "_Test VATMIG Alimentaire").name

	def _make_item_group(self, name: str):
		if frappe.db.exists("Item Group", name):
			return
		item_group = frappe.new_doc("Item Group")
		item_group.item_group_name = name
		item_group.parent_item_group = "All Item Groups"
		item_group.is_group = 0
		item_group.insert()

	def _make_item(self, item_code: str, item_group: str):
		if frappe.db.exists("Item", item_code):
			return frappe.get_doc("Item", item_code)
		item = frappe.new_doc("Item")
		item.item_code = item_code
		item.item_group = item_group
		item.stock_uom = "Nos"
		item.is_stock_item = 0
		item.insert()
		return item

	def _make_invoices(self):
		for _i in range(3):
			self._make_sales_invoice(self.fr_pro_customer, self.std_item, self.sales_template_20, 20)
		for _i in range(2):
			self._make_sales_invoice(
				self.fr_b2c_customer, self.std_item, self.sales_template_ttc, 20, included_in_print_rate=1
			)
		self._make_sales_invoice(self.fr_pro_customer, self.food_item, self.sales_template_55, 5.5)
		self._make_sales_invoice(self.de_customer, self.std_item, self.sales_template_20, 20)
		self._make_purchase_invoice(self.fr_supplier, self.std_item, self.purchase_template, 20)

	def _make_sales_invoice(
		self, customer: str, item: str, template: str, rate: float, included_in_print_rate: int = 0
	):
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = COMPANY
		invoice.customer = customer
		invoice.currency = "EUR"
		invoice.conversion_rate = 1
		invoice.posting_date = nowdate()
		invoice.due_date = nowdate()
		invoice.append(
			"items",
			{
				"item_code": item,
				"qty": 1,
				"rate": 100,
				"income_account": f"Sales - {ABBR}",
				"cost_center": f"Main - {ABBR}",
			},
		)
		invoice.taxes_and_charges = template
		account = self.vat_20_account if rate == 20 else self.vat_55_account
		invoice.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": account,
				"rate": rate,
				"description": "TVA",
				"included_in_print_rate": included_in_print_rate,
			},
		)
		invoice.set_missing_values()
		invoice.insert()
		invoice.submit()
		return invoice

	def _make_purchase_invoice(self, supplier: str, item: str, template: str, rate: float):
		invoice = frappe.new_doc("Purchase Invoice")
		invoice.company = COMPANY
		invoice.supplier = supplier
		invoice.currency = "EUR"
		invoice.conversion_rate = 1
		invoice.posting_date = nowdate()
		invoice.due_date = nowdate()
		invoice.append(
			"items",
			{
				"item_code": item,
				"qty": 1,
				"rate": 100,
				"expense_account": f"Cost of Goods Sold - {ABBR}",
				"cost_center": f"Main - {ABBR}",
			},
		)
		invoice.taxes_and_charges = template
		invoice.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.vat_purchase_account,
				"rate": rate,
				"description": "TVA",
				"category": "Total",
				"add_deduct_tax": "Add",
			},
		)
		invoice.set_missing_values()
		invoice.insert()
		invoice.submit()
		return invoice

	def _make_minimal_tax_rule(self, tax_category: str):
		self._make_company()
		self._make_vat_accounts()
		template = self._make_taxes_template(
			"Sales Taxes and Charges Template", "_Test VATMIG Alert Template", self.vat_20_account, 20
		)
		if frappe.db.exists(
			"Tax Rule", {"tax_type": "Sales", "tax_category": tax_category, "company": COMPANY}
		):
			return
		tax_rule = frappe.new_doc("Tax Rule")
		tax_rule.tax_type = "Sales"
		tax_rule.tax_category = tax_category
		tax_rule.sales_tax_template = template
		tax_rule.company = COMPANY
		tax_rule.use_for_shopping_cart = 0
		tax_rule.priority = 1
		tax_rule.insert()
