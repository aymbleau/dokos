const in_days = (days) => {
	const d = new Date();
	d.setDate(d.getDate() + days);
	return d.toISOString().slice(0, 10);
};

context("Down payment invoice", () => {
	before(() => {
		cy.login();
	});

	it("Sales Order -> Down Payment Invoice gets a valid conversion factor", () => {
		// --- Sales Order ---
		cy.new_form("Sales Order");
		// This site hosts several companies, so none is auto-selected as a default the way
		// it would be on a pristine single-company CI site.
		cy.set_form_value("company", "UI Test Co");
		cy.set_form_value("customer", "ui_test_customer");
		cy.add_item_row("ui_test_item", 2);
		// Sales Order Item.delivery_date is mandatory; setting the header field cascades it
		// onto the row already in the grid (Sales Order's delivery_date form handler).
		cy.set_form_value("delivery_date", in_days(7));
		cy.save();
		cy.submit_doc();

		// --- Sales Invoice, routed through the "Down Payment Invoice" option ---
		// A new invoice mapped from a Sales Order (every item carries so_detail) opens the
		// "Sales Invoice Creation Assistant" automatically on load.
		cy.create_from("Sales Invoice");

		cy.contains(".option-tile", "Down Payment Invoice").click();
		cy.fill_field("down_payment_label", "Down payment 30%");
		// Scope to the assistant dialog: the form's own (hidden) sidebar Save button is also
		// a .btn-primary labelled "Save" and comes first in the DOM.
		cy.get_open_dialog().contains(".btn.btn-primary", "Save").click();

		// The generated item row carries no item_code, so nothing derives its conversion
		// factor from an Item/UOM lookup: erpnext.down_payment.set_down_payment_lines must
		// set it explicitly, or the row's mandatory Conversion Factor field is left at 0
		// and the invoice can never be saved.
		cy.window().its("cur_frm.doc.items.0.conversion_factor").should("eq", 1);

		cy.save();
		cy.window().its("cur_frm.doc.__islocal").should("not.be.ok");
		cy.window().its("cur_frm.doc.is_down_payment_invoice").should("eq", 1);
	});
});
