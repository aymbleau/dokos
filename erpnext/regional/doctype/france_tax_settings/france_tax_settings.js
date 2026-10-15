// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.ui.form.on("France Tax Settings", {
	setup(frm) {
		frm.set_query("company", () => ({
			filters: {
				country: "France",
			},
		}));

		frm.set_query("account", "vat_accounts", (doc) => ({
			filters: {
				company: doc.company,
				is_group: 0,
			},
		}));

		frm.set_query("vat_group_account", (doc) => ({
			filters: {
				company: doc.company,
				is_group: 0,
			},
		}));

		frm.set_query("vat_payment_bank_account", (doc) => ({
			filters: {
				company: doc.company,
				is_company_account: 1,
			},
		}));
	},

	refresh(frm) {
		// the simplified VAT regime ends on 31/12/2026: announce it, then offer the CA3
		const notice = frm.doc.__onload && frm.doc.__onload.vat_regime_notice;
		if (notice) {
			frm.set_intro(notice.message, notice.ended ? "orange" : "blue");
			if (notice.ended && frm.perm[0] && frm.perm[0].write) {
				frm.add_custom_button(__("Switch to the quarterly CA3"), () =>
					frm.call("switch_to_ca3").then(() => frm.reload_doc())
				);
			}
		}
		if (!frm.is_new() && frappe.user.has_role("Accounts Manager")) {
			frm.add_custom_button(__("Set up VAT accounts"), function () {
				frappe.call({
					method: "erpnext.regional.france.vat_accounts.setup_vat_accounts",
					args: { company: frm.doc.company },
					freeze: true,
					freeze_message: __("Mapping the VAT accounts..."),
					callback: function () {
						frm.reload_doc();
					},
				});
			});
			frm.add_custom_button(__("VAT take-over"), () => show_vat_takeover(frm));
		}
	},
});

// The take-over of the VAT declared outside Dokos: the diagnostic of the ledger at the cutoff,
// then the draft of the opening return. Nothing is stamped before the user submits that return.
const show_vat_takeover = (frm) => {
	const dialog = new frappe.ui.Dialog({
		title: __("VAT take-over"),
		size: "extra-large",
		fields: [
			{
				fieldname: "cutoff",
				fieldtype: "Date",
				label: __("End of the last period declared outside Dokos"),
				reqd: 1,
			},
			{ fieldname: "result", fieldtype: "HTML" },
		],
		primary_action_label: __("Run the diagnostic"),
		primary_action({ cutoff }) {
			frappe
				.call({
					method: "erpnext.regional.france.vat_takeover.get_diagnostic",
					args: { company: frm.doc.company, cutoff },
					freeze: true,
				})
				.then((res) => {
					render_vat_takeover(dialog.get_field("result").$wrapper, res.message);
					set_vat_takeover_action(dialog, frm, res.message);
				});
		},
	});
	dialog.show();
};

// After the diagnostic: open the opening return of the company, or draft it at this cutoff.
const set_vat_takeover_action = (dialog, frm, result) => {
	const doctype = "France Tax Declaration Preparation";
	if (!result) return;
	if (result.opening_return) {
		dialog.set_secondary_action_label(__("Open the opening return"));
		dialog.set_secondary_action(() => frappe.set_route("Form", doctype, result.opening_return));
		return;
	}
	dialog.set_secondary_action_label(__("Create the opening return"));
	dialog.set_secondary_action(() => {
		frappe
			.call({
				method: "erpnext.regional.france.vat_takeover.make_opening_return",
				args: { company: frm.doc.company, cutoff: result.cutoff },
				freeze: true,
			})
			.then((res) => {
				dialog.hide();
				frappe.set_route("Form", doctype, res.message);
			});
	});
};

const VAT_TAKEOVER_STATES = {
	Compliant: "green",
	Normal: "blue",
	Carried: "blue",
	"To explain": "red",
};

const render_vat_takeover = ($wrapper, result) => {
	$wrapper.empty();
	if (!result) return;
	const money = (value) => format_currency(value, result.currency);
	const cutoff = frappe.datetime.str_to_user(result.cutoff);

	const $summary = $('<p class="text-muted">').appendTo($wrapper);
	$summary.text(
		result.to_explain
			? __("{0} accounts hold a balance that no return explains at {1}.", [result.to_explain, cutoff])
			: __("No VAT account holds an unexplained balance at {0}.", [cutoff])
	);
	if (result.credit_carried) {
		$('<p class="text-muted">')
			.text(
				__("VAT credit at the cutoff: {0}. It is line 22 of the first return made in Dokos.", [
					money(result.credit_carried),
				])
			)
			.appendTo($wrapper);
	}
	if (result.declarations.length) {
		$('<p class="text-warning">')
			.text(
				__("{0} Dokos returns start on or before this date: the cutoff is probably too late.", [
					result.declarations.length,
				])
			)
			.appendTo($wrapper);
	}

	const table = (title, headers) => {
		$("<h6>").text(title).appendTo($wrapper);
		const $table = $('<table class="table table-bordered table-sm">').appendTo($wrapper);
		const $head = $("<tr>").appendTo($("<thead>").appendTo($table));
		headers.forEach((header) => $("<th>").text(header).appendTo($head));
		return $("<tbody>").appendTo($table);
	};

	const $accounts = table(__("VAT accounts at {0}", [cutoff]), [
		__("Account"),
		__("Balance"),
		__("Expected"),
		__("State"),
	]);
	result.accounts.forEach((row) => {
		const side = row.balance > 0 ? __("Dr") : row.balance < 0 ? __("Cr") : "";
		const $row = $("<tr>").appendTo($accounts);
		$("<td>").text(row.account).appendTo($row);
		$('<td class="text-right text-nowrap">')
			.text(`${money(Math.abs(row.balance))} ${side}`)
			.appendTo($row);
		$("<td>").text(row.expected).appendTo($row);
		$("<td>")
			.append(
				$(`<span class="indicator-pill ${VAT_TAKEOVER_STATES[row.state] || "gray"}">`).text(
					__(row.state)
				)
			)
			.appendTo($row);
	});
	if (!result.accounts.length) {
		$('<tr><td colspan="4" class="text-muted">')
			.appendTo($accounts)
			.find("td")
			.text(__("No VAT entry up to this date."));
	}

	if (result.undeclared.length) {
		const $undeclared = table(
			__("{0} VAT entries up to {1} are in no Dokos return", [result.undeclared_count, cutoff]),
			[__("Year"), __("Account"), __("Entries"), __("Debit"), __("Credit")]
		);
		result.undeclared.forEach((row) => {
			const $row = $("<tr>").appendTo($undeclared);
			$("<td>").text(row.year).appendTo($row);
			$("<td>").text(row.account).appendTo($row);
			$('<td class="text-right">').text(row.count).appendTo($row);
			$('<td class="text-right">').text(money(row.debit)).appendTo($row);
			$('<td class="text-right">').text(money(row.credit)).appendTo($row);
		});
		$('<p class="text-muted">')
			.text(
				__(
					"They were declared outside Dokos, or never declared. The opening return stamps them as declared, except the vouchers you leave out of it."
				)
			)
			.appendTo($wrapper);
	}
};
