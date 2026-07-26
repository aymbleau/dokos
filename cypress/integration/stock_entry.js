const bin_filters = [
	["item_code", "=", "ui_test_item"],
	["warehouse", "=", "Stores - UIT"],
];

context("Stock Entry", () => {
	// Cypress clears aliases between tests, so carry the name in a plain variable.
	let stock_entry;

	before(() => {
		cy.login();
	});

	it("receives material into a warehouse", () => {
		let qty_before;

		// A desk page must be loaded before cy.get_list (it reads window.frappe.csrf_token).
		cy.new_form("Stock Entry");
		cy.get_list("Bin", ["actual_qty"], bin_filters).then((res) => {
			qty_before = res.data.length ? res.data[0].actual_qty : 0;
		});

		cy.set_form_value("stock_entry_type", "Material Receipt");
		cy.add_item_row("ui_test_item", 7);
		cy.set_child_value("items", 1, "t_warehouse", "Stores - UIT");
		cy.set_child_value("items", 1, "basic_rate", 50);
		cy.save();
		cy.submit_doc();

		cy.current_doc_name().then((name) => {
			stock_entry = name;
		});

		// The receipt landed in the bin.
		cy.get_list("Bin", ["actual_qty"], bin_filters).then((res) => {
			expect(res.data[0].actual_qty).to.eq(qty_before + 7);
		});
	});

	it("shows up in the Stock Ledger report", () => {
		// The report auto-runs against the default company/date filters and already
		// covers our just-submitted movement, so just assert it rendered our voucher.
		cy.visit("/desk/query-report/Stock Ledger");
		cy.get(".datatable", { timeout: 60000 }).should("exist");
		cy.get(".dt-scrollable").should("contain", "ui_test_item");
		cy.get(".dt-scrollable").should("contain", stock_entry);
	});
});
