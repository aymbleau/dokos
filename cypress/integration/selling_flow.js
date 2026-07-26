const in_days = (days) => {
	const d = new Date();
	d.setDate(d.getDate() + days);
	return d.toISOString().slice(0, 10);
};

context("Selling flow", () => {
	before(() => {
		cy.login();
	});

	it("Quotation -> Sales Order -> Delivery Note -> Sales Invoice", () => {
		// --- Quotation ---
		cy.new_form("Quotation");
		cy.set_form_value("quotation_to", "Customer");
		cy.set_form_value("party_name", "ui_test_customer");
		cy.add_item_row("ui_test_item", 2);

		// Totals live on another tab, so read them off the model rather than the DOM.
		cy.window().its("cur_frm.doc.grand_total").should("be.gt", 0);
		cy.save();
		cy.submit_doc();

		// --- Sales Order ---
		cy.create_from("Sales Order");
		cy.window().its("cur_frm.doc.customer").should("eq", "ui_test_customer");
		cy.set_form_value("delivery_date", in_days(7));
		cy.save();
		cy.submit_doc();
		cy.current_doc_name().as("sales_order");

		// --- Delivery Note ---
		cy.create_from("Delivery Note");
		cy.save();
		cy.submit_doc();

		// --- Sales Invoice (from the Delivery Note, so it bills the delivery) ---
		cy.create_from("Sales Invoice");
		cy.save();
		cy.submit_doc();

		cy.window().its("cur_frm.doc.outstanding_amount").should("be.gt", 0);

		// The order is fully delivered and fully billed now.
		cy.get("@sales_order").then((sales_order) => {
			cy.get_doc("Sales Order", sales_order).then((res) => {
				expect(res.data.per_delivered, "per_delivered").to.eq(100);
				expect(res.data.per_billed, "per_billed").to.eq(100);
				expect(res.data.status, "status").to.eq("Completed");
			});
		});
	});
});
