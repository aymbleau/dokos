import frappe

from erpnext.regional.france.tests.utils import FrenchCompanyTestCase, clear_france_regional_settings


class TestTaxTemplatesForFrance(FrenchCompanyTestCase):
	COMPANY = "_Test French Company 2"

	def test_france_tax_templates(self):
		self.assertListEqual(
			frappe.get_all(
				"Sales Taxes and Charges Template", {"company": "_Test French Company 2"}, pluck="name"
			),
			[
				"TVA 20% Collectée - _FC2",
				"TVA collectée sur encaissements - 20% - _FC2",
				"TVA 10% Collectée - _FC2",
				"TVA 5.5% Collectée - _FC2",
				"TVA 2.1% Collectée - _FC2",
			],
		)
		all_accounts = frappe.get_all("Account", {"company": "_Test French Company 2"}, pluck="name")
		for account in [
			"201 - Frais d'établissement - _FC2",
			"32 - Autres approvisionnements - _FC2",
			"411 - Clients - _FC2",
			"486 - Charges constatées d'avance - _FC2",
		]:
			self.assertIn(account, all_accounts)
