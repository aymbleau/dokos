// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt
// @dokos: Portfolio mode of the Project Management view, the default mode of the Project
// list. One row per project with its health of the week (computed from its activity, or set
// by its manager), task progress, logged hours and the reason of its health.
// Same contract as the other modes: make / destroy / refresh and a `fullcalendar` shim.

import { openProjectDialog } from "./PMRecordDialog";
import { formatHours, groupProjectsByType, h, icon } from "./PMRender";

const API = "erpnext.projects.project_management.get_portfolio";
const SET_STATUS = "erpnext.projects.doctype.project_status_update.project_status_update.set_project_status";
const SETTINGS_KEY = "pm_view";
const OPEN_TASKS = ["Open", "Working", "Pending Review", "Overdue"];
const IN_PROGRESS_TASKS = ["Working", "Pending Review"];

/** @dokos: health values of erpnext.projects.project_health, worst first. */
export function healthOptions() {
	return [
		{ value: "At Risk", theme: "red", label: __("At Risk", null, "Project Health") },
		{ value: "Active", theme: "green", label: __("Active", null, "Project Health") },
		{ value: "Slowing", theme: "amber", label: __("Slowing", null, "Project Health") },
		{ value: "Idle", theme: "gray", label: __("Idle", null, "Project Health") },
		{ value: "Not Started", theme: "blue", label: __("Not Started", null, "Project Health") },
	];
}

const healthOf = (value) => healthOptions().find((o) => o.value === value) || healthOptions()[3];

/** @dokos: "Computed on Monday 16/11/2026: Active", or "Computed: Active" (live value). */
function computedText(p) {
	const label = healthOf(p.computed_health).label;
	return p.weekly && p.week_start
		? __(
				"Computed on Monday {0}: {1}",
				[frappe.datetime.str_to_user(p.week_start), label],
				"Project Health"
		  )
		: __("Computed: {0}", [label], "Project Health");
}

/** @dokos: health pill of a project (es-badge themed by health). */
export function healthPill(value) {
	const { label, theme } = healthOf(value);
	return erpnext.dokos.ui.pill({ label, theme })[0];
}

/** @dokos */
export class PMViewPortfolio {
	constructor({ view, parent }) {
		this.view = view;
		this.parent = $(parent).get(0);
		this.payload = null;
		this.only = null; // health shown alone (chip), null = all
		const saved = frappe.get_user_settings(view?.doctype, SETTINGS_KEY) || {};
		this.group = saved.portfolio_group === "type" ? "type" : "health";
		this.hideIdle = Boolean(saved.portfolio_hide_idle);
		this.fullcalendar = { getDate: () => new Date(), gotoDate: () => {} };
	}

	async make() {
		this.root = h("div", { class: "pm-portfolio", attrs: { "aria-busy": "true" } });
		this.parent.appendChild(this.root);
		await this.load();
	}

	destroy() {
		this.destroyed = true;
		this.root?.remove();
		this.root = null;
	}

	refresh() {
		return this.load();
	}

	async load() {
		const id = (this.loadId = (this.loadId || 0) + 1);
		const filters = this.view?.get_filters_for_args?.() ?? [];
		try {
			const payload = await frappe.xcall(API, { filters });
			if (id !== this.loadId || this.destroyed) return;
			this.payload = payload;
		} catch (e) {
			if (id !== this.loadId || this.destroyed) return;
			this.payload = null;
		}
		this.render();
	}

	/** @dokos: "By health / By type" switch, in the view toolbar. */
	setupPeriodSwitch(container) {
		const options = [
			{ value: "health", title: __("By health", null, "PM View") },
			{ value: "type", title: __("By type", null, "PM View") },
		];
		container.appendChild(
			erpnext.dokos.ui.tab_buttons({
				label: __("Group by"),
				value: this.group,
				options: options.map((o) => ({ ...o, suffix: () => h("span", { text: o.title }) })),
				on_change: (value) => {
					this.group = value;
					this.saveSettings({ portfolio_group: value });
					this.render();
				},
			})[0]
		);
	}

	saveSettings(values) {
		frappe.model.user_settings.save(this.view?.doctype, SETTINGS_KEY, values);
	}

	// Rendering

	render() {
		if (!this.root) return;
		this.root.removeAttribute("aria-busy");
		if (!this.payload) {
			this.root.replaceChildren(
				erpnext.dokos.ui.empty_state({
					icon: "triangle-alert",
					title: __("The projects could not be loaded", null, "PM View"),
				})[0]
			);
			return;
		}
		const projects = this.visibleProjects();
		this.root.replaceChildren(
			this.renderToolbar(),
			projects.length ? this.renderTable(projects) : this.renderEmpty()
		);
	}

	visibleProjects() {
		const order = healthOptions().map((o) => o.value);
		return this.payload.projects
			.filter((p) => !(this.hideIdle && p.health === "Idle"))
			.filter((p) => !this.only || p.health === this.only)
			.sort(
				(a, b) =>
					order.indexOf(a.health) - order.indexOf(b.health) ||
					(b.last_log || "").localeCompare(a.last_log || "") ||
					(a.project_name || "").localeCompare(b.project_name || "")
			);
	}

	renderToolbar() {
		const counts = {};
		for (const p of this.payload.projects) counts[p.health] = (counts[p.health] || 0) + 1;
		const chips = healthOptions()
			.filter((o) => counts[o.value])
			.map((o) =>
				h(
					"button",
					{
						type: "button",
						class: ["pm-health-chip", `pm-health--${o.theme}`],
						attrs: { "aria-pressed": String(this.only === o.value) },
						on: {
							click: () => {
								this.only = this.only === o.value ? null : o.value;
								this.render();
							},
						},
					},
					h("span", { class: "pm-health-dot", attrs: { "aria-hidden": "true" } }),
					h("span", { text: o.label }),
					h("span", { class: "pm-health-count", text: String(counts[o.value]) })
				)
			);
		const hide = h("input", {
			type: "checkbox",
			checked: this.hideIdle,
			on: {
				change: (e) => {
					this.hideIdle = e.target.checked;
					this.saveSettings({ portfolio_hide_idle: this.hideIdle ? 1 : 0 });
					this.render();
				},
			},
		});
		return h(
			"div",
			{ class: "pm-portfolio-toolbar" },
			h(
				"div",
				{ class: "pm-health-chips", attrs: { role: "group", "aria-label": __("Health") } },
				chips
			),
			h("label", { class: "pm-portfolio-hide" }, hide, __("Hide idle projects", null, "PM View"))
		);
	}

	renderEmpty() {
		return erpnext.dokos.ui.empty_state({
			icon: "folder",
			title: __("No project matches the filters", null, "PM View"),
		})[0];
	}

	renderTable(projects) {
		const head = [
			__("Health"),
			__("Project"),
			__("Tasks"),
			__("Logged", null, "PM View"),
			__("Last Time Logged"),
			__("Why", null, "PM View"),
		];
		const body = h("tbody");
		for (const group of this.groups(projects)) {
			body.append(
				h(
					"tr",
					{ class: "pm-portfolio-group" },
					h(
						"th",
						{ colSpan: head.length, scope: "colgroup" },
						group.pill || group.label,
						h("span", { class: "pm-health-count", text: String(group.projects.length) })
					)
				),
				...group.projects.map((p) => this.renderRow(p))
			);
		}
		return h(
			"div",
			{ class: "pm-portfolio-scroll" },
			h(
				"table",
				{ class: "pm-portfolio-table" },
				h(
					"thead",
					{},
					h(
						"tr",
						{},
						head.map((text) => h("th", { scope: "col", text }))
					)
				),
				body
			)
		);
	}

	groups(projects) {
		if (this.group === "type") {
			const sorted = [...projects].sort(
				(a, b) =>
					!a.project_type - !b.project_type ||
					(a.project_type || "").localeCompare(b.project_type || "")
			);
			return groupProjectsByType(sorted);
		}
		return healthOptions()
			.map((o) => ({
				pill: healthPill(o.value),
				projects: projects.filter((p) => p.health === o.value),
			}))
			.filter((g) => g.projects.length);
	}

	renderRow(p) {
		const link = h("a", {
			class: "pm-portfolio-name ellipsis",
			href: frappe.utils.get_form_link("Project", p.name),
			text: p.project_name || p.name,
			title: p.project_name || p.name,
			attrs: { "aria-haspopup": "dialog" },
			on: {
				click: (e) => {
					if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
					e.preventDefault();
					e.stopPropagation(); // the desk router would follow the link
					openProjectDialog(p.name, { on_saved: () => this.refresh() });
				},
			},
		});
		const sub = [p.name, p.customer].filter(Boolean).join(" · ");
		return h(
			"tr",
			{},
			h(
				"td",
				{ class: "pm-portfolio-health", attrs: { "data-label": __("Health") } },
				this.renderHealth(p)
			),
			h("th", { scope: "row" }, link, h("div", { class: "pm-portfolio-sub ellipsis", text: sub })),
			h("td", { attrs: { "data-label": __("Tasks") } }, this.renderTasks(p.tasks || {})),
			h("td", {
				class: "pm-portfolio-num",
				attrs: { "data-label": __("Logged", null, "PM View") },
				text: p.hours ? formatHours(p.hours) : "—",
			}),
			h("td", {
				class: "pm-portfolio-nowrap",
				attrs: { "data-label": __("Last Time Logged") },
				text: p.last_log ? frappe.datetime.str_to_user(p.last_log) : "—",
			}),
			h("td", { class: "pm-portfolio-why" }, this.renderWhy(p))
		);
	}

	renderHealth(p) {
		// grouped by health, the group header already carries the pill
		const cell = h(
			"div",
			{ class: "pm-portfolio-health-cell" },
			this.group === "health" ? null : healthPill(p.health)
		);
		if (p.overridden) {
			cell.append(
				h("span", {
					class: "pm-portfolio-edited",
					text: __("edited", null, "Project Health"),
					title: computedText(p),
				})
			);
		}
		if (frappe.model.can_write("Project")) {
			cell.append(
				h(
					"button",
					{
						type: "button",
						class: "pm-portfolio-edit",
						title: __("Change the health of {0}", [p.project_name || p.name], "Project Health"),
						attrs: { "aria-haspopup": "dialog" },
						on: { click: () => this.openHealthDialog(p) },
					},
					icon("pencil")
				)
			);
		}
		return cell;
	}

	renderTasks(counts) {
		const total = Object.entries(counts)
			.filter(([status]) => status === "Completed" || OPEN_TASKS.includes(status))
			.reduce((sum, [, n]) => sum + n, 0);
		if (!total) return h("span", { class: "pm-portfolio-sub", text: __("No tasks", null, "PM View") });
		const done = counts.Completed || 0;
		const doing = IN_PROGRESS_TASKS.reduce((sum, s) => sum + (counts[s] || 0), 0);
		const pct = (n) => `${(n / total) * 100}%`;
		return h(
			"div",
			{
				class: "pm-portfolio-tasks",
				title: __("{0} completed, {1} in progress, {2} tasks", [done, doing, total], "PM View"),
			},
			h(
				"span",
				{ class: "pm-portfolio-track", attrs: { "aria-hidden": "true" } },
				h("span", { class: "is-done", style: { width: pct(done) } }),
				h("span", { class: "is-doing", style: { width: pct(doing) } })
			),
			h("span", { class: "pm-portfolio-num", text: `${done} / ${total}` })
		);
	}

	renderWhy(p) {
		if (p.overridden && p.note) {
			return h("span", { class: "pm-portfolio-note", text: p.note });
		}
		const [first, ...others] = p.reasons || [];
		if (!first) return null;
		return h(
			"span",
			{
				class: ["pm-portfolio-reason", p.health === "At Risk" && "is-risk"],
				title: (p.reasons || []).map((r) => r.message).join("\n"),
			},
			first.message,
			others.length ? h("span", { class: "pm-portfolio-more", text: ` +${others.length}` }) : null
		);
	}

	openHealthDialog(p) {
		const dialog = new frappe.ui.Dialog({
			title: p.project_name || p.name,
			fields: [
				{
					fieldtype: "Select",
					fieldname: "health",
					label: __("Health of the week", null, "Project Health"),
					options: healthOptions().map(({ value, label }) => ({ value, label })),
					default: p.health,
					reqd: 1,
					description: computedText(p),
				},
				{ fieldtype: "Small Text", fieldname: "note", label: __("Note"), default: p.note || "" },
			],
			primary_action_label: __("Save"),
			primary_action: async ({ health, note }) => {
				dialog.disable_primary_action();
				try {
					await frappe.xcall(SET_STATUS, { project: p.name, health, note: note || null });
					dialog.hide();
					await this.refresh();
				} finally {
					dialog.enable_primary_action();
				}
			},
		});
		dialog.show();
	}
}
