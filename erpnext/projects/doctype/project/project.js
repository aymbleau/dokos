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
		}
		frm.trigger("set_custom_buttons");

		// the Tasks tab holds only this field, so hiding it hides the tab, as for the Gantt and Kanban views
		frm.toggle_display("tasks_html", frappe.model.can_read("Task"));

		// the Tasks list is (re)built only once its tab is shown for this document
		frm.tasks_list = null;
		frm.trigger("load_tasks_tab");
	},

	on_tab_change: function (frm) {
		frm.trigger("load_tasks_tab");
	},

	load_tasks_tab: function (frm) {
		const active_tab = frm.get_active_tab && frm.get_active_tab();
		if (active_tab?.df?.fieldname !== "tasks_tab" || !frappe.model.can_read("Task")) return;

		if (frm.tasks_list) {
			// reload on every visit so tasks changed elsewhere show up
			frm.tasks_list.then((list) => list && list.refresh());
		} else {
			frm.tasks_list = frm.events.render_tasks(frm);
		}
	},

	render_tasks: function (frm) {
		const $wrapper = frm.get_field("tasks_html").$wrapper.empty();
		if (frm.is_new()) {
			$wrapper.html(
				`<p class="text-muted">${__("Save the Project first to add and view its Tasks.")}</p>`
			);
			return Promise.resolve();
		}

		const project = frm.doc.name;
		// loading Task's meta also loads task_list.js, whose indicators the Status column reuses
		const pending = Promise.all([
			frappe.require("embedded_list.bundle.js"),
			frappe.model.with_doctype("Task"),
		]).then(() => {
			// a refresh while loading starts over with a list of its own
			if (frm.tasks_list !== pending) return;

			const list = new frappe.ui.EmbeddedList({
				wrapper: $wrapper,
				get_page: ({ start, page_length, txt }) => {
					const args = {
						fields: [
							"name",
							"subject",
							"status",
							"priority",
							"_assign",
							"exp_start_date",
							"exp_end_date",
							"progress",
						],
						filters: { project },
						order_by: "creation asc",
						start,
						limit: page_length,
					};
					if (txt) {
						args.or_filters = [
							["subject", "like", `%${txt}%`],
							["name", "like", `%${txt}%`],
						];
					}
					return frappe.db.get_list("Task", args);
				},
				empty_message: __("No Tasks in this Project yet."),
				add_button: frappe.model.can_create("Task") && {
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
					{ label: __("Task Name"), fieldname: "subject" },
					{
						label: __("Status"),
						render: (row) => {
							if (!row.status) return "";
							// the Task list gives no colour for statuses missing from its map, e.g. ones
							// added through Customize Form
							const [label, color] = frappe.get_indicator(row, "Task") || [];
							return frappe.ui.badge.html({
								label: label || __(row.status),
								// badge knows "darkgrey" but not the list view's "dark grey"
								theme: (color || "gray").replace(" ", ""),
							});
						},
					},
					{ label: __("Priority"), render: (row) => __(row.priority || "") },
					{
						label: __("Start Date"),
						render: (row) => frappe.datetime.str_to_user(row.exp_start_date, false, true),
					},
					{
						label: __("End Date"),
						render: (row) => frappe.datetime.str_to_user(row.exp_end_date, false, true),
					},
					{
						label: __("Progress"),
						align: "right",
						render: (row) => frappe.format(flt(row.progress), { fieldtype: "Percent" }),
					},
					{
						label: __("Assigned To"),
						render: (row) =>
							frappe
								.avatar_group(JSON.parse(row._assign || "[]"), 3, {
									align: "left",
									overlap: true,
									action_icon: "plus",
								})
								.prop("outerHTML"),
					},
				],
			});

			// cells are rendered as HTML, so avatar_group's own handler for "+" is lost; bound here instead
			$wrapper.off(".project_tasks").on("click.project_tasks", ".avatar-group", (e) => {
				// the avatars only show their user's name on hover, rather than opening the task
				e.stopPropagation();
				if (!$(e.target).closest(".avatar-action").length) return;

				const row = list.data[$(e.currentTarget).closest("tr").attr("data-row-idx")];
				frm.events.assign_task(frm, row, () => list.refresh());
			});

			list.refresh();
			return list;
		});
		return pending;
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
							.then((r) => {
								frappe.set_route("List", "Task", "Kanban", r.message);
							});
					},
					__("View")
				);
			}
		}
	},

	assign_task: function (frm, task, after_assign) {
		const assign_to = new frappe.ui.form.AssignToDialog({
			method: "frappe.desk.form.assign_to.add",
			doctype: "Task",
			docname: task.name,
			callback: after_assign,
		});
		// set from the form when assigning from a document; here there is only the row
		assign_to.dialog.set_value("description", task.subject);
		assign_to.dialog.show();
	},

	update_costing_and_billing: function (frm) {
		frappe.call({
			method: "erpnext.projects.doctype.project.project.update_costing_and_billing",
			args: { project: frm.doc.name },
			freeze: true,
			freeze_message: __("Updating Costing and Billing fields against this Project..."),
			callback: function (r) {
				if (r && !r.exc) {
					frappe.msgprint(__("Costing and Billing fields has been updated"));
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
			primary_action: function (values) {
				frm.events.set_status(frm, values.status);
				dialog.hide();
			},
			primary_action_label: __("Set Project Status"),
		});
		return dialog;
	},

	create_duplicate: function (frm) {
		frappe.prompt(
			{ fieldname: "project_name", fieldtype: "Data", label: __("Project Name"), reqd: 1 },
			(values) => {
				frappe
					.xcall("erpnext.projects.doctype.project.project.create_duplicate_project", {
						prev_doc: frm.doc,
						project_name: values.project_name,
					})
					// the new project is named by its naming series, so find it by its (unique) Project Name
					.then(() => frappe.db.get_value("Project", { project_name: values.project_name }, "name"))
					.then(({ message }) => {
						frappe.set_route("Form", "Project", message.name);
						frappe.show_alert(__("Duplicate project has been created"));
					});
			},
			__("Duplicate Project with Tasks"),
			__("Create")
		);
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
				label: __("Expected Margin"), // @dokos
				fieldname: "expected_margin",
				category: __("Profitability"),
				signed: true,
			},
			{
				label: __("Expected Margin %"), // @dokos
				fieldname: "expected_margin_percentage",
				category: __("Profitability"),
				signed: true,
				percent: true,
			},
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

// @dokos: the estimated cost is the total of the cost estimate, when it has rows
frappe.ui.form.on("Project Cost Estimate", {
	estimated_amount(frm) {
		set_estimated_costing(frm);
	},
	cost_estimate_remove(frm) {
		set_estimated_costing(frm);
	},
});

// @dokos: estimated, actual and committed cost by cost type, computed by Project.get_cost_by_type()
function render_cost_by_type(frm) {
	const rows = frm.doc.__onload?.cost_by_type || [];
	const $wrapper = frm.fields_dict.cost_by_type_html.$wrapper;
	frm.toggle_display("cost_by_type_html", rows.length > 0);
	if (!rows.length) {
		$wrapper.empty();
		return;
	}

	const currency = erpnext.get_currency(frm.doc.company);
	const money = (value) => format_currency(value, currency);
	const hours = (value) => (value ? format_number(value, null, 2) : "");
	const cell = (value, tone) => `<td class="text-right${tone ? ` text-${tone}` : ""}">${value}</td>`;

	const body = rows
		.map((row) => {
			// the variance includes the committed cost: what is ordered will be spent
			const variance = flt(row.actual_amount) + flt(row.committed_amount) - flt(row.estimated_amount);
			return `<tr>
				<td>${__(row.cost_type)}</td>
				${cell(hours(row.estimated_hours))}
				${cell(hours(row.actual_hours))}
				${cell(money(row.estimated_amount))}
				${cell(money(row.actual_amount))}
				${cell(money(row.committed_amount))}
				${cell(money(variance), variance > 0 ? "danger" : null)}
			</tr>`;
		})
		.join("");

	$wrapper.html(`<table class="table table-bordered table-condensed">
		<thead><tr>
			<th>${__("Cost Type")}</th>
			<th class="text-right">${__("Estimated Hours")}</th>
			<th class="text-right">${__("Actual Hours")}</th>
			<th class="text-right">${__("Estimated Amount")}</th>
			<th class="text-right">${__("Actual Amount")}</th>
			<th class="text-right">${__("Committed Amount")}</th>
			<th class="text-right">${__("Variance")}</th>
		</tr></thead>
		<tbody>${body}</tbody>
	</table>`);
}

function set_estimated_costing(frm) {
	const rows = frm.doc.cost_estimate || [];
	if (!rows.length) return;
	frm.set_value(
		"estimated_costing",
		rows.reduce((total, row) => total + flt(row.estimated_amount), 0)
	);
}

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
