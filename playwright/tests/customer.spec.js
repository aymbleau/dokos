import { test, expect } from "../support";

test.describe("Customer", () => {
	test("defaults customer_group and territory on a new form", async ({ desk }) => {
		await desk.new_form("Customer");

		// A blank customer_group is the failure behind the "bare Customer insert" pitfall.
		await expect(desk.get_field("customer_group", "Link")).not.toHaveValue("");
		await expect(desk.get_field("territory", "Link")).not.toHaveValue("");
	});

	test("creates a customer", async ({ desk, erp }) => {
		const name = `ui_test_customer_${Date.now()}`;

		await desk.new_form("Customer");
		await desk.fill_field("customer_name", name);
		await desk.fill_field("customer_type", "Company", "Select");
		await erp.save();

		await erp.expect_route("customer/", { exact: false });
		await expect(desk.get_field("customer_name")).toHaveValue(name);
	});

	test("lists the fixture customer", async ({ page, desk }) => {
		await desk.go_to_list("Customer");
		await expect(page.locator(".list-row-container", { hasText: "ui_test_customer" }).first()).toBeVisible();
	});
});
