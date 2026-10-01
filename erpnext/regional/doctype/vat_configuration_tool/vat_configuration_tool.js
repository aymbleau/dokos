// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("VAT Configuration Tool", {
	setup(frm) {
		frappe.realtime.on("vat_configuration_progress", (data) => {
			if (data.count >= data.total) {
				frm.dashboard.hide_progress();
				frm.page.clear_indicator();
				frm.reload_doc();
				return;
			}
			frm.dashboard.show_progress(data.title, (data.count / data.total) * 100, data.message);
			frm.page.set_indicator(__("In Progress"), "orange");
		});
	},

	refresh(frm) {
		frm.disable_save();
		// @dokos: the whole tool is driven by a guided stepper wizard instead of
		// native tabs and toolbar dropdowns. The native fields still hold the data;
		// the wizard simply re-parents them into the relevant step.
		new VatConfigurationWizard(frm).render();
	},

	call_step(frm, method, freeze_message) {
		return frm.call({
			doc: frm.doc,
			method: method,
			freeze: 1,
			freeze_message: freeze_message || __("Processing..."),
			callback: (r) => {
				if (r.message && r.message.enqueued) {
					frappe.show_alert({
						message: __("The operation has been enqueued and runs in the background."),
						indicator: "blue",
					});
				} else {
					frm.reload_doc();
				}
			},
		});
	},

	confirm_step(frm, method, table_field, check_field) {
		const rows = frm.doc[table_field] || [];
		const selected = rows.filter((row) => row[check_field]).length;
		if (!rows.length) {
			frappe.msgprint(__("Nothing to apply. Run the proposal step first."));
			return;
		}
		frappe.confirm(__("Apply {0} of {1} proposed rows?", [selected, rows.length]), () =>
			frm.events.call_step(frm, method)
		);
	},

	run_diagnostics(frm) {
		return frm.call({
			doc: frm.doc,
			method: "run_diagnostics",
			freeze: 1,
			freeze_message: __("Checking the configuration..."),
			callback: (r) => {
				if (r.message) {
					frm.get_field("diagnostics_html").$wrapper.html(r.message);
				}
			},
		});
	},

	generate_overview(frm) {
		return frm.call({
			doc: frm.doc,
			method: "render_overview",
			freeze: 1,
			callback: (r) => {
				if (r.message) {
					frm.overview_content = r.message;
					frm.get_field("overview_html").$wrapper.html(r.message);
				}
			},
		});
	},

	print_overview(frm) {
		const render = () => {
			// Pull the desk stylesheets into the standalone print window so the
			// overview is styled by the bundle (no CSS lives in the template).
			const head = Array.from(document.querySelectorAll('link[rel="stylesheet"], style'))
				.map((el) => el.outerHTML)
				.join("\n");
			const doc = `<!DOCTYPE html><html><head><meta charset="utf-8">
				<title>${__("VAT Determination Overview")}</title>${head}</head>
				<body class="vat-overview-print">${frm.overview_content}</body></html>`;
			const blob = new Blob([doc], { type: "text/html" });
			const url = URL.createObjectURL(blob);
			const print_window = window.open(url, "_blank");
			print_window.addEventListener("load", () => {
				print_window.focus();
				print_window.print();
				URL.revokeObjectURL(url);
			});
		};
		if (frm.overview_content) {
			render();
		} else {
			frm.events.generate_overview(frm).then(render);
		}
	},
});

// @dokos
function counter_done(counters, key) {
	const c = counters[key];
	return !!(c && c.total && c.done === c.total);
}

// @dokos: guided multi-step wizard for the VAT Configuration Tool.
// Inspired by the conectt Assignment Rule wizard house style.
class VatConfigurationWizard {
	constructor(frm) {
		this.frm = frm;
		this.current_step = frm._vat_wizard_step || 0;
		this.steps = [
			{
				key: "diagnose",
				label: () => __("Diagnose"),
				render: (c) => this._render_step_diagnose(c),
			},
			{
				key: "analyze",
				label: () => __("Analyze"),
				done: (frm) => !!frm.doc.last_analysis,
				render: (c) => this._render_step_analyze(c),
			},
			{
				key: "tax_categories",
				label: () => __("Tax Categories"),
				done: (frm) => counter_done(this._counters(), "tax_categories"),
				render: (c) => this._render_step_tax_categories(c),
			},
			{
				key: "parties",
				label: () => __("Countries & Parties"),
				done: (frm) => counter_done(this._counters(), "country_mappings"),
				render: (c) => this._render_step_parties(c),
			},
			{
				key: "item_taxes",
				label: () => __("Item Taxes"),
				done: (frm) =>
					counter_done(this._counters(), "item_tax_templates") &&
					counter_done(this._counters(), "item_group_taxes"),
				render: (c) => this._render_step_item_taxes(c),
			},
			{
				key: "determination",
				label: () => __("Determination"),
				done: (frm) => counter_done(this._counters(), "determination"),
				render: (c) => this._render_step_determination(c),
			},
			{
				key: "overview",
				label: () => __("Overview"),
				render: (c) => this._render_step_overview(c),
			},
		];
		if (this.current_step >= this.steps.length) {
			this.current_step = 0;
		}
	}

	_counters() {
		return (this.frm.doc.__onload && this.frm.doc.__onload.status_counters) || {};
	}

	render() {
		const $wrapper = this.frm.fields_dict.wizard_html.$wrapper;
		$wrapper.empty();

		// Hide the native tab bar so only the wizard is shown.
		this.frm.$wrapper.find(".form-tabs-list").hide();

		this.container = document.createElement("div");
		this.container.className = "vat-wizard";
		$wrapper[0].appendChild(this.container);

		this._draw();
	}

	_draw() {
		this.frm._vat_wizard_step = this.current_step;
		this.container.innerHTML = "";
		this._render_nav();
		this._render_content();
		this._render_footer();
	}

	// @dokos: the shared Espresso stepper (same step indices; every step stays reachable)
	_render_nav() {
		const $stepper = erpnext.dokos.ui.stepper({
			steps: this.steps.map((step) => ({ label: step.label() })),
			current: this.current_step,
			label: __("Steps"),
			is_completed: (idx) => {
				const step = this.steps[idx];
				return !!(step.done && step.done(this.frm));
			},
			on_step_click: (idx) => {
				this.current_step = idx;
				this._draw();
			},
			css_class: "vat-steps-nav",
		});
		this.container.appendChild($stepper[0]);
	}

	_render_content() {
		const content = document.createElement("div");
		content.className = "vat-step-content";
		this.steps[this.current_step].render(content);
		this.container.appendChild(content);
	}

	// @dokos: façade buttons
	_render_footer() {
		const $footer = $('<div class="vat-wizard-footer"></div>');

		if (this.current_step > 0) {
			$footer.append(
				erpnext.dokos.ui.button({
					label: __("Back"),
					icon: "arrow-left",
					onclick: () => {
						this.current_step--;
						this._draw();
					},
				})
			);
		}

		if (this.current_step < this.steps.length - 1) {
			$footer.append(
				erpnext.dokos.ui.button({
					label: __("Next"),
					icon_right: "arrow-right",
					variant: "solid",
					css_class: "ml-auto",
					onclick: () => {
						this.current_step++;
						this._draw();
					},
				})
			);
		}

		this.container.appendChild($footer[0]);
	}

	// --- Steps ---------------------------------------------------------------

	_render_step_diagnose(container) {
		this._step_header(
			container,
			__("Diagnose"),
			__(
				"Check the current tax configuration for ambiguities, coverage gaps and parties without a tax category. Safe to run anytime — it never changes your data."
			)
		);
		this._action_bar(container, [
			{
				label: __("Run Diagnostics"),
				primary: true,
				onclick: () => this.frm.events.run_diagnostics(this.frm),
			},
		]);
		this._embed(container, "diagnostics_html");
	}

	_render_step_analyze(container) {
		this._step_header(
			container,
			__("Analyze"),
			__(
				"Analyze your submitted invoices to detect VAT rates, party countries and pricing habits. This feeds every proposal in the next steps."
			)
		);
		this._embed(container, "company");
		this._embed(container, "analysis_period_months");
		this._action_bar(container, [
			{
				label: __("Run Analysis"),
				primary: true,
				onclick: () =>
					this.frm.events.call_step(
						this.frm,
						"run_analysis",
						__("Analyzing the current configuration...")
					),
			},
		]);
		this._render_analysis_summary(container);
	}

	_render_step_tax_categories(container) {
		this._step_header(
			container,
			__("Tax Categories"),
			__(
				"Tax categories proposed from the countries of your customers and suppliers. Review the names, tick the ones to create, then create them."
			)
		);
		this._action_bar(container, [
			{
				label: __("Propose Tax Categories"),
				primary: true,
				onclick: () => this.frm.events.call_step(this.frm, "propose_tax_categories"),
			},
			{
				label: __("Create Tax Categories"),
				onclick: () =>
					this.frm.events.confirm_step(
						this.frm,
						"apply_tax_categories",
						"tax_categories",
						"create"
					),
			},
		]);
		this._embed(container, "tax_categories");
	}

	_render_step_parties(container) {
		this._step_header(
			container,
			__("Countries & Parties"),
			__(
				"Map each country to a tax category, flag VAT inclusive groups, then assign the categories to existing customers, suppliers and addresses."
			)
		);
		this._action_bar(container, [
			{
				label: __("Propose Country Mappings"),
				primary: true,
				onclick: () => this.frm.events.call_step(this.frm, "propose_country_mappings"),
			},
			{
				label: __("Set Country Defaults"),
				onclick: () =>
					this.frm.events.confirm_step(
						this.frm,
						"apply_country_mappings",
						"country_mappings",
						"apply"
					),
			},
			{
				label: __("Assign to Customers, Suppliers and Addresses"),
				onclick: () => {
					frappe.confirm(
						__(
							"The tax category will be assigned in the background to all customers, suppliers and addresses based on their country and group. Continue?"
						),
						() => this.frm.events.call_step(this.frm, "apply_party_assignments")
					);
				},
			},
		]);
		this._embed(container, "country_mappings");
		this._section(container, __("VAT Inclusive Groups"), (section) => {
			this._embed(section, "group_mappings");
			this._embed(section, "overwrite_existing_party_tax_category");
		});
	}

	_render_step_item_taxes(container) {
		this._step_header(
			container,
			__("Item Taxes"),
			__(
				"Create one Item Tax Template per VAT rate, then add a template per tax category on each item group so items inherit the right rate automatically."
			)
		);
		this._action_bar(container, [
			{
				label: __("Propose Item Tax Templates"),
				primary: true,
				onclick: () => this.frm.events.call_step(this.frm, "propose_item_taxes"),
			},
			{
				label: __("Create Item Tax Templates"),
				onclick: () =>
					this.frm.events.confirm_step(
						this.frm,
						"apply_item_tax_templates",
						"item_tax_templates",
						"create"
					),
			},
		]);
		this._embed(container, "item_tax_templates");
		this._section(container, __("Item Group Taxes"), (section) => {
			this._action_bar(section, [
				{
					label: __("Propose Item Group Taxes"),
					primary: true,
					onclick: () => this.frm.events.call_step(this.frm, "propose_item_group_taxes"),
				},
				{
					label: __("Apply Item Group Taxes"),
					onclick: () =>
						this.frm.events.confirm_step(
							this.frm,
							"apply_item_group_taxes",
							"item_group_taxes",
							"apply"
						),
				},
			]);
			this._embed(section, "item_group_taxes");
		});
	}

	_render_step_determination(container) {
		this._step_header(
			container,
			__("Determination"),
			__(
				"Configure how each tax category selects its taxes and charges template, using the template's tax category or a Tax Rule when one template serves several categories."
			)
		);
		this._action_bar(container, [
			{
				label: __("Propose Determination"),
				primary: true,
				onclick: () => this.frm.events.call_step(this.frm, "propose_determination"),
			},
			{
				label: __("Apply Determination"),
				onclick: () =>
					this.frm.events.confirm_step(this.frm, "apply_determination", "determination", "apply"),
			},
		]);
		this._embed(container, "determination");
	}

	_render_step_overview(container) {
		this._step_header(
			container,
			__("Overview"),
			__("Generate a printable summary of the resulting VAT configuration.")
		);
		this._action_bar(container, [
			{
				label: __("Generate Overview"),
				primary: true,
				onclick: () => this.frm.events.generate_overview(this.frm),
			},
			{
				label: __("Print Overview"),
				onclick: () => this.frm.events.print_overview(this.frm),
			},
		]);
		this._embed(container, "overview_html");
	}

	// --- Helpers -------------------------------------------------------------

	_render_analysis_summary(container) {
		let summary = "";
		if (this.frm.doc.analysis_results) {
			try {
				summary = JSON.parse(this.frm.doc.analysis_results).summary_html || "";
			} catch (error) {
				summary = "";
			}
		}
		if (!summary) {
			summary = `<p class="dk-muted">${__(
				"Run the analysis to get an overview of your current tax configuration."
			)}</p>`;
		}
		const field = this.frm.get_field("analysis_summary_html");
		if (field) {
			field.$wrapper.html(summary);
		}
		this._embed(container, "analysis_summary_html");
	}

	_embed(container, fieldname) {
		const field = this.frm.fields_dict[fieldname];
		if (!field) {
			return;
		}
		$(container).append(field.$wrapper);
		field.$wrapper.show();
		if (field.refresh) {
			field.refresh();
		}
	}

	// @dokos: façade buttons (solid for the step's primary action, subtle otherwise)
	_action_bar(container, actions) {
		const $bar = $('<div class="vat-action-bar"></div>');
		actions.forEach((action) => {
			$bar.append(
				erpnext.dokos.ui.button({
					label: action.label,
					variant: action.primary ? "solid" : "subtle",
					onclick: action.onclick,
				})
			);
		});
		container.appendChild($bar[0]);
	}

	_section(container, title, build) {
		const section = document.createElement("div");
		section.className = "vat-step-section";
		const title_el = document.createElement("p");
		title_el.className = "vat-step-section-title dk-sh__title"; // @dokos
		title_el.textContent = title;
		section.appendChild(title_el);
		build(section);
		container.appendChild(section);
	}

	// @dokos: dk-sh title
	_step_header(container, title, subtitle) {
		const header = document.createElement("div");
		header.className = "vat-step-header";
		header.innerHTML = `
			<h4 class="vat-step-title dk-sh__title">${title}</h4>
			${subtitle ? `<p class="vat-step-subtitle">${subtitle}</p>` : ""}
		`;
		container.appendChild(header);
	}
}
