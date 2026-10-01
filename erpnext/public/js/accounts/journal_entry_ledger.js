// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.provide("erpnext.dokos");

// @dokos: a dense, keyboard-first entry screen for Journal Entry, rendered into the
// `je_ux_html` field of the front "Data Entry" tab. It is a PARALLEL UI — the native fields
// stay untouched in the Details / Tax Withholding / More Info tabs.
//
// The overlay NEVER writes a business value itself: every control writes through
// `frm.set_value` / `frappe.model.set_value`, so the native cascades still fire
// (`set_account_details`, `set_exchange_rate`, `update_totals`, `accounts_add`…). The
// underlying behaviour is therefore strictly unchanged — only the surface is new.
//
// Visual primitives are drawn through `erpnext.dokos.je_ui` (journal_entry_ledger_ui.js), never
// through `frappe.ui.*` directly: dropdown for the journal/voucher pickers, alert for the live
// banners, badge + popover for the per-row chips, empty_state / skeleton / hover_card for the
// gallery. That indirection is what keeps THIS file byte-identical across branches — Dodock
// `develop` provides those primitives as Espresso components, `v5-dev` ships none of them and the
// façade hand-rolls the same nine entry points. Add a primitive to the façade before using it here;
// `TestDokosJournalEntryLedgerUX.test_facade_covers_every_call_site` fails the build if you don't.
//
// `frappe.ui.form.make_control`, `frappe.ui.is_liked` and `frappe.ui.toggle_like` are called
// directly on purpose: they exist on every branch.
//
// Wired through `doctype_js` in hooks.py (façade first), so this file adds nothing to the upstream
// journal_entry.js. The handlers at the bottom MERGE with the native ones.

erpnext.dokos.JournalEntryLedger = class JournalEntryLedger {
	// Everything lives on the class, never at module scope: a doctype_js file is served as a
	// classic script, so a top-level `const EPS` would land in the GLOBAL lexical scope, and a
	// second declaration anywhere on the page throws a SyntaxError that kills both scripts.
	// Same reason PaymentEntryWizard exposes `static get EPS()`.
	static get EPS() {
		return 0.005;
	}

	static get MRU_LIMIT() {
		return 8;
	}

	// Lucide names, all present in frappe/public/icons/lucide/icons.svg.
	static get JOURNAL_TYPE_ICONS() {
		return {
			Sales: "trending-up",
			Purchase: "shopping-cart",
			Bank: "landmark",
			Cash: "banknote",
			Opening: "flag",
			Miscellaneous: "file-text",
		};
	}

	static get VOUCHER_TYPE_ICONS() {
		return {
			"Journal Entry": "file-text",
			"Bank Entry": "landmark",
			"Cash Entry": "banknote",
			"Credit Card Entry": "credit-card",
			"Opening Entry": "flag",
			"Contra Entry": "arrow-left",
			"Debit Note": "receipt",
			"Credit Note": "receipt",
			"Write Off Entry": "scale",
			"Depreciation Entry": "calculator",
			"Excise Entry": "percent",
		};
	}

	// Listed first in the entry-type menu; everything else sits under an "Other types" heading.
	static get PRIMARY_VOUCHER_TYPES() {
		return ["Journal Entry", "Bank Entry", "Cash Entry", "Credit Card Entry", "Opening Entry"];
	}

	constructor(frm) {
		this.frm = frm;
		this._scheduled = null;
		this._skip_gallery = false;
		this._sig = null;
		this._journals = null;
		this._journals_company = null;
		this._abbr = "";
		this._abbr_company = null;
		this._account_labels = {};
		this._account_labels_key = null;
		this._shared = {};
		this._templates = null;
		this._templates_company = null;
		this._mandatory_journal = null;
		this._force_unique_journal = null;
		this.controls = {};
		this.row_controls = {};
		this.search = "";
	}

	// ── lifecycle ────────────────────────────────────────────────────────────────
	refresh() {
		this.schedule_render();
	}

	schedule_render() {
		if (this._scheduled) clearTimeout(this._scheduled);
		this._scheduled = setTimeout(() => {
			this._scheduled = null;
			if (this.frm && this.frm.doc) this.update();
		}, 120);
	}

	// Decide between a full redraw (structural change / first paint) and a light sync.
	update() {
		const $host = this.host();
		if (!$host) return; // HTML field not mounted (e.g. non-classic renderer)
		const sig = this.signature();
		if (!this.$shell || !this.$shell.parent().length || sig !== this._sig) {
			this.render();
		} else {
			this.sync();
		}
	}

	// What forces a full redraw: anything that changes the SHAPE of the screen. Values
	// alone (amounts, account names) go through the light sync so typing is never lost.
	signature() {
		const { doc } = this.frm;
		const rows = doc.accounts || [];
		return [
			this.mode(),
			doc.voucher_type,
			doc.company,
			doc.docstatus,
			rows.length,
			rows.map((r) => r.name).join(","),
		].join("|");
	}

	host() {
		const field = this.frm.get_field("je_ux_html");
		if (!field || !field.$wrapper) return null;
		return field.$wrapper;
	}

	// The overlay is a full editing UI only on a draft. Once submitted or cancelled every
	// input, chip and action becomes read-only — the balance bar and banners stay readable.
	is_readonly() {
		return this.frm.doc.docstatus !== 0;
	}

	mode() {
		return this.wants_gallery() ? "gallery" : "ledger";
	}

	// A mandatory child table carries one blank row from onload, so `accounts.length` never
	// proves "empty" — check that no row carries an account or an amount.
	wants_gallery() {
		if (this._skip_gallery || !this.frm.is_new() || this.frm.doc.from_template) return false;
		const rows = this.frm.doc.accounts || [];
		return rows.every(
			(r) => !r.account && !flt(r.debit_in_account_currency) && !flt(r.credit_in_account_currency)
		);
	}

	render() {
		try {
			const $host = this.host();
			if (!$host) return;
			this._sig = this.signature();
			this.controls = {};
			this.row_controls = {};
			this.$totals = null;
			$host.empty();
			this.$shell = $('<div class="je-ledger"></div>').appendTo($host);

			if (this.mode() === "gallery") {
				this.render_gallery();
				return;
			}

			this.$shell.toggleClass("is-readonly", this.is_readonly());
			this._shared = this.is_readonly() ? this.shared_dimensions() : {};

			this.$alerts = $('<div class="je-alerts"></div>').appendTo(this.$shell);
			this.render_context();
			this.$lines = $('<div class="je-lines"></div>').appendTo(this.$shell);
			this.render_lines();
			this.render_footer();
			this.refresh_balance();
			this.refresh_alerts();
			this.load_company_abbr();
			if (this.is_readonly()) this.load_account_labels();
		} catch (e) {
			console.error("[journal_entry_ledger] render failed", e); // eslint-disable-line no-console
		}
	}

	// Light update: refresh control values (skipping the focused one) + the live widgets.
	sync() {
		try {
			const active = document.activeElement;
			Object.keys(this.controls).forEach((fieldname) => {
				const ctrl = this.controls[fieldname];
				if (!ctrl || !ctrl.$input) return;
				if (ctrl.$input.get(0) === active) return; // never clobber what's being typed
				const val = this.frm.doc[fieldname];
				if (ctrl.get_value() !== val) ctrl.set_input(val == null ? "" : val);
			});
			(this.frm.doc.accounts || []).forEach((row) => this.sync_row(row, active));
			this.sync_pickers();
			this.refresh_balance();
			this.refresh_alerts();
		} catch (e) {
			console.error("[journal_entry_ledger] sync failed", e); // eslint-disable-line no-console
		}
	}

	sync_row(row, active) {
		const controls = this.row_controls[row.name];
		if (!controls) return;
		Object.keys(controls).forEach((fieldname) => {
			const ctrl = controls[fieldname];
			if (!ctrl || !ctrl.$input) return;
			if (ctrl.$input.get(0) === active) return;
			const val = row[fieldname];
			if (ctrl.get_value() !== val) ctrl.set_input(val == null ? "" : val);
		});
		// Chips are cheap to rebuild and hold no typing state of their own.
		if (controls.__chips_host) this.render_chips(row, controls.__chips_host);
	}

	// A picker trigger wears its value, so it has to be repainted when the value moves under it.
	// `voucher_type` is part of signature() and already forces a full redraw, so only the
	// journal needs this — and only when it actually changed, since the repaint rebuilds the
	// trigger and would otherwise steal focus from it on every keystroke elsewhere.
	sync_pickers() {
		if (this._journal_shown !== this.frm.doc.accounting_journal) {
			this.render_journal_picker();
		}
	}

	// ── context header ───────────────────────────────────────────────────────────
	// One row of five labelled controls. The journal and the entry type used to be two
	// full-width pill rows stacked ABOVE the fields — three bands of chrome on a screen whose
	// subject is the amounts. They are dropdown triggers wearing their current value now
	// (dokos/dokos#703), which is also what lets every option carry a description instead of
	// only what fits on a pill.
	render_context() {
		const $ctx = $('<div class="je-context"></div>').appendTo(this.$shell);
		const $fields = $('<div class="je-context-fields"></div>').appendTo($ctx);

		this.$journal_host = $('<div class="je-field je-picker-journal"></div>').appendTo($fields);
		this.$voucher_host = $('<div class="je-field je-picker-voucher"></div>').appendTo($fields);

		if (this.is_readonly()) {
			this.render_context_readonly($ctx, $fields);
		} else {
			this.make_field("company", { parent: $fields, label: __("Company") });
			this.make_field("posting_date", { parent: $fields, label: __("Date") });
			this.make_field("naming_series", { parent: $fields, label: __("Series") });
		}

		this.render_voucher_picker();
		this.render_journal_picker();
	}

	// A submitted entry is a record, not a form: plain values in the text colour instead of
	// disabled controls, whose grey-on-beige failed contrast and floated their labels above the
	// pickers'. Series is dropped — on a named entry it only repeats the prefix. Dimensions shared
	// by every line are shown here once, and render_chips() drops them from the rows.
	render_context_readonly($ctx, $fields) {
		const { doc } = this.frm;
		this.readonly_value(this.field_host($fields), __("Company"), doc.company);
		this.readonly_value(
			this.field_host($fields),
			__("Date"),
			frappe.datetime.str_to_user(doc.posting_date)
		);
		this.dimension_defs().forEach((dimension) => {
			const value = this._shared[dimension.fieldname];
			if (!value) return;
			this.readonly_value(this.field_host($fields), dimension.label, this.strip_abbr(value), value);
		});
		if (doc.user_remark) {
			$('<div class="je-context-remark"></div>').text(doc.user_remark).appendTo($ctx);
		}
	}

	field_host($parent) {
		return $('<div class="je-field"></div>').appendTo($parent);
	}

	// Fills a header host with a label and its value as text. Rebuilds the host, like
	// picker_trigger(), so the journal can repaint through it once its list has loaded.
	readonly_value($host, label, text, title) {
		$host.empty();
		$('<label class="je-field-label"></label>').text(label).appendTo($host);
		$('<div class="je-ro-value"></div>')
			.text(text == null ? "" : text)
			.attr("title", title || text || "")
			.appendTo($host);
		return $host;
	}

	// A labelled dropdown trigger, built to read like the native fields beside it: label above,
	// current value on the button. Rebuilds the host, so repainting a selection is just another
	// call — no text-node surgery inside a component we do not own.
	picker_trigger($host, label, display) {
		$host.empty();
		$(`<label class="je-field-label">${label}</label>`).appendTo($host);
		return erpnext.dokos.je_ui
			.button({
				label: display.label,
				icon: display.icon,
				icon_right: this.is_readonly() ? null : "chevron-down",
				variant: "subtle",
				disabled: this.is_readonly(),
				css_class: "je-picker-trigger",
				title: label,
			})
			.appendTo($host);
	}

	// ── categorization: accounting journal ───────────────────────────────────────
	render_journal_picker() {
		const $host = this.$journal_host;
		if (!$host) return;
		$host.empty();

		this.load_journals().then((journals) => {
			if (!this.$journal_host || !this.$journal_host.parent().length) return;

			// Record what is on screen even when nothing is — sync_pickers() repaints on a
			// mismatch, and leaving it stale would rebuild the trigger on every keystroke.
			const current = this.frm.doc.accounting_journal;
			this._journal_shown = current;

			if (!journals.length) {
				this.$journal_host.empty();
				this.$journal_trigger = null;
				return;
			}

			const selected = journals.find((journal) => journal.name === current);

			if (this.is_readonly()) {
				this.$journal_trigger = null;
				if (!selected) {
					this.$journal_host.empty();
					return;
				}
				this.readonly_value(
					this.$journal_host,
					__("Accounting journal"),
					[selected.journal_code, selected.journal_name || selected.name]
						.filter(Boolean)
						.join(" · ")
				);
				return;
			}

			this.$journal_trigger = this.picker_trigger(this.$journal_host, __("Accounting journal"), {
				label: selected
					? `${selected.journal_code || ""} ${selected.journal_name || selected.name}`.trim()
					: __("Pick a journal"),
				icon: selected ? JournalEntryLedger.JOURNAL_TYPE_ICONS[selected.type] || "book" : "book",
			});
			if (this.is_readonly()) return;

			// How many rows already point at each journal — it used to ride along as a badge on
			// the pill; a menu row has a second line for it.
			const counts = {};
			(this.frm.doc.accounts || []).forEach((row) => {
				if (row.accounting_journal)
					counts[row.accounting_journal] = (counts[row.accounting_journal] || 0) + 1;
			});

			erpnext.dokos.je_ui.dropdown({
				trigger: this.$journal_trigger,
				side: "bottom",
				align: "start",
				options: journals.map((journal) => ({
					label: journal.journal_name || journal.name,
					icon: JournalEntryLedger.JOURNAL_TYPE_ICONS[journal.type] || "book",
					description: [
						journal.journal_code,
						__(journal.type || ""),
						counts[journal.name] ? __("{0} rows", [counts[journal.name]]) : null,
					]
						.filter(Boolean)
						.join(" · "),
					selected: journal.name === current,
					// Fires the native `accounting_journal` handler, which fans the value out to
					// every account row.
					onclick: () => this.frm.set_value("accounting_journal", journal.name),
				})),
			});
		});
	}

	// Every cost centre and dimension value under a company ends with the same " - <abbr>",
	// so the chips repeat it once per row for no information. Learn it once per company and
	// repaint the chips when it lands — the first paint just shows the untrimmed value.
	load_company_abbr() {
		const company = this.frm.doc.company;
		if (!company || this._abbr_company === company) return Promise.resolve(this._abbr);
		return frappe.db
			.get_value("Company", company, "abbr")
			.then((r) => {
				this._abbr = (r && r.message && r.message.abbr) || "";
				this._abbr_company = company;
				// Read-only, the abbreviation also trims account names and the header's dimension
				// values, and there is no typing state to lose — repaint the whole screen.
				if (this.is_readonly()) {
					this.render();
					return this._abbr;
				}
				(this.frm.doc.accounts || []).forEach((row) => {
					const controls = this.row_controls[row.name];
					if (controls && controls.__chips_host) this.render_chips(row, controls.__chips_host);
				});
				return this._abbr;
			})
			.catch(() => "");
	}

	// Trailing " - <abbr>" only, never a bare regex on the last dash: a cost centre may
	// legitimately be named "Atelier - Nord".
	strip_abbr(value) {
		const suffix = this._abbr ? ` - ${this._abbr}` : "";
		const text = String(value);
		return suffix && text.endsWith(suffix) ? text.slice(0, -suffix.length) : text;
	}

	// `cost_center` and `project` are listed explicitly because the shared cache is asymmetric:
	// fetch_custom_dimensions asks for the dimensions *with* cost center and project, then filters
	// only Project back out (dimension_tree_filter.js). So Cost Center IS still in there — dedupe
	// by fieldname, or it renders twice.
	dimension_defs() {
		const explicit = [
			{ fieldname: "cost_center", label: __("Cost center"), options: "Cost Center" },
			{ fieldname: "project", label: __("Project"), options: "Project" },
		];
		const seen = new Set(explicit.map((d) => d.fieldname));
		return [
			...explicit,
			...(erpnext.accounts.dimensions.accounting_dimensions || [])
				.filter((d) => !seen.has(d.fieldname))
				.map((d) => ({
					fieldname: d.fieldname,
					label: __(d.label || d.document_type),
					options: d.document_type,
				})),
		];
	}

	// A dimension every line carries with the same value is a property of the entry, not of its
	// lines. Read-only only: on a draft each chip is also the editor for its own line.
	shared_dimensions() {
		const rows = this.frm.doc.accounts || [];
		const shared = {};
		if (rows.length < 2) return shared;
		this.dimension_defs().forEach(({ fieldname }) => {
			if (!frappe.meta.has_field("Journal Entry Account", fieldname)) return;
			const value = rows[0][fieldname];
			if (value && rows.every((row) => row[fieldname] === value)) shared[fieldname] = value;
		});
		return shared;
	}

	// Number and bare name of every account on the entry, for the read-only lines. The Link value
	// reads "<number> - <name> - <abbr>" only when the company numbers its accounts, so it cannot
	// be split reliably — ask the Account itself. Without read access the lines fall back to the
	// Link value, trimmed of its abbreviation.
	load_account_labels() {
		const accounts = [
			...new Set((this.frm.doc.accounts || []).map((row) => row.account).filter(Boolean)),
		];
		const key = accounts.join("|");
		if (!accounts.length || this._account_labels_key === key) return Promise.resolve();
		this._account_labels_key = key;
		return frappe.db
			.get_list("Account", {
				filters: { name: ["in", accounts] },
				fields: ["name", "account_number", "account_name"],
				limit: 0,
			})
			.then((labels) => {
				this._account_labels = {};
				(labels || []).forEach((label) => (this._account_labels[label.name] = label));
				if (this.is_readonly()) this.render();
			})
			.catch(() => {});
	}

	load_journals() {
		const company = this.frm.doc.company;
		if (!company) return Promise.resolve([]);
		if (this._journals && this._journals_company === company) {
			return Promise.resolve(this._journals);
		}
		return frappe.db
			.get_list("Accounting Journal", {
				filters: { company, disabled: 0 },
				fields: ["name", "journal_code", "journal_name", "type"],
				order_by: "journal_code asc",
				limit: 0,
			})
			.then((journals) => {
				this._journals = journals || [];
				this._journals_company = company;
				return this._journals;
			})
			.catch(() => []);
	}

	// ── categorization: voucher type ─────────────────────────────────────────────
	// One menu, two sections. PRIMARY_VOUCHER_TYPES no longer decides what is REACHABLE — the
	// old pills + "More types…" split put the rare types one extra click away — only what sits
	// above the "Other types" separator.
	render_voucher_picker() {
		const $host = this.$voucher_host;
		if (!$host) return;
		$host.empty();

		const all = this.voucher_type_options();
		const current = this.frm.doc.voucher_type;
		const primary = JournalEntryLedger.PRIMARY_VOUCHER_TYPES.filter((t) => all.includes(t));
		const rest = all.filter((t) => !primary.includes(t));

		if (this.is_readonly()) {
			this.$voucher_trigger = null;
			this.readonly_value($host, __("Entry type"), current ? __(current) : "");
			return;
		}

		this.$voucher_trigger = this.picker_trigger($host, __("Entry type"), {
			label: current ? __(current) : __("Pick a type"),
			icon: JournalEntryLedger.VOUCHER_TYPE_ICONS[current] || "file-text",
		});
		if (this.is_readonly()) return;

		const item = (type) => ({
			label: __(type),
			icon: JournalEntryLedger.VOUCHER_TYPE_ICONS[type] || "file-text",
			selected: type === current,
			onclick: () => this.frm.set_value("voucher_type", type),
		});

		const options = primary.map(item);
		if (rest.length) {
			options.push({ group: __("Other types"), options: rest.map(item) });
		}

		erpnext.dokos.je_ui.dropdown({
			trigger: this.$voucher_trigger,
			side: "bottom",
			align: "start",
			options,
		});
	}

	voucher_type_options() {
		const df = this.frm.fields_dict.voucher_type && this.frm.fields_dict.voucher_type.df;
		if (!df || !df.options) return [];
		return df.options
			.split("\n")
			.map((o) => o.trim())
			.filter(Boolean);
	}

	// ── categorization: live banners ─────────────────────────────────────────────
	// Mirrors what the server already enforces, but AT ENTRY TIME instead of at submit.
	refresh_alerts() {
		if (!this.$alerts) return;
		this.$alerts.empty();

		this.load_journal_settings().then(() => {
			if (!this.$alerts || !this.$alerts.parent().length) return;
			this.$alerts.empty();

			// Mirror of general_ledger.py::get_accounting_journal, which throws at submit
			// when Accounts Settings.mandatory_accounting_journal is on.
			if (this._mandatory_journal && !this.frm.doc.accounting_journal) {
				this.$alerts.append(
					erpnext.dokos.je_ui.alert({
						theme: "amber",
						title: __("No accounting journal"),
						description: __("This entry will be rejected on submission."),
						footer: () =>
							erpnext.dokos.je_ui.button({
								label: __("Pick a journal"),
								variant: "subtle",
								size: "sm",
								onclick: () => this.focus_journal_picker(),
							}),
					})
				);
			}

			// Mirror of JournalEntry.validate_accounting_journals — msgprint, or throw when
			// Accounts Settings.force_unique_journal_in_transaction is on.
			const rows = this.frm.doc.accounts || [];
			const journals = [...new Set(rows.map((r) => r.accounting_journal).filter(Boolean))];
			if (journals.length > 1) {
				const idx = rows
					.filter((r) => r.accounting_journal)
					.map((r) => "#" + r.idx)
					.join(", ");
				this.$alerts.append(
					erpnext.dokos.je_ui.alert({
						theme: this._force_unique_journal ? "red" : "amber",
						title: __("Rows point at different accounting journals"),
						description: __("Journals: {0} — rows {1}.", [journals.join(", "), idx]),
					})
				);
			}
		});
	}

	load_journal_settings() {
		if (this._mandatory_journal !== null) return Promise.resolve();
		return Promise.all([
			frappe.db.get_single_value("Accounts Settings", "mandatory_accounting_journal"),
			frappe.db.get_single_value("Accounts Settings", "force_unique_journal_in_transaction"),
		])
			.then(([mandatory, force_unique]) => {
				this._mandatory_journal = cint(mandatory);
				this._force_unique_journal = cint(force_unique);
			})
			.catch(() => {
				this._mandatory_journal = 0;
				this._force_unique_journal = 0;
			});
	}

	focus_journal_picker() {
		if (this.$journal_trigger) this.$journal_trigger.trigger("focus");
	}

	// ── totals ───────────────────────────────────────────────────────────────────
	// The totals close the lines table, on the table's own grid, so each total sits directly
	// under the column it sums. It used to be a separate card carrying two proportional bars
	// above the table — a band of chrome restating figures the reader was about to see anyway
	// (dokos/dokos#703). An out-of-balance entry still gets its weight, from the row's own
	// styling, the live banner above and the "Balance the difference" button below.
	//
	// Kept named `refresh_balance` because sync() calls it on every light update.
	refresh_balance() {
		if (!this.$totals) return;
		this.$totals.empty();

		const { doc } = this.frm;
		const difference = flt(doc.difference);
		const balanced = Math.abs(difference) < JournalEntryLedger.EPS;
		const currency = erpnext.get_currency(doc.company);

		this.$totals.toggleClass("is-balanced", balanced).toggleClass("is-unbalanced", !balanced);

		if (this.is_readonly()) $('<div class="je-col-number"></div>').appendTo(this.$totals);
		const $status = $('<div class="je-col-account"></div>').appendTo(this.$totals);
		erpnext.dokos.je_ui
			.badge({
				label: balanced
					? __("Balanced")
					: __("Out of balance by {0}", [format_currency(Math.abs(difference), currency)]),
				icon: balanced ? "check" : "triangle-alert",
				// @dokos: coloured by the shared status map (Balanced → green, Unbalanced → red)
				theme: erpnext.dokos.je_ui.status_theme(balanced ? "Balanced" : "Unbalanced"),
			})
			.appendTo($status);
		if (this.is_readonly()) {
			$('<span class="je-account-hint"></span>')
				.text(__("{0} lines", [(doc.accounts || []).length]))
				.appendTo($status);
		}

		[doc.total_debit, doc.total_credit].forEach((value) => {
			$('<div class="je-col-amount je-total-value"></div>')
				.text(format_currency(flt(value), currency))
				.appendTo(this.$totals);
		});
		$('<div class="je-col-actions"></div>').appendTo(this.$totals);
	}

	// ── lines ────────────────────────────────────────────────────────────────────
	render_lines() {
		if (!this.$lines) return;
		this.$lines.empty();
		this.$totals = null;
		const rows = this.frm.doc.accounts || [];

		if (!rows.length) {
			erpnext.dokos.je_ui
				.empty_state({
					icon: "list",
					title: __("No entry lines yet"),
					description: __("Add a first line to start recording this entry."),
					actions: this.is_readonly()
						? []
						: [
								{
									label: __("Add a line"),
									variant: "solid",
									icon: "plus",
									css_class: "je-empty-add",
								},
						  ],
				})
				.appendTo(this.$lines)
				.find(".je-empty-add")
				.on("click", () => this.add_line());
			return;
		}

		// No "Details" column any more: the chips wrap onto their own full-width line under the
		// account, which is what frees the horizontal room the amounts needed.
		// Read-only, the currency moves into the column headers (single-currency entries only) so
		// the figures themselves stay bare, and a leading column carries the account number, sized
		// to the longest one on the entry.
		const ro = this.is_readonly();
		const in_header_currency = ro && !this.frm.doc.multi_currency;
		const currency = erpnext.get_currency(this.frm.doc.company);
		const $head = $(`
			<div class="je-line je-line-head">
				${ro ? `<span class="je-col-number">${__("No.")}</span>` : ""}
				<span class="je-col-account">${__("Account")}</span>
				<span class="je-col-amount">${in_header_currency ? __("Debit ({0})", [currency]) : __("Debit")}</span>
				<span class="je-col-amount">${in_header_currency ? __("Credit ({0})", [currency]) : __("Credit")}</span>
				<span class="je-col-actions"></span>
			</div>
		`).appendTo(this.$lines);
		if (ro) {
			$head.addClass("is-readonly");
			const longest = Math.max(
				0,
				...rows.map((row) => {
					const label = this._account_labels[row.account];
					return label && label.account_number ? String(label.account_number).length : 0;
				})
			);
			this.$lines.css("--je-number-width", longest ? `${Math.max(3, longest)}ch` : "0px");
		}

		rows.forEach((row) => this.render_line(row));

		this.$totals = $('<div class="je-line je-line-total"></div>').appendTo(this.$lines);
	}

	// One line of text per row on a submitted entry: number, name, amounts. The disabled controls
	// it replaces read as "you cannot edit this" rather than as the record, and at #7c7c7c on the
	// disabled background they failed contrast. Chips sit inline after the name, so every row
	// keeps one height and the amounts scan as columns; the empty side stays blank.
	render_line_readonly(row) {
		const $row = $('<div class="je-line"></div>').appendTo(this.$lines);
		const label = this._account_labels[row.account];
		row.__je_currency = row.account_currency || erpnext.get_currency(this.frm.doc.company);

		$('<div class="je-col-number"></div>')
			.text((label && label.account_number) || "")
			.attr("title", row.account || "")
			.appendTo($row);

		const $account = $('<div class="je-col-account"></div>').appendTo($row);
		$('<span class="je-ro-account"></span>')
			.text(label && label.account_name ? label.account_name : this.strip_abbr(row.account || ""))
			.attr("title", row.account || "")
			.appendTo($account);
		if (row.account_type) {
			$('<span class="je-account-hint"></span>').text(__(row.account_type)).appendTo($account);
		}

		["debit_in_account_currency", "credit_in_account_currency"].forEach((fieldname) => {
			const value = flt(row[fieldname]);
			let text = "";
			if (value) {
				text = this.frm.doc.multi_currency
					? format_currency(value, row.__je_currency)
					: format_number(value, null, precision(fieldname, row));
			}
			$('<div class="je-col-amount je-ro-amount"></div>').text(text).appendTo($row);
		});

		const $actions = $('<div class="je-col-actions"></div>').appendTo($row);
		erpnext.dokos.je_ui
			.button({
				icon: "external-link",
				variant: "ghost",
				size: "sm",
				title: __("Open the full row form"),
				onclick: () => this.open_row_form(row),
			})
			.appendTo($actions);

		// Registered like a draft row's chips host, so sync_row() still repaints them.
		const $chips = $('<span class="je-col-chips"></span>').appendTo($account);
		this.row_controls[row.name] = { __chips_host: $chips };
		this.render_chips(row, $chips);
	}

	render_line(row) {
		const ro = this.is_readonly();
		if (ro) {
			this.render_line_readonly(row);
			return;
		}
		const $row = $('<div class="je-line"></div>').appendTo(this.$lines);
		this.row_controls[row.name] = {};

		// Account — the native Link control already searches by number OR name, since an
		// Account's name is "606100 - Achats non stockés - ABC" and account_name is a
		// search field. Reuse the shared query so the filters match the standard grid.
		const $account = $('<div class="je-col-account"></div>').appendTo($row);
		this.make_row_field(row, "account", {
			parent: $account,
			fieldtype: "Link",
			options: "Account",
			get_query: this.row_query("account", row),
		});
		if (row.account_type) {
			$('<div class="je-account-hint"></div>').text(__(row.account_type)).appendTo($account);
		}

		// Amounts — in account currency, which is what the accountant types.
		row.__je_currency = row.account_currency || erpnext.get_currency(this.frm.doc.company);
		["debit_in_account_currency", "credit_in_account_currency"].forEach((fieldname) => {
			const $cell = $('<div class="je-col-amount"></div>').appendTo($row);
			const ctrl = this.make_row_field(row, fieldname, {
				parent: $cell,
				fieldtype: "Currency",
				options: "__je_currency",
			});
			if (ctrl && ctrl.$input && !ro) {
				// Enter on an amount opens the next line, pre-filled with the remaining
				// difference by the native accounts_add handler.
				ctrl.$input.on("keydown", (e) => {
					if (e.key !== "Enter") return;
					e.preventDefault();
					ctrl.$input.trigger("change");
					this.add_line();
				});
			}
		});

		const $actions = $('<div class="je-col-actions"></div>').appendTo($row);

		// Escape hatch to the full row form. The overlay only surfaces the everyday fields, so
		// anything else — standard fields it does not show, and above all CUSTOM fields added
		// on Journal Entry Account — must stay reachable. Available on submitted docs too, as
		// a read-only detail view.
		erpnext.dokos.je_ui
			.button({
				icon: "pencil",
				variant: "ghost",
				size: "sm",
				title: __("Open the full row form"),
				onclick: () => this.open_row_form(row),
			})
			.appendTo($actions);

		if (!ro) {
			erpnext.dokos.je_ui
				.button({
					icon: "trash-2",
					variant: "ghost",
					size: "sm",
					title: __("Remove this line"),
					onclick: () => this.remove_line(row),
				})
				.appendTo($actions);
		}

		// Chips close the row and span every column, so they wrap onto a second line under the
		// account instead of squeezing the amounts into a 130px sliver. They must stay LAST in
		// the DOM: a full-width grid item placed earlier would push the amounts down with it.
		const $chips = $('<div class="je-col-chips"></div>').appendTo($row);
		this.row_controls[row.name].__chips_host = $chips;
		this.render_chips(row, $chips);
	}

	// The native grid lives in the Details tab, so switching tab is part of the action —
	// opening the row form while the overlay tab is showing would render it out of sight.
	open_row_form(row) {
		const field = this.frm.fields_dict.accounts;
		if (field.tab) field.tab.set_active();
		const grid_row = field.grid.grid_rows_by_docname[row.name];
		if (!grid_row) return;
		grid_row.toggle_view(true);
		// Repaint once the user closes the form again, so edits made there show up as chips.
		this.schedule_render();
	}

	// Party, reference and accounting dimensions as inline chips, instead of being buried
	// in the expanded row form. The affix (`.es-badge__affix`) is the only pointer-reactive
	// part of a badge — that is where the clear action goes.
	render_chips(row, $host) {
		$host.empty();
		const ro = this.is_readonly();

		// A chip label carries the VALUE alone — "Thérèse Jodion", not "Client · Thérèse
		// Jodion". The type is what the icon is for, and it stays in the tooltip; prefixing it
		// doubled the width of every chip for a word the reader can infer (dokos/dokos#703).
		// Same reason a dimension drops the " - <abbr>" company suffix that every one of its
		// values repeats (strip_abbr).

		const chip = (opts) => {
			// An empty chip is a "set this" affordance, so it has no business on a submitted
			// entry. The guard used to sit on the dimensions only, which is why a submitted
			// entry still showed hollow "Party" / "Reference" pills (dokos/dokos#703).
			if (!opts.value && ro) return null;

			const $badge = erpnext.dokos.je_ui
				.badge({
					label: opts.label,
					theme: opts.value ? opts.theme || "blue" : "gray",
					icon: opts.icon,
					icon_right: opts.value && !ro ? "x" : null,
					title: opts.title,
					css_class: "je-chip",
				})
				.appendTo($host);

			if (opts.value && !ro) {
				$badge.find(".es-badge__affix").on("click", (e) => {
					e.stopPropagation();
					opts.clear();
				});
			}
			if (!ro) {
				erpnext.dokos.je_ui.popover({
					trigger: $badge,
					side: "bottom",
					align: "start",
					css_class: "je-chip-popover",
					content: () => opts.editor(),
				});
			}
			return $badge;
		};

		// Party
		chip({
			label: row.party || __("Party"),
			icon: "user",
			value: row.party,
			title: row.party ? `${__(row.party_type)} · ${row.party}` : __("Party type and party"),
			clear: () => {
				frappe.model.set_value(row.doctype, row.name, "party", null);
				frappe.model.set_value(row.doctype, row.name, "party_type", null);
			},
			editor: () => {
				const $panel = $('<div class="je-chip-editor"></div>');
				this.make_row_field(row, "party_type", {
					parent: $panel,
					fieldtype: "Link",
					options: "DocType",
					label: __("Party type"),
					transient: true,
					get_query: () => ({
						filters: { name: ["in", Object.keys(frappe.boot.party_account_types)] },
					}),
				});
				this.make_row_field(row, "party", {
					parent: $panel,
					fieldtype: "Dynamic Link",
					options: "party_type",
					label: __("Party"),
					transient: true,
				});
				return $panel;
			},
		});

		// Reference (lettrage) — the native reference_name trigger already fetches the
		// outstanding amount through erpnext.journal_entry.get_outstanding.
		chip({
			label: row.reference_name || __("Reference"),
			icon: "link",
			value: row.reference_name,
			theme: "violet",
			title: [
				row.reference_name ? __(row.reference_type) : __("Invoice or entry being settled"),
				flt(row.unreconciled_amount)
					? __("Outstanding: {0}", [format_currency(row.unreconciled_amount, row.__je_currency)])
					: null,
			]
				.filter(Boolean)
				.join(" · "),
			clear: () => {
				frappe.model.set_value(row.doctype, row.name, "reference_name", null);
				frappe.model.set_value(row.doctype, row.name, "reference_type", null);
			},
			editor: () => {
				const $panel = $('<div class="je-chip-editor"></div>');
				this.make_row_field(row, "reference_type", {
					parent: $panel,
					fieldtype: "Select",
					label: __("Reference type"),
					transient: true,
					options: this.reference_type_options(),
				});
				this.make_row_field(row, "reference_name", {
					parent: $panel,
					fieldtype: "Dynamic Link",
					options: "reference_type",
					label: __("Reference"),
					transient: true,
					get_query: this.row_query("reference_name", row),
				});
				return $panel;
			},
		});

		// Accounting dimensions (dimension_defs). Read-only, a value every line shares is already
		// in the header, so its chip would only repeat it on each row.
		this.dimension_defs().forEach((dimension) => {
			if (!frappe.meta.has_field(row.doctype, dimension.fieldname)) return;
			const value = row[dimension.fieldname];
			if (ro && value && this._shared && this._shared[dimension.fieldname] === value) return;
			chip({
				label: value ? this.strip_abbr(value) : dimension.label,
				icon: dimension.fieldname === "project" ? "briefcase" : "building",
				value,
				theme: "green",
				title: value ? `${dimension.label} · ${value}` : dimension.label,
				clear: () => frappe.model.set_value(row.doctype, row.name, dimension.fieldname, null),
				editor: () => {
					const $panel = $('<div class="je-chip-editor"></div>');
					this.make_row_field(row, dimension.fieldname, {
						parent: $panel,
						fieldtype: "Link",
						options: dimension.options,
						label: dimension.label,
						transient: true,
					});
					return $panel;
				},
			});
		});
	}

	reference_type_options() {
		const df =
			this.frm.fields_dict.accounts &&
			this.frm.fields_dict.accounts.grid.get_docfield("reference_type");
		return df && df.options ? df.options : "";
	}

	// Go through the grid so the native `accounts_add` fires: it pre-fills the balancing
	// amount and copies the dimensions from the first row. Bare call — passing `show` would
	// pop the row form open in a modal.
	add_line() {
		if (this.is_readonly()) return;
		const row = this.frm.fields_dict.accounts.grid.add_new_row();
		this.render();
		if (row) this.focus_account(row);
	}

	remove_line(row) {
		if (this.is_readonly()) return;
		// Prefer the grid row, which runs the framework's own removal (renumbering idx and
		// firing accounts_remove). It is only populated for rows the grid has rendered — a
		// paginated grid leaves the rest out — so fall back to the model for those.
		const grid_row = this.frm.get_field("accounts").grid.grid_rows_by_docname[row.name];
		if (grid_row) {
			grid_row.remove();
		} else {
			frappe.model.clear_doc(row.doctype, row.name);
			this.frm.refresh_field("accounts");
			this.frm.script_manager.trigger("accounts_remove", row.doctype, row.name);
		}
		this.render();
	}

	focus_account(row) {
		const controls = this.row_controls[row.name];
		if (controls && controls.account && controls.account.$input) {
			controls.account.$input.trigger("focus");
		}
	}

	// ── footer ───────────────────────────────────────────────────────────────────
	render_footer() {
		const $footer = $('<div class="je-footer"></div>').appendTo(this.$shell);
		if (this.is_readonly()) return;

		erpnext.dokos.je_ui
			.button({
				label: __("Add a line"),
				variant: "subtle",
				size: "sm",
				icon: "plus",
				title: __("Enter, from an amount field"),
				onclick: () => this.add_line(),
			})
			.appendTo($footer);

		if (Math.abs(flt(this.frm.doc.difference)) > JournalEntryLedger.EPS) {
			erpnext.dokos.je_ui
				.button({
					label: __("Balance the difference"),
					variant: "subtle",
					size: "sm",
					icon: "scale",
					onclick: () => this.frm.events.get_balance(this.frm),
				})
				.appendTo($footer);
		}

		$('<div class="je-footer-spacer"></div>').appendTo($footer);

		erpnext.dokos.je_ui
			.button({
				label: __("Save draft"),
				variant: "subtle",
				size: "sm",
				onclick: () => this.frm.save(),
			})
			.appendTo($footer);

		if (!this.frm.is_new()) {
			erpnext.dokos.je_ui
				.button({
					label: __("Submit entry"),
					variant: "solid",
					size: "sm",
					onclick: () => this.frm.savesubmit(),
				})
				.appendTo($footer);
		}
	}

	// ── template gallery ─────────────────────────────────────────────────────────
	render_gallery() {
		const $gallery = $('<div class="je-gallery"></div>').appendTo(this.$shell);
		$(`
			<div class="je-gallery-head">
				<h4 class="je-gallery-title">${__("Start from a template?")}</h4>
				<p class="je-gallery-sub">${__("Pick a template to pre-fill the accounts, or go straight to free entry.")}</p>
			</div>
		`).appendTo($gallery);

		const $toolbar = $('<div class="je-gallery-toolbar"></div>').appendTo($gallery);
		const search = frappe.ui.form.make_control({
			df: {
				fieldtype: "Data",
				fieldname: "je_template_search",
				label: "",
				placeholder: __("Search a template…"),
			},
			parent: $('<div class="je-gallery-search"></div>').appendTo($toolbar).get(0),
			render_input: true,
		});
		search.set_input(this.search);
		search.$input.on("input", () => {
			this.search = search.get_value() || "";
			this.render_cards();
		});

		erpnext.dokos.je_ui
			.button({
				label: __("Free entry"),
				variant: "ghost",
				size: "sm",
				icon_right: "arrow-right",
				onclick: () => {
					this._skip_gallery = true;
					this.render();
				},
			})
			.appendTo($toolbar);

		this.$cards = $('<div class="je-cards"></div>').appendTo($gallery);
		for (let i = 0; i < 3; i++) {
			this.$cards.append(
				erpnext.dokos.je_ui.skeleton({ height: "84px", css_class: "je-card-skeleton" })
			);
		}

		this.load_templates().then(() => this.render_cards());
	}

	render_cards() {
		if (!this.$cards || !this.$cards.parent().length) return;
		this.$cards.empty();

		const templates = this.filtered_templates();
		if (!templates.length) {
			this.$cards.append(
				erpnext.dokos.je_ui
					.empty_state({
						icon: "layout-template",
						title: this.search
							? __("No template matches your search")
							: __("No journal entry template yet"),
						description: __(
							"Templates pre-fill the accounts, the journal and the default amounts."
						),
						actions: [
							{
								label: __("Create a template"),
								variant: "subtle",
								icon: "plus",
								css_class: "je-create-template",
							},
							{
								label: __("Free entry"),
								variant: "ghost",
								css_class: "je-free-entry",
							},
						],
					})
					.on("click", ".je-create-template", () => frappe.new_doc("Journal Entry Template"))
					.on("click", ".je-free-entry", () => {
						this._skip_gallery = true;
						this.render();
					})
			);
			return;
		}

		templates.forEach((template) => this.render_card(template));
	}

	render_card(template) {
		const liked = frappe.ui.is_liked(template);
		const $card = $(`
			<div class="je-card" style="--je-card-accent:${frappe.utils.escape_html(
				template.color || "var(--dk-line)" // @dokos: Espresso alias, not the legacy --border-color
			)}">
				<div class="je-card-main">
					<div class="je-card-title"></div>
					<div class="je-card-desc"></div>
					<div class="je-card-meta"></div>
				</div>
				<div class="je-card-side"></div>
			</div>
		`).appendTo(this.$cards);

		$card.find(".je-card-title").text(template.template_title || template.name);
		if (template.description) $card.find(".je-card-desc").text(template.description);

		const $meta = $card.find(".je-card-meta");
		$meta.append(
			erpnext.dokos.je_ui.badge({
				label: __(template.voucher_type),
				theme: "gray",
				size: "sm",
				icon: JournalEntryLedger.VOUCHER_TYPE_ICONS[template.voucher_type] || "file-text",
			})
		);
		if (template.accounting_journal) {
			$meta.append(
				erpnext.dokos.je_ui.badge({ label: template.accounting_journal, theme: "blue", size: "sm" })
			);
		}
		const lines = (this.template_lines[template.name] || []).length;
		if (lines) {
			$meta.append(
				erpnext.dokos.je_ui.badge({ label: __("{0} lines", [lines]), theme: "gray", size: "sm" })
			);
		}

		const $side = $card.find(".je-card-side");
		const $like = erpnext.dokos.je_ui
			.button({
				icon: "heart",
				variant: "ghost",
				size: "sm",
				title: liked ? __("Remove from favourites") : __("Add to favourites"),
				css_class: liked ? "je-liked" : "",
			})
			.appendTo($side);
		$like.on("click", (e) => {
			e.stopPropagation();
			frappe.ui.toggle_like($like, "Journal Entry Template", template.name, () => {
				this._templates = null;
				this.load_templates().then(() => this.render_cards());
			});
		});

		$card.on("click", () => this.apply_template(template));

		// Hover preview of the account skeleton — see what you are about to apply.
		erpnext.dokos.je_ui.hover_card($card, {
			side: "right",
			align: "start",
			content: () => this.template_preview(template),
		});
	}

	template_preview(template) {
		const rows = this.template_lines[template.name] || [];
		const $preview = $('<div class="je-preview"></div>');
		if (!rows.length) {
			$preview.append($("<div class='je-preview-empty'></div>").text(__("No line defined.")));
			return $preview;
		}
		const currency = erpnext.get_currency(this.frm.doc.company);
		rows.forEach((row) => {
			const $line = $('<div class="je-preview-line"></div>').appendTo($preview);
			$('<span class="je-preview-account"></span>').text(row.account).appendTo($line);
			$('<span class="je-preview-amount"></span>')
				.text(flt(row.default_debit) ? format_currency(row.default_debit, currency) : "")
				.appendTo($line);
			$('<span class="je-preview-amount"></span>')
				.text(flt(row.default_credit) ? format_currency(row.default_credit, currency) : "")
				.appendTo($line);
		});
		return $preview;
	}

	filtered_templates() {
		const templates = this.templates || [];
		const needle = (this.search || "").toLowerCase().trim();
		const matched = needle
			? templates.filter((template) => {
					const accounts = (this.template_lines[template.name] || [])
						.map((r) => r.account)
						.join(" ");
					return [template.template_title, template.description, accounts]
						.filter(Boolean)
						.join(" ")
						.toLowerCase()
						.includes(needle);
			  })
			: templates.slice();

		const mru = this.read_mru();
		const rank = (template) => {
			if (frappe.ui.is_liked(template)) return -1000;
			const position = mru.indexOf(template.name);
			return position === -1 ? 1000 : position;
		};
		return matched.sort(
			(a, b) => rank(a) - rank(b) || (a.template_title || "").localeCompare(b.template_title || "")
		);
	}

	load_templates() {
		const company = this.frm.doc.company;
		if (this.templates && this._templates_company === company) return Promise.resolve();

		return frappe.db
			.get_list("Journal Entry Template", {
				filters: company ? { company } : {},
				fields: [
					"name",
					"template_title",
					"voucher_type",
					"accounting_journal",
					"description",
					"icon",
					"color",
					"_liked_by",
				],
				limit: 0,
			})
			.then((templates) => {
				this.templates = templates || [];
				this._templates_company = company;
				this.template_lines = {};
				if (!this.templates.length) return;
				return frappe.db
					.get_list("Journal Entry Template Account", {
						// Child table: permissions are checked against the parent doctype.
						parent_doctype: "Journal Entry Template",
						filters: {
							parenttype: "Journal Entry Template",
							parent: ["in", this.templates.map((t) => t.name)],
						},
						fields: ["parent", "account", "default_debit", "default_credit", "idx"],
						order_by: "idx asc",
						limit: 0,
					})
					.then((rows) => {
						(rows || []).forEach((row) => {
							this.template_lines[row.parent] = this.template_lines[row.parent] || [];
							this.template_lines[row.parent].push(row);
						});
					})
					.catch(() => {});
			})
			.catch(() => {
				this.templates = [];
				this.template_lines = {};
			});
	}

	// Reuse the native from_template path rather than duplicating it.
	apply_template(template) {
		this.push_mru(template.name);
		this._skip_gallery = true;
		this.frm.set_value("from_template", template.name);
		erpnext.dokos.je_ui.toast({
			message: __("Template “{0}” applied", [template.template_title || template.name]),
			type: "success",
			action: {
				label: __("Undo"),
				onclick: () => {
					this.frm.set_value("from_template", null);
					frappe.model.clear_table(this.frm.doc, "accounts");
					this.frm.refresh_field("accounts");
					this._skip_gallery = false;
					this.render();
				},
			},
		});
	}

	mru_key() {
		return `je_template_mru:${this.frm.doc.company || "all"}`;
	}

	read_mru() {
		try {
			return JSON.parse(localStorage.getItem(this.mru_key()) || "[]");
		} catch (e) {
			return [];
		}
	}

	push_mru(name) {
		try {
			const mru = this.read_mru().filter((n) => n !== name);
			mru.unshift(name);
			localStorage.setItem(this.mru_key(), JSON.stringify(mru.slice(0, JournalEntryLedger.MRU_LIMIT)));
		} catch (e) {
			// storage disabled — ordering just falls back to alphabetical
		}
	}

	// ── small builders ───────────────────────────────────────────────────────────
	// Reuse the query the FORM registered for a child field, whatever helper it happens to be
	// built from. `frm.set_query(field, "accounts", fn)` always stores it in the same place
	// (form.js: fields_dict[parent].grid.get_field(field).get_query), so reading it there keeps
	// the overlay's filters identical to the native grid by construction — and keeps this file
	// portable, since the helpers behind those queries differ between branches (v5-dev has no
	// `reference_name_query` at all; it registers the query inline).
	row_query(fieldname, row) {
		const field = this.frm.fields_dict.accounts.grid.get_field(fieldname);
		if (!field || !field.get_query) return undefined;
		// The child-table signature is (doc, cdt, cdn).
		return () => field.get_query(this.frm.doc, row.doctype, row.name);
	}

	// Build a control bound to a real parent field, reusing the native df + registered
	// get_query so filters/options stay identical to the standard form.
	make_field(fieldname, opts = {}) {
		const native = this.frm.fields_dict[fieldname];
		if (!native) return null;
		const ndf = native.df;

		const $row = $('<div class="je-field"></div>').appendTo(opts.parent || this.$shell);
		$(`<label class="je-field-label"></label>`)
			.text(opts.label || __(ndf.label || fieldname))
			.appendTo($row);
		const $control = $('<div class="je-field-control"></div>').appendTo($row);

		const ro = this.is_readonly();
		const df = {
			fieldtype: ndf.fieldtype,
			fieldname,
			options: ndf.options,
			precision: ndf.precision,
			label: "",
			read_only: ro ? 1 : 0,
		};
		if (native.get_query) df.get_query = (...a) => native.get_query.apply(this.frm, a);
		if (ndf.fieldtype === "Dynamic Link") df.get_options = (ctrl) => ctrl.doc[ndf.options];

		const ctrl = frappe.ui.form.make_control({
			df,
			parent: $control.get(0),
			doc: this.frm.doc,
			render_input: true,
		});
		ctrl.set_input(this.frm.doc[fieldname]);

		if (!ro && ctrl.$input) {
			const commit = () => {
				const val = ctrl.get_value();
				if (val !== this.frm.doc[fieldname]) this.frm.set_value(fieldname, val);
			};
			ctrl.$input.on("change", commit);
			ctrl.$input.on("awesomplete-selectcomplete", commit);
		}
		this.controls[fieldname] = ctrl;
		return ctrl;
	}

	// Same idea for a child row: writes through frappe.model.set_value so every native
	// Journal Entry Account trigger still fires.
	make_row_field(row, fieldname, opts = {}) {
		const ro = this.is_readonly();
		const $wrap = $('<div class="je-row-field"></div>').appendTo(opts.parent);
		if (opts.label) {
			$('<label class="je-field-label"></label>').text(opts.label).appendTo($wrap);
		}
		const $control = $('<div class="je-field-control"></div>').appendTo($wrap);

		const df = {
			fieldtype: opts.fieldtype,
			fieldname,
			options: opts.options,
			label: "",
			read_only: ro ? 1 : 0,
			placeholder: opts.placeholder,
		};
		if (opts.get_query) df.get_query = opts.get_query;
		if (opts.fieldtype === "Dynamic Link") df.get_options = (ctrl) => ctrl.doc[opts.options];

		const ctrl = frappe.ui.form.make_control({
			df,
			parent: $control.get(0),
			doc: row,
			render_input: true,
		});
		ctrl.set_input(row[fieldname] == null ? "" : row[fieldname]);

		if (!ro && ctrl.$input) {
			const commit = () => {
				const val = ctrl.get_value();
				if (val === row[fieldname]) return;
				frappe.model.set_value(row.doctype, row.name, fieldname, val);
			};
			ctrl.$input.on("change", commit);
			ctrl.$input.on("awesomplete-selectcomplete", commit);
		}

		// Chip editors are rebuilt on every open; only cache the persistent line controls.
		if (!opts.transient) this.row_controls[row.name][fieldname] = ctrl;
		return ctrl;
	}
};

// These handlers MERGE with the upstream Journal Entry events (this file is wired through
// `doctype_js`, so nothing here replaces journal_entry.js). The instance is created lazily
// on `refresh` and cached on `frm._je_ux`; field and child events drive the light in-place
// sync so the overlay and the native form stay consistent both ways.
frappe.ui.form.on("Journal Entry", {
	refresh(frm) {
		frm._je_ux = frm._je_ux || new erpnext.dokos.JournalEntryLedger(frm);
		frm._je_ux.refresh();
	},
	onload_post_render: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	company: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	voucher_type: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	posting_date: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	accounting_journal: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	multi_currency: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	from_template: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	total_debit: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	total_credit: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	difference: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
});

frappe.ui.form.on("Journal Entry Account", {
	account: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	party: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	party_type: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	debit_in_account_currency: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	credit_in_account_currency: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	accounting_journal: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	cost_center: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	project: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	reference_name: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	accounts_add: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
	accounts_remove: (frm) => frm._je_ux && frm._je_ux.schedule_render(),
});
