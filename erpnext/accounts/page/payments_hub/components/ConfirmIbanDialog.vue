<template>
	<Dialog
		:open="open"
		:title="__('Confirm the new IBAN')"
		size="lg"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<div class="flex flex-col gap-4">
				<p v-if="loading" class="text-sm text-ink-gray-5">{{ __("Loading…") }}</p>
				<template v-else-if="change">
					<p class="text-sm text-ink-gray-7">
						{{
							__(
								"A changed IBAN is how most payment frauds start: an email asks to pay new bank details. Before any transfer, call the supplier at a number you already had, not one given with the new details, and read them the new IBAN."
							)
						}}
					</p>
					<dl class="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-2 text-sm">
						<dt class="text-ink-gray-5">{{ __("Supplier") }}</dt>
						<dd class="text-ink-gray-9">{{ change.supplier_name }}</dd>
						<dt class="text-ink-gray-5">{{ __("Bank account") }}</dt>
						<dd class="text-ink-gray-9">{{ change.bank_account }}</dd>
						<dt class="text-ink-gray-5">{{ __("Changed") }}</dt>
						<dd class="text-ink-gray-9">
							{{ __("{0} by {1}", [formatDate(change.changed_on), change.changed_by_name]) }}
						</dd>
						<dt class="text-ink-gray-5">{{ __("Previous IBAN") }}</dt>
						<dd class="ph-mono text-ink-gray-7">{{ change.previous_iban }}</dd>
						<dt class="text-ink-gray-5">{{ __("New IBAN") }}</dt>
						<dd class="ph-mono font-semibold text-ink-gray-9">{{ groupIban(change.iban) }}</dd>
						<template v-if="change.orders.length">
							<dt class="text-ink-gray-5">{{ __("Waiting for it") }}</dt>
							<dd class="text-ink-gray-9">{{ change.orders.join(", ") }}</dd>
						</template>
					</dl>
					<Checkbox
						v-model="called"
						:label="
							__(
								'I called the supplier at a number I already had, not one given with the new details, and they confirmed this IBAN'
							)
						"
					/>
				</template>
				<p v-else-if="!error" class="text-sm text-ink-gray-7">
					{{
						__("Nothing to confirm: this IBAN is already confirmed, or did not change recently.")
					}}
				</p>
				<p
					v-if="error"
					role="alert"
					class="rounded-5 bg-surface-red-1 px-3 py-2 text-sm text-ink-red-7"
				>
					{{ error }}
				</p>
			</div>
		</template>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button v-if="change" variant="solid" :disabled="!called" :loading="saving" @click="confirm">
					{{ __("Confirm the IBAN") }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { ref, watch } from "vue";
import { Button, Checkbox, Dialog } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import { formatDate } from "../lib/format";
import { errorMessage, toast } from "../lib/desk";
import type { IbanChange } from "../types";

/**
 * The "Confirm the new IBAN" check of a transfer file (payment_order/services/safeguards.py): a
 * supplier IBAN changed in the last 30 days blocks the approval and the release until someone
 * confirms it with the supplier. `known` saves a call when the caller already has the change.
 */
const props = defineProps<{ open: boolean; bankAccount: string | null; known?: IbanChange | null }>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "confirmed"): void }>();

const change = ref<IbanChange | null>(null);
const called = ref(false);
const loading = ref(false);
const saving = ref(false);
const error = ref<string | null>(null);

watch(
	() => props.open,
	async (open) => {
		if (!open) return;
		called.value = false;
		error.value = null;
		change.value = props.known || null;
		if (change.value || !props.bankAccount) return;
		loading.value = true;
		try {
			change.value = await api.getIbanChange(props.bankAccount);
		} catch (e) {
			error.value = errorMessage(e);
		} finally {
			loading.value = false;
		}
	}
);

/** `FR76 3000 6000 0112 3456 7890 189`: easier to read out on the phone */
function groupIban(iban: string): string {
	return iban.replace(/\s+/g, "").replace(/(.{4})(?=.)/g, "$1 ");
}

async function confirm() {
	if (!change.value || !called.value) return;
	saving.value = true;
	error.value = null;
	try {
		await api.confirmIban(change.value.bank_account, change.value.iban);
		toast(__("IBAN confirmed: the files that pay it can go on"));
		emit("update:open", false);
		emit("confirmed");
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		saving.value = false;
	}
}
</script>
