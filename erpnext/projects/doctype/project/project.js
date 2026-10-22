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
		frm.tasks_sort ??= { sort_by: "creation", sort_order: "asc" };
		// loading Task's meta also loads task_list.js, whose indicators the Status column reuses
		const pending = Promise.all([
			frappe.require("embedded_list.bundle.js"),
			frappe.model.with_doctype("Task"),
		]).then(() => {
			// a refresh while loading starts over with a list of its own
			if (frm.tasks_list !== pending) return;

			const can_edit = frappe.model.can_write("Task");
			const editable = (field, html) => (can_edit ? frm.events.inline_edit_html(field, html) : html);
			const list = new frappe.ui.EmbeddedList({
				wrapper: $wrapper,
				get_page: ({ start, page_length, txt }) =>
					frappe.xcall("erpnext.projects.doctype.project.project.get_project_tasks", {
						project,
						...frm.tasks_sort,
						start,
						page_length,
						txt,
					}),
				empty_message: __("No Tasks in this Project yet."),
				add_button: frappe.model.can_create("Task") && {
					label: __("Add Task"),
					action: () => frm.events.create_task(frm),
				},
				on_row_click: (row) => frappe.set_route("Form", "Task", row.name),
				columns: [
					{ label: __("Task Name"), fieldname: "subject" },
					{
						label: __("Status"),
						fieldname: "status",
						render: (row) => {
							if (!row.status) return "";
							// the Task list gives no colour for statuses missing from its map, e.g. ones
							// added through Customize Form
							const [label, color] = frappe.get_indicator(row, "Task") || [];
							const badge = frappe.ui.badge.html({
								label: label || __(row.status),
								// badge knows "darkgrey" but not the list view's "dark grey"
								theme: (color || "gray").replace(" ", ""),
							});
							return editable("status", badge);
						},
					},
					{
						label: __("Priority"),
						fieldname: "priority",
						render: (row) => editable("priority", erpnext.utils.task_priority_html(row.priority)),
					},
					{
						label: __("Start Date"),
						fieldname: "exp_start_date",
						render: (row) => frappe.datetime.str_to_user(row.exp_start_date, false, true),
					},
					{
						label: __("End Date"),
						fieldname: "exp_end_date",
						render: (row) => frappe.datetime.str_to_user(row.exp_end_date, false, true),
					},
					{
						label: __("Progress"),
						fieldname: "progress",
						align: "right",
						render: (row) => frappe.format(flt(row.progress), { fieldtype: "Percent" }),
					},
					{
						label: __("Assigned To"),
						render: (row) =>
							frappe.ui.avatar_group.html({
								avatars: JSON.parse(row._assign || "[]").map((user) => {
									const { fullname, image } = frappe.user_info(user);
									return { label: fullname, image };
								}),
								max: 3,
								size: "sm",
								add: { title: __("Assign") },
							}),
					},
				],
			});

			const $actions = $wrapper.find(".embedded-list-header-actions");
			new frappe.ui.SortSelector({
				parent: $actions,
				doctype: "Task",
				args: {
					sort_by: frm.tasks_sort.sort_by,
					sort_order: frm.tasks_sort.sort_order,
					options: [
						{ fieldname: "creation", label: __("Created On") },
						{ fieldname: "modified", label: __("Last Updated On") },
						...list.columns
							.filter((column) => column.fieldname)
							.map(({ fieldname, label }) => ({ fieldname, label })),
					],
				},
				onchange: (sort_by, sort_order) => {
					frm.tasks_sort = { sort_by, sort_order };
					list.refresh();
				},
			}).wrapper.insertAfter($actions.find("[data-action='search']"));

			$wrapper.off(".project_tasks").on("click.project_tasks", ".task-inline-edit", (e) => {
				e.stopPropagation();
				const button = e.currentTarget;
				if ($(button).data("dropdown")) return;

				const row = list.data[$(button).closest("tr").attr("data-row-idx")];
				const field = button.dataset.field;
				const dropdown = new frappe.ui.Dropdown({
					trigger: button,
					options: () =>
						frm.events.task_field_options(frm, row, field, () =>
							frm.events.reload_task_rows(list)
						),
				});
				$(button).data("dropdown", dropdown);
				dropdown.open();
			});

			// cells are HTML, so the group's add button has no handler of its own
			$wrapper.on("click.project_tasks", ".es-avatar-group", (e) => {
				// the avatars only show their user's name on hover, rather than opening the task
				e.stopPropagation();
				if (!$(e.target).closest(".es-avatar-group__add").length) return;

				const row = list.data[$(e.currentTarget).closest("tr").attr("data-row-idx")];
				frm.events.assign_task(frm, row, () => frm.events.reload_task_rows(list));
			});

			list.refresh();
			return list;
		});
		return pending;
	},

	inline_edit_html: function (field, html) {
		const caret = frappe.utils.icon("chevron-down", "xs", "", "", "ml-1 text-ink-gray-4", true);
		return `<button type="button" class="btn-reset inline-flex items-center rounded task-inline-edit"
			data-field="${field}" title="${__("Change")}">${html}${caret}</button>`;
	},

	// Overdue and Template are set by the system, so they aren't offered
	task_field_options: function (frm, task, field, after) {
		const options = frappe.meta.get_docfield("Task", field).options.split("\n");
		const choices =
			field === "status"
				? options.filter((value) => !["Overdue", "Template"].includes(value))
				: options.slice().reverse();
		const icons = ["Urgent", "High", "Medium", "Low"];
		return choices.map((value) => ({
			label: __(value),
			icon: field === "priority" && icons.includes(value) ? `priority-${value.toLowerCase()}` : null,
			selected: task[field] === value,
			onclick: () => task[field] !== value && frm.events.update_task(frm, task, field, value, after),
		}));
	},

	update_task: function (frm, task, field, value, after) {
		const save = () =>
			frappe.db.set_value("Task", task.name, field, value).then(() => {
				after();
				frm.events.refresh_project_progress(frm);
			});
		if (field === "status" && value === "Cancelled") {
			frappe.confirm(__("Cancel task {0}?", [frappe.utils.escape_html(task.subject)]), save);
		} else {
			save();
		}
	},

	// EmbeddedList can't reload what it has loaded, so the page is widened for one request; reloads are
	// queued because they share that page size. Load More waits, as it would read the next page in the
	// new order while the rows shown are still in the old one; the redraw brings the button back
	reload_task_rows: function (list) {
		const disable_load_more = () =>
			list.$wrapper.find("[data-action='load-more']").prop("disabled", true);
		const reload = () => {
			disable_load_more();
			const page_size = list.page_size;
			list.page_size = Math.max(page_size, list.data.length);
			return list.load_page(0).finally(() => (list.page_size = page_size));
		};
		disable_load_more();
		const previous = list.task_reload || Promise.resolve();
		list.task_reload = previous.then(reload, reload);
		return list.task_reload;
	},

	// a task save leaves the project's modified as it was, so it isn't read back and the conflict check holds
	refresh_project_progress: function (frm) {
		const fields = ["percent_complete", "status"];
		const project = frm.doc.name;
		return frappe.db.get_value("Project", project, fields).then(({ message }) => {
			// the form is reused for the next Project opened, so a late reply may belong to another one
			if (frm.doc.name !== project) return;
			if (!frm.is_dirty()) {
				Object.assign(frm.doc, message);
				frm.refresh_fields(fields);
				frm.refresh_header();
			}
			frm.project_overview?.refresh();
		});
	},

	create_task: function (frm) {
		frappe.model.with_doctype("Task", () => {
			const task = frappe.model.get_new_doc("Task");
			task.project = frm.doc.name;
			frappe.ui.form.make_quick_entry("Task", () => frm.reload_doc(), null, task);
		});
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
