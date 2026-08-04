// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("MyUnisoft Connection", {
	refresh(frm) {
		if (frm.is_new()) return;

		frm.add_custom_button(__("Test connection"), () => test_connection(frm), __("Connection"));
		frm.add_custom_button(__("Fetch society"), () => fetch_society(frm), __("Connection"));

		frm.add_custom_button(__("Sync journals"), () => sync_journals(frm), __("Setup"));
		frm.add_custom_button(__("Create exercices"), () => create_exercices(frm), __("Setup"));
		frm.add_custom_button(
			__("Reconcile chart of accounts"),
			() =>
				frappe.set_route("query-report", "MyUnisoft Chart of Accounts Reconciliation", {
					company: frm.doc.company,
				}),
			__("Setup")
		);

		frm.add_custom_button(__("Preview export"), () => preview_export(frm), __("Export"));
		frm.add_custom_button(__("Push now"), () => push_now(frm), __("Export"));
		frm.add_custom_button(__("Retry failed"), () => retry_failed(frm), __("Export"));
		frm.add_custom_button(
			__("Tracked entries"),
			() => frappe.set_route("List", "MyUnisoft Entry Sync", { company: frm.doc.company }),
			__("Export")
		);

		frm.trigger("show_health_indicator");
	},

	show_health_indicator(frm) {
		const status = frm.doc.last_health_status;
		if (!status || status === "unknown") return;

		frm.dashboard.set_headline_safe(
			`<span class="indicator ${status === "ok" ? "green" : "red"}">${frappe.utils.escape_html(
				frm.doc.last_health_message || status
			)}</span>`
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
			const { added, skipped } = r.message;
			let message = `${__("Mapped")}: ${added.length}`;

			// Unmapped journals are the normal case, not a failure: MyUnisoft journal codes
			// are free-form and the standard purchase/sales journals often ship blocked.
			if (skipped.length) {
				const lines = skipped.map((s) => {
					const reason =
						s.reason === "blocked"
							? __("the matching MyUnisoft journal is blocked")
							: __("no unambiguous match");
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
				indicator: skipped.length ? "orange" : "green",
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
					if (r.message) show_preview(r.message);
				},
			});
		},
	});
	dialog.show();
}

function show_preview(preview) {
	const counters = [
		[__("Ready to push"), preview.ready, "green"],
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

	frappe.msgprint({
		title: __("Preview export"),
		indicator: preview.blocked ? "red" : "green",
		message:
			`<ul>${counters}</ul>` +
			(problems ? `<hr><b>${__("Problems")}</b><ul>${problems}</ul>` : "") +
			`<hr><small>${__("Accounts referenced")}: ${
				(preview.referenced_account_numbers || []).length
			}</small>`,
	});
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
