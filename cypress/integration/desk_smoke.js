context("Desk smoke", () => {
	before(() => {
		cy.login();
	});

	it("boots the desk on a set-up site", () => {
		cy.visit("/desk");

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
		// Not /desk/home: neither dodock nor erpnext ships a "Home" workspace on this
		// branch, so that route falls through to the "not found" page — which has no
		// page layout at all. Open a workspace erpnext actually installs.
		cy.visit("/desk/selling");
		cy.get(".layout-main-section").should("be.visible");
		cy.get(".sidebar-item-container").should("exist");
	});

	it("navigates from the global search", () => {
		cy.visit("/desk/selling");
		cy.desk_search("item", "/desk/item");
		cy.location("pathname").should("eq", "/desk/item");
		cy.get(".list-row-container").should("exist");
	});
});
