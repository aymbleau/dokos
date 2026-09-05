// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: payroll declared outside Dokos, read by the cash flow forecast.
frappe.ui.form.on("Payroll Summary", {
	setup(frm) {
		frm.set_query("journal_entry", () => ({
			filters: { company: frm.doc.company, docstatus: 1 },
		}));
		frm.set_query("liability_account", "lines", () => ({
			filters: { company: frm.doc.company, is_group: 0, root_type: "Liability" },
		}));
	},

	refresh(frm) {
		if (frm.doc.docstatus !== 0) {
			return;
		}
		frm.add_custom_button(__("Fetch from payroll journal entry"), () =>
			frm.events.fetch_from_journal_entry(frm)
		);
	},

	fetch_from_journal_entry(frm) {
		const fetch = (journal_entry) => {
			if (!journal_entry) {
				return;
			}
			frappe.call({
				method: "erpnext.accounts.doctype.payroll_summary.payroll_summary.get_lines_from_journal_entry",
				args: { journal_entry },
				freeze: true,
				freeze_message: __("Reading the payroll journal entry..."),
				callback: ({ message }) => {
					if (!message || !message.length) {
						frappe.msgprint(__("No payroll liability found on {0}", [journal_entry.bold()]));
						return;
					}
					frm.clear_table("lines");
					message.forEach((line) => frm.add_child("lines", line));
					frm.set_value("journal_entry", journal_entry);
					frm.refresh_field("lines");
				},
			});
		};

		if (frm.doc.journal_entry) {
			fetch(frm.doc.journal_entry);
			return;
		}

		frappe.prompt(
			{
				fieldname: "journal_entry",
				label: __("Payroll Journal Entry"),
				fieldtype: "Link",
				options: "Journal Entry",
				reqd: 1,
				get_query: () => ({ filters: { company: frm.doc.company, docstatus: 1 } }),
			},
			({ journal_entry }) => fetch(journal_entry),
			__("Fetch from payroll journal entry"),
			__("Fetch")
		);
	},
});
