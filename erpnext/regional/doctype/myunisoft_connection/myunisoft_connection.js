// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("MyUnisoft Connection", {
	refresh(frm) {
		if (frm.is_new()) return;

		// Everyday work happens on the integrations page. These stay for one release.
		frm.add_custom_button(__("Open integrations page"), () =>
			frappe.set_route("accounting-integrations", "myunisoft", { company: frm.doc.company })
		);

		frm.add_custom_button(__("Test connection"), () => test_connection(frm), __("Advanced"));
		frm.add_custom_button(__("Fetch society"), () => fetch_society(frm), __("Advanced"));

		frm.add_custom_button(__("Sync journals"), () => sync_journals(frm), __("Advanced"));
		frm.add_custom_button(__("Create exercices"), () => create_exercices(frm), __("Advanced"));
		frm.add_custom_button(
			__("Reconcile chart of accounts"),
			() =>
				frappe.set_route("query-report", "MyUnisoft Chart of Accounts Reconciliation", {
					company: frm.doc.company,
				}),
			__("Advanced")
		);

		frm.add_custom_button(__("Preview export"), () => preview_export(frm), __("Advanced"));
		frm.add_custom_button(__("Push now"), () => push_now(frm), __("Advanced"));
		frm.add_custom_button(__("Retry failed"), () => retry_failed(frm), __("Advanced"));
		frm.add_custom_button(
			__("Tracked entries"),
			() => frappe.set_route("List", "MyUnisoft Entry Sync", { company: frm.doc.company }),
			__("Advanced")
		);

		if (frm.doc.push_opening_entries !== "Never") {
			frm.add_custom_button(__("Opening entry"), () => opening_entry(frm), __("Advanced"));
		}
		if (frm.doc.push_attachments) {
			frm.add_custom_button(
				__("Push attachments"),
				() =>
					frappe.call({
						method: "erpnext.regional.france.integrations.myunisoft.attachments.enqueue_attachments",
						args: { company: frm.doc.company },
						freeze: true,
						callback: (r) =>
							frappe.msgprint({ title: __("Queued"), indicator: "blue", message: r.message }),
					}),
				__("Advanced")
			);
		}

		frm.add_custom_button(__("Preview import"), () => preview_import(frm), __("Advanced"));
		frm.add_custom_button(__("Stage import"), () => stage_import(frm), __("Advanced"));
		frm.add_custom_button(
			__("Import queue"),
			() => frappe.set_route("List", "MyUnisoft Import Log", { company: frm.doc.company }),
			__("Advanced")
		);

		frm.add_custom_button(
			__("Reconcile balances"),
			() => frappe.set_route("query-report", "MyUnisoft Reconciliation", { company: frm.doc.company }),
			__("Advanced")
		);

		frm.trigger("show_health_indicator");
	},

	show_health_indicator(frm) {
		const health = frm.doc.__onload?.health;
		if (!health) return;

		frm.dashboard.set_headline_safe(
			`<span class="indicator ${
				health.status === "Success" ? "green" : "red"
			}">${frappe.utils.escape_html(health.summary || health.status)}</span>`
		);
	},
});

function test_connection(frm) {
	frappe.call({
		method: "erpnext.regional.france.integrations.myunisoft.connection.test_connection",
		args: { company: frm.doc.company },
		freeze: true,
		freeze_message: __("Contacting MyUnisoft…"),
		callback(r) {
			if (!r.message) return;
			const ok = r.message.status === "ok";
			frappe.msgprint({
				title: ok ? __("Connection successful") : __("Connection failed"),
				indicator: ok ? "green" : "red",
				message: frappe.utils.escape_html(r.message.message || ""),
			});
			frm.reload_doc();
		},
	});
}

function fetch_society(frm) {
	frappe.call({
		method: "erpnext.regional.france.integrations.myunisoft.connection.fetch_society",
		args: { company: frm.doc.company },
		freeze: true,
		freeze_message: __("Fetching the MyUnisoft folder…"),
		callback(r) {
			if (!r.message) return;
			const society = r.message;
			const rows = [
				[__("Name"), society.name],
				[__("SIRET"), society.siret],
				[__("Society ID"), society.society_id],
				[__("Establishment ID"), society.etablissement_id],
			];
			// Only worth mentioning secondary establishments when there are any: a
			// single-establishment folder simply books against the main one.
			if (society.secondary_establishments && society.secondary_establishments.length) {
				rows.push([
					__("Secondary establishments"),
					society.secondary_establishments.map((e) => `${e.id} — ${e.name}`).join("<br>"),
				]);
			}
			frappe.msgprint({
				title: __("MyUnisoft folder"),
				indicator: "blue",
				message: rows
					.map(
						([label, value]) =>
							`<b>${label}</b>: ${frappe.utils.escape_html(String(value ?? "—"))}`
					)
					.join("<br>"),
			});
			frm.reload_doc();
		},
	});
}

function sync_journals(frm) {
	frappe.call({
		method: "erpnext.regional.france.integrations.myunisoft.mapping.sync_journals",
		args: { company: frm.doc.company },
		freeze: true,
		freeze_message: __("Reading the MyUnisoft journals…"),
		callback(r) {
			if (!r.message) return;
			const { added, skipped, blocked = [] } = r.message;
			let message = `${__("Mapped")}: ${added.length}`;

			// A default folder ships its standard sales and OD journals blocked for manual
			// entry; the API still accepts postings there, so they are mapped and flagged.
			if (blocked.length) {
				message += `<br><br>${__(
					"Mapped onto a MyUnisoft journal blocked for manual entry. The API accepts entries there, but check with the accountant:"
				)} ${blocked.map((name) => frappe.utils.escape_html(name)).join(", ")}`;
			}

			// Unmapped journals are the normal case, not a failure: MyUnisoft journal codes
			// are free-form, so an ambiguous match is left to the operator.
			if (skipped.length) {
				const lines = skipped.map((s) => {
					const reason = __("no unambiguous match");
					const options = (s.candidates || [])
						.map(
							(c) => `${c.code} (${c.diary_type_code})${c.blocked ? " — " + __("blocked") : ""}`
						)
						.join(", ");
					return `<li><b>${frappe.utils.escape_html(s.accounting_journal)}</b>: ${reason}${
						options
							? `<br><small>${__("Candidates")}: ${frappe.utils.escape_html(options)}</small>`
							: ""
					}</li>`;
				});
				message += `<br><br>${__("Map these by hand:")}<ul>${lines.join("")}</ul>`;
			}

			frappe.msgprint({
				title: __("Journals"),
				indicator: skipped.length || blocked.length ? "orange" : "green",
				message,
			});
			frm.reload_doc();
		},
	});
}

function preview_export(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Preview export"),
		fields: [
			{
				fieldname: "from_date",
				label: __("From date"),
				fieldtype: "Date",
				reqd: 1,
				default: frappe.datetime.month_start(),
			},
			{
				fieldname: "to_date",
				label: __("To date"),
				fieldtype: "Date",
				reqd: 1,
				default: frappe.datetime.month_end(),
			},
		],
		primary_action_label: __("Preview"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.exporter.preview_export",
				args: { company: frm.doc.company, ...values },
				freeze: true,
				freeze_message: __("Building the export…"),
				callback(r) {
					if (r.message) show_preview(__("Preview export"), r.message);
				},
			});
		},
	});
	dialog.show();
}

function show_preview(title, preview) {
	const counters = [
		[__("Ready"), preview.ready, "green"],
		[__("Blocked"), preview.blocked, "red"],
		[__("Skipped"), preview.skipped, "orange"],
		[__("Total entries"), preview.total, "blue"],
	]
		.map(
			([label, value, colour]) =>
				`<li><span class="indicator ${colour}">${label}: <b>${value}</b></span></li>`
		)
		.join("");

	// Problems are grouped by cause rather than listed per entry: a misconfiguration
	// usually hits hundreds of entries with the same message.
	const problems = (preview.problems || [])
		.map(
			(p) =>
				`<li><b>${frappe.utils.escape_html(p.code)}</b> (${p.severity}) — ${p.count}<br>` +
				`<small>${p.examples.map(frappe.utils.escape_html).join("<br>")}</small></li>`
		)
		.join("");

	const referenced =
		preview.referenced_account_numbers !== undefined
			? `<hr><small>${__("Accounts referenced")}: ${preview.referenced_account_numbers.length}</small>`
			: "";

	frappe.msgprint({
		title,
		indicator: preview.blocked ? "red" : "green",
		message:
			`<ul>${counters}</ul>` +
			(problems ? `<hr><b>${__("Problems")}</b><ul>${problems}</ul>` : "") +
			referenced,
	});
}

function preview_import(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Preview import"),
		fields: [
			{
				fieldname: "from_date",
				label: __("From date"),
				fieldtype: "Date",
				reqd: 1,
				default: frappe.datetime.month_start(),
			},
			{
				fieldname: "to_date",
				label: __("To date"),
				fieldtype: "Date",
				reqd: 1,
				default: frappe.datetime.month_end(),
			},
		],
		primary_action_label: __("Preview"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.importer.preview_import",
				args: { company: frm.doc.company, ...values },
				freeze: true,
				freeze_message: __("Reading MyUnisoft entries…"),
				callback(r) {
					if (r.message) show_preview(__("Preview import"), r.message);
				},
			});
		},
	});
	dialog.show();
}

function stage_import(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Stage import"),
		fields: [
			{
				fieldname: "from_date",
				label: __("From date"),
				fieldtype: "Date",
				reqd: 1,
				default: frappe.datetime.month_start(),
			},
			{
				fieldname: "to_date",
				label: __("To date"),
				fieldtype: "Date",
				reqd: 1,
				default: frappe.datetime.month_end(),
			},
			{
				fieldtype: "HTML",
				options: `<p class="text-muted small">${__(
					"Only logs candidates for review under MyUnisoft Import Log. Nothing is created in Dokos until each one is accepted."
				)}</p>`,
			},
		],
		primary_action_label: __("Stage"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.importer.enqueue_stage_import",
				args: { company: frm.doc.company, ...values },
				freeze: true,
				callback(r) {
					frappe.msgprint({ title: __("Queued"), indicator: "blue", message: r.message });
				},
			});
		},
	});
	dialog.show();
}

function push_now(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Push to MyUnisoft"),
		fields: [
			{
				fieldname: "from_date",
				label: __("From date"),
				fieldtype: "Date",
				reqd: 1,
				default: frappe.datetime.month_start(),
			},
			{
				fieldname: "to_date",
				label: __("To date"),
				fieldtype: "Date",
				reqd: 1,
				default: frappe.datetime.month_end(),
			},
			{
				fieldtype: "HTML",
				options: `<p class="text-muted small">${__(
					"Entries already sent are skipped, so a push can be repeated safely."
				)}</p>`,
			},
		],
		primary_action_label: __("Push"),
		primary_action(values) {
			dialog.hide();
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.sync.enqueue_push",
				args: { company: frm.doc.company, ...values },
				freeze: true,
				callback(r) {
					frappe.msgprint({ title: __("Queued"), indicator: "blue", message: r.message });
				},
			});
		},
	});
	dialog.show();
}

function opening_entry(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Opening entry (à-nouveaux)"),
		fields: [
			{
				fieldname: "fiscal_year",
				label: __("Fiscal Year"),
				fieldtype: "Link",
				options: "Fiscal Year",
				reqd: 1,
				default: frappe.defaults.get_user_default("fiscal_year"),
			},
			{
				fieldtype: "HTML",
				options: `<p class="text-muted small">${__(
					"MyUnisoft opening entries cannot be modified or deleted once created. Preview first."
				)}</p>`,
			},
			{ fieldname: "preview", fieldtype: "HTML" },
		],
		primary_action_label: __("Preview"),
		primary_action(values) {
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.opening.preview_opening_entry",
				args: { company: frm.doc.company, fiscal_year: values.fiscal_year },
				freeze: true,
				callback(r) {
					if (!r.message) return;
					dialog.fields_dict.preview.$wrapper.html(render_opening_preview(r.message));
					// Pushing is only offered once the operator has seen what would be sent.
					dialog.set_primary_action(__("Push"), () => {
						dialog.hide();
						confirm_push_opening(frm, values.fiscal_year);
					});
					if (!r.message.can_push) dialog.disable_primary_action();
				},
			});
		},
	});
	dialog.show();
}

function render_opening_preview(preview) {
	const sources = {
		closing_voucher: __("Period Closing Voucher {0}", [preview.voucher]),
		ledger: __("Ledger balances (provisional)"),
		awaiting_closing_voucher: __("Waiting for a Period Closing Voucher"),
		disabled: __("Disabled on this connection"),
	};
	const problems = (preview.problems || [])
		.map((p) => `<li>${p.severity === "error" ? "⛔" : "⚠️"} ${frappe.utils.escape_html(p.message)}</li>`)
		.join("");

	return (
		`<ul><li>${__("Source")}: <b>${sources[preview.source] || preview.source}</b></li>` +
		`<li>${__("Lines")}: <b>${preview.line_count}</b></li>` +
		`<li>${__("Total debit")}: <b>${format_currency(preview.total_debit)}</b></li></ul>` +
		(problems ? `<ul>${problems}</ul>` : "")
	);
}

function confirm_push_opening(frm, fiscal_year) {
	frappe.confirm(
		__(
			"Push the opening entry for {0}? This cannot be undone through the API — a mistake has to be corrected in MyUnisoft.",
			[fiscal_year]
		),
		() => {
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.opening.push_opening_entry",
				args: { company: frm.doc.company, fiscal_year },
				freeze: true,
				freeze_message: __("Pushing the opening entry…"),
				callback(r) {
					const res = r.message || {};
					let message;
					if (res.pushed) {
						message = __("Created entry {0} with {1} lines.", [
							res.myunisoft_entry_id,
							res.line_count,
						]);
					} else if (res.already_present) {
						message = __("Already present in MyUnisoft as entry {0}.", [res.myunisoft_entry_id]);
					} else {
						message = frappe.utils.escape_html(
							res.error || JSON.stringify(res.reason || res, null, 2)
						);
					}
					frappe.msgprint({
						title: __("Opening entry"),
						indicator: res.pushed || res.already_present ? "green" : "red",
						message,
					});
				},
			});
		}
	);
}

function retry_failed(frm) {
	frappe.call({
		method: "erpnext.regional.france.integrations.myunisoft.sync.enqueue_retry",
		args: { company: frm.doc.company },
		freeze: true,
		callback(r) {
			frappe.msgprint({ title: __("Retry"), indicator: "blue", message: r.message });
		},
	});
}

function create_exercices(frm) {
	frappe.confirm(
		__("Create a MyUnisoft exercice for each fiscal year that has postings but no exercice?"),
		() => {
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.mapping.create_missing_exercices",
				args: { company: frm.doc.company },
				freeze: true,
				freeze_message: __("Creating exercices…"),
				callback(r) {
					if (!r.message) return;
					const { created, failed } = r.message;
					frappe.msgprint({
						title: __("Exercices"),
						indicator: failed.length ? "orange" : "green",
						message:
							`${__("Created")}: ${created.length ? created.join(", ") : __("none")}` +
							(failed.length
								? `<br>${__("Failed")}: <pre>${frappe.utils.escape_html(
										JSON.stringify(failed, null, 2)
								  )}</pre>`
								: ""),
					});
				},
			});
		}
	);
}
