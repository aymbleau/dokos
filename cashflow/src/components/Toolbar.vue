<template>
	<div class="flex flex-wrap items-center gap-2">
		<div class="w-56">
			<Link
				:aria-label="__('Company')"
				doctype="Company"
				:model-value="filters.company"
				:placeholder="__('Company')"
				@update:model-value="setCompany"
			/>
		</div>

		<AccountsPopover
			:accounts="accounts"
			:selected="filters.bank_accounts"
			:currency="currency"
			@update:selected="(value) => (filters.bank_accounts = value)"
		/>

		<span class="mx-1 h-5 w-px bg-outline-gray-2" aria-hidden="true"></span>

		<TabButtons
			:aria-label="__('Granularity')"
			:options="granularities"
			:model-value="filters.granularity"
			@update:model-value="(value) => (filters.granularity = value as Granularity)"
		/>

		<Select
			:aria-label="__('History shown')"
			:options="historyOptions"
			:model-value="String(filters.history_months)"
			@update:model-value="(value) => (filters.history_months = Number(value))"
		/>
		<Select
			:aria-label="__('Forecast horizon')"
			:options="horizonOptions"
			:model-value="String(filters.horizon_months)"
			@update:model-value="(value) => (filters.horizon_months = Number(value))"
		/>

		<span class="mx-1 h-5 w-px bg-outline-gray-2" aria-hidden="true"></span>

		<TabButtons
			:aria-label="__('Forecast basis')"
			:options="modes"
			:model-value="filters.mode"
			@update:model-value="(value) => (filters.mode = value as Mode)"
		/>

		<span class="flex-1"></span>

		<Select
			:aria-label="__('Scenario')"
			:options="scenarioOptions"
			:model-value="filters.scenario || ''"
			:placeholder="__('Scenario')"
			@update:model-value="(value) => (filters.scenario = (value as string) || null)"
		/>
		<Select
			:aria-label="__('Compare with')"
			:options="compareOptions"
			:model-value="filters.compare_scenario || ''"
			:placeholder="__('Compare with')"
			@update:model-value="(value) => (filters.compare_scenario = (value as string) || null)"
		/>

		<Dropdown :options="actions" placement="right">
			<Button :loading="loading" :label="__('Actions')" icon-right="lucide-chevron-down" />
		</Dropdown>
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Button, Dropdown, Select, TabButtons } from "frappe-ui";
import { Link } from "@framework/ui/components/Link/index.ts";
import AccountsPopover from "./AccountsPopover.vue";
import { list, route, single, type LinkTarget } from "../lib/links";
import { __ } from "../translation";
import type { BankAccount, Filters, Granularity, Mode } from "../types";

const props = defineProps<{
	filters: Filters;
	accounts: BankAccount[];
	scenarios: { name: string; company: string | null }[];
	proposals?: number;
	currency: string;
	loading: boolean;
}>();
const emit = defineEmits<{
	(e: "update:filters", value: Filters): void;
	(e: "refresh"): void;
	(e: "export"): void;
	(e: "navigate", target: LinkTarget): void;
	(e: "new-entry"): void;
}>();

const filters = props.filters;

function setCompany(value: string | null) {
	if (value && value !== filters.company) filters.company = value;
}

const granularities = [
	{ label: __("Day"), value: "Daily" },
	{ label: __("Week"), value: "Weekly" },
	{ label: __("Month"), value: "Monthly" },
	{ label: __("Quarter"), value: "Quarterly" },
];
const modes = [
	{ label: __("Committed"), value: "committed" },
	{ label: __("Order book"), value: "order_book" },
];
const historyOptions = [0, 1, 2, 3, 6, 12].map((months) => ({
	label: months ? __("{0} past months", [months]) : __("No history"),
	value: String(months),
}));
const horizonOptions = [1, 2, 3, 4, 6, 9, 12, 18, 24].map((months) => ({
	label: __("{0} months ahead", [months]),
	value: String(months),
}));
const scenarioOptions = computed(() => [
	{ label: __("Baseline"), value: "" },
	...props.scenarios.map((scenario) => ({ label: scenario.name, value: scenario.name })),
]);
const compareOptions = computed(() => [
	{ label: __("No comparison"), value: "" },
	...props.scenarios
		.filter((s) => s.name !== filters.scenario)
		.map((scenario) => ({ label: scenario.name, value: scenario.name })),
]);

const actions = computed(() => [
	{ label: __("Refresh"), icon: "lucide-refresh-cw", onClick: () => emit("refresh") },
	{ label: __("Export as CSV"), icon: "lucide-download", onClick: () => emit("export") },
	{
		label: __("New forecast entry"),
		icon: "lucide-plus",
		onClick: () => emit("new-entry"),
	},
	{
		label: props.proposals
			? __("Recurring patterns to review ({0})", [props.proposals])
			: __("Recurring bank patterns"),
		icon: "lucide-repeat",
		onClick: () =>
			emit(
				"navigate",
				list("Bank Transaction Rule", {
					company: filters.company,
					...(props.proposals ? { proposal_status: "Proposed" } : { forecast_enabled: 1 }),
				})
			),
	},
	{
		label: __("Categories"),
		icon: "lucide-list-tree",
		onClick: () => emit("navigate", route("/app/cash-flow-category/view/tree")),
	},
	{
		label: __("Scenarios"),
		icon: "lucide-git-branch",
		onClick: () => emit("navigate", list("Cash Flow Forecast Scenario")),
	},
	{
		label: __("Report view"),
		icon: "lucide-table",
		onClick: () => emit("navigate", route("/app/query-report/Cash Flow Budget")),
	},
	{
		label: __("Settings"),
		icon: "lucide-settings",
		onClick: () => emit("navigate", single("Cash Flow Forecast Settings")),
	},
]);
</script>
