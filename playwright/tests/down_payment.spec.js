import { test, expect, in_days } from "../support";

test.describe("Down payment invoice", () => {
	test("Sales Order -> Down Payment Invoice gets a valid conversion factor", async ({
		page,
		desk,
		erp,
	}) => {
		await desk.new_form("Sales Order");
		// The site can host several companies, so none is a default.
		await erp.set_form_value("company", "UI Test Co");
		await erp.set_form_value("customer", "ui_test_customer");
		await erp.add_item_row("ui_test_item", 2);
		// Cascades onto the row already in the grid.
		await erp.set_form_value("delivery_date", in_days(7));
		await erp.save();
		await erp.submit_doc();

		// An invoice mapped from a Sales Order opens the "Sales Invoice Creation
		// Assistant" on load.
		await erp.create_from("Sales Invoice");
		await page.locator(".option-tile", { hasText: "Down Payment Invoice" }).click();
		await desk.fill_field("down_payment_label", "Down payment 30%");
		await desk.get_open_dialog().locator(".btn.btn-primary", { hasText: "Save" }).click();

		// The generated row has no item_code, so set_down_payment_lines must set the
		// conversion factor itself, or the invoice can never be saved.
		await erp.expect_form_value("items.0.conversion_factor", 1);

		await erp.save();
		await erp.expect_form_value("is_down_payment_invoice", 1);
	});
});
