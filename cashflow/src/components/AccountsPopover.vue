<template>
	<Popover>
		<template #trigger>
			<Button variant="subtle" icon-left="lucide-landmark">
				{{ label }}
			</Button>
		</template>
		<div class="w-80 p-3">
			<div class="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
				{{ __("Company bank accounts") }}
			</div>
			<div v-if="!accounts.length" class="text-sm text-ink-gray-5">
				{{ __("No bank account for this company") }}
			</div>
			<div
				v-for="account in accounts"
				:key="account.name"
				class="flex items-center justify-between gap-3 py-1.5 text-sm"
			>
				<Switch
					class="min-w-0 flex-1"
					control-position="start"
					:model-value="isSelected(account.name)"
					:label="account.account_name || account.name"
					:description="account.has_feed ? __('Bank feed') : __('Ledger balance')"
					@update:model-value="(value) => toggle(account.name, value)"
				/>
				<span
					class="cf-num shrink-0"
					:class="isSelected(account.name) ? 'text-ink-gray-8' : 'text-ink-gray-4'"
					>{{ formatMoney(account.balance, currency) }}</span
				>
			</div>
			<div
				class="mt-2 flex items-center justify-between border-t border-outline-gray-1 pt-2 text-sm font-semibold"
			>
				<span>{{ __("Total of {0} accounts", [selectedCount]) }}</span>
				<span class="cf-num">{{ formatMoney(total, currency) }}</span>
			</div>
		</div>
	</Popover>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Button, Popover, Switch } from "frappe-ui";
import { __ } from "../translation";
import { formatMoney } from "../lib/format";
import type { BankAccount } from "../types";

const props = defineProps<{ accounts: BankAccount[]; selected: string[] | null; currency: string }>();
const emit = defineEmits<{ (e: "update:selected", value: string[] | null): void }>();

function isSelected(name: string) {
	return props.selected === null || props.selected.includes(name);
}
const selectedNames = computed(() => props.accounts.filter((a) => isSelected(a.name)).map((a) => a.name));
const selectedCount = computed(() => selectedNames.value.length);
const total = computed(() =>
	props.accounts.filter((a) => isSelected(a.name)).reduce((sum, a) => sum + a.balance, 0)
);
const label = computed(() =>
	selectedCount.value === props.accounts.length
		? __("{0} accounts · {1}", [selectedCount.value, formatMoney(total.value, props.currency)])
		: __("{0} of {1} accounts · {2}", [
				selectedCount.value,
				props.accounts.length,
				formatMoney(total.value, props.currency),
		  ])
);

function toggle(name: string, value: boolean) {
	const next = new Set(selectedNames.value);
	if (value) next.add(name);
	else next.delete(name);
	// every account selected is the same as no filter
	emit("update:selected", next.size === props.accounts.length ? null : [...next]);
}
</script>
