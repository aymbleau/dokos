from __future__ import annotations

from typing import TYPE_CHECKING

from erpnext.regional.france.extensions.supplier import (
	update_billing_address,
	update_public_data,
)

if TYPE_CHECKING:
	from erpnext.selling.doctype.customer.customer import Customer


def validate(doc: "Customer", method: str | None = None) -> None:
	update_public_data(doc)


def on_update(doc: "Customer", method: str | None = None) -> None:
	update_billing_address(doc)
