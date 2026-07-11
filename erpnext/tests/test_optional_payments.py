# Copyright (c) 2025, Dokos SAS and contributors
# For license information, please see license.txt

import ast
import pathlib

from frappe.tests.utils import FrappeTestCase

import erpnext


class TestOptionalPayments(FrappeTestCase):
	def test_no_top_level_payments_import(self):
		"""Hard invariant: `payments` is an optional integration, not a requirement.

		ERPNext must import and run on a site where `payments` is not installed, so no erpnext module
		may import payments at *module top level* — function-local and TYPE_CHECKING imports are fine,
		they don't run at import time. Test modules are exempt: CI always installs both apps.

		This is the counterpart of payments' own TestNoErpnextImport, and it is what allows
		`required_apps = ["payments"]` to stay out of erpnext/hooks.py.
		"""
		root = pathlib.Path(erpnext.__file__).parent
		offenders = []

		for path in root.rglob("*.py"):
			rel = path.relative_to(root)
			if path.name.startswith("test_") or "tests" in rel.parts:
				continue
			tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
			for node in tree.body:  # module top level only
				if isinstance(node, ast.Import):
					if any(a.name == "payments" or a.name.startswith("payments.") for a in node.names):
						offenders.append(f"{rel}: import {node.names[0].name}")
				elif isinstance(node, ast.ImportFrom):
					module = node.module or ""
					if module == "payments" or module.startswith("payments."):
						offenders.append(f"{rel}: from {module} import …")

		self.assertEqual(
			offenders,
			[],
			"erpnext modules must not top-level-import payments:\n" + "\n".join(offenders),
		)
