<template>
	<Dialog
		:open="open"
		:title="newAccount ? __('New bank account · {0}', [party]) : __('Bank details · {0}', [party])"
		size="md"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<form class="flex flex-col gap-3" novalidate @submit.prevent="save">
				<p class="text-sm text-ink-gray-6">
					{{
						newAccount
							? __(
									"Saved as a new bank account of the supplier, made its default and used for this run."
							  )
							: __(
									"Saved on the supplier's bank account and used for this run and the next ones."
							  )
					}}
				</p>
				<TextInput
					v-model="iban"
					:label="__('IBAN')"
					required
					autocomplete="off"
					spellcheck="false"
					class="ph-mono"
					:error="ibanError || undefined"
				/>
				<TextInput
					v-model="bic"
					:label="__('BIC')"
					autocomplete="off"
					spellcheck="false"
					class="ph-mono"
				/>
				<Link
					v-if="newAccount"
					doctype="Bank"
					:label="__('Bank')"
					required
					:model-value="bank"
					:placeholder="__('Select the bank')"
					@update:model-value="(value: string) => (bank = value || '')"
				/>
				<p
					v-if="error"
					role="alert"
					class="rounded-md bg-surface-red-1 px-3 py-2 text-sm text-ink-red-7"
				>
					{{ error }}
				</p>
			</form>
		</template>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button variant="solid" :loading="saving" @click="save">{{ __("Save bank details") }}</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, Dialog, TextInput } from "frappe-ui";
import { Link } from "@framework/ui/components/Link/index.ts";
import { api } from "../api";
import { __ } from "../translation";
import { errorMessage, toast } from "../lib/desk";

/**
 * The "Add bank details" fix of a run's checks. The server call wants the Payment Order
 * Reference row *name*, the check only carries the row idx: read the order to map it.
 */
const props = defineProps<{
	open: boolean;
	paymentOrder: string;
	referenceRowIdx: number | null;
	partyLabel?: string;
}>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "saved"): void }>();

const iban = ref("");
const bic = ref("");
const bank = ref("");
const saving = ref(false);
const error = ref<string | null>(null);
const ibanError = ref<string | null>(null);
const rowName = ref<string | null>(null);
const hasAccount = ref(true);
const party = ref(props.partyLabel || "");
const newAccount = computed(() => !hasAccount.value);

watch(
	() => props.open,
	async (open) => {
		if (!open) return;
		iban.value = "";
		bic.value = "";
		bank.value = "";
		error.value = null;
		ibanError.value = null;
		rowName.value = null;
		party.value = props.partyLabel || "";
		try {
			const order = await api.getOrderReferences(props.paymentOrder);
			const row = order.references.find((ref) => ref.idx === props.referenceRowIdx);
			rowName.value = row?.name || null;
			hasAccount.value = Boolean(row?.bank_account);
			if (row?.supplier) party.value = row.supplier;
			if (!row) error.value = __("This row is no longer in the run. Refresh the page.");
		} catch (e) {
			error.value = errorMessage(e);
		}
	}
);

async function save() {
	ibanError.value = iban.value.trim() ? null : __("Enter the IBAN");
	if (ibanError.value || !rowName.value) return;
	if (newAccount.value && !bank.value) {
		error.value = __("Select the bank of the new bank account");
		return;
	}
	saving.value = true;
	error.value = null;
	try {
		await api.setReferenceBankDetails({
			paymentOrder: props.paymentOrder,
			referenceRow: rowName.value,
			iban: iban.value,
			bic: bic.value || undefined,
			bank: newAccount.value ? bank.value : undefined,
		});
		toast(__("Bank details saved"));
		emit("update:open", false);
		emit("saved");
	} catch (e) {
		// an invalid IBAN is reported by the server (schwifty): show it on the field
		error.value = errorMessage(e);
	} finally {
		saving.value = false;
	}
}
</script>
