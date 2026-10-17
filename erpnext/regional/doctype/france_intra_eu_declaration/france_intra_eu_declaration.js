// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: the French intra-EU declaration (DES, état récapitulatif TVA). The child tables are the
// data; the form reads them through one call (get_summary): the counters, the declared lines with
// the invoice rows each one sums, the late rows, the excluded rows and the reconciliation with
// the VAT return. A row is excluded by hand from the summary, with a note, rather than in the
// grid. The controls panel is shared with the VAT return:
// public/js/regional/france/declaration_controls.js.

const IEU_STATUS_THEMES = { Draft: "gray", Prepared: "blue", Declared: "blue", Filed: "green" };

frappe.ui.form.on("France Intra-EU Declaration", {
	onload(frm) {
		if (frm.is_new() && !frm.doc.period_start) {
			// the declaration of a month is filed in the following month
			frm.set_value("period_start", frappe.datetime.add_months(frappe.datetime.month_start(), -1));
		}
	},

	refresh(frm) {
		frm.trigger("set_status_indicator");
		frm.trigger("add_custom_buttons");
		erpnext.regional.france.render_controls(frm, "controls_html", frm.doc.controls, {
			section_fieldname: "controls_section",
		});
		frm.trigger("render_summary");
	},

	set_status_indicator(frm) {
		if (!frm.doc.status || frm.doc.docstatus === 2) return;
		const theme = IEU_STATUS_THEMES[frm.doc.status] || "gray";
		// a declaration is feminine in French: the context gives "Préparée", not "Préparé"
		const label = __(frm.doc.status, null, "Status of an intra-EU declaration");
		frm.page.set_indicator(label, erpnext.dokos.ui.indicator_color(theme));
	},

	add_custom_buttons(frm) {
		if (frm.is_new()) return;

		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Prepare"), () => {
				frappe.call({ method: "prepare", doc: frm.doc, freeze: true }).then(() => frm.save());
			}).addClass("btn-primary");
			frm.add_custom_button(__("Check VAT numbers"), () => frm.events.check_vat_numbers(frm));
			frm.add_custom_button(__("Generate the file"), () => frm.events.generate_file(frm));
		}

		if (frm.doc.export_file) {
			frm.add_custom_button(__("Download the file"), () => window.open(frm.doc.export_file));
		}

		frm.add_custom_button(__("Export the lines"), () => frm.events.export_lines(frm), __("Export"));

		if (frm.doc.docstatus === 1 && frm.doc.status === "Declared") {
			frm.add_custom_button(__("Mark as filed"), () => frm.events.mark_as_filed(frm)).addClass(
				"btn-primary"
			);
		}
	},

	check_vat_numbers(frm) {
		frm.call({
			method: "check_vat_numbers",
			doc: frm.doc,
			freeze: true,
			freeze_message: __("Checking the VAT numbers in VIES..."),
		}).then((res) => {
			const counts = res.message || {};
			frm.reload_doc();
			frappe.show_alert({
				message: __("VIES: {0} valid, {1} invalid, {2} unavailable", [
					counts.Valid || 0,
					counts.Invalid || 0,
					counts.Unavailable || 0,
				]),
				indicator: counts.Invalid ? "red" : counts.Unavailable ? "orange" : "green",
			});
		});
	},

	// The action of the "rows left out" control: scroll to the excluded rows of the summary.
	show_excluded_rows(frm) {
		const $section = frm
			.get_field("summary_html")
			.$wrapper.find(".ieu-excluded")
			.first()
			.closest(".ieu-section");
		if ($section.length) frappe.utils.scroll_to($section, true, 80);
	},

	generate_file(frm) {
		const generate = () =>
			frm.call({ method: "generate_file", doc: frm.doc, freeze: true }).then(() => {
				frm.reload_doc();
				frappe.show_alert({ message: __("File generated and attached"), indicator: "green" });
			});
		if (frm.is_dirty()) {
			frm.save().then(generate);
		} else {
			generate();
		}
	},

	// The computation lines (with the columns of the extensions) in a spreadsheet.
	export_lines(frm) {
		frappe.prompt(
			[
				{
					fieldname: "file_format",
					fieldtype: "Select",
					label: __("Format"),
					options: [
						{ value: "CSV", label: __("CSV") },
						{ value: "Excel", label: __("Excel") },
					],
					default: "Excel",
					reqd: 1,
				},
			],
			({ file_format }) => {
				const args = new URLSearchParams({ name: frm.doc.name, file_format });
				window.open(
					`/api/method/erpnext.regional.doctype.france_intra_eu_declaration.france_intra_eu_declaration.export_lines?${args}`
				);
			},
			__("Export the lines"),
			__("Export")
		);
	},

	mark_as_filed(frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Mark as filed"),
			fields: [
				{
					fieldname: "help",
					fieldtype: "HTML",
					options: `<p class="text-muted">${__(
						"Upload the file in your douane.gouv.fr account first: Dokos does not transmit the declaration."
					)}</p>`,
				},
				{
					fieldname: "filed_on",
					fieldtype: "Date",
					label: __("Filed On"),
					reqd: 1,
					default: frappe.datetime.get_today(),
				},
				{ fieldname: "filing_reference", fieldtype: "Data", label: __("Filing Reference") },
			],
			primary_action_label: __("Mark as filed"),
			primary_action(values) {
				frm.call({ method: "mark_as_filed", doc: frm.doc, args: values, freeze: true }).then(() => {
					dialog.hide();
					frm.reload_doc();
				});
			},
		});
		dialog.show();
	},

	render_summary(frm) {
		const $wrapper = frm.get_field("summary_html").$wrapper.empty();
		const $reconciliation = frm.get_field("reconciliation_html").$wrapper.empty();
		if (frm.is_new()) return;
		frm.call({ method: "get_summary", doc: frm.doc }).then((res) => {
			if (!res.message) return;
			new IntraEuSummary(frm, $wrapper, res.message).render();
			new IntraEuReconciliation($reconciliation, res.message.reconciliation).render();
		});
	},
});

// The reconciliation with the VAT return, as in the approved mockup: the declared amount, what
// leads to the base of the same invoices in the VAT return, and the difference; then one row per
// VAT return and the invoices whose base differs. The lines come translated from the server
// (erpnext/regional/france/intra_eu/reconciliation_view.py).
class IntraEuReconciliation {
	constructor($wrapper, view) {
		this.$wrapper = $wrapper;
		this.view = view;
	}

	render() {
		if (!this.view) return;
		if (this.view.lines.length) this.$wrapper.append(this.lines());
		if (this.view.note)
			$('<p class="text-muted ieu-recon-note">').text(this.view.note).appendTo(this.$wrapper);
		if (this.view.returns.length) this.$wrapper.append(this.returns_table());
		if (this.view.differences.length) this.$wrapper.append(this.differences_table());
	}

	lines() {
		const $lines = $('<div class="ieu-recon">');
		this.view.lines.forEach((line) => {
			$(`<div class="ieu-recon-row${line.total ? " ieu-recon-total" : ""}">`)
				.append($("<span>").text(line.label))
				.append($('<span class="ieu-num">').text(this.money(line.amount)))
				.appendTo($lines);
		});
		return $lines;
	}

	returns_table() {
		const $table = this.table([
			[__("VAT Return")],
			[__("Period")],
			[__("Invoices"), true],
			[__("Base in the VAT return"), true],
			[__("Declared base"), true],
			[__("Difference"), true],
			[__("E2 outside the declarations"), true],
		]);
		this.view.returns.forEach((row) => {
			const period = [row.period_start, row.period_end].map((d) => frappe.datetime.str_to_user(d));
			this.row($table, [
				this.link("France Tax Declaration Preparation", row.vat_return),
				period.join(" – "),
				row.invoice_count,
				this.money(row.ca3_base),
				this.money(row.declared),
				this.money(row.difference),
				row.outside_scope ? this.money(row.outside_scope) : "",
			]);
		});
		return this.wrap($table);
	}

	differences_table() {
		const $table = this.table([
			[__("Invoice")],
			[__("VAT Return")],
			[__("Line")],
			[__("Base in the VAT return"), true],
			[__("Declared base"), true],
			[__("Difference"), true],
		]);
		this.view.differences.forEach((row) => {
			this.row($table, [
				this.link("Sales Invoice", row.invoice),
				this.link("France Tax Declaration Preparation", row.vat_return),
				row.line || "",
				this.money(row.ca3_base),
				this.money(row.declared),
				this.money(row.difference),
			]);
		});
		return this.wrap($table);
	}

	table(headers) {
		const $table = $('<table class="ieu-table">');
		const $head = $("<tr>").appendTo($("<thead>").appendTo($table));
		headers.forEach(([label, numeric]) =>
			$(`<th${numeric ? ' class="ieu-num"' : ""}>`)
				.text(label)
				.appendTo($head)
		);
		$("<tbody>").appendTo($table);
		return $table.data(
			"numeric",
			headers.map(([, numeric]) => Boolean(numeric))
		);
	}

	row($table, cells) {
		const numeric = $table.data("numeric");
		const $row = $("<tr>").appendTo($table.find("tbody"));
		cells.forEach((cell, index) => {
			const $cell = $(`<td${numeric[index] ? ' class="ieu-num"' : ""}>`).appendTo($row);
			if (cell instanceof jQuery) $cell.append(cell);
			else $cell.text(cell);
		});
	}

	wrap($table) {
		return $('<div class="ieu-section">').append($('<div class="ieu-table-wrap">').append($table));
	}

	link(doctype, name) {
		if (!name) return "";
		return $("<a>").attr("href", frappe.utils.get_form_link(doctype, name)).text(name);
	}

	money(value) {
		return format_currency(value, "EUR", 2);
	}
}

// The view of the declaration, as in the approved mockup: a strip of counters, the declared lines
// (a click shows the invoice rows of a line), the late and regularisation rows, the excluded rows.
class IntraEuSummary {
	constructor(frm, $wrapper, summary) {
		this.frm = frm;
		this.$wrapper = $wrapper;
		this.summary = summary;
		this.is_des = frm.doc.declaration_kind === "DES";
	}

	render() {
		this.$wrapper.append(this.stats());
		this.$wrapper.append(
			this.section(__("Declared lines"), this.declared_subtitle(), this.declared_table())
		);
		this.$wrapper.append(
			this.section(
				__("Late invoices and regularisations"),
				__("already included in the lines above"),
				this.late_table()
			)
		);
		this.$wrapper.append(
			this.section(
				__("Excluded rows"),
				__("on the control statement, not in the file"),
				this.excluded_table()
			)
		);
	}

	declared_subtitle() {
		return this.is_des
			? __("one line per customer, rounded to the euro")
			: __("one line per customer and régime, rounded to the euro");
	}

	stats() {
		const s = this.summary.stats;
		const items = [
			[__("Declared lines"), s.line_count],
			[__("Declared amount"), this.money(s.total_value, 0)],
			[__("Invoices"), s.invoice_count],
			[__("Excluded rows"), s.excluded_count, s.excluded_count > 0],
			[__("Rounded to zero"), s.rounded_to_zero_count],
			[__("Late"), s.late_count, s.late_count > 0],
		];
		const $stats = $('<div class="ieu-stats">');
		items.forEach(([label, value, warn]) => {
			$('<div class="ieu-stat">')
				.append($('<div class="ieu-stat-label">').text(label))
				.append($(`<div class="ieu-stat-value${warn ? " ieu-warn" : ""}">`).text(value))
				.appendTo($stats);
		});
		return $stats;
	}

	section(title, subtitle, $content) {
		const $section = $('<div class="ieu-section">');
		$('<div class="ieu-section-title">')
			.text(title)
			.append($('<span class="ieu-section-subtitle">').text(subtitle))
			.appendTo($section);
		return $section.append($('<div class="ieu-table-wrap">').append($content));
	}

	table(headers) {
		const $table = $('<table class="ieu-table">');
		const $head = $("<tr>").appendTo($("<thead>").appendTo($table));
		headers.forEach(([label, numeric]) =>
			$(`<th${numeric ? ' class="ieu-num"' : ""}>`)
				.text(label)
				.appendTo($head)
		);
		return { $table, $body: $("<tbody>").appendTo($table) };
	}

	empty($body, colspan) {
		$(`<tr><td colspan="${colspan}" class="text-muted">`).appendTo($body).find("td").text(__("None."));
	}

	declared_table() {
		const { $table, $body } = this.table([
			[__("Line")],
			[__("Customer VAT number")],
			[__("Customer")],
			[this.is_des ? __("Country") : __("Régime")],
			[__("VIES")],
			[__("Amount (€)"), true],
		]);
		if (!this.summary.lines.length) this.empty($body, 6);
		this.summary.lines.forEach((line) => this.declared_row($body, line));
		return $table;
	}

	declared_row($body, line) {
		const $row = $(`<tr class="ieu-line${line.rounded_to_zero ? " ieu-muted" : ""}" tabindex="0">`);
		$row.attr("aria-expanded", "false");
		$('<td class="text-nowrap">')
			.append('<span class="ieu-caret">›</span> ')
			.append(
				document.createTextNode(line.line_number ? String(line.line_number).padStart(6, "0") : "—")
			)
			.appendTo($row);
		$('<td class="ieu-mono">')
			.text(line.partner_vat || "")
			.appendTo($row);
		$("<td>")
			.text(line.party_name || "")
			.appendTo($row);
		$("<td>")
			.text(this.is_des ? line.partner_country || "" : line.regime || "")
			.appendTo($row);
		$("<td>").append(this.vies_pill(line.vies_status)).appendTo($row);
		const $amount = $('<td class="ieu-num">').text(this.money(line.value, 0)).appendTo($row);
		if (line.rounded_to_zero) {
			$amount.append(" ", $('<span class="indicator-pill gray">').text(__("rounded to zero")));
		}
		$row.appendTo($body);

		const $details = line.computations.map((row) => this.computation_row(row).appendTo($body));
		const toggle = () => {
			const open = $row.attr("aria-expanded") !== "true";
			$row.attr("aria-expanded", String(open)).toggleClass("ieu-open", open);
			$details.forEach(($detail) => $detail.prop("hidden", !open));
		};
		$row.on("click", toggle).on("keydown", (event) => {
			if (event.key === "Enter" || event.key === " ") {
				event.preventDefault();
				toggle();
			}
		});
	}

	computation_row(row) {
		const $row = $('<tr class="ieu-detail" hidden>');
		const $source = $('<td colspan="2">').append(this.source_link(row));
		if (row.late) $source.append(" ", $('<span class="indicator-pill orange">').text(__("late")));
		this.extension_values($source, row.extensions);
		$source.appendTo($row);
		$("<td>")
			.text(row.item_code || "")
			.appendTo($row);
		$("<td>")
			.text(frappe.datetime.str_to_user(row.source_date) || "")
			.appendTo($row);
		const $action = $("<td>").appendTo($row);
		if (this.summary.can_edit) {
			$('<button class="btn btn-xs btn-default">')
				.text(__("Exclude"))
				.on("click", (event) => {
					event.stopPropagation();
					this.exclude(row);
				})
				.appendTo($action);
		}
		$('<td class="ieu-num">').text(this.money(row.value, 2)).appendTo($row);
		return $row;
	}

	// The columns the extension apps add (hook france_intra_eu_line_extensions).
	extension_values($cell, values) {
		if (!values || !values.length) return;
		const text = values.map(([label, value]) => `${__(label)}: ${value}`).join(" · ");
		$('<div class="ieu-extensions text-muted small">').text(text).appendTo($cell);
	}

	late_table() {
		const { $table, $body } = this.table([
			[__("Invoice")],
			[__("Customer")],
			[__("Original period")],
			[__("Amount (€)"), true],
		]);
		if (!this.summary.late.length) this.empty($body, 4);
		this.summary.late.forEach((row) => {
			const $row = $("<tr>").appendTo($body);
			$("<td>").append(this.source_link(row)).appendTo($row);
			$("<td>")
				.text(row.party_name || "")
				.appendTo($row);
			$("<td>")
				.text(row.original_period || row.regularisation_of || "")
				.appendTo($row);
			$('<td class="ieu-num">').text(this.money(row.value, 2)).appendTo($row);
		});
		return $table;
	}

	excluded_table() {
		const { $table, $body } = this.table([
			[__("Invoice")],
			[__("Customer")],
			[__("Amount (€)"), true],
			[__("Reason")],
			[""],
		]);
		if (!this.summary.excluded.length) this.empty($body, 5);
		this.summary.excluded.forEach((row) => {
			const $row = $('<tr class="ieu-excluded">').appendTo($body);
			$("<td>").append(this.source_link(row)).appendTo($row);
			$("<td>")
				.text(row.party_name || "")
				.appendTo($row);
			$('<td class="ieu-num">').text(this.money(row.base_value, 2)).appendTo($row);
			const reason = row.note ? `${row.reason}: ${row.note}` : row.reason;
			$('<td class="ieu-reason">').text(reason).appendTo($row);
			const $action = $("<td>").appendTo($row);
			if (row.manual && this.summary.can_edit) {
				$('<button class="btn btn-xs btn-default">')
					.text(__("Include again"))
					.on("click", () => this.call("include_row", { row_name: row.name }))
					.appendTo($action);
			}
		});
		return $table;
	}

	exclude(row) {
		frappe.prompt(
			[
				{
					fieldname: "note",
					fieldtype: "Small Text",
					label: __("Why is this row excluded?"),
					reqd: 1,
					description: __("Printed on the control statement."),
				},
			],
			({ note }) => this.call("exclude_row", { row_name: row.name, note }),
			__("Exclude {0}", [row.source_name]),
			__("Exclude")
		);
	}

	call(method, args) {
		const run = () =>
			this.frm
				.call({ method, doc: this.frm.doc, args, freeze: true })
				.then(() => this.frm.reload_doc());
		if (this.frm.is_dirty()) {
			this.frm.save().then(run);
		} else {
			run();
		}
	}

	source_link(row) {
		return $("<a>")
			.attr("href", frappe.utils.get_form_link(row.source_doctype, row.source_name))
			.text(row.source_name || "")
			.on("click", (event) => event.stopPropagation());
	}

	vies_pill(status) {
		if (!status) return $('<span class="text-muted">').text(__("Not checked"));
		const theme = { Valid: "green", Invalid: "red", Unavailable: "orange" }[status] || "gray";
		return $(`<span class="indicator-pill ${theme}">`).text(__(status));
	}

	money(value, precision) {
		return format_currency(value, "EUR", precision);
	}
}
