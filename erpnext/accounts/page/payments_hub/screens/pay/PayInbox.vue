<template>
	<div class="flex flex-col gap-4">
		<PageHead
			ref="head"
			:title="__('To pay')"
			:subtitle="
				__('Submitted purchase invoices with an outstanding amount, not yet released to the bank')
			"
		>
			<template #actions>
				<Button variant="outline" :disabled="!rows.length" @click="selectDue">
					{{ __("Select all ready, due by {0}", [formatDate(dueLimit)]) }}
				</Button>
			</template>
		</PageHead>

		<div class="flex flex-wrap items-end gap-3" role="search" :aria-label="__('Filter invoices')">
			<TabButtons v-model="groupBy" :options="groupOptions" :aria-label="__('Group by')" />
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
			:empty-title="__('Nothing left to pay')"
			:empty-text="__('New purchase invoices appear here as soon as they are submitted.')"
			@retry="reload"
		>
			<Panel flush>
				<div class="ph-scroll">
					<table class="ph-table">
						<caption class="sr-only">
							{{
								__("Invoices to pay")
							}}
						</caption>
						<thead>
							<tr>
								<th scope="col" class="w-8">
									<input
										type="checkbox"
										class="ph-focus h-4 w-4"
										:checked="allSelected"
										:indeterminate.prop="someSelected && !allSelected"
										:disabled="!selectable.length"
										:aria-label="__('Select every ready invoice')"
										@change="toggleAll"
									/>
								</th>
								<th scope="col">{{ __("Supplier · invoice") }}</th>
								<th scope="col">{{ __("Due") }}</th>
								<th scope="col">{{ __("Ready to pay") }}</th>
								<th scope="col" class="ph-r">{{ __("Outstanding") }}</th>
								<th scope="col">{{ __("Discount") }}</th>
								<th scope="col">
									<span class="sr-only">{{ __("Actions") }}</span>
								</th>
							</tr>
						</thead>
						<tbody>
							<template v-for="group in groups" :key="group.key">
								<tr class="ph-group">
									<th scope="colgroup" colspan="7" class="!text-left">
										{{ group.label }} ·
										<span class="ph-num">{{ money(group.total) }}</span>
									</th>
								</tr>
								<tr v-for="row in group.rows" :key="row.name">
									<td>
										<input
											type="checkbox"
											class="ph-focus h-4 w-4"
											:checked="selected.has(row.name)"
											:disabled="!isSelectable(row)"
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
											{{ row.name
											}}<template v-if="row.bill_no">
												· {{ __("bill {0}", [row.bill_no]) }}</template
											>
										</button>
									</td>
									<td><DueChip :date="row.due_date" /></td>
									<td>
										<ReadinessChips
											:row="row"
											@fix="fixBankDetails"
											@open-run="(name: string) => hub.go({ screen: 'runs', id: name })"
										/>
									</td>
									<td class="ph-r ph-num">
										{{ formatMoney(row.outstanding_amount, row.currency) }}
									</td>
									<td>
										<Badge
											v-if="row.discount && daysFrom(row.discount.until) >= 0"
											theme="green"
											variant="subtle"
											:label="
												__('−{0}% until {1}', [
													formatNumber(row.discount.percent, 2),
													formatDate(row.discount.until),
												])
											"
										/>
									</td>
									<td class="ph-r">
										<Button
											v-if="isSelectable(row)"
											size="sm"
											variant="ghost"
											:aria-label="__('Add {0} to a payment run', [row.name])"
											@click="openAdd([row])"
										>
											{{ __("Add to run") }}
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
			@clear="selected.clear()"
		>
			<Button variant="solid" @click="openAdd(selectedRows)">
				{{ __("Add {0} to payment run", [selectedRows.length]) }}
			</Button>
		</BulkBar>

		<AddToRunDialog
			v-model:open="adding.open"
			:invoices="adding.invoices"
			:total="adding.total"
			:default-date="adding.date"
			@created="onCreated"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { Badge, Button, TabButtons, TextInput } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import Panel from "../../components/Panel.vue";
import ReadinessChips from "../../components/ReadinessChips.vue";
import DueChip from "../../components/DueChip.vue";
import BulkBar from "../../components/BulkBar.vue";
import AddToRunDialog from "../../components/AddToRunDialog.vue";
import { api } from "../../api";
import { __ } from "../../translation";
import { daysFrom, formatDate, formatMoney, formatNumber, sum, todayISO } from "../../lib/format";
import { openBankDetails, openForm } from "../../lib/desk";
import { useHub, useLoader } from "../../lib/hub";
import { groupByDue } from "../../lib/groups";
import type { Payable } from "../../types";

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);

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
	() => api.getPayables(hub.company.value, { dueBefore: dueBefore.value, supplier: supplier.value }),
	[dueBefore, supplier]
);

const rows = computed(() => data.value || []);
const money = (value: number) => formatMoney(value, hub.currency.value);

const groups = computed(() => {
	if (groupBy.value === "supplier") {
		const map = new Map<string, Payable[]>();
		rows.value.forEach((row) => {
			const key = row.supplier_name || row.supplier;
			map.set(key, [...(map.get(key) || []), row]);
		});
		return [...map.entries()]
			.sort(([a], [b]) => a.localeCompare(b))
			.map(([key, list]) => ({
				key,
				label: key,
				rows: list,
				total: sum(list, (r) => r.outstanding_amount),
			}));
	}
	return groupByDue(rows.value, (row) => row.due_date).map((group) => ({
		...group,
		total: sum(group.rows, (r) => r.outstanding_amount),
	}));
});

// ---- selection ---------------------------------------------------------------

const selected = reactive(new Set<string>());
const isSelectable = (row: Payable) => !row.on_hold && Boolean(row.iban_ok) && !row.in_order;
const selectable = computed(() => rows.value.filter(isSelectable));
const selectedRows = computed(() => rows.value.filter((row) => selected.has(row.name)));
const allSelected = computed(
	() => selectable.value.length > 0 && selectable.value.every((row) => selected.has(row.name))
);
const someSelected = computed(() => selected.size > 0);

// a reload may drop rows: keep only what is still selectable
watch(rows, () => {
	const keep = new Set(selectable.value.map((row) => row.name));
	[...selected].forEach((name) => keep.has(name) || selected.delete(name));
});

function toggle(row: Payable) {
	if (selected.has(row.name)) selected.delete(row.name);
	else selected.add(row.name);
}

function toggleAll() {
	if (allSelected.value) selected.clear();
	else selectable.value.forEach((row) => selected.add(row.name));
}

const dueLimit = computed(() => dueBefore.value || todayISO(7));
function selectDue() {
	selectable.value
		.filter((row) => !row.due_date || row.due_date <= dueLimit.value)
		.forEach((row) => selected.add(row.name));
}

// ---- actions -------------------------------------------------------------------

const adding = reactive({ open: false, invoices: [] as string[], total: 0, date: null as string | null });

function openAdd(list: Payable[]) {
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

function onCreated(name: string) {
	selected.clear();
	hub.go({ screen: "runs", id: name });
}

function fixBankDetails(row: Payable) {
	openBankDetails(row.supplier, row.bank_account);
}

defineExpose({
	focusHeading: () => head.value?.focus(),
	closeOverlays: () => (adding.open = false),
});
</script>
