// Copyright (c) 2016, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt
frappe.provide("erpnext.accounts.dimensions");

cur_frm.cscript.tax_table = "Advance Taxes and Charges";

erpnext.accounts.taxes.setup_tax_validations("Payment Entry");
erpnext.accounts.taxes.setup_tax_filters("Advance Taxes and Charges");

frappe.ui.form.on("Payment Entry", {
	onload: function (frm) {
		frm.ignore_doctypes_on_cancel_all = [
			"Sales Invoice",
			"Purchase Invoice",
			"Journal Entry",
			"Repost Payment Ledger",
			"Repost Accounting Ledger",
			"Unreconcile Payment",
			"Unreconcile Payment Entries",
			"Archived Document",
			"Bank Transaction",
		];

		if (frm.doc.__islocal) {
			if (!frm.doc.paid_from) frm.set_value("paid_from_account_currency", null);
			if (!frm.doc.paid_to) frm.set_value("paid_to_account_currency", null);
		}

		erpnext.accounts.dimensions.setup_dimension_filters(frm, frm.doctype);

		// project excluded in setup_dimension_filters
		frm.set_query("project", function (doc) {
			let filters = {
				company: doc.company,
			};
			if (doc.party_type == "Customer") filters.customer = doc.party;
			return {
				query: "erpnext.controllers.queries.get_project_name",
				filters,
			};
		});

		if (frm.is_new()) {
			set_default_party_type(frm);
			frm.clear_table("tax_withholding_entries");
		}
	},

	setup: function (frm) {
		frm.set_query("paid_from", function (doc) {
			frm.events.validate_company(frm);

			var account_types = ["Pay", "Internal Transfer"].includes(frm.doc.payment_type)
				? ["Bank", "Cash"]
				: [frappe.boot.party_account_types[frm.doc.party_type]];
			let filters = {
				account_type: ["in", account_types],
				is_group: 0,
				company: doc.company,
			};

			if (frm.doc.party_type == "Shareholder") {
				account_types.push("Equity");
			}
			if (doc.payment_type == "Internal Transfer" && doc.paid_to) {
				filters.name = ["!=", doc.paid_to];
			}

			return {
				filters,
			};
		});
		frm.set_query("party_type", function () {
			frm.events.validate_company(frm);

			return {
				filters: {
					name: ["in", Object.keys(frappe.boot.party_account_types)],
				},
			};
		});
		frm.set_query("party_bank_account", function () {
			return {
				filters: {
					is_company_account: 0,
					party_type: frm.doc.party_type,
					party: frm.doc.party,
				},
			};
		});
		frm.set_query("bank_account", function () {
			return {
				filters: {
					is_company_account: 1,
					company: frm.doc.company,
					disabled: 0, // @dokos
				},
			};
		});
		frm.set_query("contact_person", function () {
			if (frm.doc.party) {
				return {
					query: "frappe.contacts.doctype.contact.contact.contact_query",
					filters: {
						link_doctype: frm.doc.party_type,
						link_name: frm.doc.party,
					},
				};
			}
		});
		frm.set_query("paid_to", function (doc) {
			frm.events.validate_company(frm);

			var account_types = ["Receive", "Internal Transfer"].includes(frm.doc.payment_type)
				? ["Bank", "Cash"]
				: [frappe.boot.party_account_types[frm.doc.party_type]];
			let filters = {
				account_type: ["in", account_types],
				is_group: 0,
				company: doc.company,
			};
			if (frm.doc.party_type == "Shareholder") {
				account_types.push("Equity");
			}
			if (doc.payment_type == "Internal Transfer" && doc.paid_from) {
				filters.name = ["!=", doc.paid_from];
			}
			return {
				filters,
			};
		});

		frm.set_query("account", "deductions", function () {
			return {
				filters: {
					is_group: 0,
					company: frm.doc.company,
				},
			};
		});

		frm.set_query("advance_tax_account", function () {
			return {
				filters: {
					company: frm.doc.company,
					root_type: ["in", ["Asset", "Liability"]],
					is_group: 0,
				},
			};
		});

		frm.set_query("reference_doctype", "references", function () {
			let doctypes = ["Journal Entry"];
			if (frm.doc.party_type == "Customer") {
				doctypes = ["Sales Order", "Sales Invoice", "Journal Entry", "Dunning"];
			} else if (frm.doc.party_type == "Supplier") {
				doctypes = ["Purchase Order", "Purchase Invoice", "Journal Entry"];
			}

			return {
				filters: { name: ["in", doctypes] },
			};
		});

		frm.set_query("payment_term", "references", function (frm, cdt, cdn) {
			const child = locals[cdt][cdn];
			if (
				["Purchase Invoice", "Sales Invoice"].includes(child.reference_doctype) &&
				child.reference_name
			) {
				return {
					query: "erpnext.controllers.queries.get_payment_terms_for_references",
					filters: {
						reference: child.reference_name,
					},
				};
			}
		});

		frm.set_query("reference_name", "references", function (doc, cdt, cdn) {
			const child = locals[cdt][cdn];
			const filters = { docstatus: 1, company: doc.company };
			const party_type_doctypes = [
				"Sales Invoice",
				"Sales Order",
				"Purchase Invoice",
				"Purchase Order",
				"Dunning",
			];

			if (party_type_doctypes.includes(child.reference_doctype)) {
				filters[doc.party_type.toLowerCase()] = doc.party;
			}

			return {
				filters: filters,
			};
		});

		frm.set_query("payment_request", "references", function (doc, cdt, cdn) {
			const row = frappe.get_doc(cdt, cdn);
			return {
				query: "erpnext.accounts.doctype.payment_request.payment_request.get_open_payment_requests_query",
				filters: {
					reference_doctype: row.reference_doctype,
					reference_name: row.reference_name,
					company: doc.company,
					status: ["!=", "Paid"],
					outstanding_amount: [">", 0], // for compatibility with old data
					docstatus: 1,
				},
			};
		});

		frm.set_query("sales_taxes_and_charges_template", function () {
			return {
				filters: {
					company: frm.doc.company,
					disabled: false,
				},
			};
		});

		frm.set_query("purchase_taxes_and_charges_template", function () {
			return {
				filters: {
					company: frm.doc.company,
					disabled: false,
				},
			};
		});

		frm.add_fetch(
			"payment_request",
			"outstanding_amount",
			"payment_request_outstanding",
			"Payment Entry Reference"
		);
	},

	refresh: function (frm) {
		erpnext.hide_company(frm);
		frm.events.hide_unhide_fields(frm);
		frm.events.set_dynamic_labels(frm);
		frm.events.show_general_ledger(frm);
		erpnext.accounts.ledger_preview.show_accounting_ledger_preview(frm);
		if (
			frm.doc.references &&
			frm.doc.references.find((elem) => {
				return elem.exchange_gain_loss != 0;
			})
		) {
			frm.add_custom_button(
				__("View Exchange Gain/Loss Journals"),
				function () {
					frappe.set_route("List", "Journal Entry", {
						voucher_type: "Exchange Gain Or Loss",
						reference_name: frm.doc.name,
					});
				},
				__("Actions")
			);
		}
		erpnext.accounts.unreconcile_payment.add_unreconcile_btn(frm);

		// @dokos
		if (frm.doc.docstatus === 1) {
			if (frm.doc.unreconciled_amount > 0) {
				frm.add_custom_button(
					__("Set as reconciled"),
					() => {
						frappe
							.xcall(
								"erpnext.accounts.doctype.payment_entry.payment_entry.set_payment_entry_as_reconciled",
								{ payment_entry: frm.doc.name }
							)
							.then(() => {
								frm.reload_doc();
								frappe.show_alert({
									message: __("Entry set as reconciled"),
									indicator: "green",
								});
							});
					},
					__("Actions"),
					true
				);
			}
		}

		erpnext.set_accounting_journal(frm);
		frm.events.add_payment_reconciliation_button(frm);
		// @dokos

		frappe.flags.allocate_payment_amount = true;
	},

	validate: async function (frm) {
		await frm.events.set_exchange_gain_loss_deduction(frm);
	},

	// @dokos: open the Payment Reconciliation tool for a payment that is not fully allocated
	add_payment_reconciliation_button: function (frm) {
		if (frm.doc.docstatus !== 1 || !frm.doc.party || !(flt(frm.doc.unallocated_amount) > 0)) return;

		frm.add_custom_button(
			__("Payment Reconciliation"),
			() => {
				frappe.route_options = {
					company: frm.doc.company,
					party_type: frm.doc.party_type,
					party: frm.doc.party,
				};
				frappe.set_route("Form", "Payment Reconciliation");
			},
			__("Actions")
		);
	},

	validate_company: (frm) => {
		if (!frm.doc.company) {
			frappe.throw({ message: __("Please select a Company first."), title: __("Mandatory") });
		}
	},

	company: function (frm) {
		frm.trigger("party");
		frm.events.hide_unhide_fields(frm);
		frm.events.set_dynamic_labels(frm);
		erpnext.accounts.dimensions.update_dimension(frm, frm.doctype);
		erpnext.utils.set_letter_head(frm);
	},

	contact_person: function (frm) {
		frm.set_value("contact_email", "");
		erpnext.utils.get_contact_details(frm);
	},

	hide_unhide_fields: function (frm) {
		var company_currency = frm.doc.company
			? frappe.get_doc(":Company", frm.doc.company)?.default_currency
			: "";

		frm.toggle_display(
			"source_exchange_rate",
			frm.doc.paid_amount && frm.doc.paid_from_account_currency != company_currency
		);

		frm.toggle_display(
			"target_exchange_rate",
			frm.doc.received_amount &&
				frm.doc.paid_to_account_currency != company_currency &&
				frm.doc.paid_from_account_currency != frm.doc.paid_to_account_currency
		);

		frm.toggle_display("base_paid_amount", frm.doc.paid_from_account_currency != company_currency);

		if (frm.doc.payment_type == "Pay") {
			frm.toggle_display(
				"base_total_taxes_and_charges",
				frm.doc.total_taxes_and_charges && frm.doc.paid_to_account_currency != company_currency
			);
		} else {
			frm.toggle_display(
				"base_total_taxes_and_charges",
				frm.doc.total_taxes_and_charges && frm.doc.paid_from_account_currency != company_currency
			);
		}

		frm.toggle_display(
			"base_received_amount",
			frm.doc.paid_to_account_currency != company_currency &&
				frm.doc.paid_from_account_currency != frm.doc.paid_to_account_currency &&
				frm.doc.base_paid_amount != frm.doc.base_received_amount
		);

		frm.toggle_display(
			"received_amount",
			frm.doc.payment_type == "Internal Transfer" ||
				frm.doc.paid_from_account_currency != frm.doc.paid_to_account_currency
		);

		frm.toggle_display(
			["base_total_allocated_amount"],
			frm.doc.paid_amount &&
				frm.doc.received_amount &&
				frm.doc.base_total_allocated_amount &&
				((frm.doc.payment_type == "Receive" &&
					frm.doc.paid_from_account_currency != company_currency) ||
					(frm.doc.payment_type == "Pay" && frm.doc.paid_to_account_currency != company_currency))
		);

		var party_amount = frm.doc.payment_type == "Receive" ? frm.doc.paid_amount : frm.doc.received_amount;

		frm.toggle_display(
			"write_off_difference_amount",
			frm.doc.difference_amount && frm.doc.party && frm.doc.total_allocated_amount > party_amount
		);
	},

	set_dynamic_labels: function (frm) {
		var company_currency = frm.doc.company
			? frappe.get_doc(":Company", frm.doc.company)?.default_currency
			: "";

		frm.set_currency_labels(
			[
				"base_paid_amount",
				"base_received_amount",
				"base_total_allocated_amount",
				"difference_amount",
				"base_paid_amount_after_tax",
				"base_received_amount_after_tax",
				"base_total_taxes_and_charges",
			],
			company_currency
		);

		frm.set_currency_labels(["paid_amount"], frm.doc.paid_from_account_currency);
		frm.set_currency_labels(["received_amount"], frm.doc.paid_to_account_currency);

		var party_account_currency =
			frm.doc.payment_type == "Receive"
				? frm.doc.paid_from_account_currency
				: frm.doc.paid_to_account_currency;

		frm.set_currency_labels(
			["total_allocated_amount", "unallocated_amount", "total_taxes_and_charges"],
			party_account_currency
		);

		var currency_field =
			frm.doc.payment_type == "Receive" ? "paid_from_account_currency" : "paid_to_account_currency";
		frm.set_df_property("total_allocated_amount", "options", currency_field);
		frm.set_df_property("unallocated_amount", "options", currency_field);
		frm.set_df_property("total_taxes_and_charges", "options", currency_field);

		frm.set_currency_labels(
			["total_amount", "outstanding_amount", "allocated_amount"],
			party_account_currency,
			"references"
		);

		frm.set_df_property(
			"source_exchange_rate",
			"description",
			"1 " + frm.doc.paid_from_account_currency + " = [?] " + company_currency
		);

		frm.set_df_property(
			"target_exchange_rate",
			"description",
			"1 " + frm.doc.paid_to_account_currency + " = [?] " + company_currency
		);

		frm.refresh_fields();

		const party_currency =
			frm.doc.payment_type === "Receive" ? "paid_from_account_currency" : "paid_to_account_currency";

		var reference_grid = frm.fields_dict["references"].grid;
		["total_amount", "outstanding_amount", "allocated_amount"].forEach((fieldname) => {
			reference_grid.update_docfield_property(fieldname, "options", party_currency);
		});

		reference_grid.refresh();
	},

	show_general_ledger: function (frm) {
		if (frm.doc.docstatus > 0) {
			frm.add_custom_button(__("Ledger"), function () {
				frappe.route_options = {
					voucher_no: frm.doc.name,
					from_date: frm.doc.posting_date,
					to_date: moment(frm.doc.modified).format("YYYY-MM-DD"),
					company: frm.doc.company,
					categorize_by: "",
					show_cancelled_entries: frm.doc.docstatus === 2,
				};
				frappe.set_route("query-report", "General Ledger");
			});
		}
	},

	payment_type: function (frm) {
		set_default_party_type(frm);

		if (frm.doc.payment_type == "Internal Transfer") {
			$.each(
				[
					"party",
					"party_type",
					"paid_from",
					"paid_to",
					"references",
					"total_allocated_amount",
					"party_name",
				],
				function (i, field) {
					frm.set_value(field, null);
				}
			);
		} else {
			if (frm.doc.party) {
				frm.events.party(frm);
			}

			if (frm.doc.mode_of_payment) {
				frm.events.mode_of_payment(frm);
			}
		}
	},

	mode_of_payment: function (frm) {
		erpnext.accounts.pos.get_payment_mode_account(frm, frm.doc.mode_of_payment, function (account) {
			let payment_account_field = frm.doc.payment_type == "Receive" ? "paid_to" : "paid_from";
			frm.set_value(payment_account_field, account);
		});
	},

	party_type: function (frm) {
		let party_types = Object.keys(frappe.boot.party_account_types);
		if (frm.doc.party_type && !party_types.includes(frm.doc.party_type)) {
			frm.set_value("party_type", "");
			frappe.throw(__("Party can only be one of {0}", [party_types.join(", ")]));
		}

		frm.set_query("party", function () {
			if (frm.doc.party_type == "Employee") {
				return {
					query: "erpnext.controllers.queries.employee_query",
				};
			} else if (["Customer", "Supplier"].includes(frm.doc.party_type)) {
				return erpnext.queries.party(frm.doc);
			} else if (frm.doc.party_type == "Shareholder") {
				return {
					filters: {
						company: frm.doc.company,
					},
				};
			}
		});

		if (frm.doc.party) {
			$.each(
				[
					"party",
					"paid_from",
					"paid_to",
					"paid_from_account_currency",
					"paid_to_account_currency",
					"references",
					"total_allocated_amount",
				],
				function (i, field) {
					frm.set_value(field, null);
				}
			);
		}
	},

	party: function (frm) {
		if (frm.doc.contact_email || frm.doc.contact_person) {
			frm.set_value("contact_email", "");
			frm.set_value("contact_person", "");
		}

		if (frm.doc.payment_type && frm.doc.party_type && frm.doc.party && frm.doc.company) {
			if (!frm.doc.posting_date) {
				frappe.msgprint(__("Please select Posting Date before selecting Party"));
				frm.set_value("party", "");
				return;
			}

			erpnext.utils.get_employee_contact_details(frm);

			frm.set_party_account_based_on_party = true;

			let company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;

			return frappe.call({
				method: "erpnext.accounts.doctype.payment_entry.payment_entry.get_party_details",
				args: {
					company: frm.doc.company,
					party_type: frm.doc.party_type,
					party: frm.doc.party,
					date: frm.doc.posting_date,
					cost_center: frm.doc.cost_center,
					payment_type: frm.doc.payment_type, // @dokos
				},
				callback: function (r, rt) {
					if (r.message) {
						frappe.run_serially([
							() => {
								if (frm.doc.payment_type == "Receive") {
									frm.set_value("paid_from", r.message.party_account);
									frm.set_value(
										"paid_from_account_currency",
										r.message.party_account_currency
									);
								} else if (frm.doc.payment_type == "Pay") {
									frm.set_value("paid_to", r.message.party_account);
									frm.set_value(
										"paid_to_account_currency",
										r.message.party_account_currency
									);
								}
							},
							() => frm.set_value("party_name", r.message.party_name),
							() => frm.clear_table("references"),
							() => frm.clear_table("tax_withholding_entries"),
							() => frm.events.hide_unhide_fields(frm),
							() => frm.events.set_dynamic_labels(frm),
							() => {
								frm.set_party_account_based_on_party = false;
								if (r.message.party_bank_account) {
									frm.set_value("party_bank_account", r.message.party_bank_account);
								}

								// @dokos
								frm.default_mode_of_payment = r.message.mode_of_payment;
								if (r.message.mode_of_payment) {
									frm.set_value("mode_of_payment", r.message.mode_of_payment);
								}
								// @dokos

								if (r.message.bank_account) {
									// Auto-filled default bank account should not override Mode of Payment account
									frm.set_bank_account_based_on_party = true;
									return frm
										.set_value("bank_account", r.message.bank_account)
										.finally(() => {
											frm.set_bank_account_based_on_party = false;
										});
								}
							},
							() =>
								frm.events.set_current_exchange_rate(
									frm,
									"source_exchange_rate",
									frm.doc.paid_from_account_currency,
									company_currency
								),
							() =>
								frm.events.set_current_exchange_rate(
									frm,
									"target_exchange_rate",
									frm.doc.paid_to_account_currency,
									company_currency
								),
						]);
					}
				},
			});
		}
	},

	apply_tds: function (frm) {
		if (!frm.doc.apply_tds) {
			frm.set_value("tax_withholding_category", "");
		} else if (["Customer", "Supplier"].includes(frm.doc.party_type)) {
			frappe.db.get_value(frm.doc.party_type, frm.doc.party, "tax_withholding_category", (values) => {
				frm.set_value("tax_withholding_category", values.tax_withholding_category);
			});
		}
		frm.clear_table("tax_withholding_entries");
	},

	paid_from: function (frm) {
		if (frm.set_party_account_based_on_party) return;

		frm.events.set_company_bank_account(frm);

		frm.events.set_account_currency_and_balance(
			frm,
			frm.doc.paid_from,
			"paid_from_account_currency",
			function (frm) {
				if (frm.doc.payment_type == "Pay") {
					frm.events.paid_amount(frm);
				}
				frm.events.paid_from_account_currency(frm);
			}
		);

		if (frm.doc.paid_from) {
			erpnext.set_accounting_journal(frm);
		}
	},

	paid_to: function (frm) {
		if (frm.set_party_account_based_on_party) return;

		frm.events.set_company_bank_account(frm);

		frm.events.set_account_currency_and_balance(
			frm,
			frm.doc.paid_to,
			"paid_to_account_currency",
			function (frm) {
				if (frm.doc.payment_type == "Receive") {
					if (frm.doc.paid_from_account_currency == frm.doc.paid_to_account_currency) {
						if (frm.doc.source_exchange_rate) {
							frm.set_value("target_exchange_rate", frm.doc.source_exchange_rate);
						}
						frm.set_value("received_amount", frm.doc.paid_amount);
					} else {
						frm.events.received_amount(frm);
					}
				}
				frm.events.paid_to_account_currency(frm);
			}
		);

		if (frm.doc.paid_to) {
			erpnext.set_accounting_journal(frm);
		}
	},

	set_account_currency_and_balance: function (frm, account, currency_field, callback_function) {
		if (frm.doc.posting_date && account) {
			frappe.call({
				method: "erpnext.accounts.doctype.payment_entry.payment_entry.get_account_details",
				args: {
					account: account,
					date: frm.doc.posting_date,
					cost_center: frm.doc.cost_center,
				},
				callback: function (r, rt) {
					if (r.message) {
						frappe.run_serially([
							() => {
								// bank side amount is re-derived from the party side amount below
								// when the bank account currency changes
								if (r.message["account_currency"] == frm.doc[currency_field]) return;

								if (
									frm.doc.payment_type == "Pay" &&
									currency_field == "paid_from_account_currency" &&
									frm.doc.received_amount
								) {
									frm.doc.paid_amount = 0;
								} else if (
									frm.doc.payment_type == "Receive" &&
									currency_field == "paid_to_account_currency" &&
									frm.doc.paid_amount
								) {
									frm.doc.received_amount = 0;
								}
							},
							() => frm.set_value(currency_field, r.message["account_currency"]),
							() => {
								if (
									frm.doc.payment_type == "Receive" &&
									currency_field == "paid_to_account_currency"
								) {
									if (!frm.doc.received_amount && frm.doc.paid_amount)
										frm.events.paid_amount(frm);
								} else if (
									frm.doc.payment_type == "Pay" &&
									currency_field == "paid_from_account_currency"
								) {
									if (!frm.doc.paid_amount && frm.doc.received_amount)
										frm.events.received_amount(frm);
								}
							},
							() => {
								if (callback_function) callback_function(frm);

								frm.events.hide_unhide_fields(frm);
								frm.events.set_dynamic_labels(frm);
							},
						]);
					}
				},
			});
		}
	},

	paid_from_account_currency: function (frm) {
		if (!frm.doc.paid_from_account_currency || !frm.doc.company) return;
		let company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;

		frm.events.set_current_exchange_rate(
			frm,
			"source_exchange_rate",
			frm.doc.paid_from_account_currency,
			company_currency
		);
	},

	paid_to_account_currency: function (frm) {
		if (!frm.doc.paid_to_account_currency || !frm.doc.company) return;
		let company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;

		frm.events.set_current_exchange_rate(
			frm,
			"target_exchange_rate",
			frm.doc.paid_to_account_currency,
			company_currency
		);
	},

	set_current_exchange_rate: function (frm, exchange_rate_field, from_currency, to_currency) {
		frappe.call({
			method: "erpnext.setup.utils.get_exchange_rate",
			args: {
				transaction_date: frm.doc.posting_date,
				from_currency: from_currency,
				to_currency: to_currency,
			},
			callback: function (r, rt) {
				const ex_rate = flt(r.message, frm.get_field(exchange_rate_field).get_precision());
				frm.set_value(exchange_rate_field, ex_rate);
			},
		});
	},

	posting_date: function (frm) {
		frm.events.paid_from_account_currency(frm);
		frm.events.paid_to_account_currency(frm);
	},

	source_exchange_rate: function (frm) {
		frm.set_paid_amount_based_on_received_amount = true;
		let company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;

		if (frm.doc.paid_amount && frm.doc.source_exchange_rate) {
			frm.set_value("base_paid_amount", flt(frm.doc.paid_amount) * flt(frm.doc.source_exchange_rate));
			frm.set_value("base_received_amount", frm.doc.base_paid_amount);

			// target exchange rate should always be same as source if both account currencies is same
			if (frm.doc.paid_from_account_currency == frm.doc.paid_to_account_currency) {
				frm.set_value("target_exchange_rate", frm.doc.source_exchange_rate);
				frm.set_value("received_amount", frm.doc.paid_amount);
			} else {
				const target_rate =
					flt(frm.doc.target_exchange_rate) ||
					(company_currency == frm.doc.paid_to_account_currency ? 1 : 0);
				if (target_rate) {
					frm.set_value("received_amount", flt(frm.doc.base_received_amount) / target_rate);
				}
			}

			// set_unallocated_amount is called by below method,
			// no need trigger separately
			frm.events.set_total_allocated_amount(frm);
		}
		frm.set_paid_amount_based_on_received_amount = false;

		// Make read only if Accounts Settings doesn't allow stale rates
		frm.set_df_property("source_exchange_rate", "read_only", erpnext.stale_rate_allowed() ? 0 : 1);
	},

	target_exchange_rate: function (frm) {
		let company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;

		if (frm.doc.received_amount && frm.doc.target_exchange_rate) {
			frm.set_value(
				"base_received_amount",
				flt(frm.doc.received_amount) * flt(frm.doc.target_exchange_rate)
			);
			frm.set_value("base_paid_amount", frm.doc.base_received_amount);

			if (frm.doc.paid_from_account_currency == frm.doc.paid_to_account_currency) {
				frm.set_value("source_exchange_rate", frm.doc.target_exchange_rate);
				frm.set_value("paid_amount", frm.doc.received_amount);
			} else {
				const source_rate =
					flt(frm.doc.source_exchange_rate) ||
					(company_currency == frm.doc.paid_from_account_currency ? 1 : 0);
				if (source_rate) {
					frm.set_value("paid_amount", flt(frm.doc.base_paid_amount) / source_rate);
				}
			}

			// set_unallocated_amount is called by below method,
			// no need trigger separately
			frm.events.set_total_allocated_amount(frm);
		}

		// Make read only if Accounts Settings doesn't allow stale rates
		frm.set_df_property("target_exchange_rate", "read_only", erpnext.stale_rate_allowed() ? 0 : 1);
	},

	paid_amount: function (frm) {
		frm.set_value("base_paid_amount", flt(frm.doc.paid_amount) * flt(frm.doc.source_exchange_rate));
		let company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;
		if (!frm.doc.received_amount) {
			frm.set_value("base_received_amount", frm.doc.base_paid_amount);
			if (company_currency == frm.doc.paid_to_account_currency) {
				frm.set_value("received_amount", frm.doc.base_paid_amount);
			} else if (frm.doc.target_exchange_rate) {
				frm.set_value(
					"received_amount",
					flt(frm.doc.base_paid_amount) / flt(frm.doc.target_exchange_rate)
				);
			}
		}
		frm.trigger("reset_received_amount");
		frm.events.hide_unhide_fields(frm);
	},

	received_amount: function (frm) {
		let company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;
		frm.set_paid_amount_based_on_received_amount = true;

		frm.set_value(
			"base_received_amount",
			flt(frm.doc.received_amount) * flt(frm.doc.target_exchange_rate)
		);

		if (!frm.doc.paid_amount) {
			frm.set_value("base_paid_amount", frm.doc.base_received_amount);
			if (company_currency == frm.doc.paid_from_account_currency) {
				frm.set_value("paid_amount", frm.doc.base_received_amount);
			} else if (frm.doc.source_exchange_rate) {
				frm.set_value(
					"paid_amount",
					flt(frm.doc.base_received_amount) / flt(frm.doc.source_exchange_rate)
				);
			}
		}

		if (frm.doc.payment_type == "Pay")
			frm.events.allocate_party_amount_against_ref_docs(frm, frm.doc.received_amount, true);
		else frm.events.set_unallocated_amount(frm);

		frm.set_paid_amount_based_on_received_amount = false;
		frm.events.hide_unhide_fields(frm);
	},

	reset_received_amount: function (frm) {
		if (
			!frm.set_paid_amount_based_on_received_amount &&
			frm.doc.paid_from_account_currency == frm.doc.paid_to_account_currency
		) {
			frm.set_value("received_amount", frm.doc.paid_amount);

			if (frm.doc.source_exchange_rate) {
				frm.set_value("target_exchange_rate", frm.doc.source_exchange_rate);
			}
			frm.set_value("base_received_amount", frm.doc.base_paid_amount);
		}

		if (frm.doc.payment_type == "Receive")
			frm.events.allocate_party_amount_against_ref_docs(frm, frm.doc.paid_amount, true);
		else frm.events.set_unallocated_amount(frm);
	},

	get_outstanding_invoices_or_orders: function (frm, get_outstanding_invoices, get_orders_to_be_billed) {
		const today = frappe.datetime.get_today();
		let fields = [
			{ fieldtype: "Section Break", label: __("Posting Date") },
			{
				fieldtype: "Date",
				label: __("From Date"),
				fieldname: "from_posting_date",
				default: frappe.datetime.add_days(today, -30),
			},
			{ fieldtype: "Column Break" },
			{ fieldtype: "Date", label: __("To Date"), fieldname: "to_posting_date", default: today },
			{ fieldtype: "Section Break", label: __("Due Date") },
			{ fieldtype: "Date", label: __("From Date"), fieldname: "from_due_date" },
			{ fieldtype: "Column Break" },
			{ fieldtype: "Date", label: __("To Date"), fieldname: "to_due_date" },
			{ fieldtype: "Section Break", label: __("Outstanding Amount") },
			{
				fieldtype: "Float",
				label: __("Greater Than Amount"),
				fieldname: "outstanding_amt_greater_than",
				default: 0,
			},
			{ fieldtype: "Column Break" },
			{ fieldtype: "Float", label: __("Less Than Amount"), fieldname: "outstanding_amt_less_than" },
		];

		if (frm.dimension_filters) {
			let column_break_insertion_point = Math.ceil(frm.dimension_filters.length / 2);

			fields.push({ fieldtype: "Section Break" });
			frm.dimension_filters.map((elem, idx) => {
				fields.push({
					fieldtype: "Link",
					label: elem.document_type == "Cost Center" ? "Cost Center" : elem.label,
					options: elem.document_type,
					fieldname: elem.fieldname || elem.document_type,
				});
				if (idx + 1 == column_break_insertion_point) {
					fields.push({ fieldtype: "Column Break" });
				}
			});
		}

		fields = fields.concat([
			{ fieldtype: "Section Break" },
			{
				fieldtype: "Check",
				label: __("Allocate Payment Amount"),
				fieldname: "allocate_payment_amount",
				default: 1,
			},
		]);

		let btn_text = "";

		if (get_outstanding_invoices) {
			btn_text = __("Get Outstanding Invoices");
		} else if (get_orders_to_be_billed) {
			btn_text = __("Get Outstanding Orders");
		}

		frappe.prompt(
			fields,
			function (filters) {
				frappe.flags.allocate_payment_amount = true;
				frm.events.validate_filters_data(frm, filters);
				frm.doc.cost_center = filters.cost_center;
				frm.events.get_outstanding_documents(
					frm,
					filters,
					get_outstanding_invoices,
					get_orders_to_be_billed
				);
			},
			__("Filters"),
			__(btn_text)
		);
	},

	get_outstanding_invoices: function (frm) {
		frm.events.get_outstanding_invoices_or_orders(frm, true, false);
	},

	get_outstanding_orders: function (frm) {
		frm.events.get_outstanding_invoices_or_orders(frm, false, true);
	},

	validate_filters_data: function (frm, filters) {
		const fields = {
			"Posting Date": ["from_posting_date", "to_posting_date"],
			"Due Date": ["from_posting_date", "to_posting_date"],
			"Advance Amount": ["from_posting_date", "to_posting_date"],
		};

		for (let key in fields) {
			let from_field = fields[key][0];
			let to_field = fields[key][1];

			if (filters[from_field] && !filters[to_field]) {
				const fmt = [to_field.replace(/_/g, " ")];
				frappe.throw(__("Error: {0} is mandatory field", fmt));
			} else if (filters[from_field] && filters[from_field] > filters[to_field]) {
				const fmt = [key, from_field.replace(/_/g, " "), to_field.replace(/_/g, " ")];
				frappe.throw(__("{0}: {1} must be less than {2}", fmt));
			}
		}
	},

	get_outstanding_documents: function (frm, filters, get_outstanding_invoices, get_orders_to_be_billed) {
		frm.clear_table("references");

		if (!frm.doc.party) {
			return;
		}

		frm.events.check_mandatory_to_fetch(frm);
		var company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;

		var args = {
			posting_date: frm.doc.posting_date,
			company: frm.doc.company,
			party_type: frm.doc.party_type,
			payment_type: frm.doc.payment_type,
			party: frm.doc.party,
			party_account: frm.doc.payment_type == "Receive" ? frm.doc.paid_from : frm.doc.paid_to,
			cost_center: frm.doc.cost_center,
		};

		for (let key in filters) {
			args[key] = filters[key];
		}

		if (get_outstanding_invoices) {
			args["get_outstanding_invoices"] = true;
		} else if (get_orders_to_be_billed) {
			args["get_orders_to_be_billed"] = true;
		}

		if (frm.doc.book_advance_payments_in_separate_party_account) {
			args["book_advance_payments_in_separate_party_account"] = true;
		}

		frappe.flags.allocate_payment_amount = filters["allocate_payment_amount"];

		return frappe.call({
			method: "erpnext.accounts.doctype.payment_entry.payment_entry.get_outstanding_reference_documents",
			args: {
				args: args,
			},
			callback: function (r, rt) {
				if (r.message) {
					var total_positive_outstanding = 0;
					var total_negative_outstanding = 0;
					$.each(r.message, function (i, d) {
						var c = frm.add_child("references");
						c.reference_doctype = d.voucher_type;
						c.reference_name = d.voucher_no;
						c.due_date = d.due_date;
						c.total_amount = d.invoice_amount;
						c.outstanding_amount = d.outstanding_amount;
						c.bill_no = d.bill_no;
						c.payment_term = d.payment_term;
						c.payment_term_outstanding = d.payment_term_outstanding;
						c.allocated_amount = d.allocated_amount;
						c.account = d.account;

						if (!frm.events.get_order_doctypes(frm).includes(d.voucher_type)) {
							if (flt(d.outstanding_amount) > 0)
								total_positive_outstanding += flt(d.outstanding_amount);
							else total_negative_outstanding += Math.abs(flt(d.outstanding_amount));
						}

						var party_account_currency =
							frm.doc.payment_type == "Receive"
								? frm.doc.paid_from_account_currency
								: frm.doc.paid_to_account_currency;

						if (party_account_currency != company_currency) {
							c.exchange_rate = d.exchange_rate;
						} else {
							c.exchange_rate = 1;
						}
						if (frm.events.get_invoice_doctypes(frm).includes(d.reference_doctype)) {
							c.due_date = d.due_date;
						}
					});

					if (
						(frm.doc.payment_type == "Receive" && frm.doc.party_type == "Customer") ||
						(frm.doc.payment_type == "Pay" && frm.doc.party_type == "Supplier") ||
						(frm.doc.payment_type == "Pay" && frm.doc.party_type == "Employee")
					) {
						if (total_positive_outstanding > total_negative_outstanding)
							if (!frm.doc.paid_amount) {
								frm.set_value(
									"paid_amount",
									total_positive_outstanding - total_negative_outstanding
								);
							}
					} else if (
						total_negative_outstanding &&
						total_positive_outstanding < total_negative_outstanding
					) {
						if (!frm.doc.received_amount) {
							frm.set_value(
								"received_amount",
								total_negative_outstanding - total_positive_outstanding
							);
						}
					} else if (
						// @dokos: the documents net to an invoice balance, so the payment type is reversed
						["Customer", "Supplier"].includes(frm.doc.party_type) &&
						total_positive_outstanding > total_negative_outstanding
					) {
						frm.events.warn_reversed_payment_type(
							frm,
							total_positive_outstanding - total_negative_outstanding
						); // @dokos
					}
				}

				frm.events.allocate_party_amount_against_ref_docs(
					frm,
					frm.doc.payment_type == "Receive" ? frm.doc.paid_amount : frm.doc.received_amount,
					false
				);
			},
		});
	},

	// @dokos
	warn_reversed_payment_type: function (frm, balance) {
		const expected = frm.doc.party_type == "Supplier" ? "Pay" : "Receive";
		const party_currency =
			frm.doc.payment_type == "Receive"
				? frm.doc.paid_from_account_currency
				: frm.doc.paid_to_account_currency;
		frappe.msgprint({
			title: __("Check the payment type"),
			indicator: "orange",
			message: __(
				"The selected documents leave {0} to settle with {1}. Use the payment type {2}, otherwise the amount is recorded in the wrong direction.",
				[format_currency(balance, party_currency), frm.doc.party_name || frm.doc.party, __(expected)]
			),
		});
	},

	get_order_doctypes: function (frm) {
		return ["Sales Order", "Purchase Order"];
	},

	get_invoice_doctypes: function (frm) {
		return ["Sales Invoice", "Purchase Invoice"];
	},

	allocate_party_amount_against_ref_docs: async function (frm, paid_amount, paid_amount_change) {
		await frm.call("allocate_amount_to_references", {
			paid_amount: flt(paid_amount),
			paid_amount_change: paid_amount_change,
			allocate_payment_amount: frappe.flags.allocate_payment_amount ?? false,
		});

		frm.events.set_total_allocated_amount(frm);
		frm.events.set_mode_of_payment_from_references(frm); // @dokos
	},

	// @dokos: the mode of payment of the documents being paid takes precedence over the party or
	// company default filled in when the party was selected, but never over a choice of the user
	set_mode_of_payment_from_references: async function (frm) {
		if (frm.doc.mode_of_payment && frm.doc.mode_of_payment !== frm.default_mode_of_payment) {
			return;
		}

		const references = (frm.doc.references || [])
			.filter((row) => flt(row.allocated_amount))
			.map((row) => ({
				reference_doctype: row.reference_doctype,
				reference_name: row.reference_name,
				payment_term: row.payment_term,
				allocated_amount: row.allocated_amount,
			}));
		if (!references.length) {
			return;
		}

		const r = await frappe.call({
			method: "erpnext.accounts.doctype.payment_entry.payment_entry.get_references_mode_of_payment",
			args: { references: references },
		});
		if (r.message && r.message !== frm.doc.mode_of_payment) {
			frm.set_value("mode_of_payment", r.message);
		}
	},

	set_total_allocated_amount: function (frm) {
		let exchange_rate = 1;
		if (frm.doc.payment_type == "Receive") {
			exchange_rate = frm.doc.source_exchange_rate;
		} else if (frm.doc.payment_type == "Pay") {
			exchange_rate = frm.doc.target_exchange_rate;
		}
		var total_allocated_amount = 0.0;
		var base_total_allocated_amount = 0.0;
		$.each(frm.doc.references || [], function (i, row) {
			if (row.allocated_amount) {
				total_allocated_amount += flt(row.allocated_amount);
				base_total_allocated_amount += flt(
					flt(row.allocated_amount) * flt(exchange_rate),
					precision("base_paid_amount")
				);
			}
		});
		frm.set_value("total_allocated_amount", Math.abs(total_allocated_amount));
		frm.set_value("base_total_allocated_amount", Math.abs(base_total_allocated_amount));

		frm.events.set_unallocated_amount(frm);
	},

	set_unallocated_amount: function (frm) {
		let unallocated_amount = 0;
		let deductions_to_consider = 0;

		for (const row of frm.doc.deductions || []) {
			// @dokos: only the auto exchange gain/loss row is excluded here; every other
			// deduction (e.g. bank charges) is a real outflow that reduces unallocated.
			if (!row.is_exchange_gain_loss) deductions_to_consider += flt(row.amount);
		}
		const included_taxes = get_included_taxes(frm);
		// @dokos: undefined on a new form without references -- `undefined < x` is false, which left
		// unallocated_amount at 0 and turned the whole paid amount into an exchange gain/loss (#740)
		const base_total_allocated_amount = flt(frm.doc.base_total_allocated_amount);

		if (frm.doc.party) {
			if (
				frm.doc.payment_type == "Receive" &&
				base_total_allocated_amount < frm.doc.base_paid_amount + deductions_to_consider
			) {
				unallocated_amount =
					(frm.doc.base_paid_amount +
						deductions_to_consider -
						base_total_allocated_amount -
						included_taxes) /
					frm.doc.source_exchange_rate;
			} else if (
				frm.doc.payment_type == "Pay" &&
				base_total_allocated_amount < frm.doc.base_received_amount - deductions_to_consider
			) {
				unallocated_amount =
					(frm.doc.base_received_amount -
						deductions_to_consider -
						base_total_allocated_amount -
						included_taxes) /
					frm.doc.target_exchange_rate;
			}
		}
		frm.set_value("unallocated_amount", unallocated_amount);
		frm.trigger("set_difference_amount");
	},

	set_difference_amount: function (frm) {
		var difference_amount = 0;
		var base_unallocated_amount =
			flt(frm.doc.unallocated_amount) *
			(frm.doc.payment_type == "Receive" ? frm.doc.source_exchange_rate : frm.doc.target_exchange_rate);

		var base_party_amount = flt(frm.doc.base_total_allocated_amount) + base_unallocated_amount;

		if (frm.doc.payment_type == "Receive") {
			difference_amount = base_party_amount - flt(frm.doc.base_received_amount);
		} else if (frm.doc.payment_type == "Pay") {
			difference_amount = flt(frm.doc.base_paid_amount) - base_party_amount;
		} else {
			difference_amount = flt(frm.doc.base_paid_amount) - flt(frm.doc.base_received_amount);
		}

		var total_deductions = frappe.utils.sum(
			$.map(frm.doc.deductions || [], function (d) {
				return flt(d.amount);
			})
		);

		frm.set_value(
			"difference_amount",
			difference_amount - total_deductions + flt(frm.doc.base_total_taxes_and_charges)
		);

		frm.events.hide_unhide_fields(frm);
	},

	unallocated_amount: function (frm) {
		frm.trigger("set_difference_amount");
	},

	check_mandatory_to_fetch: function (frm) {
		$.each(["Company", "Party Type", "Party", "payment_type"], function (i, field) {
			if (!frm.doc[frappe.model.scrub(field)]) {
				frappe.msgprint(__("Please select {0} first", [field]));
				return false;
			}
		});
	},

	validate_reference_document: function (frm, row) {
		var _validate = function (i, row) {
			if (!row.reference_doctype) {
				return;
			}

			if (
				frm.doc.party_type == "Customer" &&
				!["Sales Order", "Sales Invoice", "Journal Entry", "Dunning"].includes(row.reference_doctype)
			) {
				frappe.model.set_value(row.doctype, row.name, "reference_doctype", null);
				frappe.msgprint(
					__(
						"Row #{0}: Reference Document Type must be one of Sales Order, Sales Invoice, Journal Entry or Dunning",
						[row.idx]
					)
				);
				return false;
			}

			if (
				frm.doc.party_type == "Supplier" &&
				!["Purchase Order", "Purchase Invoice", "Journal Entry"].includes(row.reference_doctype)
			) {
				frappe.model.set_value(row.doctype, row.name, "against_voucher_type", null);
				frappe.msgprint(
					__(
						"Row #{0}: Reference Document Type must be one of Purchase Order, Purchase Invoice or Journal Entry",
						[row.idx]
					)
				);
				return false;
			}
		};

		if (row) {
			_validate(0, row);
		} else {
			$.each(frm.doc.vouchers || [], _validate);
		}
	},

	write_off_difference_amount: function (frm) {
		frm.events.set_write_off_deduction(frm);
	},

	base_paid_amount: function (frm) {
		frm.events.set_exchange_gain_loss_deduction(frm);
	},

	base_received_amount: function (frm) {
		frm.events.set_exchange_gain_loss_deduction(frm);
	},

	set_exchange_gain_loss_deduction: async function (frm) {
		// wait for allocate_party_amount_against_ref_docs to finish
		await frappe.after_ajax();

		// @dokos: no exchange gain/loss on a party payment in the company currency, as upstream
		// (received = paid there, so base_paid - base_received is 0). Any residual stays in
		// difference_amount for a write-off. Internal transfers keep the residual (bank fee).
		if (is_company_currency_party_payment(frm)) {
			await frm.events.delete_exchange_gain_loss(frm);
			return;
		}

		// @dokos: the exchange gain/loss row is the balancing figure -- it absorbs only the
		// residual difference that remains after every other (non-FX) deduction such as bank
		// charges. Mirror set_difference_amount() / the server-side set_exchange_gain_loss() so
		// difference_amount nets to zero.
		const base_unallocated_amount =
			flt(frm.doc.unallocated_amount) *
			(frm.doc.payment_type == "Receive" ? frm.doc.source_exchange_rate : frm.doc.target_exchange_rate);
		const base_party_amount = flt(frm.doc.base_total_allocated_amount) + base_unallocated_amount;
		const included_taxes = get_included_taxes(frm);

		let difference = 0;
		if (frm.doc.payment_type == "Receive") {
			difference = base_party_amount - flt(frm.doc.base_received_amount) + included_taxes;
		} else if (frm.doc.payment_type == "Pay") {
			difference = flt(frm.doc.base_paid_amount) - base_party_amount - included_taxes;
		} else {
			difference = flt(frm.doc.base_paid_amount) - flt(frm.doc.base_received_amount) - included_taxes;
		}

		const non_exchange_deductions = (frm.doc.deductions || [])
			.filter((d) => !d.is_exchange_gain_loss)
			.reduce((total, d) => total + flt(d.amount), 0);

		const exchange_gain_loss = flt(
			difference - non_exchange_deductions,
			get_deduction_amount_precision()
		);

		if (!exchange_gain_loss) {
			await frm.events.delete_exchange_gain_loss(frm);
			return;
		}

		const account_fieldname = "exchange_gain_loss_account";
		let row = (frm.doc.deductions || []).find((t) => t.is_exchange_gain_loss);

		if (!row) {
			const company_defaults = frappe.get_doc(":Company", frm.doc.company);
			// @dokos: base_paid_amount and base_received_amount both trigger this handler: share one
			// prompt, then re-read the row so the second call does not append a duplicate
			if (!frm.exchange_gain_loss_account_prompt) {
				frm.exchange_gain_loss_account_prompt = Promise.resolve(
					company_defaults?.[account_fieldname] ||
						prompt_for_missing_account(frm, account_fieldname)
				);
			}
			const account = await frm.exchange_gain_loss_account_prompt;
			frm.exchange_gain_loss_account_prompt = null;
			if (!account) return;

			row = (frm.doc.deductions || []).find((t) => t.is_exchange_gain_loss);
			if (!row) {
				row = frm.add_child("deductions");
				row.account = account;
				row.cost_center = company_defaults?.cost_center;
				row.is_exchange_gain_loss = 1;
			}
		}

		row.amount = exchange_gain_loss;
		frm.refresh_field("deductions");
		frm.events.set_unallocated_amount(frm);
	},

	delete_exchange_gain_loss: async function (frm) {
		const exchange_gain_loss_row = (frm.doc.deductions || []).find((row) => row.is_exchange_gain_loss);

		if (!exchange_gain_loss_row) return;

		exchange_gain_loss_row.amount = 0;
		// @dokos: the grid is not rendered when the deductions table is hidden
		await erpnext.utils.remove_child_row(frm, exchange_gain_loss_row);
	},

	set_write_off_deduction: async function (frm) {
		const difference_amount = flt(frm.doc.difference_amount, get_deduction_amount_precision());
		if (!difference_amount) return;

		const account_fieldname = "write_off_account";
		const response = await get_company_defaults(frm.doc.company);
		const write_off_account =
			response.message?.[account_fieldname] ||
			(await prompt_for_missing_account(frm, account_fieldname));

		if (!write_off_account) return;

		let row = (frm.doc["deductions"] || []).find((t) => t.account == write_off_account);
		if (!row) {
			row = frm.add_child("deductions");
			row.account = write_off_account;
			row.cost_center = response.message?.cost_center;
		}

		row.amount = flt(row.amount) + difference_amount;
		frm.refresh_field("deductions");
		frm.events.set_unallocated_amount(frm);
	},

	bank_account: function (frm) {
		if (frm.set_company_bank_account_based_on_coa) {
			frm.set_company_bank_account_based_on_coa = false;
			return;
		}

		// Only the current event is an automatic selection; later user edits must take precedence.
		const auto_filled = frm.set_bank_account_based_on_party;
		frm.set_bank_account_based_on_party = false;
		const { bank_account, company, payment_type, mode_of_payment } = frm.doc;
		const field = payment_type == "Pay" ? "paid_from" : "paid_to";
		if (bank_account && ["Pay", "Receive"].includes(payment_type)) {
			frappe.call({
				method: "erpnext.accounts.doctype.bank_account.bank_account.get_bank_account_details",
				args: {
					bank_account,
				},
				callback: function (r) {
					if (
						frm.doc.bank_account != bank_account ||
						frm.doc.company != company ||
						frm.doc.payment_type != payment_type ||
						frm.doc.mode_of_payment != mode_of_payment
					)
						return;

					if (r.message) {
						if (!auto_filled || !mode_of_payment) {
							frm.set_value(field, r.message.account);
						} else {
							frappe.call({
								method: "frappe.client.get_value",
								args: {
									doctype: "Mode of Payment Account",
									filters: {
										parent: mode_of_payment,
										company,
									},
									fieldname: "default_account",
									parent: "Mode of Payment",
								},
								callback: function (res) {
									if (
										frm.doc.bank_account != bank_account ||
										frm.doc.company != company ||
										frm.doc.payment_type != payment_type ||
										frm.doc.mode_of_payment != mode_of_payment
									)
										return;

									if (!res.message.default_account) {
										frm.set_value(field, r.message.account);
									}
								},
							});
						}
						frm.set_value("bank", r.message.bank);
						frm.set_value("bank_account_no", r.message.bank_account_no);
					}
				},
			});
		}
	},

	set_company_bank_account: function (frm) {
		if (!["Pay", "Receive"].includes(frm.doc.payment_type)) return;

		const field = frm.doc.payment_type == "Pay" ? "paid_from" : "paid_to";

		if (!frm.doc.company || !frm.doc[field]) return;

		const account = frm.doc[field];
		const { bank_account, company, payment_type } = frm.doc;

		frappe.call({
			method: "frappe.client.get_value",
			args: {
				doctype: "Bank Account",
				filters: {
					company,
					account,
					disabled: 0,
				},
				fieldname: ["name"],
			},
			callback: function (r) {
				if (
					frm.doc[field] != account ||
					frm.doc.bank_account != bank_account ||
					frm.doc.company != company ||
					frm.doc.payment_type != payment_type
				)
					return;

				// @dokos: clear a stale bank account when the selected ledger account has no match.
				if (r.message || bank_account) {
					frm.set_company_bank_account_based_on_coa = true;
					return frm.set_value("bank_account", r.message?.name || "").finally(() => {
						frm.set_company_bank_account_based_on_coa = false;
					});
				}
			},
		});
	},

	sales_taxes_and_charges_template: function (frm) {
		frm.trigger("fetch_taxes_from_template");
	},

	purchase_taxes_and_charges_template: function (frm) {
		frm.trigger("fetch_taxes_from_template");
	},

	fetch_taxes_from_template: function (frm) {
		let master_doctype = "";
		let taxes_and_charges = "";

		if (frm.doc.party_type == "Supplier") {
			master_doctype = "Purchase Taxes and Charges Template";
			taxes_and_charges = frm.doc.purchase_taxes_and_charges_template;
		} else if (frm.doc.party_type == "Customer") {
			master_doctype = "Sales Taxes and Charges Template";
			taxes_and_charges = frm.doc.sales_taxes_and_charges_template;
		}

		if (!taxes_and_charges) {
			return;
		}

		frappe.call({
			method: "erpnext.controllers.accounts_controller.get_taxes_and_charges",
			args: {
				master_doctype: master_doctype,
				master_name: taxes_and_charges,
			},
			callback: function (r) {
				if (!r.exc && r.message) {
					// set taxes table
					let taxes = r.message;
					taxes.forEach((tax) => {
						if (tax.charge_type === "On Net Total") {
							tax.charge_type = "On Paid Amount";
						}
					});
					frm.set_value("taxes", taxes);
					frm.events.apply_taxes(frm);
					frm.events.set_unallocated_amount(frm);
				}
			},
		});
	},

	apply_taxes: function (frm) {
		frm.events.initialize_taxes(frm);
		frm.events.determine_exclusive_rate(frm);
		frm.events.calculate_taxes(frm);
	},

	initialize_taxes: function (frm) {
		$.each(frm.doc["taxes"] || [], function (i, tax) {
			frm.events.validate_taxes_and_charges(tax);
			frm.events.validate_inclusive_tax(tax);
			let tax_fields = [
				"total",
				"tax_fraction_for_current_item",
				"grand_total_fraction_for_current_item",
			];

			if (cstr(tax.charge_type) != "Actual") {
				tax_fields.push("tax_amount");
			}

			$.each(tax_fields, function (i, fieldname) {
				tax[fieldname] = 0.0;
			});

			frm.doc.paid_amount_after_tax = frm.doc.base_paid_amount;
		});
	},

	validate_taxes_and_charges: function (d) {
		let msg = "";

		if (d.account_head && !d.description) {
			// set description from account head
			d.description = d.account_head.split(" - ").slice(0, -1).join(" - ");
		}

		if (!d.charge_type && (d.row_id || d.rate || d.tax_amount)) {
			msg = __("Please select Charge Type first");
			d.row_id = "";
			d.rate = d.tax_amount = 0.0;
		} else if (
			(d.charge_type == "Actual" ||
				d.charge_type == "On Net Total" ||
				d.charge_type == "On Paid Amount") &&
			d.row_id
		) {
			msg = __(
				"Can refer row only if the charge type is 'On Previous Row Amount' or 'Previous Row Total'"
			);
			d.row_id = "";
		} else if (d.charge_type == "On Previous Row Amount" || d.charge_type == "On Previous Row Total") {
			if (d.idx == 1) {
				msg = __(
					"Cannot select charge type as 'On Previous Row Amount' or 'On Previous Row Total' for first row"
				);
				d.charge_type = "";
			} else if (!d.row_id) {
				d.row_id = d.idx - 1;
			} else if (d.row_id && d.row_id >= d.idx) {
				msg = __(
					"Cannot refer row number greater than or equal to current row number for this Charge type"
				);
				d.row_id = "";
			}
		}
		if (msg) {
			frappe.validated = false;
			refresh_field("taxes");
			frappe.throw(msg);
		}
	},

	validate_inclusive_tax: function (tax) {
		let actual_type_error = function () {
			let msg = __("Actual type tax cannot be included in Item rate in row {0}", [tax.idx]);
			frappe.throw(msg);
		};

		let on_previous_row_error = function (row_range) {
			let msg = __("For row {0} in {1}. To include {2} in Item rate, rows {3} must also be included", [
				tax.idx,
				__(tax.doctype),
				tax.charge_type,
				row_range,
			]);
			frappe.throw(msg);
		};

		if (cint(tax.included_in_paid_amount)) {
			if (tax.charge_type == "Actual") {
				// inclusive tax cannot be of type Actual
				actual_type_error();
			} else if (
				tax.charge_type == "On Previous Row Amount" &&
				!cint(this.frm.doc["taxes"][tax.row_id - 1].included_in_paid_amount)
			) {
				// referred row should also be an inclusive tax
				on_previous_row_error(tax.row_id);
			} else if (tax.charge_type == "On Previous Row Total") {
				let taxes_not_included = $.map(this.frm.doc["taxes"].slice(0, tax.row_id), function (t) {
					return cint(t.included_in_paid_amount) ? null : t;
				});
				if (taxes_not_included.length > 0) {
					// all rows above this tax should be inclusive
					on_previous_row_error(tax.row_id == 1 ? "1" : "1 - " + tax.row_id);
				}
			}
		}
	},

	determine_exclusive_rate: function (frm) {
		let has_inclusive_tax = false;
		$.each(frm.doc["taxes"] || [], function (i, row) {
			if (cint(row.included_in_paid_amount)) has_inclusive_tax = true;
		});
		if (has_inclusive_tax == false) return;

		let cumulated_tax_fraction = 0.0;
		$.each(frm.doc["taxes"] || [], function (i, tax) {
			tax.tax_fraction_for_current_item = frm.events.get_current_tax_fraction(frm, tax);

			if (i == 0) {
				tax.grand_total_fraction_for_current_item = 1 + tax.tax_fraction_for_current_item;
			} else {
				tax.grand_total_fraction_for_current_item =
					frm.doc["taxes"][i - 1].grand_total_fraction_for_current_item +
					tax.tax_fraction_for_current_item;
			}

			cumulated_tax_fraction += tax.tax_fraction_for_current_item;
			frm.doc.paid_amount_after_tax = flt(frm.doc.base_paid_amount / (1 + cumulated_tax_fraction));
		});
	},

	get_current_tax_fraction: function (frm, tax) {
		let current_tax_fraction = 0.0;

		if (cint(tax.included_in_paid_amount)) {
			let tax_rate = tax.rate;

			if (tax.charge_type == "On Paid Amount") {
				current_tax_fraction = tax_rate / 100.0;
			} else if (tax.charge_type == "On Previous Row Amount") {
				current_tax_fraction =
					(tax_rate / 100.0) * frm.doc["taxes"][cint(tax.row_id) - 1].tax_fraction_for_current_item;
			} else if (tax.charge_type == "On Previous Row Total") {
				current_tax_fraction =
					(tax_rate / 100.0) *
					frm.doc["taxes"][cint(tax.row_id) - 1].grand_total_fraction_for_current_item;
			}
		}

		if (tax.add_deduct_tax && tax.add_deduct_tax == "Deduct") {
			current_tax_fraction *= -1;
		}
		return current_tax_fraction;
	},

	calculate_taxes: function (frm) {
		frm.doc.total_taxes_and_charges = 0.0;
		frm.doc.base_total_taxes_and_charges = 0.0;

		let company_currency = frappe.get_doc(":Company", frm.doc.company).default_currency;
		let actual_tax_dict = {};

		// maintain actual tax rate based on idx
		$.each(frm.doc["taxes"] || [], function (i, tax) {
			if (tax.charge_type == "Actual") {
				actual_tax_dict[tax.idx] = flt(tax.tax_amount, precision("tax_amount", tax));
			}
		});

		$.each(frm.doc["taxes"] || [], function (i, tax) {
			let current_tax_amount = frm.events.get_current_tax_amount(frm, tax);

			// Adjust divisional loss to the last item
			if (tax.charge_type == "Actual") {
				actual_tax_dict[tax.idx] -= current_tax_amount;
				if (i == frm.doc["taxes"].length - 1) {
					current_tax_amount += actual_tax_dict[tax.idx];
				}
			}

			// tax accounts are only in company currency
			tax.base_tax_amount = current_tax_amount;
			current_tax_amount *= tax.add_deduct_tax == "Deduct" ? -1.0 : 1.0;

			if (i == 0) {
				tax.total = flt(frm.doc.paid_amount_after_tax + current_tax_amount, precision("total", tax));
			} else {
				tax.total = flt(frm.doc["taxes"][i - 1].total + current_tax_amount, precision("total", tax));
			}

			// tac accounts are only in company currency
			tax.base_total = tax.total;

			// calculate total taxes and base total taxes
			if (frm.doc.payment_type == "Pay") {
				// tax accounts only have company currency
				if (tax.currency != frm.doc.paid_to_account_currency) {
					//total_taxes_and_charges has the target currency. so using target conversion rate
					frm.doc.total_taxes_and_charges += flt(current_tax_amount / frm.doc.target_exchange_rate);
				} else {
					frm.doc.total_taxes_and_charges += current_tax_amount;
				}
			} else if (frm.doc.payment_type == "Receive") {
				if (tax.currency != frm.doc.paid_from_account_currency) {
					//total_taxes_and_charges has the target currency. so using source conversion rate
					frm.doc.total_taxes_and_charges += flt(current_tax_amount / frm.doc.source_exchange_rate);
				} else {
					frm.doc.total_taxes_and_charges += current_tax_amount;
				}
			}

			frm.doc.base_total_taxes_and_charges += tax.base_tax_amount;

			frm.refresh_field("taxes");
			frm.refresh_field("total_taxes_and_charges");
			frm.refresh_field("base_total_taxes_and_charges");
		});
	},

	get_current_tax_amount: function (frm, tax) {
		let tax_rate = tax.rate;
		let current_tax_amount = 0.0;

		// To set row_id by default as previous row.
		if (["On Previous Row Amount", "On Previous Row Total"].includes(tax.charge_type)) {
			if (tax.idx === 1) {
				frappe.throw(
					__(
						"Cannot select charge type as 'On Previous Row Amount' or 'On Previous Row Total' for first row"
					)
				);
			}
		}

		if (tax.charge_type == "Actual") {
			current_tax_amount = flt(tax.tax_amount, precision("tax_amount", tax));
		} else if (tax.charge_type == "On Paid Amount") {
			current_tax_amount = flt((tax_rate / 100.0) * frm.doc.paid_amount_after_tax);
		} else if (tax.charge_type == "On Previous Row Amount") {
			current_tax_amount = flt((tax_rate / 100.0) * frm.doc["taxes"][cint(tax.row_id) - 1].tax_amount);
		} else if (tax.charge_type == "On Previous Row Total") {
			current_tax_amount = flt((tax_rate / 100.0) * frm.doc["taxes"][cint(tax.row_id) - 1].total);
		}

		return current_tax_amount;
	},

	after_save: function (frm) {
		const { matched_payment_requests } = frappe.last_response;
		if (!matched_payment_requests) return;

		const COLUMN_LABEL = [
			[__("Reference DocType"), __("Reference Name"), __("Allocated Amount"), __("Payment Request")],
		];

		frappe.msgprint({
			title: __("Unset Matched Payment Request"),
			message: COLUMN_LABEL.concat(matched_payment_requests),
			as_table: true,
			wide: true,
			primary_action: {
				label: __("Allocate Payment Request"),
				action() {
					frappe.hide_msgprint();
					frm.call("set_matched_payment_requests", { matched_payment_requests }, () => {
						frm.dirty();
					});
				},
			},
		});
	},

	before_cancel: function (frm) {
		return new Promise((resolve, reject) => {
			frappe.call({
				method: "erpnext.accounts.doctype.payment_entry.payment_entry.get_linked_bank_transactions",
				args: { payment_entry: frm.doc.name },
				callback: function (r) {
					const linked = r.message || [];
					if (!linked.length) {
						resolve();
						return;
					}
					const bt_links = linked
						.map((name) => frappe.utils.get_form_link("Bank Transaction", name, true))
						.join(", ");
					frappe.confirm(
						__(
							"This Payment Entry is reconciled with {0}. Cancelling will automatically unreconcile it. Do you want to proceed?",
							[bt_links]
						),
						() => resolve(),
						() => reject(),
						__("Yes"),
						__("No")
					);
				},
			});
		});
	},
});

frappe.ui.form.on("Payment Entry Reference", {
	reference_doctype: function (frm, cdt, cdn) {
		var row = locals[cdt][cdn];
		frm.events.validate_reference_document(frm, row);
	},

	reference_name: function (frm, cdt, cdn) {
		var row = locals[cdt][cdn];
		if (row.reference_name && row.reference_doctype) {
			return frappe.call({
				method: "erpnext.accounts.doctype.payment_entry.payment_entry.get_reference_details",
				args: {
					reference_doctype: row.reference_doctype,
					reference_name: row.reference_name,
					party_account_currency:
						frm.doc.payment_type == "Receive"
							? frm.doc.paid_from_account_currency
							: frm.doc.paid_to_account_currency,
					party_type: frm.doc.party_type,
					party: frm.doc.party,
					party_account: frm.doc.payment_type == "Receive" ? frm.doc.paid_from : frm.doc.paid_to,
				},
				callback: function (r, rt) {
					if (r.message) {
						$.each(r.message, function (field, value) {
							frappe.model.set_value(cdt, cdn, field, value);
						});

						let allocated_amount =
							frm.doc.unallocated_amount > row.outstanding_amount
								? row.outstanding_amount
								: frm.doc.unallocated_amount;

						frappe.model.set_value(cdt, cdn, "allocated_amount", allocated_amount);
						frm.refresh_fields();
					}
				},
			});
		}
	},

	allocated_amount: function (frm) {
		frm.events.set_total_allocated_amount(frm);
	},

	references_remove: function (frm) {
		frm.events.set_total_allocated_amount(frm);
	},
});

frappe.ui.form.on("Advance Taxes and Charges", {
	rate: function (frm) {
		frm.events.apply_taxes(frm);
		frm.events.set_unallocated_amount(frm);
	},

	tax_amount: function (frm) {
		frm.events.apply_taxes(frm);
		frm.events.set_unallocated_amount(frm);
	},

	row_id: function (frm) {
		frm.events.apply_taxes(frm);
		frm.events.set_unallocated_amount(frm);
	},

	taxes_remove: function (frm) {
		frm.events.apply_taxes(frm);
		frm.events.set_unallocated_amount(frm);
	},

	included_in_paid_amount: function (frm) {
		frm.events.apply_taxes(frm);
		frm.events.set_unallocated_amount(frm);
	},

	charge_type: function (frm) {
		frm.events.apply_taxes(frm);
		frm.events.set_unallocated_amount(frm);
	},
});

frappe.ui.form.on("Tax Withholding Entry", {
	taxable_amount: function (frm, cdt, cdn) {
		erpnext.utils.set_withholding_amount(cdt, cdn);
	},

	tax_rate: function (frm, cdt, cdn) {
		erpnext.utils.set_withholding_amount(cdt, cdn);
	},
});

frappe.ui.form.on("Payment Entry Deduction", {
	before_deductions_remove: function (doc, cdt, cdn) {
		const row = frappe.get_doc(cdt, cdn);
		if (row.is_exchange_gain_loss && row.amount) {
			frappe.throw(__("Cannot delete Exchange Gain/Loss row"));
		}
	},

	amount: async function (frm) {
		// @dokos: an absorbing row changing recomputes the residual FX row before unallocated
		await frm.events.set_exchange_gain_loss_deduction(frm);
		frm.events.set_unallocated_amount(frm);
	},

	deductions_remove: async function (frm) {
		// @dokos: removing an absorbing row must give its amount back to the FX residual
		await frm.events.set_exchange_gain_loss_deduction(frm);
		frm.events.set_unallocated_amount(frm);
	},
});

function set_default_party_type(frm) {
	if (frm.doc.party) return;

	let party_type;
	if (frm.doc.payment_type == "Receive") {
		party_type = "Customer";
	} else if (frm.doc.payment_type == "Pay") {
		party_type = "Supplier";
	}

	if (party_type) frm.set_value("party_type", party_type);
}

function get_included_taxes(frm) {
	let included_taxes = 0;
	for (const tax of frm.doc.taxes) {
		if (!tax.included_in_paid_amount) continue;

		if (tax.add_deduct_tax == "Add") {
			included_taxes += tax.base_tax_amount;
		} else {
			included_taxes -= tax.base_tax_amount;
		}
	}

	return included_taxes;
}

function get_company_defaults(company) {
	return frappe.call({
		method: "erpnext.accounts.doctype.payment_entry.payment_entry.get_company_defaults",
		args: {
			company: company,
		},
	});
}

function prompt_for_missing_account(frm, account) {
	return new Promise((resolve) => {
		// @dokos: a Dialog instead of frappe.prompt, which hides the dialog before calling back:
		// resolve the account first, and resolve with nothing when the dialog is closed so the
		// caller does not wait forever
		const dialog = new frappe.ui.Dialog({
			title: __("Please Specify Account"),
			fields: [
				{
					label: __(frappe.unscrub(account)),
					fieldname: account,
					fieldtype: "Link",
					options: "Account",
					get_query: () => ({
						filters: {
							company: frm.doc.company,
						},
					}),
				},
			],
			primary_action_label: __("Submit", null, "Primary action of prompt dialog"),
			primary_action: (values) => {
				resolve(values?.[account]);
				dialog.hide();
			},
		});
		dialog.onhide = () => resolve();
		dialog.show();
	});
}

// @dokos: a Pay/Receive with both accounts in the company currency has no exchange gain/loss (#740)
function is_company_currency_party_payment(frm) {
	const company_currency = frappe.get_doc(":Company", frm.doc.company)?.default_currency;
	return (
		["Pay", "Receive"].includes(frm.doc.payment_type) &&
		!!company_currency &&
		frm.doc.paid_from_account_currency === company_currency &&
		frm.doc.paid_to_account_currency === company_currency
	);
}

function get_deduction_amount_precision() {
	return frappe.meta.get_field_precision(frappe.meta.get_field("Payment Entry Deduction", "amount"));
}

frappe.tour["Payment Entry"] = [
	{
		fieldname: "payment_type",
		title: __("Select a payment type"),
		description: __(
			"Select the payment type corresponding to your payment: Have your received money, paid money or made an internal transfer ?"
		),
	},
	{
		fieldname: "posting_date",
		title: __("Posting date"),
		description: __("Should be the date of the accounting posting."),
	},
	{
		fieldname: "mode_of_payment",
		title: __("Select a mode of payment"),
		description: __("Select the mode of payment used to make this payment."),
	},
	{
		fieldname: "party_type",
		title: __("Party type"),
		description: __("The type of party this transaction is made with. Mostly customers or suppliers."),
	},
	{
		fieldname: "party",
		title: __("Party"),
		description: __("The party this transaction is made with."),
	},
	{
		fieldname: "paid_amount",
		title: __("Register the paid amount"),
		description: __("Enter the exact paid amount."),
	},
	{
		fieldname: "references",
		title: __("Link this payment with one or many transactions"),
		description: __(
			"Select the transactions linked to this payment and allocate the amount corresponding to each of them. <i>Eg. A payment of 1000€ can be allocated to two invoices of 800€ and 200€.</i>"
		),
	},
	{
		fieldname: "reference_no",
		title: __("Reference Number"),
		description: __(
			"The reference number will be used to find this transaction in the bank reconciliation dashboard."
		),
	},
	{
		fieldname: "reference_date",
		title: __("Reference Date"),
		description: __("The reference date will also be used in the bank reconciliation process."),
	},
];

// ─────────────────────────────────────────────────────────────────────────────
// @dokos — Payment Entry simplified guided wizard
//
// Everything below this banner is dokos-specific. It renders a simplified, multi-step
// entry form into the `pe_ux_html` field — the HTML field of the front "Overview" tab
// declared in payment_entry.json. It is a PARALLEL UI: the native fields stay untouched
// in the Details/Taxes/More Information/Subscription tabs, and the wizard's own controls
// (built with frappe.ui.form.make_control) bind to the same doc fields via frm.set_value,
// so every native cascade and server call keeps working. Handlers register via additional
// `frappe.ui.form.on(...)` calls, which Frappe MERGES with the upstream events above.
//
// What it adds:
//   1. Step nav        — Payment → Party → Amount → Allocate & review (Party skipped for
//                        Internal Transfer); Back / Next / Save / Submit footer
//   2. Bespoke fields  — payment/party type as icon cards; make_control for the rest,
//                        reusing each native field's df + get_query for identical filters
//   3. Balance Bar     — a live reconciliation meter, pinned above every step (signature)
//   4. References       — "Get invoices" + an inline allocation list (full reconcile here)
//   5. FX/deduction chips + status pills + one-click reconcile
//
// All colour comes from desk CSS variables (the tokens frappe-ui exposes in the desk), so
// it matches frappe-ui and respects dark mode automatically.
// ─────────────────────────────────────────────────────────────────────────────

frappe.provide("erpnext.dokos");

// @dokos: a bespoke, simplified, multi-step entry form for Payment Entry, rendered into
// the `pe_ux_html` field of the front "Overview" tab. It is a PARALLEL UI — the native
// fields stay untouched in the Details/Taxes/More Information/Subscription tabs. The
// wizard builds its own controls with `frappe.ui.form.make_control(...)` (reusing each
// native field's df + registered get_query for consistent filters) and writes back via
// `frm.set_value`, so every native cascade (accounts, currency, party balance, allocation)
// still fires. One instance is cached on `frm._pe_ux`; field/child events drive a light
// `sync()` that refreshes values in place (skipping the focused input) so typing is never
// interrupted. Modelled on conectt's AssignmentRuleWizard.
erpnext.dokos.PaymentEntryWizard = class PaymentEntryWizard {
	static get EPS() {
		return 0.005;
	}

	// Small inline icons for the payment-type cards (self-contained, currentColor).
	static get TYPE_ICONS() {
		return {
			Receive: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M5 21h14"/></svg>`,
			Pay: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 21V9"/><path d="M7 14l5-5 5 5"/><path d="M5 3h14"/></svg>`,
			"Internal Transfer": `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 4L3 8l4 4"/><path d="M3 8h14"/><path d="M17 20l4-4-4-4"/><path d="M21 16H7"/></svg>`,
		};
	}

	constructor(frm) {
		this.frm = frm;
		this.current_step = 0;
		this._scheduled = null;
		this._last_type = null;
		this._refs_count = -1;
		this._derive_amount = false;
		this.controls = {};
		this._ref_controls = [];
	}

	// Steps are dynamic: Internal Transfer has no party.
	get steps() {
		const internal = this.frm.doc.payment_type === "Internal Transfer";
		// Internal Transfer has no party/invoices to pick — keep amount before the
		// reference step. For Receive/Pay, invoices come before amount so the user can
		// select invoices first and let the amount be derived from the selection.
		if (internal) {
			return [
				{ key: "payment", label: () => __("Payment") },
				{ key: "amount", label: () => __("Amount") },
				{ key: "allocate", label: () => __("Reference") },
			];
		}
		return [
			{ key: "payment", label: () => __("Payment") },
			{ key: "party", label: () => __("Party") },
			{ key: "allocate", label: () => __("Invoices") },
			{ key: "amount", label: () => __("Amount & review") },
		];
	}

	step_index(key) {
		return this.steps.findIndex((s) => s.key === key);
	}

	// The wizard is a full editing UI only on a draft. Once the Payment Entry is submitted
	// or cancelled (docstatus !== 0) every input, card and row action becomes read-only —
	// the balance bar, reconcile pill and step navigation stay live for review.
	is_readonly() {
		return this.frm.doc.docstatus !== 0;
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
		if (!this.$shell || !this.$shell.parent().length || this.frm.doc.payment_type !== this._last_type) {
			this.render();
		} else {
			this.sync();
		}
	}

	host() {
		const field = this.frm.get_field("pe_ux_html");
		if (!field || !field.$wrapper) return null;
		return field.$wrapper;
	}

	// Full redraw. Triggered on first paint, payment_type change, and step change — never
	// from typing, so rebuilding controls here can't steal focus.
	render() {
		try {
			const $host = this.host();
			if (!$host) return;
			this._last_type = this.frm.doc.payment_type;
			this.clamp_step();
			this.controls = {};
			this._refs_count = -1;
			$host.empty();
			this.$shell = $('<div class="pe-wiz"></div>').appendTo($host);
			this.$balance = $('<div class="pe-wiz-balance"></div>').appendTo(this.$shell);
			this.render_nav();
			this.$content = $('<div class="pe-wiz-content"></div>').appendTo(this.$shell);
			this.render_step();
			this.render_footer();
			this.refresh_balance();
		} catch (e) {
			console.error("[payment_entry_wizard] render failed", e); // eslint-disable-line no-console
		}
	}

	// Light update: refresh control values (skip the focused one) + the live widgets.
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
			this.refresh_balance();
			// The party-type cards are only rebuilt on a full render, but selecting a party
			// type takes this light sync() path — re-toggle the highlight so the blue border
			// follows the selected type instead of staying on the default.
			if (this.steps[this.current_step].key === "party" && this.$content) {
				this.$content.find(".pe-card[data-party-type]").each((i, el) => {
					$(el).toggleClass(
						"is-selected",
						$(el).attr("data-party-type") === this.frm.doc.party_type
					);
				});
			}
			if (this.steps[this.current_step].key === "allocate") this.refresh_refs_if_changed();
			this.update_nav_state();
		} catch (e) {
			console.error("[payment_entry_wizard] sync failed", e); // eslint-disable-line no-console
		}
	}

	clamp_step() {
		const n = this.steps.length;
		this.current_step = Math.max(0, Math.min(n - 1, this.current_step));
	}

	go_to_step(idx) {
		const n = this.steps.length;
		this.current_step = Math.max(0, Math.min(n - 1, idx));
		this.render();
	}

	// ── chrome ───────────────────────────────────────────────────────────────────
	render_nav() {
		const steps = this.steps;
		const $nav = $('<nav class="pe-wiz-nav" aria-label="' + __("Payment steps") + '"></nav>');
		steps.forEach((step, idx) => {
			const $item = $(`
				<button type="button" class="pe-wiz-step ${idx === this.current_step ? "is-active" : ""} ${
				idx < this.current_step ? "is-done" : ""
			}">
					<span class="pe-wiz-circle">${idx < this.current_step ? frappe.utils.icon("tick", "xs") : idx + 1}</span>
					<span class="pe-wiz-step-label">${step.label()}</span>
				</button>
			`);
			$item.on("click", () => this.go_to_step(idx));
			$nav.append($item);
			if (idx < steps.length - 1) $nav.append('<span class="pe-wiz-sep"></span>');
		});
		this.$nav = $nav;
		this.$shell.append($nav);
	}

	update_nav_state() {
		if (!this.$nav) return;
		this.$nav.find(".pe-wiz-step").each((idx, el) => {
			$(el)
				.toggleClass("is-active", idx === this.current_step)
				.toggleClass("is-done", idx < this.current_step);
		});
	}

	render_footer() {
		const $footer = $('<div class="pe-wiz-footer"></div>');
		const steps = this.steps;
		const last = this.current_step === steps.length - 1;

		if (this.current_step > 0) {
			const $back = $(
				`<button type="button" class="btn btn-default btn-sm">${frappe.utils.icon("left", "xs")} ${__(
					"Back"
				)}</button>`
			);
			$back.on("click", () => this.go_to_step(this.current_step - 1));
			$footer.append($back);
		}

		$footer.append('<div class="pe-wiz-spacer"></div>');

		if (!last) {
			const $next = $(
				`<button type="button" class="btn btn-primary btn-sm">${__("Next")} ${frappe.utils.icon(
					"right",
					"xs"
				)}</button>`
			);
			$next.on("click", () => this.go_to_step(this.current_step + 1));
			$footer.append($next);
		} else if (this.frm.doc.docstatus === 0) {
			const $save = $(
				`<button type="button" class="btn btn-default btn-sm">${__("Save draft")}</button>`
			);
			$save.on("click", () => this.frm.save());
			const $submit = $(
				`<button type="button" class="btn btn-primary btn-sm">${__("Submit payment")}</button>`
			);
			$submit.on("click", () => this.frm.savesubmit());
			$footer.append($save, $submit);
		}
		this.$shell.append($footer);
	}

	// ── step content ─────────────────────────────────────────────────────────────
	render_step() {
		this.$content.empty();
		const key = this.steps[this.current_step].key;
		({
			payment: () => this.step_payment(),
			party: () => this.step_party(),
			amount: () => this.step_amount(),
			allocate: () => this.step_allocate(),
		}[key]());
	}

	step_payment() {
		this.header(__("How are you paying?"), __("Pick the kind of payment, then the basics."));

		const ro = this.is_readonly();
		const $cards = $('<div class="pe-cards"></div>').appendTo(this.$content);
		["Receive", "Pay", "Internal Transfer"].forEach((type) => {
			const labels = {
				Receive: __("Receive"),
				Pay: __("Pay"),
				"Internal Transfer": __("Internal transfer"),
			};
			const $card = $(`
				<button type="button" class="pe-card ${this.frm.doc.payment_type === type ? "is-selected" : ""}">
					<span class="pe-card-icon">${PaymentEntryWizard.TYPE_ICONS[type]}</span>
					<span class="pe-card-name">${labels[type]}</span>
				</button>
			`);
			if (ro) {
				$card.prop("disabled", true).addClass("is-disabled");
			} else {
				$card.on("click", () => this.frm.set_value("payment_type", type));
			}
			$cards.append($card);
		});

		this.make_field("company", { label: __("Company") });
		this.make_field("posting_date", { label: __("Date") });
		this.make_field("mode_of_payment", { label: __("Mode of payment") });
	}

	step_party() {
		const receive = this.frm.doc.payment_type === "Receive";
		this.header(
			receive ? __("Who are you receiving from?") : __("Who are you paying?"),
			__("Choose the party type, then the party.")
		);

		// All party types the company supports (same source the native party_type query
		// uses), not just Customer/Supplier.
		const ro = this.is_readonly();
		const party_types = Object.keys(frappe.boot.party_account_types || {});
		if (party_types.length) {
			const $cards = $('<div class="pe-cards pe-cards-sm"></div>').appendTo(this.$content);
			party_types.forEach((pt) => {
				const $card = $(
					`<button type="button" class="pe-card ${
						this.frm.doc.party_type === pt ? "is-selected" : ""
					}" data-party-type="${this.esc(pt)}"><span class="pe-card-name">${__(pt)}</span></button>`
				);
				if (ro) {
					$card.prop("disabled", true).addClass("is-disabled");
				} else {
					$card.on("click", () => this.frm.set_value("party_type", pt));
				}
				$cards.append($card);
			});
		} else {
			this.make_field("party_type", { label: __("Party type") });
		}

		this.make_field("party", { label: __("Party") });

		if (this.frm.doc.party_name) {
			$(
				`<div class="pe-hint">${frappe.utils.icon("users", "xs")} ${this.esc(
					this.frm.doc.party_name
				)}</div>`
			).appendTo(this.$content);
		}
	}

	step_amount() {
		this.header(__("How much?"), __("The accounts are filled in for you — adjust if needed."));

		this.make_field("paid_from", { label: __("Paid from") });
		this.make_field("paid_to", { label: __("Paid to") });

		this.make_field("paid_amount", { label: __("Amount"), control_class: "pe-amount" });

		// Multi-currency: surface the received amount + rate so nothing looks "lost".
		if (
			this.frm.doc.paid_from_account_currency &&
			this.frm.doc.paid_to_account_currency &&
			this.frm.doc.paid_from_account_currency !== this.frm.doc.paid_to_account_currency
		) {
			this.make_field("target_exchange_rate", { label: __("Exchange rate") });
			this.make_field("received_amount", { label: __("Received amount") });
		}
	}

	step_allocate() {
		this.header(__("Allocate & review"), __("Match this payment to invoices, then confirm."));

		if (["Receive", "Pay"].includes(this.frm.doc.payment_type) && this.frm.doc.party) {
			this.render_references_strip(this.$content);
			this.$refs = $('<div class="pe-refs"></div>').appendTo(this.$content);
			this.refresh_refs();
		}

		this.make_field("reference_no", { label: __("Reference number") });
		this.make_field("reference_date", { label: __("Reference date") });
	}

	// Inline allocation list. Rebuilt only when the row count changes, so editing an
	// allocation amount mid-typing is never interrupted (the balance bar still updates).
	refresh_refs_if_changed() {
		const count = (this.frm.doc.references || []).length;
		if (count !== this._refs_count) this.refresh_refs();
	}

	refresh_refs() {
		if (!this.$refs) return;
		const rows = this.frm.doc.references || [];
		this._refs_count = rows.length;

		// After a "Get invoices/orders" fetch, derive the payment amount from the selection:
		// allocate each reference to its full outstanding and set the paid/received amount to
		// the total, so the user picks invoices first and the amount follows (adjustable on
		// the Amount step). Only kicks in when the amount hasn't been set yet.
		if (this._derive_amount && rows.length) {
			this._derive_amount = false;
			const field = this.frm.doc.payment_type === "Pay" ? "received_amount" : "paid_amount";
			if (!flt(this.frm.doc[field])) {
				rows.forEach((r) => {
					if (!flt(r.allocated_amount)) r.allocated_amount = flt(r.outstanding_amount);
				});
				const total = rows.reduce((s, r) => s + flt(r.allocated_amount), 0);
				this.frm.set_value(field, Math.abs(total));
				this.frm.events.set_total_allocated_amount(this.frm);
			}
		}

		const ro = this.is_readonly();
		this._ref_controls = [];
		this.$refs.empty();
		if (!rows.length) {
			this.$refs.html(`<div class="pe-empty">${__("No invoices selected yet.")}</div>`);
			return;
		}
		rows.forEach((row) => {
			const $row = $(`
				<div class="pe-ref-item">
					<span class="pe-ref-name">${this.esc(row.reference_name || row.reference_doctype)}</span>
					<span class="pe-ref-out">${this.fmt(row.outstanding_amount)}</span>
					<div class="pe-ref-alloc"></div>
					${
						ro
							? ""
							: `<button type="button" class="pe-ref-rm" title="${__(
									"Remove"
							  )}">${frappe.utils.icon("close", "xs")}</button>`
					}
				</div>
			`);
			// A real Frappe Currency control bound to the child row (conectt-style), matching
			// the rest of the wizard's fields. Currency resolves via a transient prop so the
			// input formats in the party currency like the outstanding figure beside it.
			row.__pe_alloc_currency = this.party_currency();
			const ctrl = frappe.ui.form.make_control({
				df: {
					fieldtype: "Currency",
					fieldname: "allocated_amount",
					label: "",
					options: "__pe_alloc_currency",
					read_only: ro ? 1 : 0,
				},
				parent: $row.find(".pe-ref-alloc").get(0),
				doc: row,
				render_input: true,
			});
			ctrl.set_input(flt(row.allocated_amount));
			if (ctrl.$input) {
				ctrl.$input.attr("aria-label", __("Allocated"));
				if (!ro) {
					ctrl.$input.on("change", () => {
						frappe.model.set_value(
							row.doctype,
							row.name,
							"allocated_amount",
							flt(ctrl.get_value())
						);
					});
				}
			}
			this._ref_controls.push(ctrl);
			if (!ro) {
				$row.find(".pe-ref-rm").on("click", () => {
					const refs = this.frm.doc.references || [];
					const idx = refs.indexOf(row);
					if (idx > -1) refs.splice(idx, 1);
					this.frm.refresh_field("references");
					this.frm.events.set_total_allocated_amount(this.frm);
					this.refresh_refs();
				});
			}
			this.$refs.append($row);
		});
	}

	// ── small builders ───────────────────────────────────────────────────────────
	header(title, subtitle) {
		$(`
			<div class="pe-wiz-head">
				<h4 class="pe-wiz-title">${this.esc(title)}</h4>
				${subtitle ? `<p class="pe-wiz-sub">${this.esc(subtitle)}</p>` : ""}
			</div>
		`).appendTo(this.$content);
	}

	// Build a control bound to a real field, reusing the native df + registered get_query
	// so filters/options stay identical to the standard form. Writes back via set_value.
	make_field(fieldname, opts = {}) {
		const native = this.frm.fields_dict[fieldname];
		if (!native) return null;
		const ndf = native.df;

		const $row = $('<div class="pe-field"></div>').appendTo(this.$content);
		$(
			`<label class="pe-field-label">${this.esc(opts.label || __(ndf.label || fieldname))}</label>`
		).appendTo($row);
		const $control = $(`<div class="pe-field-control ${opts.control_class || ""}"></div>`).appendTo($row);

		const ro = this.is_readonly();
		const df = {
			fieldtype: ndf.fieldtype,
			fieldname: fieldname,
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

		// On a submitted/cancelled doc the field is display-only — don't wire write-back.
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

	// ── balance bar (reused) ───────────────────────────────────────────────────────
	refresh_balance() {
		if (!this.$balance) return;
		this.$balance.empty();
		this.render_balance_bar(this.$balance);
	}

	// ── helpers (shared with the balance bar) ─────────────────────────────────────
	party_currency() {
		const { doc } = this.frm;
		if (doc.payment_type === "Receive") {
			return doc.paid_from_account_currency || doc.paid_to_account_currency;
		}
		return doc.paid_to_account_currency || doc.paid_from_account_currency;
	}

	fmt(value) {
		return format_currency(flt(value), this.party_currency());
	}

	esc(value) {
		return frappe.utils.escape_html(String(value == null ? "" : value));
	}

	pct(part, whole) {
		if (!whole) return 0;
		return Math.max(0, Math.min(100, (flt(part) / flt(whole)) * 100));
	}

	deduction_breakdown() {
		const rows = this.frm.doc.deductions || [];
		let fx = 0;
		let other = 0;
		const chips = [];
		for (const row of rows) {
			const amount = flt(row.amount);
			if (!amount) continue;
			if (row.is_exchange_gain_loss) {
				fx += amount;
				chips.push({ kind: "fx", amount, label: __("kept as exchange gain/loss") });
			} else {
				other += amount;
				const account = (row.account || "").split(" - ")[0] || __("Deduction");
				chips.push({ kind: "deduction", amount, label: this.esc(account) });
			}
		}
		return { fx, other, total: fx + other, chips };
	}

	balance_figures() {
		const { doc } = this.frm;
		const allocated = flt(doc.total_allocated_amount);
		const unallocated = flt(doc.unallocated_amount);
		const { fx, other, total: deductions, chips } = this.deduction_breakdown();
		const explained = deductions;
		const envelope = allocated + Math.abs(unallocated) + explained;
		const headline = flt(doc.payment_type === "Pay" ? doc.received_amount : doc.paid_amount);
		return {
			allocated,
			unallocated,
			explained,
			fx,
			other,
			chips,
			envelope,
			headline,
			balanced: Math.abs(unallocated) < PaymentEntryWizard.EPS,
		};
	}

	// @dokos: the shared status → theme map (erpnext.dokos.ui, bundled in erpnext.bundle.js), so
	// the wizard's pills colour a status exactly like every other Dokos component.
	status_theme(status, docstatus) {
		return erpnext.dokos.ui.status_theme(status || (docstatus === 1 ? "Submitted" : "Draft"));
	}

	reconcile() {
		frappe
			.xcall("erpnext.accounts.doctype.payment_entry.payment_entry.set_payment_entry_as_reconciled", {
				payment_entry: this.frm.doc.name,
			})
			.then(() => {
				this.frm.reload_doc();
				frappe.show_alert({ message: __("Entry set as reconciled"), indicator: "green" });
			});
	}

	render_balance_bar($host) {
		const frm = this.frm;
		if (!frm.doc.party || !["Receive", "Pay"].includes(frm.doc.payment_type)) return;
		const f = this.balance_figures();
		if (!f.envelope && !f.headline) return;

		const EPS = PaymentEntryWizard.EPS;
		// @dokos: doc.status is a raw Select value — keep the English value for the shared status
		// map and translate only the label (in the Payment Entry context, falling back to the
		// plain msgid), so the pill never shows the raw "Unreconciled" next to French chrome.
		const status_value = frm.doc.status || (frm.doc.docstatus === 1 ? "Submitted" : "Draft");
		const status = __(status_value, null, "Payment Entry");
		const status_theme = this.status_theme(frm.doc.status, frm.doc.docstatus);

		// @dokos: an action, not a status — a small subtle button (as on develop), so it does not
		// read as a third pill next to the status and the balance verdict
		const reconcile_pill =
			frm.doc.docstatus === 1 && flt(frm.doc.unreconciled_amount) > 0
				? erpnext.dokos.ui.button.html({
						label: __("Unreconciled {0} — reconcile", [this.fmt(frm.doc.unreconciled_amount)]),
						size: "xs",
						icon_left: "check",
						title: __("Mark this payment as reconciled"),
						css_class: "pe-reconcile",
				  })
				: "";

		const party_label = frm.doc.payment_type === "Receive" ? __("Receive from") : __("Pay to");

		const segments = [
			f.allocated > EPS
				? `<div class="pe-seg pe-seg-allocated" data-jump="1" style="flex-basis:${this.pct(
						f.allocated,
						f.envelope
				  )}%" title="${__("Allocated to invoices")}"></div>`
				: "",
			f.explained > EPS
				? `<div class="pe-seg pe-seg-explained" data-jump="1" style="flex-basis:${this.pct(
						f.explained,
						f.envelope
				  )}%" title="${__("FX & deductions")}"></div>`
				: "",
			Math.abs(f.unallocated) > EPS
				? `<div class="pe-seg pe-seg-unallocated" data-jump="1" style="flex-basis:${this.pct(
						Math.abs(f.unallocated),
						f.envelope
				  )}%" title="${__("Unallocated")}"></div>`
				: "",
		].join("");

		const legend = [
			`<button type="button" class="pe-key pe-key-allocated" data-jump="1"><span class="pe-dot"></span>${__(
				"Allocated"
			)} <b>${this.fmt(f.allocated)}</b></button>`,
			Math.abs(f.unallocated) > EPS || f.balanced
				? `<button type="button" class="pe-key pe-key-unallocated" data-jump="1"><span class="pe-dot"></span>${__(
						"Unallocated"
				  )} <b>${this.fmt(f.unallocated)}</b></button>`
				: "",
			f.explained > EPS
				? `<button type="button" class="pe-key pe-key-explained" data-jump="1"><span class="pe-dot"></span>${__(
						"FX / deductions"
				  )} <b>${this.fmt(f.explained)}</b></button>`
				: "",
		].join("");

		// @dokos: the balance verdict is a pill coloured by the shared map (Balanced → green with a
		// check, Unbalanced → red), never bare coloured text.
		const status_word = erpnext.dokos.ui.pill.html({
			label: f.balanced ? __("Balanced") : __("Unbalanced"),
			theme: erpnext.dokos.ui.status_theme(f.balanced ? "Balanced" : "Unbalanced"),
			icon: f.balanced ? "circle-check" : "triangle-alert",
		});

		const chips = f.chips.length
			? `<div class="pe-chips">${f.chips
					.map(
						(c) =>
							`<span class="pe-chip pe-chip-${c.kind}">${this.fmt(c.amount)} · ${
								c.label
							}</span>`
					)
					.join("")}</div>`
			: "";

		const $bar = $(`
			<section class="pe-balance ${f.balanced ? "is-balanced" : "is-unbalanced"}">
				<header class="pe-balance-head">
					<div class="pe-balance-title">
						<span class="pe-eyebrow">${party_label}</span>
						<span class="pe-party">${this.esc(frm.doc.party_name || frm.doc.party)}</span>
						<span class="pe-paid">${this.fmt(f.headline)}</span>
					</div>
					<div class="pe-balance-meta">
						${erpnext.dokos.ui.pill.html({ label: status, theme: status_theme })}
						${reconcile_pill}
						${status_word}
					</div>
				</header>
				<div class="pe-bar" role="img" aria-label="${__("Payment allocation")}">${segments}</div>
				<div class="pe-legend">${legend}</div>
				${chips}
			</section>
		`);

		// Any allocation figure jumps to the Allocate step.
		$bar.on("click", "[data-jump]", () => this.go_to_step(this.step_index("allocate")));
		$bar.find(".pe-reconcile").on("click", () => this.reconcile());

		$host.append($bar);
	}

	// References command-strip: discoverable "get & allocate" + a one-line summary.
	render_references_strip($host) {
		const frm = this.frm;
		if (frm.doc.docstatus !== 0) return;

		const rows = frm.doc.references || [];
		const outstanding = rows.reduce((s, r) => s + flt(r.outstanding_amount), 0);
		const allocated = rows.reduce((s, r) => s + flt(r.allocated_amount), 0);

		const cta = `<button type="button" class="btn btn-primary btn-sm pe-get-invoices">
				${frappe.utils.icon("download", "xs")} ${__("Get invoices")}
			</button>`;

		const body = rows.length
			? `<div class="pe-ref-summary">
					<span>${__("{0} selected", [rows.length])}</span>
					<span class="pe-ref-dot">·</span>
					<span>${__("Outstanding")} <b>${this.fmt(outstanding)}</b></span>
					<span class="pe-ref-dot">·</span>
					<span>${__("Allocated")} <b>${this.fmt(allocated)}</b></span>
				</div>`
			: `<div class="pe-ref-empty">${__("No invoices selected yet.")}</div>`;

		const $strip = $(`
			<div class="pe-ref-strip ${rows.length ? "has-rows" : "is-empty"}">
				${body}
				<div class="pe-ref-actions">
					${cta}
					${
						frm.doc.party_type === "Customer" || frm.doc.party_type === "Supplier"
							? `<button type="button" class="btn btn-default btn-sm pe-get-orders">${__(
									"Get orders"
							  )}</button>`
							: ""
					}
				</div>
			</div>
		`);

		$strip.find(".pe-get-invoices").on("click", () => this.get_invoices(false));
		$strip.find(".pe-get-orders").on("click", () => this.get_invoices(true));

		$host.append($strip);
	}

	// Fetch outstanding invoices/orders and flag the next refs refresh to derive the payment
	// amount from the selection (see refresh_refs). Lets the user pick invoices first.
	get_invoices(orders = false) {
		this._derive_amount = true;
		const ev = orders ? "get_outstanding_orders" : "get_outstanding_invoices";
		this.frm.events[ev](this.frm);
	}
};

// These handlers MERGE with the upstream Payment Entry events above. The wizard is
// instantiated lazily on `refresh` and cached on `frm._pe_ux`; `onload_post_render`
// guarantees a paint once fields exist, and the figure/child events drive the light
// in-place sync so the wizard and the native form stay consistent both ways.
frappe.ui.form.on("Payment Entry", {
	refresh: function (frm) {
		frm._pe_ux = frm._pe_ux || new erpnext.dokos.PaymentEntryWizard(frm);
		frm._pe_ux.refresh();
	},
	onload_post_render: function (frm) {
		if (frm._pe_ux) frm._pe_ux.schedule_render();
	},
	payment_type: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	party_type: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	party: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	party_name: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	paid_from: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	paid_to: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	paid_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	received_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	unallocated_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	total_allocated_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
});

// Re-render when allocation rows change so the bar + list stay live.
frappe.ui.form.on("Payment Entry Reference", {
	allocated_amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	references_add: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	references_remove: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
});

frappe.ui.form.on("Payment Entry Deduction", {
	amount: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
	deductions_remove: (frm) => frm._pe_ux && frm._pe_ux.schedule_render(),
});
