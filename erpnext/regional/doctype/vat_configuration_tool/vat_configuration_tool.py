# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from collections import Counter, defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Count
from frappe.utils import add_months, flt, now_datetime, nowdate
from frappe.utils.background_jobs import enqueue, is_job_enqueued

PROGRESS_EVENT = "vat_configuration_progress"

#: @dokos: the tool's own coarse classification -> ``Tax Category.vat_classification``, the
#: value the VAT declaration reads to place a category's operations on a CA3 line.
TOOL_TO_VAT_CLASSIFICATION = {
	"Domestic": "Domestic",
	"EU": "EU services",
	"Export": "Export",
	"Other": "Not taxable",
}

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


class VATConfigurationTool(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.regional.doctype.vat_configuration_country_mapping.vat_configuration_country_mapping import (
			VATConfigurationCountryMapping,
		)
		from erpnext.regional.doctype.vat_configuration_determination.vat_configuration_determination import (
			VATConfigurationDetermination,
		)
		from erpnext.regional.doctype.vat_configuration_group_mapping.vat_configuration_group_mapping import (
			VATConfigurationGroupMapping,
		)
		from erpnext.regional.doctype.vat_configuration_item_group_tax.vat_configuration_item_group_tax import (
			VATConfigurationItemGroupTax,
		)
		from erpnext.regional.doctype.vat_configuration_item_tax_template.vat_configuration_item_tax_template import (
			VATConfigurationItemTaxTemplate,
		)
		from erpnext.regional.doctype.vat_configuration_tax_category.vat_configuration_tax_category import (
			VATConfigurationTaxCategory,
		)

		analysis_period_months: DF.Int
		analysis_results: DF.JSON | None
		company: DF.Link
		country_mappings: DF.Table[VATConfigurationCountryMapping]
		determination: DF.Table[VATConfigurationDetermination]
		group_mappings: DF.Table[VATConfigurationGroupMapping]
		item_group_taxes: DF.Table[VATConfigurationItemGroupTax]
		item_tax_templates: DF.Table[VATConfigurationItemTaxTemplate]
		last_analysis: DF.Datetime | None
		overwrite_existing_party_tax_category: DF.Check
		tax_categories: DF.Table[VATConfigurationTaxCategory]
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
			job_id = "vat_configuration::analysis"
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
			"erpnext/regional/doctype/vat_configuration_tool/analysis_summary.html",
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
			filters={"account_type": "Tax", "is_group": 0, "disabled": 0, "company": self.company},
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
			# @dokos: persist the classification the tool proposes, so the VAT declaration can
			# place the category's operations on the right CA3 line instead of guessing.
			tax_category.vat_classification = TOOL_TO_VAT_CLASSIFICATION.get(row.classification, "Domestic")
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

		job_id = "vat_configuration::parties"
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
		party_overrides: dict[tuple[str, str], str] = {}
		for doctype, group_type, group_field in (
			("Customer", "Customer Group", "customer_group"),
			("Supplier", "Supplier Group", "supplier_group"),
		):
			parties = frappe.get_all(
				doctype, filters={"disabled": 0}, fields=["name", "tax_category", group_field]
			)
			for party in parties:
				override = group_overrides.get((group_type, party.get(group_field)))
				if override:
					party_overrides[(doctype, party.name)] = override
				if party.tax_category and not self.overwrite_existing_party_tax_category:
					continue
				country = self._resolve_party_country(address_links.get((doctype, party.name)))
				tax_category = override or country_map.get(country)
				if tax_category and tax_category != party.tax_category:
					updates.append((doctype, party.name, tax_category))

		# The address tax category takes precedence over the party's on
		# transactions (get_address_tax_category), so addresses of parties with
		# a group override must carry the override too
		address_category: dict[str, str | None] = {}
		address_current: dict[str, str | None] = {}
		for (doctype, party_name), addresses in address_links.items():
			override = party_overrides.get((doctype, party_name))
			for address in addresses:
				address_current[address.name] = address.tax_category
				if override:
					address_category[address.name] = override
				else:
					address_category.setdefault(address.name, country_map.get(address.country))

		for address_name, tax_category in address_category.items():
			current = address_current[address_name]
			if current and not self.overwrite_existing_party_tax_category:
				continue
			if tax_category and tax_category != current:
				updates.append(("Address", address_name, tax_category))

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
			# No 0% rate was used in past invoices, but exempt items still need a
			# template. The analysis can only see accounts already used on a taxes
			# and charges template, so fall back to the chart of accounts — without
			# it a company with no such template yet gets a row with no account,
			# and Item Tax Template rejects a template with no tax row at all.
			vat_accounts = analysis.get("vat_accounts") or {}
			if not (vat_accounts.get("Sales") or vat_accounts.get("Purchase")):
				vat_accounts = self._get_chart_vat_accounts()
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
		skipped_without_account: list[str] = []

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

			accounts = self._get_template_accounts(row, vat_accounts)
			if not accounts:
				# Item Tax Template requires at least one tax row, so a row with no
				# resolvable VAT account would abort the whole batch with an opaque
				# mandatory error. Skip it and say what to fix instead.
				row.status = "Skipped"
				skipped_without_account.append(row.template_name)
				continue

			template = frappe.new_doc("Item Tax Template")
			template.title = row.template_name
			template.company = self.company
			for account in accounts:
				template.append("taxes", {"tax_type": account, "tax_rate": row.tax_rate})
			template.insert()
			row.existing_template = template.name
			row.status = "Created"
		self.save()

		if skipped_without_account:
			frappe.msgprint(
				_(
					"No VAT account could be found for {0}, so {1} was skipped. Set the"
					" tax accounts on the row, or create the Sales and Purchase VAT"
					" accounts (account type <b>Tax</b>) for {2} first."
				).format(
					frappe.bold(", ".join(skipped_without_account)),
					_("these templates") if len(skipped_without_account) > 1 else _("it"),
					frappe.bold(self.company),
				),
				title=_("Item Tax Templates skipped"),
				indicator="orange",
			)

	def _get_template_accounts(self, row, vat_accounts: dict) -> list[str]:
		"""Return the tax accounts for an item tax template row.

		The 0% template covers every VAT account found in the analysis so that
		any taxes and charges template gets its rates zeroed for exempt items. When
		the analysis found none — no taxes and charges template exists yet — it
		falls back to the VAT accounts of the chart of accounts.
		"""
		if flt(row.tax_rate) == 0:
			accounts = set(vat_accounts.get("Sales", [])) | set(vat_accounts.get("Purchase", []))
			if not accounts:
				chart = self._get_chart_vat_accounts()
				accounts = set(chart["Sales"]) | set(chart["Purchase"])
			accounts.update(account for account in (row.sales_account, row.purchase_account) if account)
			return sorted(accounts)
		return [account for account in (row.sales_account, row.purchase_account) if account]

	def _get_chart_vat_accounts(self) -> dict[str, list[str]]:
		"""Sales and purchase VAT accounts read from the chart of accounts.

		:meth:`_get_all_vat_accounts` can only see accounts already used on a taxes
		and charges template. This is the fallback for a company that has none yet:
		the Plan Comptable Général puts collected VAT under 4457 and deductible VAT
		under 4456.
		"""
		accounts: dict[str, list[str]] = {"Sales": [], "Purchase": []}
		for account in self._get_tax_account_rates().values():
			number = account.account_number or ""
			if number.startswith("4457"):
				accounts["Sales"].append(account.name)
			elif number.startswith("4456"):
				accounts["Purchase"].append(account.name)
		return {key: sorted(values) for key, values in accounts.items()}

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

	def _check_item_group_tree(self, item_groups: list[str]) -> None:
		"""Pre-flight guard for a corrupt Item Group tree.

		Saving an Item Group re-runs ``validate_one_root``, which raises
		``NestedSetMultipleRootsError`` when the group has no parent and the
		tree already contains more than one root node. That is pre-existing
		data corruption unrelated to the tax change, but it would otherwise
		surface as a cryptic crash deep inside ``on_update`` (and, on the
		background path, only in the error log). Detect it here and fail with
		an actionable message before mutating anything.
		"""
		roots = [
			ig.name
			for ig in frappe.get_all("Item Group", fields=["name", "parent_item_group"])
			if not ig.parent_item_group
		]
		if len(roots) <= 1:
			return

		affected = sorted(set(item_groups) & set(roots))
		if not affected:
			return

		frappe.throw(
			_(
				"The Item Group tree has several root nodes ({0}), which prevents saving "
				"these groups: {1}. Re-parent the extra root groups under a single root, "
				"then rebuild the tree before applying item group taxes "
				"(bench execute frappe.utils.nestedset.rebuild_tree --kwargs "
				"\"{{'doctype':'Item Group','parent_field':'parent_item_group'}}\")."
			).format(", ".join(sorted(roots)), ", ".join(affected)),
			title=_("Item Group tree is broken"),
		)

	@frappe.whitelist()
	def apply_item_group_taxes(self) -> dict:
		rows = [row for row in self.item_group_taxes if row.apply and row.item_tax_template]
		self._check_item_group_tree([row.item_group for row in rows])
		if len(rows) > ITEM_GROUP_BACKGROUND_THRESHOLD:
			self.save()
			job_id = "vat_configuration::item_groups"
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

		self._check_item_group_tree(list(rows_by_group))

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
	# Step 4 - Determination
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def propose_determination(self) -> None:
		"""Propose how each tax category selects its taxes and charges template.

		Dokos resolves the template in this order: Tax Rule, then the template
		whose own tax category matches, then the default template. Setting the
		tax category on the template is preferred (only one template per
		category and company); a Tax Rule is proposed when the same template
		must serve several categories.
		"""
		analysis = self._get_analysis()
		categories = self._get_managed_categories()
		category_names = [category["tax_category"] for category in categories]
		dominant_templates = {
			"Sales": self._get_dominant_template(analysis, "Sales"),
			"Purchase": self._get_dominant_template(analysis, "Purchase"),
		}
		resolution = self._get_live_determination(category_names)
		existing_tags = self._get_tagged_templates()

		self.set("determination", [])
		proposed_tags: set[tuple[str, str]] = set(existing_tags)
		for category in categories:
			for tax_type in ("Sales", "Purchase"):
				template = dominant_templates[tax_type]
				if not template:
					continue

				template_inclusive = (
					analysis["templates"].get(tax_type, {}).get(template, {}).get("vat_inclusive")
				)
				needs_ttc_variant = 1 if category["vat_inclusive"] and not template_inclusive else 0
				live = resolution.get((category["tax_category"], tax_type)) or {}
				already_resolved = live.get("mechanism") in ("Tax Rule", "Template Tax Category")

				# The TTC variant is a dedicated copy, so it can carry its own tag
				tag_key = (tax_type, f"{template} - TTC" if needs_ttc_variant else template)
				if tag_key not in proposed_tags:
					mechanism = "Template Tax Category"
					proposed_tags.add(tag_key)
				else:
					mechanism = "Tax Rule"

				self.append(
					"determination",
					{
						"tax_type": tax_type,
						"tax_category": category["tax_category"],
						"sales_tax_template": template if tax_type == "Sales" else None,
						"purchase_tax_template": template if tax_type == "Purchase" else None,
						"mechanism": mechanism,
						"needs_ttc_variant": needs_ttc_variant,
						"current_resolution": self._format_resolution(live),
						"existing_rule": live.get("rule"),
						"apply": 0 if already_resolved else 1,
						"status": "Already exists" if already_resolved else "Proposed",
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

	def _get_template_doctype(self, tax_type: str) -> str:
		return (
			"Sales Taxes and Charges Template"
			if tax_type == "Sales"
			else "Purchase Taxes and Charges Template"
		)

	def _get_tagged_templates(self) -> dict[tuple[str, str], str]:
		"""Return {(tax_type, template): tax_category} for enabled tagged templates."""
		tags = {}
		for tax_type in ("Sales", "Purchase"):
			for row in frappe.get_all(
				self._get_template_doctype(tax_type),
				filters={"company": self.company, "disabled": 0, "tax_category": ("is", "set")},
				fields=["name", "tax_category"],
			):
				tags[(tax_type, row.name)] = row.tax_category
		return tags

	def _get_live_determination(self, categories: list[str]) -> dict:
		"""Return how each (tax_category, tax_type) pair currently resolves.

		Mirrors the resolution order of `erpnext.accounts.party.set_taxes`:
		Tax Rule, then the taxes template whose own tax category matches
		(`get_default_taxes_and_charges`), then the default template.
		"""
		rules = (
			frappe.get_all(
				"Tax Rule",
				filters={
					"company": self.company,
					"use_for_shopping_cart": 0,
					"tax_category": ("in", categories),
				},
				fields=["name", "tax_type", "tax_category", "sales_tax_template", "purchase_tax_template"],
				order_by="priority desc",
			)
			if categories
			else []
		)
		tagged_by_category = {
			(tax_category, tax_type): template
			for (tax_type, template), tax_category in self._get_tagged_templates().items()
		}
		defaults = {
			tax_type: frappe.db.get_value(
				self._get_template_doctype(tax_type),
				{"company": self.company, "is_default": 1, "disabled": 0},
			)
			for tax_type in ("Sales", "Purchase")
		}

		resolution = {}
		for category in categories:
			for tax_type in ("Sales", "Purchase"):
				category_rules = [
					rule for rule in rules if rule.tax_category == category and rule.tax_type == tax_type
				]
				tagged = tagged_by_category.get((category, tax_type))
				entry = {
					"tax_category": category,
					"tax_type": tax_type,
					"rules": category_rules,
					"tagged_template": tagged,
					"default_template": defaults[tax_type],
				}
				if category_rules:
					rule = category_rules[0]
					entry.update(
						mechanism="Tax Rule",
						template=rule.sales_tax_template or rule.purchase_tax_template,
						rule=rule.name,
					)
				elif tagged:
					entry.update(mechanism="Template Tax Category", template=tagged)
				elif defaults[tax_type]:
					entry.update(mechanism="Default Template", template=defaults[tax_type])
				else:
					entry.update(mechanism=None, template=None)
				resolution[(category, tax_type)] = entry
		return resolution

	def _format_resolution(self, live: dict) -> str:
		mechanism = live.get("mechanism")
		if mechanism == "Tax Rule":
			return _("Tax Rule: {0}").format(live.get("template"))
		if mechanism == "Template Tax Category":
			return _("Template tax category: {0}").format(live.get("template"))
		if mechanism == "Default Template":
			return _("Default template fallback: {0}").format(live.get("template"))
		return _("Unresolved")

	@frappe.whitelist()
	def apply_determination(self) -> None:
		failures: list[str] = []
		for row in self.determination:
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

			if row.mechanism == "Template Tax Category":
				self._tag_template(row, template, failures)
			else:
				self._create_tax_rule(row, template, failures)

		self.save()
		if failures:
			frappe.msgprint(
				"<br>".join(failures),
				title=_("Determination conflicts"),
				indicator="orange",
			)

	def _tag_template(self, row, template: str, failures: list[str]) -> None:
		"""Set the tax category directly on the taxes and charges template."""
		template_doc = frappe.get_doc(self._get_template_doctype(row.tax_type), template)
		if template_doc.tax_category == row.tax_category:
			row.status = "Already exists"
			return
		if template_doc.tax_category:
			row.status = "Failed"
			failures.append(
				_("Row #{0}: template {1} already carries tax category {2}. Use a Tax Rule instead.").format(
					row.idx, frappe.bold(template), frappe.bold(template_doc.tax_category)
				)
			)
			return

		template_doc.tax_category = row.tax_category
		try:
			# validate_for_tax_category enforces one template per category and company
			template_doc.save()
			row.status = "Created"
		except frappe.ValidationError as exception:
			row.status = "Failed"
			failures.append(_("Row #{0}: {1}").format(row.idx, exception))

	def _create_tax_rule(self, row, template: str, failures: list[str]) -> None:
		from erpnext.accounts.doctype.tax_rule.tax_rule import ConflictingTaxRule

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
			if tax_rule.use_for_shopping_cart:
				# When the webshop is enabled it promotes the first Tax Rule to a
				# shopping cart rule, which the strict matching would then hide
				# from desk transactions. Keep the rules created here desk rules;
				# the webshop falls back on the templates' tax categories.
				frappe.db.set_value("Tax Rule", tax_rule.name, "use_for_shopping_cart", 0)
			row.existing_rule = tax_rule.name
			row.status = "Created"
		except ConflictingTaxRule:
			row.status = "Failed"
			failures.append(
				_("Row #{0}: a conflicting Tax Rule already exists for {1} / {2}").format(
					row.idx, _(row.tax_type), row.tax_category
				)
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
		# The copy must not inherit the source's tax category: a category can
		# only be carried by one template, and the variant gets its own one
		variant.tax_category = None
		for tax in variant.taxes:
			tax.included_in_print_rate = 1
		variant.insert()
		return variant.name

	# ----------------------------------------------------------------------
	# Diagnostics
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def run_diagnostics(self) -> str:
		"""Render a report of configuration issues, based on the live configuration only."""
		self._validate_company()
		return frappe.render_template(
			"erpnext/regional/doctype/vat_configuration_tool/diagnostics.html",
			self._get_diagnostics_context(),
		)

	def _get_diagnostics_context(self) -> dict:
		categories = frappe.get_all("Tax Category", filters={"disabled": 0}, pluck="name")
		resolution = self._get_live_determination(categories)

		return {
			"company": self.company,
			"generated_on": frappe.format(now_datetime(), {"fieldtype": "Datetime"}),
			"categories": categories,
			"determination_issues": self._get_determination_issues(resolution),
			"item_coverage": self._get_item_coverage_issues(categories),
			"orphan_item_tax_templates": self._get_orphan_item_tax_templates(resolution),
			"party_coverage": self._get_party_coverage_issues(),
			"manual_taxes": {
				"Sales": self._count_manual_taxes("Sales Invoice"),
				"Purchase": self._count_manual_taxes("Purchase Invoice"),
			},
		}

	def _get_determination_issues(self, resolution: dict) -> list[dict]:
		"""Flag tax categories that resolve ambiguously or not at all."""
		rows = []
		for key in sorted(resolution):
			entry = resolution[key]
			flags = []
			if not entry.get("mechanism"):
				flags.append({"severity": "error", "message": _("No taxes template can be determined")})
			elif entry["mechanism"] == "Default Template":
				flags.append(
					{
						"severity": "info",
						"message": _("Resolved only through the default template fallback"),
					}
				)
			if entry.get("rules") and entry.get("tagged_template"):
				rule_template = (
					entry["rules"][0].sales_tax_template or entry["rules"][0].purchase_tax_template
				)
				if rule_template != entry["tagged_template"]:
					flags.append(
						{
							"severity": "warning",
							"message": _(
								"A Tax Rule ({0}) and a tagged template ({1}) disagree; the Tax Rule wins"
							).format(rule_template, entry["tagged_template"]),
						}
					)
			if len(entry.get("rules") or []) > 1:
				flags.append(
					{
						"severity": "warning",
						"message": _("{0} Tax Rules match this category; priorities decide").format(
							len(entry["rules"])
						),
					}
				)
			rows.append({**entry, "flags": flags})
		return rows

	def _get_item_coverage_issues(self, categories: list[str]) -> dict:
		item_groups = {
			row.item_group
			for row in frappe.get_all(
				"Item", filters={"disabled": 0}, fields=["item_group"], group_by="item_group"
			)
			if row.item_group
		}

		item_tax = frappe.qb.DocType("Item Tax")
		covered_rows = (
			frappe.qb.from_(item_tax)
			.select(item_tax.parent, item_tax.tax_category)
			.where((item_tax.parenttype == "Item Group") & (item_tax.item_tax_template.isnotnull()))
		).run()
		covered: dict[str, set] = {}
		for parent, tax_category in covered_rows:
			covered.setdefault(parent, set()).add(tax_category)

		missing = [
			{"item_group": item_group, "tax_category": category}
			for item_group in sorted(item_groups)
			for category in categories
			if category not in covered.get(item_group, set())
		]

		items_with_own_taxes = (
			frappe.qb.from_(item_tax)
			.select(Count(item_tax.parent).distinct())
			.where(item_tax.parenttype == "Item")
		).run()[0][0]

		return {
			"groups_total": len(item_groups),
			"missing": missing,
			"items_with_own_taxes": items_with_own_taxes,
		}

	def _get_orphan_item_tax_templates(self, resolution: dict) -> list[dict] | None:
		"""Flag item tax templates whose accounts never appear in the determination templates.

		Their rates can never override anything, unless Accounts Settings adds
		the missing tax rows automatically.
		"""
		if frappe.db.get_single_value("Accounts Settings", "add_taxes_from_item_tax_template"):
			return None

		determination_accounts = set()
		for tax_type in ("Sales", "Purchase"):
			templates = {
				entry["template"]
				for entry in resolution.values()
				if entry.get("template") and entry["tax_type"] == tax_type
			}
			if not templates:
				continue
			taxes = frappe.qb.DocType(
				"Sales Taxes and Charges" if tax_type == "Sales" else "Purchase Taxes and Charges"
			)
			rows = (
				frappe.qb.from_(taxes)
				.select(taxes.account_head)
				.distinct()
				.where(
					(taxes.parenttype == self._get_template_doctype(tax_type))
					& (taxes.parent.isin(sorted(templates)))
				)
			).run()
			determination_accounts.update(row[0] for row in rows)

		orphans = []
		for template in frappe.get_all(
			"Item Tax Template", filters={"company": self.company, "disabled": 0}, pluck="name"
		):
			accounts = frappe.get_all(
				"Item Tax Template Detail",
				filters={"parent": template, "parenttype": "Item Tax Template"},
				pluck="tax_type",
			)
			unmatched = sorted(set(accounts) - determination_accounts)
			if accounts and len(unmatched) == len(set(accounts)):
				orphans.append({"template": template, "accounts": unmatched})
		return orphans

	def _get_party_coverage_issues(self) -> dict:
		coverage = {}
		for doctype, key in (("Customer", "customers"), ("Supplier", "suppliers"), ("Address", "addresses")):
			total = frappe.db.count(doctype, {"disabled": 0})
			with_category = frappe.db.count(doctype, {"disabled": 0, "tax_category": ("is", "set")})
			coverage[key] = {"total": total, "missing": total - with_category}

		country_defaults = {
			row.name: row.default_tax_category
			for row in frappe.get_all(
				"Country",
				filters={"default_tax_category": ("is", "set")},
				fields=["name", "default_tax_category"],
			)
		}
		drift = 0
		countries_without_default = set()
		for address in frappe.get_all("Address", filters={"disabled": 0}, fields=["country", "tax_category"]):
			if not address.country:
				continue
			default = country_defaults.get(address.country)
			if not default:
				countries_without_default.add(address.country)
			elif address.tax_category and address.tax_category != default:
				drift += 1

		coverage["address_drift"] = drift
		coverage["countries_without_default"] = sorted(countries_without_default)
		return coverage

	# ----------------------------------------------------------------------
	# Step 5 - Overview
	# ----------------------------------------------------------------------
	@frappe.whitelist()
	def render_overview(self) -> str:
		"""Render an overview of the live tax determination configuration."""
		self._validate_company()
		return frappe.render_template(
			"erpnext/regional/doctype/vat_configuration_tool/overview.html",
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

		resolution = self._get_live_determination(category_names)
		determination = [resolution[key] for key in sorted(resolution)]
		inclusive_templates = self._get_inclusive_templates(
			{
				tax_type: {
					entry["template"]
					for entry in determination
					if entry.get("template") and entry["tax_type"] == tax_type
				}
				for tax_type in ("Sales", "Purchase")
			}
		)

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
			"determination": determination,
			"inclusive_templates": inclusive_templates,
			"matrix": dict(sorted(matrix.items())),
			"template_rates": template_rates,
			"coverage": coverage,
		}

	def _get_inclusive_templates(self, templates_by_type: dict[str, set]) -> set[str]:
		"""Return the names of the given templates having a VAT inclusive row."""
		inclusive = set()
		for tax_type, child_doctype, parent_doctype in (
			("Sales", "Sales Taxes and Charges", "Sales Taxes and Charges Template"),
			("Purchase", "Purchase Taxes and Charges", "Purchase Taxes and Charges Template"),
		):
			templates = sorted(template for template in templates_by_type.get(tax_type, set()) if template)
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
			"determination": self._count_rows(self.determination, ("Created", "Already exists")),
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
	tool: VATConfigurationTool = frappe.get_doc("VAT Configuration Tool")  # type: ignore
	try:
		tool._run_analysis()
	except Exception:
		frappe.log_error(frappe.get_traceback(), "VAT Configuration Tool - Analysis")
		raise


def run_party_assignment_job() -> None:
	"""Background job entry point for the bulk party tax category assignment."""
	tool: VATConfigurationTool = frappe.get_doc("VAT Configuration Tool")  # type: ignore
	try:
		tool.assign_party_tax_categories()
	except Exception:
		frappe.log_error(frappe.get_traceback(), "VAT Configuration Tool - Party Assignment")
		raise


def run_item_group_taxes_job() -> None:
	"""Background job entry point for the bulk item group taxes update."""
	tool: VATConfigurationTool = frappe.get_doc("VAT Configuration Tool")  # type: ignore
	try:
		tool.update_item_group_taxes()
	except Exception:
		frappe.log_error(frappe.get_traceback(), "VAT Configuration Tool - Item Group Taxes")
		raise
