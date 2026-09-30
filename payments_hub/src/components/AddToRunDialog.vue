<template>
	<Dialog
		:open="open"
		:title="__('Add {0} invoices to a payment run', [invoices.length])"
		size="md"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<form class="flex flex-col gap-3" @submit.prevent="submit">
				<p class="text-sm text-ink-gray-6">
					{{
						__(
							"Total {0}. One transfer per supplier, from one company account, on one execution date.",
							[formatMoney(total, hub.currency.value)]
						)
					}}
				</p>
				<Select
					v-if="runOptions.length > 1"
					v-model="target"
					:label="__('Payment run')"
					:options="runOptions"
				/>
				<template v-if="target === NEW_RUN">
					<Select
						v-model="bankAccount"
						:label="__('Pay from')"
						required
						:options="bankOptions"
						:placeholder="__('Select a company bank account')"
					/>
					<TextInput
						v-model="executionDate"
						type="date"
						:label="__('Execution date')"
						required
						:min="today"
					/>
				</template>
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
				<Button variant="solid" :loading="saving" @click="submit">
					{{ target === NEW_RUN ? __("Create payment run") : __("Add to {0}", [target]) }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, Dialog, Select, TextInput } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import { errorMessage, toast } from "../lib/desk";
import { formatDate, formatMoney, todayISO } from "../lib/format";
import { useHub } from "../lib/hub";
import type { RunSummary } from "../types";

const props = defineProps<{
	open: boolean;
	invoices: string[];
	total: number;
	defaultDate?: string | null;
}>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "created", name: string): void }>();

const hub = useHub();
const NEW_RUN = "__new__";
const today = todayISO();
const target = ref(NEW_RUN);
const bankAccount = ref<string>("");
const executionDate = ref(todayISO(1));
const drafts = ref<RunSummary[]>([]);
const saving = ref(false);
const error = ref<string | null>(null);

const bankOptions = computed(() =>
	(hub.context.value?.bank_accounts || []).map((account) => ({
		label: hub.bankAccountLabel(account.name),
		value: account.name,
	}))
);
const runOptions = computed(() => [
	{ label: __("New payment run"), value: NEW_RUN },
	...drafts.value.map((run) => ({
		label: __("{0} · {1} · {2}", [
			run.name,
			formatDate(run.execution_date),
			formatMoney(run.total, hub.currency.value),
		]),
		value: run.name,
	})),
]);

watch(
	() => props.open,
	async (open) => {
		if (!open) return;
		error.value = null;
		target.value = NEW_RUN;
		bankAccount.value = hub.bankAccount.value || hub.context.value?.default_bank_account || "";
		const proposed = props.defaultDate && props.defaultDate > today ? props.defaultDate : todayISO(1);
		executionDate.value = proposed;
		try {
			// only a run still in draft can take more invoices
			const runs = await api.listRuns(hub.company.value, "pay", 20);
			drafts.value = runs.filter((run) => (run.status || "Draft") === "Draft");
		} catch {
			drafts.value = [];
		}
	}
);

async function submit() {
	error.value = null;
	const extending = target.value !== NEW_RUN;
	const run = extending ? drafts.value.find((r) => r.name === target.value) : null;
	if (!extending && !bankAccount.value) {
		error.value = __("Select the company bank account to pay from");
		return;
	}
	if (!extending && (!executionDate.value || executionDate.value < today)) {
		error.value = __("The execution date can't be in the past");
		return;
	}
	saving.value = true;
	try {
		const result = await api.createOrExtendRun({
			company: hub.company.value,
			// the contract requires the account even when extending: the run keeps its own
			companyBankAccount: bankAccount.value,
			executionDate: extending ? run?.execution_date || executionDate.value : executionDate.value,
			invoices: props.invoices,
			paymentOrder: extending ? target.value : null,
		});
		toast(__("{0} invoices added to {1}", [props.invoices.length, result.name]));
		emit("update:open", false);
		emit("created", result.name);
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		saving.value = false;
	}
}
</script>
