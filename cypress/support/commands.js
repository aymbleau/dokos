// erpnext-specific Cypress commands. The generic desk vocabulary (cy.login, go_to_list,
// new_form, fill_field, click_action_button, ...) comes from
// apps/frappe/cypress/support/commands.js, imported by ./e2e.js — only add helpers here
// that are about erpnext's transaction forms.

/**
 * Wait until the form has finished its round-trips: no freeze overlay and no pending
 * ajax. erpnext transaction forms fire several server calls per field change (party
 * details, item details, taxes, pricing rules) and typing into a control mid-flight
 * loses the keystroke.
 */
Cypress.Commands.add("await_form_idle", () => {
	cy.get("#freeze").should("not.exist");
	cy.get("body").should("have.attr", "data-ajax-state", "complete");
});

/**
 * Set a field through the form model rather than the control.
 *
 * Link controls on erpnext transaction forms re-render as the party/item fetches
 * settle, so typing into them races the re-render: the first keystroke gets dropped and
 * the awesomplete dropdown never populates. set_value commits cleanly and triggers the
 * exact same fetch handlers.
 */
Cypress.Commands.add("set_form_value", (fieldname, value) => {
	return cy
		.window()
		.its("cur_frm")
		.then((frm) => frm.set_value(fieldname, value))
		.then(() => cy.await_form_idle());
});

/**
 * Append a row to an items grid and set item_code + qty through the model, so the
 * item-details fetch and the rate/amount calculations run exactly as they do for a user.
 */
Cypress.Commands.add("add_item_row", (item_code, qty = 1, grid_fieldname = "items") => {
	return cy
		.window()
		.then((win) => {
			const frm = win.cur_frm;
			const rows = frm.doc[grid_fieldname] || [];
			const last = rows[rows.length - 1];
			// Transaction forms open with one blank grid row already in place; adding
			// another would leave an empty row behind and fail mandatory validation.
			const row = last && !last.item_code ? last : frm.add_child(grid_fieldname);
			frm.refresh_field(grid_fieldname);
			return win.frappe.model
				.set_value(row.doctype, row.name, "item_code", item_code)
				.then(() => win.frappe.model.set_value(row.doctype, row.name, "qty", qty));
		})
		.then(() => cy.await_form_idle());
});

/** Set a field on a grid row (1-indexed) through the model. */
Cypress.Commands.add("set_child_value", (grid_fieldname, row_idx, fieldname, value) => {
	return cy
		.window()
		.then((win) => {
			const row = win.cur_frm.doc[grid_fieldname][row_idx - 1];
			return win.frappe.model.set_value(row.doctype, row.name, fieldname, value);
		})
		.then(() => cy.await_form_idle());
});

/**
 * Submit the open document.
 *
 * Uses frm.save("Submit") rather than clicking the Submit button + confirming the
 * "Permanently Submit?" dialog: the button-then-dialog dance races on these forms (the
 * button's own savesubmit can fire before the modal click), producing a double
 * save.submit — the second one hits an already-submitted row and trips the
 * update-after-submit guard on the client-blanked in_words field. The form API does a
 * single, deterministic submit.
 */
Cypress.Commands.add("submit_doc", () => {
	cy.await_form_idle();

	// Fire the submit but do NOT await its promise, and do NOT trust the client doc:
	//  - the save promise can hang when a background refresh (e.g. get_document_timeline)
	//    throws after the server already committed the submit;
	//  - frm.doc.docstatus is set optimistically, so it lies in both directions.
	// The server is the only source of truth. Wait for the doc to be persisted (its
	// __islocal flag clears and it gets a real name), then poll the server for docstatus.
	cy.window().then((win) => win.cur_frm.save("Submit"));
	cy.await_form_idle();

	cy.window()
		.its("cur_frm")
		.then((frm) => {
			const doctype = frm.doctype;

			const poll = (attempt = 0) => {
				if (frm.doc.__islocal) {
					if (attempt >= 60) {
						throw new Error(`${doctype} was not saved after submit`);
					}
					cy.wait(1000);
					poll(attempt + 1);
					return;
				}
				cy.get_doc(doctype, frm.doc.name).then((res) => {
					if (res.data.docstatus === 1) return;
					if (attempt >= 60) {
						throw new Error(
							`${doctype} ${frm.doc.name} not submitted after 60s (docstatus=${res.data.docstatus})`
						);
					}
					cy.wait(1000);
					poll(attempt + 1);
				});
			};

			poll();
		});
});

/**
 * Follow a grouped custom-button mapper (erpnext files them under "Create") and wait
 * for the mapped target form to actually load.
 *
 * The custom buttons render a beat after the submitted form settles, so wait for the
 * group button, then assert we landed on a NEW document of `target_doctype` before the
 * caller starts saving — otherwise a slow mapper navigation races the next cy.save()
 * and it re-saves the source instead.
 */
Cypress.Commands.add("create_from", (target_doctype, label, group = "Create") => {
	label = label || target_doctype;
	cy.findByRole("button", { name: group, timeout: 20000 }).click();
	cy.get(`[data-label="${encodeURIComponent(label)}"]:visible`, { timeout: 20000 })
		.first()
		.click();

	const slug = target_doctype.toLowerCase().replace(/ /g, "-");
	cy.location("pathname", { timeout: 30000 }).should("contain", `/desk/${slug}/new-${slug}-`);
	cy.window().its("cur_frm.doc.doctype").should("eq", target_doctype);
	cy.await_form_idle();
});

/**
 * Search from the desk's global search and open the suggestion that routes to `route`.
 *
 * Not frappe's cy.awesomebar: in Dodock the awesomebar lives in a modal, so
 * `#navbar-search` doesn't exist until the sidebar's search button opens it —
 * Ctrl+K is only a shortcut for clicking that same button.
 *
 * The suggestion is clicked rather than accepted with {enter}: the dropdown is sorted by
 * score and the catch-all "Search for ..." entry outranks every real result here, so
 * Awesomplete's autoFirst has it selected and Enter opens the global-search dialog
 * instead of navigating.
 *
 * It is matched on its own href rather than on its label, which is neither clean text
 * (each label is prefixed with an inline <svg> whose whitespace lands in the element's
 * text) nor unambiguous ("Website Item List" contains "Item List").
 */
Cypress.Commands.add("desk_search", (text, route) => {
	cy.get("body").type("{esc}");
	// force: the search button renders with its own class attribute (it does not keep
	// .sidebar-item-container) and can sit in a collapsed sidebar; the click handler is
	// bound to the element itself, so visibility is irrelevant here.
	cy.get("#navbar-modal-search").click({ force: true });
	cy.get("#navbar-search").should("be.visible").type(text);
	cy.get(".awesomplete").findByRole("listbox").should("be.visible");
	cy.get(`.awesomplete li a[href="${route}"]`).first().click();
});

/**
 * Insert a document over the REST API and submit it, returning its name. Used to set up
 * submitted source documents for specs that exercise list-view / bulk actions rather
 * than the transaction form itself.
 */
Cypress.Commands.add("insert_submitted_doc", (doctype, args) => {
	// cy.insert_doc resolves to res.body.data — the inserted document itself. Setting
	// docstatus:1 in the payload makes the REST insert submit it in one call.
	return cy.insert_doc(doctype, { ...args, doctype, docstatus: 1 }).then((doc) => doc.name);
});

/** The name of the currently open document. */
Cypress.Commands.add("current_doc_name", () => {
	return cy
		.window()
		.its("cur_frm")
		.then((frm) => frm.doc.name);
});
