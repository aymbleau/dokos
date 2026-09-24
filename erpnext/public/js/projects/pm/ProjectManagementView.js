// Copyright (c) 2025, Dokos and Contributors
// MIT License. See license.txt

import "./PMTaskAssignmentQuickEntryForm";
import { PMViewCalendar_Assignments } from "./PMViewCalendar_Assignments";
import { PMViewCalendar_Plan } from "./PMViewCalendar_Plan";
import { PMViewCalendar_Timelog } from "./PMViewCalendar_Timelog";
import { PMViewGrid_Timelog } from "./PMViewGrid_Timelog";
import { h } from "./PMRender";

/** @typedef {"plan" | "assign" | "log"} pm_mode_t */

/** @dokos: modes accepted from the URL (`?view=`). */
export const ALLOWED_MODES = /** @type {const} */ (["log", "assign", "plan"]);
/** @dokos: calendar class of each mode. */
const CALENDARS = {
	plan: PMViewCalendar_Plan,
	assign: PMViewCalendar_Assignments,
	log: PMViewCalendar_Timelog,
};
/** @dokos: layouts of the Log Time mode (user setting `pm_view.log_layout`). */
const LOG_LAYOUTS = { grid: PMViewGrid_Timelog, calendar: PMViewCalendar_Timelog };
/** @dokos: URL/route keys owned by the PM view, never list filters. */
const PM_ROUTE_KEYS = ["view", "date"];

const isValidMode = (v) => ALLOWED_MODES.includes(v); // @dokos
const isValidDate = (v) =>
	typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v) && moment(v, "YYYY-MM-DD", true).isValid(); // @dokos

export class ProjectManagementView extends frappe.views.ListView {
	constructor(opts) {
		super(opts);
		this._mode = this.default_mode;
		this._date = "";
		this.buttons = {};
		this.pm_buttons = []; // @dokos: page buttons added by the current mode
		this.restore_pm_route_state(); // @dokos
	}

	/** @dokos: Plan from the Project list, Log Time from the other lists (backward compatible). */
	get default_mode() {
		return this.doctype === "Project" ? "plan" : "log";
	}

	get mode() {
		return this._mode;
	}
	set mode(v) {
		this._mode = isValidMode(v) ? v : this.default_mode; // @dokos
		this.setActiveCalendar();
	}

	/** @dokos: "grid" (weekly grid) or "calendar" layout of the Log Time mode. */
	get log_layout() {
		const saved = frappe.get_user_settings(this.doctype, "pm_view")?.log_layout;
		const layout = this._log_layout || saved;
		return LOG_LAYOUTS[layout] ? layout : "grid";
	}
	set log_layout(layout) {
		if (!LOG_LAYOUTS[layout] || layout === this.log_layout) return;
		this._log_layout = layout;
		frappe.model.user_settings.save(this.doctype, "pm_view", { log_layout: layout });
		this.rebuildCalendar();
	}

	get date() {
		const dateObj = this.calendar?.fullcalendar?.getDate();
		const dateStr = dateObj && moment(dateObj).format("YYYY-MM-DD HH:mm:ss");
		return dateStr?.slice(0, 10) ?? this._date;
	}
	set date(v) {
		this._date = v;
		this.calendar?.fullcalendar?.gotoDate(v);
	}

	get_search_params() {
		const params = super.get_search_params();
		params.append("view", this.mode);
		// @dokos: don't write an empty `date=` (it can't be restored)
		const date = this.date;
		if (date) {
			params.append("date", date);
		}
		return params;
	}

	/**
	 * @dokos: read `view`/`date` from the URL (or `frappe.route_options`) and
	 * strip them so the list view doesn't turn them into filters.
	 * @returns {{mode?: string, date?: string}}
	 */
	pop_pm_route_state() {
		const state = {};
		const url = new URL(window.location.href);
		for (const key of PM_ROUTE_KEYS) {
			const value = url.searchParams.get(key) ?? frappe.route_options?.[key];
			if (value != null) {
				state[key === "view" ? "mode" : key] = value;
			}
			url.searchParams.delete(key);
			if (frappe.route_options) {
				delete frappe.route_options[key];
			}
		}
		if (url.href !== window.location.href) {
			history.replaceState(history.state, "", url.toString());
		}
		return state;
	}

	/** @dokos: apply the route state; before the first render only the backing fields are set. */
	restore_pm_route_state() {
		const { mode, date } = this.pop_pm_route_state();
		const new_mode = isValidMode(mode) ? mode : null;
		const new_date = isValidDate(date) ? date : null;

		if (!this.calendar) {
			if (new_mode) this._mode = new_mode;
			if (new_date) this._date = new_date;
			return;
		}
		// Move the current calendar first: a mode switch rebuilds on its displayed date.
		if (new_date) this.date = new_date;
		if (new_mode && new_mode !== this.mode) this.mode = new_mode;
	}

	/** @dokos: `view`/`date` are PM view state, not filters. */
	parse_filters_from_route_options() {
		this.restore_pm_route_state();
		return super.parse_filters_from_route_options();
	}

	setup_defaults() {
		super.setup_defaults();
		this.page_title = __("Project Management");
	}

	setup_view() {
		// Hide standard sort selectors that don't apply to calendar views
		if (this.sort_selector) {
			this.sort_selector.wrapper[0].classList.add("hidden");
		}
		this.setup_pm_header();
	}

	/** @dokos: the calendars load their own range: the list page-size buttons don't apply. */
	setup_paging_area() {
		super.setup_paging_area();
		// `hidden` is !important, it wins over the list's `$paging_area.toggle()`
		this.$paging_area.addClass("hidden");
	}

	setup_pm_header() {
		this.custom_header = document.createElement("div");
		this.custom_header.className = "pm-view-header flex flex-between p-3";

		// @dokos: Espresso segmented control (one pressed button per mode)
		const modes = [
			{ id: "plan", label: __("Plan", null, "PM View"), icon: "chart-gantt" },
			{ id: "assign", label: __("Assign", null, "PM View"), icon: "user-plus" },
			{ id: "log", label: __("Log Time", null, "PM View"), icon: "clock" },
		];
		const segmented = h("div", {
			class: "pm-segmented",
			attrs: { role: "group", "aria-label": __("Mode", null, "PM View") },
		});
		for (const m of modes) {
			const btn = h(
				"button",
				{
					type: "button",
					class: "pm-segmented-btn",
					attrs: { "aria-pressed": "false", "data-mode": m.id },
					on: { click: () => m.id !== this.mode && (this.mode = m.id) },
				},
				h("span", { class: "pm-icon", attrs: { "aria-hidden": "true" } }),
				h("span", { text: m.label })
			);
			btn.firstChild.innerHTML = frappe.utils.icon(m.icon, "sm"); // trusted sprite markup
			segmented.appendChild(btn);
			this.buttons[m.id] = btn;
		}
		this.custom_header.appendChild(segmented);

		this.legendContainer = document.createElement("div");
		this.legendContainer.className = "pm-legend-container flex align-center";
		this.custom_header.appendChild(this.legendContainer);

		// @dokos: Grid / Calendar switch of the Log Time mode
		this.layoutContainer = h("div", { class: "pm-layout-switch-container" });
		this.custom_header.appendChild(this.layoutContainer);

		this.$result[0].parentNode.insertBefore(this.custom_header, this.$result[0]);
	}

	async render() {
		if (this.calendar) {
			this.calendar.refresh();
			return;
		}
		await this.setActiveCalendar();
	}

	async setActiveCalendar() {
		for (const [key, btn] of Object.entries(this.buttons)) {
			btn.setAttribute("aria-pressed", key === this.mode ? "true" : "false"); // @dokos
		}

		await this.rebuildCalendar();
	}

	async rebuildCalendar() {
		this.update_url_with_filters();
		this._date = this.date; // @dokos: keep the displayed date when switching modes
		if (this.calendar?.destroy) {
			this.calendar.destroy();
		}

		this.legendContainer.innerHTML = "";
		this.render_layout_switch(); // @dokos

		// @dokos: the Log Time mode has two layouts
		const CalendarClass =
			this.mode === "log"
				? LOG_LAYOUTS[this.log_layout]
				: CALENDARS[this.mode] || PMViewCalendar_Timelog;

		this.calendar = new CalendarClass({
			page: this.page,
			view: this,
			parent: this.$result,
		});

		if (this.calendar.setupLegend) {
			this.calendar.setupLegend(this.legendContainer);
		}

		await this.calendar.make();

		this.setup_pm_actions(); // @dokos
	}

	/** @dokos: Grid / Calendar segmented control, only in the Log Time mode. */
	render_layout_switch() {
		this.layoutContainer.replaceChildren();
		if (this.mode !== "log") return;
		const group = h("div", {
			class: "pm-segmented pm-layout-switch",
			attrs: { role: "group", "aria-label": __("Layout", null, "PM View") },
		});
		for (const [layout, label] of [
			["grid", __("Grid", null, "PM View")],
			["calendar", __("Calendar")],
		]) {
			group.appendChild(
				h("button", {
					type: "button",
					class: "pm-segmented-btn",
					text: label,
					attrs: { "aria-pressed": layout === this.log_layout ? "true" : "false" },
					on: { click: () => (this.log_layout = layout) },
				})
			);
		}
		this.layoutContainer.appendChild(group);
	}

	/** @dokos: an inner page button owned by the current mode (removed on mode change). */
	add_pm_button(label, action) {
		const button = this.page.add_inner_button(label, action);
		if (button) this.pm_buttons.push({ label, button });
	}

	/** @dokos: remove the mode's inner buttons and their mobile menu items. */
	clear_pm_buttons() {
		for (const { label, button } of this.pm_buttons) {
			button.remove();
			this.page.menu
				?.find(`.menu-item-label[data-label="${encodeURIComponent(label)}"]`)
				.closest("li")
				.remove();
		}
		this.pm_buttons = [];
	}

	/** @dokos: primary (and secondary) page actions of the current mode. */
	setup_pm_actions() {
		this.page.clear_secondary_action();
		this.clear_pm_buttons();
		if (this.mode === "log" && this.calendar?.getPageActions) {
			// weekly grid: Add Entry + Fill from assignments / Submit / Cancel Timesheet
			this.page.set_primary_action(__("Add Entry"), () => this.calendar.openTimeLogDialog());
			for (const { label, action } of this.calendar.getPageActions()) {
				this.add_pm_button(label, action);
			}
			return;
		}
		if (this.mode === "plan") {
			this.page.set_primary_action(__("Add Assignment"), () => this.calendar.openAssignment({}));
			if (frappe.model.can_create("Project")) {
				this.page.set_secondary_action(
					__("Project"),
					() => this.calendar.openProjectQuickEntry(),
					"plus"
				);
			}
			return;
		}
		const btn_label = this.mode === "assign" ? __("Add Assignment") : __("Add Entry");
		this.page.set_primary_action(btn_label, () => {
			this.calendar.eventSources[0].doGuiCreateDocument();
		});
	}
}

frappe.views.registerCustomListView?.(
	"Project Management",
	"pm",
	"chart-gantt", // @dokos: lucide sprite (es-line-* icons no longer exist)
	ProjectManagementView,
	(listViewSelect) => {
		return {
			label: "Project Management",
			condition: ["Project", "Task", "Task Assignment", "Timesheet"].includes(listViewSelect.doctype),
			action: () => listViewSelect.set_route("pm"),
			current_view_handler: () => {},
		};
	}
);
