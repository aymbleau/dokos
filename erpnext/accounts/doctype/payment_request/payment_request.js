frappe.ui.form.on("Payment Request", {
	setup(frm) {
		// @dokos: restrict references to the doctypes dokos can request a payment for
		frm.set_query("reference_doctype", function () {
			return {
				filters: {
					name: ["in", ["Sales Order", "Sales Invoice", "Subscription", "Purchase Invoice"]],
				},
			};
		});

		frm.set_query("party_type", function () {
			return {
				query: "erpnext.setup.doctype.party_type.party_type.get_party_type",
			};
		});

		frm.set_query("payment_gateway_account", function () {
			return {
				filters: {
					company: frm.doc.company,
				},
			};
		});

		frm.set_query("bank_account", function () {
			return {
				query: "erpnext.accounts.doctype.payment_request.payment_request.get_bank_account_query",
				filters: {
					company: frm.doc.company,
					party_type: frm.doc.party_type,
					party: frm.doc.party,
				},
			};
		});
	},
	onload(frm) {
		if (frm.doc.reference_doctype) {
			frappe.call({
				method: "erpnext.accounts.doctype.payment_request.payment_request.get_print_format_list",
				args: { ref_doctype: frm.doc.reference_doctype },
				callback: function (r) {
					set_field_options("print_format", r.message["print_format"]);
				},
			});
		}
	},
	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.payment_key) {
			frm.web_link && frm.web_link.remove();
			frm.add_web_link(`/payments?link=${frm.doc.payment_key}`, __("See payment link"));
		}

frappe.ui.form.on("Payment Request", "onload", function (frm, dt, dn) {
	if (frm.doc.reference_doctype) {
		frappe.call({
			method: "erpnext.accounts.doctype.payment_request.payment_request.get_print_format_list",
			type: "GET",
			args: { ref_doctype: frm.doc.reference_doctype },
			callback: function (r) {
				set_field_options("print_format", r.message["print_format"]);
			},
		});
	}
});

		if (
			frm.doc.payment_request_type == "Outward" &&
			["Initiated", "Partially Paid"].includes(frm.doc.status)
		) {
			frm.add_custom_button(
				__("Create Payment Entry"),
				function () {
					frappe.call({
						method: "erpnext.accounts.doctype.payment_request.payment_request.make_payment_entry",
						args: { docname: frm.doc.name },
						freeze: true,
						callback: function (r) {
							if (!r.exc) {
								var doc = frappe.model.sync(r.message);
								frappe.set_route("Form", r.message.doctype, r.message.name);
							}
						},
					});
				},
				null,
				"primary"
			);
		}

		// @dokos: keep the dokos email preconditions (a rendered message and a recipient) on top
		// of the conditions `PaymentRequest.resend_payment_email` now enforces server-side, so
		// the button only shows when the call can actually succeed.
		if (
			frm.doc.payment_request_type == "Inward" &&
			frm.doc.payment_channel !== "Phone" &&
			!["Initiated", "Paid"].includes(frm.doc.status) &&
			!frm.doc.__islocal &&
			frm.doc.docstatus == 1 &&
			frm.doc.message &&
			!frm.doc.mute_email &&
			frm.doc.email_to
		) {
			frm.add_custom_button(
				__("Resend Payment Email"),
				function () {
					frm.call({
						method: "resend_payment_email",
						doc: frm.doc,
						freeze: true,
						freeze_message: __("Sending"),
						callback: function (r) {
							if (!r.exc) {
								frappe.msgprint(__("Message Sent"));
							}
						},
					});
				},
				__("Actions")
			);
		}

		if (["Requested", "Pending", "Initiated"].includes(frm.doc.status)) {
			if (!frm.doc.payment_gateway_account) {
				frm.add_custom_button(
					__("Create Payment Entry"),
					function () {
						frappe.call({
							method: "erpnext.accounts.doctype.payment_request.payment_request.make_payment_entry",
							args: { docname: frm.doc.name },
							freeze: true,
							callback: function (r) {
								if (!r.exc) {
									const doc = frappe.model.sync(r.message);
									frappe.set_route("Form", doc[0].doctype, doc[0].name);
								}
							},
						});
					},
					__("Actions")
				);
			}

			if (!frm.doc.transaction_reference && frm.doc.payment_gateway) {
				frappe
					.xcall(
						"erpnext.accounts.doctype.payment_request.payment_request.check_if_immediate_payment_is_autorized",
						{
							payment_request: frm.doc.name,
						}
					)
					.then((r) => {
						if (r) {
							frm.trigger("process_payment_immediately");
						}
					});
			}
		}

		if (frm.doc.docstatus === 1 && ["Requested", "Pending"].includes(frm.doc.status)) {
			frm.add_custom_button(
				__("Set as completed"),
				function () {
					frappe
						.xcall(
							"erpnext.accounts.doctype.payment_request.payment_request.make_status_as_completed",
							{ name: frm.doc.name }
						)
						.then((r) => {
							frm.reload_doc();
						});
				},
				__("Actions")
			);

			frm.add_custom_button(
				__("Set as Paid"),
				function () {
					frappe
						.call({
							method: "set_as_paid",
							doc: frm.doc,
						})
						.then((r) => {
							if (!r.exc) {
								frm.reload_doc();
							} else {
								frappe.show_alert({
									message: __(
										"An error occured during the payment flow. Please create the payment and the invoice manually."
									),
									indicator: "red",
								});
							}
						});
				},
				__("Actions")
			);
		}
	},
	process_payment_immediately(frm) {
		frm.add_custom_button(
			__("Process payment immediately"),
			function () {
				frappe.call({
					method: "erpnext.accounts.doctype.payment_request.payment_request.make_payment_entry",
					type: "GET",
					args: { docname: frm.doc.name },
					freeze: true,
					callback: function (r) {
						if (!r.exc) {
							var doc = frappe.model.sync(r.message);
							frappe.set_route("Form", r.message.doctype, r.message.name);
						}
					},
				});
			},
			__("Actions")
		);
	},
	reference_doctype(frm) {
		frm.trigger("get_reference_amount");
		if (frm.doc.reference_doctype == "Purchase Invoice") {
			frm.set_value("payment_request_type", "Outward");
		} else {
			frm.set_value("payment_request_type", "Inward");
		}
	},
	reference_name(frm) {
		frm.trigger("get_reference_amount");
	},
	email_template(frm) {
		if (frm.doc.email_template) {
			frappe
				.xcall("erpnext.accounts.doctype.payment_request.payment_request.get_message", {
					doc: JSON.stringify(frm.doc),
					template: frm.doc.email_template,
				})
				.then((r) => {
					let signature = frappe.boot.user.email_signature || "";

frappe.ui.form.on("Payment Request", "is_a_subscription", function (frm) {
	frm.toggle_reqd("payment_gateway_account", frm.doc.is_a_subscription);
	frm.toggle_reqd("subscription_plans", frm.doc.is_a_subscription);

	if (frm.doc.is_a_subscription && frm.doc.reference_doctype && frm.doc.reference_name) {
		frappe.call({
			method: "erpnext.accounts.doctype.payment_request.payment_request.get_subscription_details",
			type: "GET",
			args: { reference_doctype: frm.doc.reference_doctype, reference_name: frm.doc.reference_name },
			freeze: true,
			callback: function (data) {
				if (!data.exc) {
					frm.clear_table("subscription_plans");
					$.each(data.message || [], function (i, v) {
						var d = frappe.model.add_child(
							frm.doc,
							"Subscription Plan Detail",
							"subscription_plans"
						);
						d.qty = v.qty;
						d.plan = v.plan;
					});
					frm.refresh_field("subscription_plans");
				}
			},
		});
	}
});

frappe.ui.form.on("Payment Request", "calculate_total_amount_by_selected_rows", function (frm) {
	if (frm.doc.docstatus !== 0) {
		frappe.msgprint(__("Cannot fetch selected rows for submitted Payment Request"));
		return;
	}
	const selected = frm.get_selected()?.payment_reference || [];
	if (!selected.length) {
		frappe.throw(__("No rows selected"));
	}
	let total = 0;
	selected.forEach((name) => {
		const row = frm.doc.payment_reference.find((d) => d.name === name);
		if (row) {
			row.manually_selected = 1;

			total += row.amount;
		}
	});
	frm.doc.payment_reference.forEach((row) => {
		row.auto_selected = 0;
	});
	frm.set_value("grand_total", total);
	frm.refresh_field("grand_total");
	frm.save();
});
