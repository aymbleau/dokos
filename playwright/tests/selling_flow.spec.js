import { test, expect, in_days } from "../support";

test.describe("Selling flow", () => {
	test("Quotation -> Sales Order -> Delivery Note -> Sales Invoice", async ({ desk, erp, api }) => {
		await desk.new_form("Quotation");
		await erp.set_form_value("quotation_to", "Customer");
		await erp.set_form_value("party_name", "ui_test_customer");
		await erp.add_item_row("ui_test_item", 2);
		// Totals live on another tab, so read them off the model.
		await expect.poll(() => erp.form_value("grand_total")).toBeGreaterThan(0);
		await erp.save();
		await erp.submit_doc();

		await erp.create_from("Sales Order");
		await erp.expect_form_value("customer", "ui_test_customer");
		await erp.set_form_value("delivery_date", in_days(7));
		await erp.save();
		const sales_order = await erp.submit_doc();

		await erp.create_from("Delivery Note");
		await erp.save();
		await erp.submit_doc();

		// From the Delivery Note, so the invoice bills the delivery.
		await erp.create_from("Sales Invoice");
		await erp.choose_invoice_type("Sales Invoice");
		await erp.save();
		await erp.submit_doc();
		await expect.poll(() => erp.form_value("outstanding_amount")).toBeGreaterThan(0);

		const { data } = await api.get_doc("Sales Order", sales_order);
		expect(data.per_delivered, "per_delivered").toBe(100);
		expect(data.per_billed, "per_billed").toBe(100);
		expect(data.status, "status").toBe("Completed");
	});
});
