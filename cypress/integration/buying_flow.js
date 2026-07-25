const in_days = (days) => {
	const d = new Date();
	d.setDate(d.getDate() + days);
	return d.toISOString().slice(0, 10);
};

context("Buying flow", () => {
	before(() => {
		cy.login();
	});

	it("submits a Material Request", () => {
		cy.new_form("Material Request");
		cy.set_form_value("material_request_type", "Purchase");
		cy.set_form_value("schedule_date", in_days(7));
		cy.add_item_row("ui_test_item", 5);
		cy.save();
		cy.submit_doc();

		cy.window().its("cur_frm.doc.status").should("eq", "Pending");
	});

	it("Purchase Order -> Purchase Receipt -> Purchase Invoice", () => {
		// --- Purchase Order ---
		cy.new_form("Purchase Order");
		cy.set_form_value("supplier", "ui_test_supplier");
		cy.set_form_value("schedule_date", in_days(7));
		cy.add_item_row("ui_test_item", 5);
		// The fixture item only has a selling price, so set a buying rate explicitly.
		cy.set_child_value("items", 1, "rate", 40);
		cy.save();
		cy.submit_doc();
		cy.current_doc_name().as("purchase_order");

		// --- Purchase Receipt ---
		cy.create_from("Purchase Receipt");
		cy.save();
		cy.submit_doc();

		// --- Purchase Invoice ---
		cy.create_from("Purchase Invoice");
		cy.save();
		cy.submit_doc();

		cy.get("@purchase_order").then((purchase_order) => {
			cy.get_doc("Purchase Order", purchase_order).then((res) => {
				expect(res.data.per_received, "per_received").to.eq(100);
				expect(res.data.per_billed, "per_billed").to.eq(100);
			});
		});
	});
});
