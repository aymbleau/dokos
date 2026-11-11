import { test, expect, in_days } from "../support";

test.describe("Buying flow", () => {
	test("submits a Material Request", async ({ desk, erp }) => {
		await desk.new_form("Material Request");
		await erp.set_form_value("material_request_type", "Purchase");
		await erp.set_form_value("schedule_date", in_days(7));
		await erp.add_item_row("ui_test_item", 5);
		await erp.save();
		await erp.submit_doc();

		await erp.expect_form_value("status", "Pending");
	});

	test("Purchase Order -> Purchase Receipt -> Purchase Invoice", async ({ desk, erp, api }) => {
		await desk.new_form("Purchase Order");
		await erp.set_form_value("supplier", "ui_test_supplier");
		await erp.set_form_value("schedule_date", in_days(7));
		await erp.add_item_row("ui_test_item", 5);
		// The fixture item only has a selling price.
		await erp.set_child_value("items", 1, "rate", 40);
		await erp.save();
		const purchase_order = await erp.submit_doc();

		await erp.create_from("Purchase Receipt");
		await erp.save();
		await erp.submit_doc();

		await erp.create_from("Purchase Invoice");
		await erp.choose_invoice_type("Purchase Invoice");
		await erp.save();
		await erp.submit_doc();

		const { data } = await api.get_doc("Purchase Order", purchase_order);
		expect(data.per_received, "per_received").toBe(100);
		expect(data.per_billed, "per_billed").toBe(100);
	});
});
