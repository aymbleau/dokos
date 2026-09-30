<template>
	<Dialog
		:open="open"
		:title="__('Record a returned payment')"
		size="md"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<form class="flex flex-col gap-3" @submit.prevent="confirm">
				<p class="text-sm text-ink-gray-7">
					{{ __("{0} · {1} came back from the bank.", [party, formatMoney(amount, currency)]) }}
				</p>
				<Select v-model="reasonCode" :label="__('Reason code')" :options="reasons" required />
				<Link
					doctype="Bank Transaction"
					:label="__('Bank transaction of the return')"
					:model-value="bankTransaction"
					:filters="bankTransactionFilters"
					:placeholder="__('Optional')"
					@update:model-value="(value: string) => (bankTransaction = value || '')"
				/>
				<TextInput
					v-if="withFee"
					v-model="feeAmount"
					type="number"
					min="0"
					step="0.01"
					:label="__('Bank fee')"
					:placeholder="__('Optional')"
				/>
				<p class="rounded-md bg-surface-gray-1 p-3 text-sm text-ink-gray-7">
					{{
						withFee
							? __(
									"Dokos books a Journal Entry that debits the customer back and the bank fee against the bank: the invoices of the debit are reopened and marked Returned."
							  )
							: __(
									"Dokos books a Journal Entry that credits the bank back to the party: the invoice is reopened and the line is marked Returned."
							  )
					}}
				</p>
			</form>
		</template>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button variant="solid" theme="red" :loading="loading" @click="confirm">
					{{ __("Record return") }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, Dialog, Select, TextInput } from "frappe-ui";
import { Link } from "@framework/ui/components/Link/index.ts";
import { __ } from "../translation";
import { formatMoney } from "../lib/format";
import { returnReasons } from "../lib/returns";
import type { ReturnValues } from "../types";

const props = defineProps<{
	open: boolean;
	party: string;
	amount: number;
	currency: string;
	loading?: boolean;
	/** The bank account the return is booked on: only its unreconciled lines are offered. */
	bankAccount?: string | null;
	/** "deposit" (a transfer credited back) or "withdrawal" (a direct debit charged back). */
	direction?: "deposit" | "withdrawal";
	/** Direct debit returns can carry a bank fee. */
	withFee?: boolean;
	defaultReason?: string;
}>();
const emit = defineEmits<{
	(e: "update:open", value: boolean): void;
	(e: "confirm", value: ReturnValues): void;
}>();

const reasons = returnReasons();
const defaultReason = () => props.defaultReason || (props.withFee ? "AM04" : "AC04");

const bankTransactionFilters = computed(() => {
	const filters: Record<string, unknown> = { docstatus: 1, unallocated_amount: [">", 0] };
	if (props.bankAccount) filters.bank_account = props.bankAccount;
	if (props.direction) filters[props.direction] = [">", 0];
	return filters;
});

const reasonCode = ref(defaultReason());
const bankTransaction = ref("");
const feeAmount = ref<string | number>("");
watch(
	() => props.open,
	(open) => {
		if (!open) return;
		reasonCode.value = defaultReason();
		bankTransaction.value = "";
		feeAmount.value = "";
	}
);

function confirm() {
	emit("confirm", {
		reasonCode: reasonCode.value,
		bankTransaction: bankTransaction.value,
		feeAmount: Math.max(Number(feeAmount.value) || 0, 0),
	});
}
</script>
