# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the files a French declaration keeps, and their fingerprints.

A declaration attaches the files it produced (data file, facsimile) and keeps fingerprints:

* :func:`get_fingerprint` of the declared data: the same data always gives the same fingerprint;
* :func:`sha256_bytes` of a file, and :func:`get_attached_file_hash` of an attached one, to show
  that a file is still the one that was filed.
"""

import hashlib
import json
from pathlib import Path

import frappe


def attach_file(doc, file_name: str, content: bytes) -> str:
	"""Attach ``content`` to ``doc`` as a private file, in place of a previous file of the same
	name. Returns the URL of the file."""
	for name in frappe.get_all(
		"File",
		filters={"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "file_name": file_name},
		pluck="name",
	):
		frappe.delete_doc("File", name, ignore_permissions=True)

	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"is_private": 1,
			"content": content,
		}
	).insert(ignore_permissions=True)
	return file.file_url


def get_fingerprint(data: dict) -> str:
	"""SHA-256 of the declared data (its canonical JSON): the same data always gives the same
	fingerprint."""
	canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
	return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def sha256_bytes(content: bytes | str) -> str:
	"""SHA-256 of a file content. A text is hashed as UTF-8."""
	if isinstance(content, str):
		content = content.encode("utf-8")
	return hashlib.sha256(content).hexdigest()


def get_attached_file_hash(file_url: str) -> str | None:
	"""SHA-256 of the stored bytes of the File at ``file_url``, or None when there is no such file."""
	name = frappe.db.get_value("File", {"file_url": file_url}, "name") if file_url else None
	if not name:
		return None
	try:
		return sha256_bytes(Path(frappe.get_doc("File", name).get_full_path()).read_bytes())
	except FileNotFoundError:
		return None
