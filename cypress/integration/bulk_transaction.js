const in_days = (days) => {
	const d = new Date();
	d.setDate(d.getDate() + days);
	return d.toISOString().slice(0, 10);
};

context("Bulk transaction processing", () => {
	const orders = [];
	// A marker shared by exactly this run's orders, so the list can be filtered down to
	// only them and selected with a single "select all".
	const marker = `ui_test_bulk_${Date.now()}`;

	before(() => {
		cy.login();
		// A desk page must be loaded before cy.insert_submitted_doc / cy.get_doc, which
		// read window.frappe.csrf_token.
		cy.visit("/desk/home");

		// Two fresh submitted Sales Orders, not yet billed, for the bulk action to act on.
		for (let i = 0; i < 2; i++) {
			cy.insert_submitted_doc("Sales Order", {
				customer: "ui_test_customer",
				delivery_date: in_days(7),
				po_no: marker,
				items: [{ item_code: "ui_test_item", qty: 1, rate: 100 }],
			}).then((name) => orders.push(name));
		}
	});

	it("bulk-creates Sales Invoices from the Sales Order list", () => {
		// Filter the list to only this run's two orders, then select all of them — one
		// select-all click is reliable where per-row clicks race the list re-render.
		cy.visit(`/desk/sales-order?po_no=${marker}`);
		cy.get(".list-row-checkbox", { timeout: 30000 }).should("have.length", 2);

		cy.get(".list-header-subject .list-check-all").click({ force: true });
		cy.get(".list-row-checkbox:checked").should("have.length", 2);

		cy.click_action_button("Sales Invoice");
		cy.click_modal_primary_button("Yes");

		// erpnext.utilities.bulk_transaction.transaction_processing enqueues a background
		// job that creates a (draft) Sales Invoice per order, so poll each order until its
		// invoice exists.
		const wait_until_invoiced = (name, attempt = 0) => {
			// Child doctypes aren't directly listable, so filter the parent Sales Invoice
			// by its Sales Invoice Item.sales_order.
			cy.get_list(
				"Sales Invoice",
				["name"],
				[["Sales Invoice Item", "sales_order", "=", name]]
			).then((res) => {
				if (res.data.length >= 1) return;
				if (attempt >= 120) {
					throw new Error(`No Sales Invoice created for ${name} after 120s`);
				}
				cy.wait(1000);
				wait_until_invoiced(name, attempt + 1);
			});
		};

		orders.forEach((name) => wait_until_invoiced(name));
	});
});
