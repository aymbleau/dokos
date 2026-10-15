# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: a French VAT return filed inside a VAT group.

Two group regimes change the CA3. The company picks its role in its France Tax Settings, and
each return keeps the role it was filed with.

Member of a consolidated payment group (CGI, art. 1693 ter)
    Box 0005 is ticked. The head of the group pays the VAT and takes the credits of its members
    on its own summary return, the 3310-CA3G. The member still files its CA3, but its credit
    (line 25) is transferred to the head on line AA and is never carried forward, and its total
    to pay (lines 28 + 29 + Z5) is paid by the head on line AB: line 32 is zero. The member
    requests no refund: the head does. In the books of the member, both amounts settle on its
    current account with the head of the group (451…).

Representative of a single taxable person, the assujetti unique (CGI, art. 256 C)
    Box 0001 is ticked. The representative files one return for every member and types the
    internal operations between members on line F9. A member other than the representative
    files no CA3 of its own (only its taxes assimilées, on a 3310-A alone): Dokos does not
    consolidate the ledgers of the members, so the representative adds what they declare.
"""

import frappe
from frappe import _
from frappe.utils import flt

GROUP_MEMBER = "Member of a consolidated payment group"
GROUP_REPRESENTATIVE = "Representative of a single taxable person"

#: Every role, in the order of the ``France Tax Settings.vat_group_role`` Select options.
GROUP_ROLES = (GROUP_MEMBER, GROUP_REPRESENTATIVE)

#: the box ticked for each role
GROUP_BOXES = {GROUP_REPRESENTATIVE: "0001", GROUP_MEMBER: "0005"}

#: credit transferred to the head of the group
LINE_AA = "AA"
#: total to pay, paid by the head of the group
LINE_AB = "AB"
#: internal operations between the members of an assujetti unique
LINE_F9 = "F9"

#: what the head of the group pays for a member: lines 28 + 29 + Z5
PAID_BY_HEAD_LINES = ("28", "29", "Z5")
LINE_25 = "25"
LINE_26 = "26"


def is_member(role: str | None) -> bool:
	return role == GROUP_MEMBER


def is_representative(role: str | None) -> bool:
	return role == GROUP_REPRESENTATIVE


def get_group_flags(role: str | None) -> dict[str, bool]:
	"""Box key -> ``True`` of the box the role ticks. Empty outside a group."""
	box = GROUP_BOXES.get(role or "")
	return {box: True} if box else {}


def get_group_inputs(role: str | None, values: dict[str, int]) -> dict[str, int]:
	"""Lines AA and AB of a member, from the evaluated boxes ``values``. Empty for any other role.

	The whole credit goes to the head (line AA = line 25), so nothing is carried forward; the head
	pays the whole total (line AB = lines 28 + 29 + Z5), so the member pays nothing.
	"""
	if not is_member(role):
		return {}
	return {
		LINE_AA: max(values.get(LINE_25, 0) - values.get(LINE_26, 0), 0),
		LINE_AB: sum(values.get(line, 0) for line in PAID_BY_HEAD_LINES),
	}


def validate_group_line(role: str | None, row) -> None:
	"""Line F9 is for the representative of an assujetti unique only; AA and AB follow the role."""
	if row.line_code == LINE_F9 and not is_representative(role):
		frappe.throw(
			_(
				"Manual lines, row #{0}: line F9 is filed by the representative of an assujetti unique only. Set this role in the France Tax Settings of the company."
			).format(row.idx)
		)
	if row.line_code in (LINE_AA, LINE_AB):
		frappe.throw(
			_(
				"Manual lines, row #{0}: line {1} comes from the VAT group role of the company, set in its France Tax Settings."
			).format(row.idx, frappe.bold(row.line_code))
		)


def get_group_amounts(doc, group_account: str | None) -> dict[str, float]:
	"""``account -> signed amount`` the group lines add to the return entry (positive = debit).

	The credit transferred (AA) is a claim on the head of the group, and the total the head pays
	(AB) a debt to it, credited there instead of the VAT payable account: nothing is left to pay to
	the DGFiP.
	"""
	transferred, paid_by_head = flt(doc.get("credit_transferred")), flt(doc.get("paid_by_group"))
	if not (transferred or paid_by_head):
		return {}
	if not group_account:
		frappe.throw(
			_(
				"Set the group current account in the France Tax Settings of company {0}: it takes the VAT credit transferred to the head of the group and the VAT the head pays."
			).format(frappe.bold(doc.company))
		)
	return {group_account: transferred - paid_by_head}
