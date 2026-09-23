// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt
// @dokos: Plan mode of the Project Management view. One resource-timeline row per
// project, with its employees (daily work chips), its tasks (bars over their expected
// dates) and a quick "add a task" row; a "Team load" row sums load / capacity per day.
// Resources and events come from ONE `get_plan` request per date range and filters.

import interactionPlugin from "@fullcalendar/interaction";
import resourceTimelinePlugin from "@fullcalendar/resource-timeline";

import { PMViewBaseCalendar } from "./PMViewBaseCalendar";
import { openProjectQuickEntry } from "./PMProjectQuickEntry";
import {
	activityColor,
	avatar,
	avatarStack,
	formatHours,
	formatMinutes,
	h,
	icon,
	projectStatusPill,
	renderChip,
	swatch,
	taskStatusDot,
	ymd,
} from "./PMRender";
import { openTaskAssignmentDialog } from "./PMTaskAssignmentDialog";

const PLAN_METHOD = "erpnext.projects.project_management.get_plan";
const QUICK_TASK_METHOD = "erpnext.projects.project_management.create_task_quick";
const LOAD_RESOURCE_ID = "__load__";
const SELECTABLE_KINDS = ["project", "employee", "task"];

/** @dokos: expanded state of the project rows, kept for the whole desk session. */
const expandedProjects = new Map();

const resourceId = {
	project: (project) => `project::${project}`,
	employee: (project, employee) => `emp::${project}::${employee}`,
	task: (task) => `task::${task}`,
	add: (project) => `add::${project}`,
};

const kindOf = (resource) => resource?.extendedProps?.kind;
const addDays = (date, days) => moment(date, "YYYY-MM-DD").add(days, "days").format("YYYY-MM-DD");
const datePart = (value) => (value ? String(value).slice(0, 10) : null);
/** Whole days between two local midnights (rounded: a DST day lasts 23 or 25 hours). */
const dayDelta = (from, to) => Math.round(moment(to).diff(moment(from), "hours") / 24);

/** Server messages echo the typed text inside <b>: escape everything but that tag. */
const safeBoldHtml = (message) =>
	frappe.utils.escape_html(String(message ?? "")).replace(/&lt;(\/?)(b|strong)&gt;/g, "<$1$2>");

/** @dokos */
export class PMViewCalendar_Plan extends PMViewBaseCalendar {
	eventSources = [];

	/**
	 * @param {Object} opts
	 * @param {unknown} opts.page
	 * @param {import("./ProjectManagementView.js").ProjectManagementView} opts.view
	 * @param {HTMLElement} opts.parent
	 */
	constructor(opts) {
		super(opts);
		this.page = opts.page;
		this._cache = { key: null, promise: null };
		this.payload = null;
		this.legendContainer = null;
	}

	// -------------------------------------------------------------------------------
	// Lifecycle
	// -------------------------------------------------------------------------------

	async make() {
		this.page.clear_user_actions();
		await super.make();
		this.calendar_element.classList.add("fc--pm-plan");

		this.footnote_area = frappe.utils.set_footnote(
			this.footnote_area,
			this.parent,
			__(
				"Select days on a row to create a Task Assignment. Drag a chip to move its whole assignment; drag or stretch a task bar to change the task dates.",
				null,
				"PM View"
			)
		);
		this.footnote_area.css({ "border-top": "0px" });
	}

	destroy() {
		super.destroy();
		this.footnote_area?.remove();
	}

	refresh() {
		this._cache = { key: null, promise: null };
		super.refresh();
	}

	setupLegend(container) {
		this.legendContainer = container;
		this.renderLegend();
	}

	// -------------------------------------------------------------------------------
	// Data
	// -------------------------------------------------------------------------------

	getPlanFilters() {
		return this.view?.doctype === "Project" ? this.getFilters() : [];
	}

	/** One request per [start, end, filters]; resources and events share it. */
	getPlan({ start, end }) {
		const args = {
			start: ymd(start),
			end: ymd(moment(end).subtract(1, "day")), // exclusive in FullCalendar
			filters: this.getPlanFilters(),
		};
		const key = JSON.stringify(args);
		if (this._cache.key !== key || !this._cache.promise) {
			const promise = frappe.xcall(PLAN_METHOD, args).then((payload) => {
				this.indexPayload(payload);
				if (this._cache.promise === promise) {
					this.payload = payload;
					this.renderLegend();
				}
				return payload;
			});
			promise.catch(() => {
				if (this._cache.promise === promise) this._cache = { key: null, promise: null };
			});
			this._cache = { key, promise };
		}
		return this._cache.promise;
	}

	/** Lookup tables built once per payload. */
	indexPayload(payload) {
		if (payload._index) return payload;
		const employees = {};
		const chipsByProjectEmployee = {};
		const minutesByProjectDay = {};
		const typeByTask = {};
		for (const project of payload.projects) {
			for (const emp of project.employees) employees[emp.employee] = emp;
		}
		for (const ev of payload.events) {
			const key = `${ev.project}::${ev.employee}`;
			chipsByProjectEmployee[key] = chipsByProjectEmployee[key] || [];
			chipsByProjectEmployee[key].push(ev);
			const day = (minutesByProjectDay[ev.project] = minutesByProjectDay[ev.project] || {});
			day[ev.date] = (day[ev.date] || 0) + (ev.minutes || 0);
			if (ev.task && ev.activity_type && !typeByTask[ev.task]) {
				typeByTask[ev.task] = { name: ev.activity_type, color: ev.activity_color };
			}
		}
		payload._index = { employees, chipsByProjectEmployee, minutesByProjectDay, typeByTask };
		return payload;
	}

	isOver(employee, day) {
		const load = this.payload?.load?.[employee]?.[day] || 0;
		const capacity = this.payload?.capacity?.[employee]?.[day] || 0;
		return load > capacity;
	}

	isOverAnyDay(employee) {
		const load = this.payload?.load?.[employee] || {};
		return Object.keys(load).some((day) => this.isOver(employee, day));
	}

	isExpanded(project, index) {
		return expandedProjects.has(project) ? expandedProjects.get(project) : index === 0;
	}

	async fetchResources(info) {
		const payload = await this.getPlan(info);
		return this.buildResources(payload);
	}

	async fetchEvents(info) {
		const payload = await this.getPlan(info);
		return this.buildEvents(payload);
	}

	buildResources(payload) {
		const { employees: employeeInfo, chipsByProjectEmployee } = payload._index;
		const resources = [];
		let order = 0;
		const push = (resource) => resources.push({ ...resource, order: order++ });

		payload.projects.forEach((project, index) => {
			const expanded = this.isExpanded(project.name, index);
			push({
				id: resourceId.project(project.name),
				title: project.project_name || project.name,
				extendedProps: { kind: "project", project, expanded },
			});
			if (!expanded) return;

			for (const emp of project.employees) {
				const chips = chipsByProjectEmployee[`${project.name}::${emp.employee}`] || [];
				push({
					id: resourceId.employee(project.name, emp.employee),
					title: emp.employee_name,
					extendedProps: {
						kind: "employee",
						project,
						employee: emp,
						minutes: chips.reduce((sum, ev) => sum + (ev.minutes || 0), 0),
						activityType: this.mainActivityType(chips),
					},
				});
			}
			for (const task of project.tasks) {
				push({
					id: resourceId.task(task.name),
					title: task.subject,
					extendedProps: {
						kind: "task",
						project,
						task,
						assignees: task.assigned_employees.map((e) => employeeInfo[e] || { employee: e }),
					},
				});
			}
			if (frappe.model.can_create("Task")) {
				push({
					id: resourceId.add(project.name),
					title: "",
					extendedProps: { kind: "add", project },
				});
			}
		});

		push({
			id: LOAD_RESOURCE_ID,
			title: __("Team load", null, "PM View"),
			extendedProps: { kind: "load" },
		});
		return resources;
	}

	mainActivityType(chips) {
		const count = {};
		for (const chip of chips) {
			if (chip.activity_type) count[chip.activity_type] = (count[chip.activity_type] || 0) + 1;
		}
		return Object.entries(count).sort((a, b) => b[1] - a[1])[0]?.[0] || null;
	}

	buildEvents(payload) {
		const { employees, minutesByProjectDay, typeByTask } = payload._index;
		const canWriteTA = frappe.model.can_write("Task Assignment");
		const canWriteTask = frappe.model.can_write("Task");
		const events = [];

		// Daily work chips on the employee rows
		for (const ev of payload.events) {
			const employee = employees[ev.employee] || { employee: ev.employee };
			const over = this.isOver(ev.employee, ev.date);
			events.push({
				id: ev.id,
				resourceId: resourceId.employee(ev.project, ev.employee),
				start: ev.date,
				end: addDays(ev.date, 1),
				allDay: true,
				editable: canWriteTA,
				durationEditable: false,
				resourceEditable: false,
				classNames: ["pm-chip", over ? "pm-over" : ""].filter(Boolean),
				extendedProps: {
					kind: "chip",
					data: ev,
					color: activityColor(ev.activity_type, ev.activity_color),
					tooltip: [
						employee.employee_name || ev.employee,
						moment(ev.date).format("ddd D MMM"),
						[formatMinutes(ev.minutes), ev.activity_type && __(ev.activity_type)]
							.filter(Boolean)
							.join(" "),
						over ? __("over capacity", null, "PM View") : null,
					]
						.filter(Boolean)
						.join(" · "),
				},
			});
		}

		// Daily totals on the project rows
		for (const project of payload.projects) {
			const capacityOf = (day) =>
				project.employees.reduce((sum, e) => sum + (payload.capacity?.[e.employee]?.[day] || 0), 0);
			for (const [day, minutes] of Object.entries(minutesByProjectDay[project.name] || {})) {
				events.push({
					id: `sum::${project.name}::${day}`,
					resourceId: resourceId.project(project.name),
					start: day,
					end: addDays(day, 1),
					allDay: true,
					display: "background",
					classNames: ["pm-sum"],
					extendedProps: { kind: "sum", minutes, capacity: capacityOf(day) },
				});
			}

			// Task bars over the expected dates
			for (const task of project.tasks) {
				const start = datePart(task.exp_start_date) || datePart(task.exp_end_date);
				if (!start) continue;
				const end = datePart(task.exp_end_date) || start;
				const assignees = task.assigned_employees.map((e) => employees[e] || { employee: e });
				const type = typeByTask[task.name];
				events.push({
					id: resourceId.task(task.name),
					resourceId: resourceId.task(task.name),
					start,
					end: addDays(end < start ? start : end, 1),
					allDay: true,
					editable: canWriteTask,
					resourceEditable: false,
					classNames: ["pm-task-bar", assignees.length ? "" : "pm-task-bar--unassigned"].filter(
						Boolean
					),
					extendedProps: {
						kind: "task",
						task,
						assignees,
						activityType: type?.name,
						color: type ? activityColor(type.name, type.color) : null,
					},
				});
			}
		}

		// Team load row
		for (const [day, totals] of Object.entries(this.teamLoad(payload))) {
			events.push({
				id: `load::${day}`,
				resourceId: LOAD_RESOURCE_ID,
				start: day,
				end: addDays(day, 1),
				allDay: true,
				display: "background",
				classNames: ["pm-load"],
				extendedProps: { kind: "load", ...totals },
			});
		}
		return events;
	}

	/** `{day: {load, capacity}}` summed over every employee of the plan. */
	teamLoad(payload) {
		const out = {};
		for (const day of this.visibleDays(payload)) out[day] = { load: 0, capacity: 0 };
		for (const perDay of Object.values(payload.capacity || {})) {
			for (const [day, minutes] of Object.entries(perDay)) {
				if (out[day]) out[day].capacity += minutes || 0;
			}
		}
		for (const perDay of Object.values(payload.load || {})) {
			for (const [day, minutes] of Object.entries(perDay)) {
				if (out[day]) out[day].load += minutes || 0;
			}
		}
		return out;
	}

	visibleDays(payload) {
		const days = [];
		for (let day = payload.start; day <= payload.end && days.length < 400; day = addDays(day, 1)) {
			days.push(day);
		}
		return days;
	}

	// -------------------------------------------------------------------------------
	// FullCalendar options
	// -------------------------------------------------------------------------------

	/** @override */ get_calendar_options() {
		return {
			...super.get_calendar_options(),

			schedulerLicenseKey: frappe.boot.fullcalendar_scheduler_licence_key,
			plugins: [resourceTimelinePlugin, interactionPlugin],

			height: "auto",
			stickyHeaderDates: true,
			resourceAreaWidth: "420px",

			initialView: "pm2Weeks",
			views: {
				pmBase: {
					type: "resourceTimeline",
					slotDuration: { days: 1 },
					slotLabelFormat: [{ weekday: "short", day: "numeric" }],
					nowIndicator: false,
				},
				pmWeek: {
					type: "pmBase",
					duration: { weeks: 1 },
					slotMinWidth: 90,
					buttonText: __("Week"),
				},
				pm2Weeks: {
					type: "pmBase",
					duration: { weeks: 2 },
					slotMinWidth: 70,
					buttonText: __("2 weeks", null, "PM View"),
				},
				pmMonth: {
					type: "pmBase",
					duration: { months: 1 },
					slotMinWidth: 44,
					buttonText: __("Month"),
				},
			},
			headerToolbar: {
				left: "prev,next today",
				center: "title",
				right: "pmWeek,pm2Weeks,pmMonth",
			},

			editable: true,
			eventResourceEditable: false,
			eventInteractive: true,
			selectable: frappe.model.can_create("Task Assignment"),
			selectMirror: false,
			refetchResourcesOnNavigate: true,
			weekends: true,

			resources: this.fetchResources.bind(this),
			events: this.fetchEvents.bind(this),
			resourceOrder: "order",
			resourceAreaColumns: [
				{
					headerContent: __("Project · Employee · Task", null, "PM View"),
					field: "title",
					cellContent: (arg) => ({ domNodes: [this.renderResourceCell(arg.resource)] }),
					cellClassNames: (arg) => ["pm-res", `pm-res--${kindOf(arg.resource)}`],
				},
				{
					headerContent: __("Planned", null, "PM View"),
					field: "order",
					width: 90,
					cellContent: (arg) => ({ domNodes: [this.renderPlannedCell(arg.resource)] }),
					cellClassNames: (arg) => ["pm-res-planned", `pm-res--${kindOf(arg.resource)}`],
				},
			],
			resourceLaneClassNames: (arg) => [`pm-lane--${kindOf(arg.resource)}`],

			eventOrder: "start,title",
			selectAllow: (info) => SELECTABLE_KINDS.includes(kindOf(info.resource)),
		};
	}

	// -------------------------------------------------------------------------------
	// Resource cells
	// -------------------------------------------------------------------------------

	renderResourceCell(resource) {
		const props = resource.extendedProps;
		switch (props.kind) {
			case "project":
				return this.renderProjectCell(props);
			case "employee":
				return this.renderEmployeeCell(props);
			case "task":
				return this.renderTaskCell(props);
			case "add":
				return this.renderAddCell(props);
			case "load":
				return h(
					"div",
					{ class: "pm-cell pm-cell--load" },
					h("span", { class: "pm-cell-title", text: __("Team load", null, "PM View") }),
					h("span", {
						class: "pm-cell-sub",
						text: __("Assigned / available (holidays and leave applied)", null, "PM View"),
					})
				);
			default:
				return h("span", { text: resource.title });
		}
	}

	renderProjectCell({ project, expanded }) {
		const toggle = h(
			"button",
			{
				type: "button",
				class: ["pm-toggle", expanded && "is-expanded"],
				attrs: {
					"aria-expanded": expanded ? "true" : "false",
					"aria-label": expanded
						? __("Collapse {0}", [project.project_name], "PM View")
						: __("Expand {0}", [project.project_name], "PM View"),
				},
				on: { click: () => this.toggleProject(project.name, !expanded) },
			},
			icon("chevron-right", "sm")
		);
		const subtitle = [project.name !== project.project_name ? project.name : null, project.customer]
			.filter(Boolean)
			.join(" · ");
		return h(
			"div",
			{ class: "pm-cell pm-cell--project" },
			toggle,
			h(
				"div",
				{ class: "pm-cell-main" },
				h(
					"div",
					{ class: "pm-cell-line" },
					h("a", {
						class: "pm-cell-title ellipsis",
						href: frappe.utils.get_form_link("Project", project.name),
						text: project.project_name || project.name,
					}),
					projectStatusPill(project.status)
				),
				subtitle ? h("span", { class: "pm-cell-sub ellipsis", text: subtitle }) : null
			),
			avatarStack(project.employees)
		);
	}

	renderEmployeeCell({ employee, activityType }) {
		const over = this.isOverAnyDay(employee.employee);
		return h(
			"div",
			{ class: "pm-cell pm-cell--employee" },
			avatar(employee, "sm"),
			h(
				"div",
				{ class: "pm-cell-main" },
				h("span", { class: "pm-cell-title ellipsis", text: employee.employee_name }),
				activityType ? h("span", { class: "pm-cell-sub ellipsis", text: __(activityType) }) : null
			),
			over
				? h("span", {
						class: "pm-pill pm-pill--red",
						title: __("Over capacity on at least one day", null, "PM View"),
						text: __("Over", null, "PM View"),
				  })
				: null
		);
	}

	renderTaskCell({ project, task, assignees }) {
		const assign = assignees.length
			? avatarStack(assignees, 2)
			: h(
					"button",
					{
						type: "button",
						class: "pm-assign-btn",
						title: __("Assign someone to this task", null, "PM View"),
						attrs: { "aria-label": __("Assign someone to {0}", [task.subject], "PM View") },
						on: {
							click: () =>
								this.openAssignment({
									project: project.name,
									task: task.name,
									start_date: datePart(task.exp_start_date),
									end_date: datePart(task.exp_end_date),
								}),
						},
					},
					icon("plus", "xs")
			  );
		return h(
			"div",
			{ class: "pm-cell pm-cell--task" },
			taskStatusDot(task.status),
			h("a", {
				class: "pm-cell-link ellipsis",
				href: frappe.utils.get_form_link("Task", task.name),
				text: task.subject || task.name,
				title: task.subject || task.name,
			}),
			assign
		);
	}

	renderAddCell({ project }) {
		const input = h("input", {
			type: "text",
			class: "pm-add-input",
			placeholder: __("Add a task — e.g. Write specs @Alice #Design 12h 22/09→25/09", null, "PM View"),
			title: __("Enter creates the Task and its Task Assignment", null, "PM View"),
			attrs: { "aria-label": __("New task in {0}", [project.project_name], "PM View") },
		});
		input.addEventListener("keydown", (e) => {
			if (e.key === "Enter" && !e.isComposing) {
				e.preventDefault();
				this.createQuickTask(project.name, input);
			} else if (e.key === "Escape") {
				input.value = "";
			}
		});
		return h("label", { class: "pm-cell pm-cell--add" }, icon("plus", "sm"), input);
	}

	renderPlannedCell(resource) {
		const props = resource.extendedProps;
		const text = (value, cls = "") => h("span", { class: `pm-planned ${cls}`, text: value });
		switch (props.kind) {
			case "project":
				return h(
					"div",
					{ class: "pm-planned-stack" },
					text(formatHours(props.project.allocated_hours), "pm-planned-main"),
					text(
						__("of {0}", [formatHours(props.project.planned_hours)], "PM View"),
						"pm-planned-sub"
					)
				);
			case "employee":
				return text(formatMinutes(props.minutes));
			case "task":
				return text(props.task.expected_time ? formatHours(props.task.expected_time) : "");
			case "load": {
				const totals = Object.values(this.payload ? this.teamLoad(this.payload) : {});
				const load = totals.reduce((sum, t) => sum + t.load, 0);
				return text(formatMinutes(load), "pm-planned-main");
			}
			default:
				return text("");
		}
	}

	toggleProject(project, expanded) {
		expandedProjects.set(project, expanded);
		this.fullcalendar?.refetchResources();
		// the row is re-rendered: give the focus back to its (new) toggle
		setTimeout(() => {
			const id = CSS.escape(resourceId.project(project));
			this.calendar_element?.querySelector(`td[data-resource-id="${id}"] .pm-toggle`)?.focus();
		}, 50);
	}

	// -------------------------------------------------------------------------------
	// Events rendering
	// -------------------------------------------------------------------------------

	/** @override */ eventContent({ event }) {
		const props = event.extendedProps;
		switch (props.kind) {
			case "chip":
				return {
					domNodes: [
						renderChip({ minutes: props.data.minutes, activityType: props.data.activity_type }),
					],
				};
			case "sum":
				return { domNodes: [this.renderRatio(props.minutes, props.capacity, "pm-sum-body")] };
			case "load":
				return {
					domNodes: [
						props.capacity || props.load
							? this.renderRatio(props.load, props.capacity, "pm-load-body", true)
							: h("span"),
					],
				};
			case "task": {
				const names = props.assignees
					.map((a) => (a.employee_name || a.employee || "").split(" ")[0])
					.join(", ");
				const label = [
					names || __("Unassigned", null, "PM View"),
					props.activityType && __(props.activityType),
				]
					.filter(Boolean)
					.join(" · ");
				return {
					domNodes: [
						h(
							"div",
							{ class: "pm-task-bar-body ellipsis" },
							props.color ? swatch(props.color) : null,
							h("span", { class: "ellipsis", text: label })
						),
					],
				};
			}
			default:
				return super.eventContent({ event });
		}
	}

	/** "14h" + a bar, or "32h / 40h" + a bar colored by load level. */
	renderRatio(load, capacity, cls, withCapacity = false) {
		const ratio = capacity ? load / capacity : load ? 2 : 0;
		const level = ratio > 1 ? "over" : ratio > 0.9 ? "high" : "ok";
		const label = withCapacity
			? `${formatMinutes(load)} / ${formatMinutes(capacity)}`
			: formatMinutes(load);
		return h(
			"div",
			{ class: [cls, `pm-level--${level}`] },
			h("span", { class: "pm-ratio-label", text: label }),
			h(
				"span",
				{ class: "pm-bar", attrs: { "aria-hidden": "true" } },
				h("span", {
					class: "pm-bar-fill",
					style: { width: `${Math.min(100, Math.round(ratio * 100))}%` },
				})
			)
		);
	}

	/** @override */ onEventDidMount({ el, event }) {
		const props = event.extendedProps;
		if (props.color) el.style.setProperty("--pm-color", props.color);
		if (props.kind === "chip") {
			const hint = event.startEditable
				? __("Drag to move the whole assignment (every day of it).", null, "PM View")
				: "";
			el.title = [props.tooltip, hint].filter(Boolean).join("\n");
			el.setAttribute("aria-label", props.tooltip);
		} else if (props.kind === "task") {
			el.title = [
				props.task.subject,
				props.assignees.map((a) => a.employee_name || a.employee).join(", ") ||
					__("Unassigned", null, "PM View"),
				props.task.expected_time ? formatHours(props.task.expected_time) : null,
				__("Task expected dates", null, "PM View"),
			]
				.filter(Boolean)
				.join(" · ");
		}
	}

	/** @override */ onEventWillUnmount() {}

	// -------------------------------------------------------------------------------
	// Legend
	// -------------------------------------------------------------------------------

	renderLegend() {
		const container = this.legendContainer;
		if (!container) return;
		container.replaceChildren();
		const payload = this.payload;
		if (!payload) return;

		const used = new Map();
		for (const ev of payload.events) {
			if (ev.activity_type && !used.has(ev.activity_type)) {
				used.set(ev.activity_type, activityColor(ev.activity_type, ev.activity_color));
			}
		}
		for (const [name, color] of used) {
			container.append(
				h(
					"span",
					{ class: "pm-legend-item" },
					swatch(color),
					h("span", { class: "legend-label", text: __(name) })
				)
			);
		}
		container.append(
			h(
				"span",
				{ class: "pm-legend-item" },
				h("span", { class: "pm-swatch pm-swatch--over", attrs: { "aria-hidden": "true" } }),
				h("span", { class: "legend-label", text: __("Over capacity", null, "PM View") })
			)
		);
	}

	// -------------------------------------------------------------------------------
	// Interactions
	// -------------------------------------------------------------------------------

	openAssignment(values, name = null) {
		return openTaskAssignmentDialog({
			name,
			values,
			on_saved: () => this.refresh(),
		});
	}

	openProjectQuickEntry() {
		return openProjectQuickEntry({ on_saved: () => this.refresh() });
	}

	/** @override */ onSelect(info) {
		const props = info.resource?.extendedProps || {};
		const values = {
			project: props.project?.name,
			start_date: info.startStr.slice(0, 10),
			end_date: addDays(info.endStr.slice(0, 10), -1),
		};
		if (props.kind === "employee") {
			values.employees = [props.employee.employee];
			values.activity_type = props.activityType || undefined;
		} else if (props.kind === "task") {
			values.task = props.task.name;
			values.employees = props.task.assigned_employees.slice(0, 1);
		}
		this.fullcalendar.unselect();
		this.openAssignment(values);
	}

	/** @override */ onEventClick(info) {
		const props = info.event.extendedProps;
		info.jsEvent?.preventDefault();
		if (props.kind === "chip") {
			this.openAssignment({}, props.data.task_assignment);
		} else if (props.kind === "task") {
			frappe.set_route("Form", "Task", props.task.name);
		}
	}

	/** @override */ async onEventDrop(info) {
		const props = info.event.extendedProps;
		const delta = dayDelta(info.oldEvent.start, info.event.start);
		try {
			if (props.kind === "chip") {
				await this.moveAssignment(props.data.task_assignment, delta);
			} else if (props.kind === "task") {
				await this.updateTaskDates(props.task, delta, delta);
			} else {
				info.revert();
				return;
			}
		} catch (e) {
			info.revert();
			return;
		}
		this.refresh();
	}

	/** @override */ async onEventResize(info) {
		const props = info.event.extendedProps;
		if (props.kind !== "task") {
			info.revert();
			return;
		}
		const startDelta = dayDelta(info.oldEvent.start, info.event.start);
		const endDelta = dayDelta(info.oldEvent.end, info.event.end);
		try {
			await this.updateTaskDates(props.task, startDelta, endDelta);
		} catch (e) {
			info.revert();
			return;
		}
		this.refresh();
	}

	/** Move every day of a Task Assignment by `delta` days (chips are daily slices). */
	async moveAssignment(name, delta) {
		if (!delta) return;
		const res = await frappe.db.get_value("Task Assignment", name, ["start_date", "end_date"]);
		const { start_date, end_date } = res?.message || {};
		if (!start_date || !end_date) throw new Error("Task Assignment not found");
		await this.setValues("Task Assignment", name, {
			start_date: addDays(start_date, delta),
			end_date: addDays(end_date, delta),
		});
	}

	/** Shift the Task expected dates (Datetime: the time of day is kept). */
	async updateTaskDates(task, startDelta, endDelta) {
		const shift = (value, delta) =>
			moment(value, frappe.defaultDatetimeFormat)
				.add(delta, "days")
				.format(frappe.defaultDatetimeFormat);
		const start = task.exp_start_date || task.exp_end_date;
		const end = task.exp_end_date || task.exp_start_date;
		await this.setValues("Task", task.name, {
			exp_start_date: shift(start, startDelta),
			exp_end_date: shift(end, endDelta),
		});
	}

	async setValues(doctype, name, values) {
		try {
			await frappe.xcall("frappe.client.set_value", { doctype, name, fieldname: values });
		} catch (e) {
			frappe.show_alert({
				message: __("Could not update {0} {1}", [__(doctype), name], "PM View"),
				indicator: "red",
			});
			throw e;
		}
	}

	async createQuickTask(project, input) {
		const text = input.value.trim();
		if (!text || input.disabled) return;
		input.disabled = true;
		try {
			const result = await frappe.xcall(QUICK_TASK_METHOD, { project, text });
			frappe.show_alert({
				message: result.task_assignment
					? __("Task {0} and its assignment created", [result.task], "PM View")
					: __("Task {0} created", [result.task], "PM View"),
				indicator: "green",
			});
			for (const warning of result.warnings || []) {
				frappe.show_alert({ message: safeBoldHtml(warning), indicator: "orange" }, 8);
			}
			expandedProjects.set(project, true);
			this.refresh();
		} finally {
			input.disabled = false;
		}
	}
}
