context("Item", () => {
	before(() => {
		cy.login();
	});

	it("creates a stock item", () => {
		const item_code = `ui_test_item_${Date.now()}`;

		cy.new_form("Item");
		cy.fill_field("item_code", item_code);
		// item_group is mandatory with no default on a real install, and stock_uom is
		// pre-filled from Stock Settings ("Unit" on Dokos).
		cy.set_form_value("item_group", "All Item Groups");
		cy.get_field("stock_uom", "Link").should("not.have.value", "");
		cy.get_field("is_stock_item").should("be.checked");
		cy.save();

		// Dodock renders the document title in the breadcrumb, not in a .title-text
		// node, so assert on the route and the model instead.
		cy.location("pathname").should("eq", `/desk/item/${item_code}`);
		cy.current_doc_name().should("eq", item_code);
	});

	describe("stock levels dashboard", () => {
		beforeEach(() => {
			cy.visit("/desk/item/ui_test_item");
			cy.await_form_idle();
		});

		it("shows the opening stock on first load", () => {
			// stock_levels_html lives on the Inventory tab; nothing on an inactive tab
			// is visible.
			cy.select_form_tab("Inventory");
			cy.get(".stock-levels").should("be.visible");
			// The item opens with stock in Stores; other specs move its quantity around,
			// so assert the dashboard renders that warehouse rather than an exact figure.
			cy.get(".stock-levels .dashboard-list-item")
				.should("have.length.at.least", 1)
				.and("contain", "Stores - UIT");
			cy.get(".stock-levels .inline-graph-count").should("have.length.at.least", 1);
		});

		it("is not duplicated by a field change", () => {
			// A field change re-renders the form; the dashboard used to be appended a
			// second time instead of replaced.
			cy.get('input[data-fieldname="disabled"]').check();
			cy.select_form_tab("Inventory");
			cy.get(".stock-levels").should("have.length", 1);
		});

		it("survives a reload", () => {
			cy.reload();
			cy.await_form_idle();
			cy.select_form_tab("Inventory");
			cy.get(".stock-levels").should("be.visible").and("have.length", 1);
		});
	});
});
