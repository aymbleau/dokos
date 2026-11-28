<template>
	<div class="flex flex-col gap-4">
		<PageHead
			ref="head"
			:title="__('Needs action')"
			:subtitle="
				__(
					'Customer and supplier payments that need a person. An item stays until it is resolved, or until someone snoozes it with a date.'
				)
			"
		>
			<template #actions>
				<TabButtons
					:model-value="filter"
					:options="filterOptions"
					:aria-label="__('Which items to show')"
					@update:model-value="(value) => (filter = value as ItemFilter)"
				/>
			</template>
		</PageHead>

		<AsyncState
			:loading="loading && !data"
			:error="error"
			:has-data="Boolean(data)"
			:loading-text="__('Looking for what needs you...')"
			@retry="reload"
		>
			<template v-if="data">
				<div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
					<template v-if="data.sides.customers">
						<KpiTile
							:label="__('Failed collections')"
							:value="String(data.tiles.failed.count)"
							:foot="formatMoney(data.tiles.failed.amount, hub.currency.value)"
							tone="red"
							@select="hub.go({ lane: 'collect', screen: 'inbox', id: 'failed' })"
						/>
						<KpiTile
							:label="__('High-risk receivables')"
							:value="String(data.tiles.risk.count)"
							:foot="formatMoney(data.tiles.risk.amount, hub.currency.value)"
							tone="amber"
							@select="hub.go({ lane: 'collect', screen: 'inbox', id: 'risk' })"
						/>
						<KpiTile
							:label="__('Pending confirmation')"
							:value="String(data.tiles.pending.count)"
							:foot="formatMoney(data.tiles.pending.amount, hub.currency.value)"
							tone="gray"
							@select="hub.go({ lane: 'collect', screen: 'inbox', id: 'pending' })"
						/>
					</template>
					<KpiTile
						v-if="data.sides.suppliers"
						:label="__('Supplier payments due in 7 days')"
						:value="formatMoney(data.tiles.due.amount, hub.currency.value)"
						:foot="__('{0} invoices, overdue ones included', [data.tiles.due.count])"
						tone="blue"
						@select="hub.go({ lane: 'pay', screen: 'inbox', id: 'not_paid' })"
					/>
				</div>

				<div class="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
					<div class="min-w-0">
						<ActionItemTable
							v-if="visible.length"
							:items="visible"
							:currency="hub.currency.value"
							:busy-key="busy.busy.value"
							@open="openItem"
							@act="act"
							@follow-up="openFollowUp"
						/>
						<Panel v-else>
							<p class="font-medium text-ink-gray-9">{{ emptyTitle }}</p>
							<p class="mt-1 text-sm text-ink-gray-6">{{ emptyText }}</p>
						</Panel>
					</div>

					<aside class="flex flex-col gap-4" :aria-label="__('Cash, files and snoozed items')">
						<Panel :title="__('Cash in the next 7 days')">
							<dl class="flex flex-col gap-1.5 text-sm">
								<div class="flex justify-between gap-3">
									<dt class="text-ink-gray-6">{{ __("Bank balance today") }}</dt>
									<dd class="ph-num text-ink-gray-9">
										{{ formatMoney(data.cash.balance, hub.currency.value) }}
									</dd>
								</div>
								<div class="flex justify-between gap-3">
									<dt class="text-ink-gray-6">{{ __("Customer invoices due") }}</dt>
									<dd class="ph-num text-ink-green-7">
										+{{ formatMoney(data.cash.expected_in, hub.currency.value) }}
									</dd>
								</div>
								<div class="flex justify-between gap-3">
									<dt class="text-ink-gray-6">{{ __("Supplier invoices due") }}</dt>
									<dd class="ph-num text-ink-gray-8">
										−{{ formatMoney(data.cash.due_out, hub.currency.value) }}
									</dd>
								</div>
								<div class="flex justify-between gap-3">
									<dt class="text-ink-gray-6">
										{{ __("Released files not debited yet") }}
									</dt>
									<dd class="ph-num text-ink-gray-8">
										−{{ formatMoney(data.cash.released, hub.currency.value) }}
									</dd>
								</div>
								<div
									class="flex justify-between gap-3 border-t border-outline-gray-1 pt-1.5 font-semibold"
								>
									<dt class="text-ink-gray-8">
										{{ __("On {0}", [formatDate(data.cash.until)]) }}
									</dt>
									<dd
										class="ph-num"
										:class="
											data.cash.projected < 0 ? 'text-ink-red-7' : 'text-ink-gray-9'
										"
									>
										{{ formatMoney(data.cash.projected, hub.currency.value) }}
									</dd>
								</div>
							</dl>
							<Button
								size="sm"
								variant="ghost"
								class="mt-2"
								@click="setRoute('cash-flow-forecast')"
							>
								{{ __("Treasury · Cash Flow") }}
							</Button>
						</Panel>

						<Panel :title="__('Payment files in progress')" flush>
							<p v-if="!data.files.length" class="px-4 py-3 text-sm text-ink-gray-5">
								{{ __("No payment file in progress") }}
							</p>
							<ul v-else class="divide-y divide-outline-gray-1">
								<li
									v-for="file in data.files"
									:key="file.name"
									class="flex items-center gap-2 px-4 py-2"
								>
									<div class="min-w-0 flex-1">
										<button
											type="button"
											class="ph-focus rounded-4 text-sm font-medium text-ink-gray-9 underline-offset-2 hover:underline"
											@click="
												hub.go({ lane: file.lane, screen: 'runs', id: file.name })
											"
										>
											{{ file.name }}
										</button>
										<p class="text-xs text-ink-gray-5">
											{{ file.lane === "pay" ? __("Transfers") : __("Direct debits") }}
											· {{ formatDate(file.execution_date) }} ·
											{{ formatMoney(file.total, hub.currency.value) }}
										</p>
									</div>
									<StatusPill
										:status="
											file.approval_status === 'Pending'
												? 'Pending approval'
												: file.status
										"
									/>
								</li>
							</ul>
						</Panel>

						<Panel :title="__('Snoozed')" flush>
							<p v-if="!data.parked.length" class="px-4 py-3 text-sm text-ink-gray-5">
								{{ __("Nothing snoozed") }}
							</p>
							<ul v-else class="divide-y divide-outline-gray-1">
								<li
									v-for="item in data.parked"
									:key="item.key"
									class="flex items-start gap-2 px-4 py-2"
								>
									<div class="min-w-0 flex-1">
										<p class="truncate text-sm font-medium text-ink-gray-9">
											{{ item.party_name || item.party || item.reference_name }}
										</p>
										<p class="text-xs text-ink-gray-5">
											{{ item.reference_name }} ·
											{{
												item.retry
													? __("retry on {0}", [formatDate(item.until)])
													: __("back on {0}", [formatDate(item.until)])
											}}
										</p>
										<p v-if="item.reason" class="text-xs text-ink-gray-6">
											{{ item.reason }}
										</p>
									</div>
									<Button
										size="sm"
										variant="ghost"
										:loading="busy.busy.value === `wake:${item.key}`"
										@click="unpark(item)"
									>
										{{ item.retry ? __("Cancel retry") : __("Bring back") }}
									</Button>
								</li>
							</ul>
						</Panel>

						<Panel>
							<Switch
								:model-value="digest"
								:label="__('Email me a daily digest')"
								:description="
									__(
										'At 08:00: new failures, items back from a snooze, files to approve, supplier invoices due tomorrow.'
									)
								"
								:disabled="busy.busy.value === 'digest'"
								@update:model-value="setDigest"
							/>
						</Panel>
					</aside>
				</div>
			</template>
		</AsyncState>

		<CustomerPanel
			:open="panel.open"
			:reference="panel.reference"
			@close="panel.open = false"
			@changed="reload"
			@record="openReceive"
		/>
		<PayDialog
			v-model:open="paying.open"
			:payment-type="paying.type"
			:invoices="paying.invoices"
			@recorded="reload"
		/>
		<PayrollDialog v-model:open="payroll.open" :journal-entry="payroll.journalEntry" @recorded="reload" />
		<ExpenseClaimsDialog v-model:open="reimbursing.open" :claim="reimbursing.claim" />
		<ConfirmIbanDialog
			v-model:open="confirming.open"
			:bank-account="confirming.change?.bank_account || null"
			@confirmed="reload"
		/>
		<FollowUpDialog
			v-model:open="following.open"
			:reference="following.reference"
			:follow-up="following.state"
			:initial-mode="following.mode"
			@done="reload"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { Button, Switch, TabButtons } from "frappe-ui";
import PageHead from "../components/PageHead.vue";
import AsyncState from "../components/AsyncState.vue";
import Panel from "../components/Panel.vue";
import KpiTile from "../components/KpiTile.vue";
import StatusPill from "../components/StatusPill.vue";
import ActionItemTable from "../components/ActionItemTable.vue";
import CustomerPanel from "../components/CustomerPanel.vue";
import PayDialog from "../components/PayDialog.vue";
import FollowUpDialog from "../components/FollowUpDialog.vue";
import ConfirmIbanDialog from "../components/ConfirmIbanDialog.vue";
import ExpenseClaimsDialog from "../components/ExpenseClaimsDialog.vue";
import PayrollDialog from "../components/PayrollDialog.vue";
import { api } from "../api";
import { __ } from "../translation";
import { formatDate, formatMoney } from "../lib/format";
import { openBankDetails, openForm, setRoute, toast } from "../lib/desk";
import { useBusy, useHub, useLoader } from "../lib/hub";
import { filterItems, itemAction, type ItemFilter } from "../lib/actions";
import type {
	ActionItem,
	FollowUpDoctype,
	FollowUpMode,
	FollowUpState,
	IbanChange,
	ParkedItem,
	PaymentType,
} from "../types";

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const busy = useBusy();

const { data, loading, error, reload } = useLoader(
	() => api.getActionItems(hub.company.value),
	[hub.updates]
);

watch(data, (value) => {
	if (value) hub.actionCount.value = value.items.length;
});

// ---- filter: everything, mine, one side
const filter = ref<ItemFilter>("all");
const user = computed(() => hub.context.value?.user || "");
const visible = computed(() => filterItems(data.value?.items || [], filter.value, user.value));
const filterOptions = computed(() => {
	const items = data.value?.items || [];
	const count = (value: ItemFilter) =>
		data.value ? ` (${filterItems(items, value, user.value).length})` : "";
	const options = [
		{ value: "all", label: __("All") + count("all") },
		{ value: "mine", label: __("Mine") + count("mine") },
	];
	// a user who sees one side only has nothing to split
	if (data.value?.sides.customers && data.value?.sides.suppliers)
		options.push(
			{ value: "customers", label: __("Customers") + count("customers") },
			{ value: "suppliers", label: __("Suppliers") + count("suppliers") }
		);
	return options;
});
const emptyTitle = computed(() =>
	filter.value === "mine" ? __("Nothing assigned to you") : __("Nothing needs you right now")
);
const emptyText = computed(() =>
	filter.value === "mine"
		? __("Items show up here when a colleague makes you their owner.")
		: __("Failed payments, late invoices and files to approve show up here as soon as they happen.")
);

// ---- the row's action
const panel = reactive({ open: false, reference: null as { doctype: string; name: string } | null });
const paying = reactive({ open: false, type: "Pay" as PaymentType, invoices: [] as string[] });

function openItem(item: ActionItem) {
	if (item.side === "customer") {
		panel.reference = { doctype: item.reference_doctype, name: item.reference_name };
		panel.open = true;
	} else if (item.file) {
		hub.go({ lane: "pay", screen: "runs", id: item.file.name });
	} else {
		openForm(item.reference_doctype, item.reference_name);
	}
}

function openReceive(invoice: string) {
	panel.open = false;
	paying.type = "Receive";
	paying.invoices = [invoice];
	paying.open = true;
}

async function act(item: ActionItem) {
	const action = itemAction(item);
	if (item.side === "customer") {
		const issue = item.customer;
		if (action === "check_status" && issue.payment_request) {
			const request = issue.payment_request;
			const result = await busy.run(item.key, () => api.refreshPaymentStatus(request));
			if (!result) return;
			toast(__("The payment is {0}", [__(result.status)]), "info");
			reload();
		} else if (action === "remind") {
			const result = await busy.run(item.key, () => api.createReminder(item.reference_name));
			if (result) setRoute("Form", "Dunning", result.dunning);
		} else {
			// retry, re-present and a new link are decided in the panel: they charge, email or need a date
			openItem(item);
		}
		return;
	}
	if (action === "pay") {
		paying.type = "Pay";
		paying.invoices = [item.reference_name];
		paying.open = true;
	} else if (action === "fix_bank" && item.party) {
		openBankDetails(item.party, item.supplier?.bank_account);
	} else if (action === "release_hold") {
		const result = await busy.run(item.key, () => api.releaseHold(item.reference_name));
		if (!result) return;
		toast(__("{0} is no longer on hold", [item.reference_name]));
		reload();
	} else if (action === "open_file" && item.file) {
		hub.go({ lane: "pay", screen: "runs", id: item.file.name });
	} else if (action === "match_bank") {
		setRoute("bank-reconciliation");
	} else if (action === "confirm_iban" && item.iban) {
		confirming.change = item.iban;
		confirming.open = true;
	} else if (action === "pay_salaries") {
		payroll.journalEntry = item.reference_name;
		payroll.open = true;
	} else if (action === "reimburse") {
		reimbursing.claim = item.reference_name;
		reimbursing.open = true;
	}
}

// ---- approved expense claims, reimbursed by a SEPA file
const reimbursing = reactive({ open: false, claim: null as string | null });

// ---- salaries of a payroll journal entry, transferred outside Dokos
const payroll = reactive({ open: false, journalEntry: null as string | null });

// ---- a changed supplier IBAN, confirmed with the supplier before any transfer
const confirming = reactive({ open: false, change: null as IbanChange | null });

// ---- follow up: owner, snooze, note
const following = reactive({
	open: false,
	mode: "snooze" as FollowUpMode,
	reference: null as { doctype: FollowUpDoctype; name: string; label: string } | null,
	state: null as FollowUpState | null,
});

function openFollowUp(item: ActionItem) {
	following.reference = {
		doctype: item.reference_doctype as FollowUpDoctype,
		name: item.reference_name,
		label: item.party_name || item.party || item.reference_name,
	};
	following.state = item.follow_up;
	following.mode = "snooze";
	following.open = true;
}

async function unpark(item: ParkedItem) {
	const result = await busy.run(`wake:${item.key}`, () =>
		item.retry
			? api.cancelRetry(item.reference_doctype, item.reference_name)
			: api.wake(item.reference_doctype, item.reference_name)
	);
	if (!result) return;
	toast(
		item.retry
			? __("The retry of {0} is cancelled", [item.reference_name])
			: __("{0} is back in Needs action", [item.reference_name])
	);
	reload();
}

// ---- the daily digest
const digest = ref(Boolean(hub.context.value?.digest));
async function setDigest(value: boolean) {
	const result = await busy.run("digest", () => api.setDigest(value));
	if (!result) return;
	digest.value = result.digest;
	if (hub.context.value) hub.context.value.digest = result.digest;
	toast(result.digest ? __("You will get the digest every morning") : __("The daily digest is stopped"));
}

defineExpose({
	focusHeading: () => head.value?.focus(),
	closeOverlays: () => {
		panel.open = false;
		paying.open = false;
		following.open = false;
	},
});
</script>
