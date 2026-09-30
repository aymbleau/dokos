// Copyright (c) 2019, DOKOS SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("Sepa Direct Debit", {
	onload: function (frm) {
		if (frm.is_new()) {
			frm.set_value("from_date", frappe.datetime.month_start());
			frm.set_value("to_date", frappe.datetime.month_end());
			frm.set_value("total_amount", 0);
		}
	},
	refresh: function (frm) {
		// @dokos: with a transit account on the Settings, a direct debit collects Sales Invoices
		frm.trigger("set_collection_mode");
		frm.trigger("show_collection_status");
	},
	settings(frm) {
		frm.trigger("set_collection_mode");
	},
	set_collection_mode(frm) {
		const is_direct_debit = (frm.doc.schema || "").startsWith("pain.008") && !frm.doc.payment_order;
		const has_invoices = (frm.doc.payment_entries || []).some(
			(row) => row.payment_document === "Sales Invoice"
		);
		const toggle = (is_collection) => {
			frm.__is_collection = is_collection;
			frm.toggle_display(["get_payment_entries", "include_generated_entries"], !is_collection);
			if (frm.doc.docstatus != 0) return;
			if (is_collection) {
				frm.add_custom_button(__("Get invoices to collect"), () =>
					frm.trigger("get_invoices_to_collect")
				);
			} else if (frm.doc.mode_of_payment) {
				frm.trigger("add_payment_btn");
			}
		};
		if (!is_direct_debit || !frm.doc.settings) {
			toggle(false);
		} else if (has_invoices || frm.doc.transit_account) {
			toggle(true);
		} else {
			frappe.db
				.get_value("Sepa Direct Debit Settings", frm.doc.settings, "transit_account")
				.then((r) => toggle(!!r.message?.transit_account));
		}
	},
	get_invoices_to_collect(frm) {
		if (!frm.doc.company) {
			frappe.msgprint(__("Please select a company"));
			return;
		}
		const dialog = new frappe.ui.Dialog({
			title: __("Get invoices to collect"),
			fields: [
				{
					fieldtype: "HTML",
					options: `<p class="text-muted">${__(
						"Submitted Sales Invoices of the company with an outstanding amount, due between the two dates, whose customer has exactly one active SEPA mandate. Invoices already in another direct debit are left out."
					)}</p>`,
				},
				{
					fieldname: "from_date",
					fieldtype: "Date",
					label: __("Due From"),
					default: frm.doc.from_date,
				},
				{ fieldtype: "Column Break" },
				{
					fieldname: "to_date",
					fieldtype: "Date",
					label: __("Due To"),
					default: frm.doc.to_date,
					reqd: 1,
				},
			],
			primary_action_label: __("Get invoices"),
			primary_action(values) {
				dialog.hide();
				frappe
					.xcall(
						"erpnext.accounts.doctype.sepa_direct_debit.services.collection.get_invoices_to_collect",
						{
							company: frm.doc.company,
							from_date: values.from_date,
							to_date: values.to_date,
							currency: frm.doc.currency,
							sepa_direct_debit: frm.is_new() ? null : frm.doc.name,
						}
					)
					.then((rows) => {
						frm.set_value("from_date", values.from_date);
						frm.set_value("to_date", values.to_date);
						frm.clear_table("payment_entries");
						(rows || []).forEach((row) => frm.add_child("payment_entries", row));
						frm.set_value(
							"total_amount",
							(rows || []).reduce((total, row) => total + flt(row.amount), 0)
						);
						frm.refresh_field("payment_entries");
						if (!(rows || []).length) {
							frappe.show_alert({ message: __("No invoice to collect"), indicator: "orange" });
						}
					});
			},
		});
		dialog.show();
	},
	show_collection_status(frm) {
		if (frm.doc.docstatus != 1 || !frm.doc.transit_account) return;
		const rows = frm.doc.payment_entries || [];
		const count = (status) => rows.filter((row) => row.execution_status === status).length;
		const status = frm.doc.clearing_journal_entry
			? __("Credited by the bank ({0})", [frm.doc.clearing_journal_entry])
			: __("Released: waiting for the bank credit");
		frm.dashboard.set_headline(
			`${status} &middot; ${__("{0} released, {1} executed, {2} returned", [
				count("Released"),
				count("Executed"),
				count("Returned"),
			])}`
		);
	},
	company: function (frm) {
		if (frm.doc.company) {
			frm.set_value("currency", erpnext.get_currency(frm.doc.company));
			frappe.db.get_value("Sepa Direct Debit Settings", { company: frm.doc.company }, "name", (r) => {
				if (r) {
					frm.set_value("settings", r.name);
				} else {
					frappe.msgprint(
						__(
							"Please create <a href='/app/List/Sepa Direct Debit Settings/List'>Sepa Direct Debit Settings</a> for company {0}",
							[frm.doc.company]
						)
					);
				}
			});
		}
	},
	get_payment_entries: function (frm) {
		return frappe.call({
			method: "get_payment_entries",
			doc: frm.doc,
			callback: function (r, rt) {
				frm.refresh_field("payment_entries");
				frm.refresh_fields();

				$(frm.fields_dict.payment_entries.wrapper)
					.find("[data-fieldname=amount]")
					.each(function (i, v) {
						if (i != 0) {
							$(v).addClass("text-right");
						}
					});
			},
		});
	},
	generate_xml_file: function (frm) {
		// @dokos: any credit transfer schema (pain.001.*) needs no direct debit type
		if (
			(frm.doc.schema || "").startsWith("pain.001") ||
			frm.doc.direct_debit_type ||
			frm.__is_collection
		) {
			frm.save();
			return frappe.call({
				method: "generate_xml_file",
				doc: frm.doc,
				callback: function (r, rt) {
					if (r) {
						frm.reload_doc();
						frappe.show_alert({
							message: __("Your XML has been generated and added to the toolbar"),
							indicator: "green",
						});
					}
				},
			});
		} else {
			frappe.msgprint(__("Please select a direct debit type"));
		}
	},
	mode_of_payment(frm) {
		if (frm.doc.docstatus == 0 && frm.doc.mode_of_payment && !frm.__is_collection) {
			frm.trigger("add_payment_btn");
		}
	},
	add_payment_btn(frm) {
		// @dokos: payment entries are only generated here for direct debits (pain.008); a credit
		// transfer's are created from its Payment Order
		if (frm.doc.payment_order || !(frm.doc.schema || "").startsWith("pain.008")) {
			return;
		}

		frm.add_custom_button(__("Generate SEPA Payments"), function () {
			frappe.confirm(
				__(
					"Automatically generate payment entries for all unpaid sales invoice with a due date between {0} and {1} for customers with a valid Sepa mandate ?",
					[
						frappe.datetime.obj_to_user(frm.doc.from_date),
						frappe.datetime.obj_to_user(frm.doc.to_date),
					]
				),
				() => {
					frappe
						.call({
							method: "create_sepa_payment_entries",
							doc: frm.doc,
						})
						.then((r) => {
							if (r.message == "Success") {
								frappe.show_alert({
									message: __("All missing SEPA payment entries have been generated"),
									indicator: "green",
								});
							} else {
								frappe.show_alert({
									message: __(
										"An error prevented the creation of all SEPA payment entries"
									),
									indicator: "red",
								});
							}
						});
				}
			);
		});
	},
});
