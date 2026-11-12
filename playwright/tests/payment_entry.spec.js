import { test, expect } from "../support";

test.describe("Payment Entry", () => {
	test("collects a payment and clears the invoice", async ({ page, desk, erp, api }) => {
		// A self-contained submitted invoice, so the spec does not depend on another one.
		// With the customer preset, the invoice assistant only asks for the invoice type.
		await page.goto("/desk/sales-invoice");
		await desk.ready();
		await erp.new_doc("Sales Invoice", { customer: "ui_test_customer" });
		await erp.choose_invoice_type("Sales Invoice");
		await erp.expect_form_value("customer", "ui_test_customer");
		await erp.add_item_row("ui_test_item", 3);
		await erp.save();
		const invoice = await erp.submit_doc();
		await expect.poll(() => erp.form_value("outstanding_amount")).toBeGreaterThan(0);

		// "Payment" opens the @dokos QuickPaymentPanel; "Open Full Form" falls back to
		// the make_payment_entry mapper.
		await erp.open_button_group("Create");
		await erp.click_menu_item("Payment");
		await page.locator(".qpp-full-form-btn").click();

		await erp.expect_route("payment-entry/", { exact: false });
		await erp.await_form_idle();
		await erp.expect_form_value("payment_type", "Receive");
		await erp.expect_form_value("references.0.reference_name", invoice);
		await expect.poll(() => erp.form_value("paid_amount")).toBeGreaterThan(0);

		await erp.save();
		await erp.submit_doc();

		const { data } = await api.get_doc("Sales Invoice", invoice);
		expect(data.outstanding_amount).toBe(0);
		expect(data.status).toBe("Paid");
	});

	test("adds no exchange gain/loss on a payment in the company currency", async ({
		page,
		desk,
		erp,
	}) => {
		await desk.new_form("Payment Entry");
		await erp.set_form_value("payment_type", "Pay");
		await erp.set_form_value("party_type", "Supplier");
		await erp.set_form_value("party", "ui_test_supplier");
		const cash_account = await page.evaluate(async () => {
			const r = await frappe.db.get_value(
				"Company",
				cur_frm.doc.company,
				"default_cash_account"
			);
			return r.message.default_cash_account;
		});
		await erp.set_form_value("paid_from", cash_account);
		await erp.set_form_value("paid_amount", 1000);

		await erp.expect_form_value("base_paid_amount", 1000);
		// #740: a 1000 exchange gain/loss deduction used to be added here.
		await expect.poll(() => erp.form_value("deductions.length")).toBeFalsy();
		await erp.expect_form_value("unallocated_amount", 1000);
	});
});
