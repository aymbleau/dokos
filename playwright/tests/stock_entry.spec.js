import { test, expect } from "../support";

const bin_filters = [
	["item_code", "=", "ui_test_item"],
	["warehouse", "=", "Stores - UIT"],
];

test.describe("Stock Entry", () => {
	test("receives material and shows it in the Stock Ledger", async ({ page, desk, erp, api }) => {
		await desk.new_form("Stock Entry");
		const before = (await api.get_list("Bin", ["actual_qty"], bin_filters)).data;
		const qty_before = before.length ? before[0].actual_qty : 0;

		await erp.set_form_value("stock_entry_type", "Material Receipt");
		await erp.add_item_row("ui_test_item", 7);
		await erp.set_child_value("items", 1, "t_warehouse", "Stores - UIT");
		await erp.set_child_value("items", 1, "basic_rate", 50);
		await erp.save();
		const stock_entry = await erp.submit_doc();

		const after = (await api.get_list("Bin", ["actual_qty"], bin_filters)).data;
		expect(after[0].actual_qty).toBe(qty_before + 7);

		// The report runs on its default filters, which cover today's movement.
		await page.goto("/desk/query-report/Stock Ledger");
		const table = page.locator(".dt-scrollable");
		await expect(table).toContainText("ui_test_item", { timeout: 60000 });
		await expect(table).toContainText(stock_entry);
	});
});
