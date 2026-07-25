context("Desk smoke", () => {
	before(() => {
		cy.login();
	});

	it("boots the desk on a set-up site", () => {
		cy.visit("/desk/home");

		// A site whose setup is incomplete redirects every route to the setup wizard,
		// which would make every other spec fail in a confusing way.
		cy.location("pathname").should("not.contain", "setup-wizard");
		cy.get("body").should("have.attr", "data-ajax-state", "complete");
	});

	it("runs against the UI test company", () => {
		// Guard rail: if baseUrl points at the wrong site (an unresolved hostname falls
		// through to the bench's default site), every later spec would write into
		// somebody's real data. Fail loudly here instead.
		cy.window()
			.its("frappe.boot.sysdefaults.company")
			.should("eq", "UI Test Co");
	});

	it("renders an erpnext workspace", () => {
		cy.visit("/desk/home");
		cy.get(".layout-main-section").should("be.visible");
		cy.get(".sidebar-item-container").should("exist");
	});

	it("navigates from the global search", () => {
		cy.visit("/desk/home");
		cy.desk_search("item");
		cy.location("pathname").should("eq", "/desk/item");
		cy.get(".list-row-container").should("exist");
	});
});
