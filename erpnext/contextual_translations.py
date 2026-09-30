from frappe import _

# @dokos: "Check" is ambiguous. Frappe translates DocType names and field labels with their
# DocType as context, so the meanings that differ from the context-free "Check" live here.
# The cheque meaning is the US "Check" Mode of Payment created by the setup wizard.
_("Check", context="Mode of Payment")
# The "check" field of a bank transaction rule condition is a match condition (Contains, Starts With...)
_("Check", context="Bank Transaction Rule Description Conditions")
