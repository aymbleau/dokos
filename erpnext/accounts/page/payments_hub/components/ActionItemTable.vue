<template>
	<Panel flush>
		<div class="ph-scroll">
			<table class="ph-table">
				<caption class="sr-only">
					{{
						__("Customer and supplier payments that need a person, most urgent first")
					}}
				</caption>
				<thead>
					<tr>
						<th scope="col">{{ __("Party · document") }}</th>
						<th scope="col">{{ __("Why it is here") }}</th>
						<th scope="col" class="ph-r">{{ __("Late") }}</th>
						<th scope="col" class="ph-r">{{ __("Amount") }}</th>
						<th scope="col">{{ __("Owner") }}</th>
						<th scope="col">{{ __("Next step") }}</th>
					</tr>
				</thead>
				<tbody v-for="group in groups" :key="group.severity">
					<tr class="ph-group">
						<th scope="rowgroup" colspan="6" class="text-left">
							<span class="font-semibold text-ink-gray-8">{{
								severityTitle[group.severity]
							}}</span>
							<span class="ms-2 font-normal text-ink-gray-5">{{ group.items.length }}</span>
						</th>
					</tr>
					<tr v-for="item in group.items" :key="item.key">
						<td>
							<button
								type="button"
								class="ph-focus rounded-4 text-left font-medium text-ink-gray-9 underline-offset-2 hover:underline"
								:aria-label="__('Open {0}', [item.reference_name])"
								@click="emit('open', item)"
							>
								{{ partyLabel(item) }}
							</button>
							<p class="text-xs text-ink-gray-5">
								{{ sideLabel(item) }} · {{ __(item.reference_doctype) }}
								{{ item.reference_name }}
							</p>
						</td>
						<td>
							<p class="flex flex-wrap items-center gap-1.5">
								<Badge
									:theme="severityTheme[item.severity]"
									variant="subtle"
									:label="whyLabel(item)"
								/>
								<span v-if="whyDetail(item)" class="text-sm text-ink-gray-7">{{
									whyDetail(item)
								}}</span>
							</p>
						</td>
						<td
							class="ph-r ph-num text-sm"
							:class="item.days_late ? 'text-ink-red-7' : 'text-ink-gray-5'"
						>
							{{ item.days_late ? __("{0} d", [item.days_late]) : "—" }}
						</td>
						<td class="ph-r ph-num">
							{{ item.amount ? formatMoney(item.amount, item.currency || currency) : "—" }}
						</td>
						<td class="text-sm text-ink-gray-7">
							{{ ownerText(item) || "—" }}
						</td>
						<td>
							<div class="flex items-center gap-1">
								<Button
									size="sm"
									:variant="item.severity === 'critical' ? 'solid' : 'outline'"
									:loading="busyKey === item.key"
									@click="emit('act', item)"
								>
									{{ actionLabel(item) }}
								</Button>
								<Button
									v-if="canFollowUp(item)"
									size="sm"
									variant="ghost"
									:aria-label="
										__('Assign, snooze or add a note to {0}', [item.reference_name])
									"
									:title="__('Assign, snooze or add a note')"
									@click="emit('follow-up', item)"
								>
									<LucideEllipsis class="h-4 w-4" aria-hidden="true" />
								</Button>
							</div>
						</td>
					</tr>
				</tbody>
			</table>
		</div>
	</Panel>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Badge, Button } from "frappe-ui";
import LucideEllipsis from "~icons/lucide/ellipsis";
import Panel from "./Panel.vue";
import { __ } from "../translation";
import { formatDate, formatMoney, todayISO } from "../lib/format";
import { canFollowUp, groupBySeverity, itemAction } from "../lib/actions";
import { daysSince, reasonText } from "../lib/issues";
import type { ActionItem, Severity } from "../types";

const props = defineProps<{ items: ActionItem[]; currency: string; busyKey?: string | null }>();
const emit = defineEmits<{
	open: [item: ActionItem];
	act: [item: ActionItem];
	"follow-up": [item: ActionItem];
}>();

const groups = computed(() => groupBySeverity(props.items));

const severityTitle: Record<Severity, string> = {
	critical: __("Critical · money did not arrive or did not leave"),
	high: __("High · act now"),
	watch: __("Watch · coming up"),
};
const severityTheme: Record<Severity, "red" | "amber" | "gray"> = {
	critical: "red",
	high: "amber",
	watch: "gray",
};

function partyLabel(item: ActionItem): string {
	if (item.file) return __("Transfer file {0}", [item.file.name]);
	return item.party_name || item.party || item.reference_name;
}

function sideLabel(item: ActionItem): string {
	return item.side === "customer" ? __("Customer") : __("Supplier");
}

function ownerText(item: ActionItem): string {
	return item.follow_up.owners.map((owner) => owner.full_name || owner.user).join(", ");
}

function whyLabel(item: ActionItem): string {
	if (item.side === "customer") {
		return {
			failed: __("Failed"),
			returned: __("Returned"),
			at_risk: __("At risk"),
			no_follow_up: __("No follow-up"),
			stale: __("Pending", undefined, "Payments Hub"),
			waiting: __("Requested"),
		}[item.kind];
	}
	return {
		transfer_returned: __("Transfer returned"),
		bank_missing: __("Bank details missing"),
		overdue: __("Overdue"),
		hold_expired: __("Hold expired"),
		discount_ends: __("Discount ends"),
		due_soon: __("Due this week"),
		needs_approval: __("To approve"),
		not_on_statement: __("Not on the statement"),
		iban_changed: __("New IBAN"),
		payroll_unpaid: __("Salaries to pay"),
		expense_claim_unpaid: __("Expenses to reimburse"),
	}[item.kind];
}

function whyDetail(item: ActionItem): string {
	if (item.side === "customer") {
		const issue = item.customer;
		if (issue.kind === "failed" || issue.kind === "returned") return reasonText(issue.reason);
		if (issue.kind === "at_risk")
			return [...(issue.risk?.factors || [])]
				.sort((a, b) => b.points - a.points)
				.slice(0, 2)
				.map((factor) => factor.label)
				.join(" · ");
		if (issue.kind === "no_follow_up")
			return issue.last_follow_up
				? __("Nothing done since {0}", [formatDate(issue.last_follow_up)])
				: __("No reminder, payment link or note yet");
		if (issue.kind === "stale") return __("No result for {0} days", [daysSince(issue.occurred_on)]);
		return "";
	}
	const row = item.supplier;
	switch (item.kind) {
		case "transfer_returned":
			return row?.return_reason_code ? __("Code {0}", [row.return_reason_code]) : "";
		case "bank_missing":
			return row?.bank_account
				? __("No IBAN on the default bank account")
				: __("No default bank account");
		case "overdue":
			return __("In no payment file");
		case "hold_expired":
			return row?.release_date ? __("Release date {0}", [formatDate(row.release_date)]) : "";
		case "discount_ends":
			return row?.discount
				? __("Pay by {0} to save {1}", [
						formatDate(row.discount.until),
						formatMoney(row.discount.amount, row.currency),
				  ])
				: "";
		case "due_soon":
			return __("Due {0}", [formatDate(item.due_date)]);
		case "needs_approval":
			return __("{0} payments, waiting for an approver", [item.file?.count ?? 0]);
		case "not_on_statement":
			return __("Executed {0}, not matched on the statement", [formatDate(item.file?.execution_date)]);
		case "iban_changed":
			return item.iban
				? __("Changed {0} ({1} → {2}): confirm it with the supplier", [
						formatDate(item.iban.changed_on),
						item.iban.previous_iban,
						item.iban.iban_masked,
				  ])
				: "";
		case "payroll_unpaid":
			return __("Payroll of {0}: net pay not recorded as paid", [formatDate(item.due_date)]);
		case "expense_claim_unpaid":
			return __("Expense claim {0}, approved {1}", [item.reference_name, formatDate(item.due_date)]);
		default:
			return "";
	}
}

function actionLabel(item: ActionItem): string {
	const action = itemAction(item);
	if (item.side === "customer" && action === "retry") {
		const date = item.customer.next_step.date;
		return date && date > todayISO() ? __("Retry on {0}…", [formatDate(date)]) : __("Retry…");
	}
	return {
		retry: __("Retry…"),
		new_link: __("New link…"),
		re_present: __("Re-present…"),
		check_status: __("Check status"),
		remind: __("Send reminder"),
		open: __("Open"),
		pay: item.kind === "transfer_returned" ? __("Pay again…") : __("Pay…"),
		fix_bank: __("Fix bank details"),
		release_hold: __("Release hold"),
		open_file: __("Open file"),
		match_bank: __("Match bank line"),
		confirm_iban: __("Confirm IBAN…"),
		pay_salaries: __("Pay salaries…"),
		reimburse: __("Reimburse…"),
	}[action];
}
</script>
