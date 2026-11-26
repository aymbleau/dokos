<template>
	<Panel flush>
		<div class="ph-scroll">
			<table class="ph-table">
				<caption class="sr-only">
					{{
						caption
					}}
				</caption>
				<thead>
					<tr>
						<th scope="col">{{ __("Customer · reference") }}</th>
						<th scope="col">{{ __("Channel") }}</th>
						<th scope="col">{{ __("What happened") }}</th>
						<th scope="col">{{ __("Risk") }}</th>
						<th scope="col" class="ph-r">{{ __("Late") }}</th>
						<th scope="col" class="ph-r">{{ __("Outstanding") }}</th>
						<th scope="col">{{ __("Next step") }}</th>
					</tr>
				</thead>
				<tbody v-for="group in groups" :key="group.key">
					<tr class="ph-group">
						<th scope="rowgroup" colspan="7" class="text-left">
							<span class="font-semibold text-ink-gray-8">{{ groupTitle[group.key] }}</span>
							<span class="ms-2 font-normal text-ink-gray-5">
								{{ group.items.length }} · {{ formatMoney(group.total, currency) }}
							</span>
						</th>
					</tr>
					<tr v-for="item in group.items" :key="item.key">
						<td>
							<button
								type="button"
								class="ph-focus rounded-4 text-left font-medium text-ink-gray-9 underline-offset-2 hover:underline"
								:aria-label="__('Open the details of {0}', [item.reference_name])"
								@click="emit('open', item)"
							>
								{{ item.customer_name || item.customer }}
							</button>
							<p class="text-xs text-ink-gray-5">
								{{ __(item.reference_doctype) }} {{ item.reference_name }}
							</p>
							<p v-if="followUpText(item)" class="text-xs text-ink-gray-6">
								{{ followUpText(item) }}
							</p>
						</td>
						<td class="text-sm text-ink-gray-7">{{ item.channel.label }}</td>
						<td>
							<p class="flex flex-wrap items-center gap-1.5">
								<StatusPill :status="pillStatus(item)" :label="happenedLabel(item)" />
								<span v-if="item.reason" class="text-sm text-ink-gray-8">{{
									reasonText(item.reason)
								}}</span>
							</p>
							<p class="mt-0.5 text-xs text-ink-gray-5">{{ happenedDetail(item) }}</p>
						</td>
						<td><RiskBadge :risk="item.risk" /></td>
						<td
							class="ph-r ph-num text-sm"
							:class="late(item) ? 'text-ink-red-7' : 'text-ink-gray-5'"
						>
							{{ late(item) ? __("{0} d", [late(item)]) : "—" }}
						</td>
						<td class="ph-r ph-num">{{ formatMoney(item.outstanding_amount, item.currency) }}</td>
						<td>
							<Button
								size="sm"
								:variant="item.severity === 'critical' ? 'solid' : 'outline'"
								:loading="busyKey === `${item.next_step.action}:${item.key}`"
								@click="emit('act', item)"
							>
								{{ actionLabel(item) }}
							</Button>
						</td>
					</tr>
				</tbody>
			</table>
		</div>
	</Panel>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Button } from "frappe-ui";
import Panel from "./Panel.vue";
import RiskBadge from "./RiskBadge.vue";
import StatusPill from "./StatusPill.vue";
import { __ } from "../translation";
import { daysFrom, formatDate, formatDateTime, formatMoney } from "../lib/format";
import { daysSince, groupIssues, reasonText } from "../lib/issues";
import type { CustomerIssue } from "../types";

const props = defineProps<{
	items: CustomerIssue[];
	currency: string;
	caption: string;
	busyKey?: string | null;
}>();
const emit = defineEmits<{ open: [item: CustomerIssue]; act: [item: CustomerIssue] }>();

const groups = computed(() => groupIssues(props.items));
const groupTitle = {
	failed: __("Failed · retry or change method"),
	at_risk: __("At risk · act before it fails"),
	stale: __("Pending · check before the customer is chased"),
	waiting: __("Requested, not paid yet"),
};

// an order has no due date: only an invoice is late
function late(item: CustomerIssue): number {
	if (item.reference_doctype !== "Sales Invoice") return 0;
	const days = daysFrom(item.due_date);
	return item.due_date && days < 0 ? -days : 0;
}

function pillStatus(item: CustomerIssue): string {
	return {
		failed: "Failed",
		returned: "Returned",
		at_risk: "At risk",
		no_follow_up: "At risk",
		stale: "Pending",
		waiting: "Requested",
	}[item.kind];
}

function happenedLabel(item: CustomerIssue): string {
	if (item.kind === "failed") return __("Failed");
	if (item.kind === "returned") return __("Returned");
	if (item.kind === "at_risk") return __("At risk");
	if (item.kind === "no_follow_up") return __("No follow-up");
	if (item.kind === "stale") return __("No result for {0} days", [daysSince(item.occurred_on)]);
	return __("Requested {0} days ago", [daysSince(item.occurred_on)]);
}

function happenedDetail(item: CustomerIssue): string {
	// the two factors that weigh most say why
	if (item.kind === "at_risk")
		return [...(item.risk?.factors || [])]
			.sort((a, b) => b.points - a.points)
			.slice(0, 2)
			.map((factor) => factor.label)
			.join(" · ");
	if (item.kind === "no_follow_up")
		return item.last_follow_up
			? __("Nothing done since {0}", [formatDate(item.last_follow_up)])
			: __("No reminder, payment link or note yet");
	const parts: string[] = [];
	if (item.kind === "returned" && item.sepa) parts.push(item.sepa.run);
	else if (item.payment_request) parts.push(item.payment_request);
	parts.push(
		item.kind === "failed" || item.kind === "returned"
			? formatDateTime(item.occurred_on)
			: formatDate(item.occurred_on)
	);
	if (item.attempts > 1) parts.push(__("{0} failed payments", [item.attempts]));
	return parts.join(" · ");
}

/** Who follows it up, and until when it is snoozed. */
function followUpText(item: CustomerIssue): string {
	const parts: string[] = [];
	const owners = (item.follow_up?.owners || []).map((owner) => owner.full_name || owner.user);
	if (owners.length) parts.push(__("Owner: {0}", [owners.join(", ")]));
	if (item.follow_up?.snoozed_until)
		parts.push(__("Snoozed until {0}", [formatDate(item.follow_up.snoozed_until)]));
	else if (item.follow_up?.retry_on) parts.push(__("Retry on {0}", [formatDate(item.follow_up.retry_on)]));
	return parts.join(" · ");
}

function actionLabel(item: CustomerIssue): string {
	const { action, date } = item.next_step;
	if (action === "retry")
		return date && daysFrom(date) > 0 ? __("Retry on {0}…", [formatDate(date)]) : __("Retry…");
	return {
		new_link: __("New link…"),
		re_present: __("Re-present…"),
		check_status: __("Check status"),
		remind: __("Send reminder"),
		open: __("Open"),
	}[action];
}
</script>
