# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — DocType / workspace JSON integrity.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.

A DocType JSON carries **no** ``@dokos`` marker, so a marker grep proves nothing about
it. An upstream port that re-exports a ``.json`` therefore drops fork state in total
silence — the pattern recorded as ``project_upstream_port_doctype_clobber`` and
``project_restrict_to_domain_clobber``.

MR !11966 (upstream PR #59235, "update icons and documentation links") is the largest
instance so far: a 319-file sweep that inserted one ``"icon"`` / ``"documentation"`` key
per file. Because the exporter writes top-level keys in alphabetical order, each insert
landed on the fork key that happened to sit at that letter and **replaced** it:

    "icon": "landmark"      overwrote  "image_field": "bank_logo"          (Bank)
    "icon": "receipt-text"  overwrote  "is_sealed": 1                      (POS Invoice)
    "icon": "user-round"    overwrote  "grid_page_length": 50              (Customer)
    "icon": "file-plus"     overwrote  "index_web_pages_for_search": 1     (OICT)

and two files were pasted from a *standard-upstream* base instead of patched, which took
their whole ``fields`` array with them (Subscription lost ``total`` / ``net_total`` /
``grand_total`` / ``outstanding_amount``, all four read and ``db_set`` by
``subscription.py``; Quality Goal lost ``risks`` / ``risks_html`` /
``quality_reviews_html``, all three driven by ``quality_goal.js``).

The tests below assert *invariants* rather than single keys, because the next sweep will
land on a different letter in a different file.
"""

import json
import os
import re
from glob import glob
from pathlib import Path
from typing import ClassVar

import frappe

from erpnext.tests.utils import ERPNextTestSuite


def _erpnext_json_files():
	app_path = frappe.get_app_path("erpnext")
	for path in glob(os.path.join(app_path, "**", "*.json"), recursive=True):
		if f"{os.sep}node_modules{os.sep}" in path:
			continue
		try:
			with open(path) as f:
				yield path, json.load(f)
		except (OSError, ValueError):
			continue


def _doctype_json_files():
	for path, doc in _erpnext_json_files():
		parent = os.path.dirname(path)
		if os.path.basename(parent) != os.path.basename(path)[: -len(".json")]:
			continue
		if os.path.basename(os.path.dirname(parent)) != "doctype":
			continue
		yield path, doc


class TestDokosDoctypeJsonIntegrity(ERPNextTestSuite):
	"""A re-exported DocType JSON must not lose fields or gain dangling ``field_order`` rows."""

	# @dokos: DocTypes whose field_order was already inconsistent before MR !11966.
	# This is a *baseline*, not a target -- shrink it, never grow it. A new entry here
	# means a port dropped a field definition while leaving its field_order row behind
	# (or the reverse), which is exactly the clobber this test exists to catch.
	KNOWN_FIELD_ORDER_DRIFT: ClassVar[set] = {
		"accounts_settings",
		"bank_account",
		"bank_transaction",
		"bank_transaction_payments",
		"customer",
		"employee",
		"gl_entry",
		"item",
		"payment_ledger_entry",
		"purchase_taxes_and_charges",
		"quotation_item",
		"selling_settings",
		"supplier",
		"supplier_quotation_item",
	}

	def test_field_order_and_fields_stay_in_sync(self):
		"""@dokos: every ``field_order`` row must name a defined field, and vice versa.

		On MR !11966 the Subscription and Quality Goal JSONs were pasted from an upstream
		base: ``field_order`` kept the fork's 10 (resp. 8) rows while ``fields`` lost their
		definitions. Nothing fails at import time -- ``bench migrate`` simply drops the
		columns, then ``Subscription.set_subscription_status()`` blows up on
		``db_set("outstanding_amount", ...)`` and the Quality Goal form throws
		``Cannot read properties of undefined (reading 'wrapper')`` on ``risks_html``.
		"""
		drift = {}
		for path, doc in _doctype_json_files():
			if doc.get("doctype") != "DocType" or "field_order" not in doc:
				continue
			name = os.path.basename(path)[: -len(".json")]
			if name in self.KNOWN_FIELD_ORDER_DRIFT:
				continue
			ordered = set(doc["field_order"])
			defined = {f.get("fieldname") for f in doc.get("fields", [])}
			if ordered - defined or defined - ordered:
				drift[name] = {
					"in field_order but not defined": sorted(ordered - defined),
					"defined but not in field_order": sorted(defined - ordered),
				}

		self.assertEqual(
			drift,
			{},
			"DocType JSON(s) lost field definitions while keeping their field_order rows "
			"(or the reverse). A port re-exported the file from an upstream base instead of "
			f"patching it:\n{json.dumps(drift, indent=2)}",
		)

	# @dokos: controllers whose typed fields were already missing from their JSON before the
	# #61461 port. Baseline, not target -- shrink it, never grow it.
	KNOWN_TYPED_FIELD_DRIFT: ClassVar[dict] = {
		"accounts_settings": {"enable_immutable_ledger"},
		"bank_account": {"is_card", "linked_account"},
		"gl_entry": {"to_rename"},
		"payment_request": {"payment_order"},
		"purchase_taxes_and_charges": {"tax_type", "title"},
	}
	STANDARD_TYPED_FIELDS: ClassVar[set] = {"name", "parent", "parentfield", "parenttype", "amended_from"}

	def test_controller_typed_fields_keep_their_json_definition(self):
		"""@dokos: every field typed in a controller's auto-generated ``DF.`` block is defined.

		The #61461 port resolved a ``sales_invoice_item.json`` conflict with ``-Xtheirs``: the
		new asset fields overwrote the ``down_payment_rate`` definition, and the field had no
		``field_order`` row, so the sync test above saw nothing. The controller still typed
		``down_payment_rate: DF.Percent``, and that leftover is what this test reads: a port
		that rewrites a JSON rarely regenerates the matching ``.py``.
		"""
		typed = re.compile(r"^\t\t(\w+): DF\.", re.MULTILINE)
		drift = {}
		for path, doc in _doctype_json_files():
			controller = path[: -len(".json")] + ".py"
			if doc.get("doctype") != "DocType" or not os.path.exists(controller):
				continue
			with open(controller) as f:
				block = re.search(r"if TYPE_CHECKING:\n(.*?)# end: auto-generated types", f.read(), re.S)
			if not block:
				continue
			name = os.path.basename(path)[: -len(".json")]
			defined = {f.get("fieldname") for f in doc.get("fields", [])}
			missing = (
				set(typed.findall(block.group(1)))
				- defined
				- self.STANDARD_TYPED_FIELDS
				- self.KNOWN_TYPED_FIELD_DRIFT.get(name, set())
			)
			if missing:
				drift[name] = sorted(missing)

		self.assertEqual(
			drift,
			{},
			"Controller(s) type fields their DocType JSON no longer defines. A port overwrote "
			f"the field definitions while resolving a JSON conflict:\n{json.dumps(drift, indent=2)}",
		)

	def test_every_doctype_json_keeps_a_controller_module(self):
		"""@dokos: a DocType JSON with no sibling ``.py`` is a DocType dokos deleted.

		Four such JSONs came back on MR !11966 -- Cashier Closing, Process Subscription,
		Subscription Settings and Transaction Deletion Record -- because the port resolved
		its add/delete conflicts with ``--theirs``. They carry no controller, so they only
		announce themselves at ``bench migrate`` time, and Transaction Deletion Record in
		particular is removed *on purpose* in dokos (project_tdr_removed_in_dokos): every
		port keeps resurrecting it.
		"""
		orphans = [
			os.path.relpath(path, frappe.get_app_path("erpnext"))
			for path, _ in _doctype_json_files()
			if not os.path.exists(path[: -len(".json")] + ".py")
		]
		self.assertEqual(
			orphans,
			[],
			"DocType JSON(s) without a controller module -- a port re-added a DocType that "
			f"dokos deleted: {orphans}",
		)


class TestDokosIconsResolve(ERPNextTestSuite):
	"""Dodock ships **lucide** only; upstream Frappe ships its own set under other names."""

	# @dokos: icon names that predate the lucide migration (commit 45eead33f8, "remove uil
	# icons from doctype forms") and are still unresolved on workspaces / summary cards.
	# Baseline only -- do not add to it.
	KNOWN_UNRESOLVED_ICONS: ClassVar[set] = {
		"accounting",
		"assets",
		"buying",
		"crm",
		"getting-started",
		"liabilities",
		"projects",
		"sell",
		"setting",
		"setting-gear",
		"stock",
		"support",
		# legacy Workspace Sidebar header_icons, already unresolved on develop when header_icon
		# joined the scan (MR !12200) -- same baseline rule
		"organization",
		"project",
		"quality",
	}

	LEGACY_PREFIXES = ("fa ", "fa-", "icon-", "es-", "octicon")

	@staticmethod
	def _erpnext_sprites() -> list[str]:
		"""The sprites erpnext injects into the desk itself, through its ``app_include_icons`` hook.

		@dokos: an icon erpnext ships in its own sprite resolves as surely as a lucide one (MR !12200,
		upstream PR #59590, added ``module-icons.svg`` for the dual-tone dock and sidebar icons). Read
		from the hook, not from ``public/icons/``, so a sprite that is on disk but never loaded -- the
		icon still renders as nothing -- does not count.
		"""
		sprites = []
		for url in frappe.get_hooks("app_include_icons", app_name="erpnext"):
			prefix = "/assets/erpnext/"
			if url.startswith(prefix):
				# not frappe.get_app_path(...): it scrubs every segment, turning "module-icons" into "module_icons"
				sprites.append(
					os.path.join(frappe.get_app_path("erpnext"), "public", *url[len(prefix) :].split("/"))
				)
		return sprites

	@classmethod
	def _available_icons(cls) -> set:
		icons = set()
		icons_dir = os.path.join(frappe.get_app_path("frappe"), "public", "icons")
		for path in glob(os.path.join(icons_dir, "**", "*.svg"), recursive=True) + cls._erpnext_sprites():
			with open(path, errors="ignore") as f:
				icons |= set(re.findall(r'id="icon-([^"]+)"', f.read()))
		return icons

	def _walk_icons(self, node, found):
		if isinstance(node, dict):
			# @dokos: a Sidebar's header_icon is drawn through the same frappe.utils.icon() sprite lookup
			for key in ("icon", "header_icon"):
				icon = node.get(key)
				if isinstance(icon, str) and icon:
					found.add(icon)
			for value in node.values():
				self._walk_icons(value, found)
		elif isinstance(node, list):
			for value in node:
				self._walk_icons(value, found)

	def test_every_icon_name_resolves_in_dodock(self):
		"""@dokos: an icon name that upstream ships and Dodock does not renders as nothing.

		MR !11966 replaced dokos's ``building-2`` with upstream's ``building-complex`` in
		nine places (the Dock, the Setup and Dokos Settings sidebars, the Manufacturing
		workspace, Company), plus ``robot-arm``, ``list-clock``, ``podium`` and
		``user-group``. None of those five names exists in Dodock's lucide set, so the
		sidebar entries would have lost their glyph with no error anywhere.
		"""
		available = self._available_icons()
		self.assertTrue(available, "no icon symbols found in frappe/public/icons -- check the checkout")

		unresolved = {}
		for path, doc in _erpnext_json_files():
			found = set()
			self._walk_icons(doc, found)
			missing = sorted(
				icon
				for icon in found
				if icon not in available
				and icon not in self.KNOWN_UNRESOLVED_ICONS
				and not icon.startswith(self.LEGACY_PREFIXES)
			)
			if missing:
				unresolved[os.path.relpath(path, frappe.get_app_path("erpnext"))] = missing

		self.assertEqual(
			unresolved,
			{},
			"icon name(s) that Dodock cannot resolve -- an upstream icon sweep used Frappe's "
			f"own icon set instead of lucide:\n{json.dumps(unresolved, indent=2)}",
		)


class TestDokosDashboardAndOnboardingJson(ERPNextTestSuite):
	"""Fork state in dashboard-chart and onboarding JSON, which a workspace sweep re-exports wholesale."""

	def test_profit_and_loss_chart_keeps_the_fork_filters(self):
		"""@dokos: the chart plots the year month by month, accumulated.

		MR !12280 (upstream PR #59766) only added ``empty_state_message`` to this file, but the port
		pasted upstream's copy and so reset ``filters_json`` to upstream's single Yearly bar.
		"""
		path = frappe.get_app_path(
			"erpnext", "accounts", "dashboard_chart", "profit_and_loss", "profit_and_loss.json"
		)
		with open(path) as f:
			filters = json.loads(json.load(f)["filters_json"])
		self.assertEqual(filters.get("periodicity"), "Monthly")
		self.assertEqual(filters.get("accumulated_values"), 1)

	# @dokos: what a French step must share with the standard step it stands in for. The text
	# (title, description, labels) is the translation; everything that drives the widget is not.
	MIRRORED_STEP_FIELDS = (
		"action",
		"reference_document",
		"reference_report",
		"path",
		"route_options",
		"form_tour",
		"field",
		"value_to_validate",
		"validate_action",
	)

	@staticmethod
	def _onboardings_and_steps() -> tuple[dict, dict]:
		app = frappe.get_app_path("erpnext")
		onboardings, steps = {}, {}
		for path in glob(os.path.join(app, "*", "module_onboarding", "*", "*.json")):
			with open(path) as f:
				doc = json.load(f)
			onboardings[doc["name"]] = doc
		for path in glob(os.path.join(app, "*", "onboarding_step", "*", "*.json")):
			with open(path) as f:
				doc = json.load(f)
			steps[doc["name"]] = doc
		return onboardings, steps

	def test_french_onboardings_mirror_the_standard_ones_step_for_step(self):
		"""@dokos: a French user gets the twin *instead of* the standard onboarding.

		So a twin that is not kept in step hides whatever the standard flow gained. MR !12280
		(upstream PR #59766) rewrote every standard onboarding around a first transaction and made
		Home lead to each module; the twins still listed the old settings tours, and Home had no
		"Complete Onboarding" step at all. When this fails after a port, update the twin.
		"""
		onboardings, steps = self._onboardings_and_steps()
		twins = {
			doc["reference_module_onboarding"]: doc
			for doc in onboardings.values()
			if doc.get("language") == "fr"
		}
		standard = {name for name, doc in onboardings.items() if not doc.get("language")}
		self.assertEqual(standard - set(twins), set(), "standard onboarding(s) with no French twin")

		drift = {}
		for name in sorted(standard):
			expected, actual = onboardings[name]["steps"], twins[name]["steps"]
			if len(expected) != len(actual):
				drift[name] = f"{len(expected)} steps, its twin has {len(actual)}"
				continue
			for position, (row, twin_row) in enumerate(zip(expected, actual, strict=True)):
				step, twin_step = steps[row["step"]], steps[twin_row["step"]]
				differing = [
					field
					for field in self.MIRRORED_STEP_FIELDS
					if (step.get(field) or None) != (twin_step.get(field) or None)
				]
				if bool(row.get("is_optional")) != bool(twin_row.get("is_optional")):
					differing.append("is_optional")
				# a step that leads to another onboarding must lead to that onboarding's twin, or the
				# French user finishes "Ventes" and Home still waits on "Selling Onboarding"
				if step.get("module_onboarding") and (
					onboardings.get(twin_step.get("module_onboarding"), {}).get("reference_module_onboarding")
					!= step["module_onboarding"]
				):
					differing.append("module_onboarding")
				if differing:
					drift.setdefault(name, {})[f"{position}: {twin_row['step']}"] = differing

		self.assertEqual(drift, {}, "French onboarding(s) out of step with the standard one")

	def test_localised_onboardings_reference_shipped_onboardings_and_steps(self):
		"""@dokos: a localised Module Onboarding replaces the one it references, by name.

		``frappe.desk.desktop.get_onboarding_doc`` looks the twin up through
		``reference_module_onboarding`` + ``language``. When a port deletes or renames the standard
		onboarding, the twin is no longer found and French users get the English flow with no error
		anywhere (MR !12280 deleted "Subcontracting Onboarding" under "Sous-traitance").
		"""
		onboardings, steps = self._onboardings_and_steps()

		localised = {name: doc for name, doc in onboardings.items() if doc.get("language")}
		self.assertTrue(localised, "no localised Module Onboarding found -- the French twins were dropped")

		dangling = {
			name: doc.get("reference_module_onboarding")
			for name, doc in localised.items()
			if doc.get("reference_module_onboarding") not in onboardings
		}
		self.assertEqual(dangling, {}, "localised onboarding(s) that reference no shipped onboarding")

		missing_steps = {
			name: missing
			for name, doc in onboardings.items()
			if (missing := [row["step"] for row in doc.get("steps", []) if row["step"] not in steps])
		}
		self.assertEqual(missing_steps, {}, "onboarding(s) that list a step no file defines")


class TestDokosDoctypeJsonForkProperties(ERPNextTestSuite):
	"""Top-level fork properties an alphabetically-inserted key is apt to overwrite."""

	# @dokos: doctype -> {property: value} that the fork owns and no port may drop.
	# Each entry below was actually overwritten by MR !11966's "icon" insert.
	FORK_PROPERTIES: ClassVar[dict] = {
		"accounts/doctype/bank": {"image_field": "bank_logo"},
		"accounts/doctype/subscription_plan": {"image_field": "portal_image"},
		"accounts/doctype/pos_settings": {"hide_toolbar": 1},
		"accounts/doctype/opening_invoice_creation_tool": {"index_web_pages_for_search": 1},
		"selling/doctype/customer": {"grid_page_length": 50},
		"stock/doctype/stock_closing_entry": {"grid_page_length": 50},
		# dropped by the -Xtheirs port of PR #60804 (MR !13897): Party Type names are shown
		# translated (Client, Fournisseur...) in every party-type picker
		"setup/doctype/party_type": {"translated_doctype": 1},
	}

	def test_fork_owned_doctype_properties_survive_a_json_re_export(self):
		"""@dokos: ``image_field`` / ``grid_page_length`` are fork-only keys.

		``image_field`` is what renders the bank logo and the
		subscription plan portal image. None of them carries a marker, and all of them sit
		next to ``icon`` / ``index_web_pages_for_search`` in the alphabetical export order.
		"""
		app_path = frappe.get_app_path("erpnext")
		wrong = {}
		for rel, expected in self.FORK_PROPERTIES.items():
			name = rel.rsplit("/", 1)[1]
			with open(os.path.join(app_path, rel, f"{name}.json")) as f:
				doc = json.load(f)
			for key, value in expected.items():
				if doc.get(key) != value:
					wrong[f"{rel}:{key}"] = f"expected {value!r}, found {doc.get(key)!r}"

		self.assertEqual(
			wrong,
			{},
			f"fork-owned DocType JSON propert(ies) dropped by a re-export:\n{json.dumps(wrong, indent=2)}",
		)

	def test_journal_entry_template_keeps_its_dashboard_link(self):
		"""@dokos: the Journal Entry Template dashboard lists the entries made from it.

		MR !11966 emptied ``links`` *and* rolled ``modified`` back a year, so a re-sync
		would not even have reinstated it.
		"""
		app_path = frappe.get_app_path("erpnext")
		with open(
			os.path.join(
				app_path, "accounts", "doctype", "journal_entry_template", "journal_entry_template.json"
			)
		) as f:
			doc = json.load(f)

		self.assertIn(
			{
				"group": "Journal Entries",
				"link_doctype": "Journal Entry",
				"link_fieldname": "from_template",
			},
			doc.get("links") or [],
			"Journal Entry Template lost its Journal Entry dashboard link",
		)


class TestDokosDoctypeJsonPiiAndPreviewManifest(ERPNextTestSuite):
	"""Fork-only field flags that a whole-file DocType JSON snapshot silently drops.

	MR !12233 (upstream PR #59694, "better defaults for global search") toggled
	``in_global_search`` on ~70 fields; the port pasted upstream's files instead of patching
	them, and every fork-only flag sitting next to an edited key went with them: 10x
	``is_personal_identification_data`` (Customer, Supplier, Lead, Employee), 2x ``in_preview``
	and Journal Entry's ``show_preview_popup``. Per-DocType guards only named Customer and
	Supplier contact fields, so the tax_id / Lead / Employee losses would have passed. These
	manifests list *every* fork-only flag (upstream carries none of them) so the next sweep
	is caught whichever file it lands on.
	"""

	# @dokos: data retention policies (origin 731e76a5f4) -- DataRetentionPolicy.get_pii_fields()
	# anonymizes exactly these fields. Losing one is a GDPR leak, not a cosmetic change.
	PII_FIELDS: ClassVar[dict] = {
		"Bank Account": {"iban", "bank_account_no"},
		"Customer": {"gender", "image", "tax_id", "mobile_no", "email_id", "first_name", "last_name"},
		"Driver": {"full_name", "cell_number", "license_number", "issuing_date", "expiry_date"},
		"Employee": {
			"first_name",
			"middle_name",
			"last_name",
			"employee_name",
			"image",
			"gender",
			"date_of_birth",
			"emergency_phone_number",
			"person_to_be_contacted",
			"bank_name",
			"bank_ac_no",
			"cell_number",
			"prefered_email",
			"company_email",
			"personal_email",
			"permanent_address",
			"current_address",
			"bio",
			"passport_number",
			"date_of_issue",
			"valid_upto",
			"place_of_issue",
			"marital_status",
			"blood_group",
			"family_background",
			"health_details",
			"attendance_device_id",
			"ctc",
			"iban",
		},
		"Lead": {
			"lead_name",
			"email_id",
			"gender",
			"image",
			"phone",
			"mobile_no",
			"fax",
			"first_name",
			"middle_name",
			"last_name",
			"whatsapp_no",
		},
		"Supplier": {"supplier_name", "tax_id", "image", "mobile_no", "gender"},
	}

	# @dokos: list-view preview popup -- fields shown in the hover preview.
	PREVIEW_FIELDS: ClassVar[dict] = {
		"Bank Transaction": {
			"status",
			"bank_account",
			"debit",
			"credit",
			"description",
			"unallocated_amount",
			"category",
		},
		"Bank Transaction Category": {"cash_flow_category"},
		"Customer Group": {"default_price_list"},
		"Journal Entry": {"posting_date", "total_debit", "total_credit", "remark"},
		"Lead": {"gender", "contact_html", "phone", "mobile_no"},
		"Payment Entry": {"payment_type", "party", "paid_amount"},
		"Pick-up Location": {"enabled", "address_name"},
		"Project": {
			"project_name",
			"status",
			"project_type",
			"is_active",
			"percent_complete_method",
			"expected_end_date",
			"priority",
			"customer",
			"sales_order",
		},
		"Purchase Invoice": {"supplier_name", "net_total", "grand_total"},
		"Purchase Invoice Item": {"asset_category"},
		"Purchase Receipt Item": {"asset_category"},
		"Sales Invoice": {"customer_name", "net_total", "grand_total"},
		"Shipping Rule": {"description"},
		"Task Assignment": {
			"project",
			"task",
			"activity_type",
			"duration",
			"assigned_by",
			"start_date",
			"start_time",
			"end_date",
			"end_time",
			"total_duration",
			"assigned_to",
		},
	}

	PREVIEW_POPUP_DOCTYPES: ClassVar[set] = {
		"Customer",
		"Department",
		"Employee",
		"Fiscal Year",
		"Journal Entry",
		"Lead",
		"Mode of Payment",
		"Opportunity",
		"Party Type",
		"Payment Entry",
		"Pick-up Location",
		"Project",
		"Purchase Invoice",
		"Purchase Order",
		"Sales Invoice",
		"Sales Person",
		"Subscription",
		"Supplier",
		"Task Assignment",
		"UOM Conversion Factor",
	}

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.schemas = {doc.get("name"): doc for _path, doc in _doctype_json_files() if doc.get("name")}

	def _missing_field_flags(self, manifest, flag):
		missing = {}
		for doctype, fieldnames in manifest.items():
			fields = self.schemas[doctype].get("fields") or []
			flagged = {f.get("fieldname") for f in fields if f.get(flag)}
			if lost := sorted(fieldnames - flagged):
				missing[doctype] = lost
		return missing

	def test_pii_flags_survive_a_json_re_export(self):
		self.assertEqual(
			self._missing_field_flags(self.PII_FIELDS, "is_personal_identification_data"),
			{},
			"@dokos: field(s) lost is_personal_identification_data -- DataRetentionPolicy will no "
			"longer anonymize them (GDPR leak). A DocType JSON re-import dropped the flag; re-add it.",
		)

	def test_list_preview_flags_survive_a_json_re_export(self):
		self.assertEqual(
			self._missing_field_flags(self.PREVIEW_FIELDS, "in_preview"),
			{},
			"@dokos: field(s) lost in_preview -- a DocType JSON re-import dropped them.",
		)
		self.assertEqual(
			sorted(
				dt for dt in self.PREVIEW_POPUP_DOCTYPES if not self.schemas[dt].get("show_preview_popup")
			),
			[],
			"@dokos: DocType(s) lost show_preview_popup -- a DocType JSON re-import dropped it.",
		)


class TestDokosAuditorAccountingAccess(ERPNextTestSuite):
	"""@dokos (#743): the Auditor role reads every accounting document of the Accounts module,
	the masters linked from an invoice (Customer, Supplier, Item) and the receivable-side
	accounting reports, with read, report, print and export rights only. An upstream port that
	re-exports one of these JSON files drops the row silently. The patches add the row on sites
	with Custom DocPerms or Custom Roles."""

	FORBIDDEN_RIGHTS = ("write", "create", "delete", "submit", "cancel", "amend")

	def test_auditor_reads_accounting_documents(self):
		from erpnext.patches.dokos.v6_0 import give_auditor_read_on_accounting_documents as first
		from erpnext.patches.dokos.v6_0 import give_auditor_read_on_remaining_accounting_documents as rest

		for doctype in first.DOCTYPES + rest.DOCTYPES + rest.EXPORT_DOCTYPES:
			with self.subTest(doctype=doctype):
				rows = [
					row
					for row in self._standard_json("DocType", doctype)["permissions"]
					if row["role"] == "Auditor" and not row.get("permlevel")
				]
				self.assertEqual(len(rows), 1, "the Auditor row was dropped")
				for right in rest.AUDITOR_RIGHTS:
					self.assertEqual(rows[0].get(right), 1, right)
				for right in self.FORBIDDEN_RIGHTS:
					self.assertFalse(rows[0].get(right), f"Auditor must not get {right}")

	def test_accounting_reports_allow_auditor(self):
		from erpnext.patches.dokos.v6_0.give_auditor_read_on_remaining_accounting_documents import REPORTS

		for report in REPORTS:
			with self.subTest(report=report):
				roles = [row["role"] for row in self._standard_json("Report", report)["roles"]]
				self.assertIn("Auditor", roles)

	def test_patch_adds_the_row_to_custom_permissions_once(self):
		from frappe.permissions import setup_custom_perms

		from erpnext.patches.dokos.v6_0 import give_auditor_read_on_accounting_documents as patch

		doctype = "Period Closing Voucher"
		setup_custom_perms(doctype)
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": "Auditor"})

		patch.execute()
		patch.execute()

		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": doctype, "role": "Auditor", "permlevel": 0},
			fields=["read", "report", "print", "export", "write", "create", "delete", "submit", "cancel"],
		)
		self.assertEqual(len(rows), 1)
		for right in patch.AUDITOR_RIGHTS:
			self.assertEqual(rows[0][right], 1, right)
		for right in ("write", "create", "delete", "submit", "cancel"):
			self.assertFalse(rows[0][right], right)

	def test_remaining_patch_adds_the_row_to_custom_permissions_once(self):
		from frappe.permissions import setup_custom_perms

		from erpnext.patches.dokos.v6_0 import give_auditor_read_on_remaining_accounting_documents as patch

		doctype = "Tax Rule"
		setup_custom_perms(doctype)
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": "Auditor"})

		patch.execute()
		patch.execute()

		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": doctype, "role": "Auditor", "permlevel": 0},
			fields=[*patch.AUDITOR_RIGHTS, "write", "create", "delete", "submit", "cancel"],
		)
		self.assertEqual(len(rows), 1)
		for right in patch.AUDITOR_RIGHTS:
			self.assertEqual(rows[0][right], 1, right)
		for right in ("write", "create", "delete", "submit", "cancel"):
			self.assertFalse(rows[0][right], right)

	def test_remaining_patch_grants_export_on_existing_custom_row(self):
		from frappe.permissions import setup_custom_perms

		from erpnext.patches.dokos.v6_0 import give_auditor_read_on_remaining_accounting_documents as patch

		doctype = "Journal Entry"
		setup_custom_perms(doctype)
		filters = {"parent": doctype, "role": "Auditor", "permlevel": 0}
		frappe.db.set_value("Custom DocPerm", filters, "export", 0)

		patch.execute()

		self.assertEqual(frappe.get_all("Custom DocPerm", filters=filters, pluck="export"), [1])

	def test_remaining_patch_does_not_restore_a_removed_auditor_row(self):
		from frappe.permissions import setup_custom_perms

		from erpnext.patches.dokos.v6_0 import give_auditor_read_on_remaining_accounting_documents as patch

		doctype = "Purchase Invoice"
		setup_custom_perms(doctype)
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": "Auditor"})

		patch.execute()

		self.assertFalse(frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": "Auditor"}))

	def test_remaining_patch_adds_auditor_to_custom_report_role_once(self):
		from erpnext.patches.dokos.v6_0 import give_auditor_read_on_remaining_accounting_documents as patch

		report = "Sales Register"
		frappe.db.delete("Custom Role", {"report": report})
		custom_role = frappe.new_doc("Custom Role")
		custom_role.report = report
		custom_role.append("roles", {"role": "Accounts User"})
		custom_role.insert(ignore_permissions=True)

		patch.execute()
		patch.execute()

		roles = [row.role for row in frappe.get_doc("Custom Role", custom_role.name).roles]
		self.assertEqual(sorted(roles), ["Accounts User", "Auditor"])

	def _standard_json(self, doctype: str, name: str) -> dict:
		from frappe.modules.utils import get_doc_path

		module = frappe.db.get_value(doctype, name, "module")
		folder = frappe.scrub(name)
		path = Path(get_doc_path(module, doctype, name)) / f"{folder}.json"
		return json.loads(path.read_text())
