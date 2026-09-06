# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""The French tax calendar, ready to enable.

Every French company pays the same handful of taxes on the same dates, with
amounts that derive from the previous year. Rather than asking the accountant
to key seven calendars in, the preset seeds them **disabled**: the user opens
the ones the company is liable for, checks the account and the basis, and the
forecast starts showing them.

Dates and rules (DGFiP, 2026):

* **IS** — four instalments of 25 % of the previous year's tax on 15/03, 15/06,
  15/09 and 15/12, then the balance on 15/05 of the following year. No
  instalment is due below 3 000 € of yearly tax, which is what
  ``minimum_amount`` says.
* **CFE** — an instalment of 50 % on 15/06 *only when the previous year's CFE
  exceeded 3 000 €*, and the balance on 15/12. The threshold applies to the
  instalment alone, which the model cannot express (``minimum_amount`` would
  cancel the whole tax), so it is left empty and stated in the description:
  a company below the threshold deletes the June row of the schedule.
* **CVAE** — instalments on 15/06 and 15/09, balance in May.
* **Taxe sur les salaires** — monthly for the companies that pay it monthly.
* **Taxe foncière** — 15/10.
* **C3S** — 15/05.
* **TVS** — declared and paid in January with the CA3.

Amounts default to the *last amount actually paid* on the account, which is
the only figure the ledger knows before the notice arrives.
"""

import frappe
from frappe import _

from erpnext.accounts.cash_flow_forecast.categories import (
	accounts_by_number_prefix,
	setup_default_categories,
)

CORPORATE_TAX = "Corporate income tax"
LOCAL_TAXES = "Local taxes"
OTHER_TAXES = "Other taxes"

# obligation_name, tax_type, category label, account prefix, periodicity, basis,
# schedule rows (month, day, share, label), extra fields
FRENCH_TAX_OBLIGATIONS = [
	{
		"obligation_name": "Impôt sur les sociétés",
		"tax_type": "Corporate income tax (IS)",
		"category": CORPORATE_TAX,
		"account_prefixes": ["444", "695"],
		"periodicity": "Custom schedule",
		"basis": "Percent of previous year account balance",
		"percent": 100,
		"minimum_amount": 3000,
		"schedule": [
			(3, 15, 25, "Acompte 1"),
			(6, 15, 25, "Acompte 2"),
			(9, 15, 25, "Acompte 3"),
			(12, 15, 25, "Acompte 4"),
			(5, 15, 0, "Solde"),
		],
		"description": (
			"Quatre acomptes de 25 % de l'IS de l'exercice précédent, puis le solde au 15 mai. "
			"Aucun acompte n'est dû lorsque l'IS de référence est inférieur à 3 000 €. "
			"Le solde reste à 0 tant que l'avis n'est pas connu : figez le paiement correspondant."
		),
	},
	{
		"obligation_name": "Cotisation foncière des entreprises (CFE)",
		"tax_type": "CFE",
		"category": LOCAL_TAXES,
		"account_prefixes": ["447", "635"],
		"periodicity": "Custom schedule",
		"basis": "Last paid amount",
		"schedule": [
			(6, 15, 50, "Acompte"),
			(12, 15, 50, "Solde"),
		],
		"description": (
			"Acompte de 50 % au 15 juin et solde au 15 décembre. "
			"L'acompte de juin n'est dû que si la CFE de l'année précédente a dépassé 3 000 € : "
			"en dessous de ce seuil, supprimez la ligne de juin et laissez le solde de décembre. "
			"Pour une CFE mensualisée, passez la périodicité à « Monthly instalments »."
		),
	},
	{
		"obligation_name": "Cotisation sur la valeur ajoutée (CVAE)",
		"tax_type": "CVAE",
		"category": LOCAL_TAXES,
		"account_prefixes": ["447", "635"],
		"periodicity": "Custom schedule",
		"basis": "Last paid amount",
		"schedule": [
			(6, 15, 50, "Acompte 1"),
			(9, 15, 50, "Acompte 2"),
			(5, 15, 0, "Solde"),
		],
		"description": (
			"Deux acomptes de 50 % au 15 juin et au 15 septembre, solde en mai avec la déclaration."
		),
	},
	{
		"obligation_name": "Taxe sur les salaires",
		"tax_type": "Payroll tax (taxe sur les salaires)",
		"category": OTHER_TAXES,
		"account_prefixes": ["631"],
		"periodicity": "Monthly",
		"basis": "Last paid amount",
		"instalment_day": 15,
		"description": (
			"Versement mensuel au 15 pour les employeurs dont la taxe de l'année précédente "
			"dépasse 10 000 €. En dessous, passez la périodicité à trimestrielle ou annuelle."
		),
	},
	{
		"obligation_name": "Taxe foncière",
		"tax_type": "Property tax (taxe foncière)",
		"category": LOCAL_TAXES,
		"account_prefixes": ["635"],
		"periodicity": "Annual",
		"basis": "Last paid amount",
		"schedule": [(10, 15, 100, "Taxe foncière")],
		"description": (
			"Avis reçu fin août, prélèvement à la mi-octobre. "
			"Pour une taxe foncière mensualisée, passez la périodicité à « Monthly instalments »."
		),
	},
	{
		"obligation_name": "Contribution sociale de solidarité (C3S)",
		"tax_type": "C3S",
		"category": OTHER_TAXES,
		"account_prefixes": ["637"],
		"periodicity": "Annual",
		"basis": "Last paid amount",
		"schedule": [(5, 15, 100, "C3S")],
		"description": (
			"Déclarée et payée au 15 mai auprès de l'Urssaf, due au-delà de 19 M€ de chiffre d'affaires."
		),
	},
	{
		"obligation_name": "Taxe sur les véhicules de société",
		"tax_type": "Company vehicle tax (TVS)",
		"category": LOCAL_TAXES,
		"account_prefixes": ["635"],
		"periodicity": "Annual",
		"basis": "Last paid amount",
		"schedule": [(1, 15, 100, "Taxes sur les véhicules")],
		"description": (
			"Taxes annuelles sur les véhicules de tourisme affectés à l'entreprise, "
			"déclarées et payées en janvier sur l'annexe 3310 A de la CA3."
		),
	},
]


def setup_french_tax_obligations(company: str, enabled: bool = False) -> list[str]:
	"""Seed the French tax calendar for ``company``, disabled by default.

	Idempotent: an obligation is identified by its company, its tax type and
	its name, so a second run creates nothing and touches nothing the user
	changed. Returns the names of the obligations created.
	"""
	# the preset needs the tax categories the payments land on
	setup_default_categories()

	created = []
	for preset in FRENCH_TAX_OBLIGATIONS:
		name = _existing_obligation(company, preset)
		if name:
			continue

		# a chart without the French numbering (a test or foreign chart) has no
		# account to read the basis from: the obligation is still created, with
		# a fixed amount of zero and a note asking for the account
		account = _account(company, preset["account_prefixes"])
		basis = preset["basis"] if account else "Fixed amount"
		description = preset["description"]
		if not account:
			description += " " + _(
				"No account starting with {0} was found in the chart of accounts: "
				"set the account and the basis before enabling this obligation."
			).format(", ".join(preset["account_prefixes"]))

		doc = frappe.get_doc(
			{
				"doctype": "Tax Obligation",
				"company": company,
				"obligation_name": preset["obligation_name"],
				"tax_type": preset["tax_type"],
				"cash_flow_category": _category(preset["category"]),
				"gl_account": account,
				"periodicity": preset["periodicity"],
				"basis": basis,
				"percent": preset.get("percent"),
				"amount": preset.get("amount"),
				"minimum_amount": preset.get("minimum_amount"),
				"instalment_day": preset.get("instalment_day", 15),
				"description": description,
				"enabled": 1 if enabled else 0,
				"schedule": [
					{"month": month, "day": day, "share_percent": share, "label": label}
					for month, day, share, label in preset.get("schedule", [])
				],
			}
		)
		doc.insert(ignore_permissions=True)
		created.append(doc.name)

	return created


def _existing_obligation(company: str, preset: dict) -> str | None:
	return frappe.db.exists(
		"Tax Obligation",
		{
			"company": company,
			"tax_type": preset["tax_type"],
			"obligation_name": preset["obligation_name"],
		},
	)


def _category(label: str) -> str | None:
	"""The default tax category of that label, created by ``setup_default_categories``."""
	name = _(label)
	return name if frappe.db.exists("Cash Flow Category", name) else None


def _account(company: str, prefixes: list[str]) -> str | None:
	"""First non-group account of the company matching one of the prefixes."""
	accounts = [
		row
		for row in accounts_by_number_prefix(company, prefixes)
		if row.root_type in ("Liability", "Expense", "Asset")
	]
	return accounts[0].name if accounts else None


@frappe.whitelist()
def load_french_preset(company: str) -> list[str]:
	"""Create the French tax calendar from the Tax Obligation list or the settings."""
	frappe.only_for(("System Manager", "Accounts Manager"))
	frappe.has_permission("Tax Obligation", ptype="create", throw=True)

	if not frappe.db.exists("Company", company):
		frappe.throw(_("Company {0} does not exist").format(company))

	created = setup_french_tax_obligations(company)
	if created:
		frappe.msgprint(
			_("{0} tax obligations created, disabled: enable the ones the company is liable for").format(
				len(created)
			),
			alert=True,
		)
	else:
		frappe.msgprint(_("The French tax obligations already exist"), alert=True)
	return created
