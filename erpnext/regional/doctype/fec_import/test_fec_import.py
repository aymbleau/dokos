# Copyright (c) 2023, Dokos SAS and Contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe

from erpnext.regional.doctype.fec_import.fec_import import FECImportDocumentCreator
from erpnext.regional.doctype.fec_import_document.fec_import_document import FECImportDocument
from erpnext.tests.utils import ERPNextTestSuite


class TestFECImport(ERPNextTestSuite):
	def make_pending_document(self, fec_import):
		doc = frappe.get_doc(
			{
				"doctype": "FEC Import Document",
				"name": frappe.generate_hash(length=12),
				"fec_import": fec_import,
				"status": "Pending",
				"import_type": "Transaction",
				"gl_entries_date": "2025-01-15",
			}
		)
		doc.db_insert()
		return doc.name

	def test_processing_an_import_leaves_other_imports_pending(self):
		"""@dokos: only the documents of the running import are processed."""
		mine = self.make_pending_document("_Test FEC Import A")
		other = self.make_pending_document("_Test FEC Import B")

		creator = FECImportDocumentCreator(
			settings=frappe._dict(name="_Test FEC Import A", import_settings="_Test FEC Import Settings"),
			data=[],
		)
		processed = []
		with patch.object(
			FECImportDocument,
			"process_document_in_background",
			autospec=True,
			side_effect=lambda doc, *args, **kwargs: processed.append(doc.name),
		):
			creator.process_fec_import_documents()

		self.assertIn(mine, processed)
		self.assertNotIn(other, processed)
