<template>
	<Dialog
		:open="open"
		:title="__('Reimburse expense claims')"
		size="3xl"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<div class="flex flex-col gap-4">
				<p class="text-sm text-ink-gray-7">
					{{
						__(
							"Approved expense claims not reimbursed yet. Dokos puts them in a SEPA file: one transfer per employee, paid like supplier invoices."
						)
					}}
				</p>

				<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
					<TextInput v-model="executionDate" type="date" :label="__('Execution date')" required />
					<Select
						v-model="bankAccount"
						:label="__('Paid from')"
						:options="bankOptions"
						:placeholder="__('Select a company bank account')"
						required
					/>
				</div>

				<div v-if="loading" class="flex justify-center py-6">
					<LoadingIndicator class="h-5 w-5" />
				</div>
				<p v-else-if="claims && !claims.length" class="text-sm text-ink-gray-5">
					{{ __("No expense claim to reimburse.") }}
				</p>
				<div v-else-if="claims" class="ph-scroll rounded-5 border border-outline-gray-2">
					<table class="ph-table">
						<caption class="sr-only">
							{{
								__("Expense claims to reimburse")
							}}
						</caption>
						<thead>
							<tr>
								<th scope="col" class="w-8">
									<Checkbox
										:model-value="allSelected"
										:aria-label="__('Select all expense claims')"
										@update:model-value="selectAll"
									/>
								</th>
								<th scope="col">{{ __("Employee") }}</th>
								<th scope="col">{{ __("Expense claim") }}</th>
								<th scope="col">{{ __("Approved on") }}</th>
								<th scope="col" class="ph-r">{{ __("To reimburse") }}</th>
								<th scope="col">{{ __("Bank account") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="claim in claims" :key="claim.name">
								<td>
									<Checkbox
										:model-value="selected.has(claim.name)"
										:aria-label="__('Reimburse {0}', [claim.name])"
										@update:model-value="(value) => toggle(claim.name, value)"
									/>
								</td>
								<td class="font-medium text-ink-gray-9">{{ claim.employee_name }}</td>
								<td>
									<a
										href="#"
										class="text-ink-blue-7"
										@click.prevent="openForm('Expense Claim', claim.name)"
										>{{ claim.name }}</a
									>
								</td>
								<td>{{ formatDate(claim.posting_date) }}</td>
								<td class="ph-r ph-num font-medium">{{ money(claim.amount) }}</td>
								<td>
									<span v-if="claim.bank_account" class="text-ink-gray-7">{{
										claim.bank_account
									}}</span>
									<Badge v-else theme="orange" variant="subtle" :label="__('Missing')" />
								</td>
							</tr>
						</tbody>
					</table>
				</div>

				<p v-if="missingAccounts" class="text-sm text-ink-gray-5">
					{{
						__(
							"{0} employees have no bank account: add it on the employee before you submit the file.",
							[missingAccounts]
						)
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
			<div class="flex flex-wrap items-center justify-end gap-2">
				<span class="mr-auto text-sm">
					<span class="text-ink-gray-5">{{ __("Total") }}</span>
					<strong class="ml-1 font-semibold">{{ money(total) }}</strong>
				</span>
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button variant="solid" :disabled="!canCreate" :loading="saving" @click="create">
					{{ __("Prepare the SEPA file") }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Badge, Button, Checkbox, Dialog, LoadingIndicator, Select, TextInput } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import { errorMessage, openForm, toast } from "../lib/desk";
import { formatDate, formatMoney, todayISO } from "../lib/format";
import { useHub } from "../lib/hub";
import type { ExpenseClaim } from "../types";

/**
 * Approved HRMS expense claims, reimbursed by a SEPA file: a draft Payment Order of type Employee
 * (payment_order/services/employees.py), opened in the pay runs once created.
 */
const props = defineProps<{ open: boolean; claim: string | null }>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void }>();

const hub = useHub();
const claims = ref<ExpenseClaim[] | null>(null);
const selected = ref(new Set<string>());
const executionDate = ref(todayISO());
const bankAccount = ref<string | null>(null);
const loading = ref(false);
const saving = ref(false);
const error = ref<string | null>(null);

const bankOptions = computed(() =>
	(hub.context.value?.bank_accounts || []).map((account) => ({
		label: hub.bankAccountLabel(account.name),
		value: account.name,
	}))
);
const chosen = computed(() => (claims.value || []).filter((claim) => selected.value.has(claim.name)));
const total = computed(() => chosen.value.reduce((amount, claim) => amount + claim.amount, 0));
const allSelected = computed(
	() => Boolean(claims.value?.length) && chosen.value.length === claims.value?.length
);
const missingAccounts = computed(
	() => new Set(chosen.value.filter((claim) => !claim.bank_account).map((claim) => claim.employee)).size
);
const canCreate = computed(
	() => Boolean(chosen.value.length && bankAccount.value && executionDate.value) && !loading.value
);

function money(value: number): string {
	return formatMoney(value, hub.currency.value);
}

function toggle(name: string, value: boolean) {
	const next = new Set(selected.value);
	if (value) next.add(name);
	else next.delete(name);
	selected.value = next;
}

function selectAll(value: boolean) {
	selected.value = new Set(value ? (claims.value || []).map((claim) => claim.name) : []);
}

async function load() {
	loading.value = true;
	error.value = null;
	try {
		claims.value = await api.getExpenseClaims(hub.company.value);
		// the claim the row was opened from; all of them when it is gone
		const names = claims.value.map((claim) => claim.name);
		selected.value = new Set(props.claim && names.includes(props.claim) ? [props.claim] : names);
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		loading.value = false;
	}
}

watch(
	() => props.open,
	(open) => {
		if (!open) return;
		claims.value = null;
		selected.value = new Set();
		executionDate.value = todayISO();
		bankAccount.value = hub.context.value?.default_bank_account || hub.bankAccount.value;
		load();
	}
);

async function create() {
	if (!bankAccount.value || !canCreate.value) return;
	saving.value = true;
	error.value = null;
	try {
		const result = await api.createExpenseClaimRun({
			company: hub.company.value,
			claims: chosen.value.map((claim) => claim.name),
			companyBankAccount: bankAccount.value,
			executionDate: executionDate.value,
		});
		toast(__("SEPA file {0} prepared", [result.name]));
		emit("update:open", false);
		hub.go({ lane: "pay", screen: "runs", id: result.name });
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		saving.value = false;
	}
}
</script>
