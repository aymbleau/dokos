frappe.provide("erpnext.project");

erpnext.ui.project_task_manager = class ProjectTaskManager {
	constructor(opts) {
		this.wrapper = opts.wrapper;
		this.frm = opts.frm;
		this.tasks = [];
		this.view_mode = "list"; // Default view
		this.gantt = null;
		this.init();
	}

	async init() {
		this.setup_layout();
		await frappe.require([
			"assets/frappe/node_modules/frappe-gantt/dist/frappe-gantt.css",
			"assets/frappe/node_modules/frappe-gantt/dist/frappe-gantt.umd.js",
		]);
		await this.refresh();
	}

	// @dokos: façade segmented control (List / Gantt) and solid "Add Task" button
	setup_layout() {
		this.wrapper.innerHTML = `
			<div class="task-manager-controls dk-sh">
				<div class="view-switcher hide"></div>
				<div class="actions-area dk-sh__actions">
					${erpnext.dokos.ui.button.html({
						label: __("Add Task"),
						icon: "plus",
						variant: "solid",
						css_class: "btn-add-task",
					})}
				</div>
			</div>
			<div class="task-manager-content"></div>
			<div id="gantt-container" class="hide">
				<svg id="gantt-canvas"></svg>
			</div>
		`;

		this.content_area = this.wrapper.querySelector(".task-manager-content");
		this.gantt_container = this.wrapper.querySelector("#gantt-container");
		this.switcher = this.wrapper.querySelector(".view-switcher");

		const $tabs = erpnext.dokos.ui.tab_buttons({
			label: __("View"),
			options: [
				{ label: __("List"), value: "list", css_class: "btn-view-list" },
				{ label: __("Gantt"), value: "gantt", css_class: "btn-view-gantt" },
			],
			value: this.view_mode,
			on_change: (mode) => this.switch_view(mode),
		});
		this.view_tabs = $tabs.data("es-tab-buttons");
		$(this.switcher).append($tabs);

		this.wrapper.querySelector(".btn-add-task").onclick = () => this.open_quick_entry();
	}

	// @dokos: the segmented control tracks the mode (silently when switched from code)
	switch_view(mode) {
		this.view_mode = mode;
		if (this.view_tabs && this.view_tabs.get_value() !== mode) {
			this.view_tabs.set_value(mode, { silent: true });
		}

		if (mode === "list") {
			this.gantt_container.classList.add("hide");
			this.content_area.classList.remove("hide");
			this.render_list();
		} else {
			this.content_area.classList.add("hide");
			this.gantt_container.classList.remove("hide");
			this.render_gantt();
		}
	}

	async refresh() {
		await this.fetch_tasks();

		// UX Logic: Toggle visibility of the switcher based on task count
		if (this.tasks.length > 0) {
			this.switcher.classList.remove("hide");
		} else {
			this.switcher.classList.add("hide");
			this.switch_view("list"); // Force list if empty
		}

		this.view_mode === "list" ? this.render_list() : this.render_gantt();
	}

	async fetch_tasks() {
		this.tasks = await frappe.db.get_list("Task", {
			fields: [
				"name",
				"subject",
				"status",
				"progress",
				"exp_start_date",
				"exp_end_date",
				"parent_task",
				"is_group",
				"lft",
				"rgt",
				"depends_on_tasks",
			],
			filters: { project: this.frm.doc.name },
			order_by: "lft asc",
		});
	}

	open_quick_entry(parentId = null) {
		frappe.ui.form.make_quick_entry(
			"Task",
			() => {
				this.refresh();
			},
			null,
			{
				doctype: "Task",
				project: this.frm.doc.name,
				parent_task: parentId,
			}
		);
	}

	async update_task_dates(task_id, start, end) {
		await frappe.db.set_value("Task", task_id, {
			exp_start_date: frappe.datetime.obj_to_str(start),
			exp_end_date: frappe.datetime.obj_to_str(end),
		});
		frappe.show_alert({ message: __("Dates updated"), indicator: "green" });
	}

	// @dokos: dk-table row, façade pill / progress, one ghost "more" button opening the row actions
	get_task_row_html(task) {
		const esc = frappe.utils.escape_html;
		const depth = this.tasks.filter((t) => t.lft < task.lft && t.rgt > task.rgt).length;

		// Conditional action based on is_group status
		const first_action = task.is_group
			? `<a class="dropdown-item btn-add-child" href="#">${__("Add Sub-task")}</a>`
			: `<a class="dropdown-item btn-convert-group" href="#">${__("Convert to Group")}</a>`;

		// exp_end_date is a Datetime that only ever carries a date: show the date part
		const deadline = task.exp_end_date
			? frappe.datetime.str_to_user(String(task.exp_end_date).split(" ")[0])
			: "—";

		return `
			<tr class="task-row ${task.is_group ? "is-group" : ""}" data-name="${esc(task.name)}">
				<td>
					<div class="task-subject" style="--ptm-depth: ${depth}">
						<span class="task-subject-icon">${frappe.utils.icon(task.is_group ? "folder-open" : "dot", "sm")}</span>
						<a class="clickable-task-name">${esc(task.subject)}</a>
					</div>
				</td>
				<td>${erpnext.dokos.ui.pill.html({ status: task.status })}</td>
				<td class="task-progress">${erpnext.dokos.ui.progress.html({
					value: task.progress,
					status: task.status,
					label: __("Progress"),
				})}</td>
				<td class="dk-num task-deadline">${deadline}</td>
				<td class="dk-act">
					<div class="task-actions dropdown">
						${erpnext.dokos.ui.button.html({
							icon: "ellipsis",
							variant: "ghost",
							title: __("More actions"),
							css_class: "btn-task-actions",
							attrs: {
								"data-toggle": "dropdown",
								"aria-haspopup": "true",
								"aria-expanded": "false",
							},
						})}
						<div class="dropdown-menu dropdown-menu-right">
							${first_action}
							<a class="dropdown-item btn-edit-task" href="#">${__("Edit")}</a>
							<a class="dropdown-item btn-delete-task" href="#">${__("Delete")}</a>
						</div>
					</div>
				</td>
			</tr>
		`;
	}

	// @dokos: dk-table and Espresso empty state
	render_list() {
		if (!this.tasks.length) {
			$(this.content_area)
				.empty()
				.append(
					erpnext.dokos.ui.empty_state({
						icon: "list-todo",
						title: __("No tasks linked to this project yet."),
						actions: [
							{
								label: __("Add Task"),
								icon: "plus",
								variant: "solid",
								onclick: () => this.open_quick_entry(),
							},
						],
					})
				);
			return;
		}

		this.content_area.innerHTML = `
			<div class="task-container dk-table-wrap dk-table-wrap--menus">
				<table class="dk-table">
					<thead>
						<tr>
							<th>${__("Subject")}</th>
							<th>${__("Status")}</th>
							<th>${__("Progress")}</th>
							<th>${__("Deadline")}</th>
							<th class="dk-act"><span class="sr-only">${__("Actions")}</span></th>
						</tr>
					</thead>
					<tbody class="task-body">
						${this.tasks.map((task) => this.get_task_row_html(task)).join("")}
					</tbody>
				</table>
			</div>
		`;
		this.bind_list_events();
	}

	render_gantt() {
		if (!this.tasks.length) return;

		const gantt_tasks = this.tasks.map((t) => ({
			id: t.name,
			name: t.subject,
			start: t.exp_start_date || this.frm.doc.expected_start_date || frappe.datetime.now_datetime(),
			end:
				t.exp_end_date ||
				this.frm.doc.expected_end_date ||
				frappe.datetime.add_days(frappe.datetime.now_datetime(), 1),
			progress: t.progress || 0,
			dependencies: t.depends_on_tasks ? t.depends_on_tasks.split(",") : [],
		}));

		this.gantt = new Gantt("#gantt-canvas", gantt_tasks, {
			on_click: (task) => frappe.set_route("Form", "Task", task.id),
			on_date_change: (task, start, end) => this.update_task_dates(task.id, start, end),
			view_mode: "Day",
			language: frappe.boot.lang,
			container_height: "auto",
		});
	}

	bind_list_events() {
		this.wrapper.querySelectorAll(".task-row").forEach((row) => {
			const name = row.dataset.name;

			// Add Child (Only exists for groups)
			const btnAdd = row.querySelector(".btn-add-child");
			if (btnAdd) {
				btnAdd.onclick = (e) => {
					e.preventDefault(); // @dokos: dropdown item; let the click bubble so Bootstrap closes the menu
					this.open_quick_entry(name);
				};
			}

			// Convert to Group (Only exists for non-groups)
			const btnConvert = row.querySelector(".btn-convert-group");
			if (btnConvert) {
				btnConvert.onclick = (e) => {
					e.preventDefault(); // @dokos: dropdown item; let the click bubble so Bootstrap closes the menu
					this.convert_to_group(name);
				};
			}

			row.querySelector(".btn-edit-task").onclick = (e) => {
				e.preventDefault(); // @dokos: dropdown item; let the click bubble so Bootstrap closes the menu
				frappe.set_route("Form", "Task", name);
			};

			row.querySelector(".btn-delete-task").onclick = (e) => {
				e.preventDefault(); // @dokos: dropdown item; let the click bubble so Bootstrap closes the menu
				this.delete_task(name);
			};

			row.querySelector(".clickable-task-name").onclick = () => frappe.set_route("Form", "Task", name);
		});
	}

	async convert_to_group(taskName) {
		frappe.confirm(
			__(
				"Are you sure you want to convert '{0}' into a Group Task? This allows you to add sub-tasks under it.",
				[taskName]
			),
			async () => {
				await frappe.db.set_value("Task", taskName, "is_group", 1);
				frappe.show_alert({ message: __("Task converted to group"), indicator: "blue" });
				this.refresh();
			}
		);
	}

	async delete_task(taskName) {
		frappe.confirm(__("Delete task {0} and its sub-tasks?", [taskName]), async () => {
			await frappe.call("frappe.client.delete", { doctype: "Task", name: taskName });
			this.refresh();
		});
	}
};
