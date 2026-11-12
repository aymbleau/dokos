import { expect } from "@playwright/test";

const escape_regex = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/**
 * Helpers for erpnext transaction forms. The generic desk vocabulary (new_form, save,
 * fill_field, click_action_button, ...) is dodock's `desk` fixture.
 */
export class Erp {
	constructor(page, api, desk) {
		this.page = page;
		this.api = api;
		this.desk = desk;
	}

	/**
	 * Wait until the form has finished its round-trips: no freeze overlay and no pending
	 * ajax. Transaction forms fire several server calls per field change (party details,
	 * item details, taxes, pricing rules).
	 */
	async await_form_idle() {
		await expect(this.page.locator("#freeze")).toHaveCount(0);
		await expect(this.page.locator("body")).toHaveAttribute("data-ajax-state", "complete");
	}

	/** The value of `path` on the open form's document, e.g. "items.0.qty". */
	form_value(path) {
		return this.page.evaluate((path) => {
			return path.split(".").reduce((value, key) => value?.[key], window.cur_frm?.doc);
		}, path);
	}

	/** Poll a value of the open document until it matches. */
	async expect_form_value(path, matcher) {
		await expect.poll(() => this.form_value(path)).toEqual(matcher);
	}

	/**
	 * Set a field through the form model rather than the control. Link controls on
	 * transaction forms re-render as the party/item fetches settle, so typing into them
	 * races the re-render. set_value runs the same fetch handlers.
	 */
	async set_form_value(fieldname, value) {
		await this.page.evaluate(([f, v]) => cur_frm.set_value(f, v), [fieldname, value]);
		await this.await_form_idle();
	}

	/** Set item_code and qty on the blank grid row, or on a new one. */
	async add_item_row(item_code, qty = 1, grid_fieldname = "items") {
		await this.page.evaluate(
			async ([item_code, qty, grid_fieldname]) => {
				const frm = cur_frm;
				const rows = frm.doc[grid_fieldname] || [];
				const last = rows[rows.length - 1];
				// Transaction forms open with one blank row; adding another would leave an
				// empty row behind and fail mandatory validation.
				const row = last && !last.item_code ? last : frm.add_child(grid_fieldname);
				frm.refresh_field(grid_fieldname);
				await frappe.model.set_value(row.doctype, row.name, "item_code", item_code);
				await frappe.model.set_value(row.doctype, row.name, "qty", qty);
			},
			[item_code, qty, grid_fieldname]
		);
		await this.await_form_idle();
	}

	/** Set a field on a grid row (1-indexed) through the model. */
	async set_child_value(grid_fieldname, row_idx, fieldname, value) {
		await this.page.evaluate(
			([grid, idx, fieldname, value]) => {
				const row = cur_frm.doc[grid][idx - 1];
				return frappe.model.set_value(row.doctype, row.name, fieldname, value);
			},
			[grid_fieldname, row_idx, fieldname, value]
		);
		await this.await_form_idle();
	}

	/** Save the open form and wait until it has a real name. */
	async save() {
		await this.await_form_idle();
		await this.desk.save();
		await this.await_form_idle();
		await expect.poll(() => this.form_value("__islocal"), { timeout: 30000 }).toBeFalsy();
	}

	/**
	 * Submit the open document through the form API, not the Submit button and its
	 * confirmation dialog: the button-then-dialog sequence can fire a second submit.
	 * The client docstatus is set optimistically, so the server is the source of truth.
	 * Invoices get their final number on submit, so the name is read again on each poll.
	 */
	async submit_doc() {
		await this.await_form_idle();
		const doctype = await this.page.evaluate(() => {
			cur_frm.save("Submit");
			return cur_frm.doctype;
		});
		await expect
			.poll(
				async () => {
					const name = await this.current_doc_name();
					const { data } = await this.api.get_list(doctype, ["docstatus"], [["name", "=", name]]);
					return data[0]?.docstatus;
				},
				{ timeout: 60000, intervals: [1000] }
			)
			.toBe(1);
		await this.await_form_idle();
		await expect.poll(() => this.form_value("docstatus")).toBe(1);
		return await this.current_doc_name();
	}

	/** The name of the open document. */
	current_doc_name() {
		return this.form_value("name");
	}

	/** Open a button group of the form toolbar (erpnext files mappers under "Create"). */
	async open_button_group(group) {
		await this.page
			.locator(".page-container:visible")
			.getByRole("button", { name: group, exact: true })
			.click();
	}

	/** Click an item of the open toolbar menu. */
	async click_menu_item(label) {
		await this.page
			.locator(".es-menu")
			.getByRole("menuitem", { name: label, exact: true })
			.first()
			.click();
	}

	/**
	 * Follow a mapper of a toolbar button group and wait for the new document to load,
	 * so the next save does not save the source document again.
	 */
	async create_from(target_doctype, label = target_doctype, group = "Create") {
		await this.await_form_idle();
		await this.open_button_group(group);
		await this.click_menu_item(label);

		await expect(this.page.locator("body")).toHaveAttribute(
			"data-route",
			new RegExp(`^Form/${escape_regex(target_doctype)}/new-`),
			{ timeout: 30000 }
		);
		await expect.poll(() => this.form_value("doctype")).toBe(target_doctype);
		await this.await_form_idle();
	}

	/**
	 * Answer the @dokos invoice assistant ("Select an invoice type"). It opens on a new
	 * invoice and on one mapped from an order, a delivery or a receipt.
	 */
	async choose_invoice_type(label) {
		const dialog = this.page.locator(".modal:visible", { hasText: "Select an invoice type" });
		await dialog
			.locator("button.option-tile")
			.filter({ has: this.page.getByText(label, { exact: true }) })
			.click();
		await expect(dialog).toHaveCount(0);
		await this.await_form_idle();
	}

	/** Open a new document with preset values, as a "New" button with route options does. */
	async new_doc(doctype, values) {
		await this.page.evaluate(([doctype, values]) => frappe.new_doc(doctype, values), [doctype, values]);
		await expect(this.page.locator("body")).toHaveAttribute(
			"data-route",
			new RegExp(`^Form/${escape_regex(doctype)}/new-`),
			{ timeout: 30000 }
		);
		await this.await_form_idle();
	}

	/**
	 * Assert the desk route, whatever module shell the router writes in front of it
	 * (`/desk/stock/item/...` or `/desk/item/...`).
	 */
	async expect_route(route, { exact = true } = {}) {
		// The form writes its active tab as a hash: /desk/item/ITEM-0001#general_settings
		const end = exact ? "(?:#[\\w-]*)?$" : "";
		const pattern = new RegExp(`/desk/(?:[\\w-]+/)?${escape_regex(route)}${end}`);
		await expect(this.page).toHaveURL(pattern, { timeout: 30000 });
	}

	/** Insert a document over the REST API and submit it. Returns its name. */
	async insert_submitted_doc(doctype, args) {
		const doc = await this.api.insert_doc(doctype, { ...args, docstatus: 1 });
		return doc.name;
	}
}
