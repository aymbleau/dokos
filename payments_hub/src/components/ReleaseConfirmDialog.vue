<template>
	<Dialog
		:open="open"
		:title="__('Release {0} to the bank?', [name])"
		size="lg"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<div class="flex flex-col gap-3 text-sm text-ink-gray-8">
				<dl class="grid grid-cols-2 gap-x-4 gap-y-2 rounded-md bg-surface-gray-1 p-3">
					<dt class="text-ink-gray-5">{{ __("Total") }}</dt>
					<dd class="ph-num text-right font-semibold">{{ formatMoney(total, currency) }}</dd>
					<dt class="text-ink-gray-5">{{ countLabel }}</dt>
					<dd class="ph-num text-right">{{ count }}</dd>
					<dt class="text-ink-gray-5">{{ dateLabel }}</dt>
					<dd class="text-right">{{ formatDate(date, true) }}</dd>
					<template v-if="bankAccount">
						<dt class="text-ink-gray-5">
							{{ lane === "pay" ? __("Paid from") : __("Collected on") }}
						</dt>
						<dd class="text-right">{{ bankAccount }}</dd>
					</template>
				</dl>

				<div
					v-if="transitAccount"
					class="rounded-md border border-outline-blue-2 bg-surface-blue-1 p-3 text-ink-blue-8"
				>
					<p class="font-semibold">{{ __("What gets booked now") }}</p>
					<p v-if="lane === 'pay'" class="mt-1">
						{{
							__(
								"One Payment Entry per supplier, dated {0}: debit the supplier, credit the transit account {1}. The invoices are closed now.",
								[formatDate(date, true), transitAccount]
							)
						}}
					</p>
					<p v-else class="mt-1">
						{{
							__(
								"One Payment Entry per customer, dated {0}: debit the transit account {1}, credit the customer. The invoices are closed now.",
								[formatDate(date, true), transitAccount]
							)
						}}
					</p>
					<p class="mt-1">
						{{
							__(
								"The bank account moves only when its statement line is reconciled: the transit account is cleared then."
							)
						}}
					</p>
				</div>
				<div
					v-else
					class="rounded-md border border-outline-amber-2 bg-surface-amber-1 p-3 text-ink-amber-8"
				>
					{{
						__(
							"No transit account is configured in the Sepa Direct Debit Settings: the payments are booked when the bank statement line is reconciled."
						)
					}}
				</div>

				<Checkbox v-model="uploaded" :label="uploadLabel" />
			</div>
		</template>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button variant="solid" :disabled="!uploaded" :loading="loading" @click="emit('confirm')">
					{{ __("Release to bank") }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, Checkbox, Dialog } from "frappe-ui";
import { __ } from "../translation";
import { formatDate, formatMoney } from "../lib/format";
import type { Lane } from "../lib/route";

const props = defineProps<{
	open: boolean;
	lane: Lane;
	name: string;
	total: number;
	count: number;
	currency: string;
	date: string | null;
	bankAccount?: string | null;
	transitAccount: string | null;
	loading?: boolean;
}>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "confirm"): void }>();

const uploaded = ref(false);
watch(
	() => props.open,
	(open) => {
		if (open) uploaded.value = false;
	}
);

const countLabel = computed(() => (props.lane === "pay" ? __("Transfers") : __("Debits")));
const dateLabel = computed(() => (props.lane === "pay" ? __("Execution date") : __("Collection date")));
const uploadLabel = computed(() =>
	props.lane === "pay"
		? __("I uploaded the SEPA file to the bank")
		: __("The direct debit file will be uploaded to the bank")
);
</script>
