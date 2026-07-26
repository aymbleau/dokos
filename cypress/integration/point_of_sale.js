context("Point of Sale", () => {
	before(() => {
		cy.login();
		// A desk page must be loaded before cy.call / cy.get_list / cy.insert_submitted_doc,
		// which read window.frappe.csrf_token.
		cy.visit("/desk/home");

		// Pre-create the open POS session for the logged-in user so the app loads
		// straight into the selling screen instead of the "Create POS Opening Entry"
		// dialog (a grid dialog that is brittle to drive and not what this spec tests).
		cy.call("frappe.auth.get_logged_user").then((res) => {
			const user = res.message;
			cy.get_list(
				"POS Opening Entry",
				["name"],
				[
					["user", "=", user],
					["status", "=", "Open"],
					["docstatus", "=", 1],
				]
			).then((list) => {
				if (list.data.length) return;
				// Stamp the entry with the desk's clock, not the browser's:
				// pos_controller compares period_start_date against
				// frappe.datetime.get_today(), which resolves in the session's time zone.
				// A UTC `new Date()` puts the two on different days for part of the day,
				// and the POS then opens on an "Outdated POS Opening Entry" dialog that
				// covers the item search.
				cy.window().then((win) => {
					cy.insert_submitted_doc("POS Opening Entry", {
						period_start_date: win.frappe.datetime.now_datetime(),
						posting_date: win.frappe.datetime.get_today(),
						company: "UI Test Co",
						pos_profile: "ui_test_pos_profile",
						user,
						balance_details: [{ mode_of_payment: "Cash", opening_amount: 0 }],
					});
				});
			});
		});
	});

	it("opens the selling screen and adds an item to the cart", () => {
		cy.visit("/desk/point-of-sale");

		// The item selector renders once the profile's item data has loaded.
		cy.get(".point-of-sale-app", { timeout: 60000 }).should("be.visible");
		cy.get(".items-selector .items-container .item-wrapper", { timeout: 60000 }).should(
			"have.length.at.least",
			1
		);

		cy.get(".items-selector .search-field input").type("ui_test_item");
		cy.get(".items-selector .items-container")
			.contains(".item-wrapper", "UI Test Item")
			.click();

		// The cart now holds the item.
		cy.get(".customer-cart-container .cart-container").should("contain", "UI Test Item");
		cy.get(".customer-cart-container").should("contain", "Grand Total");
	});
});
