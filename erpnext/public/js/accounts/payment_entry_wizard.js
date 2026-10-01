// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

// ─────────────────────────────────────────────────────────────────────────────
// @dokos — Payment Entry simplified guided wizard
//
// A dokos-specific overlay, loaded through `doctype_js` in hooks.py so it stays out of the
// upstream-tracked payment_entry.js. It renders a simplified, multi-step entry form into the
// `pe_ux_html` field — the HTML field of the front "Overview" tab declared in payment_entry.json.
// It is a PARALLEL UI: the native fields stay untouched in the Details/Taxes/More Information/
// Subscription tabs, and the wizard's own controls bind to the same doc fields, so every native
// cascade and server call keeps working. Handlers register via additional `frappe.ui.form.on(...)`
// calls, which Frappe MERGES with the ones in payment_entry.js (doctype_js is appended after the
// doctype's own script).
//
// What it adds:
//   1. Step nav        — Payment → Party & accounts → Invoices & amount (Internal Transfer
//                        collapses to Payment → Accounts & amount); Back / Next / Save / Submit
//   2. Real controls   — one frappe.ui.FieldGroup per step, built from the native docfields so
//                        filters, dependencies and permissions stay identical to the standard form
//   3. Balance Bar     — a live reconciliation meter, pinned above every step (signature)
//   4. Voucher picker  — pick the invoices/orders to settle FIRST; the amount is derived from the
//                        selection and stays adjustable, both in the same step
//   5. References grid — the real `references` grid, so allocation edits fire the native cascade
//
// Presentation goes through `erpnext.dokos.pe_ui` (payment_entry_wizard_ui.js), never through
// `frappe.ui.*` directly — see that file for why. Everything else resolves to the `--dk-*`
// Espresso aliases (scss/dokos/_espresso.scss), so it matches frappe-ui and respects dark mode.
// ─────────────────────────────────────────────────────────────────────────────

frappe.provide("erpnext.dokos");

// @dokos: a FieldGroup that keeps the docfields WE built.
//
// The stock `Layout.attach_doc_and_docfields` (frappe form/layout.js) replaces every control's
// `df` with `frappe.meta`'s shared per-docname docfield. In an overlay that is actively harmful:
// it drops our per-step labels, and it makes our controls ALIAS the native form's df objects, so
// anything we set would leak onto the Details tab. We keep our own df and pull back only the
// handful of properties the native form legitimately mutates at runtime.
erpnext.dokos.PEFieldGroup = class PEFieldGroup extends frappe.ui.FieldGroup {
	// Properties the Payment Entry form rewrites on the shared docfield while the user works:
	// `options` carries the currency fieldname (set_dynamic_labels), `hidden` is driven by
	// hide_unhide_fields, `read_only`/`description` by the exchange-rate handlers.
	static get SYNCED_DF_PROPS() {
		return [
			"options",
			"precision",
			"hidden",
			"read_only",
			"reqd",
			"description",
			"fetch_from",
			"link_filters",
		];
	}

	attach_doc_and_docfields(refresh) {
		for (const fieldobj of this.fields_list) {
			if (this.doc) {
				// set_model_value reads doctype/docname off the control, so this part is required
				fieldobj.doc = this.doc;
				fieldobj.doctype = this.doc.doctype;
				fieldobj.docname = this.doc.name;

				const base_df = frappe.meta.get_docfield(
					this.doc.doctype,
					fieldobj.df.fieldname,
					this.doc.name
				);
				if (base_df) {
					for (const prop of erpnext.dokos.PEFieldGroup.SYNCED_DF_PROPS) {
						fieldobj.df[prop] = base_df[prop];
					}
				}
			}
			refresh && fieldobj.df && fieldobj.refresh && fieldobj.refresh();
		}
	}
};

// @dokos: the wizard itself. One instance is cached on `frm._pe_ux`; field and child events drive
// a debounced `sync()` that refreshes values in place (skipping whatever the user is inside) so
// typing is never interrupted. A full `render()` only happens on first paint, on a payment_type
// change and on a step change — never from typing, so rebuilding controls can't steal focus.
erpnext.dokos.PaymentEntryWizard = class PaymentEntryWizard {
	static get EPS() {
		return 0.005;
	}

	// Docfield properties copied onto the wizard's own dfs. Three deliberate omissions:
	//   default                 — FieldGroup.make() writes every field's default into the doc
	//                             (frappe ui/field_group.js). posting_date carries "Today", so
	//                             copying it would silently re-date a loaded draft on every render.
	//   mandatory_depends_on /
	//   read_only_depends_on    — Layout.set_dependant_property resolves these through
	//                             frm.set_df_property, mutating the SHARED docfield and refreshing
	//                             the NATIVE control. An overlay must not do that.
	static get COPIED_DF_PROPS() {
		return [
			"fieldtype",
			"fieldname",
			"options",
			"precision",
			"depends_on",
			"reqd",
			"read_only",
			"description",
			"fetch_from",
			"fetch_if_empty",
			"link_filters",
			"ignore_user_permissions",
			"only_select",
			"translatable",
		];
	}

	// The six columns the references grid shows, and how wide.
	static get REF_COLUMNS() {
		return [
			{ fieldname: "reference_doctype", columns: 2 },
			{ fieldname: "reference_name", columns: 3 },
			{ fieldname: "due_date", columns: 2 },
			{ fieldname: "total_amount", columns: 2 },
			{ fieldname: "outstanding_amount", columns: 2 },
			{ fieldname: "allocated_amount", columns: 3 },
		];
	}

	constructor(frm) {
		this.frm = frm;
		this.current_step = 0;
		this._scheduled = null;
		this._last_type = null;
		this._refs_count = -1;
		this._busy = false;
		this.field_group = null;
		this.refs_table = null;
		this.refs_grid = null;
	}

	// Steps are dynamic: Internal Transfer has no party and no invoices, so its accounts and
	// amount collapse into a single second step.
	get steps() {
		if (this.is_internal()) {
			return [
				{ key: "payment", label: () => __("Payment") },
				{ key: "transfer", label: () => __("Accounts & amount") },
			];
		}
		return [
			{ key: "payment", label: () => __("Payment") },
			{ key: "party", label: () => __("Party & accounts") },
			{ key: "amount", label: () => __("Invoices & amount") },
		];
	}

	step_index(key) {
		return this.steps.findIndex((s) => s.key === key);
	}

	is_internal() {
		return this.frm.doc.payment_type === "Internal Transfer";
	}

	// The wizard is a full editing UI only on a draft. Once the Payment Entry is submitted or
	// cancelled the FieldGroup and the grid go read-only on their own (frappe.perm gives
	// display_status "Read" past docstatus 0); only the selectors and buttons need telling.
	is_readonly() {
		return this.frm.doc.docstatus !== 0;
	}

	is_multi_currency() {
		const { doc } = this.frm;
		return Boolean(
			doc.paid_from_account_currency &&
				doc.paid_to_account_currency &&
				doc.paid_from_account_currency !== doc.paid_to_account_currency
		);
	}

	// ── lifecycle ────────────────────────────────────────────────────────────────
	refresh() {
		this.schedule_render();
	}

	schedule_render() {
		if (this._scheduled) clearTimeout(this._scheduled);
		this._scheduled = setTimeout(() => {
			this._scheduled = null;
			if (this.frm && this.frm.doc) this.update();
		}, 120);
	}

	// Decide between a full redraw (structural change / first paint) and a light sync.
	update() {
		// A picker sync is mid-flight: a full render would tear down the grid it is about to
		// refresh. apply_picker() redraws once it is done.
		if (this._busy) return;
		const $host = this.host();
		if (!$host) return; // HTML field not mounted (e.g. non-classic renderer)
		if (!this.$shell || !this.$shell.parent().length || this.frm.doc.payment_type !== this._last_type) {
			this.render();
		} else {
			this.sync();
		}
	}

	host() {
		const field = this.frm.get_field("pe_ux_html");
		if (!field || !field.$wrapper) return null;
		return field.$wrapper;
	}

	render() {
		try {
			const $host = this.host();
			if (!$host) return;
			this._last_type = this.frm.doc.payment_type;
			this.clamp_step();
			this.teardown();
			$host.empty();
			this.$shell = $('<div class="pe-wiz"></div>').appendTo($host);
			this.$balance = $('<div class="pe-wiz-balance"></div>').appendTo(this.$shell);
			this.render_nav();
			this.$content = $('<div class="pe-wiz-content"></div>').appendTo(this.$shell);
			this.render_step();
			this.render_footer();
			this.refresh_balance();
		} catch (e) {
			console.error("[payment_entry_wizard] render failed", e); // eslint-disable-line no-console
		}
	}

	// Light update: refresh control values (skipping whatever is focused) + the live widgets.
	sync() {
		try {
			this.sync_fields();
			this.sync_selectors();
			this.refresh_balance();
			if (this.steps[this.current_step].key === "amount") this.refresh_refs_if_changed();
			this.update_nav_state();
		} catch (e) {
			console.error("[payment_entry_wizard] sync failed", e); // eslint-disable-line no-console
		}
	}

	// Everything built by render() that owns resources outside its own DOM subtree.
	teardown() {
		this.destroy_refs_grid();
		this.field_group = null;
		this.$type_tabs = null;
		this.$party_type_tabs = null;
		this.$refs = null;
		this._refs_count = -1;
	}

	clamp_step() {
		const n = this.steps.length;
		this.current_step = Math.max(0, Math.min(n - 1, this.current_step));
	}

	go_to_step(idx) {
		const n = this.steps.length;
		this.current_step = Math.max(0, Math.min(n - 1, idx));
		this.render();
	}

	// ── chrome ───────────────────────────────────────────────────────────────────
	render_nav() {
		const steps = this.steps;
		this.$nav = erpnext.dokos.pe_ui.tab_buttons({
			label: __("Payment steps"),
			type: "underline",
			options: steps.map((step, idx) => ({
				label: step.label(),
				value: step.key,
				icon_left: idx < this.current_step ? "check" : undefined,
			})),
			value: steps[this.current_step].key,
			on_change: (key) => this.go_to_step(this.step_index(key)),
		});
		$('<nav class="pe-wiz-nav"></nav>').append(this.$nav).appendTo(this.$shell);
	}

	update_nav_state() {
		this.set_tab_value(this.$nav, this.steps[this.current_step].key);
	}

	// Push a value into a tab_buttons group without re-firing on_change (which would write the
	// value we just read straight back into the doc).
	set_tab_value($el, value) {
		if (!$el) return;
		const tabs = $el.data("es-tab-buttons");
		if (!tabs || !tabs.options) return;
		if (!tabs.options.some((option) => option.value === value)) return;
		tabs.set_value(value, { silent: true });
	}

	render_footer() {
		const ui = erpnext.dokos.pe_ui;
		const $footer = $('<div class="pe-wiz-footer"></div>');
		const last = this.current_step === this.steps.length - 1;

		if (this.current_step > 0) {
			$footer.append(
				ui.button({
					label: __("Back"),
					icon_left: "chevron-left",
					onclick: () => this.go_to_step(this.current_step - 1),
				})
			);
		}

		$footer.append('<div class="pe-wiz-spacer"></div>');

		if (!last) {
			$footer.append(
				ui.button({
					label: __("Next"),
					variant: "solid",
					icon_right: "chevron-right",
					onclick: () => this.go_to_step(this.current_step + 1),
				})
			);
		} else if (this.frm.doc.docstatus === 0) {
			// returning the promise gives both buttons their busy state for free
			$footer.append(
				ui.button({ label: __("Save draft"), onclick: () => this.frm.save() }),
				ui.button({
					label: __("Submit payment"),
					variant: "solid",
					onclick: () => this.frm.savesubmit(),
				})
			);
		}
		this.$shell.append($footer);
	}

	// ── step content ─────────────────────────────────────────────────────────────
	render_step() {
		this.$content.empty();
		const key = this.steps[this.current_step].key;
		({
			payment: () => this.step_payment(),
			party: () => this.step_party(),
			amount: () => this.step_amount(),
			transfer: () => this.step_transfer(),
		}[key]());
	}

	step_payment() {
		this.header(__("How are you paying?"), __("Pick the kind of payment, then the basics."));
		this.render_type_selector();
		this.build_field_group(this.payment_fields());
	}

	step_party() {
		const receive = this.frm.doc.payment_type === "Receive";
		this.header(
			receive ? __("Who are you receiving from?") : __("Who are you paying?"),
			__("Choose the party type, then the party — the accounts fill themselves in.")
		);
		this.render_party_type_selector();
		this.build_field_group(this.party_fields());
		if (this.frm.doc.party_name) {
			$('<div class="pe-hint"></div>')
				.append(
					erpnext.dokos.pe_ui.badge({
						label: this.frm.doc.party_name,
						theme: "blue",
						icon: "users",
					})
				)
				.appendTo(this.$content);
		}
	}

	// The step this rework exists for: the documents to settle come FIRST, the amount is derived
	// from them, and both live here so adjusting one against the other never means changing step.
	step_amount() {
		this.header(
			__("Which documents, and how much?"),
			__("Pick what this payment settles — the amount follows your selection, and stays adjustable.")
		);
		this.render_references();
		this.build_field_group(this.amount_fields());
	}

	step_transfer() {
		this.header(
			__("From which account, to which, and how much?"),
			__("Both accounts belong to the company.")
		);
		this.build_field_group(this.transfer_fields());
	}

	// ── field sets ───────────────────────────────────────────────────────────────
	// Section fieldnames are namespaced: Section persists its collapsed state under
	// `collapsed:<parent|*>.<fieldname>`, and our sections have no parent.
	section(fieldname, label, extra) {
		return Object.assign({ fieldtype: "Section Break", fieldname, label }, extra || {});
	}

	payment_fields() {
		return [
			this.section("pe_wiz_sec_basics"),
			// `company` is hidden on single-company sites (frm.toggle_display in the native form,
			// mirrored onto our df through SYNCED_DF_PROPS). Frappe collapses an empty *section*
			// but not an empty *column*, so pairing it unconditionally would leave a blank half
			// beside the date on most sites — only split the row when it will actually render.
			...this.paired(
				this.native_field("company"),
				this.native_field("posting_date", { label: __("Date") })
			),
			this.section("pe_wiz_sec_mop"),
			this.native_field("mode_of_payment"),
		].filter(Boolean);
	}

	// Lay two fields out side by side, dropping the column break when either one is missing or
	// hidden so the survivor takes the full width instead of sitting next to a blank column.
	paired(left, right) {
		const shown = [left, right].filter((df) => df && !this.is_hidden(df.fieldname));
		if (shown.length < 2) return shown;
		return [left, { fieldtype: "Column Break" }, right];
	}

	is_hidden(fieldname) {
		const native = this.frm.fields_dict[fieldname];
		return Boolean(native && native.df && native.df.hidden);
	}

	party_fields() {
		const fields = [this.section("pe_wiz_sec_party")];
		// Only when the party-type selector could not be built (no party_account_types in boot).
		if (!this.party_types().length) fields.push(this.native_field("party_type"));
		fields.push(this.native_field("party", { label: __("Party") }));
		fields.push(
			this.section("pe_wiz_sec_accounts", __("Accounts")),
			...this.paired(
				this.native_field("paid_from", { label: __("Paid from") }),
				this.native_field("paid_to", { label: __("Paid to") })
			)
		);
		return fields.filter(Boolean);
	}

	amount_fields() {
		return [
			this.section("pe_wiz_sec_amount", __("Amount")),
			this.native_field("paid_amount", { label: this.amount_label() }),
			...this.exchange_fields(),
			this.section("pe_wiz_sec_bankref", __("Bank reference"), { collapsible: 1 }),
			...this.bank_reference_fields(),
		].filter(Boolean);
	}

	transfer_fields() {
		return [
			this.section("pe_wiz_sec_transfer_accounts", __("Accounts")),
			...this.paired(
				this.native_field("paid_from", { label: __("Paid from") }),
				this.native_field("paid_to", { label: __("Paid to") })
			),
			this.section("pe_wiz_sec_transfer_amount", __("Amount")),
			this.native_field("paid_amount", { label: this.amount_label() }),
			...this.exchange_fields(),
			this.section("pe_wiz_sec_transfer_ref", __("Bank reference"), { collapsible: 1 }),
			...this.bank_reference_fields(),
		].filter(Boolean);
	}

	bank_reference_fields() {
		return this.paired(
			this.native_field("reference_no", { label: __("Reference number") }),
			this.native_field("reference_date", { label: __("Reference date") })
		);
	}

	// Multi-currency: surface the received amount + rate so nothing looks "lost".
	exchange_fields() {
		if (!this.is_multi_currency()) return [];
		return [
			{ fieldtype: "Column Break" },
			this.native_field("target_exchange_rate", { label: __("Exchange rate") }),
			this.native_field("received_amount", { label: __("Received amount") }),
		].filter(Boolean);
	}

	// We keep our own labels, so frm.set_currency_labels() (which suffixes the NATIVE df label)
	// never reaches us — build the suffix here. Formatting still tracks the currency on its own,
	// because `options` is one of the synced properties.
	amount_label() {
		const currency = this.frm.doc.paid_from_account_currency;
		return currency ? `${__("Amount")} (${currency})` : __("Amount");
	}

	// ── selectors ────────────────────────────────────────────────────────────────
	render_type_selector() {
		const ro = this.is_readonly();
		this.$type_tabs = erpnext.dokos.pe_ui.tab_buttons({
			label: __("Payment type"),
			options: [
				{ label: __("Receive"), value: "Receive", icon_left: "arrow-down-left" },
				{ label: __("Pay"), value: "Pay", icon_left: "arrow-up-right" },
				{
					label: __("Internal transfer"),
					value: "Internal Transfer",
					icon_left: "arrow-left-right",
				},
			].map((option) => Object.assign(option, { disabled: ro })),
			value: this.frm.doc.payment_type,
			on_change: (value) => this.frm.set_value("payment_type", value),
		});
		$('<div class="pe-selector"></div>').append(this.$type_tabs).appendTo(this.$content);
	}

	// All party types the company supports (the same source the native party_type query uses),
	// not just Customer/Supplier.
	party_types() {
		return Object.keys(frappe.boot.party_account_types || {});
	}

	render_party_type_selector() {
		const types = this.party_types();
		if (!types.length) return; // party_fields() falls back to a plain party_type control
		const ro = this.is_readonly();
		this.$party_type_tabs = erpnext.dokos.pe_ui.tab_buttons({
			label: __("Party type"),
			options: types.map((party_type) => ({ label: __(party_type), value: party_type, disabled: ro })),
			value: this.frm.doc.party_type,
			on_change: (value) => this.frm.set_value("party_type", value),
		});
		$('<div class="pe-selector"></div>').append(this.$party_type_tabs).appendTo(this.$content);
	}

	sync_selectors() {
		this.set_tab_value(this.$type_tabs, this.frm.doc.payment_type);
		this.set_tab_value(this.$party_type_tabs, this.frm.doc.party_type);
	}

	// ── fields ───────────────────────────────────────────────────────────────────
	// Build a df from the native one so filters, options and permissions stay identical to the
	// standard form. `get_query` is NOT put on the df — it goes onto the control in
	// build_field_group(), because ControlLink prefers its own `get_query` over `df.get_query`.
	native_field(fieldname, overrides) {
		const native = this.frm.fields_dict[fieldname];
		if (!native) return null; // field removed upstream — skip rather than crash the wizard
		const ndf = native.df;
		const df = {};
		for (const prop of PaymentEntryWizard.COPIED_DF_PROPS) {
			if (ndf[prop] !== undefined) df[prop] = ndf[prop];
		}
		df.label = __(ndf.label || frappe.unscrub(fieldname));
		// Dynamic Link resolves its target doctype through this hook, as the native form does.
		if (ndf.fieldtype === "Dynamic Link") df.get_options = (ctrl) => ctrl.doc[ndf.options];
		return Object.assign(df, overrides || {});
	}

	build_field_group(fields) {
		const $mount = $('<div class="pe-wiz-fields"></div>').appendTo(this.$content);
		const fg = new erpnext.dokos.PEFieldGroup({
			fields,
			body: $mount.get(0),
			// frm is mandatory: without it set_model_value degrades to a bare doc write with no
			// triggers, and the whole native cascade (allocation, currency, party balance) dies.
			frm: this.frm,
			doctype: this.frm.doctype,
			docname: this.frm.doc.name,
			doc: this.frm.doc,
			no_submit_on_enter: true,
		});
		fg.make();

		// Re-register each native get_query. Must happen after make(), which is what creates the
		// controls set_query writes onto. The `party` query is re-assigned by the native
		// party_type handler, so re-reading it here (on every render) keeps it current.
		for (const df of fields) {
			if (!df || !df.fieldname) continue;
			const native = this.frm.fields_dict[df.fieldname];
			if (native && native.get_query) fg.set_query(df.fieldname, native.get_query);
		}

		this.field_group = fg;
		return fg;
	}

	// Never Layout.refresh(): it re-attaches docfields and select()s a focused numeric input,
	// which is exactly the "typing in Amount gets wiped" regression. Per-control refresh instead,
	// skipping anything the user is inside. `refresh()` re-reads the model value and calls
	// set_input(), which is display-only — it can never write back, so there is no loop.
	sync_fields() {
		const fg = this.field_group;
		if (!fg || !fg.fields_list) return;
		const active = document.activeElement;
		for (const field of fg.fields_list) {
			if (!field.df || !field.df.fieldname) continue;
			if (active && field.$wrapper && field.$wrapper.get(0).contains(active)) continue;
			field.refresh && field.refresh();
		}
		fg.refresh_dependency();
		fg.refresh_sections && fg.refresh_sections();
	}

	// ── references ───────────────────────────────────────────────────────────────
	render_references() {
		if (!["Receive", "Pay"].includes(this.frm.doc.payment_type) || !this.frm.doc.party) {
			this.$content.append(
				erpnext.dokos.pe_ui.alert({
					title: __("Choose a party first to pick the documents to settle."),
					theme: "blue",
				})
			);
			return;
		}
		this.$refs = $('<div class="pe-refs"></div>').appendTo(this.$content);
		this.refresh_refs();
	}

	// Rebuilt only when the row count changes, so editing an allocation mid-typing is never
	// interrupted; otherwise the grid refreshes in place (the balance bar updates either way).
	refresh_refs_if_changed() {
		const count = (this.frm.doc.references || []).length;
		if (count !== this._refs_count) this.refresh_refs();
		else this.refresh_refs_grid();
	}

	refresh_refs() {
		if (!this.$refs) return;
		this.destroy_refs_grid();
		this.$refs.empty();

		const rows = this.frm.doc.references || [];
		this._refs_count = rows.length;

		if (!rows.length) {
			this.$refs.append(
				this.is_readonly()
					? erpnext.dokos.pe_ui.alert({
							title: __("No documents were allocated to this payment."),
							theme: "blue",
					  })
					: erpnext.dokos.pe_ui.empty_state({
							icon: "file-text",
							title: __("No documents selected yet"),
							description: __(
								"Pick the invoices or orders this payment settles — the amount is filled in from your selection."
							),
							actions: [
								{
									label: __("Select invoices"),
									variant: "solid",
									icon: "plus",
									onclick: () => this.open_voucher_picker(),
								},
							],
					  })
			);
			return;
		}

		this.render_refs_strip();
		this.build_refs_grid($('<div class="pe-refs-grid"></div>').appendTo(this.$refs));
	}

	render_refs_strip() {
		const rows = this.frm.doc.references || [];
		const outstanding = rows.reduce((sum, row) => sum + flt(row.outstanding_amount), 0);
		const allocated = rows.reduce((sum, row) => sum + flt(row.allocated_amount), 0);

		const $strip = $(`
			<div class="pe-ref-strip">
				<div class="pe-ref-summary">
					<span>${__("{0} selected", [rows.length])}</span>
					<span class="pe-ref-dot">·</span>
					<span>${__("Outstanding")} <b>${this.fmt(outstanding)}</b></span>
					<span class="pe-ref-dot">·</span>
					<span>${__("Allocated")} <b>${this.fmt(allocated)}</b></span>
				</div>
			</div>
		`);

		if (!this.is_readonly()) {
			$('<div class="pe-ref-actions"></div>')
				.append(
					erpnext.dokos.pe_ui.button({
						label: __("Select invoices"),
						icon_left: "plus",
						onclick: () => this.open_voucher_picker(),
					})
				)
				.appendTo($strip);
		}
		this.$refs.append($strip);
	}

	// The REAL `references` field, with frm — not a standalone grid over frm.doc.references.
	// Without frm, inline edits and row deletion skip frappe.model entirely: no
	// `allocated_amount` / `references_remove` triggers, so set_total_allocated_amount never runs
	// and the balance bar goes stale. Read-only-on-submit also comes free from frappe.perm.
	build_refs_grid($mount) {
		const frm = this.frm;
		this.refs_table = frappe.ui.form.make_control({
			parent: $mount.get(0),
			df: {
				fieldtype: "Table",
				fieldname: "references",
				options: "Payment Entry Reference",
				label: "",
			},
			frm,
			doctype: frm.doctype,
			docname: frm.doc.name,
			doc: frm.doc,
			render_input: true,
		});
		const grid = (this.refs_grid = this.refs_table.grid);

		// Grid.setup_fields() swaps grid.df for the shared per-docname docfield, so anything set
		// on our df is gone after the first refresh. These are grid-object properties and survive.
		grid.cannot_add_rows = 1;
		grid.editable_fields = PaymentEntryWizard.REF_COLUMNS;
		// A user's saved GridView columns for Payment Entry Reference would beat editable_fields.
		// Those belong to the Details-tab grid; the wizard's column set is part of its UX contract.
		grid.setup_user_defined_columns = () => {
			grid.user_defined_columns = [];
		};
		// Sortable groups by df.fieldname, which is "references" for BOTH grids after
		// setup_fields() — without this, rows could be dragged from here into the Details tab.
		// Row order carries no meaning anyway.
		grid.is_sortable = () => false;
		// Child get_query lives in grid.fieldinfo, not on the docfields, and a second grid starts
		// with an empty one — reference_doctype/reference_name/payment_term would otherwise search
		// unfiltered. Sharing the object also propagates any later frm.set_query.
		Object.assign(grid.fieldinfo, frm.fields_dict.references.grid.fieldinfo);

		grid.refresh();
		return grid;
	}

	// ControlTable registers itself on frm.grids, and frm.refresh() refreshes every entry — a
	// detached grid would keep being refreshed forever. Unregister whenever we drop ours.
	destroy_refs_grid() {
		if (!this.refs_table) return;
		const idx = this.frm.grids.indexOf(this.refs_table);
		if (idx > -1) this.frm.grids.splice(idx, 1);
		frappe.ui.form.close_grid_form();
		this.refs_table = null;
		this.refs_grid = null;
	}

	refresh_refs_grid() {
		if (this.refs_grid) this.refs_grid.refresh();
	}

	// ── voucher picker ───────────────────────────────────────────────────────────
	// Identity is (type, name, payment term): an invoice can be split per payment term server
	// side, and allocate_amount_to_references keys on the same triple.
	static ref_key(doctype, name, payment_term) {
		return `${doctype}::${name}::${payment_term || ""}`;
	}

	open_voucher_picker() {
		const frm = this.frm;
		frm.events.check_mandatory_to_fetch(frm);
		if (!frm.doc.party) return;

		const rows = [];
		const filter_fields = this.picker_filter_fields();
		const dialog = new frappe.ui.Dialog({
			title: __("Select the documents to settle"),
			size: "extra-large",
			fields: [
				{ fieldtype: "HTML", fieldname: "mode_toggle" },
				this.section("pe_pick_filters", __("Filters"), { collapsible: 1 }),
				...filter_fields,
				this.section("pe_pick_list"),
				{
					fieldtype: "Table",
					fieldname: "vouchers",
					label: "",
					cannot_add_rows: 1,
					in_place_edit: true,
					data: rows,
					get_data: () => rows,
					fields: this.picker_columns(),
				},
				{ fieldtype: "HTML", fieldname: "summary" },
			],
			primary_action_label: __("Use selection"),
			primary_action: () => this.apply_picker(dialog),
		});

		dialog._pe_rows = rows;
		dialog._pe_mode = "invoices";
		// Which values count as server-side filters. get_values() also returns the `vouchers`
		// Table's own data (ControlTable has a get_value), and spreading that into the args would
		// ship the entire candidate list back to the server on every fetch.
		dialog._pe_filter_fields = filter_fields.map((df) => df.fieldname).filter(Boolean);

		// Orders only resolve for Customer/Supplier (get_orders_to_be_billed maps those two only).
		const can_pick_orders = ["Customer", "Supplier"].includes(frm.doc.party_type);
		dialog.fields_dict.mode_toggle.$wrapper.append(
			erpnext.dokos.pe_ui.tab_buttons({
				label: __("Document type"),
				options: [
					{ label: __("Invoices"), value: "invoices" },
					{ label: __("Orders"), value: "orders", disabled: !can_pick_orders },
				],
				value: dialog._pe_mode,
				on_change: (value) => {
					dialog._pe_mode = value;
					this.fetch_picker_rows(dialog);
				},
			})
		);

		// The grid's Add/Delete toolbar makes no sense on a read-only candidate list.
		dialog.fields_dict.vouchers.grid.grid_buttons.hide();
		// Grid's own checkbox handler updates the model but fires no change event, so listen to
		// the click and read the selection once that handler has run.
		dialog.fields_dict.vouchers.grid.wrapper.on("click", ".grid-row-check", () =>
			setTimeout(() => this.render_picker_summary(dialog), 0)
		);

		dialog.show();
		this.fetch_picker_rows(dialog);
	}

	// Mirrors the native "Get Outstanding Invoices" prompt, so the same filters stay available.
	//
	// One deliberate difference: the native prompt defaults the posting-date window to the last
	// 30 days. That works there because the prompt is a blocking step the user sees and edits
	// BEFORE anything is fetched. Here the filters are collapsed and the list loads immediately,
	// so the same default would silently hide every invoice older than a month — i.e. exactly the
	// ones a payment is usually chasing — and the picker would look empty for no visible reason.
	// Default to "everything still outstanding" and let the filters narrow it down.
	// Everything here must stay inside the ONE collapsible "Filters" section the dialog opens —
	// a Section Break would close it and pin those fields permanently open above the list, which
	// is the whole thing the collapse is there to avoid. Group with Column Breaks instead.
	picker_filter_fields() {
		const fields = [
			{ fieldtype: "Date", label: __("From posting date"), fieldname: "from_posting_date" },
			{ fieldtype: "Date", label: __("From due date"), fieldname: "from_due_date" },
			{
				fieldtype: "Float",
				label: __("Greater than amount"),
				fieldname: "outstanding_amt_greater_than",
				default: 0,
			},
			{ fieldtype: "Column Break" },
			{ fieldtype: "Date", label: __("To posting date"), fieldname: "to_posting_date" },
			{ fieldtype: "Date", label: __("To due date"), fieldname: "to_due_date" },
			{
				fieldtype: "Float",
				label: __("Less than amount"),
				fieldname: "outstanding_amt_less_than",
			},
			{ fieldtype: "Column Break" },
		];

		for (const dimension of this.frm.dimension_filters || []) {
			fields.push({
				fieldtype: "Link",
				label: dimension.document_type === "Cost Center" ? __("Cost Center") : dimension.label,
				options: dimension.document_type,
				fieldname: dimension.fieldname || dimension.document_type,
			});
		}

		fields.push({
			fieldtype: "Check",
			label: __("Allocate Payment Amount"),
			fieldname: "allocate_payment_amount",
			default: 1,
		});
		return fields;
	}

	// Inline dfs with no `options` doctype, so Grid.setup_fields() leaves them alone. Currency
	// columns resolve through a transient per-row property, as the old allocation list did.
	picker_columns() {
		return [
			{ fieldtype: "Data", fieldname: "key", hidden: 1 },
			{
				fieldtype: "Data",
				fieldname: "voucher_type",
				label: __("Type"),
				read_only: 1,
				in_list_view: 1,
				columns: 2,
			},
			{
				fieldtype: "Data",
				fieldname: "voucher_no",
				label: __("Document"),
				read_only: 1,
				in_list_view: 1,
				columns: 3,
			},
			{
				fieldtype: "Date",
				fieldname: "due_date",
				label: __("Due date"),
				read_only: 1,
				in_list_view: 1,
				columns: 2,
			},
			{
				fieldtype: "Data",
				fieldname: "payment_term",
				// same msgid as the Payment Term docfield label, so it inherits its translation
				label: __("Payment Term"),
				read_only: 1,
				in_list_view: 1,
				columns: 2,
			},
			{
				fieldtype: "Currency",
				fieldname: "outstanding_amount",
				label: __("Outstanding"),
				options: "__pe_currency",
				read_only: 1,
				in_list_view: 1,
				columns: 2,
			},
			{
				fieldtype: "Currency",
				fieldname: "invoice_amount",
				label: __("Total"),
				options: "__pe_currency",
				read_only: 1,
			},
			// carried through untouched so apply_picker can build the child row
			...["bill_no", "account", "exchange_rate", "payment_term_outstanding", "allocated_amount"].map(
				(fieldname) => ({ fieldtype: "Data", fieldname, hidden: 1 })
			),
		];
	}

	// Only the declared filter values — never the whole get_values() payload, which carries the
	// candidate Table's data too.
	picker_filters(dialog) {
		const values = dialog.get_values(true) || {};
		const filters = {};
		for (const fieldname of dialog._pe_filter_fields) {
			if (values[fieldname] !== undefined) filters[fieldname] = values[fieldname];
		}
		return filters;
	}

	// Exact mirror of the native get_outstanding_documents argument set.
	picker_args(filters, mode) {
		const frm = this.frm;
		const args = {
			posting_date: frm.doc.posting_date,
			company: frm.doc.company,
			party_type: frm.doc.party_type,
			payment_type: frm.doc.payment_type,
			party: frm.doc.party,
			party_account: frm.doc.payment_type === "Receive" ? frm.doc.paid_from : frm.doc.paid_to,
			cost_center: frm.doc.cost_center,
		};
		for (const key in filters) args[key] = filters[key];
		if (mode === "orders") args.get_orders_to_be_billed = true;
		else args.get_outstanding_invoices = true;
		if (frm.doc.book_advance_payments_in_separate_party_account) {
			args.book_advance_payments_in_separate_party_account = true;
		}
		return args;
	}

	async fetch_picker_rows(dialog) {
		const frm = this.frm;
		const filters = this.picker_filters(dialog);
		frm.events.validate_filters_data(frm, filters);
		frm.doc.cost_center = filters.cost_center;

		const rows = dialog._pe_rows;
		const grid = dialog.fields_dict.vouchers.grid;
		grid.wrapper.addClass("pe-pick-loading");

		let message = [];
		try {
			message =
				(await frappe.xcall(
					"erpnext.accounts.doctype.payment_entry.payment_entry.get_outstanding_reference_documents",
					{ args: this.picker_args(filters, dialog._pe_mode) }
				)) || [];
		} finally {
			grid.wrapper.removeClass("pe-pick-loading");
		}

		// Pre-check whatever is already on the payment: GridRow.render_row() ends by reading
		// doc.__checked, and get_selected_children() filters ALL of grid.data, not just the
		// visible page — so pre-checked rows past page 1 still count.
		const existing = new Set(
			(frm.doc.references || []).map((row) =>
				PaymentEntryWizard.ref_key(row.reference_doctype, row.reference_name, row.payment_term)
			)
		);
		const currency = this.party_currency();
		rows.length = 0;
		for (const row of message) {
			const key = PaymentEntryWizard.ref_key(row.voucher_type, row.voucher_no, row.payment_term);
			rows.push(
				Object.assign({}, row, {
					key,
					__checked: existing.has(key) ? 1 : 0,
					__pe_currency: currency,
				})
			);
		}

		grid.refresh();
		this.render_picker_summary(dialog);
	}

	render_picker_summary(dialog) {
		const selected = dialog.fields_dict.vouchers.grid.get_selected_children();
		const total = selected.reduce((sum, row) => sum + flt(row.outstanding_amount), 0);
		dialog.fields_dict.summary.$wrapper.empty().append(
			$(`<div class="pe-pick-summary">
				<span>${__("{0} selected", [selected.length])}</span>
				<span class="pe-ref-dot">·</span>
				<span>${__("Outstanding")} <b>${this.fmt(total)}</b></span>
			</div>`)
		);
	}

	// Sync the references table to the checked set: add newly checked, remove unchecked, and leave
	// rows that stay completely alone so a hand-typed allocation survives reopening the picker.
	// This replaces the native flow's destructive clear_table() on every fetch.
	async apply_picker(dialog) {
		const frm = this.frm;
		const selected = dialog.fields_dict.vouchers.grid.get_selected_children();
		const filters = this.picker_filters(dialog);

		const wanted = new Map(selected.map((row) => [row.key, row]));
		const doomed = (frm.doc.references || []).filter(
			(row) =>
				!wanted.has(
					PaymentEntryWizard.ref_key(row.reference_doctype, row.reference_name, row.payment_term)
				)
		);

		// Suspend the debounced re-render: a full render mid-sync would tear down the grid we are
		// about to refresh.
		this._busy = true;
		if (this._scheduled) clearTimeout(this._scheduled);
		dialog.hide();

		try {
			// Remove through frappe.model.clear_doc, which is what GridRow.remove() does — a plain
			// splice would leave the row in locals, skip idx renumbering and never fire
			// references_remove (so set_total_allocated_amount would not run).
			for (const row of doomed) {
				await frm.script_manager.trigger("before_references_remove", row.doctype, row.name);
			}
			for (const row of doomed) {
				frappe.model.clear_doc(row.doctype, row.name);
			}
			for (const row of doomed) {
				await frm.script_manager.trigger("references_remove", row.doctype, row.name);
			}

			// Anything already present stays untouched, allocations included.
			for (const row of frm.doc.references || []) {
				wanted.delete(
					PaymentEntryWizard.ref_key(row.reference_doctype, row.reference_name, row.payment_term)
				);
			}

			// Same field mapping as the native get_outstanding_documents callback.
			const company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;
			const party_account_currency =
				frm.doc.payment_type === "Receive"
					? frm.doc.paid_from_account_currency
					: frm.doc.paid_to_account_currency;

			for (const row of wanted.values()) {
				const child = frm.add_child("references");
				child.reference_doctype = row.voucher_type;
				child.reference_name = row.voucher_no;
				child.due_date = row.due_date;
				child.total_amount = row.invoice_amount;
				child.outstanding_amount = row.outstanding_amount;
				child.bill_no = row.bill_no;
				child.payment_term = row.payment_term;
				child.payment_term_outstanding = row.payment_term_outstanding;
				child.allocated_amount = row.allocated_amount;
				child.account = row.account;
				child.exchange_rate = party_account_currency !== company_currency ? row.exchange_rate : 1;
			}

			// Only touch the amount when the SELECTION actually changed. Re-allocating is
			// destructive — allocate_amount_to_references rewrites every allocated_amount from
			// paid_amount downwards — so running it on a no-op confirm would silently discard a
			// hand-typed partial allocation, which is exactly what reopening the picker to check
			// what is selected must never do.
			if (doomed.length || wanted.size) {
				frm.dirty();
				await this.recompute_amount_from_selection(filters);
			}
			frm.refresh_field("references");
		} finally {
			this._busy = false;
		}

		// frm.refresh_field only reaches frm.fields_dict — ours has to be redrawn explicitly.
		this.refresh_refs();
		this.refresh_balance();
	}

	// The amount follows the selection. Order matters: allocate_amount_to_references rewrites
	// every allocated_amount FROM paid_amount downwards and never reads the current allocations,
	// so the headline amount has to be set first.
	async recompute_amount_from_selection(filters) {
		const frm = this.frm;
		const orders = frm.events.get_order_doctypes(frm);
		let positive = 0;
		let negative = 0;
		for (const row of frm.doc.references || []) {
			// orders are excluded from the headline figure, as upstream does
			if (orders.includes(row.reference_doctype)) continue;
			const outstanding = flt(row.outstanding_amount);
			if (outstanding > 0) positive += outstanding;
			else negative += Math.abs(outstanding);
		}

		// allocate_amount_to_references ZEROES every allocation when this flag is falsy, and
		// allocate_party_amount_against_ref_docs reads it as `?? false`. The native flow armed it
		// inside the filter prompt we replaced, so the picker has to arm it itself.
		frappe.flags.allocate_payment_amount = cint((filters || {}).allocate_payment_amount ?? 1);

		const fieldname = frm.doc.payment_type === "Pay" ? "received_amount" : "paid_amount";
		const total = Math.abs(positive - negative);
		// Setting the amount is not inert: it re-allocates through the paid_amount_change branch.
		if (total) await frm.set_value(fieldname, total);

		// Then the authoritative pass — the same call the native flow makes, whose branch also
		// runs allocate_open_payment_requests_to_references.
		await frm.events.allocate_party_amount_against_ref_docs(
			frm,
			frm.doc.payment_type === "Receive" ? frm.doc.paid_amount : frm.doc.received_amount,
			false
		);
	}

	// ── small builders ───────────────────────────────────────────────────────────
	header(title, subtitle) {
		$(`
			<div class="pe-wiz-head">
				<h4 class="pe-wiz-title">${this.esc(title)}</h4>
				${subtitle ? `<p class="pe-wiz-sub">${this.esc(subtitle)}</p>` : ""}
			</div>
		`).appendTo(this.$content);
	}

	// ── balance bar ──────────────────────────────────────────────────────────────
	refresh_balance() {
		if (!this.$balance) return;
		this.$balance.empty();
		this.render_balance_bar(this.$balance);
	}

	// ── helpers (shared with the balance bar) ─────────────────────────────────────
	party_currency() {
		const { doc } = this.frm;
		if (doc.payment_type === "Receive") {
			return doc.paid_from_account_currency || doc.paid_to_account_currency;
		}
		return doc.paid_to_account_currency || doc.paid_from_account_currency;
	}

	fmt(value) {
		return format_currency(flt(value), this.party_currency());
	}

	esc(value) {
		return frappe.utils.escape_html(String(value == null ? "" : value));
	}

	pct(part, whole) {
		if (!whole) return 0;
		return Math.max(0, Math.min(100, (flt(part) / flt(whole)) * 100));
	}

	deduction_breakdown() {
		const rows = this.frm.doc.deductions || [];
		let fx = 0;
		let other = 0;
		const chips = [];
		for (const row of rows) {
			const amount = flt(row.amount);
			if (!amount) continue;
			if (row.is_exchange_gain_loss) {
				fx += amount;
				chips.push({ theme: "violet", amount, label: __("kept as exchange gain/loss") });
			} else {
				other += amount;
				const account = (row.account || "").split(" - ")[0] || __("Deduction");
				chips.push({ theme: "gray", amount, label: account });
			}
		}
		return { fx, other, total: fx + other, chips };
	}

	balance_figures() {
		const { doc } = this.frm;
		const allocated = flt(doc.total_allocated_amount);
		const unallocated = flt(doc.unallocated_amount);
		const { fx, other, total: deductions, chips } = this.deduction_breakdown();
		const explained = deductions;
		const envelope = allocated + Math.abs(unallocated) + explained;
		const headline = flt(doc.payment_type === "Pay" ? doc.received_amount : doc.paid_amount);
		return {
			allocated,
			unallocated,
			explained,
			fx,
			other,
			chips,
			envelope,
			headline,
			balanced: Math.abs(unallocated) < PaymentEntryWizard.EPS,
		};
	}

	reconcile() {
		return frappe
			.xcall("erpnext.accounts.doctype.payment_entry.payment_entry.set_payment_entry_as_reconciled", {
				payment_entry: this.frm.doc.name,
			})
			.then(() => {
				this.frm.reload_doc();
				frappe.show_alert({ message: __("Entry set as reconciled"), indicator: "green" });
			});
	}

	render_balance_bar($host) {
		const ui = erpnext.dokos.pe_ui;
		const frm = this.frm;
		if (!frm.doc.party || !["Receive", "Pay"].includes(frm.doc.payment_type)) return;
		const f = this.balance_figures();
		if (!f.envelope && !f.headline) return;

		const EPS = PaymentEntryWizard.EPS;
		// @dokos: doc.status is a raw Select value — keep the English value for the shared status
		// map and translate only the label (in the Payment Entry context, falling back to the
		// plain msgid), so the pill never shows the raw "Unreconciled" next to French chrome.
		const status_value = frm.doc.status || (frm.doc.docstatus === 1 ? "Submitted" : "Draft");
		const status = __(status_value, null, "Payment Entry");
		const party_label = frm.doc.payment_type === "Receive" ? __("Receive from") : __("Pay to");

		const segments = [
			f.allocated > EPS
				? `<div class="pe-seg pe-seg-allocated" data-jump="1" style="flex-basis:${this.pct(
						f.allocated,
						f.envelope
				  )}%" title="${__("Allocated to invoices")}"></div>`
				: "",
			f.explained > EPS
				? `<div class="pe-seg pe-seg-explained" data-jump="1" style="flex-basis:${this.pct(
						f.explained,
						f.envelope
				  )}%" title="${__("FX & deductions")}"></div>`
				: "",
			Math.abs(f.unallocated) > EPS
				? `<div class="pe-seg pe-seg-unallocated" data-jump="1" style="flex-basis:${this.pct(
						Math.abs(f.unallocated),
						f.envelope
				  )}%" title="${__("Unallocated")}"></div>`
				: "",
		].join("");

		const legend = [
			`<button type="button" class="pe-key pe-key-allocated" data-jump="1"><span class="pe-dot"></span>${__(
				"Allocated"
			)} <b>${this.fmt(f.allocated)}</b></button>`,
			Math.abs(f.unallocated) > EPS || f.balanced
				? `<button type="button" class="pe-key pe-key-unallocated" data-jump="1"><span class="pe-dot"></span>${__(
						"Unallocated"
				  )} <b>${this.fmt(f.unallocated)}</b></button>`
				: "",
			f.explained > EPS
				? `<button type="button" class="pe-key pe-key-explained" data-jump="1"><span class="pe-dot"></span>${__(
						"FX / deductions"
				  )} <b>${this.fmt(f.explained)}</b></button>`
				: "",
		].join("");

		const $bar = $(`
			<section class="pe-balance ${f.balanced ? "is-balanced" : "is-unbalanced"}">
				<header class="pe-balance-head">
					<div class="pe-balance-title">
						<span class="pe-eyebrow">${party_label}</span>
						<span class="pe-party">${this.esc(frm.doc.party_name || frm.doc.party)}</span>
						<span class="pe-paid">${this.fmt(f.headline)}</span>
					</div>
					<div class="pe-balance-meta"></div>
				</header>
				<div class="pe-bar" role="img" aria-label="${__("Payment allocation")}">${segments}</div>
				<div class="pe-legend">${legend}</div>
			</section>
		`);

		const $meta = $bar.find(".pe-balance-meta");
		$meta.append(ui.badge({ label: status, theme: ui.status_theme(status_value) })); // @dokos

		if (frm.doc.docstatus === 1 && flt(frm.doc.unreconciled_amount) > 0) {
			$meta.append(
				ui.button({
					label: __("Unreconciled {0} — reconcile", [this.fmt(frm.doc.unreconciled_amount)]),
					size: "xs",
					icon_left: "check",
					onclick: () => this.reconcile(),
				})
			);
		}

		// @dokos: the balance verdict is a pill coloured by the shared map (Balanced → green with a
		// check, Unbalanced → red), never bare coloured text.
		$meta.append(
			ui.badge({
				label: f.balanced ? __("Balanced") : __("Unbalanced"),
				theme: ui.status_theme(f.balanced ? "Balanced" : "Unbalanced"),
				icon: f.balanced ? "circle-check" : "triangle-alert",
			})
		);

		if (f.chips.length) {
			const $chips = $('<div class="pe-chips"></div>').appendTo($bar);
			for (const chip of f.chips) {
				$chips.append(
					ui.badge({
						label: `${this.fmt(chip.amount)} · ${chip.label}`,
						theme: chip.theme,
						size: "sm",
					})
				);
			}
		}

		// Any allocation figure jumps to the step that owns the allocations.
		const jump = this.is_internal() ? "transfer" : "amount";
		$bar.on("click", "[data-jump]", () => this.go_to_step(this.step_index(jump)));

		$host.append($bar);
	}
};

// These handlers MERGE with the ones in payment_entry.js (doctype_js is appended after the
// doctype's own script). The wizard is instantiated lazily on `refresh` and cached on
// `frm._pe_ux`; `onload_post_render` guarantees a paint once the fields and their queries exist,
// `on_tab_change` re-renders when the Overview tab actually becomes visible (it is the first tab,
// so it can otherwise be built while hidden and measure zero-width grid columns), and the figure
// and child events drive the light in-place sync.
frappe.ui.form.on("Payment Entry", {
	refresh: function (frm) {
		frm._pe_ux = frm._pe_ux || new erpnext.dokos.PaymentEntryWizard(frm);
		frm._pe_ux.refresh();
	},
	onload_post_render: function (frm) {
		if (frm._pe_ux) frm._pe_ux.schedule_render();
	},
	on_tab_change: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	payment_type: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	party_type: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	party: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	party_name: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	paid_from: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	paid_to: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	paid_from_account_currency: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	paid_to_account_currency: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	source_exchange_rate: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	target_exchange_rate: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	paid_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	received_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	unallocated_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	total_allocated_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
});

// Re-render when allocation rows change so the bar + grid stay live, including edits made from
// the Details tab or by bank reconciliation.
frappe.ui.form.on("Payment Entry Reference", {
	allocated_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	references_add: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	references_remove: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
});

frappe.ui.form.on("Payment Entry Deduction", {
	amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	deductions_remove: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
});
