// Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.query_reports["Fichier des Ecritures Comptables"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			reqd: 1,
		},
		{
			fieldname: "fiscal_year",
			label: __("Fiscal Year"),
			fieldtype: "Link",
			options: "Fiscal Year",
			default: erpnext.utils.get_fiscal_year(frappe.datetime.get_today()),
			reqd: 1,
			on_change: function () {
				const fiscal_year = frappe.query_report.get_filter_value("fiscal_year");
				const fiscal_year_dates = erpnext.utils.get_fiscal_year(fiscal_year, true);
				frappe.query_report.set_filter_value("from_date", fiscal_year_dates[1]);
				frappe.query_report.set_filter_value("to_date", fiscal_year_dates[2]);
			},
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: erpnext.utils.get_fiscal_year(frappe.datetime.get_today(), true)[1],
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: erpnext.utils.get_fiscal_year(frappe.datetime.get_today(), true)[2],
			reqd: 1,
		},
	],
	onload: function (query_report) {
		query_report.page.add_inner_button(__("Export"), function () {
			fec_export(query_report);
		});

		query_report.page.add_inner_button(__("Export with reference files"), function () {
			fec_export(query_report, true);
		});

		// @dokos: one dialog for the whole state of the file — totals, per-journal
		// breakdown, the à-nouveaux and every DGFiP anomaly. The à-nouveaux are computed
		// rather than stored, so this is also the only place an accountant can see the
		// opening position the export will actually emit, or learn that it emits none.
		query_report.page.add_inner_button(__("Analyse"), function () {
			fec_analyse(query_report);
		});

		query_report.page.add_inner_button(__("Export descriptif"), function () {
			fec_export_descriptif(query_report);
		});

		query_report.add_chart_buttons_to_toolbar = function () {
			//
		};

		query_report.add_card_button_to_toolbar = function () {
			//
		};

		query_report.export_report = function () {
			fec_export(query_report);
		};
	},
};

// @dokos: how each severity reads. `error` is not merely the loudest colour — it is the
// severity that interrupts an export and refuses a Period Closing Voucher submit.
const FEC_SEVERITIES = [
	{ key: "error", icon: "✖", color: "var(--red-600)", title: __("Errors") },
	{ key: "warning", icon: "⚠", color: "var(--orange-600)", title: __("Warnings") },
	{ key: "info", icon: "ℹ", color: "var(--blue-600)", title: __("Information") },
];

const fec_esc = (value) => frappe.utils.escape_html(String(value == null ? "" : value));

// @dokos
const fec_analytics = function (query_report, callback) {
	frappe.call({
		method: "erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables.get_fec_analytics",
		args: { filters: query_report.get_values() },
		freeze: true,
		freeze_message: __("Analysing the FEC…"),
		callback: function (r) {
			if (r.message) callback(r.message);
		},
	});
};

// @dokos
const fec_analyse = function (query_report) {
	fec_analytics(query_report, (analytics) => fec_show_analytics(query_report, analytics));
};

// @dokos: the summary band. The écart is the number the customer issue was about, so it
// gets its own line and its own colour rather than being left for the reader to subtract.
const fec_summary_html = function (analytics) {
	const totals = analytics.totals || {};
	const balanced = totals.is_balanced;

	const tile = (label, value) => `
		<div style="flex:1 1 120px;min-width:120px">
			<div class="text-muted small">${label}</div>
			<div style="font-size:var(--text-lg);font-weight:600">${value}</div>
		</div>`;

	return `
		<div style="display:flex;flex-wrap:wrap;gap:var(--margin-md);margin-bottom:var(--margin-md)">
			${tile(__("Rows"), totals.rows || 0)}
			${tile(__("Entries"), totals.ecritures || 0)}
			${tile(__("Journals"), totals.journals || 0)}
			${tile(__("Third Parties"), totals.parties || 0)}
		</div>
		<div style="display:flex;flex-wrap:wrap;gap:var(--margin-md);padding:var(--padding-sm) var(--padding-md);
					border:1px solid var(--border-color);border-radius:var(--border-radius-md);
					background-color:${balanced ? "var(--bg-green)" : "var(--bg-red)"}">
			${tile(__("Total Debit"), format_currency(totals.total_debit || 0))}
			${tile(__("Total Credit"), format_currency(totals.total_credit || 0))}
			${tile(
				__("Difference"),
				`<span style="color:${balanced ? "var(--green-600)" : "var(--red-600)"}">${format_currency(
					totals.difference || 0
				)}</span>`
			)}
		</div>`;
};

// @dokos: what the file carries as à-nouveaux — including, deliberately, nothing at all.
const fec_opening_html = function (analytics) {
	const opening = analytics.opening || {};

	let detail;
	if (!opening.is_full_year) {
		detail = __("Partial period — the file carries no opening entries.");
	} else if (opening.included) {
		detail = __("Included, {0} line(s), previous exercice closed by {1}.", [
			opening.lines || 0,
			fec_esc(opening.previous_closing_voucher),
		]);
	} else if (opening.lines) {
		detail = __("Omitted — the previous exercice is not closed. {0} line(s) are waiting.", [
			opening.lines,
		]);
	} else {
		detail = __("None — no position precedes this fiscal year.");
	}

	return `
		<h5 style="margin-top:var(--margin-lg)">${__("Opening Entries")}</h5>
		<p class="text-muted" style="margin-bottom:0">${detail}</p>`;
};

// @dokos: a per-journal breakdown, so an imbalance points at a journal rather than at a
// number. Journals are few — a plain table beats a DataTable and its render timing here.
const fec_journals_html = function (analytics) {
	const journals = analytics.journals || [];
	if (!journals.length) return "";

	const rows = journals
		.map(
			(j) => `<tr>
				<td>${fec_esc(j.code) || `<span class="text-muted">${__("None")}</span>`}</td>
				<td>${fec_esc(j.label)}</td>
				<td class="text-right">${j.ecritures}</td>
				<td class="text-right">${format_currency(j.debit)}</td>
				<td class="text-right">${format_currency(j.credit)}</td>
				<td class="text-right" ${j.difference ? 'style="color:var(--red-600);font-weight:600"' : ""}>
					${format_currency(j.difference)}
				</td>
			</tr>`
		)
		.join("");

	return `
		<h5 style="margin-top:var(--margin-lg)">${__("Journals")}</h5>
		<div style="overflow-x:auto">
			<table class="table table-bordered table-condensed" style="margin-bottom:0">
				<thead><tr>
					<th>${__("Code")}</th><th>${__("Label")}</th>
					<th class="text-right">${__("Entries")}</th>
					<th class="text-right">${__("Debit")}</th>
					<th class="text-right">${__("Credit")}</th>
					<th class="text-right">${__("Difference")}</th>
				</tr></thead>
				<tbody>${rows}</tbody>
			</table>
		</div>`;
};

// @dokos: every anomaly is reported, information included. Only `error` carries a
// consequence; the rest are here to be read.
const fec_anomalies_html = function (analytics) {
	const anomalies = analytics.anomalies || [];
	if (!anomalies.length) {
		return `
			<h5 style="margin-top:var(--margin-lg)">${__("Anomalies")}</h5>
			<p style="color:var(--green-600)">${__(
				"No anomalies detected. The FEC appears compliant with DGFiP requirements."
			)}</p>`;
	}

	const sections = FEC_SEVERITIES.map((severity) => {
		const matching = anomalies.filter((a) => a.type === severity.key);
		if (!matching.length) return "";

		const items = matching
			.map((a) => {
				const samples =
					a.samples && a.samples.length
						? `<div class="text-muted small" style="margin-top:2px">${fec_esc(
								a.samples.join(", ")
						  )}</div>`
						: "";
				return `<li style="margin-bottom:8px">
					<span style="color:${severity.color};font-weight:600">${severity.icon} ${fec_esc(__(a.field))}</span>
					— ${fec_esc(a.message)}${samples}
				</li>`;
			})
			.join("");

		return `
			<div style="margin-top:var(--margin-sm)">
				<div style="font-weight:600;color:${severity.color}">${severity.title} (${matching.length})</div>
				<ul style="padding-left:1.2em;margin-top:4px">${items}</ul>
			</div>`;
	}).join("");

	return `<h5 style="margin-top:var(--margin-lg)">${__("Anomalies")}</h5>${sections}`;
};

// @dokos
const fec_show_analytics = function (query_report, analytics, options) {
	options = options || {};
	const blocking = (analytics.counts || {}).error || 0;

	const dialog = new frappe.ui.Dialog({
		title: options.title || __("FEC Analysis"),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "analytics" }],
	});

	dialog.get_field("analytics").$wrapper.html(`
		${options.intro || ""}
		${fec_summary_html(analytics)}
		${fec_opening_html(analytics)}
		${fec_journals_html(analytics)}
		${fec_anomalies_html(analytics)}`);

	// The escape hatch is deliberate: a file is sometimes needed precisely in order to
	// diagnose it. It is a secondary action, and only offered when something blocks.
	if (options.on_export && blocking) {
		dialog.set_secondary_action_label(__("Export anyway"));
		dialog.set_secondary_action(() => {
			dialog.hide();
			options.on_export();
		});
	}

	dialog.show();
	return dialog;
};

// @dokos
const fec_export_descriptif = function (query_report) {
	open_url_post(frappe.request.url, {
		cmd: "erpnext.regional.france.fec_descriptif.export_descriptif",
		filters: query_report.get_values(),
	});
};

// @dokos: the download itself is a form POST, whose response is a file rather than
// something this code can inspect. So the anomalies are read first, and the accountant
// sees them before a non-compliant file exists — not after. The server repeats the check
// on `confirmed`, so bypassing this path gains nothing.
const fec_export = function (query_report, with_files = false) {
	fec_analytics(query_report, (analytics) => {
		if (!(analytics.counts || {}).error) {
			fec_download(query_report, with_files, false);
			return;
		}

		fec_show_analytics(query_report, analytics, {
			title: __("FEC Anomalies Detected"),
			intro: `<p style="color:var(--red-600);font-weight:600">${__(
				"The file does not satisfy every DGFiP check. Review the anomalies below before exporting."
			)}</p>`,
			on_export: () => fec_download(query_report, with_files, true),
		});
	});
};

// @dokos
const fec_download = function (query_report, with_files, confirmed) {
	frappe.show_alert({
		message: __("Your FEC is being prepared"),
		indicator: "green",
	});

	if (with_files) {
		frappe
			.call({
				method: "erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables.export_report",
				args: {
					filters: query_report.get_values(),
					with_files: with_files,
					confirmed: confirmed ? 1 : 0,
				},
			})
			.then((r) => {
				if (!r.exc) {
					frappe.show_alert({
						message: __(
							"Report generation in progress.<br> You will receive an email with a link to download the zip file in a few minutes."
						),
						indicator: "orange",
					});
				}
			});
	} else {
		open_url_post(frappe.request.url, {
			cmd: "erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables.export_report",
			filters: query_report.get_values(),
			confirmed: confirmed ? 1 : 0,
		});
	}
};
