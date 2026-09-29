# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — utilities (product price + import guards).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosUtilitiesProductPort(ERPNextTestSuite):
	"""@dokos: the Postgres query-builder port (PR #56134) rewrote several queries in
	``erpnext/utilities/product.py`` to ``frappe.qb`` and pruned the now-"unused" imports
	``IfNull`` / ``DocType`` (``frappe.query_builder``) and ``nowdate`` (``frappe.utils``).

	Mode A (silent until runtime): ``get_price`` still references all three at module
	level — ``DocType("Item Price")``, ``nowdate()``, and crucially ``IfNull(...)`` inside
	the *@dokos company/customer-aware pricing block* (``filters[IfNull(IP.company, "")]``
	and ``filters[IfNull(IP.customer, "")]``). Dropping the imports leaves the call sites
	in place, so the first ``get_price`` call raises ``NameError`` and the dokos price
	selection (company-/customer-scoped Item Price + ``company desc, customer desc`` order)
	is dead. Compiles fine; explodes on the first portal/quotation price lookup."""

	def test_get_price_imports_are_bound(self):
		from erpnext.utilities import product

		# These three names are used by get_price (lines: DocType -> Item Price qb,
		# nowdate -> valid_from/valid_upto, IfNull -> the @dokos company/customer filters).
		for name in ("DocType", "IfNull", "nowdate"):
			self.assertTrue(
				hasattr(product, name),
				f"erpnext.utilities.product.{name} import dropped by the postgres port; "
				"get_price() (incl. the @dokos company/customer pricing block) will NameError",
			)

	def test_get_price_function_globals_resolve(self):
		# Discriminating beyond a bare import check: confirm every global name get_price
		# actually references is resolvable in the module namespace (catches the dropped
		# IfNull/DocType/nowdate without needing a DB round-trip).
		from erpnext.utilities import product

		referenced = product.get_price.__code__.co_names
		module_ns = vars(product)
		for name in ("DocType", "IfNull", "nowdate"):
			if name in referenced:
				self.assertIn(
					name,
					module_ns,
					f"get_price references {name} but it is not imported in erpnext.utilities.product",
				)


class TestDokosUtilitiesImportGuards(ERPNextTestSuite):
	"""@dokos: erpnext.utilities ships TWO import guards -- payment_app_import_guard AND
	webshop_app_import_guard -- both pointing users to the dokos GitLab forks
	(gitlab.com/dokos/payments, gitlab.com/dokos/webshop). Upstream ERPNext has only the
	payments guard (pointing to frappecloud/github) and no webshop guard. PR #53976's
	"chore: rewrite user-facing messages" ported the upstream shape of the block, which
	(a) deleted webshop_app_import_guard wholesale -- it is still imported & used in
	payment_request.py and templates/pages/subscription.py -> ImportError on load -- and
	(b) reverted payment_app_import_guard's link to frappe upstream.

	Recurrence: PR #57342 ("ensure payments app installed in payment_app_import_guard")
	re-did the exact same clobber while adding a legitimate upstream improvement -- an
	installed-apps precheck raising frappe.AppNotInstalledError. The fork keeps BOTH:
	the upstream precheck AND the two GitLab-pointing guards."""

	def test_both_guards_importable_by_name(self):
		# This is the exact import payment_request.py / subscription.py perform at module
		# load; dropping webshop_app_import_guard makes this raise ImportError.
		from erpnext.utilities import payment_app_import_guard, webshop_app_import_guard

		self.assertTrue(callable(payment_app_import_guard))
		self.assertTrue(callable(webshop_app_import_guard))

	def test_call_sites_still_resolve_the_guards(self):
		# Importing the modules that consume the guards must not blow up.
		import erpnext.accounts.doctype.payment_request.payment_request as pr
		import erpnext.templates.pages.subscription as sub

		self.assertTrue(hasattr(pr, "webshop_app_import_guard"))
		self.assertTrue(hasattr(pr, "payment_app_import_guard"))
		self.assertTrue(hasattr(sub, "webshop_app_import_guard"))

	def test_both_guards_keep_the_installed_apps_precheck(self):
		# PR #57342's actual improvement: don't rely on ImportError alone (a stale
		# module in sys.modules imports fine on an uninstalled app). Restoring the
		# @dokos guards must not throw that away -- and webshop needs it too.
		from erpnext.utilities import payment_app_import_guard, webshop_app_import_guard

		for guard, app in ((payment_app_import_guard, "payments"), (webshop_app_import_guard, "webshop")):
			src = inspect.getsource(guard)
			self.assertIn("get_installed_apps()", src, f"{app} guard lost the installed-apps precheck")
			self.assertIn(f'"{app}" not in', src)
			self.assertIn("frappe.AppNotInstalledError", src)


class TestDokosPartyImportAddressPermission(ERPNextTestSuite):
	"""@dokos: the party import provider (PR #57932) inserted each Address and then
	``save()``d the primary one. Dokos's ``setup/custom/address.json`` gives the "All"
	role create/read/delete on its own addresses but no write (upstream Frappe grants
	write), so a Sales/Purchase Master Manager importing a Customer with addresses got a
	PermissionError and the whole row was rolled back. The provider flags the primary on
	insert instead, and only saves an existing non-primary match."""

	USER = "dokos-party-import-guard@example.com"

	def test_master_manager_imports_addresses_without_write(self):
		from frappe.core.doctype.data_import.import_provider import get_import_provider

		if not frappe.db.exists("User", self.USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": self.USER,
					"first_name": "Party Import Guard",
					"send_welcome_email": 0,
					"roles": [{"role": "Sales Master Manager"}],
				}
			).insert(ignore_permissions=True)
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Test Dokos Party Import Guard",
				"customer_group": "_Test Customer Group",
				"territory": "_Test Territory",
			}
		).insert()

		provider = get_import_provider("Customer")
		rows = [
			{"address_line1": "1 Rue de la Paix", "city": "Paris", "country": "France"},
			{
				"address_line1": "2 Quai Perrache",
				"city": "Lyon",
				"country": "France",
				"is_primary_address": 1,
			},
		]
		with self.set_user(self.USER):
			provider._create_addresses(customer, rows, find_existing=False)

		addresses = frappe.get_all(
			"Address",
			filters=[
				["Dynamic Link", "link_doctype", "=", "Customer"],
				["Dynamic Link", "link_name", "=", customer.name],
			],
			fields=["name", "address_line1", "is_primary_address"],
		)
		self.assertEqual(len(addresses), 2)
		primary = [a for a in addresses if a.is_primary_address]
		self.assertEqual([a.address_line1 for a in primary], ["2 Quai Perrache"])
		self.assertEqual(
			frappe.db.get_value("Customer", customer.name, "customer_primary_address"), primary[0].name
		)
