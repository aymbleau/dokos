# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from erpnext.regional.france.integrations.provider import AccountingIntegrationProvider


class PennylaneProvider(AccountingIntegrationProvider):
	"""Announced on the page as "Soon". The connector does not exist yet."""

	name = "pennylane"
	label = "Pennylane"
	coming_soon = True
