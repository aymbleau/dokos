context("Customer", () => {
	before(() => {
		cy.login();
	});

	it("defaults customer_group and territory on a new form", () => {
		cy.new_form("Customer");

		// Selling Settings' defaults must land on the form. A blank customer_group here
		// is the failure mode behind the "bare Customer insert" pitfall: the root group
		// gets filled in from the global default and then fails group-node validation.
		cy.get_field("customer_group", "Link").should("not.have.value", "");
		cy.get_field("territory", "Link").should("not.have.value", "");
	});

	it("creates a customer", () => {
		const name = `ui_test_customer_${Date.now()}`;

		cy.new_form("Customer");
		cy.fill_field("customer_name", name);
		cy.get_field("customer_type", "Select").select("Company");
		cy.save();

		// Dodock renders the document title in the breadcrumb, not in a .title-text node.
		cy.location("pathname").should("contain", "/desk/customer/");
		cy.get_field("customer_name").should("have.value", name);
	});

	it("lists the fixture customer", () => {
		cy.go_to_list("Customer");
		cy.get(".list-row-container").should("contain", "ui_test_customer");
	});
});
