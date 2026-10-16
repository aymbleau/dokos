# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the control results of a French declaration.

A declaration is checked before it is filed. Each control gives one result, kept on the
declaration (a JSON field) and shown on its form by ``erpnext.regional.france.render_controls``:

``Blocking``
    The administration rejects the declaration, or it does not say what the ledger says. A failed
    blocking control stops the submit.
``Warning``
    The accountant must look, and may go on.
``Info``
    A fact the accountant should know. It never stops anything.

This module holds the shape of a result only. The rules of each declaration live in their own
module (:mod:`erpnext.regional.france.vat_controls` for the VAT return).
"""

from frappe.utils import fmt_money

LEVEL_BLOCKING = "Blocking"
LEVEL_WARNING = "Warning"
LEVEL_INFO = "Info"

STATUS_PASSED = "Passed"
STATUS_FAILED = "Failed"

#: Display order of the results: failed blocking, failed warning, failed info, then passed.
_ORDER = {
	(STATUS_FAILED, LEVEL_BLOCKING): 0,
	(STATUS_FAILED, LEVEL_WARNING): 1,
	(STATUS_FAILED, LEVEL_INFO): 2,
}


def control(
	code: str,
	level: str,
	title: str,
	failed: bool = False,
	detail: str | None = None,
	reference: str | None = None,
	action: dict | None = None,
) -> dict:
	"""One control result. ``reference`` is the error code of the DGFiP, when the rule is theirs."""
	return {
		"code": code,
		"level": level,
		"status": STATUS_FAILED if failed else STATUS_PASSED,
		"title": title,
		"detail": detail,
		"reference": reference,
		"action": action if failed else None,
	}


def get_blocking(controls: list[dict]) -> list[dict]:
	"""The failed blocking controls."""
	return [
		row
		for row in controls or []
		if row.get("level") == LEVEL_BLOCKING and row.get("status") == STATUS_FAILED
	]


def sort_controls(controls: list[dict]) -> list[dict]:
	"""The results, the failed ones first: blocking, then warning, then info. The sort is stable."""
	return sorted(controls, key=lambda row: _ORDER.get((row["status"], row["level"]), len(_ORDER)))


def euros(amount) -> str:
	return fmt_money(amount, precision=0, currency="EUR")
