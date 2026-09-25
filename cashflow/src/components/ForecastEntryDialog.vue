<template>
	<Dialog
		:open="open"
		:title="__('New forecast entry')"
		size="md"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<div class="flex flex-col gap-3">
				<div class="text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
					{{ context }}
				</div>
				<Select
					v-model="category"
					:label="__('Category')"
					:options="categoryOptions"
					:placeholder="__('Select a category')"
				/>
				<FormControl
					v-model="amount"
					type="number"
					:label="__('Expected amount')"
					autofocus
					@keydown.enter="save"
				/>
				<FormControl
					v-model="description"
					type="text"
					:label="__('Description')"
					:placeholder="defaultDescription"
				/>
				<div class="grid grid-cols-2 gap-3">
					<FormControl v-model="date" type="date" :label="__('Date')" />
					<FormControl v-model="probability" type="number" :label="__('Probability (%)')" />
				</div>
				<div class="grid grid-cols-2 gap-3">
					<Select v-model="repeat" :label="__('Repeat')" :options="repeatOptions" />
					<FormControl v-if="repeat" v-model="repeatEndDate" type="date" :label="__('Until')" />
				</div>
				<div>
					<div class="mb-1 text-xs text-ink-gray-5">{{ __("How it combines with documents") }}</div>
					<TabButtons v-model="precedence" :options="precedences" />
				</div>
				<div
					v-if="error"
					class="rounded-md border border-outline-red-2 bg-surface-red-1 px-3 py-2 text-sm text-ink-red-4"
				>
					{{ error }}
				</div>
			</div>
		</template>
		<template #actions>
			<div class="flex items-center justify-between gap-2">
				<Button variant="ghost" @click="emit('navigate', route(fullFormRoute))">{{
					__("Open full form")
				}}</Button>
				<div class="flex gap-2">
					<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
					<Button variant="solid" :loading="saving" :disabled="!canSave" @click="save">{{
						__("Save")
					}}</Button>
				</div>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, Dialog, FormControl, Select, TabButtons } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import { route, type LinkTarget } from "../lib/links";
import type { Filters, Forecast, Period } from "../types";

const props = defineProps<{
	open: boolean;
	filters: Filters;
	forecast: Forecast | null;
	category: string;
	period: Period | null;
}>();
const emit = defineEmits<{
	(e: "update:open", value: boolean): void;
	(e: "saved"): void;
	(e: "navigate", target: LinkTarget): void;
}>();

const category = ref("");
const amount = ref<number | string>("");
const description = ref("");
const date = ref("");
const probability = ref<number | string>(100);
const repeat = ref("");
const repeatEndDate = ref("");
const precedence = ref("Add to documents");
const saving = ref(false);
const error = ref<string | null>(null);

const precedences = [
	{ label: __("Adds up"), value: "Add to documents" },
	{ label: __("Floor"), value: "Floor" },
];
const repeatOptions = [
	{ label: __("Does not repeat"), value: "" },
	{ label: __("Daily"), value: "Daily" },
	{ label: __("Weekly"), value: "Weekly" },
	{ label: __("Monthly"), value: "Monthly" },
	{ label: __("Quarterly"), value: "Quarterly" },
	{ label: __("Yearly"), value: "Yearly" },
];

// transfers move cash between accounts: the controller refuses them on a forecast entry
const categoryOptions = computed(() =>
	(props.forecast?.categories || [])
		.filter((c) => !c.is_group && c.flow !== "Transfer")
		.map((c) => ({ label: `${c.name} · ${__(c.flow)}`, value: c.name }))
);
const context = computed(() =>
	[props.filters.company, props.filters.scenario || __("Baseline")].filter(Boolean).join(" · ")
);
const defaultDescription = computed(() =>
	category.value && props.period ? `${category.value} · ${props.period.label}` : category.value
);
const canSave = computed(() => Boolean(category.value && date.value && Number(amount.value)));
const fullFormRoute = computed(() => {
	const params = new URLSearchParams({ company: props.filters.company });
	if (category.value) params.set("cash_flow_category", category.value);
	if (props.filters.scenario) params.set("scenario", props.filters.scenario);
	return `/app/cash-flow-forecast-entry/new?${params.toString()}`;
});

function isoToday() {
	const now = new Date();
	const pad = (value: number) => String(value).padStart(2, "0");
	return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

watch(
	() => props.open,
	(open) => {
		if (!open) return;
		const today = isoToday();
		category.value = props.category;
		amount.value = "";
		description.value = "";
		// past periods only show realised movements: a forecast starts today at the earliest
		date.value = props.period && props.period.from_date > today ? props.period.from_date : today;
		probability.value = 100;
		repeat.value = "";
		repeatEndDate.value = "";
		precedence.value = "Add to documents";
		error.value = null;
	}
);

async function save() {
	if (!canSave.value || saving.value) return;
	saving.value = true;
	error.value = null;
	try {
		await api.createEntry({
			company: props.filters.company,
			scenario: props.filters.scenario || null,
			cash_flow_category: category.value,
			description: description.value.trim() || defaultDescription.value,
			date: date.value,
			amount: Math.abs(Number(amount.value)),
			probability: probability.value === "" ? 100 : Number(probability.value),
			repeat: repeat.value,
			repeat_end_date: repeat.value ? repeatEndDate.value || null : null,
			precedence: precedence.value,
			entry_type: "Amount",
		});
		emit("update:open", false);
		emit("saved");
	} catch (e: any) {
		error.value = e?.messages?.join(" ") || e?.message || __("Could not save the forecast entry");
	} finally {
		saving.value = false;
	}
}
</script>
