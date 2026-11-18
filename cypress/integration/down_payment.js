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

	// @dokos: dokos/dokos#773 -- the down payment invoice is the order scaled down, with its VAT,
	// whether the order prices include VAT or not. The form computes it first, and the server
	// must keep the same figures once the invoice is saved.
	// Order: 1 000 excluding VAT, 1 200 including VAT. Down payment: 30%, or 600 typed in.
	const VAT_TEMPLATES = {
		excluded: { template: "UI Test VAT 20% excluded - UIT", rate: 1000, included: 0 },
		included: { template: "UI Test VAT 20% included - UIT", rate: 1200, included: 1 },
	};
	const DOWN_PAYMENTS = {
		percentage: { field: "down_payment_percentage", value: "30", net: 300, vat: 60, gross: 360 },
		amount: { field: "down_payment_amount", value: "600", net: 500, vat: 100, gross: 600 },
	};

	const assert_down_payment = (mode, expected) => {
		cy.window()
			.its("cur_frm.doc")
			.should((doc) => {
				expect(doc.is_down_payment_invoice).to.eq(1);
				expect(doc.items).to.have.length(1);
				// The line is entered like the order lines: VAT included or not
				expect(doc.items[0].rate).to.be.closeTo(mode.included ? expected.gross : expected.net, 0.01);
				expect(doc.items[0].net_amount).to.be.closeTo(expected.net, 0.01);
				expect(doc.taxes).to.have.length(1);
				expect(doc.taxes[0].included_in_print_rate).to.eq(mode.included);
				expect(doc.taxes[0].tax_amount).to.be.closeTo(expected.vat, 0.01);
				expect(doc.net_total).to.be.closeTo(expected.net, 0.01);
				expect(doc.grand_total).to.be.closeTo(expected.gross, 0.01);
			});
	};

	for (const [mode_name, mode] of Object.entries(VAT_TEMPLATES)) {
		for (const [down_payment_name, down_payment] of Object.entries(DOWN_PAYMENTS)) {
			it(`Prices ${mode_name} VAT, down payment by ${down_payment_name}: the invoice carries its VAT`, () => {
				cy.new_form("Sales Order");
				cy.set_form_value("company", "UI Test Co");
				cy.set_form_value("customer", "ui_test_customer");
				cy.add_item_row("ui_test_service_item", 1);
				cy.set_child_value("items", 1, "rate", mode.rate);
				cy.set_form_value("delivery_date", in_days(7));
				cy.set_form_value("taxes_and_charges", mode.template);
				cy.await_form_idle();
				cy.window().its("cur_frm.doc.taxes.0.included_in_print_rate").should("eq", mode.included);
				cy.window().its("cur_frm.doc.grand_total").should("eq", 1200);
				cy.save();
				cy.submit_doc();

				cy.create_from("Sales Invoice");
				cy.contains(".option-tile", "Down Payment Invoice").click();
				cy.fill_field("down_payment_label", "Down payment");
				cy.fill_field(down_payment.field, down_payment.value).blur();
				if (down_payment_name === "amount") {
					cy.get_open_dialog().find('[data-fieldname="down_payment_percentage"]').should("not.be.visible");
				}
				cy.get_open_dialog().contains(".btn.btn-primary", "Save").click();
				cy.await_form_idle();

				// Computed on the form
				assert_down_payment(mode, down_payment);

				// Kept by the server
				cy.save();
				cy.window().its("cur_frm.doc.__islocal").should("not.be.ok");
				assert_down_payment(mode, down_payment);
			});
		}
	}
});
