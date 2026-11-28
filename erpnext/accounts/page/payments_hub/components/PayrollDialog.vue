<template>
	<Dialog
		:open="open"
		:title="__('Pay the salaries')"
		size="4xl"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<div class="flex flex-col gap-4">
				<fieldset class="flex flex-wrap gap-x-6 gap-y-2 text-sm text-ink-gray-8">
					<legend class="sr-only">{{ __("How are the salaries paid?") }}</legend>
					<label class="flex items-center gap-2">
						<input v-model="mode" type="radio" value="file" name="payroll-mode" />
						{{ __("Prepare a SEPA salary file") }}
					</label>
					<label class="flex items-center gap-2">
						<input v-model="mode" type="radio" value="record" name="payroll-mode" />
						{{ __("Record transfers already made") }}
					</label>
				</fieldset>
				<p class="text-sm text-ink-gray-7">
					{{
						mode === "file"
							? __(
									"Dokos prepares a SEPA file with one transfer per employee, marked as salaries for the bank. The advances are deducted now; each payment is recorded when the file is released or its bank line arrives."
							  )
							: __(
									"Salaries transferred from the bank's website or by the payroll provider. Dokos records one payment per employee against the payroll entry, deducts their advances and matches the bank lines it finds."
							  )
					}}
					<a
						v-if="journalEntry"
						href="#"
						class="text-ink-blue-7"
						@click.prevent="openForm('Journal Entry', journalEntry)"
						>{{ journalEntry }}</a
					>
				</p>

				<div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
					<TextInput
						v-model="postingDate"
						type="date"
						:label="mode === 'file' ? __('Execution date') : __('Paid on')"
						required
					/>
					<Select
						v-model="bankAccount"
						:label="__('Paid from')"
						:options="bankOptions"
						:placeholder="__('Select a company bank account')"
						required
					/>
					<Select
						v-if="mode === 'record'"
						v-model="modeOfPayment"
						:label="__('Mode of payment')"
						:options="modeOptions"
						:placeholder="__('None')"
					/>
				</div>

				<div v-if="loading" class="flex justify-center py-6">
					<LoadingIndicator class="h-5 w-5" />
				</div>
				<p v-else-if="payment && !payment.employees.length" class="text-sm text-ink-gray-5">
					{{ __("Nothing is left to pay on this payroll entry.") }}
				</p>
				<div v-else-if="payment" class="ph-scroll rounded-5 border border-outline-gray-2">
					<table class="ph-table">
						<caption class="sr-only">
							{{
								__("Salaries to pay")
							}}
						</caption>
						<thead>
							<tr>
								<th scope="col" class="w-8">
									<Checkbox
										:model-value="allSelected"
										:aria-label="__('Select all employees')"
										@update:model-value="selectAll"
									/>
								</th>
								<th scope="col">{{ __("Employee") }}</th>
								<th scope="col" class="ph-r">{{ __("Net pay") }}</th>
								<th scope="col" class="ph-r">{{ __("Advances deducted") }}</th>
								<th scope="col" class="ph-r">{{ __("To transfer") }}</th>
								<th v-if="mode === 'record'" scope="col">{{ __("Bank line") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="line in payment.employees" :key="line.employee">
								<td>
									<Checkbox
										:model-value="selected.has(line.employee)"
										:disabled="Boolean(line.payment_order)"
										:aria-label="__('Pay {0}', [line.employee_name])"
										@update:model-value="(value) => toggle(line.employee, value)"
									/>
								</td>
								<td class="font-medium text-ink-gray-9">
									{{ line.employee_name }}
									<a
										v-if="line.payment_order"
										href="#"
										class="ml-1"
										@click.prevent="openRun(line.payment_order)"
									>
										<Badge
											theme="blue"
											variant="subtle"
											:label="__('In file {0}', [line.payment_order])"
										/>
									</a>
								</td>
								<td class="ph-r ph-num">{{ money(line.net_pay) }}</td>
								<td class="ph-r ph-num">
									<template v-if="line.deduction">
										− {{ money(line.deduction) }}
										<div class="text-xs text-ink-gray-5">
											{{ line.deductions.flatMap((d) => d.vouchers).join(", ") }}
										</div>
									</template>
									<span v-else class="text-ink-gray-5">—</span>
								</td>
								<td class="ph-r ph-num font-medium">{{ money(line.to_transfer) }}</td>
								<td v-if="mode === 'record'">
									<Badge
										v-if="line.bank_transaction"
										theme="green"
										variant="subtle"
										:label="__('Found · {0}', [formatDate(line.bank_transaction.date)])"
									/>
									<Badge
										v-else
										theme="orange"
										variant="subtle"
										:label="__('Not found yet')"
									/>
								</td>
							</tr>
							<tr v-for="row in payment.excluded" :key="row.account">
								<td colspan="6" class="bg-surface-gray-1 text-xs text-ink-gray-5">
									{{
										__(
											"Not included: {0} rows on {1} carry an employee as party. They are owed to an organisation, not to the employee.",
											[row.count, row.account]
										)
									}}
								</td>
							</tr>
						</tbody>
					</table>
				</div>

				<div
					v-if="payment && payment.employees.length"
					class="flex flex-wrap items-center justify-between gap-3 text-sm"
				>
					<Checkbox
						v-if="mode === 'record'"
						v-model="reconcile"
						:label="__('Reconcile with the bank lines found')"
					/>
					<span v-else />
					<span>
						<span class="text-ink-gray-5">{{ __("Total") }}</span>
						<strong class="ml-1 font-semibold">{{ money(total) }}</strong>
						<span class="text-ink-gray-5">
							·
							{{
								mode === "file"
									? __("{0} transfers", [chosen.filter((l) => l.to_transfer > 0).length])
									: __("{0} Payment Entries", [
											chosen.filter((l) => l.to_transfer > 0).length,
									  ])
							}}</span
						>
					</span>
				</div>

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
				<span v-if="mode === 'record' && missingLines" class="mr-auto text-sm text-ink-gray-5">
					{{
						__(
							"{0} payments have no bank line yet: they are recorded now and matched when the line arrives.",
							[missingLines]
						)
					}}
				</span>
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button
					v-if="mode === 'file'"
					variant="solid"
					:disabled="!canRecord"
					:loading="saving"
					@click="prepareFile"
				>
					{{ __("Prepare the salary file") }}
				</Button>
				<Button v-else variant="solid" :disabled="!canRecord" :loading="saving" @click="record">
					{{ __("Record {0} payments", [chosen.length]) }}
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
import type { PayrollPayment } from "../types";

/**
 * Salaries booked by a payroll journal entry (net pay on 421 with the employee as party) and
 * transferred outside Dokos: one Payment Entry per employee, advances deducted (payroll.py).
 */
const props = defineProps<{ open: boolean; journalEntry: string | null }>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "recorded"): void }>();

const hub = useHub();
const payment = ref<PayrollPayment | null>(null);
const selected = ref(new Set<string>());
const postingDate = ref(todayISO());
const bankAccount = ref<string | null>(null);
const modeOfPayment = ref<string | null>(null);
const reconcile = ref(true);
/** a SEPA salary file (employees.py), or transfers already made outside Dokos (payroll.py) */
const mode = ref<"file" | "record">("file");
const loading = ref(false);
const saving = ref(false);
const error = ref<string | null>(null);

const bankOptions = computed(() =>
	(hub.context.value?.bank_accounts || []).map((account) => ({
		label: hub.bankAccountLabel(account.name),
		value: account.name,
	}))
);
const modeOptions = computed(() =>
	(hub.context.value?.modes_of_payment || [])
		.filter((mode) => mode.type === "Bank")
		.map((mode) => ({ label: mode.name, value: mode.name }))
);

/** the employees no salary file pays yet */
const payable = computed(() => (payment.value?.employees || []).filter((line) => !line.payment_order));
const chosen = computed(() => payable.value.filter((line) => selected.value.has(line.employee)));
const total = computed(() => chosen.value.reduce((amount, line) => amount + line.to_transfer, 0));
const allSelected = computed(
	() => Boolean(payable.value.length) && chosen.value.length === payable.value.length
);
const missingLines = computed(
	() => chosen.value.filter((line) => line.to_transfer > 0 && !line.bank_transaction).length
);
const canRecord = computed(
	() => Boolean(chosen.value.length && bankAccount.value && postingDate.value) && !loading.value
);

function money(value: number): string {
	return formatMoney(value, payment.value?.currency || hub.currency.value);
}

function toggle(employee: string, value: boolean) {
	const next = new Set(selected.value);
	if (value) next.add(employee);
	else next.delete(employee);
	selected.value = next;
}

function selectAll(value: boolean) {
	selected.value = new Set(value ? payable.value.map((line) => line.employee) : []);
}

async function load() {
	if (!props.journalEntry) return;
	loading.value = true;
	error.value = null;
	try {
		payment.value = await api.getPayrollPayment(props.journalEntry, bankAccount.value);
		// a new read (another bank account) keeps the choice of employees still on the entry
		const employees = payable.value.map((line) => line.employee);
		const kept = employees.filter((employee) => selected.value.has(employee));
		selected.value = new Set(kept.length ? kept : employees);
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
		payment.value = null;
		selected.value = new Set();
		postingDate.value = todayISO();
		bankAccount.value = hub.context.value?.default_bank_account || hub.bankAccount.value;
		reconcile.value = true;
		mode.value = "file";
		load();
	}
);
watch(bankAccount, (value, previous) => {
	if (props.open && previous !== undefined && value !== previous) load();
});

function openRun(name: string) {
	emit("update:open", false);
	hub.go({ lane: "pay", screen: "runs", id: name });
}

async function prepareFile() {
	if (!props.journalEntry || !bankAccount.value || !canRecord.value) return;
	saving.value = true;
	error.value = null;
	try {
		const result = await api.createSalaryRun({
			journalEntry: props.journalEntry,
			companyBankAccount: bankAccount.value,
			executionDate: postingDate.value,
			employees: chosen.value.map((line) => line.employee),
		});
		toast(__("Salary file {0} prepared", [result.name]));
		emit("recorded");
		openRun(result.name);
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		saving.value = false;
	}
}

async function record() {
	if (!props.journalEntry || !bankAccount.value || !canRecord.value) return;
	saving.value = true;
	error.value = null;
	try {
		const result = await api.recordPayrollPayments({
			journalEntry: props.journalEntry,
			bankAccount: bankAccount.value,
			postingDate: postingDate.value,
			employees: chosen.value.map((line) => line.employee),
			modeOfPayment: modeOfPayment.value,
			reconcile: reconcile.value,
		});
		toast(__("{0} salary payments recorded", [result.payment_entries.length]));
		emit("update:open", false);
		emit("recorded");
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		saving.value = false;
	}
}
</script>
