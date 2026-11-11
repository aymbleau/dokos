// dodock's fixtures (login as the test user, `api`, `desk`, `admin`) plus `erp`, the
// helpers for erpnext transaction forms. Apps sit side by side in a bench, so dodock's
// support layer is imported straight from apps/frappe.
import { test as base, expect } from "../../../frappe/playwright/support";
import { Erp } from "./erp";

export const test = base.extend({
	erp: async ({ page, api, desk }, use) => {
		await use(new Erp(page, api, desk));
	},
});

export { expect };

export function in_days(days) {
	const d = new Date();
	d.setDate(d.getDate() + days);
	return d.toISOString().slice(0, 10);
}
