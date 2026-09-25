# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Push-loop tests — no database, no network.

The response shapes below were captured from the live API rather than guessed: MyUnisoft
answers ``POST /entry`` with an ``entry_array`` whose items carry ``entry_id``, while
``GET /entry/id`` answers with a flat object carrying ``id_entry``. Getting either wrong
would leave the sync row without an id and make the entry look unsent forever.
"""

import unittest

from erpnext.regional.france.integrations.myunisoft.sync import extract_entry_id


class TestExtractEntryId(unittest.TestCase):
	def test_create_entry_response(self):
		"""Shape actually returned by POST /entry."""
		created = {
			"debit_total": 120,
			"credit_total": 120,
			"type": "E",
			"entry_array": [{"entry_id": 1264419, "etablissement_id": 603, "date_piece": "2026-03-10"}],
		}
		self.assertEqual(extract_entry_id(created), 1264419)

	def test_find_entry_response(self):
		"""Shape actually returned by GET /entry/id — note id_entry, not entry_id."""
		self.assertEqual(
			extract_entry_id({"id_entry": 1264419, "type": "ENTRIES", "json_metadata_partners": ""}),
			1264419,
		)

	def test_bare_list_response(self):
		self.assertEqual(extract_entry_id([{"entry_id": 42}]), 42)

	def test_unknown_shapes_return_none(self):
		for payload in [None, {}, [], {"type": "E"}, {"entry_array": []}, "unexpected"]:
			with self.subTest(payload=payload):
				self.assertIsNone(extract_entry_id(payload))


if __name__ == "__main__":
	unittest.main()
