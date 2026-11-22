import { test, expect } from "../support";

test.describe("Desk smoke", () => {
	test("boots the desk on a set-up site", async ({ page }) => {
		await page.goto("/desk");
		// An incomplete setup sends every route to the setup wizard.
		await expect(page).not.toHaveURL(/setup-wizard/);
		await expect(page.locator("body")).toHaveAttribute("data-ajax-state", "complete");
	});

	test("runs against the UI test company", async ({ page, desk }) => {
		// Guard rail: an unresolved host falls through to the bench's default site, and
		// every later spec would then write into real data.
		await page.goto("/desk");
		await desk.ready();
		expect(await page.evaluate(() => frappe.boot.sysdefaults.company)).toBe("UI Test Co");
	});

	test("renders an erpnext module", async ({ page }) => {
		await page.goto("/desk/selling");
		await expect(page.locator(".layout-main-section")).toBeVisible();
		await expect(page.locator(".sidebar-item-container").first()).toBeAttached();
	});

	test("navigates from the global search", async ({ page, desk }) => {
		await page.goto("/desk/selling");
		await desk.ready();
		await desk.open_search();
		const search = page.locator("#navbar-search");
		await search.pressSequentially("item");
		const results = page.locator(".awesomplete", { has: search }).getByRole("listbox");
		await expect(results).toBeVisible();
		await results.getByRole("link", { name: "Item List", exact: true }).click();
		await expect(page).toHaveURL(/\/desk\/(?:[\w-]+\/)?item$/);
		await expect(page.locator(".list-row-container").first()).toBeAttached();
	});
});
