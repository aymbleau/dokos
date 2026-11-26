// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: Payment Order form UX — progress strip, pre-flight checks and the bank actions of a
// submitted order (generate the SEPA file, download it, release it to the bank, cancel the
// release). Loaded after payment_order.js through `doctype_js` in hooks.py, so the upstream
// controller only keeps the "Get Payments from" flow.

frappe.provide("erpnext.dokos");

erpnext.dokos.payment_order = {
	STAGES: [
		{ key: "draft", label: __("Draft") },
		{ key: "submitted", label: __("Submitted") },
		{ key: "file_generated", label: __("File generated") },
		{ key: "released", label: __("Released") },
		{ key: "executed", label: __("Executed") },
	],
	ISSUE_COLORS: { error: "red", warning: "orange" },
	BANK_DETAILS_CODES: ["missing_iban", "missing_bank_account"],
	EXECUTION_STATUS_COLORS: {
		Ordered: "blue",
		Released: "orange",
		Executed: "green",
		Returned: "red",
	},

	refresh(frm) {
		frm.dashboard.clear_headline();
		if (frm.doc.docstatus === 2) {
			return;
		}
		if (frm.is_new()) {
			this.render_progress(frm, {
				stage: "draft",
				next_step: __("Add the invoices to pay with Get Payments from"),
			});
			return;
		}

		const modified = frm.doc.modified;
		frappe
			.xcall("erpnext.accounts.doctype.payment_order.payment_order.get_preflight", {
				name: frm.doc.name,
			})
			.then((preflight) => {
				// the form moved on (saved, reloaded, another order) while the call was running
				if (frm.doc.modified !== modified || frm.doc.docstatus === 2) {
					return;
				}
				frm.dashboard.clear_headline();
				this.render_progress(frm, preflight);
				this.render_checks(frm, preflight);
				if (frm.doc.docstatus === 1) {
					this.add_bank_buttons(frm, preflight);
				}
			});
	},

	render_progress(frm, preflight) {
		const current = this.STAGES.findIndex((stage) => stage.key === preflight.stage);
		const pills = this.STAGES.map((stage, index) => {
			let color = "gray";
			if (index < current || (index === current && stage.key === "executed")) {
				color = "green";
			} else if (index === current) {
				color = "blue";
			}
			const weight = index === current ? "font-weight: 600;" : "";
			return `<span class="indicator-pill no-indicator-dot ${color}" style="${weight}">${stage.label}</span>`;
		}).join(`<span class="text-muted" style="margin: 0 var(--margin-xs);">›</span>`);

		frm.dashboard.set_headline(
			`<div style="display: flex; flex-wrap: wrap; align-items: center; gap: var(--margin-xs);">
				${pills}
			</div>
			<div class="text-muted small" style="margin-top: var(--margin-sm);">
				${__("Next step")}: ${frappe.utils.escape_html(preflight.next_step || "")}
			</div>`,
			preflight.stage === "executed" ? "green" : "blue",
			true
		);
	},

	render_checks(frm, preflight) {
		const issues = preflight.issues || [];
		if (!["draft", "submitted", "file_generated"].includes(preflight.stage)) {
			return;
		}

		const $body = $("<div></div>");
		if (!issues.length) {
			$body.append(
				`<div class="text-muted"><span class="indicator-pill no-indicator-dot green">${__(
					"Ready"
				)}</span> ${__("No blocking issue found")}</div>`
			);
		}
		issues.forEach((issue) => {
			// the messages are built server side (translated, names already emboldened)
			const $issue = $(
				`<div style="display: flex; align-items: center; gap: var(--margin-sm); margin-bottom: var(--margin-xs);">
					<span class="indicator-pill no-indicator-dot ${this.ISSUE_COLORS[issue.level] || "gray"}">
						${issue.level === "error" ? __("Error") : __("Warning")}
					</span>
					<span class="issue-message" style="flex: 1;">${issue.message}</span>
				</div>`
			).appendTo($body);

			if (this.can_fix_bank_details(frm, issue)) {
				$(`<button class="btn btn-xs btn-default">${__("Add bank details")}</button>`)
					.appendTo($issue)
					.on("click", () => this.bank_details_dialog(frm, issue));
			}
			if (issue.code === "iban_changed" && issue.bank_account) {
				$(`<button class="btn btn-xs btn-default">${__("Confirm the new IBAN")}</button>`)
					.appendTo($issue)
					.on("click", () => this.confirm_iban_dialog(frm, issue));
			}
		});

		// two refreshes in a row both answer: keep one block
		frm.dashboard.parent.find(".payment-order-checks").remove();
		frm.dashboard.add_section($body, __("Checks"), "custom payment-order-checks");
		frm.dashboard.show();
	},

	can_fix_bank_details(frm, issue) {
		if (!this.BANK_DETAILS_CODES.includes(issue.code) || !issue.reference_row) {
			return false;
		}
		// a submitted order keeps its rows: only an existing account can get its IBAN
		return issue.code === "missing_iban" || frm.doc.docstatus === 0;
	},

	bank_details_dialog(frm, issue) {
		const row = (frm.doc.references || []).find((ref) => ref.idx === issue.reference_row);
		if (!row) {
			return;
		}
		const new_account = !row.bank_account;
		const dialog = new frappe.ui.Dialog({
			title: new_account
				? __("New bank account of {0}", [row.supplier])
				: __("Bank details of {0}", [row.bank_account]),
			fields: [
				{
					fieldname: "iban",
					fieldtype: "Data",
					options: "IBAN",
					label: __("IBAN"),
					reqd: 1,
				},
				{
					fieldname: "bic",
					fieldtype: "Data",
					label: __("BIC"),
				},
				{
					fieldname: "bank",
					fieldtype: "Link",
					options: "Bank",
					label: __("Bank"),
					reqd: new_account ? 1 : 0,
					hidden: new_account ? 0 : 1,
					description: __("The new account becomes the default bank account of the supplier"),
				},
			],
			primary_action_label: __("Save"),
			primary_action: (values) => {
				frappe
					.xcall(
						"erpnext.accounts.doctype.payment_order.payment_order.set_reference_bank_details",
						{
							payment_order: frm.doc.name,
							reference_row: row.name,
							iban: values.iban,
							bic: values.bic,
							bank: values.bank,
						}
					)
					.then(() => {
						dialog.hide();
						frappe.show_alert({ message: __("Bank details saved"), indicator: "green" });
						frm.reload_doc();
					});
			},
		});
		dialog.show();
	},

	// @dokos: a supplier IBAN changed in the last 30 days is confirmed with the supplier first
	async confirm_iban_dialog(frm, issue) {
		const iban = await frappe.db.get_value("Bank Account", issue.bank_account, "iban");
		const current = iban?.message?.iban;
		if (!current) {
			return;
		}
		const dialog = new frappe.ui.Dialog({
			title: __("Confirm the new IBAN of {0}", [issue.bank_account]),
			fields: [
				{
					fieldname: "intro",
					fieldtype: "HTML",
					options: `<p>${issue.message}</p><p>${__("New IBAN")}: <strong>${frappe.utils.escape_html(
						current
					)}</strong></p>`,
				},
				{
					fieldname: "called",
					fieldtype: "Check",
					label: __(
						"I called the supplier at a number I already had, not one given with the new details, and they confirmed this IBAN"
					),
				},
			],
			primary_action_label: __("Confirm"),
			primary_action: (values) => {
				if (!values.called) {
					frappe.msgprint(__("Call the supplier first, then tick the box"));
					return;
				}
				frappe
					.xcall("erpnext.accounts.doctype.payment_order.payment_order.confirm_iban", {
						bank_account: issue.bank_account,
						iban: current,
					})
					.then(() => {
						dialog.hide();
						frappe.show_alert({ message: __("IBAN confirmed"), indicator: "green" });
						frm.reload_doc();
					});
			},
		});
		dialog.show();
	},

	add_bank_buttons(frm, preflight) {
		const group = __("SEPA File");
		if (preflight.can_generate_file) {
			frm.add_custom_button(
				preflight.file_url ? __("Regenerate SEPA file") : __("Generate SEPA file"),
				() => this.generate_file(frm),
				preflight.file_url ? group : null
			);
		}
		if (preflight.file_url) {
			frm.add_custom_button(__("Download SEPA file"), () => window.open(preflight.file_url), group);
		}
		if (preflight.can_approve) {
			// @dokos: above the approval threshold, a Payment Approver (not the creator) approves first
			frm.add_custom_button(__("Approve"), () =>
				frappe
					.call({
						method: "erpnext.accounts.doctype.payment_order.payment_order.approve_payment_order",
						args: { name: frm.doc.name },
						freeze: true,
					})
					.then(() => frm.reload_doc())
			)
				.removeClass("btn-default")
				.addClass("btn-primary");
		}
		if (preflight.can_release) {
			const button = frm.add_custom_button(__("Release to bank"), () => this.release(frm, preflight));
			// the file comes first: release once it has been generated and checked
			if (preflight.stage === "file_generated") {
				button.removeClass("btn-default").addClass("btn-primary");
			}
		}
		if (preflight.can_cancel_release) {
			frm.add_custom_button(__("Cancel release"), () => this.cancel_release(frm));
		}

		// fallback without transit account: pay the invoices before the bank transaction arrives
		if (
			!preflight.transit_account &&
			["submitted", "file_generated"].includes(preflight.stage) &&
			["Payment Request", "Purchase Invoice"].includes(frm.doc.payment_order_type)
		) {
			frm.add_custom_button(
				__("Payment entries in batch"),
				() =>
					frappe.call({ method: "make_payments_in_batch", doc: frm.doc, freeze: true }).then(() => {
						frappe.show_alert({ indicator: "green", message: __("Payments created") });
						frm.reload_doc();
					}),
				__("Create")
			);
		}
	},

	generate_file(frm) {
		return frappe
			.call({
				method: "generate_sepa_file",
				doc: frm.doc,
				freeze: true,
				freeze_message: __("Generating the SEPA file..."),
			})
			.then(() => {
				frappe.show_alert({ indicator: "green", message: __("SEPA file generated") });
				frm.reload_doc();
			});
	},

	release(frm, preflight) {
		const lines = [
			__("Amount: {0}", [format_currency(preflight.total_amount, preflight.currency)]),
			__("Number of transfers: {0}", [preflight.number_of_transfers]),
			__("Execution date: {0}", [frappe.datetime.str_to_user(preflight.execution_date)]),
		];
		if (preflight.transit_account) {
			lines.push(
				__(
					"The payments will be posted to the transit account {0} and the invoices will be marked as paid.",
					[frappe.utils.escape_html(preflight.transit_account)]
				)
			);
		} else {
			lines.push(__("The payments will be booked when the bank transaction is reconciled."));
		}
		// @dokos: the release freezes the generated file as is (same message id); it is only rebuilt
		// when the order changed since it was generated
		lines.push(
			preflight.file_url
				? __(
						"The SEPA file already generated is frozen as is, unless the order changed since: a new version is then produced. Download the released file and upload it to your bank."
				  )
				: __(
						"The SEPA file is generated and frozen. Download the released file and upload it to your bank."
				  )
		);

		frappe.confirm(
			`<p>${__("Release this Payment Order to the bank?")}</p><ul>${lines
				.map((line) => `<li>${line}</li>`)
				.join("")}</ul>`,
			() =>
				frappe
					.call({
						method: "release_to_bank",
						doc: frm.doc,
						freeze: true,
						freeze_message: __("Releasing the order..."),
					})
					.then((r) => {
						const result = r.message || {};
						if (preflight.file_url && result.file_regenerated) {
							frappe.msgprint({
								title: __("New SEPA file version"),
								indicator: "orange",
								message: __(
									"The order changed since its SEPA file was generated: version {0} was produced and frozen. Download it and upload this version to your bank, not the previous one.",
									[result.file_version]
								),
							});
						} else {
							frappe.show_alert({
								indicator: "green",
								message: __(
									"Payment Order released: download the released SEPA file and upload it to your bank"
								),
							});
						}
						frm.reload_doc();
					})
		);
	},

	cancel_release(frm) {
		frappe.confirm(
			__(
				"Cancel the release? The payments posted to the transit account are cancelled and the SEPA file is superseded. Only do it if the bank has not executed the file."
			),
			() =>
				frappe.call({ method: "cancel_release", doc: frm.doc, freeze: true }).then(() => {
					frappe.show_alert({ indicator: "green", message: __("Release cancelled") });
					frm.reload_doc();
				})
		);
	},

	set_execution_status_formatter(frm) {
		const df = frm.get_field("references") && frm.get_docfield("references", "execution_status");
		if (!df) {
			return;
		}
		df.formatter = (value) => {
			if (!value) {
				return "";
			}
			const color = this.EXECUTION_STATUS_COLORS[value] || "gray";
			return `<span class="indicator-pill no-indicator-dot ${color}">${__(value)}</span>`;
		};
	},
};

frappe.ui.form.on("Payment Order", {
	setup(frm) {
		erpnext.dokos.payment_order.set_execution_status_formatter(frm);
	},
	refresh(frm) {
		erpnext.dokos.payment_order.refresh(frm);
	},
});
