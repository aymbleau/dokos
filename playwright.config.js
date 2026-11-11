// `bench run-ui-tests erpnext` runs dodock's Playwright binary with this app as the
// working directory and NODE_PATH pointing at apps/frappe/node_modules, so erpnext needs
// no Playwright dependency of its own.
const { defineConfig } = require("@playwright/test");
const { WORKERS } = require("../frappe/playwright/support/config");

const ci = Boolean(process.env.CI);

module.exports = defineConfig({
	testDir: "./playwright/tests",
	// The specs share the UI test company's stock and documents.
	fullyParallel: false,
	workers: WORKERS,
	forbidOnly: ci,
	retries: ci ? 1 : 0,
	timeout: 180000,
	expect: { timeout: 20000 },
	outputDir: "./playwright/results",
	reporter: ci ? [["list"], ["html", { open: "never", outputFolder: "playwright/report" }]] : [["list"]],
	use: {
		viewport: { width: 1400, height: 960 },
		actionTimeout: 20000,
		navigationTimeout: 30000,
		trace: "on-first-retry",
		screenshot: "only-on-failure",
		video: "retain-on-failure",
	},
});
