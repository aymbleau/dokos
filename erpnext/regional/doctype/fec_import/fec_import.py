# Copyright (c) 2023, Dokos SAS and contributors
# For license information, please see license.txt

import codecs
import datetime
import hashlib
from collections import defaultdict
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, get_year_start, getdate, now_datetime
from frappe.utils.csvutils import read_csv_content

from erpnext.accounts.doctype.account.account import Account
from erpnext.regional.doctype.fec_import.fec_import_summary import (
	RUNNING_STATUSES,
	FECImportPreparation,
	FECImportSummary,
	status_from_counts,
)

FIELD_DELIMITERS = {"Semicolon": ";", "Comma": ",", "Tab": "\t", "Space": " ", "Pipe": "|"}


if TYPE_CHECKING:
	from erpnext.accounts.doctype.accounting_journal.accounting_journal import AccountingJournal


class FECImport(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company: DF.Link | None
		date_format: DF.Data | None
		error: DF.SmallText | None
		fec_file: DF.Attach | None
		field_delimiter: DF.Literal["Tab", "Comma", "Semicolon", "Space", "Pipe"]
		from_date: DF.Date | None
		import_dashboard: DF.VueComponent | None
		import_journal: DF.Link | None
		import_settings: DF.Link | None
		lines_read: DF.Int
		naming_series: DF.Literal["FEC-.YYYY.-.#####"]
		reconciled_entries: DF.Int
		reconciled_on: DF.Datetime | None
		skipped_duplicates: DF.Int
		status: DF.Literal["Draft", "Queued", "In Progress", "Completed", "Partially Completed", "Failed"]
		to_date: DF.Date | None
	# end: auto-generated types

	def validate(self):
		company_and_dates = self.get_company_and_dates()
		# @dokos: a new file names its own company and period, over the user's default company
		new_file = self.has_value_changed("fec_file")
		for field in ("company", "from_date", "to_date"):
			if company_and_dates[field] and (new_file or not self.get(field)):
				self.set(field, company_and_dates[field])

		if not self.is_new() and self.has_value_changed("company") and self.import_settings:
			if frappe.db.get_value("FEC Import Settings", self.import_settings, "company") != self.company:
				self.import_settings = None

		if self.company and not self.import_settings:
			if (
				settings := frappe.get_all(
					"FEC Import Settings", filters={"company": self.company}, pluck="name"
				)
			) and len(settings) == 1:
				self.import_settings = settings[0]

	@frappe.whitelist()
	def get_company_and_dates(self):
		company_and_dates = frappe._dict(company=None, from_date=None, to_date=None)

		if self.fec_file:
			file_name = frappe.db.get_value(
				"File",
				{
					"file_url": self.fec_file,
					"attached_to_doctype": self.doctype,
					"attached_to_name": self.name,
				},
				"file_name",
			)
			try:
				if closing_date := file_name.split("FEC")[1]:
					closing_date = closing_date.split(".txt")[0]
					company_and_dates["to_date"] = datetime.datetime.strptime(
						closing_date, self.date_format or "%Y%m%d"
					).strftime("%Y-%m-%d")
					company_and_dates["from_date"] = get_year_start(closing_date, as_str=True)

				if siren := file_name.split("FEC")[0]:
					company_and_dates["company"] = frappe.db.get_value("Company", dict(siren_number=siren))
			except Exception:
				# a file not named <SIREN>FEC<date> leaves the fields for the user to fill
				pass

		return company_and_dates

	# @dokos: the import runs in a background job and keeps a status the Import tab shows
	@frappe.whitelist()
	def upload_fec(self):
		"""Queue the import. The Import tab follows it through realtime events."""
		self.check_permission("write")
		if not self.company:
			frappe.throw(_("Please select a company"))

		if not self.import_settings:
			frappe.throw(_("Please select an import settings document"))

		if self.status in RUNNING_STATUSES:
			frappe.throw(_("This import is already running."))

		self.db_set({"status": "Queued", "error": ""})
		frappe.enqueue_doc(
			self.doctype,
			self.name,
			"run_import",
			queue="long",
			timeout=4 * 3600,
			job_id=f"fec_import::{self.name}",
			deduplicate=True,
			enqueue_after_commit=True,
		)

	def run_import(self):
		self.db_set("status", "In Progress")
		if not frappe.in_test:
			# let the Import tab see the status while the file is read
			frappe.db.commit()  # nosemgrep
		self.notify()
		frappe.db.savepoint("fec_import")
		try:
			data = self.get_data()
			self.db_set("lines_read", len(data))
			creator = FECImportDocumentCreator(settings=self, data=data)
			creator.import_data()
			self.db_set("skipped_duplicates", creator.skipped)
		except Exception:
			# drop the vouchers of a half-read file, keep the status set above
			frappe.db.rollback(save_point="fec_import")
			self.db_set({"status": "Failed", "error": frappe.get_traceback()})
		else:
			self.update_status()
		self.notify()

	def update_status(self):
		"""Derive the status from the documents. Each processed document calls this."""
		counts = FECImportSummary(self).get_counts()
		status = status_from_counts(counts, self.status)
		if status != self.status:
			self.db_set("status", status, update_modified=False)

	def notify(self, **payload):
		frappe.publish_realtime(
			"fec_import_update",
			{"fec_import": self.name, "status": self.status, **payload},
			doctype=self.doctype,
			docname=self.name,
		)

	@frappe.whitelist()
	def get_import_summary(
		self, status: str | None = None, search: str | None = None, start: int = 0, page_length: int = 50
	):
		self.check_permission("read")
		return FECImportSummary(self).get(status, search, start, page_length)

	@frappe.whitelist()
	def get_preparation(self):
		"""Accounts and journals of the file that the company does not have yet."""
		self.check_permission("read")
		if not self.fec_file or not self.company:
			return None
		return FECImportPreparation(self, self.get_data()).check()

	@frappe.whitelist()
	def retry_documents(self, names: str | list | None = None):
		"""Process again the failed documents of this import, or only the given ones."""
		self.check_permission("write")
		filters = {"fec_import": self.name, "status": "Error"}
		if names:
			filters["name"] = ("in", frappe.parse_json(names))

		documents = frappe.get_all("FEC Import Document", filters=filters, pluck="name")
		for name in documents:
			document = frappe.get_doc("FEC Import Document", name)
			# @dokos: a waiting document is no longer an error, so the import stays In Progress
			document.db_set({"status": "Pending", "error": None})
			document.process_document_in_background()

		if documents:
			self.db_set("status", "In Progress")
			self.notify()
		return len(documents)

	def get_data(self):
		fileid = frappe.db.get_value(
			"File",
			{"file_url": self.fec_file, "attached_to_doctype": self.doctype, "attached_to_name": self.name},
		)

		_file = frappe.get_doc("File", fileid)
		fcontent = _file.get_content()
		rows = read_csv_content(fcontent, delimiter=FIELD_DELIMITERS.get(self.field_delimiter) or "\t")

		header = rows[0]
		data = rows[1:]

		output = list()
		for d in data:
			row = frappe._dict()
			for count, head in enumerate(header):
				if head:
					if head.__contains__(codecs.BOM_UTF8.decode("utf-8")):
						# A Byte Order Mark is present
						head = head.strip(codecs.BOM_UTF8.decode("utf-8"))
					row[head] = d[count] or ""

			output.append(row)

		return output

	# @dokos: journals and accounts are created from one parse and report how many were created
	@frappe.whitelist()
	def create_journals(self):
		self.check_permission("write")
		data = self.get_data()
		journals = {l["JournalCode"]: l["JournalLib"] for l in data}
		bank_journals = list({l["JournalCode"] for l in data if l["CompteNum"].startswith("512")})
		cash_journals = list({l["JournalCode"] for l in data if l["CompteNum"].startswith("53")})
		sales_journals = list({l["JournalCode"] for l in data if l["CompteNum"].startswith("7")})
		purchase_journals = list({l["JournalCode"] for l in data if l["CompteNum"].startswith("6")})

		existing = frappe.db.count("Accounting Journal", {"company": self.company})
		for index, journal in enumerate(journals):
			publish_progress(self.name, "Creating journals", index + 1, len(journals))
			journal_type = "Miscellaneous"
			account = None

			if journal in bank_journals:
				journal_type = "Bank"
				account_number = next(
					iter(
						{
							l["CompteNum"]
							for l in data
							if l["JournalCode"] == journal and l["CompteNum"].startswith("512")
						}
					)
				)
				account = frappe.get_value(
					"Account", dict(account_number=account_number, company=self.company)
				)
			elif journal in cash_journals:
				journal_type = "Cash"
				account_number = next(
					iter(
						{
							l["CompteNum"]
							for l in data
							if l["JournalCode"] == journal and l["CompteNum"].startswith("53")
						}
					)
				)
				account = frappe.get_value(
					"Account", dict(account_number=account_number, company=self.company)
				)
			elif journal in sales_journals:
				journal_type = "Sales"
			elif journal in purchase_journals:
				journal_type = "Purchase"

			doc: AccountingJournal = frappe.new_doc("Accounting Journal")
			doc.company = self.company
			doc.journal_code = journal
			doc.journal_name = journals[journal]
			doc.type = journal_type
			doc.account = account
			doc.insert(ignore_if_duplicate=True)

		created = frappe.db.count("Accounting Journal", {"company": self.company}) - existing
		return {"created": created, "total": len(journals)}

	@frappe.whitelist()
	def create_accounts(self):
		self.check_permission("write")
		accounts = {l["CompteNum"]: l["CompteLib"] for l in self.get_data()}
		existing = frappe.db.count("Account", {"company": self.company})
		account_groups = frappe.get_all(
			"Account",
			filters={
				"disabled": 0,
				"is_group": 1,
				"account_number": ("is", "set"),
				"company": self.company,
				"do_not_show_account_number": 0,
			},
			fields=["name", "parent_account", "account_number"],
		)
		accounts_with_number_list = [x.name for x in account_groups]

		account_groups_with_numbers = {}
		for group in account_groups:
			if group.parent_account not in accounts_with_number_list:
				account_groups_with_numbers.update({group.account_number[:-1]: group.parent_account})
			account_groups_with_numbers.update({group.account_number: group.name})

		for index, account in enumerate(accounts):
			publish_progress(self.name, "Creating accounts", index + 1, len(accounts))
			if not frappe.db.exists("Account", dict(account_number=account, company=self.company)):
				doc: Account = frappe.new_doc("Account")  # type: ignore
				doc.company = self.company  # type: ignore
				doc.account_name = accounts[account]
				doc.account_number = account
				doc.parent_account = self.get_parent_account(account_groups_with_numbers, account)  # type: ignore
				doc.account_type = self.get_account_type(account)  # type: ignore
				doc.insert(ignore_if_duplicate=True)

		created = frappe.db.count("Account", {"company": self.company}) - existing
		return {"created": created, "total": len(accounts)}

	def get_parent_account(self, account_groups, account) -> str | None:
		if frappe.db.exists(
			"Account", dict(account_number=str(account)[:-1], disabled=0, company=self.company)
		) and account_groups.get(account[:-1]):
			return account_groups.get(account[:-1])

		account_numbers = [key for key, value in account_groups.items()]
		for idx, _acc in enumerate(account):
			sub_number = account[:idx]
			if sub_number in account_numbers:
				continue
			elif account_groups.get(account[: idx - 1]):
				return account_groups[account[: idx - 1]]

		root_mapping = {
			"1": "Equity",
			"2": "Asset",
			"3": "Asset",
			"4": "Liability",
			"5": "Equity",
			"6": "Expense",
			"7": "Income",
		}

		return frappe.db.get_value(
			"Account",
			dict(
				disabled=0,
				root_type=root_mapping.get(str(account)[0]),
				company=self.company,
				parent_account=("is", "not set"),
			),
		)  # type: ignore

	def get_account_type(self, account_number) -> str | None:
		return get_account_type_from_number(account_number)

	# @dokos: reconciliation runs in a background job and records its result
	@frappe.whitelist()
	def auto_reconcile_entries(self):
		"""Queue the reconciliation of the open entries that share a FEC lettering code."""
		self.check_permission("write")
		frappe.enqueue_doc(
			self.doctype,
			self.name,
			"run_reconciliation",
			queue="long",
			timeout=4 * 3600,
			job_id=f"fec_import_reconciliation::{self.name}",
			deduplicate=True,
			enqueue_after_commit=True,
		)

	def run_reconciliation(self):
		reconciled = self.reconcile_open_entries()
		self.db_set({"reconciled_entries": reconciled, "reconciled_on": now_datetime()})
		self.notify(reconciled=reconciled)

	def reconcile_open_entries(self) -> int:
		"""Reconcile each lettering code's invoices with its payments. Returns how many codes were."""
		from erpnext.accounts.report.accounts_receivable.accounts_receivable import (
			ReceivablePayableReport,
		)

		reconciled = 0
		for party_type in ["Customer", "Supplier"]:
			args = {
				"account_type": "Payable" if party_type == "Supplier" else "Receivable",
				"naming_by": ["Buying Settings", "supp_master_name"]
				if party_type == "Supplier"
				else ["Selling Settings", "cust_master_name"],
			}

			filters = {
				"company": self.company,
				"ageing_based_on": "Due Date",
				"range1": 30,
				"range2": 60,
				"range3": 90,
				"range4": 120,
			}

			result = ReceivablePayableReport(filters).run(args)
			parties = set(
				(d.get("party"), d.get("party_account")) for d in result[1] if d.get("party") != "Total"
			)

			for index, data in enumerate(parties):
				publish_progress(self.name, "Reconciling parties", index + 1, len(parties))

				pr = self.create_payment_reconciliation(party_type, data[0], data[1])
				pr.get_unreconciled_entries()
				invoices = [x.as_dict() for x in pr.get("invoices")]
				payments = [x.as_dict() for x in pr.get("payments")]

				invoices_by_let = defaultdict(list)
				for invoice in invoices:
					if fec_import_doc := frappe.db.get_value(
						"FEC Import Document",
						dict(
							linked_document_type=invoice.invoice_type,
							linked_document=invoice.invoice_number,
						),
					):
						import_document = frappe.get_doc("FEC Import Document", fec_import_doc)
						for gl_entry in import_document.gl_entries:
							if gl_entry.party_type and gl_entry.ecriturelet:
								invoices_by_let[gl_entry.ecriturelet].append(invoice)

				payments_by_let = defaultdict(list)
				for payment in payments:
					if fec_import_doc := frappe.db.get_value(
						"FEC Import Document",
						dict(
							linked_document_type=payment.reference_type,
							linked_document=payment.reference_name,
						),
					):
						import_document = frappe.get_doc("FEC Import Document", fec_import_doc)
						for gl_entry in import_document.gl_entries:
							if gl_entry.party_type and gl_entry.ecriturelet:
								payments_by_let[gl_entry.ecriturelet].append(payment)

				for ref in invoices_by_let:
					if invoices_by_let.get(ref) and payments_by_let.get(ref):
						try:
							pr.allocate_entries(
								frappe._dict(
									{
										"invoices": invoices_by_let.get(ref),
										"payments": payments_by_let.get(ref),
									}
								)
							)
							pr.reconcile()
							reconciled += 1
							if not frappe.in_test:
								frappe.db.commit()
						except Exception:
							frappe.log_error(_("FEC reconciliation error"))

		return reconciled

	def create_payment_reconciliation(self, party_type, party, party_account):
		pr = frappe.new_doc("Payment Reconciliation")
		pr.company = self.company
		pr.party_type = party_type
		pr.party = party
		pr.receivable_payable_account = party_account
		pr.invoice_limit = 0
		pr.payment_limit = 0
		return pr


class FECImportDocumentCreator:
	def __init__(self, settings, data):
		self.settings = settings
		if not self.settings.import_settings:
			frappe.throw(
				_("Please configure a FEC Import Settings document for company {0}").format(
					self.settings.company
				)
			)

		self.data = data
		# @dokos: count the vouchers skipped as duplicates
		# vouchers found in an earlier import and not created again
		self.skipped = 0

	def import_data(self):
		self.group_data()
		self.create_fec_import_documents()
		self.process_fec_import_documents()

	def group_data(self):
		self.grouped_data = defaultdict(lambda: defaultdict(list))
		accounting_journals = self.get_accounting_journals_mapping()

		for index, d in enumerate(self.data):
			publish_progress(self.settings.name, "Reading lines", index + 1, len(self.data))  # @dokos
			if not self.is_within_date_range(d):
				continue

			if (
				self.settings.import_journal
				and not accounting_journals.get(d.get("JournalCode")) == self.settings.import_journal
			):
				continue

			self.grouped_data[d["EcritureDate"]][
				f"{d['JournalCode']} | {d.get('EcritureNum') or d.get('PieceRef') or 1}"
			].append(frappe._dict(d))

	@staticmethod
	def parse_credit_debit(d):
		d["Debit"] = flt(d["Debit"].replace(",", "."))
		d["Credit"] = flt(d["Credit"].replace(",", "."))
		d["Montantdevise"] = flt(d["Montantdevise"].replace(",", "."))

	def create_fec_import_documents(self):
		current_index = 0
		total_elements = sum(len(self.grouped_data[date]) for date in self.grouped_data)
		for date in self.grouped_data:
			for piece in self.grouped_data[date]:
				current_index += 1
				publish_progress(
					self.settings.name, "Creating vouchers", current_index, total_elements
				)  # @dokos

				iter_next = False
				doc = frappe.new_doc("FEC Import Document")
				doc.fec_import = self.settings.name
				doc.settings = self.settings.import_settings
				doc.gl_entries_date = datetime.datetime.strptime(
					date, self.settings.date_format or "%Y%m%d"
				).strftime("%Y-%m-%d")
				doc.gl_entry_reference = piece

				for line in self.grouped_data[date][piece]:
					concatenated_data = "".join([value for key, value in line.items()])
					self.parse_credit_debit(line)
					row = {frappe.scrub(key): value for key, value in line.items()}
					row["hashed_data"] = hash_line(concatenated_data)

					if frappe.db.exists("FEC Import Line", dict(hashed_data=row["hashed_data"])):
						iter_next = True
						break

					doc.append("gl_entries", row)

				if iter_next:
					self.skipped += 1  # @dokos
					continue

				doc.insert()

	def process_fec_import_documents(self):
		groups = {"Transaction": [], "Payment": [], "Miscellaneous": []}

		# @dokos: only this import's documents, never the pending ones of other imports
		for doc in frappe.get_all(
			"FEC Import Document",
			filters={"status": "Pending", "fec_import": self.settings.name},
			fields=["name", "import_type"],
			order_by="gl_entries_date",
		):
			groups[doc.import_type].append(doc.name)

		for group in ["Transaction", "Miscellaneous", "Payment"]:
			for d in groups[group]:
				frappe.get_doc("FEC Import Document", d).run_method("process_document_in_background")

	def is_within_date_range(self, line):
		posting_date = datetime.datetime.strptime(
			line.EcritureDate, self.settings.date_format or "%Y%m%d"
		).strftime("%Y-%m-%d")

		if self.settings.from_date and getdate(posting_date) < getdate(self.settings.from_date):
			return False

		if self.settings.to_date and getdate(posting_date) > getdate(self.settings.to_date):
			return False

		return True

	def get_accounting_journals_mapping(self):
		dokos_journals = {
			x.journal_code: x.name
			for x in frappe.get_all(
				"Accounting Journal",
				filters={"disabled": 0, "company": self.settings.company},
				fields=["journal_code", "name"],
			)
		}

		company_settings = frappe.get_doc("FEC Import Settings", self.settings.import_settings)

		if custom_journals := {
			m.accounting_journal_in_fec: m.accounting_journal_in_dokos
			for m in company_settings.get("accounting_journal_mapping", [])
		}:
			dokos_journals = dict(dokos_journals, **custom_journals)

		return dokos_journals


# @dokos: progress goes to the import's form only, throttled
def publish_progress(fec_import: str, phase: str, current: int, total: int):
	"""Send progress to the import's form, about a hundred times per phase at most."""
	step = max(1, total // 100)
	if current != total and current % step:
		return
	frappe.publish_realtime(
		"fec_doc_update",
		{"fec_import": fec_import, "phase": phase, "current": current, "total": total},
		doctype="FEC Import",
		docname=fec_import,
	)


def hash_line(data):
	sha = hashlib.sha256()
	sha.update(frappe.safe_encode(str(data)))
	return sha.hexdigest()


def get_account_type_from_number(account_number) -> str | None:
	"""Infer an Account type from a French chart-of-accounts number.

	Module-level so other importers of French accounting data — the MyUnisoft chart
	reconciliation, for instance — classify accounts exactly the way the FEC import does.
	"""
	if cint(account_number[:3]) in range(400, 409):
		return "Payable"

	elif cint(account_number[:3]) in range(410, 419):
		return "Receivable"

	elif cint(account_number[:3]) == 512:
		return "Bank"

	elif cint(account_number[:2]) == 53:
		return "Cash"

	elif cint(account_number[:2]) == 10:
		return "Equity"
