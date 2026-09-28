// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.provide("erpnext.ui");

frappe.ui.form.on("Project", {
	setup(frm) {
		frm.make_methods = {
			Timesheet: () => {
				open_form(frm, "Timesheet", "Timesheet Detail", "time_logs");
			},
			"Purchase Order": () => {
				open_form(frm, "Purchase Order", "Purchase Order Item", "items");
			},
			"Purchase Receipt": () => {
				open_form(frm, "Purchase Receipt", "Purchase Receipt Item", "items");
			},
			"Purchase Invoice": () => {
				open_form(frm, "Purchase Invoice", "Purchase Invoice Item", "items");
			},
		};
	},
	onload: function (frm) {
		const so = frm.get_docfield("sales_order");
		so.get_route_options_for_new_doc = () => {
			if (frm.is_new()) return {};
			return {
				customer: frm.doc.customer,
				project_name: frm.doc.name,
			};
		};

		frm.set_query("user", "users", function () {
			return {
				query: "erpnext.projects.doctype.project.project.get_users_for_project",
			};
		});

		frm.set_query("department", function (doc) {
			return {
				filters: {
					company: doc.company,
				},
			};
		});

		// sales order
		frm.set_query("sales_order", function () {
			var filters = {
				project: ["in", frm.doc.__islocal ? [""] : [frm.doc.name, ""]],
				company: frm.doc.company,
			};

			if (frm.doc.customer) {
				filters["customer"] = frm.doc.customer;
			}

			return {
				filters: filters,
			};
		});

		frm.set_query("cost_center", () => {
			return {
				filters: {
					company: frm.doc.company,
				},
			};
		});

		frm.set_query("customer", () => {
			return {
				filters: {
					disabled: 0,
				},
			};
		});

		frm.set_query("project_template", () => {
			return {
				filters: {
					disabled: 0,
				},
			};
		});
	},

	refresh: function (frm) {
		frm.web_link && frm.web_link.closest(".user-action-row").remove();

		if (!frm.doc.__islocal) {
			frm.add_web_link("/projects?project=" + encodeURIComponent(frm.doc.name));

			frm.trigger("show_dashboard");
		}
		frm.trigger("set_custom_buttons");
		frm.trigger("render_tasks");
	},

	render_tasks: function (frm) {
		const $wrapper = frm.get_field("tasks_html").$wrapper.empty();
		if (frm.is_new()) {
			$wrapper.html(
				`<p class="text-muted">${__("Save the Project first to add and view its Tasks.")}</p>`
			);
			return;
		}

		// loading Task's meta also loads task_list.js, whose indicators the Status column reuses
		Promise.all([frappe.require("embedded_list.bundle.js"), frappe.model.with_doctype("Task")]).then(
			() => {
				const list = new frappe.ui.EmbeddedList({
					wrapper: $wrapper,
					doctype: "Task",
					filters: { project: frm.doc.name },
					fields: [
						"name",
						"subject",
						"status",
						"priority",
						"_assign",
						"exp_start_date",
						"exp_end_date",
						"progress",
						"parent_task",
					],
					order_by: "creation asc",
					empty_message: __("No Tasks in this Project yet."),
					add_button: {
						label: __("Add Task"),
						action: () => {
							frappe.model.with_doctype("Task", () => {
								const task = frappe.model.get_new_doc("Task");
								task.project = frm.doc.name;
								// % Complete and status are recomputed on the server when a task changes
								frappe.ui.form.make_quick_entry("Task", () => frm.reload_doc(), null, task);
							});
						},
					},
					on_row_click: (row) => frappe.set_route("Form", "Task", row.name),
					columns: [
						{ label: __("Subject"), fieldname: "subject" },
						{
							label: __("Status"),
							render: (row) => {
								const [label, color] = frappe.get_indicator(row, "Task") || [
									__(row.status),
									"gray",
								];
								// badge knows "darkgrey" but not the list view's "dark grey"
								return frappe.ui.badge.html({ label, theme: color.replace(" ", "") });
							},
						},
						{ label: __("Priority"), render: (row) => __(row.priority || "") },
						{
							label: __("Assigned To"),
							render: (row) => {
								const users = JSON.parse(row._assign || "[]");
								if (!users.length) return "";
								return frappe
									.avatar_group(users, 3, { align: "left", overlap: true })
									.prop("outerHTML");
							},
						},
						{
							label: __("Expected Dates"),
							render: (row) => {
								const start = frappe.datetime.str_to_user(row.exp_start_date, false, true);
								const end = frappe.datetime.str_to_user(row.exp_end_date, false, true);
								if (!start && !end) return "";
								return `${start || "…"} → ${end || "…"}`;
							},
						},
						{
							label: __("Progress"),
							render: (row) =>
								frappe.ui.progress.html({ value: flt(row.progress), hint: true }),
						},
						{
							label: __("Parent Task"),
							type: "link",
							fieldname: "parent_task",
							route: (row) => ["Form", "Task", row.parent_task],
						},
					],
				});
				list.refresh();
			}
		);
	},

	set_custom_buttons: function (frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(
				__("Duplicate Project with Tasks"),
				() => {
					frm.events.create_duplicate(frm);
				},
				__("Actions")
			);

			frm.add_custom_button(
				__("Update Costing and Billing"),
				() => {
					frm.events.update_costing_and_billing(frm);
				},
				__("Actions")
			);

			frm.trigger("set_project_status_button");

			frm.trigger("set_project_status_button");

			if (frappe.model.can_read("Task")) {
				frm.add_custom_button(
					__("Gantt Chart"),
					function () {
						frappe.route_options = {
							project: frm.doc.name,
						};
						frappe.set_route("List", "Task", "Gantt");
					},
					__("View")
				);

				frm.add_custom_button(
					__("Kanban Board"),
					() => {
						frappe
							.call(
								"erpnext.projects.doctype.project.project.create_kanban_board_if_not_exists",
								{
									project: frm.doc.name,
								}
							)
							.then(() => {
								frappe.set_route("List", "Task", "Kanban", frm.doc.project_name);
							});
					},
					__("View")
				);
			}
		}
	},

	update_costing_and_billing: function (frm) {
		frappe.call({
			method: "erpnext.projects.doctype.project.project.update_costing_and_billing",
			args: { project: frm.doc.name },
			freeze: true,
			freeze_message: __("Updating Costing and Billing fields against this Project..."),
			callback: function (r) {
				if (r && !r.exc) {
					frappe.msgprint(__("Costing and Billing fields have been updated"));
					frm.refresh();
				}
			},
		});
	},

	set_project_status_button: function (frm) {
		frm.add_custom_button(
			__("Set Project Status"),
			() => frm.events.get_project_status_dialog(frm).show(),
			__("Actions")
		);
	},

	get_project_status_dialog: function (frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Set Project Status"),
			fields: [
				{
					fieldname: "status",
					fieldtype: "Select",
					label: "Status",
					reqd: 1,
					options: "Completed\nCancelled",
				},
			],
			primary_action: function () {
				frm.events.set_status(frm, dialog.get_values().status);
				dialog.hide();
			},
			primary_action_label: __("Set Project Status"),
		});
		return dialog;
	},

	create_duplicate: function (frm) {
		return new Promise((resolve) => {
			frappe.prompt("Project Name", (data) => {
				frappe
					.xcall("erpnext.projects.doctype.project.project.create_duplicate_project", {
						prev_doc: frm.doc,
						project_name: data.value,
					})
					.then(() => {
						frappe.set_route("Form", "Project", data.value);
						frappe.show_alert(__("Duplicate project has been created"));
					});
				resolve();
			});
		});
	},

	set_status: function (frm, status) {
		frappe.confirm(__("Set Project and all Tasks to status {0}?", [__(status).bold()]), () => {
			frappe
				.xcall("erpnext.projects.doctype.project.project.set_project_status", {
					project: frm.doc.name,
					status: status,
				})
				.then(() => {
					frm.reload_doc();
				});
		});
	},

	show_dashboard: function (frm) {
		// @dokos
		if (frm.doc.__onload.activity_summary.length) {
			const hours = frm.doc.__onload.activity_summary.map((d) => {
				return d.total_hours;
			});
			const max_count = Math.max.apply(null, hours);
			const sum = hours.reduce((a, b) => {
				return a + b;
			}, 0);
			const section = frm.dashboard.add_section(
				frappe.render_template("project_dashboard", {
					data: frm.doc.__onload.activity_summary,
					max_count: max_count,
					sum: sum,
				})
			);

			section.on("click", ".time-sheet-link", function () {
				const activity_type = $(this).attr("data-activity_type");
				frappe.set_route("List", "Timesheet", {
					activity_type: activity_type,
					project: frm.doc.name,
					status: ["!=", "Cancelled"],
				});
			});
		}
	},

	collect_progress: function (frm) {
		if (frm.doc.collect_progress && !frm.doc.subject) {
			frm.set_value("subject", __("For project - {0}, update your status", [frm.doc.project_name]));
		}
	},

	setup_project_ui: async function (frm) {
		if (frm.is_new()) {
			return;
		}

		await frappe.require("project.bundle.js");
		const wrapper = frm.get_field("tasks_html").$wrapper[0];
		frm.task_manager = new erpnext.ui.project_task_manager({
			wrapper: wrapper,
			frm: frm,
		});
	},

	render_financial_cards(frm) {
		frm.dashboard.stats_area_row.empty();

		const kpis = [
			// Revenue Category
			{
				label: __("Sales Amount"),
				fieldname: "total_sales_amount",
				category: __("Revenue"),
				link_doctype: "Sales Order",
			},
			{
				label: __("Billed Amount"),
				fieldname: "total_billed_amount",
				category: __("Revenue"),
				link_doctype: "Sales Invoice",
			},
			{
				label: __("Billable Amount"),
				fieldname: "total_billable_amount",
				category: __("Revenue"),
				link_doctype: "Timesheet",
			},

			// Costs Category
			{
				label: __("Estimated Cost"),
				fieldname: "estimated_costing",
				category: __("Costs"),
			},
			{
				label: __("Purchase Cost"),
				fieldname: "total_purchase_cost",
				category: __("Costs"),
				link_doctype: "Purchase Invoice",
			},
			{
				label: __("Timesheet Cost"),
				fieldname: "total_costing_amount",
				category: __("Costs"),
				link_doctype: "Timesheet",
			},
			{
				label: __("Material Cost"),
				fieldname: "total_consumed_material_cost",
				category: __("Costs"),
				link_doctype: "Stock Entry",
			},
			{
				label: __("Expense Claims"),
				fieldname: "total_expense_claim",
				category: __("Costs"),
				link_doctype: "Expense Claim",
			},

			// Profitability Category
			{
				label: __("Gross Margin"),
				fieldname: "gross_margin",
				category: __("Profitability"),
				signed: true, // @dokos
			},
			{
				label: __("Margin %"),
				fieldname: "per_gross_margin",
				category: __("Profitability"),
				signed: true, // @dokos
				percent: true, // @dokos
			},
		];

		// @dokos: dk-sh title + dk-stat tiles; colour only on the value (a negative margin turns
		// red). Amounts are formatted in the company currency with its number-format precision
		// (not the 3-decimal float precision the generic formatter fell back to).
		const currency = erpnext.get_currency(frm.doc.company);
		const format_kpi = (kpi, value) =>
			kpi.percent
				? erpnext.dokos.ui.format_percent(value)
				: erpnext.dokos.ui.format_money(value, currency);
		const categories = [...new Set(kpis.map((item) => item.category))];

		categories.forEach((cat) => {
			const $category = $('<div class="kpi-category-container"></div>');
			const $grid = $('<div class="dk-stat-grid"></div>');

			kpis.filter((k) => k.category === cat).forEach((kpi) => {
				const value = flt(frm.doc[kpi.fieldname]);
				const $stat = erpnext.dokos.ui.stat({
					label: kpi.label,
					value: format_kpi(kpi, value),
					tone: kpi.signed && value < 0 ? "red" : null,
				});

				if (kpi.link_doctype) {
					$stat
						.addClass("is-clickable")
						.attr({ role: "link", tabindex: 0 })
						.on("click keydown", (e) => {
							if (e.type === "keydown" && e.key !== "Enter") return;
							frappe.set_route("List", kpi.link_doctype, { project: frm.doc.name });
						});
				}
				$grid.append($stat);
			});

			$category.append(erpnext.dokos.ui.section_header({ title: cat }), $grid);
			frm.dashboard.stats_area_row.append($category);
		});

		if (kpis.length > 0) {
			frm.dashboard.stats_area.show();
			frm.dashboard.show();
		}
	},
});

function open_form(frm, doctype, child_doctype, parentfield) {
	frappe.model.with_doctype(doctype, () => {
		let new_doc = frappe.model.get_new_doc(doctype);

		// add a new row and set the project
		let new_child_doc = frappe.model.get_new_doc(child_doctype);
		new_child_doc.project = frm.doc.name;
		new_child_doc.parent = new_doc.name;
		new_child_doc.parentfield = parentfield;
		new_child_doc.parenttype = doctype;
		new_doc[parentfield] = [new_child_doc];
		new_doc.project = frm.doc.name;
		if (frm.doc.company) {
			new_doc.company = frm.doc.company;
		}

		frappe.ui.form.make_quick_entry(doctype, null, null, new_doc);
	});
}
