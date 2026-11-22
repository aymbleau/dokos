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

	// @dokos: dokos/dokos#773 -- the down payment invoice is the order scaled down, with its VAT,
	// whether the order prices include VAT or not. The form computes it first, and the server
	// must keep the same figures once the invoice is saved.
	// Order: 1 000 excluding VAT, 1 200 including VAT. Down payment: 30%, or 600 typed in.
	const VAT_TEMPLATES = {
		excluded: { template: "UI Test VAT 20% excluded - UIT", rate: 1000, included: 0 },
		included: { template: "UI Test VAT 20% included - UIT", rate: 1200, included: 1 },
	};
	const DOWN_PAYMENTS = {
		percentage: { field: "down_payment_percentage", value: "30", net: 300, vat: 60, gross: 360 },
		amount: { field: "down_payment_amount", value: "600", net: 500, vat: 100, gross: 600 },
	};

	const expect_down_payment = async (page, mode, expected) => {
		await expect
			.poll(async () => {
				const doc = await page.evaluate(() => window.cur_frm?.doc);
				return (
					!!doc &&
					doc.is_down_payment_invoice === 1 &&
					doc.items?.length === 1 &&
					doc.taxes?.length === 1 &&
					doc.taxes[0].included_in_print_rate === mode.included &&
					// The line is entered like the order lines: VAT included or not
					Math.abs(doc.items[0].rate - (mode.included ? expected.gross : expected.net)) < 0.01 &&
					Math.abs(doc.items[0].net_amount - expected.net) < 0.01 &&
					Math.abs(doc.taxes[0].tax_amount - expected.vat) < 0.01 &&
					Math.abs(doc.net_total - expected.net) < 0.01 &&
					Math.abs(doc.grand_total - expected.gross) < 0.01
				);
			})
			.toBe(true);
	};

	for (const [mode_name, mode] of Object.entries(VAT_TEMPLATES)) {
		for (const [down_payment_name, down_payment] of Object.entries(DOWN_PAYMENTS)) {
			test(`Prices ${mode_name} VAT, down payment by ${down_payment_name}: the invoice carries its VAT`, async ({
				page,
				desk,
				erp,
			}) => {
				await desk.new_form("Sales Order");
				await erp.set_form_value("company", "UI Test Co");
				await erp.set_form_value("customer", "ui_test_customer");
				await erp.add_item_row("ui_test_service_item", 1);
				await erp.set_child_value("items", 1, "rate", mode.rate);
				await erp.set_form_value("delivery_date", in_days(7));
				await erp.set_form_value("taxes_and_charges", mode.template);
				await erp.expect_form_value("taxes.0.included_in_print_rate", mode.included);
				await erp.expect_form_value("grand_total", 1200);
				await erp.save();
				await erp.submit_doc();

				await erp.create_from("Sales Invoice");
				await page.locator(".option-tile", { hasText: "Down Payment Invoice" }).click();
				await desk.fill_field("down_payment_label", "Down payment");
				// The percentage is pre-filled with the company default, and fill_field appends.
				await desk.get_field(down_payment.field).clear();
				const input = await desk.fill_field(down_payment.field, down_payment.value);
				await input.blur();
				if (down_payment_name === "amount") {
					await expect(desk.get_open_dialog().locator('.frappe-control[data-fieldname="down_payment_percentage"]')).not.toBeVisible();
				}
				await desk.get_open_dialog().locator(".btn.btn-primary", { hasText: "Save" }).click();
				await erp.await_form_idle();

				// Computed on the form
				await expect_down_payment(page, mode, down_payment);

				// Kept by the server
				await erp.save();
				await expect.poll(() => erp.form_value("__islocal")).toBeFalsy();
				await expect_down_payment(page, mode, down_payment);
			});
		}
	}
});
