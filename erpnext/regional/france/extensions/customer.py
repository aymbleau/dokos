from erpnext.regional.france.extensions.supplier import (
	get_pappers_data,
)


def validate(doc, method):
	get_pappers_data(doc)
