<template>
	<div class="flex flex-col gap-4">
		<PageHead ref="head" :title="run?.name || name">
			<template #badge>
				<StatusPill v-if="run" :status="statusText" />
			</template>
			<template #subtitle>
				<template v-if="run">
					{{ __("SEPA direct debit") }} ·
					{{ __("collection on {0}", [formatDate(run.collection_date, true)]) }} ·
					{{ __("{0} debits", [run.lines.length]) }} ·
					<span class="ph-num">{{ money(run.total) }}</span>
				</template>
			</template>
			<template #actions>
				<Button variant="ghost" @click="hub.go({ screen: 'runs', id: null })">
					<template #prefix><LucideArrowLeft class="h-4 w-4" aria-hidden="true" /></template>
					{{ __("All runs") }}
				</Button>
				<Button variant="outline" @click="openForm('Sepa Direct Debit', name)">
					<template #prefix><LucideExternalLink class="h-4 w-4" aria-hidden="true" /></template>
					{{ __("Open as document") }}
				</Button>
			</template>
		</PageHead>

		<AsyncState :loading="loading" :error="error" :has-data="Boolean(run)" @retry="reload">
			<template v-if="run">
				<RunStepper :steps="steps" :current="stage" />
				<div class="grid gap-4 xl:grid-cols-[3fr_2fr]">
					<Panel :title="__('Debits')" flush>
						<div class="ph-scroll">
							<table class="ph-table">
								<caption class="sr-only">
									{{
										__("Debits of the run")
									}}
								</caption>
								<thead>
									<tr>
										<th scope="col">{{ __("Customer · invoice") }}</th>
										<th scope="col">{{ __("Mandate") }}</th>
										<th scope="col">{{ __("Sequence") }}</th>
										<th scope="col" class="ph-r">{{ __("Amount") }}</th>
										<th v-if="released" scope="col">{{ __("Status") }}</th>
										<th v-if="canReturn" scope="col">
											<span class="sr-only">{{ __("Actions") }}</span>
										</th>
									</tr>
								</thead>
								<tbody>
									<tr v-for="line in run.lines" :key="line.row">
										<td>
											<p class="font-medium text-ink-gray-9">
												{{ line.customer_name || line.customer }}
											</p>
											<button
												type="button"
												class="ph-focus rounded-4 text-xs text-ink-gray-5 underline-offset-2 hover:underline"
												@click="openForm('Sales Invoice', line.invoice)"
											>
												{{ line.invoice }}
											</button>
										</td>
										<td class="ph-mono text-sm">{{ line.mandate || "—" }}</td>
										<td>
											<Badge
												v-if="line.sequence_type"
												:theme="line.sequence_type === 'FRST' ? 'blue' : 'gray'"
												variant="subtle"
												:label="line.sequence_type"
												:title="
													line.sequence_type === 'FRST'
														? __('First debit under this mandate')
														: __('Recurring debit')
												"
											/>
										</td>
										<td class="ph-r ph-num">{{ money(line.amount) }}</td>
										<td v-if="released">
											<StatusPill :status="line.execution_status || 'Released'" />
											<span
												v-if="line.return_reason_code"
												class="ml-1 text-xs text-ink-gray-5"
												>{{ line.return_reason_code }}</span
											>
										</td>
										<td v-if="canReturn" class="ph-r">
											<Button
												v-if="isReturnable(line)"
												size="sm"
												variant="ghost"
												:aria-label="__('Record a return for {0}', [line.invoice])"
												@click="openReturn(line)"
											>
												{{ __("Record return") }}
											</Button>
										</td>
									</tr>
									<tr>
										<th
											scope="row"
											colspan="3"
											class="!text-left !text-sm !font-semibold !text-ink-gray-9"
										>
											{{ __("Total") }}
										</th>
										<td class="ph-r ph-num font-semibold text-ink-gray-9">
											{{ money(run.total) }}
										</td>
										<td v-if="released" />
										<td v-if="canReturn" />
									</tr>
								</tbody>
							</table>
						</div>
					</Panel>

					<Panel :title="released ? __('File and settlement') : __('Pre-flight checks')">
						<div class="flex flex-col gap-3 text-sm">
							<ul v-if="!released" class="flex flex-col gap-2.5">
								<li
									v-for="(check, index) in run.checks"
									:key="index"
									class="flex items-start gap-2.5"
								>
									<span
										aria-hidden="true"
										class="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full"
										:class="CHECK[check.level]?.class || CHECK.ok.class"
									>
										<component
											:is="CHECK[check.level]?.icon || CHECK.ok.icon"
											class="h-3 w-3"
										/>
									</span>
									<span class="min-w-0 flex-1">
										<span class="sr-only"
											>{{ CHECK[check.level]?.label || CHECK.ok.label }}:
										</span>
										{{ stripHtml(check.message) }}
									</span>
								</li>
								<li
									v-if="!run.checks.length"
									class="flex items-center gap-2 text-ink-green-7"
								>
									<LucideCircleCheck class="h-4 w-4" aria-hidden="true" />
									{{ __("Every check passes") }}
								</li>
							</ul>

							<template v-if="released && run.file">
								<p
									v-if="!allExecuted"
									role="status"
									class="rounded-5 border border-outline-blue-2 bg-surface-blue-1 p-3 font-semibold text-ink-blue-8"
								>
									{{ __("Download the released file and upload it to your bank.") }}
								</p>
								<div
									class="flex flex-wrap items-center gap-3 rounded-6 border border-outline-gray-2 bg-surface-gray-1 p-3"
								>
									<span
										aria-hidden="true"
										class="flex h-10 w-10 items-center justify-center rounded-5 bg-surface-gray-3 text-xs font-semibold text-ink-gray-7"
									>
										XML
									</span>
									<div class="min-w-0 flex-1">
										<p class="font-semibold text-ink-gray-9">{{ fileName }}</p>
										<p class="text-xs text-ink-gray-5">
											{{
												__(
													"pain.008 · version {0} · {1} debits · {2} · message {3}",
													[
														run.file.version,
														run.lines.length,
														money(run.total),
														run.file.message_id,
													]
												)
											}}
										</p>
									</div>
									<a
										:href="run.file.url"
										:download="fileName"
										class="ph-focus inline-flex h-7 items-center gap-1.5 rounded-4 border border-outline-gray-2 bg-surface-base px-2 text-sm text-ink-gray-8 hover:bg-surface-gray-2"
									>
										<LucideDownload class="h-4 w-4" aria-hidden="true" />
										{{ __("Download") }}
									</a>
								</div>
								<p class="text-ink-gray-7">
									{{
										hub.context.value?.has_transit
											? __(
													"The payments are booked on the transit account on the collection date. When the bank credits the batch, reconcile the statement line to clear the transit account to the bank."
											  )
											: __(
													"The payments are booked when the bank statement line is reconciled."
											  )
									}}
								</p>
								<div>
									<Button variant="outline" @click="setRoute('bank-reconciliation')">{{
										__("Open bank reconciliation")
									}}</Button>
								</div>
							</template>
							<template v-else>
								<div>
									<Button
										variant="solid"
										:disabled="hasErrors || run.docstatus === 2"
										@click="release.open = true"
									>
										{{ __("Release to bank") }}
									</Button>
								</div>
								<p v-if="hasErrors" class="text-xs text-ink-gray-5">
									{{ __("Fix the errors above to release the run.") }}
								</p>
							</template>
						</div>
					</Panel>
				</div>
			</template>
		</AsyncState>

		<ReleaseConfirmDialog
			v-if="run"
			v-model:open="release.open"
			lane="collect"
			:name="run.name"
			:total="run.total"
			:count="run.lines.length"
			:currency="hub.currency.value"
			:date="run.collection_date"
			:transit-account="
				hub.context.value?.has_transit ? __('configured in the Sepa Direct Debit Settings') : null
			"
			:has-file="Boolean(run.file)"
			:loading="busy.busy.value === 'release'"
			@confirm="doRelease"
		/>
		<ReturnDialog
			v-if="run"
			v-model:open="returning.open"
			:party="returning.party"
			:amount="returning.amount"
			:currency="hub.currency.value"
			:bank-account="run.bank_account"
			direction="withdrawal"
			with-fee
			:loading="busy.busy.value === 'return'"
			@confirm="doReturn"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from "vue";
import { Badge, Button } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import Panel from "../../components/Panel.vue";
import StatusPill from "../../components/StatusPill.vue";
import RunStepper from "../../components/RunStepper.vue";
import ReleaseConfirmDialog from "../../components/ReleaseConfirmDialog.vue";
import ReturnDialog from "../../components/ReturnDialog.vue";
import LucideCircleCheck from "~icons/lucide/circle-check";
import LucideTriangleAlert from "~icons/lucide/triangle-alert";
import LucideX from "~icons/lucide/x";
import { api } from "../../api";
import { __ } from "../../translation";
import { formatDate, formatMoney } from "../../lib/format";
import { openForm, setRoute, stripHtml, toast } from "../../lib/desk";
import { useBusy, useHub, useLoader } from "../../lib/hub";
import type { DirectDebitLine, ReturnValues } from "../../types";

const props = defineProps<{ name: string }>();
const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const busy = useBusy();

const { data: run, loading, error, reload } = useLoader(() => api.getDirectDebitRun(props.name));
const money = (value: number) => formatMoney(value, hub.currency.value);
const fileName = computed(() => `${props.name}.xml`);
const hasErrors = computed(() => (run.value?.checks || []).some((check) => check.level === "error"));

const CHECK = {
	ok: { label: __("Passed"), class: "bg-surface-green-2 text-ink-green-7", icon: LucideCircleCheck },
	warning: {
		label: __("Warning"),
		class: "bg-surface-amber-2 text-ink-amber-7",
		icon: LucideTriangleAlert,
	},
	error: { label: __("Error"), class: "bg-surface-red-2 text-ink-red-7", icon: LucideX },
} as const;

const allExecuted = computed(
	() =>
		Boolean(run.value?.lines.length) &&
		run.value!.lines.every((line) => line.execution_status === "Executed")
);
// a draft may already have a generated file: only the submission releases it
const released = computed(() => run.value?.docstatus === 1);
const stage = computed(() => (!released.value ? 0 : allExecuted.value ? 3 : 2));
const statusText = computed(() => {
	if (!run.value) return "";
	if (run.value.docstatus === 2) return "Cancelled";
	if (allExecuted.value) return "Executed";
	if (run.value.lines.some((line) => line.execution_status === "Returned")) return "Partially Executed";
	return released.value ? "Released" : "Draft";
});
const canReturn = computed(() => released.value && run.value!.lines.some(isReturnable));

function isReturnable(line: DirectDebitLine): boolean {
	return ["Released", "Executed"].includes(line.execution_status || "");
}

const steps = [
	{ key: "review", label: __("Review"), hint: __("Mandates and pre-flight checks") },
	{
		key: "release",
		label: __("Release", undefined, "Payments Hub"),
		hint: __("SEPA pain.008 file, booked on the collection date"),
	},
	{ key: "track", label: __("Track"), hint: __("Bank credit and reconciliation") },
];

const release = reactive({ open: false });
async function doRelease() {
	const result = await busy.run("release", () => api.releaseDirectDebitRun(props.name));
	release.open = false;
	if (!result) return;
	run.value = result;
	toast(__("Direct debit run released: download the released file and upload it to your bank"));
}

// ---- returns ----------------------------------------------------------------------

const returning = reactive({ open: false, row: "", party: "", amount: 0 });

function openReturn(line: DirectDebitLine) {
	returning.row = line.row;
	returning.party = line.customer_name || line.customer;
	// every invoice of the same debit (EndToEndId) is returned with it
	returning.amount = (run.value?.lines || [])
		.filter(
			(other) =>
				other.row === line.row ||
				(line.end_to_end_id &&
					other.end_to_end_id === line.end_to_end_id &&
					other.execution_status !== "Returned")
		)
		.reduce((total, other) => total + other.amount, 0);
	returning.open = true;
}

async function doReturn(value: ReturnValues) {
	const result = await busy.run("return", () =>
		api.recordDirectDebitRunReturn(props.name, returning.row, {
			reasonCode: value.reasonCode,
			bankTransaction: value.bankTransaction || undefined,
			feeAmount: value.feeAmount || undefined,
		})
	);
	returning.open = false;
	if (!result) return;
	run.value = result;
	toast(__("Return recorded: the invoices of the debit are open again"));
}

defineExpose({
	focusHeading: () => head.value?.focus(),
	closeOverlays: () => {
		release.open = false;
		returning.open = false;
	},
});
</script>
