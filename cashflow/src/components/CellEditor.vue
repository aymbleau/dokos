<template>
	<Dialog
		:open="open"
		:title="__('Forecast for {0}', [period?.label || ''])"
		size="sm"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<div class="flex flex-col gap-3">
				<div class="text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
					{{ category }}
				</div>
				<FormControl
					v-model="amount"
					type="number"
					:label="__('Expected amount')"
					autofocus
					@keydown.enter="save"
				/>
				<Switch
					v-model="propagateValue"
					:label="__('Propagate to the following periods')"
					:description="__('Repeats this value every period until the end of the horizon')"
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
				<Button variant="solid" :loading="saving" @click="save">{{ __("Save") }}</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { Button, Dialog, FormControl, Switch, TabButtons } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import type { Filters, Period } from "../types";

const props = defineProps<{
	open: boolean;
	filters: Filters;
	category: string;
	period: Period | null;
	currency: string;
	initial: number;
	propagate: boolean;
}>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "saved"): void }>();

const amount = ref<number | string>(props.initial);
const propagateValue = ref(props.propagate);
const precedence = ref("Add to documents");
const saving = ref(false);
const precedences = [
	{ label: __("Adds up"), value: "Add to documents" },
	{ label: __("Floor"), value: "Floor" },
];

watch(
	() => props.open,
	(open) => {
		if (open) {
			amount.value = props.initial;
			propagateValue.value = props.propagate;
			precedence.value = "Add to documents";
		}
	}
);

async function save() {
	if (!props.period) return;
	saving.value = true;
	try {
		await api.saveCell(
			{ ...props.filters },
			props.category,
			props.period.key,
			Number(amount.value) || 0,
			propagateValue.value,
			precedence.value
		);
		emit("update:open", false);
		emit("saved");
	} finally {
		saving.value = false;
	}
}
</script>
