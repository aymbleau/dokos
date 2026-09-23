// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt
// @dokos: DOM helpers shared by the Project Management view modes and dialogs.
// Everything is built with DOM APIs (textContent / attributes): user data is never
// injected as HTML.

import { hashColor } from "./PMViewEventSource";

/**
 * @dokos: create an element.
 * @param {string} tag
 * @param {Object} [props] `class`, `text`, `title`, `style` (object), `attrs` (object),
 *   `on` (object of listeners); other keys are set as properties.
 * @param {...(Node|string|null|undefined|false)} children
 * @returns {HTMLElement}
 */
export function h(tag, props = {}, ...children) {
	const node = document.createElement(tag);
	for (const [key, value] of Object.entries(props || {})) {
		if (value == null || value === false) continue;
		if (key === "class") node.className = Array.isArray(value) ? value.filter(Boolean).join(" ") : value;
		else if (key === "text") node.textContent = value;
		else if (key === "style") {
			// custom properties (--x) need setProperty, Object.assign ignores them
			for (const [prop, v] of Object.entries(value)) {
				if (v == null) continue;
				if (prop.startsWith("--")) node.style.setProperty(prop, v);
				else node.style[prop] = v;
			}
		} else if (key === "attrs") {
			for (const [name, v] of Object.entries(value)) {
				if (v != null && v !== false) node.setAttribute(name, v === true ? "" : String(v));
			}
		} else if (key === "on") {
			for (const [event, listener] of Object.entries(value)) node.addEventListener(event, listener);
		} else node[key] = value;
	}
	for (const child of children.flat()) {
		if (child == null || child === false) continue;
		node.append(child instanceof Node ? child : document.createTextNode(String(child)));
	}
	return node;
}

/** @dokos: an icon of the desk sprite (trusted markup from frappe.utils.icon). */
export function icon(name, size = "sm") {
	const span = document.createElement("span");
	span.className = "pm-icon";
	span.setAttribute("aria-hidden", "true");
	span.innerHTML = frappe.utils.icon(name, size);
	return span;
}

/**
 * @dokos: "6h", "1h30", "45m" from a number of minutes.
 * @param {number} minutes
 */
export function formatMinutes(minutes) {
	minutes = Math.round(Number(minutes) || 0);
	const sign = minutes < 0 ? "-" : "";
	minutes = Math.abs(minutes);
	const hours = Math.floor(minutes / 60);
	const rest = minutes % 60;
	if (!hours) return `${sign}${rest}m`;
	return rest ? `${sign}${hours}h${String(rest).padStart(2, "0")}` : `${sign}${hours}h`;
}

/** @dokos: "12h" / "7.5h" from a number of hours. */
export function formatHours(hours) {
	const value = Math.round((Number(hours) || 0) * 100) / 100;
	return `${value}h`;
}

/**
 * @dokos: color of an activity type: its own `color`, else a stable hash color.
 * @param {string?} activityType
 * @param {string?} color
 */
export function activityColor(activityType, color) {
	if (color && frappe.ui.color.validate_hex(color)) return color;
	if (color) return frappe.ui.color.get_color_shade(color, "default") || hashColor(activityType);
	return activityType ? hashColor(activityType) : "var(--gray-500)";
}

let activityTypesPromise = null;
/**
 * @dokos: `{name: color}` of the enabled activity types (cached for the page life).
 * @returns {Promise<Record<string, string>>}
 */
export function getActivityTypeColors() {
	if (!activityTypesPromise) {
		activityTypesPromise = frappe.db
			.get_list("Activity Type", {
				fields: ["name", "color"],
				filters: { disabled: 0 },
				limit: 500,
			})
			.then((rows) => Object.fromEntries((rows || []).map((r) => [r.name, r.color])))
			.catch(() => {
				activityTypesPromise = null;
				return {};
			});
	}
	return activityTypesPromise;
}

/** @dokos: forget the cached activity type colors (after an Activity Type change). */
export function clearActivityTypeColors() {
	activityTypesPromise = null;
}

/**
 * @dokos: work chip "6h · Design" (hours on the first line, activity type below).
 * @param {Object} opts
 * @param {number} opts.minutes
 * @param {string?} [opts.activityType]
 * @param {string} [opts.suffix] appended to the hours (e.g. "/d")
 * @returns {HTMLElement}
 */
export function renderChip({ minutes, activityType, suffix = "" }) {
	return h(
		"div",
		{ class: "pm-chip-body" },
		h("span", { class: "pm-chip-hours", text: formatMinutes(minutes) + suffix }),
		activityType ? h("span", { class: "pm-chip-type ellipsis", text: __(activityType) }) : null
	);
}

/** @dokos: small colored square used in legends and activity type chips. */
export function swatch(color) {
	return h("span", {
		class: "pm-swatch",
		attrs: { "aria-hidden": "true" },
		style: { "--pm-color": color },
	});
}

/**
 * @dokos: avatar of an employee (image, else initials on a palette color).
 * @param {{employee_name?: string, image?: string, employee?: string}} person
 * @param {"xs"|"sm"|"md"} [size]
 */
export function avatar(person, size = "sm") {
	const name = person?.employee_name || person?.employee || "?";
	const node = h("span", {
		class: ["avatar", `pm-avatar pm-avatar--${size}`],
		title: name,
	});
	const frame = h("span", { class: "avatar-frame" });
	if (person?.image) {
		frame.style.backgroundImage = `url("${encodeURI(person.image)}")`;
		frame.style.backgroundSize = "cover";
	} else {
		const [bg, fg] = frappe.get_palette(name) || [];
		frame.classList.add("standard-image");
		if (bg) frame.style.backgroundColor = `var(${bg})`;
		if (fg) frame.style.color = `var(${fg})`;
		frame.textContent = frappe.get_abbr(name, 2);
	}
	node.append(frame);
	return node;
}

/**
 * @dokos: overlapping avatars; the overflow is shown as "+N".
 * @param {Array} people
 * @param {number} [limit]
 */
export function avatarStack(people, limit = 3) {
	const stack = h("span", { class: "pm-avatar-stack" });
	(people || []).slice(0, limit).forEach((p) => stack.append(avatar(p, "xs")));
	const extra = (people || []).length - limit;
	if (extra > 0) {
		stack.append(
			h(
				"span",
				{
					class: "avatar pm-avatar pm-avatar--xs",
					title: people
						.slice(limit)
						.map((p) => p.employee_name || p.employee)
						.join(", "),
				},
				h("span", { class: "avatar-frame standard-image", text: `+${extra}` })
			)
		);
	}
	return stack;
}

const PROJECT_STATUS_COLORS = {
	Open: "green",
	"On hold": "orange",
	Completed: "blue",
	Cancelled: "gray",
};
/** @dokos: status pill of a Project. */
export function projectStatusPill(status) {
	if (!status) return null;
	return h("span", {
		class: ["pm-pill", `pm-pill--${PROJECT_STATUS_COLORS[status] || "gray"}`],
		text: __(status),
	});
}

const TASK_STATUS_CLASS = {
	Open: "open",
	Working: "working",
	"Pending Review": "review",
	Overdue: "overdue",
	Completed: "done",
	Cancelled: "cancelled",
	Template: "open",
};
/** @dokos: status dot of a Task (the status is its accessible label). */
export function taskStatusDot(status) {
	return h("span", {
		class: ["pm-status-dot", `pm-status-dot--${TASK_STATUS_CLASS[status] || "open"}`],
		title: __(status || "Open"),
		attrs: { role: "img", "aria-label": __(status || "Open") },
	});
}

/** @dokos: YYYY-MM-DD of a Date / moment-able value. */
export function ymd(date) {
	return moment(date).format("YYYY-MM-DD");
}

/**
 * @dokos: every ISO day of the inclusive range [start, end].
 * @returns {string[]}
 */
export function daysBetween(start, end) {
	const out = [];
	if (!start || !end) return out;
	const cursor = moment(start, "YYYY-MM-DD");
	const last = moment(end, "YYYY-MM-DD");
	for (let i = 0; cursor.isSameOrBefore(last, "day") && i < 400; i++) {
		out.push(cursor.format("YYYY-MM-DD"));
		cursor.add(1, "day");
	}
	return out;
}
