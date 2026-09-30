// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: validation dialog for bank transactions quoting invoices of several parties.
// Automatic reconciliation never splits such a transaction by itself: it returns proposals, the
// user unchecks what is wrong, and each kept party gets its own payment (oldest due date first).

const RECONCILE_METHOD =
	"erpnext.accounts.page.bank_reconciliation.multi_party_reconciliation.reconcile_multi_party_proposal";

export function show_auto_reconciliation_proposals(proposals, on_done) {
	if (!proposals?.length) return;

	const selection = proposals.map((proposal) => ({
		checked: true,
		groups: proposal.groups.map(() => true),
	}));

	const dialog = new frappe.ui.Dialog({
		title: __("Proposed reconciliations ({0})", [proposals.length]),
		size: "extra-large",
		fields: [
			{
				fieldtype: "HTML",
				fieldname: "intro",
				options: `<p class="text-muted small">${__(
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

function render_proposal(proposal, index, selection) {
	const { allocations, remaining } = get_allocations(proposal, selection);
	const currency = proposal.currency;
	const proposal_id = `auto-rec-proposal-${index}`;
	const has_remaining = selection.checked && remaining > 0;
	const amount = flt(proposal.amount);

	const rows = proposal.groups
		.map((group, group_index) => {
			const group_id = `${proposal_id}-group-${group_index}`;
			const allocation = allocations[group_index];
			return `
			<tr>
				<td style="width: 32px">
					<input type="checkbox" id="${group_id}" data-proposal="${index}" data-group="${group_index}"
						${selection.checked && selection.groups[group_index] ? "checked" : ""}
						${selection.checked ? "" : "disabled"}>
				</td>
				<td>
					<label for="${group_id}" class="mb-0" style="cursor: pointer; font-weight: normal">
						<span style="font-weight: 500">${frappe.utils.escape_html(group.party_name || group.party)}</span>
						<span class="text-muted">· ${get_party_type_label(group.party_type)}</span>
						<div class="text-muted small">${group.documents
							.map(
								(d) =>
									`${frappe.utils.escape_html(d.name)} · ${__("due {0}", [
										frappe.datetime.str_to_user(d.due_date),
									])}`
							)
							.join(", ")}</div>
					</label>
				</td>
				<td class="text-right text-muted" style="font-variant-numeric: tabular-nums">
					${format_currency(group.outstanding, currency)}
				</td>
				<td class="text-right" style="font-weight: 600; font-variant-numeric: tabular-nums">
					${allocation === null ? "—" : format_currency(allocation, currency)}
				</td>
			</tr>`;
		})
		.join("");

	const remaining_style = has_remaining
		? "background: var(--bg-orange); color: var(--text-on-orange)"
		: "color: var(--text-muted)";
	const warning_icon = has_remaining
		? `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"
			stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
			<path d="M8 1.8l6.5 11.4H1.5z"></path><path d="M8 6.5v3"></path><path d="M8 11.6v.1"></path></svg>`
		: "";

	return `
	<section class="mb-3" style="border: 1px solid var(--border-color); border-radius: var(--border-radius-md, 8px);
		overflow: hidden">
		<div class="d-flex align-items-center" style="gap: 12px; padding: 10px 12px; background: var(--subtle-fg)">
			<input type="checkbox" id="${proposal_id}" data-proposal="${index}" ${selection.checked ? "checked" : ""}>
			<label for="${proposal_id}" class="mb-0 flex-grow-1" style="cursor: pointer">
				<div style="font-weight: 600">
					${frappe.datetime.str_to_user(proposal.date)} · ${frappe.utils.escape_html(proposal.description || "")}
				</div>
			</label>
			<span style="font-weight: 600; font-variant-numeric: tabular-nums">
				${amount > 0 ? "+" : "−"}${format_currency(Math.abs(amount), currency)}
			</span>
		</div>
		<table class="table table-sm mb-0" style="${selection.checked ? "" : "opacity: 0.55"}">
			<thead class="text-muted small">
				<tr>
					<th></th>
					<th>${__("Party and invoices")}</th>
					<th class="text-right">${__("Outstanding")}</th>
					<th class="text-right">${__("Proposed payment")}</th>
				</tr>
			</thead>
			<tbody>${rows}</tbody>
		</table>
		<div class="d-flex align-items-center justify-content-end" style="gap: 8px; padding: 8px 12px;
			border-top: 1px solid var(--border-color); ${remaining_style}">
			${warning_icon}
			<span>${has_remaining ? __("Left for manual reconciliation:") : __("Not reconciled:")}</span>
			<span style="font-weight: 600; font-variant-numeric: tabular-nums">
				${format_currency(selection.checked ? remaining : Math.abs(amount), currency)}
			</span>
		</div>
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
