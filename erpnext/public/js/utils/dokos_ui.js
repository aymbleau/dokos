// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.provide("erpnext.dokos");

// @dokos: the one façade every Dokos desk component draws with.
//
// Same contract as `pe_ui` / `je_ui`, generalised: components call `erpnext.dokos.ui.*` and
// never `frappe.ui.<builder>` directly, so the component files stay BYTE-IDENTICAL across
// branches and only this file (plus `scss/dokos/_espresso.scss`) changes with the host
// framework. On Dodock `develop` the builders below delegate to the Espresso component library
// (`frappe/public/js/frappe/ui/components/*`); on `v5-dev`, where that library does not exist,
// the same entry points are hand-built against the Espresso tokens.
//
// Contract:
//   - every builder returns a jQuery object; builders with an `.html()` twin also return a
//     markup string for template literals (badge/pill, button, alert, skeleton, progress,
//     stat, timeline);
//   - `stepper`, `tab_buttons` and `progress` expose their instance on `$el.data(...)`
//     ("es-stepper", "es-tab-buttons", "es-progress") for set_current / set_value;
//   - `status_theme()` is the single status → colour map (design page, "Status vocabulary").
//     Pills, bars and timeline dots all resolve through it.
//
// `TestDokosEspressoUI.test_facade_covers_every_call_site` asserts that every
// `erpnext.dokos.ui.<name>` used anywhere in the app is provided here.
//
// Design reference: https://claude.ai/artifact/WHZhFPAttov2VrpbXu9RwC

(() => {
	// Status (English doc value, case-insensitive) → theme. Unknown statuses fall back to gray.
	// gray  = not started / inactive / cancelled
	// blue  = running normally, informational
	// amber = waiting on someone, partial
	// green = done, balanced, covered
	// red   = needs action now
	const STATUS_THEMES = {
		gray: [
			"draft",
			"cancelled",
			"canceled",
			"stopped",
			"closed",
			"not started",
			"not used",
			"template",
			"disabled",
			"inactive",
			"draft invoices",
			"unknown",
		],
		blue: [
			"open",
			"in process",
			"in progress",
			"working",
			"started",
			"queued",
			"processing",
			"initiated",
			"material transferred",
			"work in progress",
			"not started yet",
			"trial",
			"submitted",
			"to deliver and bill",
			"to bill",
			"to deliver",
			"to receive and bill",
			"to receive",
			"prepared",
			"declared",
		],
		amber: [
			"requested",
			"pending",
			"pending review",
			"partially paid",
			"partly paid",
			"partially received",
			"partially delivered",
			"partially ordered",
			"partially reconciled",
			"unreconciled",
			"under-consumed",
			"under consumed",
			"upcoming",
			"billable",
			"payable",
			"cancelled and billable",
			"on hold",
			"hold",
			"unpaid",
			"past due date",
			"to verify",
		],
		green: [
			"paid",
			"completed",
			"complete",
			"reconciled",
			"match",
			"matched",
			"active",
			"accepted",
			"passed",
			"delivered",
			"received",
			"billed",
			"covered",
			"achieved",
			"balanced",
			"configured",
			"settled",
		],
		red: [
			"overdue",
			"failed",
			"rejected",
			"expired",
			"shortage",
			"missing",
			"over-consumed",
			"over consumed",
			"added",
			"added (not in bom)",
			"unbalanced",
			"error",
			"billing failed",
			"late",
			"blocked",
		],
	};

	const STATUS_INDEX = {};
	Object.entries(STATUS_THEMES).forEach(([theme, statuses]) =>
		statuses.forEach((status) => (STATUS_INDEX[status] = theme))
	);

	// Legacy indicator colours (frappe.ui.form indicator / indicator-pill) → Espresso theme.
	const INDICATOR_THEMES = {
		green: "green",
		blue: "blue",
		"light-blue": "blue",
		cyan: "blue",
		purple: "blue",
		violet: "blue",
		orange: "amber",
		yellow: "amber",
		amber: "amber",
		red: "red",
		pink: "red",
		gray: "gray",
		grey: "gray",
		darkgrey: "gray",
	};

	const THEMES = ["gray", "blue", "green", "amber", "red"];

	function status_theme(status, fallback = "gray") {
		if (!status) return fallback;
		return STATUS_INDEX[String(status).trim().toLowerCase()] || fallback;
	}

	// Theme → legacy indicator colour, for APIs that still take one (frm.page.set_indicator,
	// list get_indicator, set_indicator_formatter). "amber" is spelled "orange" there.
	const INDICATOR_COLORS = { gray: "gray", blue: "blue", green: "green", amber: "orange", red: "red" };
	function indicator_color(status_or_theme) {
		const theme = THEMES.includes(status_or_theme) ? status_or_theme : status_theme(status_or_theme);
		return INDICATOR_COLORS[theme] || "gray";
	}

	function indicator_theme(color) {
		return INDICATOR_THEMES[String(color || "").toLowerCase()] || "gray";
	}

	// Resolve opts.theme / opts.status / opts.indicator to one of THEMES.
	function resolve_theme(opts = {}) {
		if (opts.theme && THEMES.includes(opts.theme)) return opts.theme;
		if (opts.indicator) return indicator_theme(opts.indicator);
		if (opts.status) return status_theme(opts.status);
		return "gray";
	}

	// A status pill. `label` defaults to the translated status.
	// opts: { label?, status?, theme?, indicator?, size?, icon?, title?, css_class? }
	function pill_opts(opts = {}) {
		return {
			label: opts.label ?? (opts.status ? __(opts.status) : ""),
			theme: resolve_theme(opts),
			variant: opts.variant || "subtle",
			size: opts.size || "sm",
			icon: opts.icon,
			title: opts.title,
			css_class: opts.css_class,
			attrs: opts.attrs,
		};
	}

	// No label and no icon → nothing at all, rather than an empty grey capsule (rows whose
	// status field is blank).
	const is_empty = (o) => !o.label && !o.icon;
	function pill(opts) {
		const o = pill_opts(opts);
		return is_empty(o) ? $() : frappe.ui.badge(o);
	}
	pill.html = (opts) => {
		const o = pill_opts(opts);
		return is_empty(o) ? "" : frappe.ui.badge.html(o);
	};

	// Banner. `theme` follows the pill vocabulary ("amber" for warnings).
	function alert_opts(opts = {}) {
		const theme = opts.status || opts.indicator ? resolve_theme(opts) : opts.theme;
		return { ...opts, theme: theme === "gray" ? undefined : theme };
	}
	function alert(opts) {
		return frappe.ui.alert(alert_opts(opts));
	}
	alert.html = (opts) => frappe.ui.alert.html(alert_opts(opts));

	// Progress bar coloured through the status map: { value, theme?|status?, size?, label?, hint? }
	function progress(opts = {}) {
		const tone = resolve_theme(opts);
		const $el = frappe.ui.progress({ ...opts, theme: undefined });
		$el.addClass("dk-progress").attr("data-tone", tone);
		return $el;
	}
	progress.html = (opts = {}) => {
		const tone = resolve_theme(opts);
		const value = Math.min(Math.max(flt(opts.value), 0), 100);
		const size = opts.size && opts.size !== "sm" ? ` data-size="${opts.size}"` : "";
		const label = opts.label ? ` aria-label="${frappe.utils.escape_html(opts.label)}"` : "";
		return `<div class="es-progress dk-progress ${opts.css_class || ""}" data-tone="${tone}">
			<div class="es-progress__track"${size} role="progressbar" aria-valuemin="0"
				aria-valuemax="100" aria-valuenow="${value}"${label}>
				<div class="es-progress__fill" style="width: ${value}%"></div>
			</div>
		</div>`;
	};

	function stepper(opts) {
		return frappe.ui.stepper(opts);
	}

	function tab_buttons(opts) {
		return frappe.ui.tab_buttons(opts);
	}

	function button(opts) {
		return frappe.ui.button(opts);
	}
	button.html = (opts) => frappe.ui.button.html(opts);

	// A link that looks like a button: navigation stays a real <a> (middle-click, copy link,
	// open in new tab) instead of a <button> calling window.open.
	// { label, href, icon?, icon_right?, variant?, title?, css_class?, new_tab?, attrs? }
	function link_button_html(opts = {}) {
		const escape = frappe.utils.escape_html;
		const icon = (name) => (name ? frappe.utils.icon(name, "sm", "", "", "", true) : "");
		const attrs = [`href="${escape(opts.href || "#")}"`];
		if (opts.variant && opts.variant !== "subtle") attrs.push(`data-variant="${opts.variant}"`);
		if (opts.title) attrs.push(`title="${escape(opts.title)}"`);
		if (opts.new_tab) attrs.push('target="_blank" rel="noopener noreferrer"');
		Object.entries(opts.attrs || {}).forEach(([key, value]) =>
			attrs.push(value === true ? escape(key) : `${escape(key)}="${escape(value)}"`)
		);
		const classes = escape(["es-button", opts.css_class].filter(Boolean).join(" "));
		const label = opts.label ? `<span class="es-button__label">${escape(opts.label)}</span>` : "";
		return `<a class="${classes}" ${attrs.join(" ")}>${icon(opts.icon)}${label}${icon(
			opts.icon_right
		)}</a>`;
	}
	function link_button(opts) {
		return $(link_button_html(opts));
	}
	link_button.html = link_button_html;

	// Money in a currency's own number-format precision. Plain format_currency falls back to
	// float_precision (3) when currency_precision is unset, which printed "775 609,875 €".
	function format_money(value, currency) {
		const decimals = get_number_format_info(get_number_format(currency)).precision;
		return format_currency(value, currency, decimals);
	}

	function format_percent(value, decimals = 2) {
		return `${format_number(value, null, decimals)} %`;
	}

	function empty_state(opts) {
		return frappe.ui.empty_state(opts);
	}

	function skeleton(opts) {
		return frappe.ui.skeleton(opts);
	}
	skeleton.html = (opts) => frappe.ui.skeleton.html(opts);

	// KPI tile: { label, value (pre-formatted HTML from format_currency etc.), delta?, tone? }
	// `tone` colours the VALUE ("red" for a negative margin); there is no decorative stripe.
	function stat_html({ label, value, delta, tone } = {}) {
		const tone_attr = tone && tone !== "gray" ? ` data-tone="${tone}"` : "";
		return `<div class="dk-stat">
			<span class="dk-stat__label">${frappe.utils.escape_html(label || "")}</span>
			<span class="dk-stat__value"${tone_attr}>${value ?? "—"}</span>
			${delta ? `<span class="dk-stat__delta">${delta}</span>` : ""}
		</div>`;
	}
	function stat(opts) {
		return $(stat_html(opts));
	}
	stat.html = stat_html;

	function stat_grid(items = []) {
		return $(`<div class="dk-stat-grid">${items.map(stat_html).join("")}</div>`);
	}

	// Timeline: [{ label (HTML), time?, status?|theme? }]
	function timeline_html(items = []) {
		return `<div class="dk-timeline">${items
			.map((item) => {
				const tone = resolve_theme(item);
				const tone_attr = tone !== "gray" ? ` data-tone="${tone}"` : "";
				return `<div class="dk-tl">
					<span class="dk-tl__dot"${tone_attr}></span>
					<span>${item.label || ""}</span>
					<span class="dk-tl__time">${item.time || ""}</span>
				</div>`;
			})
			.join("")}</div>`;
	}
	function timeline(items) {
		return $(timeline_html(items));
	}
	timeline.html = timeline_html;

	// Section header: { title, meta?, actions? (jQuery|Element|string) }
	function section_header({ title, meta, actions } = {}) {
		const $h = $(`<div class="dk-sh">
			<span class="dk-sh__title">${frappe.utils.escape_html(title || "")}</span>
			${meta ? `<span class="dk-sh__meta">${frappe.utils.escape_html(meta)}</span>` : ""}
			<span class="dk-sh__actions"></span>
		</div>`);
		if (actions) $h.find(".dk-sh__actions").append(actions);
		return $h;
	}

	// Slide-in panel scaffold for dodock_drawer content: returns the parts to fill.
	// { title, on_close? } → { $el, $header, $title, $body, $footer }
	function panel({ title, on_close } = {}) {
		const $el = $(`<div class="dk-panel">
			<div class="dk-panel__header">
				<span class="dk-sh__title dk-panel__title"></span>
			</div>
			<div class="dk-panel__body"></div>
			<div class="dk-panel__footer"></div>
		</div>`);
		$el.find(".dk-panel__title").text(title || "");
		if (on_close) {
			$el.find(".dk-panel__header").append(
				button({
					icon: "x",
					variant: "ghost",
					title: __("Close"),
					css_class: "ml-auto",
					onclick: on_close,
				})
			);
		}
		return {
			$el,
			$header: $el.find(".dk-panel__header"),
			$title: $el.find(".dk-panel__title"),
			$body: $el.find(".dk-panel__body"),
			$footer: $el.find(".dk-panel__footer"),
		};
	}

	erpnext.dokos.ui = {
		status_theme,
		indicator_theme,
		indicator_color,
		pill,
		badge: pill,
		alert,
		progress,
		stepper,
		tab_buttons,
		button,
		link_button,
		format_money,
		format_percent,
		empty_state,
		skeleton,
		stat,
		stat_grid,
		timeline,
		section_header,
		panel,
	};
})();
