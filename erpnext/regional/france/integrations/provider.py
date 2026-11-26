# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""What an accounting integration gives the Accounting integrations page.

The page never names a provider. Each one is a subclass listed in the
``accounting_integration_providers`` hook, and the page reads it through
:mod:`erpnext.regional.france.integrations.api`.
"""

import frappe
from frappe import _

from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import last_run

HOOK = "accounting_integration_providers"

#: Field types the settings dialog can show and edit.
SETTINGS_FIELDTYPES = (
	"Check",
	"Data",
	"Date",
	"Int",
	"Currency",
	"Float",
	"Select",
	"Small Text",
	"Password",
	"Link",
)


def get_providers(company: str) -> list["AccountingIntegrationProvider"]:
	return [frappe.get_attr(path)(company) for path in frappe.get_hooks(HOOK)]


def get_provider(company: str, name: str) -> "AccountingIntegrationProvider":
	for provider in get_providers(company):
		if provider.name == name:
			return provider
	frappe.throw(_("Unknown accounting integration: {0}").format(frappe.utils.escape_html(name)))


class AccountingIntegrationProvider:
	#: Id used in URLs and API calls.
	name: str = ""
	#: Name shown on the page and stored in the Accounting Integration Log.
	label: str = ""
	#: The doctype holding one connection per company. Its permissions are the page's.
	connection_doctype: str | None = None
	#: Shown as a disabled "Soon" tab, with nothing behind it.
	coming_soon: bool = False
	#: Tab Break fieldnames of the connection doctype that the settings dialog shows.
	settings_tabs: tuple[str, ...] = ()

	def __init__(self, company: str):
		self.company = company

	# The page's sections. Subclasses override these.

	def get_actions(self) -> dict:
		"""Action id -> callable taking the company first. The only things the page can run."""
		return {}

	def get_status(self) -> dict:
		return {"state": "not_configured"}

	def get_exchanges(self) -> list[dict]:
		return []

	def get_attention(self) -> list[dict]:
		return []

	def get_setup(self) -> list[dict]:
		return []

	def get_more_actions(self) -> list[dict]:
		"""The header's overflow menu."""
		return []

	def describe_result(self, action: str, result) -> dict:
		"""What the page tells the user once an action returns."""
		if isinstance(result, str):
			return {"message": result, "indicator": "blue"}
		return {"message": _("Done"), "indicator": "green"}

	# Shared behaviour.

	def can(self, ptype: str) -> bool:
		"""Permission on this company's connection, so User Permissions on Company apply."""
		if not self.connection_doctype:
			return False
		name = self.connection_name()
		if name:
			return frappe.has_permission(self.connection_doctype, ptype, doc=name)
		return frappe.has_permission(self.connection_doctype, ptype)

	def connection_name(self) -> str | None:
		return frappe.db.get_value(self.connection_doctype, {"company": self.company})

	def overview(self) -> dict:
		head = {"name": self.name, "label": self.label, "coming_soon": self.coming_soon}
		if self.coming_soon:
			return head
		status = self.get_status()
		configured = status["state"] != "not_configured"
		return head | {
			"can_write": self.can("write"),
			"can_create": frappe.has_permission(self.connection_doctype, "create"),
			"connection": {"doctype": self.connection_doctype, "name": self.connection_name()},
			"status": status,
			"exchanges": self.get_exchanges() if configured else [],
			"attention": self.get_attention() if configured else [],
			"setup": self.get_setup() if configured else [],
			"more_actions": self.get_more_actions() if configured else [],
		}

	def run(self, action: str, args: dict) -> dict:
		actions = self.get_actions()
		if action not in actions:
			frappe.throw(_("{0} has no action {1}.").format(self.label, frappe.utils.escape_html(action)))
		result = actions[action](self.company, **args)
		return self.describe_result(action, result) | {"data": result}

	def last_run(self, exchange: str, whole_runs_only: bool = False) -> dict | None:
		run = last_run(self.company, self.label, exchange, whole_runs_only=whole_runs_only)
		return run and {"status": run.status, "summary": run.summary, "at": run.started_at}

	def get_settings(self) -> list[dict]:
		"""The connection's fields, grouped by tab, as the settings dialog draws them.

		A password never leaves the server: the dialog only learns whether one is set.
		Without a connection yet, the fields come with their defaults, to set it up.
		"""
		doc = self.connection_doc()
		sections = []
		for field in self.settings_fields():
			if field.fieldtype == "Tab Break":
				sections.append({"id": field.fieldname, "label": _(field.label), "fields": []})
				continue
			sections[-1]["fields"].append(describe_field(doc, field))
		return sections

	def save_settings(self, values: dict) -> None:
		"""Save the dialog's changes, or create the company's connection from them."""
		doc = self.connection_doc()
		editable = {f.fieldname: f for f in self.settings_fields() if is_editable(f, doc.is_new())}
		for fieldname, value in values.items():
			field = editable.get(fieldname)
			if not field:
				frappe.throw(_("{0} cannot be changed here.").format(frappe.utils.escape_html(fieldname)))
			# An empty password means "keep the one that is set".
			if field.fieldtype == "Password" and not value:
				continue
			doc.set(fieldname, value)
		if doc.is_new():
			doc.insert()
		else:
			doc.save()

	def connection_doc(self):
		name = self.connection_name()
		if name:
			return frappe.get_doc(self.connection_doctype, name)
		return frappe.new_doc(self.connection_doctype, company=self.company)

	def settings_fields(self) -> list:
		"""The listed tabs' Tab Breaks and their fields, in form order."""
		meta = frappe.get_meta(self.connection_doctype)
		fields, tab = [], None
		for field in meta.fields:
			# The field the record is named after (the company) is not a setting.
			if meta.autoname == f"field:{field.fieldname}":
				continue
			if field.fieldtype == "Tab Break":
				tab = field.fieldname
				if tab in self.settings_tabs:
					fields.append(field)
				continue
			if tab in self.settings_tabs and field.fieldtype in SETTINGS_FIELDTYPES and not field.hidden:
				fields.append(field)
		return fields


def action(
	key, label, args=None, preview=None, route=None, panel=None, primary=False, disabled=False
) -> dict:
	"""A button on the page.

	``args`` names the dialog that asks for the action's arguments first: ``"period"``
	(from and to dates) or ``"fiscal_year"``. ``preview`` is the action that dialog runs
	to show what would happen. An action with a ``route`` only opens that Desk route, and
	one with a ``panel`` opens that side panel of the page (``"import_review"``).
	"""
	return {
		"id": key,
		"label": label,
		"args": args,
		"preview": preview,
		"route": route,
		"panel": panel,
		"primary": primary,
		"disabled": disabled,
	}


def describe_field(doc, field) -> dict:
	described = {
		"fieldname": field.fieldname,
		"fieldtype": field.fieldtype,
		"label": _(field.label),
		"description": _(field.description) if field.description else None,
		"options": field.options,
		"reqd": field.reqd,
		"read_only": not is_editable(field, doc.is_new()),
	}
	if field.fieldtype == "Password":
		return described | {"is_set": bool(doc.get(field.fieldname))}
	return described | {"value": doc.get(field.fieldname)}


def is_editable(field, creating: bool = False) -> bool:
	return not (field.read_only or (field.set_only_once and not creating))
