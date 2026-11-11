import { test, expect, in_days } from "../support";

test.describe("Bulk transaction processing", () => {
	test("bulk-creates Sales Invoices from the Sales Order list", async ({ page, desk, erp, api }) => {
		// A marker shared by this run's orders only, so the list can be filtered to them.
		const marker = `ui_test_bulk_${Date.now()}`;
		// api reads the CSRF token from a loaded desk page.
		await page.goto("/desk");
		await desk.ready();

		const orders = [];
		for (let i = 0; i < 2; i++) {
			orders.push(
				await erp.insert_submitted_doc("Sales Order", {
					customer: "ui_test_customer",
					delivery_date: in_days(7),
					po_no: marker,
					items: [{ item_code: "ui_test_item", qty: 1, rate: 100 }],
				})
			);
		}

		await page.goto(`/desk/sales-order?po_no=${marker}`);
		await expect(page.locator(".list-row-checkbox")).toHaveCount(2, { timeout: 30000 });
		// One select-all click: per-row clicks race the list re-render.
		await page.locator(".list-header-subject .list-check-all").check({ force: true });
		await expect(page.locator(".list-row-checkbox:checked")).toHaveCount(2);

		await desk.click_action_button("Sales Invoice");
		await desk.click_modal_primary_button("Yes");

		// A background job creates one draft invoice per order.
		for (const name of orders) {
			await expect
				.poll(
					async () =>
						(
							await api.get_list(
								"Sales Invoice",
								["name"],
								[["Sales Invoice Item", "sales_order", "=", name]]
							)
						).data.length,
					{ timeout: 120000, intervals: [1000] }
				)
				.toBeGreaterThanOrEqual(1);
		}
	});
});
