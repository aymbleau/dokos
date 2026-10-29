context("Payment Entry", () => {
	let invoice;

	before(() => {
		cy.login();

		// Build a self-contained submitted Sales Invoice so this spec doesn't depend on
		// the ordering of the selling flow (cypress-split shards run specs separately).
		cy.new_form("Sales Invoice");
		cy.set_form_value("customer", "ui_test_customer");
		cy.add_item_row("ui_test_item", 3);
		cy.save();
		cy.submit_doc();
		cy.current_doc_name().then((name) => {
			invoice = name;
		});
	});

	it("collects a payment against the invoice", () => {
		cy.visit(`/desk/sales-invoice/${invoice}`);
		cy.await_form_idle();
		cy.window().its("cur_frm.doc.outstanding_amount").should("be.gt", 0);

		// erpnext's "Payment" entry point is the @dokos QuickPaymentPanel overlay; its
		// "Open Full Form" button drops to the native make_payment_entry mapper.
		cy.findByRole("button", { name: "Create" }).click();
		cy.get('[data-label="Payment"]:visible').first().click();
		cy.get(".qpp-full-form-btn", { timeout: 20000 }).should("be.visible").click();

		cy.assert_desk_route("payment-entry/", { exact: false });
		cy.await_form_idle();

		cy.window().its("cur_frm.doc.payment_type").should("eq", "Receive");
		cy.window().its("cur_frm.doc.references.0.reference_name").should("eq", invoice);
		cy.window().its("cur_frm.doc.paid_amount").should("be.gt", 0);

		cy.save();
		cy.submit_doc();
	});

	it("clears the invoice's outstanding amount", () => {
		cy.get_doc("Sales Invoice", invoice).then((res) => {
			expect(res.data.outstanding_amount).to.eq(0);
			expect(res.data.status).to.eq("Paid");
		});
	});

	it("adds no exchange gain/loss on a payment in the company currency", () => {
		cy.new_form("Payment Entry");
		cy.set_form_value("payment_type", "Pay");
		cy.set_form_value("party_type", "Supplier");
		cy.set_form_value("party", "ui_test_supplier");
		cy.window()
			.then((win) =>
				win.frappe.db.get_value("Company", win.cur_frm.doc.company, "default_cash_account")
			)
			.then((r) => cy.set_form_value("paid_from", r.message.default_cash_account));
		cy.set_form_value("paid_amount", 1000);
		cy.await_form_idle();

		cy.window().its("cur_frm.doc.base_paid_amount").should("eq", 1000);
		// #740: before the fix, a 1000 exchange gain/loss deduction was added here
		cy.window()
			.its("cur_frm.doc")
			.should((doc) => {
				expect(doc.deductions || []).to.have.length(0);
				expect(doc.unallocated_amount).to.eq(1000);
			});
	});
});
