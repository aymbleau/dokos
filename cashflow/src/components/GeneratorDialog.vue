<template>
	<Dialog
		:open="open"
		:title="__('Fill from realised movements')"
		size="sm"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<div class="flex flex-col gap-3">
				<div class="text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
					{{ category }}
				</div>
				<Select v-model="method" :label="__('Method')" :options="methods" />
				<FormControl
					v-if="method !== 'Same period last year'"
					v-model="historyPeriods"
					type="number"
					:label="__('Periods averaged')"
					:description="__('Complete periods before the current one')"
				/>
				<FormControl
					v-if="method === 'Average + growth'"
					v-model="growthRate"
					type="number"
					:label="__('Growth rate per period (%)')"
					:description="__('Compounded on every following period')"
				/>
				<div>
					<div class="mb-1 text-xs text-ink-gray-5">{{ __("How it combines with documents") }}</div>
					<TabButtons v-model="precedence" :options="precedences" />
				</div>
			</div>
		</template>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button variant="solid" :loading="saving" @click="apply">{{ __("Apply") }}</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { Button, Dialog, FormControl, Select, TabButtons } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import type { Filters } from "../types";

const props = defineProps<{ open: boolean; filters: Filters; category: string; entryType: string }>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "saved"): void }>();

const method = ref(props.entryType);
const historyPeriods = ref<number | string>(3);
const growthRate = ref<number | string>(2);
const precedence = ref("Add to documents");
const saving = ref(false);
const methods = [
	{ label: __("Average of past periods"), value: "Average of past periods" },
	{ label: __("Average + growth"), value: "Average + growth" },
	{ label: __("Same period last year"), value: "Same period last year" },
];
const precedences = [
	{ label: __("Adds up"), value: "Add to documents" },
	{ label: __("Floor"), value: "Floor" },
];

watch(
	() => props.open,
	(open) => {
		if (open) method.value = props.entryType;
	}
);

async function apply() {
	saving.value = true;
	try {
		await api.applyGenerator(
			{ ...props.filters },
			props.category,
			method.value,
			Number(historyPeriods.value) || 3,
			Number(growthRate.value) || 0,
			precedence.value
		);
		emit("update:open", false);
		emit("saved");
	} finally {
		saving.value = false;
	}
}
</script>
