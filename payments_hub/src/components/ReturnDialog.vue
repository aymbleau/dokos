<template>
	<Dialog
		:open="open"
		:title="__('Record a returned payment')"
		size="md"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<form
				class="flex flex-col gap-3"
				@submit.prevent="emit('confirm', { reasonCode, bankTransaction })"
			>
				<p class="text-sm text-ink-gray-7">
					{{ __("{0} · {1} came back from the bank.", [party, formatMoney(amount, currency)]) }}
				</p>
				<Select v-model="reasonCode" :label="__('Reason code')" :options="REASONS" required />
				<Link
					doctype="Bank Transaction"
					:label="__('Bank transaction of the return')"
					:model-value="bankTransaction"
					:placeholder="__('Optional')"
					@update:model-value="(value: string) => (bankTransaction = value || '')"
				/>
				<p class="rounded-md bg-surface-gray-1 p-3 text-sm text-ink-gray-7">
					{{
						__(
							"Dokos books a Journal Entry that credits the bank back to the party: the invoice is reopened and the line is marked Returned."
						)
					}}
				</p>
			</form>
		</template>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button
					variant="solid"
					theme="red"
					:loading="loading"
					@click="emit('confirm', { reasonCode, bankTransaction })"
				>
					{{ __("Record return") }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { Button, Dialog, Select } from "frappe-ui";
import { Link } from "@framework/ui/components/Link/index.ts";
import { __ } from "../translation";
import { formatMoney } from "../lib/format";

const props = defineProps<{
	open: boolean;
	party: string;
	amount: number;
	currency: string;
	loading?: boolean;
}>();
const emit = defineEmits<{
	(e: "update:open", value: boolean): void;
	(e: "confirm", value: { reasonCode: string; bankTransaction: string }): void;
}>();

// the ISO 20022 return reasons banks send most for SEPA credit transfers and debits
const REASONS = [
	{ label: __("AC01 · Incorrect account number"), value: "AC01" },
	{ label: __("AC04 · Closed account"), value: "AC04" },
	{ label: __("AC06 · Blocked account"), value: "AC06" },
	{ label: __("AG01 · Transaction forbidden"), value: "AG01" },
	{ label: __("AM04 · Insufficient funds"), value: "AM04" },
	{ label: __("MD01 · No mandate"), value: "MD01" },
	{ label: __("MD07 · Account holder deceased"), value: "MD07" },
	{ label: __("MS02 · Reason not specified by the customer"), value: "MS02" },
	{ label: __("MS03 · Reason not specified by the bank"), value: "MS03" },
];

const reasonCode = ref("AC04");
const bankTransaction = ref("");
watch(
	() => props.open,
	(open) => {
		if (!open) return;
		reasonCode.value = "AC04";
		bankTransaction.value = "";
	}
);
</script>
