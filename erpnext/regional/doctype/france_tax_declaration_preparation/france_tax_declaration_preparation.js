// Copyright (c) 2022, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: the worksheet became a real VAT declaration — a period, a status, CA3 lines and
// the two accounting follow-through buttons. The summary DataTable is kept on its own tab
// for the per-account / per-rate detail the accountant checks against the ledger.

frappe.ui.form.on("France Tax Declaration Preparation", {
	setup(frm) {
		// the refund of a VAT credit goes to an account of the company
		frm.set_query("refund_bank_account", (doc) => ({
			filters: {
				company: doc.company,
				is_company_account: 1,
			},
		}));
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.period_start) {
			frm.trigger("set_default_period");
		}
	},

	refresh(frm) {
		frm.trigger("set_status_indicator");
		frm.trigger("set_rectificative_intro");
		frm.trigger("add_custom_buttons");
		if (frm.doc.declaration_type === "Opening") {
			// the opening return of the VAT take-over has no line, no control and no summary
			frm.toggle_display("controls_section", false);
			frm.trigger("render_opening");
			return;
		}
		frm.trigger("render_controls");
		frm.trigger("render_late_entries");
		frm.trigger("highlight_inconsistencies");
		frm.trigger("get_summary");

		frm.get_field("deductible_vat").$wrapper.on("page_change", () => {
			frm.trigger("highlight_inconsistencies");
		});

		frm.get_field("collected_vat").$wrapper.on("page_change", () => {
			frm.trigger("highlight_inconsistencies");
		});
	},

	// The default period is the previous one, according to the company periodicity: the CA3
	// of a month is filed in the following month.
	set_default_period(frm) {
		const company = frm.doc.company || frappe.defaults.get_user_default("Company");
		if (!company) return;

		// the settings document is optional: a company without one falls back on Monthly
		frappe.db.get_value("France Tax Settings", company, ["vat_periodicity", "vat_regime"]).then((res) => {
			const periodicity = (res.message && res.message.vat_periodicity) || "Monthly";
			const months = { Monthly: 1, Quarterly: 3, Annual: 12 }[periodicity] || 1;
			const end = frappe.datetime.month_start();
			const start = frappe.datetime.add_months(end, -months);
			frm.set_value("period_start", start);
			frm.set_value("period_end", frappe.datetime.add_days(end, -1));
		});
	},

	period_start(frm) {
		if (frm.doc.period_start && !frm.doc.period_end) {
			frm.set_value("period_end", frappe.datetime.month_end(frm.doc.period_start));
		}
	},

	// @dokos: colours from the shared status map (Draft gray, Prepared / Declared blue, Paid green);
	// set_indicator takes the legacy indicator colour names
	set_status_indicator(frm) {
		if (frm.doc.status) {
			frm.page.set_indicator(__(frm.doc.status), erpnext.dokos.ui.indicator_color(frm.doc.status));
		}
	},

	set_rectificative_intro(frm) {
		if (!frm.doc.is_rectificative || !frm.doc.rectifies) return;
		frm.set_intro(
			__(
				"Rectificative return: it replaces {0} and holds every amount of the period. Its entry and its payment are for the difference only.",
				[frappe.utils.get_form_link(frm.doctype, frm.doc.rectifies, true)]
			),
			"blue"
		);
	},

	// The opening return of the VAT take-over: what it does before it is submitted, and the
	// report of what it did after.
	render_opening(frm) {
		const $wrapper = frm.get_field("opening_report_html").$wrapper.empty();
		const cutoff = frappe.datetime.str_to_user(frm.doc.period_end);
		if (frm.doc.docstatus === 0) {
			frm.set_intro(
				__(
					"VAT take-over: when you submit, every VAT entry up to {0} is marked as declared outside Dokos, except the vouchers listed below. The credit carried forward is line 22 of the first return. Nothing is booked.",
					[cutoff]
				),
				"blue"
			);
			return;
		}

		let report = frm.doc.opening_report;
		if (typeof report === "string") {
			try {
				report = JSON.parse(report);
			} catch {
				report = null;
			}
		}
		if (!report) return;

		const money = (value) => format_currency(value, report.currency);
		const line = (text) => $("<p>").text(text).appendTo($wrapper);
		$("<h6>").text(__("Take-over report")).appendTo($wrapper);
		line(__("{0} VAT entries were in no Dokos return at {1}.", [report.undeclared_before, cutoff]));
		line(__("{0} entries are marked as declared outside Dokos.", [report.stamped]));
		line(
			__("{0} vouchers are left out: the first return takes them as late entries.", [
				report.excluded.length,
			])
		);
		line(
			__("VAT credit carried forward: {0}. The ledger holds {1} at {2}.", [
				money(report.credit_carried),
				money(report.credit_on_ledger),
				cutoff,
			])
		);

		if (!report.residual.length) {
			line(__("The declared history leaves no balance on the VAT accounts."));
			return;
		}
		$("<h6>").text(__("Balances the declared history leaves on the VAT accounts")).appendTo($wrapper);
		const $table = $('<table class="table table-bordered table-sm">').appendTo($wrapper);
		report.residual.forEach((row) => {
			const side = row.balance > 0 ? __("Dr") : __("Cr");
			const $row = $("<tr>").appendTo($table);
			$("<td>").text(row.account).appendTo($row);
			$('<td class="text-right text-nowrap">')
				.text(`${money(Math.abs(row.balance))} ${side}`)
				.appendTo($row);
		});
		line(
			__(
				"A balance is normal when the entry of the last return is booked after {0}. If no return explains it, propose the clearing entry and review it: it is a draft.",
				[cutoff]
			)
		);
	},

	// The results of the controls, the failed ones first. A failed blocking control stops the
	// declaration on the server; the panel says why before the accountant tries.
	render_controls(frm) {
		const field = frm.get_field("controls_html");
		let controls = frm.doc.controls || [];
		if (typeof controls === "string") {
			try {
				controls = JSON.parse(controls);
			} catch {
				controls = [];
			}
		}
		frm.toggle_display("controls_section", controls.length > 0);
		field.$wrapper.empty();
		if (!controls.length) return;

		const failed = (level) => controls.filter((c) => c.status === "Failed" && c.level === level).length;
		const blocking = failed("Blocking");
		const warnings = failed("Warning");

		const $panel = $('<div class="vat-controls">').appendTo(field.$wrapper);
		const $header = $('<div class="vat-controls-header">').appendTo($panel);
		if (blocking) {
			$header.append($('<span class="indicator-pill red">').text(__("{0} blocking", [blocking])));
		}
		if (warnings) {
			$header.append($('<span class="indicator-pill orange">').text(__("{0} to check", [warnings])));
		}
		if (!blocking && !warnings) {
			$header.append($('<span class="indicator-pill green">').text(__("All controls passed")));
		}

		controls.forEach((control) => {
			const state =
				control.status !== "Failed"
					? "passed"
					: control.level === "Blocking"
					? "blocking"
					: "warning";
			const $row = $(`<div class="vat-control vat-control-${state}">`).appendTo($panel);
			$row.append('<span class="vat-control-dot"></span>');
			const $body = $("<div>").appendTo($row);
			$('<div class="vat-control-title">').text(control.title).appendTo($body);
			if (control.detail) {
				$('<div class="vat-control-detail">').text(control.detail).appendTo($body);
			}
			if (control.action && frm.doc.docstatus === 0) {
				$('<a class="vat-control-action">')
					.text(control.action.label)
					.on("click", () => {
						if (control.action.method) {
							frm.events[control.action.method](frm);
							return;
						}
						frappe.route_options = control.action.route_options;
						frappe.set_route(control.action.route);
					})
					.appendTo($body);
			}
		});
	},

	// VAT due of an earlier year above the limit: one draft rectificative return per period.
	make_rectificative_returns(frm) {
		frappe.call({ method: "make_rectificative_returns", doc: frm.doc, freeze: true }).then((res) => {
			const { returns = [], not_declared = [] } = res.message || {};
			const messages = [];
			if (returns.length) {
				const links = returns.map((name) => frappe.utils.get_form_link(frm.doctype, name, true));
				messages.push(
					__("Rectificative returns to check and declare: {0}. Then prepare this return again.", [
						links.join(", "),
					])
				);
			}
			if (not_declared.length) {
				messages.push(
					__("No return is declared for {0}: declare these periods with an ordinary return.", [
						not_declared.join(", "),
					])
				);
			}
			frappe.msgprint({ title: __("Rectificative returns"), message: messages.join("<br><br>") });
		});
	},

	// The entries dated before the period, per original month, and their mention for the
	// correspondence frame of the form.
	render_late_entries(frm) {
		const field = frm.get_field("controls_html");
		let late = frm.doc.late_entries;
		if (typeof late === "string") {
			try {
				late = JSON.parse(late);
			} catch {
				late = null;
			}
		}
		const groups = (late && late.groups) || [];
		if (!groups.length) return;
		frm.toggle_display("controls_section", true);

		const months = moment.months();
		const money = (value) => format_currency(value, frm.doc.currency || "EUR", 0);
		const $panel = $('<div class="vat-controls vat-late-entries">').appendTo(field.$wrapper);
		$('<div class="vat-controls-header">')
			.append($('<span class="vat-control-title">').text(__("Late entries")))
			.append($('<span class="indicator-pill blue">').text(frm.doc.late_entries_count))
			.appendTo($panel);

		groups.forEach((group) => {
			const $row = $('<div class="vat-control vat-control-warning">').appendTo($panel);
			$row.append('<span class="vat-control-dot"></span>');
			const $body = $("<div>").appendTo($row);
			const side = group.side === "deductible" ? __("Deductible VAT") : __("Collected VAT");
			const rate = group.tax_rate ? ` · ${group.tax_rate} %` : "";
			$('<div class="vat-control-title">')
				.text(`${months[group.month - 1]} ${group.year} · ${side}${rate}`)
				.appendTo($body);
			const parts = [];
			if (group.base_amount) parts.push(__("Base {0}", [money(group.base_amount)]));
			if (group.tax_amount) parts.push(__("VAT {0}", [money(group.tax_amount)]));
			if (group.line_code) parts.push(__("line {0}", [group.line_code]));
			$('<div class="vat-control-detail">').html(parts.join(" · ")).appendTo($body);
		});

		$('<pre class="vat-late-correspondence">').text(late.correspondence).appendTo($panel);
		if (frm.doc.docstatus === 0) {
			$('<div class="vat-late-action">')
				.append(
					$('<button class="btn btn-default btn-xs">')
						.text(__("Add to the correspondence"))
						.on("click", () => {
							const current = (frm.doc.correspondence || "").trim();
							if (current.includes(late.correspondence)) return;
							frm.set_value(
								"correspondence",
								current ? `${current}\n${late.correspondence}` : late.correspondence
							);
							frm.scroll_to_field("correspondence");
						})
				)
				.appendTo($panel);
		}
	},

	add_custom_buttons(frm) {
		if (frm.is_new()) return;

		if (frm.doc.declaration_type === "Opening") {
			if (frm.doc.docstatus === 1 && !frm.doc.journal_entry) {
				frm.add_custom_button(__("Propose the clearing entry"), () => {
					frappe
						.call({ method: "make_return_journal_entry", doc: frm.doc, freeze: true })
						.then((res) => {
							frm.reload_doc();
							if (res.message) frappe.set_route("Form", "Journal Entry", res.message);
						});
				});
			}
			return;
		}

		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Prepare"), () => {
				frappe.call({ method: "prepare", doc: frm.doc, freeze: true }).then(() => frm.save());
			}).addClass("btn-primary");
		}

		if ((frm.doc.declaration_type || "CA3") === "CA3" && (frm.doc.lines || []).length) {
			// a copy on the official form, to read and to keep: the return itself is filed online
			frm.add_custom_button(__("Print the CERFA"), () => {
				window.open(
					frappe.urllib.get_full_url(
						"/api/method/erpnext.regional.france.vat_cerfa.print_cerfa?name=" +
							encodeURIComponent(frm.doc.name)
					)
				);
			});
		}

		if (frm.doc.docstatus !== 1) return;

		if ((frm.doc.declaration_type || "CA3") === "CA3") {
			// the files to give to the EDI partner and to keep: Dokos does not transmit the return
			frm.add_custom_button(__("Export the data file"), () => {
				frappe.call({ method: "export_data_files", doc: frm.doc, freeze: true }).then((res) => {
					frm.reload_doc();
					frappe.show_alert({
						message: __("{0} files attached to the return", [(res.message || []).length]),
						indicator: "green",
					});
				});
			});
		}

		if (!frm.doc.journal_entry) {
			frm.add_custom_button(__("Book the VAT return"), () => {
				frappe
					.call({ method: "make_return_journal_entry", doc: frm.doc, freeze: true })
					.then((res) => {
						frm.reload_doc();
						if (res.message) frappe.set_route("Form", "Journal Entry", res.message);
					});
			});
		}

		if (!frm.doc.payment_voucher && frm.doc.amount_to_pay > 0) {
			frm.add_custom_button(__("Record the payment"), () => {
				frappe.call({ method: "make_payment_entry", doc: frm.doc, freeze: true }).then((res) => {
					frm.reload_doc();
					if (res.message) frappe.set_route("Form", "Journal Entry", res.message);
				});
			});
		}

		frm.add_custom_button(__("Create rectificative return"), () => {
			frappe
				.call({
					method: "erpnext.regional.doctype.france_tax_declaration_preparation.france_tax_declaration_preparation.make_rectificative_return",
					args: { name: frm.doc.name },
					freeze: true,
				})
				.then((res) => {
					if (res.message) frappe.set_route("Form", frm.doctype, res.message.name);
				});
		});

		if (frm.doc.status !== "Paid") {
			frm.add_custom_button(__("Mark as paid"), () => {
				frappe
					.call({
						method: "mark_paid",
						doc: frm.doc,
						args: {
							voucher_type: frm.doc.payment_voucher_type,
							voucher_no: frm.doc.payment_voucher,
						},
						freeze: true,
					})
					.then(() => frm.reload_doc());
			});
		}
	},

	get_deductible_vat(frm) {
		frm.events.get_data(frm, "get_deductible_vat", "deductible_details");
	},

	get_collected_vat(frm) {
		frm.events.get_data(frm, "get_collected_vat", "collected_details");
	},

	get_data(frm, method, field) {
		frappe
			.call({
				method: method,
				doc: frm.doc,
				freeze: true,
			})
			.then((res) => {
				frm.refresh();
				if (res.message) {
					frm.get_field(field).$wrapper.html(res.message);
				}
				frm.trigger("highlight_inconsistencies");
				frm.trigger("get_summary");
				frm.dirty();
			});
	},

	highlight_inconsistencies(frm) {
		(frm.doc.deductible_vat || []).map((d) => {
			highlight_inconsistencies(frm, d.doctype, d.name);
		});

		(frm.doc.collected_vat || []).map((d) => {
			highlight_inconsistencies(frm, d.doctype, d.name);
		});
	},

	get_summary(frm) {
		frappe
			.call({
				method: "get_summary",
				doc: frm.doc,
				freeze: true,
			})
			.then((res) => {
				if (res.message) {
					let columns = res.message.columns.map((column) => {
						return Object.assign(column, {
							format: (value, row, col, data) => {
								if (data.bold) {
									return value.bold();
								}
								return value || "";
							},
						});
					});

					new frappe.DataTable(frm.get_field("summary").$wrapper.get(0), {
						columns: columns,
						data: res.message.data,
						serialNoColumn: false,
						checkboxColumn: false,
						noDataMessage: __("No Data"),
						disableReorderColumn: true,
						cellHeight: 35,
						language: frappe.boot.lang,
						layout: "fixed",
					});
				}
			});
	},
});

frappe.ui.form.on("France Tax Declaration Preparation Details", {
	collectible_vat_add(frm, cdt, cdn) {
		highlight_inconsistencies(frm, cdt, cdn);
	},
	deductible_vat_add(frm, cdt, cdn) {
		highlight_inconsistencies(frm, cdt, cdn);
	},
	collectible_vat_remove(frm, cdt, cdn) {
		highlight_inconsistencies(frm, cdt, cdn);
	},
	deductible_vat_remove(frm, cdt, cdn) {
		highlight_inconsistencies(frm, cdt, cdn);
	},
	collectible_vat_move(frm, cdt, cdn) {
		highlight_inconsistencies(frm, cdt, cdn);
	},
	deductible_vat_move(frm, cdt, cdn) {
		highlight_inconsistencies(frm, cdt, cdn);
	},
});

const highlight_inconsistencies = (frm, cdt, cdn) => {
	const row = locals[cdt][cdn];
	if (Math.round(row.tax_rate * row.taxable_amount, 2) != Math.round(row.vat_amount * 100, 2)) {
		frm.get_field(row.parentfield)
			.$wrapper.find(`[data-idx="${row.idx}"]`)
			.css("background-color", "var(--surface-red-1)"); // @dokos: Espresso surface token
	} else {
		frm.get_field(row.parentfield).$wrapper.find(`[data-idx="${row.idx}"]`).css("background-color", "");
	}
};
