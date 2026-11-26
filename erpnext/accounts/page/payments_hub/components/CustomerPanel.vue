<template>
	<Dialog :open="open" :title="title" size="xl" @update:open="(value) => !value && emit('close')">
		<template #default>
			<div class="flex flex-col gap-5">
				<div v-if="loading" class="flex justify-center py-10">
					<LoadingIndicator class="h-5 w-5" />
				</div>
				<p
					v-else-if="error"
					role="alert"
					class="rounded-5 bg-surface-red-1 px-3 py-2 text-sm text-ink-red-7"
				>
					{{ error }}
				</p>
				<template v-else-if="item">
					<!-- header -->
					<div class="flex flex-wrap items-start gap-3">
						<div class="min-w-0 flex-1">
							<p class="flex flex-wrap items-center gap-2 text-sm text-ink-gray-6">
								<button
									type="button"
									class="ph-focus rounded-4 underline-offset-2 hover:underline"
									@click="openForm(item.reference_doctype, item.reference_name)"
								>
									{{ __(item.reference_doctype) }} {{ item.reference_name }}
								</button>
								<span v-if="item.due_date">· {{ dueText }}</span>
							</p>
							<p
								v-if="item.issue?.reason"
								class="mt-1 flex flex-wrap items-center gap-2 text-sm"
							>
								<StatusPill
									:status="item.issue.kind === 'returned' ? 'Returned' : 'Failed'"
								/>
								<span class="text-ink-gray-8">{{ reasonText(item.issue.reason) }}</span>
								<span v-if="item.issue.reason.source" class="text-ink-gray-5"
									>· {{ item.issue.reason.source }}</span
								>
							</p>
						</div>
						<div class="text-right">
							<p class="ph-num text-xl font-semibold text-ink-gray-9">
								{{ formatMoney(item.outstanding_amount, item.currency) }}
							</p>
							<p class="text-xs text-ink-gray-5">{{ __("outstanding") }}</p>
							<Button
								v-if="
									item.reference_doctype === 'Sales Invoice' && item.outstanding_amount > 0
								"
								size="sm"
								variant="ghost"
								class="mt-1"
								@click="emit('record', item.reference_name)"
							>
								{{ __("Record payment received…") }}
							</Button>
						</div>
					</div>

					<!-- follow up: who owns it, until when it is parked, what was noted -->
					<section :aria-labelledby="`${uid}-follow`">
						<div class="mb-2 flex flex-wrap items-center gap-2">
							<h3 :id="`${uid}-follow`" class="text-sm font-semibold text-ink-gray-9">
								{{ __("Follow up") }}
							</h3>
							<span class="flex-1" />
							<template v-if="!following">
								<Button size="sm" variant="ghost" @click="follow('assign')">{{
									__("Assign…")
								}}</Button>
								<Button size="sm" variant="ghost" @click="follow('snooze')">{{
									__("Snooze…")
								}}</Button>
								<Button size="sm" variant="ghost" @click="follow('note')">{{
									__("Add note…")
								}}</Button>
							</template>
						</div>
						<div v-if="following" class="rounded-5 border border-outline-gray-2 p-3">
							<FollowUpForm
								:reference="followReference"
								:follow-up="item.follow_up"
								:initial-mode="following"
								@done="followed"
								@cancel="following = null"
							/>
						</div>
						<ul v-else class="flex flex-col gap-1 text-sm">
							<li class="text-ink-gray-7">
								{{
									item.follow_up.owners.length
										? __("Owner: {0}", [
												item.follow_up.owners
													.map((o) => o.full_name || o.user)
													.join(", "),
										  ])
										: __("No owner yet")
								}}
							</li>
							<li v-if="item.follow_up.snoozed_until" class="text-ink-gray-7">
								{{
									__("Snoozed until {0}: {1}", [
										formatDate(item.follow_up.snoozed_until),
										item.follow_up.snooze_reason || "",
									])
								}}
							</li>
							<li
								v-if="item.follow_up.retry_on"
								class="flex flex-wrap items-center gap-2 text-ink-gray-7"
							>
								{{
									__("Payment retried automatically on {0}", [
										formatDate(item.follow_up.retry_on),
									])
								}}
								<Button
									size="sm"
									variant="ghost"
									:loading="busy.busy.value === 'cancel_retry'"
									@click="cancelRetry"
								>
									{{ __("Cancel retry") }}
								</Button>
							</li>
						</ul>
						<ol
							v-if="item.notes.length"
							class="mt-2 flex flex-col gap-1.5"
							:aria-label="__('Notes')"
						>
							<li
								v-for="note in item.notes"
								:key="note.name"
								class="rounded-5 bg-surface-gray-1 px-3 py-2 text-sm"
							>
								<p class="whitespace-pre-line text-ink-gray-8">
									{{ stripHtml(note.content) }}
								</p>
								<p class="mt-0.5 text-xs text-ink-gray-5">
									{{ note.by }} · {{ formatDateTime(note.on) }}
								</p>
							</li>
						</ol>
					</section>

					<!-- risk: the score is never shown without what makes it -->
					<section v-if="item.risk" :aria-labelledby="`${uid}-risk`">
						<h3
							:id="`${uid}-risk`"
							class="mb-2 flex items-center gap-2 text-sm font-semibold text-ink-gray-9"
						>
							{{ __("Risk") }}
							<RiskBadge :risk="item.risk" />
						</h3>
						<p v-if="!item.risk.factors.length" class="text-sm text-ink-gray-5">
							{{ __("Nothing in this customer's history points to a late payment.") }}
						</p>
						<ul v-else class="flex flex-col gap-1 text-sm">
							<li
								v-for="factor in item.risk.factors"
								:key="factor.key"
								class="flex items-baseline justify-between gap-3"
							>
								<span class="text-ink-gray-8">{{ factor.label }}</span>
								<span class="ph-num shrink-0 text-ink-gray-6">{{
									factor.points > 0 ? `+${factor.points}` : String(factor.points)
								}}</span>
							</li>
						</ul>
					</section>

					<!-- what to do -->
					<section v-if="item.options.length" :aria-labelledby="`${uid}-todo`">
						<h3 :id="`${uid}-todo`" class="mb-2 text-sm font-semibold text-ink-gray-9">
							{{ __("What to do") }}
						</h3>
						<ul class="flex flex-col gap-2">
							<li
								v-for="option in item.options"
								:key="option.action"
								class="flex flex-wrap items-center gap-3 rounded-5 border px-3 py-2.5"
								:class="
									option.recommended ? 'border-outline-gray-4' : 'border-outline-gray-2'
								"
							>
								<div class="min-w-0 flex-1">
									<p class="text-sm font-medium text-ink-gray-9">
										{{ optionTitle(option) }}
										<Badge
											v-if="option.recommended"
											theme="blue"
											variant="subtle"
											:label="__('Suggested')"
											class="ms-1"
										/>
									</p>
									<p class="mt-0.5 text-xs text-ink-gray-6">
										{{ option.disabled || optionHint(option) }}
									</p>
									<TextInput
										v-if="option.action === 're_present' && !option.disabled"
										v-model="collectionDate"
										type="date"
										class="mt-2 max-w-48"
										:label="__('Collection date')"
										:min="todayISO(1)"
									/>
								</div>
								<div class="flex flex-wrap items-center gap-2">
									<!-- a soft decline: retry on the date the hub suggests, or now -->
									<Button
										v-if="canSchedule(option)"
										:variant="option.recommended ? 'solid' : 'outline'"
										:loading="busy.busy.value === 'schedule'"
										@click="scheduleRetry(option)"
									>
										{{ __("Retry on {0}", [formatDate(option.date)]) }}
									</Button>
									<Button
										:variant="
											option.recommended && !canSchedule(option) ? 'solid' : 'outline'
										"
										:disabled="Boolean(option.disabled)"
										:loading="busy.busy.value === option.action"
										@click="run(option)"
									>
										{{ optionButton(option) }}
									</Button>
								</div>
							</li>
						</ul>
					</section>

					<!-- history -->
					<section :aria-labelledby="`${uid}-history`">
						<h3 :id="`${uid}-history`" class="mb-2 text-sm font-semibold text-ink-gray-9">
							{{ __("History") }}
						</h3>
						<p
							v-if="!item.timeline.length && !item.hub_actions.length"
							class="text-sm text-ink-gray-5"
						>
							{{ __("Nothing yet") }}
						</p>
						<ol
							v-if="item.hub_actions.length"
							class="mb-2 flex flex-col"
							:aria-label="__('Done in the payments hub')"
						>
							<li
								v-for="(action, index) in item.hub_actions"
								:key="`hub-${index}`"
								class="flex gap-3 py-1.5"
							>
								<span
									class="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-surface-violet-5"
									aria-hidden="true"
								/>
								<div class="min-w-0 flex-1">
									<p class="text-sm text-ink-gray-9">
										{{ hubActionLabel(action.action) }}
										<span v-if="action.details" class="text-ink-gray-7"
											>· {{ action.details }}</span
										>
									</p>
									<p class="text-xs text-ink-gray-5">
										{{ formatDateTime(action.on) }} ·
										{{ action.user_name || action.user }}
									</p>
								</div>
							</li>
						</ol>
						<ol
							v-if="item.timeline.length"
							class="flex flex-col"
							:aria-label="__('Payment attempts')"
						>
							<li
								v-for="(event, index) in item.timeline"
								:key="index"
								class="flex gap-3 py-1.5"
							>
								<span
									class="mt-1.5 h-2 w-2 shrink-0 rounded-full"
									:class="dotClass[event.kind]"
									aria-hidden="true"
								/>
								<div class="min-w-0 flex-1">
									<p class="text-sm text-ink-gray-9">
										{{ event.title }}
										<span v-if="event.detail" class="text-ink-gray-7"
											>· {{ event.detail }}</span
										>
										<span v-if="event.amount" class="ph-num text-ink-gray-7">
											· {{ formatMoney(event.amount, item.currency) }}
										</span>
									</p>
									<p class="text-xs text-ink-gray-5">
										{{ formatDateTime(event.on) }}
										<template v-if="event.name">
											·
											<button
												type="button"
												class="ph-focus rounded-4 underline-offset-2 hover:underline"
												@click="event.doctype && openForm(event.doctype, event.name)"
											>
												{{ event.name }}
											</button>
										</template>
									</p>
								</div>
							</li>
						</ol>
					</section>
				</template>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, useId, watch } from "vue";
import { Badge, Button, Dialog, LoadingIndicator, TextInput } from "frappe-ui";
import FollowUpForm from "./FollowUpForm.vue";
import RiskBadge from "./RiskBadge.vue";
import StatusPill from "./StatusPill.vue";
import { api } from "../api";
import { __ } from "../translation";
import { daysFrom, formatDate, formatDateTime, formatMoney, todayISO } from "../lib/format";
import { errorMessage, openForm, setRoute, stripHtml, toast } from "../lib/desk";
import { hubActionLabel } from "../lib/labels";
import { reasonText } from "../lib/issues";
import { useBusy, useHub } from "../lib/hub";
import type { CustomerItem, FollowUpDoctype, FollowUpMode, IssueOption, TimelineEvent } from "../types";

const props = defineProps<{ open: boolean; reference: { doctype: string; name: string } | null }>();
const emit = defineEmits<{ close: []; changed: []; record: [invoice: string] }>();

const hub = useHub();
const busy = useBusy();
const uid = `ph-customer-${useId()}`;
const item = ref<CustomerItem | null>(null);
const loading = ref(false);
const error = ref<string | null>(null);
// a SEPA core debit is presented at least one business day ahead
const collectionDate = ref(todayISO(5));

const title = computed(() => item.value?.customer_name || item.value?.customer || __("Customer payment"));
const dueText = computed(() => {
	if (item.value?.reference_doctype === "Sales Order")
		return __("ordered {0}", [formatDate(item.value.due_date)]);
	const days = item.value ? daysFrom(item.value.due_date) : 0;
	const due = __("due {0}", [formatDate(item.value?.due_date)]);
	return days < 0 ? `${due} · ${__("{0} days late", [-days])}` : due;
});

const dotClass: Record<TimelineEvent["kind"], string> = {
	failed: "bg-surface-red-5",
	returned: "bg-surface-red-5",
	paid: "bg-surface-green-5",
	sent: "bg-surface-gray-5",
	presented: "bg-surface-blue-5",
	reminder: "bg-surface-amber-5",
};

async function load() {
	if (!props.reference) return;
	loading.value = true;
	error.value = null;
	try {
		item.value = await api.getCustomerItem(props.reference.doctype, props.reference.name);
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		loading.value = false;
	}
}

// ---- follow up, in the panel (a dialog over this one would misread clicks in the shadow root)
const following = ref<FollowUpMode | null>(null);
const followReference = computed(() =>
	item.value
		? {
				doctype: item.value.reference_doctype as FollowUpDoctype,
				name: item.value.reference_name,
				label: item.value.customer_name || item.value.customer,
		  }
		: null
);

function follow(mode: FollowUpMode) {
	following.value = mode;
}

async function followed() {
	following.value = null;
	emit("changed");
	await load();
}

function canSchedule(option: IssueOption): boolean {
	return option.action === "retry" && !option.disabled && Boolean(option.date && option.date > todayISO());
}

async function scheduleRetry(option: IssueOption) {
	const request = item.value?.issue?.payment_request;
	if (!request || !option.date) return;
	const date = option.date;
	const result = await busy.run("schedule", () => api.scheduleRetry(request, date));
	if (!result) return;
	toast(__("The payment will be retried on {0}", [formatDate(date)]));
	emit("changed");
	await load();
}

async function cancelRetry() {
	const current = item.value;
	if (!current) return;
	const result = await busy.run("cancel_retry", () =>
		api.cancelRetry(current.reference_doctype, current.reference_name)
	);
	if (!result) return;
	toast(__("The scheduled retry is cancelled"));
	emit("changed");
	await load();
}

watch(
	() => [props.open, props.reference?.name],
	([open]) => {
		if (open) {
			following.value = null;
			item.value = null;
			collectionDate.value = todayISO(5);
			load();
		}
	},
	{ immediate: true }
);

function optionTitle(option: IssueOption): string {
	switch (option.action) {
		case "retry":
			return option.date && daysFrom(option.date) > 0
				? __("Retry the payment, best on {0}", [formatDate(option.date)])
				: __("Retry the payment now");
		case "re_present":
			return __("Present the debit again");
		case "check_status":
			return __("Ask the gateway for the result");
		case "new_link":
			return __("Send a new payment link");
		case "remind":
			return __("Send a reminder");
		default:
			return __("Open");
	}
}

function optionHint(option: IssueOption): string {
	switch (option.action) {
		case "retry":
			return option.date && daysFrom(option.date) > 0
				? __(
						"A soft decline: the same card often works after payday. Retrying now charges the saved card at once."
				  )
				: __("Charges the customer's saved payment method at once, as a new payment request.");
		case "re_present":
			return __("Adds the invoice to a new direct debit file, under the same mandate.");
		case "check_status":
			return __(
				"The gateway has not answered yet. This asks it now instead of waiting for the next check."
			);
		case "new_link":
			return __("The customer chooses how to pay. The failed or unpaid requests are cancelled.");
		case "remind":
			return __("Opens a draft reminder at the next level, for review.");
		default:
			return "";
	}
}

function optionButton(option: IssueOption): string {
	return {
		retry: __("Retry now"),
		re_present: __("Create the file"),
		check_status: __("Check status"),
		new_link: __("Send link"),
		remind: __("Draft reminder"),
		open: __("Open"),
	}[option.action];
}

async function run(option: IssueOption) {
	const current = item.value;
	if (!current) return;
	const ref = { doctype: current.reference_doctype, name: current.reference_name };
	const request = current.issue?.payment_request || "";

	if (option.action === "retry") {
		const result = await busy.run("retry", () => api.retryPayment(request));
		if (!result) return;
		toast(
			result.status === "Paid"
				? __("Payment {0} succeeded", [result.payment_request])
				: __("Payment {0}: {1}", [result.payment_request, __(result.status)]),
			result.status === "Failed" ? "warning" : "success"
		);
	} else if (option.action === "new_link") {
		const result = await busy.run("new_link", () => api.sendNewPaymentLink(ref.doctype, ref.name));
		if (!result) return;
		toast(__("Payment link sent ({0})", [result.payment_request]));
	} else if (option.action === "re_present") {
		if (!collectionDate.value || collectionDate.value <= todayISO()) {
			toast(__("The collection date must be after today"), "error");
			return;
		}
		const result = await busy.run("re_present", () => api.rePresentDebit(ref.name, collectionDate.value));
		if (!result) return;
		toast(__("Direct debit run {0} created", [result.name]));
		emit("changed");
		emit("close");
		hub.go({ screen: "runs", id: result.name });
		return;
	} else if (option.action === "check_status") {
		const result = await busy.run("check_status", () => api.refreshPaymentStatus(request));
		if (!result) return;
		toast(__("The payment is {0}", [__(result.status)]), "info");
	} else if (option.action === "remind") {
		const result = await busy.run("remind", () => api.createReminder(ref.name));
		if (!result) return;
		emit("close");
		setRoute("Form", "Dunning", result.dunning);
		return;
	}
	emit("changed");
	await load();
}
</script>
