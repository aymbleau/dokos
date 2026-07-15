frappe.ui.form.on("Payment Request", {
	setup(frm) {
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
	},
});

frappe.ui.form.on("Payment Request", "onload", function (frm, dt, dn) {
	if (frm.doc.reference_doctype) {
		frappe.call({
			method: "erpnext.accounts.doctype.payment_request.payment_request.get_print_format_list",
			args: { ref_doctype: frm.doc.reference_doctype },
			callback: function (r) {
				set_field_options("print_format", r.message["print_format"]);
			},
		});
	}
});

frappe.ui.form.on("Payment Request", "refresh", function (frm) {
	if (frm.doc.status == "Failed") {
		frm.set_intro(__("Failure: {0}", [frm.doc.failed_reason]), "red");
	}

	let sending_email = false;

	if (
		frm.doc.payment_request_type == "Inward" &&
		frm.doc.payment_channel !== "Phone" &&
		!["Initiated", "Paid"].includes(frm.doc.status) &&
		!frm.doc.__islocal &&
		frm.doc.docstatus == 1
	) {
		frm.add_custom_button(__("Resend Payment Email"), function () {
			if (sending_email) {
				frappe.show_alert({ message: __("Sending Email"), indicator: "blue" });
				return;
			}
			sending_email = true;
			frappe.show_alert({ message: __("Sending Email"), indicator: "blue" });
			frm.call("resend_payment_email").then((r) => {
				const msg = !r.exc ? __("Email Sent") : __("Email couldn't be sent.");
				frappe.show_alert({ message: msg, indicator: !r.exc ? "green" : "red" });
				sending_email = false;
			});
		}
	},
	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.payment_key) {
			frm.web_link && frm.web_link.remove();
			frm.add_web_link(`/payments?link=${frm.doc.payment_key}`, __("See payment link"));
		}

		if (frm.doc.status == "Failed" && frm.doc.failed_reason) {
			frm.set_intro(__("Failure: {0}", [frm.doc.failed_reason]), "red");
		}

		if (
			frm.doc.payment_request_type == "Outward" &&
			["Initiated", "Partially Paid"].includes(frm.doc.status)
		) {
			frm.add_custom_button(__("Create Payment Entry"), function () {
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
			}).addClass("btn-primary");
		}

		if (
			frm.doc.status !== "Paid" &&
			frm.doc.docstatus == 1 &&
			frm.doc.message &&
			!frm.doc.mute_email &&
			frm.doc.email_to
		) {
			frm.add_custom_button(
				__("Resend Payment Email"),
				function () {
					frappe.call({
						method: "erpnext.accounts.doctype.payment_request.payment_request.resend_payment_email",
						args: { docname: frm.doc.name },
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
				frappe
					.call({
						method: "process_payment_immediately",
						doc: frm.doc,
					})
					.then((r) => {
						frm.reload_doc();
						frappe.show_alert({
							message: __("Payment successfully initialized"),
							indicator: "green",
						});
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

					if (!frappe.utils.is_html(signature)) {
						signature = signature.replace(/\n/g, "<br>");
					}

					if (r.message && signature && r.message.includes(signature)) {
						signature = "";
					}

					const content = (r.message || "") + (signature ? "<br>" + signature : "");

					frm.set_value("subject", r.subject);
					frm.set_value("message", content);
				});
		}
	},
	get_reference_amount(frm) {
		if (frm.doc.reference_doctype && frm.doc.reference_name) {
			frappe
				.xcall("erpnext.accounts.doctype.payment_request.payment_request.get_reference_amount", {
					doctype: frm.doc.reference_doctype,
					docname: frm.doc.reference_name,
				})
				.then((r) => {
					r && frm.set_value("grand_total", r);
					frm.refresh_fields("grand_total");
				});
		}
	},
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
