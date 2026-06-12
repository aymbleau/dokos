// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("France VAT Migration Tool", {
	setup(frm) {
		frappe.realtime.on("france_vat_migration_progress", (data) => {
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
		frm.trigger("render_analysis_summary");
		frm.trigger("make_dashboard");

		frm.page.set_primary_action(__("Run Analysis"), () => {
			frm.events.call_step(frm, "run_analysis", __("Analyzing the current configuration..."));
		});

		frm.add_custom_button(
			__("Propose Tax Categories"),
			() => frm.events.call_step(frm, "propose_tax_categories"),
			__("1. Tax Categories")
		);
		frm.add_custom_button(
			__("Create Tax Categories"),
			() => frm.events.confirm_step(frm, "apply_tax_categories", "tax_categories", "create"),
			__("1. Tax Categories")
		);

		frm.add_custom_button(
			__("Propose Country Mappings"),
			() => frm.events.call_step(frm, "propose_country_mappings"),
			__("2. Countries & Parties")
		);
		frm.add_custom_button(
			__("Set Country Defaults"),
			() => frm.events.confirm_step(frm, "apply_country_mappings", "country_mappings", "apply"),
			__("2. Countries & Parties")
		);
		frm.add_custom_button(
			__("Assign to Customers, Suppliers and Addresses"),
			() => {
				frappe.confirm(
					__(
						"The tax category will be assigned in the background to all customers, suppliers and addresses based on their country and group. Continue?"
					),
					() => frm.events.call_step(frm, "apply_party_assignments")
				);
			},
			__("2. Countries & Parties")
		);

		frm.add_custom_button(
			__("Propose Item Tax Templates"),
			() => frm.events.call_step(frm, "propose_item_taxes"),
			__("3. Item Taxes")
		);
		frm.add_custom_button(
			__("Create Item Tax Templates"),
			() => frm.events.confirm_step(frm, "apply_item_tax_templates", "item_tax_templates", "create"),
			__("3. Item Taxes")
		);
		frm.add_custom_button(
			__("Propose Item Group Taxes"),
			() => frm.events.call_step(frm, "propose_item_group_taxes"),
			__("3. Item Taxes")
		);
		frm.add_custom_button(
			__("Apply Item Group Taxes"),
			() => frm.events.confirm_step(frm, "apply_item_group_taxes", "item_group_taxes", "apply"),
			__("3. Item Taxes")
		);

		frm.add_custom_button(
			__("Propose Tax Rules"),
			() => frm.events.call_step(frm, "propose_tax_rules"),
			__("4. Tax Rules")
		);
		frm.add_custom_button(
			__("Create Tax Rules"),
			() => frm.events.confirm_step(frm, "apply_tax_rules", "tax_rules", "apply"),
			__("4. Tax Rules")
		);

		frm.add_custom_button(
			__("Generate Overview"),
			() => frm.events.generate_overview(frm),
			__("5. Overview")
		);
		frm.add_custom_button(__("Print Overview"), () => frm.events.print_overview(frm), __("5. Overview"));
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

	render_analysis_summary(frm) {
		const field = frm.get_field("analysis_summary_html");
		if (!field) {
			return;
		}
		let summary = "";
		if (frm.doc.analysis_results) {
			try {
				summary = JSON.parse(frm.doc.analysis_results).summary_html || "";
			} catch (error) {
				summary = "";
			}
		}
		if (!summary) {
			summary = `<p class="text-muted">${__(
				"Run the analysis to get an overview of your current tax configuration."
			)}</p>`;
		}
		field.$wrapper.html(summary);
	},

	make_dashboard(frm) {
		const counters = (frm.doc.__onload && frm.doc.__onload.status_counters) || {};
		const steps = [
			["tax_categories", __("Tax Categories")],
			["country_mappings", __("Country Mappings")],
			["item_tax_templates", __("Item Tax Templates")],
			["item_group_taxes", __("Item Group Taxes")],
			["tax_rules", __("Tax Rules")],
		];
		const badges = steps
			.map(([key, label]) => {
				const counter = counters[key] || { total: 0, done: 0 };
				const color =
					counter.total && counter.done === counter.total
						? "green"
						: counter.done
						? "orange"
						: "gray";
				return `<span class="indicator-pill ${color}" style="margin-right: 8px;">
					${label}: ${counter.done}/${counter.total}
				</span>`;
			})
			.join("");

		frm.dashboard.reset();
		frm.dashboard.add_section(`<div style="padding: 8px 0;">${badges}</div>`, __("Migration Progress"));
		frm.dashboard.show();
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
					frm.scroll_to_field("overview_html");
				}
			},
		});
	},

	print_overview(frm) {
		const render = () => {
			const blob = new Blob([frm.overview_content], { type: "text/html" });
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
