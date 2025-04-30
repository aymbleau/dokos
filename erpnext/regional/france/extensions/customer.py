from erpnext.regional.france.extensions.supplier import (
	update_billing_address,
	update_public_data,
)


def validate(doc, method):
	update_public_data(doc)


def after_insert(doc, method):
	update_billing_address(doc)
