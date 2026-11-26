<template>
	<div class="flex flex-col gap-4">
		<PageHead
			ref="head"
			:title="__('To pay')"
			:subtitle="
				__(
					'A supplier invoice leaves this list when it is paid, or when the bank has executed the file it is in.'
				)
			"
		>
			<template v-if="view === 'not_paid'" #actions>
				<Button variant="outline" :disabled="!fileableRows.length" @click="selectDue">
					{{ __("Select all ready, due by {0}", [formatDate(dueLimit)]) }}
				</Button>
			</template>
		</PageHead>

		<TabButtons
			:model-value="view"
			:options="viewOptions"
			:aria-label="__('Which supplier invoices to show')"
			class="self-start"
			@update:model-value="(value) => hub.go({ screen: 'inbox', id: String(value) })"
		/>

		<div class="flex flex-wrap items-end gap-3" role="search" :aria-label="__('Filter invoices')">
			<TabButtons
				v-if="view === 'not_paid'"
				v-model="groupBy"
				:options="groupOptions"
				:aria-label="__('Group by')"
			/>
			<TextInput v-model="dueBefore" type="date" :label="__('Due on or before')" class="w-44" />
			<TextInput
				v-model="supplierQuery"
				type="search"
				:label="__('Supplier')"
				:placeholder="__('All suppliers')"
				class="w-56"
			/>
		</div>

		<AsyncState
			:loading="loading"
			:error="error"
			:has-data="Boolean(data)"
			:empty="Boolean(data) && !rows.length"
			:empty-title="emptyTitle"
			:empty-text="emptyText"
			@retry="reload"
		>
			<Panel flush>
				<div class="ph-scroll">
					<table class="ph-table">
						<caption class="sr-only">
							{{
								__("Supplier invoices")
							}}
						</caption>
						<thead>
							<tr>
								<th scope="col" class="w-8">
									<input
										v-if="payableRows.length"
										type="checkbox"
										class="ph-focus h-4 w-4"
										:checked="allSelected"
										:indeterminate.prop="selected.size > 0 && !allSelected"
										:aria-label="__('Select every invoice that can be paid')"
										@change="toggleAll"
									/>
								</th>
								<th scope="col">{{ __("Supplier · invoice") }}</th>
								<th scope="col">{{ __("Reference") }}</th>
								<th scope="col">{{ __("Due") }}</th>
								<th scope="col">{{ __("Ready to pay?") }}</th>
								<th scope="col">{{ __("Pay by") }}</th>
								<th scope="col" class="ph-r">{{ __("Outstanding") }}</th>
								<th scope="col">
									<span class="sr-only">{{ __("Actions") }}</span>
								</th>
							</tr>
						</thead>
						<tbody>
							<template v-for="group in groups" :key="group.key">
								<tr class="ph-group">
									<th scope="colgroup" colspan="8" class="!text-left">
										{{ group.label }}
										<span class="ms-2 font-normal text-ink-gray-5">
											{{ group.rows.length }} ·
											<span class="ph-num">{{ money(group.total) }}</span>
										</span>
									</th>
								</tr>
								<tr v-for="row in group.rows" :key="`${row.name}:${row.in_order || ''}`">
									<td>
										<input
											v-if="canPay(row)"
											type="checkbox"
											class="ph-focus h-4 w-4"
											:checked="selected.has(row.name)"
											:aria-label="
												__('Select {0} {1}', [
													row.supplier_name || row.supplier,
													row.bill_no || row.name,
												])
											"
											@change="toggle(row)"
										/>
									</td>
									<td>
										<p class="font-medium text-ink-gray-9">
											{{ row.supplier_name || row.supplier }}
										</p>
										<button
											type="button"
											class="ph-focus rounded-4 text-xs text-ink-gray-5 underline-offset-2 hover:underline"
											@click="openForm('Purchase Invoice', row.name)"
										>
											{{ row.name }}
										</button>
									</td>
									<td class="text-sm text-ink-gray-7">{{ row.bill_no || "—" }}</td>
									<td><DueChip :date="row.due_date" /></td>
									<td>
										<ReadinessCell
											:item="row"
											@open-run="(name: string) => hub.go({ screen: 'runs', id: name })"
										/>
									</td>
									<td class="text-sm text-ink-gray-7">{{ payByLabel(row) }}</td>
									<td class="ph-r ph-num">
										{{ formatMoney(row.outstanding_amount, row.currency) }}
									</td>
									<td class="ph-r">
										<Button
											size="sm"
											:variant="
												['pay', 'record'].includes(rowAction(row))
													? 'outline'
													: 'ghost'
											"
											:loading="busy.busy.value === `hold:${row.name}`"
											@click="act(row)"
										>
											{{ actionLabel(row) }}
										</Button>
									</td>
								</tr>
							</template>
						</tbody>
					</table>
				</div>
			</Panel>
		</AsyncState>

		<BulkBar
			v-if="selected.size"
			:summary="
				__('{0} selected · {1}', [
					selectedRows.length,
					money(sum(selectedRows, (r) => r.outstanding_amount)),
				])
			"
			:note="selectionNote"
			@clear="selected.clear()"
		>
			<Button variant="outline" @click="openPay(selectedRows)">{{ __("Record payment…") }}</Button>
			<Button v-if="selectedFileable.length" variant="solid" @click="openAdd(selectedFileable)">
				{{ __("Add {0} to a transfer file", [selectedFileable.length]) }}
			</Button>
		</BulkBar>

		<AddToRunDialog
			v-model:open="adding.open"
			:invoices="adding.invoices"
			:total="adding.total"
			:default-date="adding.date"
			@created="onCreated"
		/>
		<PayDialog
			v-model:open="paying.open"
			payment-type="Pay"
			:invoices="paying.invoices"
			:fileable="paying.fileable"
			@recorded="onRecorded"
			@to-file="(names: string[]) => openAdd(rows.filter((row) => names.includes(row.name)))"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { Button, TabButtons, TextInput } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import Panel from "../../components/Panel.vue";
import ReadinessCell from "../../components/ReadinessCell.vue";
import DueChip from "../../components/DueChip.vue";
import BulkBar from "../../components/BulkBar.vue";
import AddToRunDialog from "../../components/AddToRunDialog.vue";
import PayDialog from "../../components/PayDialog.vue";
import { api } from "../../api";
import { __ } from "../../translation";
import { formatDate, formatMoney, sum, todayISO } from "../../lib/format";
import { openBankDetails, openForm, toast } from "../../lib/desk";
import { useBusy, useHub, useLoader } from "../../lib/hub";
import { groupByDue } from "../../lib/groups";
import { canAddToFile, canPay, rowAction } from "../../lib/payables";
import { payView, type PayView } from "../../lib/route";
import type { SupplierItem } from "../../types";

const hub = useHub();
const busy = useBusy();
const head = ref<InstanceType<typeof PageHead> | null>(null);

// ---- views ---------------------------------------------------------------------

const view = computed(() => payView(hub.route.value));
const viewOptions: { label: string; value: PayView }[] = [
	{ label: __("Not paid yet"), value: "not_paid" },
	{ label: __("Blocked"), value: "blocked" },
	{ label: __("In a file"), value: "in_file" },
	{ label: __("Sent to bank"), value: "sent" },
	{ label: __("Returned"), value: "returned" },
];

const EMPTY: Record<PayView, [string, string]> = {
	not_paid: [
		__("Nothing left to pay"),
		__("New purchase invoices appear here as soon as they are submitted."),
	],
	blocked: [__("Nothing blocked"), __("Every invoice left to pay can be paid as it is.")],
	in_file: [
		__("No invoice in a file"),
		__("Invoices added to a transfer file not sent to the bank yet show here."),
	],
	sent: [
		__("Nothing waiting for the bank"),
		__("Released files stay here until the bank statement matches them."),
	],
	returned: [
		__("No returned transfer"),
		__("Transfers the bank sends back show here until they are paid again."),
	],
};
const emptyTitle = computed(() => EMPTY[view.value][0]);
const emptyText = computed(() => EMPTY[view.value][1]);

const groupBy = ref<"due" | "supplier">("due");
const groupOptions = [
	{ label: __("By due date"), value: "due" },
	{ label: __("By supplier"), value: "supplier" },
];
const dueBefore = ref("");
const supplierQuery = ref("");
const supplier = ref("");
let debounce: ReturnType<typeof setTimeout> | undefined;
watch(supplierQuery, (value) => {
	clearTimeout(debounce);
	debounce = setTimeout(() => (supplier.value = value.trim()), 300);
});

const { data, loading, error, reload } = useLoader(
	() =>
		api.getSupplierItems(hub.company.value, view.value, {
			dueBefore: dueBefore.value,
			supplier: supplier.value,
		}),
	[view, dueBefore, supplier]
);

const rows = computed(() => data.value || []);
const money = (value: number) => formatMoney(value, hub.currency.value);

const groups = computed(() => {
	const withTotal = (list: { key: string; label: string; rows: SupplierItem[] }[]) =>
		list.map((group) => ({ ...group, total: sum(group.rows, (r) => r.outstanding_amount) }));
	if (view.value === "not_paid" && groupBy.value === "supplier") {
		const map = new Map<string, SupplierItem[]>();
		rows.value.forEach((row) => {
			const key = row.supplier_name || row.supplier;
			map.set(key, [...(map.get(key) || []), row]);
		});
		return withTotal(
			[...map.entries()]
				.sort(([a], [b]) => a.localeCompare(b))
				.map(([key, list]) => ({ key, label: key, rows: list }))
		);
	}
	return withTotal(
		groupByDue(
			rows.value,
			(row) => row.due_date,
			(row) => row.readiness.blocked
		)
	);
});

function payByLabel(row: SupplierItem): string {
	if (!row.pay_by.transfer) return row.pay_by.mode || "";
	return row.pay_by.mode || __("SEPA transfer");
}

function actionLabel(row: SupplierItem): string {
	switch (rowAction(row)) {
		case "pay":
			return __("Pay…");
		case "record":
			return __("Record…");
		case "approve":
			return hub.context.value?.can_approve ? __("Approve…") : __("Open file");
		case "open_file":
			return __("Open file");
		case "release_hold":
			return __("Release hold");
		case "fix_bank":
			return __("Fix bank details");
	}
}

// ---- selection -----------------------------------------------------------------

const selected = reactive(new Set<string>());
const payableRows = computed(() => rows.value.filter(canPay));
const fileableRows = computed(() => rows.value.filter(canAddToFile));
const selectedRows = computed(() => rows.value.filter((row) => selected.has(row.name)));
const selectedFileable = computed(() => selectedRows.value.filter(canAddToFile));
const allSelected = computed(
	() => payableRows.value.length > 0 && payableRows.value.every((row) => selected.has(row.name))
);
const selectionNote = computed(() => {
	const other = selectedRows.value.length - selectedFileable.value.length;
	if (!other) return __("{0} can go in a SEPA file", [selectedFileable.value.length]);
	return __("{0} can go in a SEPA file · {1} cannot", [selectedFileable.value.length, other]);
});

// a reload or another view drops rows: keep only what can still be paid
watch(rows, () => {
	const keep = new Set(payableRows.value.map((row) => row.name));
	[...selected].forEach((name) => keep.has(name) || selected.delete(name));
});

function toggle(row: SupplierItem) {
	if (selected.has(row.name)) selected.delete(row.name);
	else selected.add(row.name);
}

function toggleAll() {
	if (allSelected.value) selected.clear();
	else payableRows.value.forEach((row) => selected.add(row.name));
}

const dueLimit = computed(() => dueBefore.value || todayISO(7));
function selectDue() {
	fileableRows.value
		.filter((row) => !row.due_date || row.due_date <= dueLimit.value)
		.forEach((row) => selected.add(row.name));
}

// ---- actions -------------------------------------------------------------------

function act(row: SupplierItem) {
	switch (rowAction(row)) {
		case "pay":
		case "record":
			return openPay([row]);
		case "approve":
		case "open_file":
			return row.order && hub.go({ screen: "runs", id: row.order.name });
		case "release_hold":
			return releaseHold(row);
		case "fix_bank":
			return openBankDetails(row.supplier, row.bank_account);
	}
}

async function releaseHold(row: SupplierItem) {
	const result = await busy.run(`hold:${row.name}`, () => api.releaseHold(row.name));
	if (!result) return;
	toast(__("{0} is no longer on hold", [row.name]));
	reload();
}

const adding = reactive({ open: false, invoices: [] as string[], total: 0, date: null as string | null });

function openAdd(list: SupplierItem[]) {
	if (!list.length) return;
	adding.invoices = list.map((row) => row.name);
	adding.total = sum(list, (row) => row.outstanding_amount);
	// the earliest due date among the selection, so nothing is paid late by default
	adding.date =
		list
			.map((row) => row.due_date)
			.filter(Boolean)
			.sort()[0] || null;
	adding.open = true;
}

const paying = reactive({ open: false, invoices: [] as string[], fileable: [] as string[] });

function openPay(list: SupplierItem[]) {
	if (!list.length) return;
	paying.invoices = list.map((row) => row.name);
	paying.fileable = list.filter(canAddToFile).map((row) => row.name);
	paying.open = true;
}

function onCreated(name: string) {
	selected.clear();
	hub.go({ screen: "runs", id: name });
}

function onRecorded() {
	selected.clear();
	reload();
}

defineExpose({
	focusHeading: () => head.value?.focus(),
	closeOverlays: () => {
		adding.open = false;
		paying.open = false;
	},
});
</script>
