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

	setup_layout() {
		this.wrapper.innerHTML = `
			<div class="task-manager-controls mb-3 d-flex justify-content-between align-items-center">
				<div class="view-switcher btn-group hide">
					<button class="btn btn-xs btn-default btn-view-list active">${__("List")}</button>
					<button class="btn btn-xs btn-default btn-view-gantt">${__("Gantt")}</button>
				</div>
				<div class="actions-area">
					<button class="btn btn-xs btn-primary btn-add-task">
						<i class="fa fa-plus"></i> ${__("Add Task")}
					</button>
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

		this.wrapper.querySelector(".btn-view-list").onclick = () => this.switch_view("list");
		this.wrapper.querySelector(".btn-view-gantt").onclick = () => this.switch_view("gantt");
		this.wrapper.querySelector(".btn-add-task").onclick = () => this.open_quick_entry();
	}

	switch_view(mode) {
		this.view_mode = mode;
		this.wrapper.querySelectorAll(".btn-group button").forEach((btn) => btn.classList.remove("active"));

		if (mode === "list") {
			this.wrapper.querySelector(".btn-view-list").classList.add("active");
			this.gantt_container.classList.add("hide");
			this.content_area.classList.remove("hide");
			this.render_list();
		} else {
			this.wrapper.querySelector(".btn-view-gantt").classList.add("active");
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

	get_task_row_html(task) {
		const indentLevel = this.tasks.filter((t) => t.lft < task.lft && t.rgt > task.rgt).length;
		const indentStyle = `style="margin-left: ${indentLevel * 20}px"`;

		const statusSlug = task.status.toLowerCase().replace(/\s+/g, "-");
		const statusClass = `status-${statusSlug}`;

		// Conditional buttons based on is_group status
		let action_button = "";
		if (task.is_group) {
			action_button = `
				<button class="btn btn-default btn-xs btn-add-child" title="${__("Add Sub-task")}">
					${frappe.utils.icon("add", "xs")}
				</button>
			`;
		} else {
			action_button = `
				<button class="btn btn-default btn-xs btn-convert-group" title="${__("Convert to Group")}">
					${frappe.utils.icon("folder-normal", "xs")}
				</button>
			`;
		}

		return `
			<div class="task-row ${task.is_group ? "is-group" : ""}" data-name="${task.name}">
				<div class="task-subject" ${indentStyle}>
					${
						task.is_group
							? `<span class="text-primary mr-2">${frappe.utils.icon(
									"folder-open",
									"sm"
							  )}</span>`
							: `<span class="text-muted mr-2">${frappe.utils.icon(
									"primitive-dot",
									"sm"
							  )}</span>`
					}
					<span class="clickable-task-name" style="cursor:pointer; font-weight: ${task.is_group ? "600" : "400"};">
						${task.subject}
					</span>
				</div>
				<div>
					<span class="status-badge ${statusClass}">${__(task.status)}</span>
				</div>
				<div class="task-progress">
					<div class="progress" style="height: 6px; width: 80%;">
						<div class="progress-bar" style="width: ${task.progress}%"></div>
					</div>
				</div>
				<div class="text-muted" style="font-size: 12px;">
					${task.exp_end_date ? frappe.datetime.str_to_user(task.exp_end_date) : "-"}
				</div>
				<div class="task-actions">
					${action_button}
					<button class="btn btn-default btn-xs btn-edit-task" title="${__("Edit")}">
						${frappe.utils.icon("edit", "xs")}
					</button>
					<button class="btn btn-default btn-xs btn-delete-task" title="${__("Delete")}">
						${frappe.utils.icon("trash", "xs")}
					</button>
				</div>
			</div>
		`;
	}

	render_list() {
		if (!this.tasks.length) {
			this.content_area.innerHTML = `
				<div class="text-center p-5 border-dashed" style="border: 1px dashed #d1d8dd; border-radius: 4px;">
					<p class="text-muted mb-0">${__("No tasks linked to this project yet.")}</p>
				</div>`;
			return;
		}

		this.content_area.innerHTML = `
			<div class="task-container">
				<div class="task-header">
					<div>${__("Subject")}</div>
					<div>${__("Status")}</div>
					<div>${__("Progress")}</div>
					<div>${__("Deadline")}</div>
					<div class="text-right">${__("Actions")}</div>
				</div>
				<div class="task-body">
					${this.tasks.map((task) => this.get_task_row_html(task)).join("")}
				</div>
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
					e.stopPropagation();
					this.open_quick_entry(name);
				};
			}

			// Convert to Group (Only exists for non-groups)
			const btnConvert = row.querySelector(".btn-convert-group");
			if (btnConvert) {
				btnConvert.onclick = (e) => {
					e.stopPropagation();
					this.convert_to_group(name);
				};
			}

			row.querySelector(".btn-edit-task").onclick = (e) => {
				e.stopPropagation();
				frappe.set_route("Form", "Task", name);
			};

			row.querySelector(".btn-delete-task").onclick = (e) => {
				e.stopPropagation();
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

	get_empty_state_html() {
		return `
			<div class="text-center p-5 border-dashed">
				<p class="text-muted">${__("No tasks found for this project.")}</p>
				<button class="btn btn-primary btn-add-main-task">${__("Create your first task")}</button>
			</div>
		`;
	}
};
