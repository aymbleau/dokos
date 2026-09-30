# @dokos: the "Payment Approver" role of the Payment Order approval (Accounts Settings threshold)
from erpnext.setup.install import create_payment_approver_role


def execute():
	create_payment_approver_role()
