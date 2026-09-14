<template>
	<Dialog :open="open" :title="label" size="3xl" @update:open="(value) => emit('update:open', value)">
		<template #default>
			<div v-if="loading" class="py-8 text-center text-sm text-ink-gray-5">{{ __("Loading...") }}</div>
			<div v-else-if="details" class="flex flex-col gap-3">
				<div class="flex flex-wrap items-center gap-2 text-sm text-ink-gray-6">
					<Badge
						:theme="
							details.period.band === 'past'
								? 'gray'
								: details.period.band === 'current'
								? 'blue'
								: 'green'
						"
						>{{ bandLabel }}</Badge
					>
					<span v-if="details.items.length">{{
						__("{0} expected: {1}", [details.items.length, formatMoney(expectedTotal, currency)])
					}}</span>
					<span v-if="details.transactions.length">{{
						__("{0} bank movements: {1}", [
							details.transactions.length,
							formatMoney(actualTotal, currency),
						])
					}}</span>
				</div>

				<TabButtons v-model="tab" :options="tabs" />

				<div v-if="tab === 'items'">
					<div v-if="!details.items.length" class="py-6 text-center text-sm text-ink-gray-5">
						{{ __("Nothing expected in this period") }}
					</div>
					<table v-else class="w-full text-sm">
						<thead class="text-xs uppercase tracking-wide text-ink-gray-5">
							<tr class="border-b border-outline-gray-1 text-left">
								<th class="py-1.5 pr-3">{{ __("Document") }}</th>
								<th class="py-1.5 pr-3">{{ __("Party") }}</th>
								<th class="py-1.5 pr-3">{{ __("Expected on") }}</th>
								<th class="py-1.5 pr-3">{{ __("Source") }}</th>
								<th class="py-1.5 text-right">{{ __("Amount") }}</th>
								<th></th>
							</tr>
						</thead>
						<tbody>
							<tr
								v-for="(item, index) in details.items"
								:key="index"
								class="border-b border-outline-gray-1"
							>
								<td class="py-1.5 pr-3">
									<a
										v-if="item.voucher_no && item.voucher_type"
										:href="
											deskHref(formRoute(item.voucher_type, item.voucher_no), deskBase)
										"
										class="text-ink-blue-link hover:underline"
										@click="
											followLink($event, formRoute(item.voucher_type, item.voucher_no))
										"
										>{{ item.meta?.label || item.voucher_no }}</a
									>
									<span v-else>{{ item.meta?.label || __(item.source || "") }}</span>
									<Badge v-if="item.floor" class="ml-1" theme="amber" size="sm">{{
										__("Floor")
									}}</Badge>
									<p
										v-if="item.meta?.spread_periods > 1"
										class="mt-0.5 text-xs text-ink-gray-5"
									>
										{{
											__("Overdue — spread over {0} periods", [
												item.meta.spread_periods,
											])
										}}
									</p>
								</td>
								<td class="py-1.5 pr-3 text-ink-gray-6">{{ item.party || "—" }}</td>
								<td class="py-1.5 pr-3 text-ink-gray-6">
									{{ formatDate(item.date)
									}}<span v-if="item.confidence < 1" class="ml-1 text-xs text-ink-gray-4"
										>{{ Math.round(item.confidence * 100) }} %</span
									>
								</td>
								<td class="py-1.5 pr-3 text-ink-gray-6">{{ __(item.source || "") }}</td>
								<td
									class="cf-num py-1.5 text-right"
									:class="item.amount < 0 ? 'cf-negative' : ''"
								>
									{{ formatMoney(item.amount, currency) }}
									<p
										v-if="item.meta?.spread_periods > 1"
										class="text-xs font-normal text-ink-gray-5"
									>
										{{ __("of {0}", [formatMoney(item.meta.spread_total, currency)]) }}
									</p>
								</td>
								<td class="py-1.5 pl-2 text-right">
									<Button
										v-if="item.meta?.can_be_deleted"
										variant="ghost"
										size="sm"
										icon="lucide-trash-2"
										:title="__('Delete this forecast')"
										@click="deleteEntry(item.meta.docname)"
									/>
								</td>
							</tr>
						</tbody>
					</table>
				</div>

				<div v-else>
					<div v-if="!details.transactions.length" class="py-6 text-center text-sm text-ink-gray-5">
						{{ __("No bank movement in this period") }}
					</div>
					<table v-else class="w-full text-sm">
						<thead class="text-xs uppercase tracking-wide text-ink-gray-5">
							<tr class="border-b border-outline-gray-1 text-left">
								<th class="py-1.5 pr-3">{{ __("Date") }}</th>
								<th class="py-1.5 pr-3">{{ __("Description") }}</th>
								<th class="py-1.5 pr-3">{{ __("Category") }}</th>
								<th class="py-1.5 text-right">{{ __("Amount") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr
								v-for="transaction in details.transactions"
								:key="transaction.name + (transaction.account || '')"
								class="border-b border-outline-gray-1"
							>
								<td class="py-1.5 pr-3 text-ink-gray-6">
									{{ formatDate(transaction.date) }}
								</td>
								<td class="py-1.5 pr-3">
									<a
										:href="
											deskHref(
												formRoute('Bank Transaction', transaction.name),
												deskBase
											)
										"
										class="text-ink-blue-link hover:underline"
										@click="
											followLink(
												$event,
												formRoute('Bank Transaction', transaction.name)
											)
										"
										>{{ transaction.description || transaction.name }}</a
									>
									<span v-if="transaction.party" class="ml-1 text-xs text-ink-gray-5">{{
										transaction.party
									}}</span>
								</td>
								<td class="py-1.5 pr-3">
									<div class="flex items-center gap-2">
										<Select
											:options="categoryOptions"
											:model-value="
												transaction.provenance === 'Manual' || !transaction.provenance
													? transaction.cash_flow_category || ''
													: transaction.allocation_category ||
													  transaction.cash_flow_category ||
													  ''
											"
											size="sm"
											:placeholder="__('Uncategorised')"
											@update:model-value="
												(value) =>
													categorise(transaction.name, (value as string) || null)
											"
										/>
										<Badge
											v-if="transaction.provenance || transaction.cash_flow_provenance"
											:theme="
												provenanceTheme(
													transaction.provenance || transaction.cash_flow_provenance
												)
											"
											size="sm"
											>{{
												provenanceLabel(
													transaction.provenance || transaction.cash_flow_provenance
												)
											}}</Badge
										>
									</div>
								</td>
								<td
									class="cf-num py-1.5 text-right"
									:class="transaction.amount < 0 ? 'cf-negative' : ''"
								>
									{{ formatMoney(transaction.amount, currency) }}
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>
		<template #actions>
			<div class="flex w-full items-center justify-between gap-2">
				<Button
					v-if="details?.transactions.length"
					variant="ghost"
					@click="emit('navigate', details!.reconciliation_link)"
					>{{ __("Open in bank reconciliation") }}</Button
				>
				<span v-else></span>
				<div class="flex gap-2">
					<Button variant="ghost" @click="emit('navigate', '/app/query-report/Cash Flow Budget')">{{
						__("Report")
					}}</Button>
					<Button variant="subtle" @click="emit('new-entry', category, periodKey)">{{
						__("Add a forecast")
					}}</Button>
				</div>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Badge, Button, Dialog, Select, TabButtons } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import { formatDate, formatMoney } from "../lib/format";
import { deskHref, isNewTabClick } from "../lib/links";
import type { CellDetails, Filters, Forecast } from "../types";

const props = defineProps<{
	open: boolean;
	filters: Filters;
	forecast: Forecast | null;
	flow: string;
	category: string | null;
	periodKey: string;
	label: string;
	currency: string;
	deskBase: string;
}>();
const emit = defineEmits<{
	(e: "update:open", value: boolean): void;
	(e: "changed"): void;
	(e: "navigate", route: string): void;
	(e: "new-entry", category: string | null, periodKey: string): void;
}>();

const details = ref<CellDetails | null>(null);
const loading = ref(false);
const tab = ref("items");

const tabs = computed(() => [
	{ label: __("Documents · {0}", [details.value?.items.length || 0]), value: "items" },
	{ label: __("Transactions · {0}", [details.value?.transactions.length || 0]), value: "transactions" },
]);
const bandLabel = computed(() => {
	const band = details.value?.period.band;
	return band === "past" ? __("Realised") : band === "current" ? __("Current period") : __("Forecast");
});
const expectedTotal = computed(() =>
	(details.value?.items || []).reduce((sum, item) => sum + item.amount, 0)
);
const actualTotal = computed(() => (details.value?.transactions || []).reduce((sum, t) => sum + t.amount, 0));
const categoryOptions = computed(() => [
	{ label: __("Uncategorised"), value: "" },
	...(props.forecast?.categories || [])
		.filter((c) => !c.is_group && c.flow === props.flow)
		.map((c) => ({ label: c.name, value: c.name })),
]);

async function fetchDetails() {
	if (!props.open) return;
	loading.value = true;
	try {
		details.value = await api.getCellDetails(
			{ ...props.filters },
			props.flow,
			props.periodKey,
			props.category
		);
		tab.value =
			details.value.items.length || !details.value.transactions.length ? "items" : "transactions";
	} finally {
		loading.value = false;
	}
}

watch(() => [props.open, props.flow, props.category, props.periodKey], fetchDetails, { immediate: true });

async function categorise(name: string, category: string | null) {
	await api.setAllocation(name, category);
	await fetchDetails();
	emit("changed");
}

async function deleteEntry(name: string) {
	await api.deleteEntry(name);
	await fetchDetails();
	emit("changed");
}

function formRoute(doctype: string, name: string) {
	return `/app/${doctype.toLowerCase().replace(/ /g, "-")}/${encodeURIComponent(name)}`;
}

// a real href lets ctrl, cmd, shift and middle clicks open the form in a new tab natively
function followLink(event: MouseEvent, route: string) {
	if (isNewTabClick(event)) return;
	event.preventDefault();
	emit("navigate", route);
}

function provenanceLabel(value: string | null) {
	return (
		{
			Voucher: __("Accounting"),
			Rule: __("Rule"),
			"Bank Category": __("Bank category"),
			Party: __("Party default"),
			Manual: __("Manual"),
		}[value || ""] ||
		value ||
		""
	);
}

function provenanceTheme(value: string | null): "green" | "blue" | "gray" | "amber" {
	return value === "Voucher" ? "green" : value === "Manual" ? "blue" : value ? "amber" : "gray";
}
</script>
