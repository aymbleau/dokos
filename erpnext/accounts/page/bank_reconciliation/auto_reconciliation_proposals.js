// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: validation dialog for bank transactions quoting invoices of several parties.
// Automatic reconciliation never splits such a transaction by itself: it returns proposals, the
// user unchecks what is wrong, and each kept party gets its own payment (oldest due date first).

const INTERNAL_TRANSFER_METHOD =
	"erpnext.accounts.doctype.bank_transaction.internal_transfer.reconcile_internal_transfer"; // @dokos

const RECONCILE_METHOD =
	"erpnext.accounts.page.bank_reconciliation.multi_party_reconciliation.reconcile_multi_party_proposal";

export function show_auto_reconciliation_proposals(proposals, on_done) {
	if (!proposals?.length) return;

	const selection = proposals.map((proposal) => ({
		checked: !proposal.ambiguous_with?.length, // @dokos: an ambiguous match is never pre-selected
		groups: proposal.groups.map(() => true),
	}));

	const dialog = new frappe.ui.Dialog({
		title: __("Proposed reconciliations ({0})", [proposals.length]),
		size: "extra-large",
		fields: [
			{
				fieldtype: "HTML",
				fieldname: "intro",
				// @dokos: Espresso layer — the bank-reconciliation page styles .rec-proposals
				options: `<p class="dk-muted">${__(
					"These bank transactions quote invoices of several parties. Each checked party gets its own payment, starting with the oldest due date. Nothing is saved before validation."
				)}</p>`,
			},
			{ fieldtype: "HTML", fieldname: "proposals" },
		],
		primary_action_label: get_primary_label(selection),
		primary_action: () => reconcile_selection(dialog, proposals, selection, on_done),
		secondary_action_label: __("Cancel"),
	});

	const wrapper = dialog.fields_dict.proposals.$wrapper;
	const render = () => {
		wrapper.html(
			proposals.map((proposal, index) => render_proposal(proposal, index, selection[index])).join("")
		);
		dialog.set_primary_action(get_primary_label(selection), () =>
			reconcile_selection(dialog, proposals, selection, on_done)
		);
		dialog.get_primary_btn().prop("disabled", !selection.some((s) => s.checked));
	};

	wrapper.on("change", "input[data-proposal]", (event) => {
		const input = event.currentTarget;
		const current = selection[cint(input.dataset.proposal)];
		if (input.dataset.group === undefined) {
			current.checked = input.checked;
		} else {
			current.groups[cint(input.dataset.group)] = input.checked;
		}
		const focus_id = input.id;
		render();
		wrapper.find(`#${focus_id}`).trigger("focus");
	});

	render();
	dialog.show();
}

function get_party_type_label(party_type) {
	return (
		{ Customer: __("Customer"), Supplier: __("Supplier"), Employee: __("Employee") }[party_type] ||
		party_type
	);
}

function get_primary_label(selection) {
	return __("Reconcile selection ({0})", [selection.filter((s) => s.checked).length]);
}

function get_allocations(proposal, selection) {
	// Same sequential rule as the server: each kept party takes what is left, oldest due date first.
	let remaining = Math.abs(flt(proposal.unallocated_amount || proposal.amount));
	const allocations = proposal.groups.map((group, index) => {
		if (!selection.checked || !selection.groups[index]) return null;
		const allocation = Math.min(remaining, flt(group.outstanding));
		remaining -= allocation;
		return allocation;
	});
	return { allocations, remaining: flt(remaining, 2) };
}

// @dokos: transfer between two bank accounts of the company, detected by its counterparty
function render_internal_transfer_proposal(proposal, index, selection) {
	const proposal_id = `auto-rec-proposal-${index}`;
	const amount = flt(proposal.amount);
	const money = (value) => erpnext.dokos.ui.format_money(value, proposal.currency);
	const transfer = proposal.internal_transfer;
	const mirror = transfer.mirror_transaction
		? __("The matching transaction {0} is reconciled too.", [
				frappe.utils.escape_html(transfer.mirror_transaction),
		  ])
		: __("No matching transaction found on the other account.");

	return `
	<section class="dk-card rec-proposals" ${selection.checked ? "" : "data-unchecked"}>
		<div class="dk-row rec-proposals__head">
			<input type="checkbox" id="${proposal_id}" data-proposal="${index}" ${selection.checked ? "checked" : ""}>
			<label for="${proposal_id}" class="rec-proposals__label rec-proposals__title">
				${frappe.datetime.str_to_user(proposal.date)} · ${frappe.utils.escape_html(proposal.description || "")}
			</label>
			<span class="dk-num rec-proposals__strong">
				${amount > 0 ? "+" : "−"}${money(Math.abs(amount))}
			</span>
		</div>
		<p class="dk-muted">${__("Internal transfer with {0}.", [
			frappe.utils.escape_html(transfer.bank_account),
		])} ${mirror}</p>
	</section>`;
}

function render_proposal(proposal, index, selection) {
	if (proposal.internal_transfer) return render_internal_transfer_proposal(proposal, index, selection);

	const { allocations, remaining } = get_allocations(proposal, selection);
	const currency = proposal.currency;
	const proposal_id = `auto-rec-proposal-${index}`;
	const has_remaining = selection.checked && remaining > 0;
	const amount = flt(proposal.amount);

	const money = (value) => erpnext.dokos.ui.format_money(value, currency);

	// @dokos: dk-card + dk-table + amber alert instead of inline styles and legacy colour vars
	const rows = proposal.groups
		.map((group, group_index) => {
			const group_id = `${proposal_id}-group-${group_index}`;
			const allocation = allocations[group_index];
			return `
			<tr>
				<td class="rec-proposals__check">
					<input type="checkbox" id="${group_id}" data-proposal="${index}" data-group="${group_index}"
						${selection.checked && selection.groups[group_index] ? "checked" : ""}
						${selection.checked ? "" : "disabled"}>
				</td>
				<td>
					<label for="${group_id}" class="rec-proposals__label">
						<span class="rec-proposals__party">${frappe.utils.escape_html(group.party_name || group.party)}</span>
						<span class="dk-muted">· ${get_party_type_label(group.party_type)}</span>
						<div class="dk-muted">${group.documents
							.map(
								(d) =>
									`${frappe.utils.escape_html(d.name)} · ${__("due {0}", [
										frappe.datetime.str_to_user(d.due_date),
									])}`
							)
							.join(", ")}</div>
					</label>
				</td>
				<td class="dk-r dk-muted">${money(group.outstanding)}</td>
				<td class="dk-r rec-proposals__strong">${allocation === null ? "—" : money(allocation)}</td>
			</tr>`;
		})
		.join("");

	const remaining_label = has_remaining ? __("Left for manual reconciliation:") : __("Not reconciled:");
	const remaining_value = money(selection.checked ? remaining : Math.abs(amount));
	const footer = has_remaining
		? erpnext.dokos.ui.alert.html({
				theme: "amber",
				title: remaining_label,
				description: remaining_value,
		  })
		: `<div class="dk-row rec-proposals__footer dk-muted">
				<span>${remaining_label}</span>
				<span class="dk-num rec-proposals__strong">${remaining_value}</span>
			</div>`;

	return `
	<section class="dk-card rec-proposals" ${selection.checked ? "" : "data-unchecked"}>
		<div class="dk-row rec-proposals__head">
			<input type="checkbox" id="${proposal_id}" data-proposal="${index}" ${selection.checked ? "checked" : ""}>
			<label for="${proposal_id}" class="rec-proposals__label rec-proposals__title">
				${frappe.datetime.str_to_user(proposal.date)} · ${frappe.utils.escape_html(proposal.description || "")}
			</label>
			<span class="dk-num rec-proposals__strong">
				${amount > 0 ? "+" : "−"}${money(Math.abs(amount))}
			</span>
		</div>
		${
			proposal.ambiguous_with?.length
				? `<p class="dk-muted">${__(
						"The reference also appears in other unreconciled bank transactions ({0}). Check that this is the right one before reconciling.", // @dokos
						[proposal.ambiguous_with.map((name) => frappe.utils.escape_html(name)).join(", ")]
				  )}</p>`
				: ""
		}
		<table class="dk-table rec-proposals__table">
			<thead>
				<tr>
					<th></th>
					<th>${__("Party and invoices")}</th>
					<th class="dk-r">${__("Outstanding")}</th>
					<th class="dk-r">${__("Proposed payment")}</th>
				</tr>
			</thead>
			<tbody>${rows}</tbody>
		</table>
		<div class="rec-proposals__foot">${footer}</div>
	</section>`;
}

async function reconcile_selection(dialog, proposals, selection, on_done) {
	dialog.get_primary_btn().prop("disabled", true);
	const errors = [];
	let reconciled = 0;

	// One call per bank transaction, in sequence: each one is all-or-nothing on the server.
	for (const [index, proposal] of proposals.entries()) {
		const current = selection[index];
		if (!current.checked) continue;

		if (proposal.internal_transfer) {
			try {
				await frappe.xcall(INTERNAL_TRANSFER_METHOD, { bank_transaction: proposal.bank_transaction });
				reconciled += 1;
			} catch (e) {
				errors.push(proposal.description || proposal.bank_transaction);
			}
			continue;
		}

		const documents = proposal.groups
			.filter((_, group_index) => current.groups[group_index])
			.flatMap((group) => group.documents.map((d) => ({ doctype: d.doctype, name: d.name })));
		if (!documents.length) continue;

		try {
			await frappe.xcall(RECONCILE_METHOD, {
				bank_transaction: proposal.bank_transaction,
				documents,
			});
			reconciled += 1;
		} catch (e) {
			errors.push(proposal.description || proposal.bank_transaction);
		}
	}

	dialog.hide();
	frappe.show_alert(
		{
			message: __("{0} transaction(s) reconciled", [reconciled]),
			indicator: errors.length ? "orange" : "green",
		},
		7
	);
	if (errors.length) {
		frappe.msgprint({
			title: __("Some transactions could not be reconciled"),
			message: errors.map((e) => frappe.utils.escape_html(e)).join("<br>"),
			indicator: "orange",
		});
	}
	on_done?.();
}
