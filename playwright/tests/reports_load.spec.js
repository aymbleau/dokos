import { test, expect } from "../support";

// Load the busiest reports and pages and check they render. This catches broken
// imports in erpnext.bundle.js without asserting on figures.
const QUERY_REPORTS = [
	"General Ledger",
	"Accounts Receivable",
	"Trial Balance",
	"Stock Balance",
	"Stock Ledger",
	"Sales Register",
	"Purchase Register",
];

const DESK_PAGES = [
	{ route: "/desk/stock-balance", ready: ".page-form, .form-section" },
	{ route: "/desk/sales-funnel", ready: "#result, .chart-container, svg" },
];

test.describe("Reports and pages load", () => {
	for (const report of QUERY_REPORTS) {
		test(`loads the ${report} report`, async ({ page }) => {
			await page.goto(`/desk/query-report/${encodeURIComponent(report)}`);
			// A rendered table or a filter waiting for input: either means the report loaded.
			await expect(page.locator(".report-wrapper, .page-form").first()).toBeAttached({
				timeout: 60000,
			});
			await expect(page.locator(".layout-main")).not.toContainText("Traceback");
		});
	}

	for (const { route, ready } of DESK_PAGES) {
		test(`loads ${route}`, async ({ page }) => {
			await page.goto(route);
			await expect(page.locator(ready).first()).toBeAttached({ timeout: 60000 });
		});
	}
});
