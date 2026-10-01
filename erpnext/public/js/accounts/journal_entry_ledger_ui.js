// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.provide("erpnext.dokos");

// @dokos: the visual primitives the Journal Entry ledger overlay draws with — v5-dev build.
//
// `journal_entry_ledger.js` is BYTE-IDENTICAL to the develop version and must stay that way:
// it never touches `frappe.ui.*` for presentation, it calls `erpnext.dokos.je_ui.*`. On develop
// this file is a one-line delegation per primitive, because Dodock develop ships the Espresso
// component library. THIS branch ships none of it — `frappe/public/js/frappe/ui/components/`
// does not exist on v5-dev and `frappe.ui.button` / `badge` / `alert` / `dropdown` /
// `Popover` / `HoverCard` / `empty_state` / `skeleton` / `toast` are undefined — so the same
// nine entry points are implemented here by hand.
//
// What v5-dev DOES ship and what these implementations lean on:
//   - the Espresso design tokens (frappe/public/scss/espresso/_colors.scss & co), so every
//     colour below resolves to a CSS variable and follows the active theme;
//   - the Lucide sprite (frappe/public/icons/lucide.svg, 2850 symbols) via frappe.utils.icon();
//   - frappe.show_alert(), which backs `toast`.
//
// Contract the overlay depends on — do not change without changing the develop façade too:
//   - every builder returns a jQuery object ready to `.append()`;
//   - `badge` puts the trailing affix in `.es-badge__affix`, and that node is the ONLY
//     pointer-reactive part of the badge — the overlay binds the chip's clear action to it;
//   - `empty_state` copies each action's `css_class` onto its button — the overlay binds its
//     clicks through those hooks;
//   - `dropdown` takes an existing `trigger` and RETURNS it, so the overlay keeps the handle
//     it repaints when the selection changes (`sync_pickers()`) and focuses from the
//     missing-journal banner (`focus_journal_picker()`).
//
// `TestDokosJournalEntryLedgerUX.test_facade_covers_every_call_site` asserts that every
// `je_ui.<name>` the overlay calls exists here — this file falling behind the shared overlay
// is a BLANK entry screen, and a silent one, since `render()` is wrapped in a try/catch.
//
// Loaded before the overlay via the `doctype_js` list in hooks.py.

(() => {
	const esc = (value) => frappe.utils.escape_html(String(value == null ? "" : value));
	const icon = (name, size) => (name ? frappe.utils.icon(name, size || "sm") : "");

	const set_data = ($el, key, value) => {
		if (value) $el.attr(`data-${key}`, value);
	};

	// ── button ───────────────────────────────────────────────────────────────────
	function button(opts = {}) {
		const $el = $('<button type="button" class="je-btn"></button>');
		set_data($el, "variant", opts.variant || "subtle");
		set_data($el, "size", opts.size || "sm");
		set_data($el, "theme", opts.theme);
		if (opts.css_class) $el.addClass(opts.css_class);
		if (opts.title) $el.attr("title", opts.title);
		if (opts.disabled) $el.prop("disabled", true);

		const left = opts.icon_left || opts.icon;
		const parts = [
			left ? icon(left, "xs") : "",
			opts.label ? `<span class="je-btn__label">${esc(opts.label)}</span>` : "",
			opts.icon_right ? icon(opts.icon_right, "xs") : "",
		];
		$el.html(parts.join(""));
		// An icon with no label is a square icon-button; give it an accessible name.
		if (!opts.label && (left || opts.icon_right)) {
			$el.attr("data-icon-button", "true");
			if (opts.title) $el.attr("aria-label", opts.title);
		}

		if (opts.onclick) {
			$el.on("click", (e) => {
				const result = opts.onclick(e);
				// A promise-returning handler shows the busy state until it settles, matching
				// the Espresso behaviour the overlay relies on for Save / Submit.
				if (result && typeof result.then === "function") {
					$el.prop("disabled", true).attr("aria-busy", "true");
					result.finally(() => $el.prop("disabled", false).removeAttr("aria-busy"));
				}
			});
		}
		return $el;
	}

	// ── badge ────────────────────────────────────────────────────────────────────
	function badge(opts = {}) {
		const $el = $('<span class="je-badge"></span>');
		set_data($el, "theme", opts.theme || "gray");
		set_data($el, "size", opts.size || "md");
		set_data($el, "variant", opts.variant || "subtle");
		if (opts.css_class) $el.addClass(opts.css_class);
		if (opts.title) $el.attr("title", opts.title);

		const left = opts.icon_left || opts.icon;
		const label = opts.label ? `<span class="je-badge__label">${esc(opts.label)}</span>` : "";
		// The affix is a separate node on purpose: it is the only part that takes pointer
		// events, so a caller can turn it into a clear/dismiss control.
		const affix = opts.icon_right
			? `<span class="es-badge__affix">${icon(opts.icon_right, "xs")}</span>`
			: "";
		$el.html([left ? icon(left, "xs") : "", label, affix].join(""));
		if (!opts.label && opts.title) $el.attr("aria-label", opts.title);
		return $el;
	}

	// ── alert ────────────────────────────────────────────────────────────────────
	const ALERT_ICONS = {
		red: "circle-alert",
		amber: "triangle-alert",
		yellow: "triangle-alert",
		blue: "info",
		green: "check",
	};

	function alert(opts = {}) {
		const theme = opts.theme === "yellow" ? "amber" : opts.theme;
		const $el = $('<div class="je-alert"></div>');
		set_data($el, "theme", theme);
		set_data($el, "variant", opts.variant || "subtle");
		if (opts.css_class) $el.addClass(opts.css_class);

		const name = opts.icon || (theme && ALERT_ICONS[theme]);
		$el.html(
			[
				name ? `<span class="je-alert__icon">${icon(name, "sm")}</span>` : "",
				'<div class="je-alert__content">',
				opts.title ? `<span class="je-alert__title">${esc(opts.title)}</span>` : "",
				opts.description ? `<p class="je-alert__description">${esc(opts.description)}</p>` : "",
				"</div>",
			].join("")
		);

		if (opts.footer) {
			const footer = typeof opts.footer === "function" ? opts.footer() : opts.footer;
			$('<div class="je-alert__footer"></div>').append(footer).appendTo($el);
		}
		return $el;
	}

	// ── empty state ──────────────────────────────────────────────────────────────
	function empty_state(opts = {}) {
		const $el = $('<div class="je-empty"></div>');
		if (opts.css_class) $el.addClass(opts.css_class);
		if (opts.icon) {
			$(`<div class="je-empty__icon">${icon(opts.icon, "md")}</div>`).appendTo($el);
		}
		$('<div class="je-empty__title"></div>')
			.text(opts.title || "")
			.appendTo($el);
		if (opts.description) {
			$('<div class="je-empty__description"></div>').text(opts.description).appendTo($el);
		}
		const actions = opts.actions || [];
		if (actions.length) {
			const $row = $('<div class="je-empty__actions"></div>').appendTo($el);
			actions.forEach((action) => {
				// css_class is the caller's hook — the overlay delegates clicks through it.
				$row.append(
					button({
						label: action.label,
						variant: action.variant || "subtle",
						theme: action.theme,
						icon: action.icon,
						size: "sm",
						css_class: action.css_class,
						onclick: action.onclick,
					})
				);
			});
		}
		return $el;
	}

	// ── skeleton ─────────────────────────────────────────────────────────────────
	const LENGTH = /^[\d.]+(px|rem|em|%|vh|vw|ch)?$/;

	function skeleton(opts = {}) {
		const $el = $('<div class="je-skeleton" aria-hidden="true"></div>');
		if (opts.css_class) $el.addClass(opts.css_class);
		// Only accept a plain CSS length, so nothing can smuggle extra declarations in.
		if (opts.width && LENGTH.test(opts.width)) $el.css("width", opts.width);
		if (opts.height && LENGTH.test(opts.height)) $el.css("height", opts.height);
		return $el;
	}

	// ── popover ──────────────────────────────────────────────────────────────────
	class Popover {
		constructor(opts = {}) {
			this.opts = opts;
			this.$trigger = $(opts.trigger);
			this.$panel = null;
			this.$trigger.on("click", (e) => {
				e.preventDefault();
				e.stopPropagation();
				this.toggle();
			});
		}

		toggle() {
			this.$panel ? this.close("owner") : this.open();
		}

		open() {
			const content = typeof this.opts.content === "function" ? this.opts.content() : this.opts.content;
			this.$panel = $('<div class="je-popover"></div>');
			if (this.opts.css_class) this.$panel.addClass(this.opts.css_class);
			this.$panel.append(typeof content === "string" ? $("<div></div>").text(content) : content);
			$("body").append(this.$panel);
			this.place();

			this._on_doc = (e) => {
				if (this.$panel && !$.contains(this.$panel[0], e.target) && !this.$trigger.is(e.target)) {
					this.close("outside");
				}
			};
			this._on_key = (e) => {
				if (e.key === "Escape") {
					this.close("escape");
					// Hand focus back to the chip, or the user is stranded.
					this.$trigger.trigger("focus");
				}
			};
			// Deferred so the click that opened the panel does not immediately close it.
			setTimeout(() => document.addEventListener("click", this._on_doc), 0);
			document.addEventListener("keydown", this._on_key);

			this.$panel.find("input, select, textarea, button").first().trigger("focus");
			this.opts.on_open && this.opts.on_open();
		}

		place() {
			const t = this.$trigger[0].getBoundingClientRect();
			const offset = this.opts.offset == null ? 4 : this.opts.offset;
			const side = this.opts.side || "bottom";
			const align = this.opts.align || "start";
			const w = this.$panel.outerWidth();
			const h = this.$panel.outerHeight();

			let top = side === "top" ? t.top - h - offset : t.bottom + offset;
			let left = t.left;
			if (side === "left") {
				left = t.left - w - offset;
				top = t.top;
			} else if (side === "right") {
				left = t.right + offset;
				top = t.top;
			} else if (align === "center") {
				left = t.left + t.width / 2 - w / 2;
			} else if (align === "end") {
				left = t.right - w;
			}

			// Keep the panel on screen.
			const pad = 8;
			left = Math.max(pad, Math.min(left, window.innerWidth - w - pad));
			top = Math.max(pad, Math.min(top, window.innerHeight - h - pad));
			this.$panel.css({ top: top + window.scrollY, left: left + window.scrollX });
		}

		close(reason) {
			if (!this.$panel) return;
			document.removeEventListener("click", this._on_doc);
			document.removeEventListener("keydown", this._on_key);
			this.$panel.remove();
			this.$panel = null;
			this.opts.on_close && this.opts.on_close(reason);
		}
	}

	// ── dropdown ─────────────────────────────────────────────────────────────────
	// A menu hung on a trigger button — the journal and entry-type pickers. Built on
	// Popover, which already owns placement, the outside click and Escape; this adds the
	// rows, the roving focus and closing on activation.
	//
	// The item shape mirrors the Espresso MenuItem the develop façade forwards to, so the
	// overlay stays byte-identical: { label, icon, description, selected, disabled, onclick },
	// plus { group, options } sections. Anything the overlay does not pass (submenus, hrefs,
	// shortcuts, async options) is deliberately absent — add it here when a caller needs it.
	class Dropdown extends Popover {
		constructor(opts = {}) {
			super({
				...opts,
				css_class: ["je-menu-panel", opts.css_class].filter(Boolean).join(" "),
			});
			// Popover reads `content` at open time, so binding it after super() is enough.
			this.opts.content = () => this.build_menu();
			this.$trigger.attr("aria-haspopup", "menu").attr("aria-expanded", "false");
		}

		open() {
			super.open();
			this.$trigger.attr("aria-expanded", "true");
		}

		close(reason) {
			const was_open = Boolean(this.$panel);
			super.close(reason);
			if (was_open) this.$trigger.attr("aria-expanded", "false");
		}

		build_menu() {
			const $menu = $('<div class="je-menu" role="menu"></div>');
			const options = typeof this.opts.options === "function" ? this.opts.options() : this.opts.options;
			(options || []).forEach((option) => {
				if (!option) return;
				if (option.options) {
					$('<div class="je-menu__group" role="presentation"></div>')
						.text(option.group || "")
						.appendTo($menu);
					option.options.forEach((child) => $menu.append(this.build_row(child)));
					return;
				}
				$menu.append(this.build_row(option));
			});
			this.bind_keyboard($menu);
			return $menu;
		}

		build_row(option) {
			const $row = $('<button type="button" class="je-menu__item" role="menuitem"></button>');
			if (option.disabled) $row.prop("disabled", true).attr("aria-disabled", "true");
			if (option.title) $row.attr("title", option.title);
			if (option.selected) $row.addClass("is-selected").attr("aria-current", "true");

			if (option.icon) $row.append(icon(option.icon, "sm"));
			const $text = $('<span class="je-menu__text"></span>').appendTo($row);
			$('<span class="je-menu__label"></span>')
				.text(option.label || "")
				.appendTo($text);
			if (option.description) {
				$('<span class="je-menu__description"></span>').text(option.description).appendTo($text);
			}
			if (option.selected)
				$row.append($('<span class="je-menu__check"></span>').html(icon("check", "xs")));

			$row.on("click", (e) => {
				if (option.disabled) return;
				e.preventDefault();
				// Close BEFORE the handler runs: the overlay repaints the trigger on the value
				// change, and a panel still anchored to the discarded button would be orphaned.
				this.close("activate");
				this.$trigger.trigger("focus");
				option.onclick && option.onclick(e);
			});
			return $row;
		}

		// Arrows walk the rows, wrapping and skipping disabled ones. Escape and the outside
		// click come from Popover, which also focuses the first row when the panel opens.
		bind_keyboard($menu) {
			$menu.on("keydown", (e) => {
				const step = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
				if (!step) return;
				e.preventDefault();
				const rows = $menu.find(".je-menu__item").filter(":not(:disabled)").toArray();
				if (!rows.length) return;
				const current = rows.indexOf(document.activeElement);
				$(rows[(Math.max(current, 0) + step + rows.length) % rows.length]).trigger("focus");
			});
		}
	}

	function dropdown(opts = {}) {
		const $trigger = opts.trigger ? $(opts.trigger) : button(opts.button || { label: __("Options") });
		const instance = new Dropdown({ ...opts, trigger: $trigger });
		$trigger.data("es-dropdown", instance);
		return $trigger;
	}

	// ── hover card ───────────────────────────────────────────────────────────────
	class HoverCard {
		constructor(trigger, opts = {}) {
			this.$trigger = $(trigger);
			this.opts = opts;
			this.open_delay = opts.open_delay == null ? 700 : opts.open_delay;
			this.close_delay = opts.close_delay == null ? 300 : opts.close_delay;
			this.$card = null;
			this._timer = null;

			this.$trigger.on("mouseenter", () => this.schedule_open());
			// The grace period lets the pointer travel from trigger onto the card.
			this.$trigger.on("mouseleave", () => this.schedule_close());
		}

		schedule_open() {
			clearTimeout(this._timer);
			this._timer = setTimeout(() => this.open(), this.open_delay);
		}

		schedule_close() {
			clearTimeout(this._timer);
			this._timer = setTimeout(() => this.close(), this.close_delay);
		}

		open() {
			if (this.$card) return;
			const content = typeof this.opts.content === "function" ? this.opts.content() : this.opts.content;
			this.$card = $('<div class="je-hovercard"></div>');
			if (this.opts.css_class) this.$card.addClass(this.opts.css_class);
			this.$card.append(typeof content === "string" ? $("<div></div>").text(content) : content);
			$("body").append(this.$card);

			const t = this.$trigger[0].getBoundingClientRect();
			const offset = this.opts.offset == null ? 4 : this.opts.offset;
			const w = this.$card.outerWidth();
			const h = this.$card.outerHeight();
			let left = this.opts.side === "right" ? t.right + offset : t.left;
			let top = this.opts.side === "right" ? t.top : t.bottom + offset;
			const pad = 8;
			left = Math.max(pad, Math.min(left, window.innerWidth - w - pad));
			top = Math.max(pad, Math.min(top, window.innerHeight - h - pad));
			this.$card.css({ top: top + window.scrollY, left: left + window.scrollX });

			this.$card.on("mouseenter", () => clearTimeout(this._timer));
			this.$card.on("mouseleave", () => this.schedule_close());
			this.opts.on_open && this.opts.on_open();
		}

		close() {
			if (!this.$card) return;
			this.$card.remove();
			this.$card = null;
			this.opts.on_close && this.opts.on_close();
		}
	}

	// ── toast ────────────────────────────────────────────────────────────────────
	const TOAST_INDICATORS = {
		success: "green",
		error: "red",
		warning: "orange",
		info: "blue",
		message: "blue",
	};

	function toast(opts = {}) {
		// v5-dev has no toast component; show_alert is the framework's equivalent. It takes no
		// action button, so append the action's label to the message rather than dropping it.
		let message = opts.message || "";
		if (opts.action && opts.action.label) {
			message = `${message} — ${opts.action.label}`;
		}
		const $alert = frappe.show_alert(
			{
				message,
				indicator: TOAST_INDICATORS[opts.type] || "blue",
			},
			opts.duration ? opts.duration / 1000 : 5
		);
		if (opts.action && opts.action.onclick && $alert) {
			$($alert).css("cursor", "pointer").on("click", opts.action.onclick);
		}
		return $alert;
	}

	erpnext.dokos.je_ui = {
		button,
		badge,
		alert,
		empty_state,
		skeleton,
		dropdown,
		popover: (opts) => new Popover(opts),
		hover_card: (trigger, opts) => new HoverCard(trigger, opts),
		toast,
		// @dokos: the shared status → theme map (erpnext.dokos.ui, bundled in erpnext.bundle.js), so
		// the ledger's balance pill is coloured exactly like every other Dokos component's.
		status_theme: (status) => erpnext.dokos.ui.status_theme(status),
	};
})();
