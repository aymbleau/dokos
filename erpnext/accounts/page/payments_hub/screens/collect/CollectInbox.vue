<template>
	<div class="flex flex-col gap-4">
		<PageHead
			ref="head"
			:title="__('To collect')"
			:subtitle="__('Customer payments that failed or are stuck, and every unpaid sales invoice')"
		/>

		<TabButtons
			:model-value="view"
			:options="viewOptions"
			:aria-label="__('Which customer payments to show')"
			class="self-start"
			@update:model-value="(value) => hub.go({ screen: 'inbox', id: String(value) })"
		/>

		<AsyncState
			v-if="view !== 'open'"
			:loading="issuesLoading"
			:error="issuesError"
			:has-data="Boolean(issues)"
			:empty="Boolean(issues) && !viewIssues.length"
			:empty-title="emptyTitle"
			:empty-text="emptyText"
			@retry="reloadIssues"
		>
			<CustomerIssueTable
				:items="viewIssues"
				:currency="hub.currency.value"
				:caption="__('Customer payments to follow up')"
				:busy-key="busy.busy.value"
				@open="openPanel"
				@act="act"
			/>
		</AsyncState>

		<AsyncState
			v-else
			:loading="loading"
			:error="error"
			:has-data="Boolean(data)"
			:empty="Boolean(data) && !rows.length"
			:empty-title="__('Nothing to collect')"
			:empty-text="__('Every submitted sales invoice is paid.')"
			@retry="reload"
		>
			<Panel flush>
				<div class="ph-scroll">
					<table class="ph-table">
						<caption class="sr-only">
							{{
								__("Invoices to collect")
							}}
						</caption>
						<thead>
							<tr>
								<th scope="col" class="w-8">
									<input
										type="checkbox"
										class="ph-focus h-4 w-4"
										:checked="allSelected"
										:indeterminate.prop="selected.size > 0 && !allSelected"
										:disabled="!debitable.length"
										:aria-label="__('Select every invoice with an active mandate')"
										@change="toggleAll"
									/>
								</th>
								<th scope="col">{{ __("Customer · invoice") }}</th>
								<th scope="col">{{ __("Due") }}</th>
								<th scope="col">{{ __("Risk") }}</th>
								<th scope="col">{{ __("Payment method") }}</th>
								<th scope="col" class="ph-r">{{ __("Outstanding") }}</th>
								<th scope="col">{{ __("Next action") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="row in rows" :key="row.name">
								<td>
									<input
										type="checkbox"
										class="ph-focus h-4 w-4"
										:checked="selected.has(row.name)"
										:disabled="!canDebit(row)"
										:aria-label="
											__('Collect {0} {1} by direct debit', [
												row.customer_name || row.customer,
												row.name,
											])
										"
										@change="toggle(row)"
									/>
								</td>
								<td>
									<p class="flex flex-wrap items-center gap-1.5">
										<button
											type="button"
											class="ph-focus rounded-4 text-left font-medium text-ink-gray-9 underline-offset-2 hover:underline"
											:aria-label="__('Open the details of {0}', [row.name])"
											@click="
												openPanel({
													reference_doctype: 'Sales Invoice',
													reference_name: row.name,
												})
											"
										>
											{{ row.customer_name || row.customer }}
										</button>
										<StatusPill
											v-if="issueOf(row.name)"
											:status="
												issueOf(row.name)?.kind === 'returned'
													? 'Returned'
													: issueOf(row.name)?.kind === 'failed'
													? 'Failed'
													: issueOf(row.name)?.kind === 'at_risk' ||
													  issueOf(row.name)?.kind === 'no_follow_up'
													? 'At risk'
													: 'Pending'
											"
										/>
									</p>
									<button
										type="button"
										class="ph-focus rounded-4 text-xs text-ink-gray-5 underline-offset-2 hover:underline"
										@click="openForm('Sales Invoice', row.name)"
									>
										{{ row.name }}
									</button>
									<span v-if="row.dunning_count" class="text-xs text-ink-gray-5">
										· {{ __("{0} reminders sent", [row.dunning_count]) }}
									</span>
								</td>
								<td><DueChip :date="row.due_date" /></td>
								<td><RiskBadge :risk="row.risk" /></td>
								<td>
									<Badge
										v-if="mandateActive(row)"
										theme="green"
										variant="subtle"
										:label="__('Mandate · {0}', [row.mandate?.sequence || 'RCUR'])"
									/>
									<Badge
										v-else-if="row.mandate"
										theme="amber"
										variant="subtle"
										:label="__('Mandate {0}', [__(row.mandate.status)])"
									/>
									<Badge
										v-else-if="row.is_public"
										theme="gray"
										variant="subtle"
										:label="__('Public buyer')"
									/>
									<Badge v-else theme="gray" variant="subtle" :label="__('No mandate')" />
								</td>
								<td class="ph-r ph-num">
									{{ formatMoney(row.outstanding_amount, row.currency) }}
								</td>
								<td>
									<div class="flex flex-wrap items-center gap-1.5">
										<Button
											v-if="issueOf(row.name)"
											size="sm"
											variant="outline"
											@click="
												openPanel({
													reference_doctype: 'Sales Invoice',
													reference_name: row.name,
												})
											"
										>
											{{ __("What to do…") }}
										</Button>
										<button
											v-else-if="row.in_direct_debit"
											type="button"
											class="ph-focus rounded-4"
											@click="
												hub.go({ screen: 'runs', id: String(row.in_direct_debit) })
											"
										>
											<Badge
												theme="blue"
												variant="subtle"
												:label="__('In {0}', [String(row.in_direct_debit)])"
											/>
										</button>
										<span v-else-if="mandateActive(row)" class="text-xs text-ink-gray-6">
											{{
												selected.has(row.name)
													? __("In the selection")
													: __("Select to debit")
											}}
										</span>
										<Badge
											v-else-if="row.is_public"
											theme="gray"
											variant="subtle"
											:label="__('Chorus Pro')"
											:title="__('Public buyers pay through Chorus Pro')"
										/>
										<template v-else>
											<button
												v-if="row.payment_request"
												type="button"
												class="ph-focus rounded-4"
												@click="openForm('Payment Request', row.payment_request)"
											>
												<Badge
													theme="blue"
													variant="subtle"
													:label="__('Link sent')"
												/>
											</button>
											<Button
												v-else
												size="sm"
												variant="outline"
												:loading="busy.busy.value === `link:${row.name}`"
												@click="sendLink(row)"
											>
												{{ __("Send payment link") }}
											</Button>
											<Button
												v-if="daysFrom(row.due_date) < 0"
												size="sm"
												variant="ghost"
												:loading="busy.busy.value === `dun:${row.name}`"
												@click="remind(row)"
											>
												{{ __("Reminder {0}", [(row.dunning_count || 0) + 1]) }}
											</Button>
										</template>
									</div>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</Panel>
		</AsyncState>

		<BulkBar
			v-if="selected.size"
			:summary="
				__('{0} to debit · {1}', [
					selectedRows.length,
					formatMoney(
						sum(selectedRows, (r) => r.outstanding_amount),
						hub.currency.value
					),
				])
			"
			@clear="selected.clear()"
		>
			<Button variant="solid" @click="creating.open = true">{{ __("Create direct debit run") }}</Button>
		</BulkBar>

		<Dialog v-model:open="creating.open" :title="__('New direct debit run')" size="sm">
			<template #default>
				<form class="flex flex-col gap-3" @submit.prevent="createRun">
					<p class="text-sm text-ink-gray-6">
						{{
							__("{0} invoices · {1}. Each customer is debited under their active mandate.", [
								selectedRows.length,
								formatMoney(
									sum(selectedRows, (r) => r.outstanding_amount),
									hub.currency.value
								),
							])
						}}
					</p>
					<TextInput
						v-model="creating.date"
						type="date"
						:label="__('Collection date')"
						required
						:min="todayISO(1)"
					/>
					<p
						v-if="creating.error"
						role="alert"
						class="rounded-5 bg-surface-red-1 px-3 py-2 text-sm text-ink-red-7"
					>
						{{ creating.error }}
					</p>
				</form>
			</template>
			<template #actions>
				<div class="flex justify-end gap-2">
					<Button variant="ghost" @click="creating.open = false">{{ __("Cancel") }}</Button>
					<Button variant="solid" :loading="busy.busy.value === 'create'" @click="createRun">{{
						__("Create run")
					}}</Button>
				</div>
			</template>
		</Dialog>

		<CustomerPanel
			:open="panel.open"
			:reference="panel.reference"
			@close="panel.open = false"
			@changed="reloadAll"
			@record="openReceive"
		/>
		<PayDialog
			v-model:open="receiving.open"
			payment-type="Receive"
			:invoices="receiving.invoices"
			@recorded="reloadAll"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { Badge, Button, Dialog, TabButtons, TextInput } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import Panel from "../../components/Panel.vue";
import DueChip from "../../components/DueChip.vue";
import BulkBar from "../../components/BulkBar.vue";
import CustomerIssueTable from "../../components/CustomerIssueTable.vue";
import CustomerPanel from "../../components/CustomerPanel.vue";
import PayDialog from "../../components/PayDialog.vue";
import RiskBadge from "../../components/RiskBadge.vue";
import StatusPill from "../../components/StatusPill.vue";
import { api } from "../../api";
import { __ } from "../../translation";
import { daysFrom, formatMoney, sum, todayISO } from "../../lib/format";
import { openForm, setRoute, toast } from "../../lib/desk";
import { useBusy, useHub, useLoader } from "../../lib/hub";
import { issuesForView } from "../../lib/issues";
import { collectView } from "../../lib/route";
import type { CustomerIssue, Receivable } from "../../types";

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const busy = useBusy();

const { data, loading, error, reload } = useLoader(() => api.getReceivables(hub.company.value));
const rows = computed(() => data.value || []);

// ---- views: what needs a person, failed, pending, every open invoice
const view = computed(() => collectView(hub.route.value));
const {
	data: issues,
	loading: issuesLoading,
	error: issuesError,
	reload: reloadIssues,
} = useLoader(() => api.getCustomerIssues(hub.company.value), [hub.updates]);
const issueItems = computed(() => issues.value?.items || []);
const viewIssues = computed(() => issuesForView(issueItems.value, view.value));
const issueByInvoice = computed(
	() =>
		new Map(
			issueItems.value
				.filter((item) => item.reference_doctype === "Sales Invoice" && item.kind !== "waiting")
				.map((item) => [item.reference_name, item])
		)
);
const issueOf = (invoice: string) => issueByInvoice.value.get(invoice);

const viewOptions = computed(() => {
	const count = (n: number | undefined) => (issues.value ? ` (${n ?? 0})` : "");
	return [
		{
			value: "action",
			label: __("Needs action") + count(issuesForView(issueItems.value, "action").length),
		},
		{ value: "failed", label: __("Failed") + count(issues.value?.counts.failed) },
		{ value: "risk", label: __("At risk") + count(issuesForView(issueItems.value, "risk").length) },
		{
			value: "pending",
			label: __("Pending", undefined, "Payments Hub") + count(issues.value?.counts.pending),
		},
		{ value: "open", label: __("All open") + (data.value ? ` (${rows.value.length})` : "") },
	];
});
const emptyTitle = computed(
	() =>
		({
			action: __("No customer payment needs you"),
			failed: __("No failed payment"),
			risk: __("No invoice at high risk"),
			pending: __("No payment waiting for a result"),
			open: "",
		}[view.value])
);

const emptyText = computed(() =>
	view.value === "risk"
		? __("Invoices with a risk score of 70 or more show up here, with what makes the score.")
		: __("Failed and stuck payments show up here as soon as the gateway or the bank reports them.")
);

function reloadAll() {
	reload();
	reloadIssues();
}

// ---- detail panel and the quick actions of the list
const panel = reactive({
	open: false,
	reference: null as { doctype: string; name: string } | null,
});

function openPanel(item: Pick<CustomerIssue, "reference_doctype" | "reference_name">) {
	panel.reference = { doctype: item.reference_doctype, name: item.reference_name };
	panel.open = true;
}

// money received outside the hub: the Pay dialog, in "received" mode
const receiving = reactive({ open: false, invoices: [] as string[] });
function openReceive(invoice: string) {
	panel.open = false;
	receiving.invoices = [invoice];
	receiving.open = true;
}

async function act(item: CustomerIssue) {
	const action = item.next_step.action;
	const key = `${action}:${item.key}`;
	if (action === "check_status" && item.payment_request) {
		const request = item.payment_request;
		const result = await busy.run(key, () => api.refreshPaymentStatus(request));
		if (!result) return;
		toast(__("The payment is {0}", [__(result.status)]), "info");
		reloadIssues();
	} else if (action === "remind") {
		const result = await busy.run(key, () => api.createReminder(item.reference_name));
		if (!result) return;
		setRoute("Form", "Dunning", result.dunning);
	} else if (action === "open") {
		openForm(item.reference_doctype, item.reference_name);
	} else {
		// retry, re-present and a new link are decided in the panel: a new link emails the customer,
		// a retry charges their card, a re-presented debit needs a date
		openPanel(item);
	}
}

const mandateActive = (row: Receivable) => /^active$/i.test(row.mandate?.status || "");
const canDebit = (row: Receivable) => mandateActive(row) && !row.in_direct_debit;

const selected = reactive(new Set<string>());
const debitable = computed(() => rows.value.filter(canDebit));
const selectedRows = computed(() => rows.value.filter((row) => selected.has(row.name)));
const allSelected = computed(
	() => debitable.value.length > 0 && debitable.value.every((row) => selected.has(row.name))
);

watch(rows, () => {
	const keep = new Set(debitable.value.map((row) => row.name));
	[...selected].forEach((name) => keep.has(name) || selected.delete(name));
});

function toggle(row: Receivable) {
	if (selected.has(row.name)) selected.delete(row.name);
	else selected.add(row.name);
}

function toggleAll() {
	if (allSelected.value) selected.clear();
	else debitable.value.forEach((row) => selected.add(row.name));
}

async function sendLink(row: Receivable) {
	const result = await busy.run(`link:${row.name}`, () => api.sendPaymentLink(row.name));
	if (!result) return;
	toast(__("Payment link sent for {0}", [row.name]));
	row.payment_request = result.payment_request;
}

async function remind(row: Receivable) {
	const result = await busy.run(`dun:${row.name}`, () => api.createReminder(row.name));
	if (!result) return;
	toast(__("Reminder {0} created", [result.dunning]));
	setRoute("Form", "Dunning", result.dunning);
}

// a SEPA core debit is presented at least one business day ahead
const creating = reactive({ open: false, date: todayISO(5), error: null as string | null });
watch(
	() => creating.open,
	(open) => {
		if (open) creating.error = null;
	}
);

async function createRun() {
	creating.error = null;
	if (!creating.date || creating.date <= todayISO()) {
		creating.error = __("The collection date must be after today");
		return;
	}
	const invoices = selectedRows.value.map((row) => row.name);
	const result = await busy.run("create", () =>
		api.createDirectDebitRun(hub.company.value, invoices, creating.date)
	);
	if (!result) return;
	creating.open = false;
	selected.clear();
	toast(__("Direct debit run {0} created", [result.name]));
	hub.go({ screen: "runs", id: result.name });
}

defineExpose({
	focusHeading: () => head.value?.focus(),
	closeOverlays: () => {
		creating.open = false;
		panel.open = false;
		receiving.open = false;
	},
});
</script>
