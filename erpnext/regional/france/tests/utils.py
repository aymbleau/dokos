import frappe

from erpnext.tests.utils import ERPNextTestSuite


def clear_france_regional_settings():
	frappe.flags.country = None
	frappe.delete_doc("Custom Field", "Company-siren_number", ignore_missing=True)


def create_company(**args):
	frappe.local.flags.ignore_chart_of_accounts = False
	args = frappe._dict(args)
	frappe.delete_doc("Company", args.company_name, force=True)
	company = frappe.get_doc(
		{
			"doctype": "Company",
			"company_name": args.company_name,
			"country": args.country,
			"default_currency": args.currency,
			"chart_of_accounts": args.chart_of_accounts or "Standard",
			"siren_number": frappe.generate_hash(length=9),
		}
	)
	company.insert(ignore_if_duplicate=True)
	return company.name


# @dokos
class FrenchCompanyTestCase(ERPNextTestSuite):
	"""One French company for the whole class, rolled back to a savepoint after each test.

	Building a company with its chart of accounts is the slow part of these tests, so the class
	builds it once in ``setUpClass`` and each test runs inside a savepoint taken right after.
	Rolling back to that savepoint gives each test the same database a fresh build would.

	A test that commits (``frappe.db.commit()`` or DDL) releases the savepoint: the rollback in
	``tearDown`` then raises, so the leak fails the test instead of passing silently.
	"""

	COMPANY: str | None = None
	CHART_OF_ACCOUNTS = "Plan Comptable Général"
	#: ``frappe.flags.country`` during the tests: the regional overrides read it
	SITE_COUNTRY: str | None = "France"
	SAVEPOINT = "france_company_test"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.rollback()
		if cls.COMPANY:
			cls.company = create_company(
				company_name=cls.COMPANY,
				country="France",
				currency="EUR",
				chart_of_accounts=cls.CHART_OF_ACCOUNTS,
			)
			cls.abbr = frappe.db.get_value("Company", cls.company, "abbr")
		# set after the build, as the per-test setUps did
		frappe.flags.country = cls.SITE_COUNTRY
		cls.setup_class_fixtures()

	@classmethod
	def setup_class_fixtures(cls):
		"""Data that every test of the class reads and none keeps: built once, before the savepoint."""

	def setUp(self):
		super().setUp()
		frappe.flags.country = self.SITE_COUNTRY
		frappe.db.savepoint(self.SAVEPOINT)

	def tearDown(self):
		# no super(): its full rollback would also drop the class company
		frappe.db.rollback(save_point=self.SAVEPOINT)
		# a savepoint rollback keeps the commit callbacks of the test (e.g. enqueue_after_commit)
		frappe.db.before_commit.reset()
		frappe.db.after_commit.reset()
		frappe.local.request_cache.clear()
		if hasattr(frappe.local, "future_sle"):
			frappe.local.future_sle.clear()
		# the document cache is not transactional: drop what the test may have written there
		if self.COMPANY:
			frappe.clear_document_cache("Company", self.company)
			frappe.clear_document_cache("France Tax Settings", self.company)

	@classmethod
	def tearDownClass(cls):
		frappe.db.rollback()
		clear_france_regional_settings()
		super().tearDownClass()


# @dokos
def post_gl_entries(
	company,
	lines,
	posting_date,
	*,
	accounting_journal=None,
	voucher_type="Journal Entry",
	voucher_no=None,
	is_opening="No",
	cost_center=None,
):
	"""Post a balanced set of GL entries directly, standing in for a voucher.

	The à-nouveau derivation is sensitive to the exact account, third party, posting date and
	``voucher_type`` of each row — including combinations no document produces any more, such
	as the v5 carry-forward entries (``Period Closing Voucher`` + ``is_opening='Yes'``). Going
	through real documents cannot express those, so the entries are submitted directly with
	``ignore_links``, which is what ``make_entry`` itself does for cancelled and immutable rows.

	Args:
	        company: Company the entries belong to.
	        lines: dicts of ``account`` plus any of ``debit``, ``credit``, ``party_type``, ``party``.
	        posting_date: Posting date shared by every line, as a voucher's would be.
	        accounting_journal: Journal to stamp; dokos makes it mandatory on most sites.
	        voucher_type: Stamped as-is, so a scenario can imitate a closing voucher.
	        voucher_no: Defaults to a fresh hash. It links to nothing, hence ``ignore_links``.
	        is_opening: ``"Yes"`` to imitate an opening entry.
	        cost_center: Required on profit-and-loss accounts; defaults to the company's own.

	Returns:
	        The voucher_no the entries were stamped with.
	"""
	voucher_no = voucher_no or frappe.generate_hash(length=10)
	cost_center = cost_center or frappe.get_cached_value("Company", company, "cost_center")

	for line in lines:
		gle = frappe.new_doc("GL Entry")
		gle.update(
			{
				"company": company,
				"posting_date": posting_date,
				"account": line["account"],
				"debit": line.get("debit", 0),
				"credit": line.get("credit", 0),
				"debit_in_account_currency": line.get("debit", 0),
				"credit_in_account_currency": line.get("credit", 0),
				"party_type": line.get("party_type"),
				"party": line.get("party"),
				"cost_center": line.get("cost_center", cost_center),
				"voucher_type": line.get("voucher_type", voucher_type),
				"voucher_no": voucher_no,
				"is_opening": is_opening,
				"accounting_journal": accounting_journal,
				"remarks": "france test fixture",
			}
		)
		gle.flags.ignore_permissions = True
		gle.flags.ignore_links = True
		gle.flags.notify_update = False
		gle.submit()

	return voucher_no
