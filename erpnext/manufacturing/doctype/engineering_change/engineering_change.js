// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
frappe.provide("erpnext.dokos");

// ─────────────────────────────────────────────────────────────────────────────
// @dokos — Engineering Change simplified guided wizard
//
// Renders a simplified, multi-step entry form into the `ec_ux_html` field
// declared in the top Overview tab.
// ─────────────────────────────────────────────────────────────────────────────

erpnext.dokos.EngineeringChangeWizard = class EngineeringChangeWizard {
	static get TYPE_ICONS() {
		return {
			"Component Substitution": `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m16 3 4 4-4 4"/><path d="M20 7H9a4 4 0 0 0-4 4v3"/><path d="m8 21-4-4 4-4"/><path d="M4 17h11a4 4 0 0 0 4-4v-3"/></svg>`,
			"Sub-assembly Revision": `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22c5.523 0 10-4.477 10-10S17.523 2 12 2 2 6.477 2 12s4.477 10 10 10z"/><path d="m12 8-4 4h8z"/><path d="M8 16h8"/></svg>`,
		};
	}

	constructor(frm) {
		this.frm = frm;
		this.current_step = 0;
		this._scheduled = null;
		this._last_type = null;
		this.controls = {};
	}

	get steps() {
		return [
			{ key: "bom", label: () => __("BOM") },
			{ key: "components", label: () => __("Components") },
			{ key: "details", label: () => __("Details") },
			{ key: "review", label: () => __("Review & Apply") },
		];
	}

	step_index(key) {
		return this.steps.findIndex((s) => s.key === key);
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

	update() {
		const $host = this.host();
		if (!$host) return;
		if (!this.$shell || !this.$shell.parent().length || this.frm.doc.change_type !== this._last_type) {
			this.render();
		} else {
			this.sync();
		}
	}

	host() {
		const field = this.frm.get_field("ec_ux_html");
		if (!field || !field.$wrapper) return null;
		return field.$wrapper;
	}

	render() {
		try {
			const $host = this.host();
			if (!$host) return;
			this._last_type = this.frm.doc.change_type;
			this.clamp_step();
			this.controls = {};
			$host.empty();

			this.$shell = $('<div class="ec-wiz"></div>').appendTo($host);
			this.render_nav();
			this.$content = $('<div class="ec-wiz-content"></div>').appendTo(this.$shell);
			this.render_step();
			this.render_footer();
		} catch (e) {
			console.error("[engineering_change_wizard] render failed", e);
		}
	}

	sync() {
		try {
			const active = document.activeElement;
			Object.keys(this.controls).forEach((fieldname) => {
				const ctrl = this.controls[fieldname];
				if (!ctrl || !ctrl.$input) return;
				if (ctrl.$input.get(0) === active) return;
				const val = this.frm.doc[fieldname];
				if (ctrl.get_value() !== val) ctrl.set_input(val == null ? "" : val);
			});
			this.update_nav_state();
		} catch (e) {
			console.error("[engineering_change_wizard] sync failed", e);
		}
	}

	clamp_step() {
		const n = this.steps.length;
		this.current_step = Math.max(0, Math.min(n - 1, this.current_step));
	}

	go_to_step(idx) {
		if (idx > this.current_step && !this.can_go_to_step(idx)) return;
		const n = this.steps.length;
		this.current_step = Math.max(0, Math.min(n - 1, idx));
		this.render();
	}

	can_go_to_step(idx) {
		const steps = this.steps;
		for (let i = 0; i < idx; i++) {
			const key = steps[i].key;
			if (key === "bom") {
				if (!this.frm.doc.bom) {
					frappe.msgprint(__("Please specify Current BOM before proceeding."));
					return false;
				}
			}
			if (key === "components") {
				if (!this.frm.doc.current_item || !this.frm.doc.new_item) {
					frappe.msgprint(
						__("Please select both Current Component and New Component before proceeding.")
					);
					return false;
				}
			}
			if (key === "details") {
				if (!this.frm.doc.reason) {
					frappe.msgprint(__("Please provide a Reason before proceeding."));
					return false;
				}
			}
		}
		return true;
	}

	// ── chrome ───────────────────────────────────────────────────────────────────
	render_nav() {
		const steps = this.steps;
		const $nav = $('<nav class="ec-wiz-nav" aria-label="' + __("Engineering steps") + '"></nav>');
		steps.forEach((step, idx) => {
			const is_active = idx === this.current_step;
			const is_done = idx < this.current_step;
			const $item = $(`
				<button type="button" class="ec-wiz-step ${is_active ? "is-active" : ""} ${is_done ? "is-done" : ""}">
					<span class="ec-wiz-circle">${is_done ? frappe.utils.icon("tick", "xs") : idx + 1}</span>
					<span class="ec-wiz-step-label">${step.label()}</span>
				</button>
			`);
			$item.on("click", () => this.go_to_step(idx));
			$nav.append($item);
			if (idx < steps.length - 1) {
				$nav.append(`<span class="ec-wiz-sep ${is_done ? "is-done" : ""}"></span>`);
			}
		});
		this.$nav = $nav;
		this.$shell.append($nav);
	}

	update_nav_state() {
		if (!this.$nav) return;
		this.$nav.find(".ec-wiz-step").each((idx, el) => {
			const is_active = idx === this.current_step;
			const is_done = idx < this.current_step;
			$(el).toggleClass("is-active", is_active).toggleClass("is-done", is_done);

			const $sep = $(el).next(".ec-wiz-sep");
			if ($sep.length) {
				$sep.toggleClass("is-done", is_done);
			}
		});
	}

	render_footer() {
		const $footer = $('<div class="ec-wiz-footer"></div>');
		const steps = this.steps;
		const last = this.current_step === steps.length - 1;

		if (this.current_step > 0) {
			const $back = $(
				`<button type="button" class="btn btn-default btn-sm">${frappe.utils.icon("left", "xs")} ${__(
					"Back"
				)}</button>`
			);
			$back.on("click", () => this.go_to_step(this.current_step - 1));
			$footer.append($back);
		} else {
			$footer.append("<div></div>"); // spacer
		}

		if (!last) {
			const $next = $(
				`<button type="button" class="btn btn-primary btn-sm">${__("Next")} ${frappe.utils.icon(
					"right",
					"xs"
				)}</button>`
			);
			$next.on("click", () => this.go_to_step(this.current_step + 1));
			$footer.append($next);
		} else if (this.frm.doc.docstatus === 0) {
			const $save = $(
				`<button type="button" class="btn btn-default btn-sm">${__("Save Draft")}</button>`
			);
			$save.on("click", () => this.frm.save());

			const $submit = $(
				`<button type="button" class="btn btn-primary btn-sm">${__("Approve Change")}</button>`
			);
			$submit.on("click", () => {
				frappe.confirm(
					__(
						"Are you sure you want to approve this Engineering Change? This will automatically duplicate the BOM and submit the document."
					),
					() => this.frm.savesubmit()
				);
			});

			const $actions = $('<div style="display: flex; gap: 8px;"></div>').append($save, $submit);
			$footer.append($actions);
		} else if (this.frm.doc.docstatus === 1 && this.frm.doc.status === "Approved") {
			const $apply = $(
				`<button type="button" class="btn btn-primary btn-sm">${__("Apply Change")}</button>`
			);
			$apply.on("click", () => this.apply_change());
			$footer.append($apply);
		} else {
			$footer.append("<div></div>"); // empty spacer
		}
		this.$shell.append($footer);
	}

	// ── step content ─────────────────────────────────────────────────────────────
	render_step() {
		this.$content.empty();
		const key = this.steps[this.current_step].key;
		({
			bom: () => this.step_bom(),
			components: () => this.step_components(),
			details: () => this.step_details(),
			review: () => this.step_review(),
		}[key]());
	}

	step_bom() {
		this.header(__("Select Current BOM"), __("Choose the current BOM to be superseded."));

		this.make_field("bom", { label: __("Current BOM") });

		if (this.frm.doc.item_code) {
			$(`
				<div class="ec-hint" style="margin-top: 12px; padding: 10px 14px; background: var(--control-bg, #f8f9fa); border-radius: 6px; font-size: 13px; display: flex; align-items: center; gap: 8px;">
					<span style="color: var(--primary);">${frappe.utils.icon("link", "sm")}</span>
					<span>${__("Affected Item")}: <b>${this.esc(this.frm.doc.item_code)}</b></span>
				</div>
			`).appendTo(this.$content);
		}
	}

	step_components() {
		this.header(
			__("Substitute Components"),
			__("Specify which sub-component to swap out and its replacement.")
		);

		this.make_field("current_item", { label: __("Current Component (To Remove)") });
		this.make_field("new_item", { label: __("New Component (To Insert)") });
	}

	step_details() {
		this.header(
			__("Provide reason & propagation settings"),
			__("Write down the justification and specify production shopfloor impact.")
		);

		this.make_field("reason", { label: __("Reason for Change") });
		this.make_field("apply_to_work_orders", { label: __("Apply to Open Work Orders") });
	}

	step_review() {
		this.header(
			__("Review & Apply Change"),
			__("Review your entries. Submit to approve, then apply the updates.")
		);

		const status = this.frm.doc.status || "Draft";
		const status_class = `ec-status-${status.toLowerCase()}`;

		let summary_html = `
			<div class="ec-summary-card">
				<div class="ec-summary-title" style="display:flex; justify-content: space-between; align-items: center;">
					<span>${__("Change Summary")}</span>
					<span class="ec-status-pill ${status_class}">${__(status)}</span>
				</div>
				<div class="ec-summary-row">
					<span class="ec-summary-label">${__("Affected Item")}:</span>
					<span class="ec-summary-value">${this.esc(this.frm.doc.item_code || "-")}</span>
				</div>
				<div class="ec-summary-row">
					<span class="ec-summary-label">${__("Current BOM")}:</span>
					<span class="ec-summary-value">${this.esc(this.frm.doc.bom)}</span>
				</div>
		`;

		if (this.frm.doc.new_bom) {
			summary_html += `
				<div class="ec-summary-row">
					<span class="ec-summary-label">${__("New BOM")}:</span>
					<span class="ec-summary-value" style="color: var(--green-600);"><a href="/app/BOM/${
						this.frm.doc.new_bom
					}" style="font-weight: 700;">${this.esc(this.frm.doc.new_bom)}</a></span>
				</div>
			`;
		} else {
			summary_html += `
				<div class="ec-summary-row">
					<span class="ec-summary-label">${__("New BOM")}:</span>
					<span class="ec-summary-value" style="font-style: italic; color: var(--text-muted);">${__(
						"Will be automatically generated"
					)}</span>
				</div>
			`;
		}

		if (this.frm.doc.current_item && this.frm.doc.new_item) {
			summary_html += `
				<div class="ec-summary-row" style="margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--border-color, #d1d8dd);">
					<span class="ec-summary-label">${__("Component Swap")}:</span>
					<span class="ec-summary-value" style="color: var(--primary, #1b3d6c);">${this.esc(
						this.frm.doc.current_item
					)} ➔ ${this.esc(this.frm.doc.new_item)}</span>
				</div>
			`;
		}

		summary_html += `
			<div class="ec-summary-row" style="margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--border-color, #d1d8dd);">
				<span class="ec-summary-label">${__("Propagation")}:</span>
				<span class="ec-summary-value">${
					this.frm.doc.apply_to_work_orders
						? __("Enabled (BOMs & open Work Orders)")
						: __("BOMs Only")
				}</span>
			</div>
			<div class="ec-summary-row">
				<span class="ec-summary-label">${__("Reason")}:</span>
				<span class="ec-summary-value" style="font-weight: normal; max-width: 60%;">${this.esc(
					this.frm.doc.reason
				)}</span>
			</div>
		`;

		if (this.frm.doc.bom_update_log) {
			summary_html += `
				<div class="ec-summary-row" style="margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--border-color, #d1d8dd);">
					<span class="ec-summary-label">${__("BOM Update Log")}:</span>
					<span class="ec-summary-value"><a href="/app/BOM Update Log/${
						this.frm.doc.bom_update_log
					}" style="font-weight: 700;">${this.esc(this.frm.doc.bom_update_log)}</a></span>
				</div>
			`;
		}

		if (this.frm.doc.patched_work_orders) {
			summary_html += `
				<div class="ec-summary-row">
					<span class="ec-summary-label">${__("Patched Work Orders")}:</span>
					<span class="ec-summary-value" style="font-weight: normal; max-width: 60%; word-break: break-all;">${this.esc(
						this.frm.doc.patched_work_orders
					)}</span>
				</div>
			`;
		}

		summary_html += `</div>`;

		$(summary_html).appendTo(this.$content);

		// Action Guidance Tip
		let help_text = "";
		if (this.frm.doc.docstatus === 0) {
			help_text = __(
				"This document is a Draft. Please double-check all details and click 'Approve Change' to submit it for approval."
			);
		} else if (this.frm.doc.docstatus === 1 && this.frm.doc.status === "Approved") {
			help_text = __(
				"This change has been Approved and the new replacement BOM has been generated. Click 'Apply Change' to trigger the BOM propagation tool."
			);
		} else if (this.frm.doc.status === "Applied") {
			help_text = __(
				"This change has been applied successfully. All parent BOMs (and open Work Orders if applicable) have been updated."
			);
		} else if (this.frm.doc.docstatus === 2 || this.frm.doc.status === "Cancelled") {
			help_text = __("This Engineering Change record has been cancelled.");
		}

		if (help_text) {
			$(
				`<div class="ec-wiz-sub" style="margin-top: 12px; font-style: italic; text-align: center;">${help_text}</div>`
			).appendTo(this.$content);
		}
	}

	apply_change() {
		frappe.confirm(
			__("Replace BOM {0} by {1} in all parent BOMs{2}?", [
				this.frm.doc.bom,
				this.frm.doc.new_bom,
				this.frm.doc.apply_to_work_orders ? __(" and on open Work Orders") : "",
			]),
			() => {
				this.frm.call("apply").then((r) => {
					if (r.message) {
						frappe.show_alert({
							message: __("Change applied (BOM Update Log {0})", [r.message]),
							indicator: "green",
						});
						this.frm.reload_doc();
					}
				});
			}
		);
	}

	// ── small builders ───────────────────────────────────────────────────────────
	header(title, subtitle) {
		$(`
			<div class="ec-wiz-head">
				<h4 class="ec-wiz-title">${this.esc(title)}</h4>
				${subtitle ? `<p class="ec-wiz-sub">${this.esc(subtitle)}</p>` : ""}
			</div>
		`).appendTo(this.$content);
	}

	make_field(fieldname, opts = {}) {
		const native = this.frm.fields_dict[fieldname];
		if (!native) return null;
		const ndf = native.df;

		const $row = $('<div class="ec-field"></div>').appendTo(this.$content);
		$(
			`<label class="ec-field-label">${this.esc(opts.label || __(ndf.label || fieldname))}</label>`
		).appendTo($row);
		const $control = $(`<div class="ec-field-control ${opts.control_class || ""}"></div>`).appendTo($row);

		const df = {
			fieldtype: ndf.fieldtype,
			fieldname: fieldname,
			options: ndf.options,
			precision: ndf.precision,
			label: "",
			read_only: this.frm.doc.docstatus !== 0 ? 1 : ndf.read_only,
		};
		if (native.get_query) df.get_query = (...a) => native.get_query.apply(this.frm, a);
		if (ndf.fieldtype === "Dynamic Link") df.get_options = (ctrl) => ctrl.doc[ndf.options];

		const ctrl = frappe.ui.form.make_control({
			df,
			parent: $control.get(0),
			doc: this.frm.doc,
			render_input: true,
		});
		ctrl.set_input(this.frm.doc[fieldname]);

		const commit = () => {
			const val = ctrl.get_value();
			if (val !== this.frm.doc[fieldname]) {
				this.frm.set_value(fieldname, val);
			}
		};
		if (ctrl.$input) {
			ctrl.$input.on("change", commit);
			ctrl.$input.on("awesomplete-selectcomplete", commit);
		}
		this.controls[fieldname] = ctrl;
		return ctrl;
	}

	esc(value) {
		return frappe.utils.escape_html(String(value == null ? "" : value));
	}
};

// Inject Beautiful Custom Styles for the Engineering Change Wizard
function inject_styles() {
	if ($("#ec-wiz-styles").length) return;
	$('<style id="ec-wiz-styles">')
		.prop("type", "text/css")
		.html(
			`
		.ec-wiz {
			display: flex;
			flex-direction: column;
			gap: 20px;
			max-width: 720px;
			margin: 0 auto;
			padding: 16px 0;
		}
		.ec-wiz-nav {
			display: flex;
			align-items: center;
			gap: 0;
			padding: 16px 20px;
			background: var(--fg-color, #fff);
			border: 1px solid var(--border-color, #d1d8dd);
			border-radius: 8px;
			box-shadow: 0 1px 3px rgba(0,0,0,0.05);
		}
		.ec-wiz-step {
			display: flex;
			flex-direction: column;
			align-items: center;
			gap: 6px;
			flex: 1;
			min-width: 60px;
			padding: 0;
			border: none;
			background: none;
			cursor: pointer;
			outline: none;
		}
		.ec-wiz-circle {
			display: flex;
			align-items: center;
			justify-content: center;
			width: 32px;
			height: 32px;
			border-radius: 50%;
			border: 2px solid var(--border-color, #d1d8dd);
			background: var(--fg-color, #fff);
			color: var(--text-muted, #8c99a0);
			font-size: 13px;
			font-weight: 600;
			line-height: 1;
			transition: all 0.2s ease;
		}
		.ec-wiz-step:hover .ec-wiz-circle {
			border-color: var(--primary, #1b3d6c);
			color: var(--primary, #1b3d6c);
		}
		.ec-wiz-step-label {
			font-size: 11px;
			font-weight: 500;
			color: var(--text-muted, #8c99a0);
			white-space: nowrap;
			text-align: center;
		}
		.ec-wiz-step.is-active .ec-wiz-circle {
			border-color: var(--primary, #1b3d6c);
			background: var(--primary, #1b3d6c);
			color: #fff;
			box-shadow: 0 0 0 3px rgba(27, 61, 108, 0.15);
		}
		.ec-wiz-step.is-active .ec-wiz-step-label {
			color: var(--primary, #1b3d6c);
			font-weight: 600;
		}
		.ec-wiz-step.is-done .ec-wiz-circle {
			border-color: var(--green-500, #28a745);
			background: var(--green-500, #28a745);
			color: #fff;
		}
		.ec-wiz-step.is-done .ec-wiz-step-label {
			color: var(--green-600, #218838);
		}
		.ec-wiz-sep {
			flex: 1;
			height: 2px;
			background: var(--border-color, #d1d8dd);
			margin: 0 8px;
			margin-bottom: 17px;
		}
		.ec-wiz-sep.is-done {
			background: var(--green-500, #28a745);
		}
		.ec-wiz-content {
			display: flex;
			flex-direction: column;
			gap: 20px;
			padding: 24px;
			background: var(--fg-color, #fff);
			border: 1px solid var(--border-color, #d1d8dd);
			border-radius: 8px;
			box-shadow: 0 1px 3px rgba(0,0,0,0.05);
		}
		.ec-wiz-head {
			display: flex;
			flex-direction: column;
			gap: 4px;
			padding-bottom: 16px;
			border-bottom: 1px solid var(--border-color, #d1d8dd);
		}
		.ec-wiz-title {
			margin: 0;
			font-size: 18px;
			font-weight: 700;
			color: var(--text-color, #1f2937);
		}
		.ec-wiz-sub {
			margin: 0;
			font-size: 13px;
			color: var(--text-muted, #8c99a0);
		}
		.ec-wiz-footer {
			display: flex;
			align-items: center;
			justify-content: space-between;
			padding: 14px 20px;
			background: var(--fg-color, #fff);
			border: 1px solid var(--border-color, #d1d8dd);
			border-radius: 8px;
			box-shadow: 0 1px 3px rgba(0,0,0,0.05);
		}
		.ec-field {
			display: flex;
			flex-direction: column;
			gap: 6px;
		}
		.ec-field-label {
			margin: 0;
			font-size: 13px;
			font-weight: 600;
			color: var(--text-color, #1f2937);
		}
		.ec-cards {
			display: flex;
			gap: 12px;
			flex-wrap: wrap;
			margin-bottom: 8px;
		}
		.ec-card {
			flex: 1 1 0;
			min-width: 140px;
			display: flex;
			flex-direction: column;
			align-items: center;
			gap: 10px;
			padding: 20px 16px;
			border: 2px solid var(--border-color, #d1d8dd);
			border-radius: 8px;
			background: var(--fg-color, #fff);
			color: var(--text-muted, #8c99a0);
			cursor: pointer;
			transition: all 0.2s ease;
		}
		.ec-card:hover {
			border-color: var(--primary, #1b3d6c);
			background: var(--control-bg, #f8f9fa);
			color: var(--text-color, #1f2937);
			transform: translateY(-2px);
		}
		.ec-card.is-selected {
			border-color: var(--primary, #1b3d6c);
			background: var(--control-bg, #f8f9fa);
			color: var(--primary, #1b3d6c);
			box-shadow: 0 4px 6px rgba(27, 61, 108, 0.08);
		}
		.ec-card.is-selected .ec-card-icon {
			color: var(--primary, #1b3d6c);
		}
		.ec-card-icon {
			display: flex;
			align-items: center;
			justify-content: center;
			transition: color 0.2s ease;
		}
		.ec-card-icon svg {
			width: 28px;
			height: 28px;
		}
		.ec-card-name {
			font-size: 13px;
			font-weight: 600;
		}
		.ec-summary-card {
			background: var(--control-bg, #f8f9fa);
			border: 1px dashed var(--border-color, #d1d8dd);
			border-radius: 8px;
			padding: 18px;
			display: flex;
			flex-direction: column;
			gap: 12px;
		}
		.ec-summary-title {
			font-weight: 700;
			color: var(--text-color, #1f2937);
			font-size: 14px;
			border-bottom: 1px solid var(--border-color, #d1d8dd);
			padding-bottom: 8px;
			margin-bottom: 4px;
		}
		.ec-summary-row {
			display: flex;
			justify-content: space-between;
			font-size: 13px;
			gap: 10px;
		}
		.ec-summary-label {
			color: var(--text-muted, #8c99a0);
			font-weight: 500;
		}
		.ec-summary-value {
			color: var(--text-color, #1f2937);
			font-weight: 600;
			text-align: right;
		}
		.ec-status-pill {
			display: inline-flex;
			align-items: center;
			gap: 6px;
			padding: 4px 12px;
			border-radius: 999px;
			font-size: 12px;
			font-weight: 600;
		}
		.ec-status-draft {
			background: #e9ecef;
			color: #495057;
		}
		.ec-status-approved {
			background: #e3f2fd;
			color: #0d47a1;
		}
		.ec-status-applied {
			background: #e8f5e9;
			color: #1b5e20;
		}
		.ec-status-cancelled {
			background: #ffebee;
			color: #c62828;
		}
	`
		)
		.appendTo("head");
}

// Register form-level events to initialize and sync the wizard dynamically
const fields_to_sync = ["bom", "current_item", "new_item", "reason", "apply_to_work_orders"];

const form_events = {
	setup(frm) {
		// Custom query on current_item to filter on selected bom's raw materials
		frm.set_query("current_item", () => {
			if (!frm.doc.bom) return {};
			return {
				query: "erpnext.manufacturing.doctype.engineering_change.engineering_change.get_bom_materials",
				filters: { bom: frm.doc.bom },
			};
		});
	},
	refresh(frm) {
		inject_styles();

		if (!frm.doc.change_type) {
			frm.set_value("change_type", "Component Substitution");
		}

		frm._ec_ux = frm._ec_ux || new erpnext.dokos.EngineeringChangeWizard(frm);
		frm._ec_ux.refresh();

		// Keep native custom buttons for non-wizard contexts or Details tab interaction
		if (frm.doc.docstatus === 1 && frm.doc.status === "Approved") {
			frm.add_custom_button(__("Apply Change"), () => {
				if (frm._ec_ux) frm._ec_ux.apply_change();
			}).addClass("btn-primary");
		}

		if (frm.doc.bom_update_log) {
			frm.add_custom_button(__("BOM Update Log"), () => {
				frappe.set_route("Form", "BOM Update Log", frm.doc.bom_update_log);
			});
		}
	},
};

fields_to_sync.forEach((fieldname) => {
	form_events[fieldname] = function (frm) {
		if (frm._ec_ux) {
			if (["bom", "current_item", "new_item"].includes(fieldname)) {
				// Clear new_bom to force backend regeneration on next save
				if (frm.doc.new_bom) {
					frm.set_value("new_bom", null);
				}
			}

			if (fieldname === "bom") {
				if (frm.doc.bom) {
					frappe.db.get_value("BOM", frm.doc.bom, "item", (r) => {
						if (r && r.item) {
							frm.set_value("item_code", r.item);
							frm._ec_ux.refresh();
						}
					});
				} else {
					frm.set_value("item_code", null);
					frm._ec_ux.refresh();
				}
			} else {
				// Otherwise do a clean, non-focus-stealing sync
				frm._ec_ux.sync();
			}
		}
	};
});

frappe.ui.form.on("Engineering Change", form_events);
