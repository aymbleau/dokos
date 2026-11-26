<template>
	<Dialog :open="open" :title="title" size="3xl" @update:open="(value) => emit('update:open', value)">
		<template #default>
			<form :id="formId" class="flex flex-col gap-4" @submit.prevent="submit">
				<p class="text-sm text-ink-gray-6">
					{{
						paying
							? __(
									"Records the payments as Payment Entries. Use it for payments made outside a SEPA file: a manual transfer, a card or a cheque."
							  )
							: __(
									"Records the money received as Payment Entries, one per customer, against the invoices it pays."
							  )
					}}
				</p>

				<!-- the party first, when the dialog is opened from the header. Results are listed in the
				dialog, not in a popover: a teleported popover misreads clicks in the island's shadow root -->
				<div v-if="pickParty" class="flex flex-col gap-1.5">
					<div v-if="party" class="flex items-center gap-2">
						<p class="text-sm">
							<span class="text-ink-gray-6"
								>{{ paying ? __("Supplier") : __("Customer") }}:</span
							>
							<span class="font-medium text-ink-gray-9">{{ partyLabel }}</span>
						</p>
						<Button size="sm" variant="ghost" @click="clearParty">{{ __("Change") }}</Button>
					</div>
					<template v-else>
						<TextInput
							v-model="partyQuery"
							type="search"
							:label="paying ? __('Supplier') : __('Customer')"
							:placeholder="paying ? __('Search a supplier') : __('Search a customer')"
							required
							autocomplete="off"
						/>
						<p v-if="partySearching" class="text-xs text-ink-gray-5">{{ __("Searching…") }}</p>
						<p
							v-else-if="partyQuery.trim() && !partyResults.length"
							class="text-xs text-ink-gray-5"
						>
							{{ __("No match") }}
						</p>
						<ul
							v-else-if="partyResults.length"
							class="max-h-48 overflow-y-auto rounded-5 border border-outline-gray-2"
							:aria-label="__('Search results')"
						>
							<li v-for="option in partyResults" :key="option.value">
								<button
									type="button"
									class="ph-focus w-full px-3 py-1.5 text-left hover:bg-surface-gray-2"
									@click="pickPartyOption(option)"
								>
									<span class="block text-sm text-ink-gray-9">{{ option.label }}</span>
									<span
										v-if="option.description"
										class="block truncate text-xs text-ink-gray-5"
										>{{ option.description }}</span
									>
								</button>
							</li>
						</ul>
					</template>
				</div>

				<div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
					<TextInput
						v-model="postingDate"
						type="date"
						:label="paying ? __('Paid on') : __('Received on')"
						required
					/>
					<Select
						v-model="bankAccount"
						:label="paying ? __('Paid from') : __('Received in')"
						:options="bankOptions"
						:placeholder="__('Select a company bank account')"
						required
					/>
					<Select
						v-model="modeOfPayment"
						:label="__('Mode of payment')"
						:options="modeOptions"
						:placeholder="__('From the invoices')"
					/>
					<TextInput
						v-model="referenceNo"
						:label="__('Bank reference')"
						:description="__('Shown on the statement, used for matching')"
						required
					/>
					<TextInput v-model="referenceDate" type="date" :label="__('Reference date')" required />
				</div>

				<div v-if="loading" class="flex justify-center py-6">
					<LoadingIndicator class="h-5 w-5" />
				</div>
				<p v-else-if="!lines.length && (!pickParty || party)" class="text-sm text-ink-gray-5">
					{{ __("Nothing left to pay on these invoices.") }}
				</p>
				<div v-else-if="lines.length" class="ph-scroll rounded-5 border border-outline-gray-2">
					<table class="ph-table">
						<caption class="sr-only">
							{{
								__("Invoices paid")
							}}
						</caption>
						<thead>
							<tr>
								<th scope="col" class="w-8">
									<span class="sr-only">{{ __("Include") }}</span>
								</th>
								<th scope="col">{{ __("Invoice") }}</th>
								<th scope="col" class="ph-r">{{ __("Outstanding") }}</th>
								<th scope="col" class="ph-r">{{ __("Discount") }}</th>
								<th scope="col" class="ph-r">
									{{ paying ? __("Pay now") : __("Received") }}
								</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="line in lines" :key="line.invoice.name">
								<td>
									<Checkbox
										:model-value="included.has(line.invoice.name)"
										:aria-label="__('Include {0}', [line.invoice.name])"
										@update:model-value="(value: boolean) => toggle(line.invoice.name, value)"
									/>
								</td>
								<td>
									<p class="font-medium text-ink-gray-9">
										{{ line.invoice.party_name || line.invoice.party }}
									</p>
									<p class="text-xs text-ink-gray-5">
										{{ line.invoice.name
										}}<template v-if="line.invoice.bill_no">
											· {{ line.invoice.bill_no }}</template
										>
									</p>
								</td>
								<td class="ph-r ph-num">
									{{ formatMoney(line.invoice.outstanding_amount, line.invoice.currency) }}
								</td>
								<td class="ph-r ph-num text-ink-gray-6">
									{{
										line.invoice.discount
											? formatMoney(line.invoice.discount, line.invoice.currency)
											: "—"
									}}
								</td>
								<td class="ph-r">
									<TextInput
										:model-value="line.amount"
										type="number"
										step="0.01"
										min="0"
										class="ms-auto w-32"
										:disabled="!included.has(line.invoice.name)"
										:aria-label="__('Amount paid on {0}', [line.invoice.name])"
										:error="
											included.has(line.invoice.name) ? amountError(line) : undefined
										"
										@update:model-value="(value: string | number) => setAmount(line, value)"
									/>
								</td>
							</tr>
						</tbody>
					</table>
				</div>

				<!-- what the rest is, for each invoice not paid in full -->
				<RadioGroup
					v-for="line in partial"
					:key="`rest-${line.invoice.name}`"
					v-model="line.remainder"
					orientation="horizontal"
					:label="
						__('{0} left on {1}. What is it?', [
							formatMoney(lineRest(line), line.invoice.currency),
							line.invoice.party_name || line.invoice.name,
						])
					"
					class="rounded-5 bg-surface-gray-1 px-3 py-2"
				>
					<Radio
						v-for="choice in remainderChoices(paymentType)"
						:key="choice"
						:value="choice"
						:label="remainderLabel[choice]"
					/>
				</RadioGroup>

				<p v-if="currencyMix" role="alert" class="text-sm text-ink-red-7">
					{{ __("The invoices are in several currencies: record one currency at a time.") }}
				</p>

				<Checkbox
					v-model="submitNow"
					:label="__('Submit the payments now')"
					:description="entriesHint"
				/>

				<p
					v-if="error"
					role="alert"
					class="rounded-5 bg-surface-red-1 px-3 py-2 text-sm text-ink-red-7"
				>
					{{ error }}
				</p>
			</form>
		</template>
		<template #actions>
			<div class="flex flex-wrap items-center justify-end gap-2">
				<Button v-if="paying && fileable.length" variant="ghost" class="me-auto" @click="toFile">
					{{ __("Put them in a SEPA transfer file instead") }}
				</Button>
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button variant="solid" type="submit" :form="formId" :loading="saving" :disabled="!canSubmit">
					{{
						paying
							? __("Pay {0}", [formatMoney(total, currency)])
							: __("Record {0}", [formatMoney(total, currency)])
					}}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed, reactive, ref, useId, watch } from "vue";
import { Button, Checkbox, Dialog, LoadingIndicator, Radio, RadioGroup, Select, TextInput } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import { errorMessage, stripHtml, toast } from "../lib/desk";
import { formatMoney, todayISO } from "../lib/format";
import { useHub } from "../lib/hub";
import {
	defaultLine,
	lineCurrencies,
	lineError,
	lineRest,
	needsRemainder,
	partyCount,
	remainderChoices,
	remainderOf,
	round2,
	type PayLine,
} from "../lib/payables";
import type { PaymentType, RecordedPayments } from "../types";

const props = defineProps<{
	open: boolean;
	paymentType: PaymentType;
	/** the invoices to pay; none: the user picks the party first */
	invoices: string[];
	/** the invoices of the selection that can go in a SEPA transfer file */
	fileable?: string[];
}>();
const emit = defineEmits<{
	(e: "update:open", value: boolean): void;
	(e: "recorded", result: RecordedPayments): void;
	(e: "to-file", invoices: string[]): void;
}>();

const hub = useHub();
const formId = `ph-pay-${useId()}`;
const paying = computed(() => props.paymentType === "Pay");
const pickParty = computed(() => !props.invoices.length);

const postingDate = ref(todayISO());
const referenceDate = ref(todayISO());
const bankAccount = ref<string | null>(null);
const modeOfPayment = ref<string | null>(null);
const referenceNo = ref("");
const submitNow = ref(true);
const lines = ref<PayLine[]>([]);
const included = reactive(new Set<string>());
const loading = ref(false);
const saving = ref(false);
const error = ref<string | null>(null);

const remainderLabel = {
	still_to_pay: __("Still to pay"),
	bank_charges: __("Bank charges"),
	write_off: __("Write off"),
};

const bankOptions = computed(() =>
	(hub.context.value?.bank_accounts || []).map((account) => ({
		label: hub.bankAccountLabel(account.name),
		value: account.name,
	}))
);
const modeOptions = computed(() =>
	(hub.context.value?.modes_of_payment || []).map((mode) => ({ label: mode.name, value: mode.name }))
);

// ---- party search (from the header) --------------------------------------------

const party = ref<string | null>(null);
const partyLabel = ref("");
const partyQuery = ref("");
const partySearching = ref(false);
const partyResults = ref<{ label: string; value: string; description?: string }[]>([]);
let searchTicket = 0;
let searchTimer: ReturnType<typeof setTimeout> | undefined;

function pickPartyOption(option: { label: string; value: string }) {
	party.value = option.value;
	partyLabel.value = option.label;
}

function clearParty() {
	party.value = null;
	partyQuery.value = "";
	partyResults.value = [];
}

watch(partyQuery, (txt) => {
	clearTimeout(searchTimer);
	if (!txt.trim()) {
		searchTicket++;
		partyResults.value = [];
		partySearching.value = false;
		return;
	}
	searchTimer = setTimeout(async () => {
		const mine = ++searchTicket;
		partySearching.value = true;
		try {
			const results = await api.searchParties(paying.value ? "Supplier" : "Customer", txt);
			if (mine === searchTicket)
				partyResults.value = results.map((row) => ({
					label: row.label || row.value,
					value: row.value,
					// the desk's description is HTML (addresses with <br>)
					description: row.description
						? stripHtml(row.description.replace(/<br\s*\/?>/gi, ", "))
						: undefined,
				}));
		} catch {
			if (mine === searchTicket) partyResults.value = [];
		} finally {
			if (mine === searchTicket) partySearching.value = false;
		}
	}, 250);
});

// ---- lines ---------------------------------------------------------------------

let loadTicket = 0;
async function loadLines() {
	if (pickParty.value && !party.value) {
		lines.value = [];
		return;
	}
	const mine = ++loadTicket;
	loading.value = true;
	error.value = null;
	try {
		const rows = await api.getOpenInvoices({
			company: hub.company.value,
			paymentType: props.paymentType,
			invoices: props.invoices,
			party: pickParty.value ? party.value || undefined : undefined,
			postingDate: postingDate.value,
		});
		if (mine !== loadTicket) return;
		// a held invoice cannot be paid: it is not offered
		lines.value = rows.filter((row) => !row.on_hold).map(defaultLine);
		included.clear();
		// the selected invoices are paid; of a party's invoices, the user ticks the ones paid
		if (!pickParty.value) lines.value.forEach((line) => included.add(line.invoice.name));
	} catch (e) {
		if (mine === loadTicket) error.value = errorMessage(e);
	} finally {
		if (mine === loadTicket) loading.value = false;
	}
}

watch(
	() => props.open,
	(open) => {
		if (!open) return;
		postingDate.value = todayISO();
		referenceDate.value = todayISO();
		bankAccount.value = hub.bankAccount.value;
		modeOfPayment.value = null;
		referenceNo.value = "";
		submitNow.value = true;
		clearParty();
		error.value = null;
		lines.value = [];
		loadLines();
	},
	{ immediate: true }
);
// the discount depends on the payment date, the lines on the party
watch([party, postingDate], () => props.open && loadLines());

function toggle(name: string, value: boolean) {
	if (value) included.add(name);
	else included.delete(name);
}

function setAmount(line: PayLine, value: string | number) {
	const amount = typeof value === "number" ? value : parseFloat(String(value).replace(",", "."));
	line.amount = Number.isFinite(amount) ? round2(amount) : 0;
}

const chosen = computed(() => lines.value.filter((line) => included.has(line.invoice.name)));
const partial = computed(() => chosen.value.filter(needsRemainder));
const total = computed(() => round2(chosen.value.reduce((sum, line) => sum + line.amount, 0)));
const currencies = computed(() => lineCurrencies(chosen.value));
const currencyMix = computed(() => currencies.value.length > 1);
const currency = computed(() => currencies.value[0] || hub.currency.value);
const fileable = computed(() =>
	chosen.value.map((line) => line.invoice.name).filter((name) => props.fileable?.includes(name))
);

const title = computed(() => {
	if (pickParty.value) return paying.value ? __("Record a payment made") : __("Record money received");
	return paying.value
		? __("Pay {0} supplier invoices", [props.invoices.length])
		: __("Record a payment of {0} invoices", [props.invoices.length]);
});

const entriesHint = computed(() => {
	const count = partyCount(chosen.value);
	if (!count) return "";
	if (!submitNow.value) return __("Saved as drafts, to check and submit from the Payment Entry list");
	return paying.value
		? __("{0} Payment Entries, one per supplier", [count])
		: __("{0} Payment Entries, one per customer", [count]);
});

function amountError(line: PayLine): string | undefined {
	const kind = lineError(line);
	if (kind === "not_positive") return __("Enter an amount");
	if (kind === "too_much") return __("More than the outstanding");
	return undefined;
}

const canSubmit = computed(
	() =>
		chosen.value.length > 0 &&
		!currencyMix.value &&
		chosen.value.every((line) => !lineError(line)) &&
		Boolean(bankAccount.value && postingDate.value && referenceNo.value.trim() && referenceDate.value)
);

async function submit() {
	if (!canSubmit.value || saving.value) return;
	saving.value = true;
	error.value = null;
	try {
		const result = await api.recordPayments({
			company: hub.company.value,
			paymentType: props.paymentType,
			bankAccount: String(bankAccount.value),
			postingDate: postingDate.value,
			modeOfPayment: modeOfPayment.value || undefined,
			referenceNo: referenceNo.value.trim(),
			referenceDate: referenceDate.value,
			submit: submitNow.value,
			invoices: chosen.value.map((line) => ({
				name: line.invoice.name,
				amount: line.amount,
				remainder: remainderOf(line),
			})),
		});
		const names = result.payment_entries.map((entry) => entry.name).join(", ");
		toast(
			submitNow.value ? __("Payments recorded: {0}", [names]) : __("Draft payments saved: {0}", [names])
		);
		emit("recorded", result);
		emit("update:open", false);
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		saving.value = false;
	}
}

function toFile() {
	emit("to-file", fileable.value);
	emit("update:open", false);
}
</script>
