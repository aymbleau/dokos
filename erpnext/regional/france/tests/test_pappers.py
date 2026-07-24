from unittest.mock import MagicMock, patch

import frappe

from erpnext.regional.france.extensions.supplier import (
	calculated_vat_number,
	company_query,
	get_company_by_siren,
)
from erpnext.regional.france.pappers.api import setup_custom_fields
from erpnext.regional.france.pappers.document import PappersDocument
from erpnext.regional.france.pappers.entreprise import PappersEntreprise
from erpnext.regional.france.pappers.jetons import PappersJetons
from erpnext.regional.france.pappers.recherche import PappersRecherche
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings
from erpnext.tests.utils import ERPNextTestSuite


class TestPappers(ERPNextTestSuite):
	def setUp(self):
		super().setUp()
		company = "_Test French Company for Pappers"
		create_company(
			company_name=company, country="France", currency="EUR", chart_of_accounts="Plan Comptable Général"
		)
		frappe.flags.country = "France"
		setup_custom_fields()

		# Set up Global Defaults for Pappers
		self.global_defaults = frappe.get_single("Global Defaults")
		self.global_defaults.enable_pappers = 1
		self.global_defaults.pappers_api_key = "test_api_key"
		self.global_defaults.pappers_update_interval = 0
		self.global_defaults.save()

	def tearDown(self) -> None:
		super().tearDown()
		clear_france_regional_settings()

	@patch("requests.Session.get")
	def test_pappers_entreprise_api(self, mock_get):
		mock_response = MagicMock()
		mock_response.json.return_value = {"siren": "123456789", "nom_entreprise": "Test Company"}
		mock_response.status_code = 200
		mock_get.return_value = mock_response

		api = PappersEntreprise()
		res = api.get({"siren": "123456789"})

		self.assertEqual(res["siren"], "123456789")
		mock_get.assert_called_once()
		args, kwargs = mock_get.call_args
		self.assertEqual(args[0], "https://api.pappers.fr/v2/entreprise")
		self.assertEqual(kwargs["params"]["api_token"], "test_api_key")
		self.assertEqual(kwargs["params"]["siren"], "123456789")

	@patch("requests.Session.get")
	def test_pappers_recherche_api(self, mock_get):
		mock_response = MagicMock()
		mock_response.json.return_value = {"resultats_nom_entreprise": []}
		mock_response.status_code = 200
		mock_get.return_value = mock_response

		api = PappersRecherche()
		res = api.get({"q": "test"})

		self.assertIn("resultats_nom_entreprise", res)
		args, kwargs = mock_get.call_args
		self.assertEqual(args[0], "https://suggestions.pappers.fr/v2")

	@patch("requests.Session.get")
	def test_pappers_document_api(self, mock_get):
		mock_response = MagicMock()
		mock_response.json.return_value = {"token": "some_token"}
		mock_response.status_code = 200
		mock_get.return_value = mock_response

		api = PappersDocument()
		res = api.get_extrait_pappers("123456789")

		self.assertEqual(res["token"], "some_token")
		args, kwargs = mock_get.call_args
		self.assertEqual(args[0], "https://api.pappers.fr/v2/document/extrait_pappers")

	@patch("requests.Session.get")
	def test_pappers_jetons_api(self, mock_get):
		mock_response = MagicMock()
		mock_response.json.return_value = {"jetons_abonnement": 100}
		mock_response.status_code = 200
		mock_get.return_value = mock_response

		api = PappersJetons()
		res = api.get_jetons()

		self.assertEqual(res["jetons_abonnement"], 100)
		args, kwargs = mock_get.call_args
		self.assertEqual(args[0], "https://api.pappers.fr/v2/suivi-jetons")

	def test_calculated_vat_number(self):
		# SIREN 443061841 -> FR64443061841
		self.assertEqual(calculated_vat_number("443061841"), "FR64443061841")

	def test_public_information_is_dedicated_trailing_tab(self):
		# @dokos: the Pappers "Public Information" tab must be a dedicated trailing tab on
		# both Customer and Supplier, never merged into a standard tab. Regression guard for
		# the dangling insert_after="connections_tab" anchor (absent on Supplier).
		pappers_sections = [
			"general_info_section",
			"creation_info_section",
			"rcs_info_section",
			"forme_juridique_info_section",
			"effectif_info_section",
			"cloture_info_section",
		]

		for dt in ("Customer", "Supplier"):
			meta = frappe.get_meta(dt, cached=False)
			fieldnames = [df.fieldname for df in meta.fields]

			tab_field = meta.get_field("public_information_tab")
			self.assertIsNotNone(tab_field, f"{dt}: public_information_tab is missing")
			self.assertEqual(
				tab_field.fieldtype, "Tab Break", f"{dt}: public_information_tab is not a Tab Break"
			)

			tab_index = fieldnames.index("public_information_tab")

			# It must be the last Tab Break, i.e. Public Information is the final tab.
			trailing_tab_breaks = [
				df.fieldname for df in meta.fields[tab_index + 1 :] if df.fieldtype == "Tab Break"
			]
			self.assertEqual(
				trailing_tab_breaks,
				[],
				f"{dt}: standard tab(s) placed after Public Information: {trailing_tab_breaks}",
			)

			# Every Pappers section sits inside this tab, proving the section breaks are not
			# merged into a standard tab.
			for section in pappers_sections:
				self.assertIn(section, fieldnames, f"{dt}: {section} is missing")
				self.assertGreater(
					fieldnames.index(section),
					tab_index,
					f"{dt}: {section} is placed before the Public Information tab (merged into a standard tab)",
				)

	def test_is_public_information_tab_last(self):
		from erpnext.regional.france.pappers.api import is_public_information_tab_last

		# Present and trailing on the Pappers doctypes after setup.
		self.assertTrue(is_public_information_tab_last("Customer"))
		self.assertTrue(is_public_information_tab_last("Supplier"))

		# Absent on unrelated doctypes.
		self.assertFalse(is_public_information_tab_last("User"))

	def test_after_migrate_restores_missing_tab(self):
		from erpnext.regional.france.pappers.api import after_migrate, is_public_information_tab_last

		# Simulate a legacy / broken install by dropping the tab.
		for dt in ("Customer", "Supplier"):
			name = frappe.db.get_value("Custom Field", {"dt": dt, "fieldname": "public_information_tab"})
			frappe.delete_doc("Custom Field", name)
			frappe.clear_cache(doctype=dt)
			self.assertFalse(is_public_information_tab_last(dt))

		# Pappers is enabled in setUp, so after_migrate rebuilds the fields in place.
		after_migrate()

		for dt in ("Customer", "Supplier"):
			self.assertTrue(is_public_information_tab_last(dt))

	@patch("erpnext.regional.france.pappers.entreprise.PappersEntreprise.get")
	def test_update_public_data_supplier(self, mock_pappers_get):
		mock_pappers_get.return_value = {
			"siren": "443061841",
			"nom_entreprise": "GOOGLE FRANCE",
			"numero_tva_intracommunautaire": "FR64443061841",
			"code_naf": "70.10Z",
			"siege": {"adresse_ligne_1": "8 RUE DE LONDRES", "ville": "PARIS 9", "pays": "France"},
		}

		if not frappe.db.exists("Country", "France"):
			frappe.get_doc({"doctype": "Country", "country_name": "France"}).insert()

		supplier = frappe.new_doc("Supplier")
		supplier.supplier_name = "Test Google"
		supplier.tax_id = "FR64443061841"
		supplier.insert()

		self.assertEqual(supplier.code_naf, "70.10Z")

	@patch("erpnext.regional.france.pappers.entreprise.PappersEntreprise.get")
	def test_update_public_data_customer(self, mock_pappers_get):
		mock_pappers_get.return_value = {
			"siren": "443061841",
			"nom_entreprise": "GOOGLE FRANCE",
			"numero_tva_intracommunautaire": "FR64443061841",
			"code_naf": "70.10Z",
			"siege": {"adresse_ligne_1": "8 RUE DE LONDRES", "ville": "PARIS 9", "pays": "France"},
		}

		if not frappe.db.exists("Country", "France"):
			frappe.get_doc({"doctype": "Country", "country_name": "France"}).insert()

		customer = frappe.new_doc("Customer")
		customer.customer_name = "Test Google Customer"
		# @dokos: a bare Customer picks up the *root* group from the global default, which
		# Customer.validate() then rejects as a group node. Pin a leaf group.
		customer.customer_group = "_Test Customer Group"
		customer.tax_id = "FR64443061841"
		customer.insert()

		self.assertEqual(customer.code_naf, "70.10Z")
		# the SIREN derived from the VAT number must be stored, not just computed
		self.assertEqual(customer.siren_number, "443061841")

	def test_get_company_label(self):
		from erpnext.regional.france.extensions.supplier import get_company_label

		res = {"nom_entreprise": "Test", "numero_tva_intracommunautaire": "FR123"}
		self.assertEqual(get_company_label(res), "Test · FR123")

		res = {"nom_entreprise": "Test"}
		self.assertEqual(get_company_label(res), "Test")

		res = {"siren_formate": "123 456 789"}
		self.assertEqual(get_company_label(res), "123 456 789")

	@patch("erpnext.regional.france.pappers.recherche.PappersRecherche.get")
	def test_company_query(self, mock_recherche_get):
		mock_recherche_get.return_value = {
			"resultats_nom_entreprise": [
				{
					"nom_entreprise": "GOOGLE FRANCE",
					"siren": "443061841",
					"siren_formate": "443 061 841",
					"numero_tva_intracommunautaire": "FR64443061841",
					"siege": {
						"adresse_ligne_1": "8 RUE DE LONDRES",
						"code_postal": "75009",
						"ville": "PARIS 9",
						"pays": "France",
					},
				}
			]
		}

		if not frappe.db.exists("Country", "France"):
			frappe.get_doc({"doctype": "Country", "country_name": "France"}).insert()

		res = company_query("google")
		self.assertEqual(len(res), 1)
		self.assertEqual(res[0]["value"], "FR64443061841")
		self.assertIn("GOOGLE FRANCE", res[0]["label"])
		self.assertEqual(res[0]["address_line1"], "8 RUE DE LONDRES")
		self.assertEqual(res[0]["pincode"], "75009")
		self.assertEqual(res[0]["city"], "PARIS 9")
		self.assertEqual(res[0]["country"], "France")

	@patch("erpnext.regional.france.pappers.entreprise.PappersEntreprise.get")
	def test_get_company_by_siren(self, mock_pappers_get):
		mock_pappers_get.return_value = {
			"siren": "443061841",
			"siren_formate": "443 061 841",
			"nom_entreprise": "GOOGLE FRANCE",
			"numero_tva_intracommunautaire": "FR64443061841",
			"siege": {
				"adresse_ligne_1": "8 RUE DE LONDRES",
				"code_postal": "75009",
				"ville": "PARIS 9",
				"pays": "France",
			},
		}

		if not frappe.db.exists("Country", "France"):
			frappe.get_doc({"doctype": "Country", "country_name": "France"}).insert()

		res = get_company_by_siren("443061841")
		self.assertEqual(len(res), 1)
		self.assertEqual(res[0]["value"], "FR64443061841")
		self.assertEqual(res[0]["address_line1"], "8 RUE DE LONDRES")
		self.assertEqual(res[0]["pincode"], "75009")
		self.assertEqual(res[0]["city"], "PARIS 9")
		self.assertEqual(res[0]["country"], "France")

	@patch("erpnext.regional.france.pappers.entreprise.PappersEntreprise.get")
	def test_update_billing_address(self, mock_pappers_get):
		from erpnext.regional.france.extensions.supplier import update_billing_address

		pappers_data = {
			"denomination": "GOOGLE FRANCE",
			"siege": {
				"adresse_ligne_1": "8 RUE DE LONDRES",
				"code_postal": "75009",
				"ville": "PARIS 9",
				"pays": "France",
			},
		}

		if not frappe.db.exists("Country", "France"):
			frappe.get_doc({"doctype": "Country", "country_name": "France"}).insert()

		supplier = frappe.new_doc("Supplier")
		supplier.supplier_name = "Test Google"
		supplier.insert()

		update_billing_address(supplier, pappers_data)

		# Check if address was created
		address_name = frappe.db.get_value(
			"Address", {"city": "PARIS 9", "address_line1": "8 RUE DE LONDRES"}
		)
		self.assertTrue(address_name)

		address = frappe.get_doc("Address", address_name)
		self.assertEqual(address.address_title, "GOOGLE FRANCE")
		self.assertEqual(address.pincode, "75009")
		self.assertEqual(len(address.links), 1)
		self.assertEqual(address.links[0].link_doctype, "Supplier")
		self.assertEqual(address.links[0].link_name, supplier.name)

	def test_get_siren_from_tax_id(self):
		from erpnext.regional.france.extensions.supplier import get_siren_from_tax_id

		self.assertEqual(get_siren_from_tax_id("FR64443061841"), "443061841")

	def test_update_tax_id(self):
		from erpnext.regional.france.extensions.supplier import update_tax_id

		supplier = frappe._dict(tax_id=None)
		update_tax_id(supplier, "FR64443061841")
		self.assertEqual(supplier.tax_id, "FR64443061841")
