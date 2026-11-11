import { test, expect } from "../support";

test.describe("Item", () => {
	test("creates a stock item", async ({ desk, erp }) => {
		const item_code = `ui_test_item_${Date.now()}`;

		await desk.new_form("Item");
		await desk.fill_field("item_code", item_code);
		// item_group has no default on a real install; stock_uom comes from Stock Settings.
		await erp.set_form_value("item_group", "All Item Groups");
		await expect(desk.get_field("stock_uom", "Link")).not.toHaveValue("");
		await expect(desk.get_field("is_stock_item")).toBeChecked();
		await erp.save();

		await erp.expect_route(`item/${item_code}`);
		expect(await erp.current_doc_name()).toBe(item_code);
	});

	test.describe("stock levels dashboard", () => {
		test.beforeEach(async ({ page, erp }) => {
			await page.goto("/desk/item/ui_test_item");
			await erp.await_form_idle();
		});

		test("shows the opening stock on first load", async ({ page, desk }) => {
			// stock_levels_html lives on the Inventory tab.
			await desk.select_form_tab("Inventory");
			const levels = page.locator(".stock-levels");
			await expect(levels).toBeVisible();
			// Other specs move the quantity around, so assert the warehouse only.
			await expect(levels.locator(".dashboard-list-item", { hasText: "Stores - UIT" }).first()).toBeVisible();
			await expect(levels.locator(".inline-graph-count").first()).toBeAttached();
		});

		test("is not duplicated by a field change", async ({ page, desk }) => {
			// A field change re-renders the form; the dashboard used to be appended twice.
			await page.locator('input[data-fieldname="disabled"]').check();
			await desk.select_form_tab("Inventory");
			await expect(page.locator(".stock-levels")).toHaveCount(1);
		});

		test("survives a reload", async ({ page, desk, erp }) => {
			await page.reload();
			await erp.await_form_idle();
			await desk.select_form_tab("Inventory");
			await expect(page.locator(".stock-levels")).toHaveCount(1);
			await expect(page.locator(".stock-levels")).toBeVisible();
		});
	});
});
