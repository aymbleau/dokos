import { test, expect } from "../support";

test.describe("Point of Sale", () => {
	test("opens the selling screen and adds an item to the cart", async ({ page, desk, erp, api }) => {
		// api reads the CSRF token from a loaded desk page.
		await page.goto("/desk");
		await desk.ready();

		// Open a POS session for the test user first, so the app skips the "Create POS
		// Opening Entry" dialog, which is not what this spec tests.
		const user = (await api.call("frappe.auth.get_logged_user")).message;
		const open = await api.get_list(
			"POS Opening Entry",
			["name"],
			[
				["user", "=", user],
				["status", "=", "Open"],
				["docstatus", "=", 1],
			]
		);
		if (!open.data.length) {
			// The desk's clock, not the browser's: the POS compares the period start with
			// frappe.datetime.get_today() in the session's time zone.
			const now = await page.evaluate(() => ({
				datetime: frappe.datetime.now_datetime(),
				date: frappe.datetime.get_today(),
			}));
			await erp.insert_submitted_doc("POS Opening Entry", {
				period_start_date: now.datetime,
				posting_date: now.date,
				company: "UI Test Co",
				pos_profile: "ui_test_pos_profile",
				user,
				balance_details: [{ mode_of_payment: "Cash", opening_amount: 0 }],
			});
		}

		await page.goto("/desk/point-of-sale");
		await expect(page.locator(".point-of-sale-app")).toBeVisible({ timeout: 60000 });
		const items = page.locator(".items-selector .items-container .item-wrapper");
		await expect(items.first()).toBeVisible({ timeout: 60000 });

		await page.locator(".items-selector .search-field input").pressSequentially("ui_test_item");
		await items.filter({ hasText: "UI Test Item" }).first().click();

		const cart = page.locator(".customer-cart-container");
		await expect(cart.locator(".cart-container")).toContainText("UI Test Item");
		await expect(cart).toContainText("Grand Total");
	});
});
