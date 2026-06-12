# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from collections import Counter, defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Count
from frappe.utils import add_months, flt, now_datetime, nowdate
from frappe.utils.background_jobs import enqueue, is_job_enqueued

PROGRESS_EVENT = "france_vat_migration_progress"

# Invoice volume above which the analysis is executed in the background
ANALYSIS_BACKGROUND_THRESHOLD = 50000

# Item group rows above which the item group update is executed in the background
ITEM_GROUP_BACKGROUND_THRESHOLD = 200

PARTY_ASSIGNMENT_COMMIT_BATCH = 200

# EU member states, as lowercase ISO 3166-1 alpha-2 codes (Country.code in frappe)
EU_COUNTRY_CODES = {
	"at",
	"be",
	"bg",
	"cy",
	"cz",
	"de",
	"dk",
	"ee",
	"es",
	"fi",
	"fr",
	"gr",
	"hr",
	"hu",
	"ie",
	"it",
	"lt",
	"lu",
	"lv",
	"mt",
	"nl",
	"pl",
	"pt",
	"ro",
	"se",
	"si",
	"sk",
}

# Countries treated as part of the French VAT territory
FRENCH_VAT_TERRITORY = {"france", "monaco"}


class FranceVATMigrationTool(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.regional.doctype.france_vat_migration_country_mapping.france_vat_migration_country_mapping import (
			FranceVATMigrationCountryMapping,
		)
		from erpnext.regional.doctype.france_vat_migration_group_mapping.france_vat_migration_group_mapping import (
			FranceVATMigrationGroupMapping,
		)
		from erpnext.regional.doctype.france_vat_migration_item_group_tax.france_vat_migration_item_group_tax import (
			FranceVATMigrationItemGroupTax,
		)
		from erpnext.regional.doctype.france_vat_migration_item_tax_template.france_vat_migration_item_tax_template import (
			FranceVATMigrationItemTaxTemplate,
		)
		from erpnext.regional.doctype.france_vat_migration_tax_category.france_vat_migration_tax_category import (
			FranceVATMigrationTaxCategory,
		)
		from erpnext.regional.doctype.france_vat_migration_tax_rule.france_vat_migration_tax_rule import (
			FranceVATMigrationTaxRule,
		)

		analysis_period_months: DF.Int
		analysis_results: DF.JSON | None
		company: DF.Link
		country_mappings: DF.Table[FranceVATMigrationCountryMapping]
		group_mappings: DF.Table[FranceVATMigrationGroupMapping]
		item_group_taxes: DF.Table[FranceVATMigrationItemGroupTax]
		item_tax_templates: DF.Table[FranceVATMigrationItemTaxTemplate]
		last_analysis: DF.Datetime | None
		overwrite_existing_party_tax_category: DF.Check
		tax_categories: DF.Table[FranceVATMigrationTaxCategory]
		tax_rules: DF.Table[FranceVATMigrationTaxRule]
	# end: auto-generated types

	def onload(self) -> None:
		self.set_onload("status_counters", self._get_status_counters())

	# ----------------------------------------------------------------------
	# Analysis
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def run_analysis(self) -> dict:
		"""Analyze the existing tax configuration and store the result.

		Returns a dict with an `enqueued` flag when the volume of invoices
		requires a background job.
		"""
		self._validate_company()

		if self._count_invoices() > ANALYSIS_BACKGROUND_THRESHOLD:
			self.save()
			job_id = "france_vat_migration::analysis"
			if not is_job_enqueued(job_id):
				enqueue(
					run_analysis_job,
					queue="long",
					timeout=3600,
					job_id=job_id,
					now=frappe.conf.developer_mode or frappe.in_test,
				)
			return {"enqueued": True}

		self._run_analysis()
		return {"enqueued": False}

	def _validate_company(self) -> None:
		if not self.company:
			frappe.throw(_("Please select the Company"))

	def _count_invoices(self) -> int:
		filters = {
			"docstatus": 1,
			"company": self.company,
			"posting_date": (">=", self._get_analysis_start_date()),
		}
		return frappe.db.count("Sales Invoice", filters) + frappe.db.count("Purchase Invoice", filters)

	def _get_analysis_start_date(self) -> str:
		return add_months(nowdate(), -1 * (self.analysis_period_months or 24))

	def _run_analysis(self) -> None:
		self._publish_progress(_("Analyzing invoices"), 1, 5)
		sales_usage = self._get_template_usage("Sales Invoice")
		purchase_usage = self._get_template_usage("Purchase Invoice")
		manual_taxes = {
			"Sales": self._count_manual_taxes("Sales Invoice"),
			"Purchase": self._count_manual_taxes("Purchase Invoice"),
		}

		self._publish_progress(_("Analyzing taxes templates"), 2, 5)
		templates = self._get_template_details(sales_usage, purchase_usage)
		vat_rates = self._get_vat_rates(templates)

		self._publish_progress(_("Analyzing customers and suppliers"), 3, 5)
		party_data = self._get_party_countries()
		group_ttc = self._get_group_ttc_shares(sales_usage, purchase_usage, templates)

		self._publish_progress(_("Analyzing items"), 4, 5)
		item_groups = self._get_item_groups(templates)

		self._publish_progress(_("Collecting existing configuration"), 5, 5)
		existing = self._get_existing_configuration()

		results = {
			"company": self.company,
			"sales_template_usage": sales_usage,
			"purchase_template_usage": purchase_usage,
			"manual_taxes": manual_taxes,
			"templates": templates,
			"vat_rates": vat_rates,
			"vat_accounts": self._get_all_vat_accounts(templates),
			"group_ttc": group_ttc,
			"item_groups": item_groups,
			"existing": existing,
			**party_data,
		}
		results["summary_html"] = frappe.render_template(
			"erpnext/regional/doctype/france_vat_migration_tool/analysis_summary.html",
			{"analysis": results},
		)

		self.analysis_results = frappe.as_json(results)
		self.last_analysis = now_datetime()
		self.save()

	def _get_template_usage(self, doctype: str) -> list[dict]:
		invoice = frappe.qb.DocType(doctype)
		if doctype == "Sales Invoice":
			party = frappe.qb.DocType("Customer")
			party_field = invoice.customer
			group_field = party.customer_group
			price_list_field = invoice.selling_price_list
		else:
			party = frappe.qb.DocType("Supplier")
			party_field = invoice.supplier
			group_field = party.supplier_group
			price_list_field = invoice.buying_price_list

		rows = (
			frappe.qb.from_(invoice)
			.join(party)
			.on(party_field == party.name)
			.select(
				invoice.taxes_and_charges.as_("template"),
				group_field.as_("party_group"),
				price_list_field.as_("price_list"),
				Count(invoice.name).as_("invoices"),
			)
			.where(
				(invoice.docstatus == 1)
				& (invoice.company == self.company)
				& (invoice.posting_date >= self._get_analysis_start_date())
			)
			.groupby(invoice.taxes_and_charges, group_field, price_list_field)
		).run(as_dict=True)
		return rows

	def _count_manual_taxes(self, doctype: str) -> int:
		"""Count submitted invoices with taxes but no taxes and charges template."""
		invoice = frappe.qb.DocType(doctype)

		result = (
			frappe.qb.from_(invoice)
			.select(Count(invoice.name))
			.where(
				(invoice.docstatus == 1)
				& (invoice.company == self.company)
				& (invoice.posting_date >= self._get_analysis_start_date())
				& ((invoice.taxes_and_charges.isnull()) | (invoice.taxes_and_charges == ""))
				& (invoice.base_total_taxes_and_charges != 0)
			)
		).run()
		return result[0][0] if result else 0

	def _get_template_details(self, sales_usage: list[dict], purchase_usage: list[dict]) -> dict:
		"""Return the tax rows of each taxes and charges template found in invoices.

		The result is keyed by tax type then template name, since sales and
		purchase templates can share the same name.
		"""
		tax_account_rates = self._get_tax_account_rates()
		templates: dict[str, dict] = {"Sales": {}, "Purchase": {}}

		for tax_type, usage, child_doctype in (
			("Sales", sales_usage, "Sales Taxes and Charges"),
			("Purchase", purchase_usage, "Purchase Taxes and Charges"),
		):
			names = sorted({row["template"] for row in usage if row.get("template")})
			if not names:
				continue

			taxes = frappe.qb.DocType(child_doctype)
			rows = (
				frappe.qb.from_(taxes)
				.select(
					taxes.parent,
					taxes.account_head,
					taxes.rate,
					taxes.included_in_print_rate,
					taxes.charge_type,
				)
				.where((taxes.parenttype == f"{child_doctype} Template") & (taxes.parent.isin(names)))
				.orderby(taxes.parent, taxes.idx)
			).run(as_dict=True)

			for name in names:
				template_rows = [row for row in rows if row.parent == name]
				vat_rows = [row for row in template_rows if row.account_head in tax_account_rates]
				templates[tax_type][name] = {
					"vat_inclusive": any(row.included_in_print_rate for row in template_rows),
					"main_rate": max((flt(row.rate) for row in vat_rows), default=0.0),
					"usage": sum(row["invoices"] for row in usage if row.get("template") == name),
					"rows": [
						{
							"account_head": row.account_head,
							"rate": flt(row.rate),
							"included_in_print_rate": row.included_in_print_rate,
							"charge_type": row.charge_type,
							"is_vat": row.account_head in tax_account_rates,
						}
						for row in template_rows
					],
				}

		return templates

	def _get_tax_account_rates(self) -> dict[str, dict]:
		accounts = frappe.get_all(
			"Account",
			filters={"account_type": "Tax", "disabled": 0, "company": self.company},
			fields=["name", "account_number", "tax_rate"],
		)
		return {account.name: account for account in accounts}

	def _get_vat_rates(self, templates: dict) -> list[dict]:
		"""Return the distinct VAT rates found, with the matching sales and purchase accounts."""
		tax_account_rates = self._get_tax_account_rates()
		sales_accounts: dict[float, Counter] = defaultdict(Counter)
		purchase_accounts: dict[float, Counter] = defaultdict(Counter)

		for tax_type, target in (("Sales", sales_accounts), ("Purchase", purchase_accounts)):
			for details in templates.get(tax_type, {}).values():
				for row in details["rows"]:
					if row["is_vat"]:
						target[flt(row["rate"])][row["account_head"]] += details["usage"] or 1

		rates = []
		for rate in sorted(set(sales_accounts) | set(purchase_accounts), reverse=True):
			rates.append(
				{
					"rate": rate,
					"sales_account": self._get_dominant_account(
						sales_accounts.get(rate), tax_account_rates, "4457", rate
					),
					"purchase_account": self._get_dominant_account(
						purchase_accounts.get(rate), tax_account_rates, "4456", rate
					),
				}
			)
		return rates

	def _get_dominant_account(
		self,
		counter: Counter | None,
		tax_account_rates: dict[str, dict],
		account_number_prefix: str,
		rate: float,
	) -> str | None:
		if counter:
			return counter.most_common(1)[0][0]

		# Fallback on the chart of accounts (Plan Comptable Général prefixes)
		for account in tax_account_rates.values():
			if (account.account_number or "").startswith(account_number_prefix) and flt(
				account.tax_rate
			) == flt(rate):
				return account.name
		return None

	def _get_all_vat_accounts(self, templates: dict) -> dict[str, list[str]]:
		accounts: dict[str, set] = {"Sales": set(), "Purchase": set()}
		for tax_type in ("Sales", "Purchase"):
			for details in templates.get(tax_type, {}).values():
				for row in details["rows"]:
					if row["is_vat"]:
						accounts[tax_type].add(row["account_head"])
		return {tax_type: sorted(values) for tax_type, values in accounts.items()}

	def _get_party_countries(self) -> dict:
		address_links = self._get_party_address_links()
		party_countries: dict[str, dict] = defaultdict(
			lambda: {"customers": 0, "suppliers": 0, "addresses": 0}
		)
		parties_without_address = {"customers": 0, "suppliers": 0}
		parties_with_tax_category = {"customers": 0, "suppliers": 0, "addresses": 0}

		for doctype, key in (("Customer", "customers"), ("Supplier", "suppliers")):
			for party in frappe.get_all(doctype, filters={"disabled": 0}, fields=["name", "tax_category"]):
				if party.tax_category:
					parties_with_tax_category[key] += 1
				country = self._resolve_party_country(address_links.get((doctype, party.name)))
				if country:
					party_countries[country][key] += 1
				else:
					parties_without_address[key] += 1

		seen_addresses = set()
		for addresses in address_links.values():
			for address in addresses:
				if address.name in seen_addresses:
					continue
				seen_addresses.add(address.name)
				if address.country:
					party_countries[address.country]["addresses"] += 1
				if address.tax_category:
					parties_with_tax_category["addresses"] += 1

		for country, counts in party_countries.items():
			counts["classification"] = self._classify_country(country)

		return {
			"party_countries": dict(party_countries),
			"parties_without_address": parties_without_address,
			"parties_with_tax_category": parties_with_tax_category,
		}

	def _get_party_address_links(self) -> dict[tuple[str, str], list]:
		address = frappe.qb.DocType("Address")
		link = frappe.qb.DocType("Dynamic Link")

		rows = (
			frappe.qb.from_(link)
			.join(address)
			.on(link.parent == address.name)
			.select(
				link.link_doctype,
				link.link_name,
				address.name,
				address.country,
				address.tax_category,
				address.is_primary_address,
			)
			.where(
				(link.parenttype == "Address")
				& (link.link_doctype.isin(["Customer", "Supplier"]))
				& (address.disabled == 0)
			)
		).run(as_dict=True)

		address_links: dict[tuple[str, str], list] = defaultdict(list)
		for row in rows:
			address_links[(row.link_doctype, row.link_name)].append(row)
		return address_links

	def _resolve_party_country(self, addresses: list | None) -> str | None:
		if not addresses:
			return None
		primary = [address for address in addresses if address.is_primary_address]
		for address in primary + addresses:
			if address.country:
				return address.country
		return None

	def _classify_country(self, country: str | None) -> str:
		if not country:
			return "Other"

		company_country = frappe.get_cached_value("Company", self.company, "country")
		if country == company_country:
			return "Domestic"

		code = (frappe.get_cached_value("Country", country, "code") or "").lower()
		if company_country == "France" and country.lower() in FRENCH_VAT_TERRITORY:
			return "Domestic"
		if code in EU_COUNTRY_CODES:
			return "EU"
		return "Export"

	def _get_group_ttc_shares(
		self, sales_usage: list[dict], purchase_usage: list[dict], templates: dict
	) -> list[dict]:
		"""Compute the share of VAT inclusive invoices per customer / supplier group."""
		shares = []
		for group_type, tax_type, usage in (
			("Customer Group", "Sales", sales_usage),
			("Supplier Group", "Purchase", purchase_usage),
		):
			totals: dict[str, dict] = defaultdict(lambda: {"invoices": 0, "ttc_invoices": 0})
			for row in usage:
				if not row.get("template") or not row.get("party_group"):
					continue
				totals[row["party_group"]]["invoices"] += row["invoices"]
				if templates.get(tax_type, {}).get(row["template"], {}).get("vat_inclusive"):
					totals[row["party_group"]]["ttc_invoices"] += row["invoices"]

			for group, counts in totals.items():
				if not counts["invoices"]:
					continue
				shares.append(
					{
						"group_type": group_type,
						"party_group": group,
						"invoices": counts["invoices"],
						"ttc_share": flt(counts["ttc_invoices"] / counts["invoices"] * 100, 2),
					}
				)
		return shares

	def _get_item_groups(self, templates: dict) -> list[dict]:
		item_groups = frappe.get_all(
			"Item",
			filters={"disabled": 0},
			fields=["item_group", {"COUNT": "*", "as": "items"}],
			group_by="item_group",
		)

		dominant_rates = self._get_dominant_rates_by_item_group(templates)
		default_rate = self._get_default_rate(templates)

		return [
			{
				"item_group": row.item_group,
				"items": row["items"],
				"dominant_rate": dominant_rates.get(row.item_group, default_rate),
			}
			for row in item_groups
			if row.item_group
		]

	def _get_dominant_rates_by_item_group(self, templates: dict) -> dict[str, float]:
		"""Return the most used VAT rate per item group, based on invoice history.

		The rate is derived from the taxes and charges template of each invoice,
		since item tax templates are usually not configured before this migration.
		"""
		invoice = frappe.qb.DocType("Sales Invoice")
		invoice_item = frappe.qb.DocType("Sales Invoice Item")

		rows = (
			frappe.qb.from_(invoice_item)
			.join(invoice)
			.on(invoice_item.parent == invoice.name)
			.select(
				invoice_item.item_group,
				invoice.taxes_and_charges.as_("template"),
				Count(invoice_item.name).as_("lines"),
			)
			.where(
				(invoice.docstatus == 1)
				& (invoice.company == self.company)
				& (invoice.posting_date >= self._get_analysis_start_date())
				& (invoice.taxes_and_charges.isnotnull())
				& (invoice.taxes_and_charges != "")
			)
			.groupby(invoice_item.item_group, invoice.taxes_and_charges)
		).run(as_dict=True)

		sales_templates = templates.get("Sales", {})
		rates_by_group: dict[str, Counter] = defaultdict(Counter)
		for row in rows:
			if not row.item_group or row.template not in sales_templates:
				continue
			rates_by_group[row.item_group][sales_templates[row.template]["main_rate"]] += row.lines

		return {group: counter.most_common(1)[0][0] for group, counter in rates_by_group.items()}

	def _get_default_rate(self, templates: dict) -> float:
		"""Return the most used VAT rate overall, falling back on the French standard rate."""
		counter: Counter = Counter()
		for tax_type in ("Sales", "Purchase"):
			for details in templates.get(tax_type, {}).values():
				if details["main_rate"]:
					counter[details["main_rate"]] += details["usage"] or 1
		return counter.most_common(1)[0][0] if counter else 20.0

	def _get_existing_configuration(self) -> dict:
		item_tax = frappe.qb.DocType("Item Tax")
		item_group_taxes = (
			frappe.qb.from_(item_tax)
			.select(item_tax.parent, item_tax.tax_category, item_tax.item_tax_template)
			.where(item_tax.parenttype == "Item Group")
		).run(as_dict=True)

		return {
			"tax_categories": frappe.get_all("Tax Category", fields=["name", "title", "disabled"]),
			"tax_rules": frappe.get_all(
				"Tax Rule",
				filters={"company": self.company},
				fields=["name", "tax_type", "tax_category", "use_for_shopping_cart"],
			),
			"item_tax_templates": frappe.get_all(
				"Item Tax Template", filters={"company": self.company}, fields=["name", "title"]
			),
			"item_group_taxes": item_group_taxes,
		}

	# ----------------------------------------------------------------------
	# Step 1 - Tax Categories
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def propose_tax_categories(self) -> None:
		analysis = self._get_analysis()
		classifications = {counts.get("classification") for counts in analysis["party_countries"].values()}

		proposals = [{"proposed_name": _("National"), "classification": "Domestic", "vat_inclusive": 0}]
		if "EU" in classifications:
			proposals.append({"proposed_name": _("EU"), "classification": "EU", "vat_inclusive": 0})
		if "Export" in classifications:
			proposals.append(
				{"proposed_name": _("Outside EU / Export"), "classification": "Export", "vat_inclusive": 0}
			)
		if self._has_mixed_vat_inclusion(analysis):
			proposals.append(
				{
					"proposed_name": _("National") + " - TTC",
					"classification": "Domestic",
					"vat_inclusive": 1,
				}
			)

		self.set("tax_categories", [])
		for proposal in proposals:
			existing = frappe.db.exists("Tax Category", {"title": proposal["proposed_name"]})
			row = self.append("tax_categories", proposal)
			row.existing_tax_category = existing
			row.status = "Already exists" if existing else "Proposed"
		self.save()

	def _has_mixed_vat_inclusion(self, analysis: dict) -> bool:
		invoices = 0
		ttc_invoices = 0
		for row in analysis.get("group_ttc", []):
			invoices += row["invoices"]
			ttc_invoices += row["invoices"] * row["ttc_share"] / 100
		return 0 < ttc_invoices < invoices

	@frappe.whitelist()
	def apply_tax_categories(self) -> None:
		for row in self.tax_categories:
			if row.status in ("Already exists", "Created"):
				continue
			if not row.create:
				row.status = "Skipped"
				continue

			existing = frappe.db.exists("Tax Category", {"title": row.proposed_name})
			if existing:
				row.existing_tax_category = existing
				row.status = "Already exists"
				continue

			tax_category = frappe.new_doc("Tax Category")
			tax_category.title = row.proposed_name
			tax_category.insert()
			row.existing_tax_category = tax_category.name
			row.status = "Created"
		self.save()

	def _get_managed_categories(self) -> list[dict]:
		"""Return the tax categories handled by the tool, once created."""
		categories = []
		for row in self.tax_categories:
			if row.status in ("Already exists", "Created") and row.existing_tax_category:
				categories.append(
					{
						"tax_category": row.existing_tax_category,
						"classification": row.classification,
						"vat_inclusive": row.vat_inclusive,
					}
				)
		if not categories:
			frappe.throw(_("Please create the Tax Categories first (step 1)"))
		return categories

	def _get_category_by_classification(self, classification: str, vat_inclusive: int = 0) -> str | None:
		for category in self._get_managed_categories():
			if category["classification"] == classification and category["vat_inclusive"] == vat_inclusive:
				return category["tax_category"]
		return None

	# ----------------------------------------------------------------------
	# Step 2 - Countries & Parties
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def propose_country_mappings(self) -> None:
		analysis = self._get_analysis()
		export_category = self._get_category_by_classification("Export")

		self.set("country_mappings", [])
		for country in sorted(analysis["party_countries"]):
			counts = analysis["party_countries"][country]
			classification = counts.get("classification") or "Other"
			tax_category = self._get_category_by_classification(classification) or (
				export_category if classification == "Other" else None
			)
			self.append(
				"country_mappings",
				{
					"country": country,
					"classification": classification,
					"customers": counts.get("customers", 0),
					"suppliers": counts.get("suppliers", 0),
					"addresses": counts.get("addresses", 0),
					"tax_category": tax_category,
					"status": "Proposed",
				},
			)

		self._propose_group_mappings(analysis)
		self.save()

	def _propose_group_mappings(self, analysis: dict) -> None:
		ttc_category = self._get_category_by_classification("Domestic", vat_inclusive=1)

		self.set("group_mappings", [])
		for row in analysis.get("group_ttc", []):
			if not row["ttc_share"]:
				continue
			self.append(
				"group_mappings",
				{
					"group_type": row["group_type"],
					"party_group": row["party_group"],
					"ttc_share": row["ttc_share"],
					"vat_inclusive": 1 if row["ttc_share"] > 50 else 0,
					"tax_category_override": ttc_category if row["ttc_share"] > 50 else None,
					"status": "Proposed",
				},
			)

	@frappe.whitelist()
	def apply_country_mappings(self) -> None:
		for row in self.country_mappings:
			if not row.apply or not row.tax_category:
				continue
			frappe.db.set_value("Country", row.country, "default_tax_category", row.tax_category)
			row.status = "Applied"
		frappe.clear_cache(doctype="Country")
		self.save()

	@frappe.whitelist()
	def apply_party_assignments(self) -> dict:
		self._validate_company()
		self.save()

		job_id = "france_vat_migration::parties"
		if not is_job_enqueued(job_id):
			enqueue(
				run_party_assignment_job,
				queue="long",
				timeout=7200,
				job_id=job_id,
				now=frappe.conf.developer_mode or frappe.in_test,
			)
		return {"enqueued": True}

	def assign_party_tax_categories(self) -> None:
		"""Set the tax category on customers, suppliers and addresses in bulk."""
		country_map = {
			row.country: row.tax_category for row in self.country_mappings if row.apply and row.tax_category
		}
		group_overrides = {
			(row.group_type, row.party_group): row.tax_category_override
			for row in self.group_mappings
			if row.apply and row.vat_inclusive and row.tax_category_override
		}
		address_links = self._get_party_address_links()

		updates: list[tuple[str, str, str]] = []
		for doctype, group_type, group_field in (
			("Customer", "Customer Group", "customer_group"),
			("Supplier", "Supplier Group", "supplier_group"),
		):
			parties = frappe.get_all(
				doctype, filters={"disabled": 0}, fields=["name", "tax_category", group_field]
			)
			for party in parties:
				if party.tax_category and not self.overwrite_existing_party_tax_category:
					continue
				country = self._resolve_party_country(address_links.get((doctype, party.name)))
				tax_category = group_overrides.get((group_type, party.get(group_field))) or country_map.get(
					country
				)
				if tax_category and tax_category != party.tax_category:
					updates.append((doctype, party.name, tax_category))

		seen_addresses = set()
		for addresses in address_links.values():
			for address in addresses:
				if address.name in seen_addresses:
					continue
				seen_addresses.add(address.name)
				if address.tax_category and not self.overwrite_existing_party_tax_category:
					continue
				tax_category = country_map.get(address.country)
				if tax_category and tax_category != address.tax_category:
					updates.append(("Address", address.name, tax_category))

		total = len(updates)
		for index, (doctype, name, tax_category) in enumerate(updates):
			frappe.db.set_value(doctype, name, "tax_category", tax_category)
			if index % PARTY_ASSIGNMENT_COMMIT_BATCH == 0 or index == total - 1:
				if not frappe.in_test:
					frappe.db.commit()  # nosemgrep
				self._publish_progress(
					_("Assigning tax categories"),
					index + 1,
					total,
					_("{0} of {1} records updated").format(index + 1, total),
				)

		if not total:
			self._publish_progress(_("Assigning tax categories"), 1, 1, _("Nothing to update"))

	# ----------------------------------------------------------------------
	# Step 3 - Item Taxes
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def propose_item_taxes(self) -> None:
		analysis = self._get_analysis()
		rates = list(analysis.get("vat_rates", []))
		if not any(flt(rate["rate"]) == 0 for rate in rates):
			vat_accounts = analysis.get("vat_accounts", {})
			rates.append(
				{
					"rate": 0.0,
					"sales_account": (vat_accounts.get("Sales") or [None])[0],
					"purchase_account": (vat_accounts.get("Purchase") or [None])[0],
				}
			)

		self.set("item_tax_templates", [])
		for rate in sorted(rates, key=lambda row: flt(row["rate"]), reverse=True):
			template_name = self._get_item_tax_template_name(flt(rate["rate"]))
			existing = frappe.db.exists(
				"Item Tax Template", {"title": template_name, "company": self.company}
			)
			self.append(
				"item_tax_templates",
				{
					"template_name": template_name,
					"tax_rate": flt(rate["rate"]),
					"sales_account": rate.get("sales_account"),
					"purchase_account": rate.get("purchase_account"),
					"company": self.company,
					"existing_template": existing,
					"status": "Already exists" if existing else "Proposed",
				},
			)
		self.save()

	def _get_item_tax_template_name(self, rate: float) -> str:
		formatted_rate = frappe.format(rate, {"fieldtype": "Float"}).rstrip("0").rstrip(".,") or "0"
		return _("VAT {0}%").format(formatted_rate)

	@frappe.whitelist()
	def apply_item_tax_templates(self) -> None:
		analysis = self._get_analysis()
		vat_accounts = analysis.get("vat_accounts", {"Sales": [], "Purchase": []})

		for row in self.item_tax_templates:
			if row.status in ("Already exists", "Created"):
				continue
			if not row.create:
				row.status = "Skipped"
				continue

			existing = frappe.db.exists(
				"Item Tax Template", {"title": row.template_name, "company": self.company}
			)
			if existing:
				row.existing_template = existing
				row.status = "Already exists"
				continue

			template = frappe.new_doc("Item Tax Template")
			template.title = row.template_name
			template.company = self.company
			for account in self._get_template_accounts(row, vat_accounts):
				template.append("taxes", {"tax_type": account, "tax_rate": row.tax_rate})
			template.insert()
			row.existing_template = template.name
			row.status = "Created"
		self.save()

	def _get_template_accounts(self, row, vat_accounts: dict) -> list[str]:
		"""Return the tax accounts for an item tax template row.

		The 0% template covers every VAT account found in the analysis so that
		any taxes and charges template gets its rates zeroed for exempt items.
		"""
		if flt(row.tax_rate) == 0:
			accounts = set(vat_accounts.get("Sales", [])) | set(vat_accounts.get("Purchase", []))
			accounts.update(account for account in (row.sales_account, row.purchase_account) if account)
			return sorted(accounts)
		return [account for account in (row.sales_account, row.purchase_account) if account]

	@frappe.whitelist()
	def propose_item_group_taxes(self) -> None:
		analysis = self._get_analysis()
		categories = self._get_managed_categories()
		templates_by_rate = {
			flt(row.tax_rate): row.existing_template
			for row in self.item_tax_templates
			if row.existing_template
		}
		if not templates_by_rate:
			frappe.throw(_("Please create the Item Tax Templates first"))

		item_tax = frappe.qb.DocType("Item Tax")
		covered = {
			(row.parent, row.tax_category)
			for row in (
				frappe.qb.from_(item_tax)
				.select(item_tax.parent, item_tax.tax_category)
				.where(item_tax.parenttype == "Item Group")
			).run(as_dict=True)
		}

		self.set("item_group_taxes", [])
		for item_group in analysis.get("item_groups", []):
			for category in categories:
				if category["classification"] in ("EU", "Export"):
					template = templates_by_rate.get(0.0)
				else:
					template = templates_by_rate.get(flt(item_group["dominant_rate"]))

				already_covered = (item_group["item_group"], category["tax_category"]) in covered
				self.append(
					"item_group_taxes",
					{
						"item_group": item_group["item_group"],
						"tax_category": category["tax_category"],
						"item_tax_template": template,
						"already_covered": already_covered,
						"apply": 0 if already_covered else 1,
						"status": "Skipped" if already_covered else "Proposed",
					},
				)
		self.save()

	@frappe.whitelist()
	def apply_item_group_taxes(self) -> dict:
		rows = [row for row in self.item_group_taxes if row.apply and row.item_tax_template]
		if len(rows) > ITEM_GROUP_BACKGROUND_THRESHOLD:
			self.save()
			job_id = "france_vat_migration::item_groups"
			if not is_job_enqueued(job_id):
				enqueue(
					run_item_group_taxes_job,
					queue="long",
					timeout=7200,
					job_id=job_id,
					now=frappe.conf.developer_mode or frappe.in_test,
				)
			return {"enqueued": True}

		self.update_item_group_taxes()
		return {"enqueued": False}

	def update_item_group_taxes(self) -> None:
		rows_by_group: dict[str, list] = defaultdict(list)
		for row in self.item_group_taxes:
			if row.apply and row.item_tax_template:
				rows_by_group[row.item_group].append(row)

		total = len(rows_by_group)
		for index, (item_group, rows) in enumerate(rows_by_group.items()):
			item_group_doc = frappe.get_doc("Item Group", item_group)
			covered_categories = {tax.tax_category for tax in item_group_doc.get("taxes", [])}

			changed = False
			for row in rows:
				if row.tax_category in covered_categories:
					row.already_covered = 1
					row.status = "Skipped"
					continue
				item_group_doc.append(
					"taxes", {"item_tax_template": row.item_tax_template, "tax_category": row.tax_category}
				)
				covered_categories.add(row.tax_category)
				row.status = "Applied"
				changed = True

			if changed:
				item_group_doc.save()
			self._publish_progress(_("Updating item groups"), index + 1, total)
		self.save()

	# ----------------------------------------------------------------------
	# Step 4 - Tax Rules
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def propose_tax_rules(self) -> None:
		analysis = self._get_analysis()
		categories = self._get_managed_categories()
		dominant_templates = {
			"Sales": self._get_dominant_template(analysis, "Sales"),
			"Purchase": self._get_dominant_template(analysis, "Purchase"),
		}

		self.set("tax_rules", [])
		for category in categories:
			for tax_type in ("Sales", "Purchase"):
				template = dominant_templates[tax_type]
				if not template:
					continue

				template_inclusive = (
					analysis["templates"].get(tax_type, {}).get(template, {}).get("vat_inclusive")
				)
				existing_rule = frappe.db.exists(
					"Tax Rule",
					{
						"tax_type": tax_type,
						"tax_category": category["tax_category"],
						"company": self.company,
						"use_for_shopping_cart": 0,
					},
				)
				self.append(
					"tax_rules",
					{
						"tax_type": tax_type,
						"tax_category": category["tax_category"],
						"sales_tax_template": template if tax_type == "Sales" else None,
						"purchase_tax_template": template if tax_type == "Purchase" else None,
						"needs_ttc_variant": 1 if category["vat_inclusive"] and not template_inclusive else 0,
						"existing_rule": existing_rule,
						"apply": 0 if existing_rule else 1,
						"status": "Already exists" if existing_rule else "Proposed",
					},
				)
		self.save()

	def _get_dominant_template(self, analysis: dict, tax_type: str) -> str | None:
		counter: Counter = Counter()
		usage_key = "sales_template_usage" if tax_type == "Sales" else "purchase_template_usage"
		for row in analysis.get(usage_key, []):
			if row.get("template"):
				counter[row["template"]] += row["invoices"]
		return counter.most_common(1)[0][0] if counter else None

	@frappe.whitelist()
	def apply_tax_rules(self) -> None:
		from erpnext.accounts.doctype.tax_rule.tax_rule import ConflictingTaxRule

		failures = []
		for row in self.tax_rules:
			if row.status in ("Already exists", "Created"):
				continue
			if not row.apply:
				row.status = "Skipped"
				continue

			template = row.sales_tax_template if row.tax_type == "Sales" else row.purchase_tax_template
			if not template:
				row.status = "Skipped"
				continue

			if row.needs_ttc_variant:
				template = self._get_or_create_ttc_variant(row.tax_type, template)

			tax_rule = frappe.new_doc("Tax Rule")
			tax_rule.tax_type = row.tax_type
			tax_rule.tax_category = row.tax_category
			tax_rule.company = self.company
			tax_rule.use_for_shopping_cart = 0
			tax_rule.priority = 1
			if row.tax_type == "Sales":
				tax_rule.sales_tax_template = template
			else:
				tax_rule.purchase_tax_template = template

			try:
				tax_rule.insert()
				row.existing_rule = tax_rule.name
				row.status = "Created"
			except ConflictingTaxRule:
				row.status = "Failed"
				failures.append(
					_("Row #{0}: a conflicting Tax Rule already exists for {1} / {2}").format(
						row.idx, _(row.tax_type), row.tax_category
					)
				)

		self.save()
		if failures:
			frappe.msgprint(
				"<br>".join(failures),
				title=_("Conflicting Tax Rules"),
				indicator="orange",
			)

	def _get_or_create_ttc_variant(self, tax_type: str, template: str) -> str:
		"""Return a copy of the taxes template with all rows included in print rate."""
		doctype = (
			"Sales Taxes and Charges Template"
			if tax_type == "Sales"
			else "Purchase Taxes and Charges Template"
		)
		source = frappe.get_doc(doctype, template)
		title = f"{source.title} - TTC"

		existing = frappe.db.exists(doctype, {"title": title, "company": self.company})
		if existing:
			return existing

		variant = frappe.copy_doc(source)
		variant.title = title
		variant.is_default = 0
		for tax in variant.taxes:
			tax.included_in_print_rate = 1
		variant.insert()
		return variant.name

	# ----------------------------------------------------------------------
	# Step 5 - Overview
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def render_overview(self) -> str:
		"""Render an overview of the live tax determination configuration."""
		self._validate_company()
		return frappe.render_template(
			"erpnext/regional/doctype/france_vat_migration_tool/overview.html",
			self._get_overview_context(),
		)

	def _get_overview_context(self) -> dict:
		categories = frappe.get_all(
			"Tax Category", filters={"disabled": 0}, fields=["name", "title"], order_by="title"
		)
		category_names = [category.name for category in categories]

		countries = frappe.get_all(
			"Country",
			filters={"default_tax_category": ("is", "set")},
			fields=["name", "default_tax_category"],
			order_by="name",
		)

		tax_rules = frappe.get_all(
			"Tax Rule",
			filters={"company": self.company, "use_for_shopping_cart": 0},
			fields=["tax_type", "tax_category", "sales_tax_template", "purchase_tax_template", "priority"],
			order_by="tax_category, tax_type",
		)
		inclusive_templates = self._get_inclusive_templates(tax_rules)

		item_tax = frappe.qb.DocType("Item Tax")
		item_group_taxes = (
			frappe.qb.from_(item_tax)
			.select(item_tax.parent, item_tax.tax_category, item_tax.item_tax_template)
			.where(item_tax.parenttype == "Item Group")
		).run(as_dict=True)

		item_groups_with_items = {
			row.item_group
			for row in frappe.get_all(
				"Item", filters={"disabled": 0}, fields=["item_group"], group_by="item_group"
			)
			if row.item_group
		}
		matrix: dict[str, dict] = defaultdict(dict)
		for row in item_group_taxes:
			matrix[row.parent][row.tax_category or ""] = row.item_tax_template
		for item_group in item_groups_with_items:
			matrix.setdefault(item_group, {})

		template_rates = {
			row.parent: flt(row.tax_rate)
			for row in frappe.get_all(
				"Item Tax Template Detail",
				filters={"parenttype": "Item Tax Template"},
				fields=["parent", "tax_rate"],
				order_by="idx",
			)
		}

		coverage = {}
		for doctype, key in (("Customer", "customers"), ("Supplier", "suppliers"), ("Address", "addresses")):
			filters = {"disabled": 0}
			coverage[key] = {
				"total": frappe.db.count(doctype, filters),
				"with_tax_category": frappe.db.count(doctype, {**filters, "tax_category": ("is", "set")}),
			}

		return {
			"company": self.company,
			"generated_on": frappe.format(now_datetime(), {"fieldtype": "Datetime"}),
			"categories": categories,
			"category_names": category_names,
			"countries": countries,
			"tax_rules": tax_rules,
			"inclusive_templates": inclusive_templates,
			"matrix": dict(sorted(matrix.items())),
			"template_rates": template_rates,
			"coverage": coverage,
		}

	def _get_inclusive_templates(self, tax_rules: list[dict]) -> set[str]:
		inclusive = set()
		for child_doctype, parent_doctype, field in (
			("Sales Taxes and Charges", "Sales Taxes and Charges Template", "sales_tax_template"),
			("Purchase Taxes and Charges", "Purchase Taxes and Charges Template", "purchase_tax_template"),
		):
			templates = sorted({rule.get(field) for rule in tax_rules if rule.get(field)})
			if not templates:
				continue
			taxes = frappe.qb.DocType(child_doctype)
			rows = (
				frappe.qb.from_(taxes)
				.select(taxes.parent)
				.distinct()
				.where(
					(taxes.parenttype == parent_doctype)
					& (taxes.parent.isin(templates))
					& (taxes.included_in_print_rate == 1)
				)
			).run()
			inclusive.update(row[0] for row in rows)
		return inclusive

	# ----------------------------------------------------------------------
	# Helpers
	# ----------------------------------------------------------------------
	def _get_analysis(self) -> dict:
		if not self.analysis_results:
			frappe.throw(_("Please run the analysis first"))
		return frappe.parse_json(self.analysis_results)

	def _get_status_counters(self) -> dict:
		return {
			"tax_categories": self._count_rows(self.tax_categories, ("Created", "Already exists")),
			"country_mappings": self._count_rows(self.country_mappings, ("Applied",)),
			"item_tax_templates": self._count_rows(self.item_tax_templates, ("Created", "Already exists")),
			"item_group_taxes": self._count_rows(self.item_group_taxes, ("Applied", "Skipped")),
			"tax_rules": self._count_rows(self.tax_rules, ("Created", "Already exists")),
		}

	def _count_rows(self, rows: list, done_statuses: tuple) -> dict:
		return {
			"total": len(rows),
			"done": len([row for row in rows if row.status in done_statuses]),
		}

	def _publish_progress(self, title: str, count: int, total: int, message: str | None = None) -> None:
		frappe.publish_realtime(
			PROGRESS_EVENT,
			{
				"title": title,
				"count": count,
				"total": total,
				"message": message or title,
			},
			user=frappe.session.user,
		)


def run_analysis_job() -> None:
	"""Background job entry point for the configuration analysis."""
	tool: FranceVATMigrationTool = frappe.get_doc("France VAT Migration Tool")  # type: ignore
	try:
		tool._run_analysis()
	except Exception:
		frappe.log_error(frappe.get_traceback(), "France VAT Migration Tool - Analysis")
		raise


def run_party_assignment_job() -> None:
	"""Background job entry point for the bulk party tax category assignment."""
	tool: FranceVATMigrationTool = frappe.get_doc("France VAT Migration Tool")  # type: ignore
	try:
		tool.assign_party_tax_categories()
	except Exception:
		frappe.log_error(frappe.get_traceback(), "France VAT Migration Tool - Party Assignment")
		raise


def run_item_group_taxes_job() -> None:
	"""Background job entry point for the bulk item group taxes update."""
	tool: FranceVATMigrationTool = frappe.get_doc("France VAT Migration Tool")  # type: ignore
	try:
		tool.update_item_group_taxes()
	except Exception:
		frappe.log_error(frappe.get_traceback(), "France VAT Migration Tool - Item Group Taxes")
		raise
