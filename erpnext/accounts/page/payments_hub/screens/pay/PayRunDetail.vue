<template>
	<div class="flex flex-col gap-4">
		<PageHead ref="head" :title="run?.name || name">
			<template #badge>
				<StatusPill v-if="run" :status="run.status" />
				<StatusPill v-if="approvalPending" status="Awaiting approval" />
			</template>
			<template #subtitle>
				<template v-if="run">
					{{ __("Payment Order") }} ·
					{{ hub.bankAccountLabel(run.company_bank_account) || run.iban_masked }} ·
					{{ __("{0} transfers", [run.number_of_transfers]) }} ·
					<span class="ph-num">{{ money(run.total) }}</span>
				</template>
			</template>
			<template #actions>
				<Button variant="ghost" @click="hub.go({ screen: 'runs', id: null })">
					<template #prefix><LucideArrowLeft class="h-4 w-4" aria-hidden="true" /></template>
					{{ __("All runs") }}
				</Button>
				<Button variant="outline" @click="openForm('Payment Order', name)">
					<template #prefix><LucideExternalLink class="h-4 w-4" aria-hidden="true" /></template>
					{{ __("Open as document") }}
				</Button>
			</template>
		</PageHead>

		<AsyncState :loading="loading" :error="error" :has-data="Boolean(run)" @retry="reload">
			<template v-if="run">
				<RunStepper v-if="run.docstatus !== 2" :steps="steps" :current="stage" />
				<p
					v-else
					role="status"
					class="rounded-5 border border-outline-gray-2 bg-surface-gray-1 px-3 py-2 text-sm text-ink-gray-7"
				>
					{{ __("This run is cancelled. Its invoices are free to be paid in another run.") }}
				</p>

				<p
					v-if="run.docstatus !== 2 && run.preflight.next_step"
					class="text-sm text-ink-gray-7"
					aria-live="polite"
				>
					<span class="font-semibold text-ink-gray-9">{{ __("Next step:") }}</span>
					{{ run.preflight.next_step }}
				</p>

				<!-- 1 · Review -->
				<div v-if="stage === 0" class="grid gap-4 xl:grid-cols-[3fr_2fr]">
					<Panel
						:title="__('Lines')"
						:hint="
							__('{0} invoices · {1} suppliers · one transfer per supplier', [
								lineCount,
								run.groups.length,
							])
						"
						flush
					>
						<RunLinesTable
							:groups="run.groups"
							:total="run.total"
							:currency="currency"
							mode="edit"
							:busy-row="busy.busy.value"
							@remove="removeLine"
						/>
					</Panel>
					<Panel :title="__('Pre-flight checks')" :hint="__('run again on every change')">
						<div class="mb-4 grid gap-3 sm:grid-cols-2">
							<Select
								:model-value="run.company_bank_account"
								:label="__('Pay from')"
								:options="bankOptions"
								:disabled="busy.isBusy.value"
								@update:model-value="
									(value) => value && update({ companyBankAccount: String(value) })
								"
							/>
							<TextInput
								:model-value="run.execution_date"
								type="date"
								:label="__('Execution date')"
								:min="todayISO()"
								:disabled="busy.isBusy.value"
								@update:model-value="(value: string) => value && update({ executionDate: value })"
							/>
						</div>
						<PreflightChecklist :issues="run.preflight.issues" :can-fix="canFix" @fix="openFix" />
						<div class="mt-4 flex flex-wrap gap-2">
							<Button
								variant="solid"
								:disabled="hasErrors || !lineCount"
								:loading="busy.busy.value === 'submit'"
								@click="submit"
							>
								{{ approvalRequired ? __("Submit for approval") : __("Confirm run") }}
							</Button>
							<Button variant="outline" @click="hub.go({ screen: 'inbox' })">{{
								__("Add more invoices")
							}}</Button>
						</div>
						<p v-if="hasErrors" class="mt-2 text-xs text-ink-gray-5">
							{{ __("Fix the errors above to confirm the run.") }}
						</p>
					</Panel>
				</div>

				<!-- 2 · Approve -->
				<template v-else-if="stage === 1">
					<Panel :title="__('Approval')">
						<div class="flex flex-col gap-3 text-sm">
							<p
								class="rounded-5 border border-outline-blue-2 bg-surface-blue-1 p-3 text-ink-blue-8"
							>
								{{
									threshold
										? __(
												"This run is {0}, above the {1} threshold set in Accounts Settings. A second person with the Payment Approver role must approve it; the person who prepared the run can't.",
												[money(run.total), money(threshold)]
										  )
										: __(
												"This run must be approved by a person with the Payment Approver role before its file is released."
										  )
								}}
							</p>
							<div class="flex flex-wrap gap-2">
								<Button
									v-if="run.preflight.can_approve"
									variant="solid"
									:loading="busy.busy.value === 'approve'"
									@click="act('approve', () => api.approveRun(name), __('Run approved'))"
								>
									{{ __("Approve run") }}
								</Button>
								<p v-else class="text-ink-gray-6">
									{{
										__(
											"Waiting for a Payment Approver. They find this run in Payment runs."
										)
									}}
								</p>
							</div>
						</div>
					</Panel>
					<Panel :title="__('Lines')" flush>
						<RunLinesTable
							:groups="run.groups"
							:total="run.total"
							:currency="currency"
							mode="view"
						/>
					</Panel>
				</template>

				<!-- 3 · Export & release -->
				<template v-else-if="stage === 2">
					<Panel :title="__('SEPA file')">
						<div class="flex flex-col gap-3 text-sm">
							<div
								v-if="run.file"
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
											__("version {0} · {1} transfers · {2} · message {3}", [
												run.file.version,
												run.number_of_transfers,
												money(run.total),
												run.file.message_id,
											])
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
								<Button
									v-if="run.preflight.can_generate_file"
									variant="ghost"
									:loading="busy.busy.value === 'file'"
									@click="generate"
								>
									{{ __("Regenerate") }}
								</Button>
							</div>
							<template v-else>
								<p>
									{{
										__(
											"Generate the SEPA credit transfer file (pain.001). It uses the run's company account and each line's supplier bank account."
										)
									}}
								</p>
								<div>
									<Button
										variant="solid"
										:disabled="!run.preflight.can_generate_file"
										:loading="busy.busy.value === 'file'"
										@click="generate"
									>
										{{ __("Generate SEPA file") }}
									</Button>
								</div>
							</template>

							<PreflightChecklist
								v-if="run.preflight.issues.length"
								:issues="run.preflight.issues"
								:can-fix="canFix"
								@fix="openFix"
							/>

							<template v-if="run.file">
								<p
									class="rounded-5 border border-outline-amber-2 bg-surface-amber-1 p-3 text-ink-amber-8"
								>
									{{
										__(
											"Check this file, then release the run: the release freezes this exact file (same message id), to be uploaded to your bank. Regenerating replaces the file and records a new version."
										)
									}}
								</p>
								<div>
									<Button
										variant="solid"
										:disabled="!run.preflight.can_release"
										@click="release.open = true"
									>
										{{ __("Release to bank") }}
									</Button>
								</div>
							</template>
						</div>
					</Panel>
					<Panel :title="__('Lines')" flush>
						<RunLinesTable
							:groups="run.groups"
							:total="run.total"
							:currency="currency"
							mode="view"
						/>
					</Panel>
				</template>

				<!-- 4 · Track -->
				<template v-else-if="stage >= 3">
					<div class="grid gap-4 lg:grid-cols-[2fr_3fr]">
						<Panel :title="__('Timeline')">
							<Timeline
								:steps="run.timeline"
								:pending-text="__('Waiting for the bank statement')"
							/>
						</Panel>
						<Panel :title="__('Settlement')">
							<div class="flex flex-col gap-3 text-sm">
								<div
									v-if="run.status === 'Released' && run.file"
									role="status"
									class="flex flex-wrap items-center gap-3 rounded-5 border border-outline-blue-2 bg-surface-blue-1 p-3 text-ink-blue-8"
								>
									<p class="min-w-0 flex-1">
										<span class="font-semibold">{{
											__("Download the released file and upload it to your bank.")
										}}</span>
										<span class="block text-xs">
											{{
												__("version {0} · message {1}", [
													run.file.version,
													run.file.message_id,
												])
											}}
										</span>
									</p>
									<a
										:href="run.file.url"
										:download="fileName"
										class="ph-focus inline-flex h-7 items-center gap-1.5 rounded-4 border border-outline-gray-2 bg-surface-base px-2 text-sm text-ink-gray-8 hover:bg-surface-gray-2"
									>
										<LucideDownload class="h-4 w-4" aria-hidden="true" />
										{{ __("Download the released file") }}
									</a>
								</div>
								<p v-if="run.status !== 'Executed'" class="text-ink-gray-7">
									{{
										run.transit_account
											? __(
													"When the bank statement shows the debit of {0}, reconcile it: Dokos clears the transit account {1} to the bank and marks the lines Executed. If the bank books one line per supplier, each line matches its own transfer.",
													[money(run.total), run.transit_account]
											  )
											: __(
													"When the bank statement shows the debit of {0}, reconcile it: Dokos books the payments on the bank transaction date and marks the lines Executed.",
													[money(run.total)]
											  )
									}}
								</p>
								<p v-else class="flex items-center gap-2 text-ink-green-7">
									<LucideCircleCheck class="h-4 w-4" aria-hidden="true" />
									{{ __("Every payment of this run is executed.") }}
								</p>
								<p v-if="run.clearing_journal_entry">
									{{ __("Clearing entry") }}:
									<button
										type="button"
										class="ph-focus rounded-4 underline-offset-2 hover:underline"
										@click="openForm('Journal Entry', run.clearing_journal_entry)"
									>
										{{ run.clearing_journal_entry }}
									</button>
								</p>
								<div class="flex flex-wrap gap-2">
									<Button
										v-if="run.status !== 'Executed'"
										variant="solid"
										@click="setRoute('bank-reconciliation')"
									>
										{{ __("Open bank reconciliation") }}
									</Button>
									<a
										v-if="run.file && run.status !== 'Released'"
										:href="run.file.url"
										:download="fileName"
										class="ph-focus inline-flex h-7 items-center gap-1.5 rounded-4 border border-outline-gray-2 bg-surface-base px-2 text-sm text-ink-gray-8 hover:bg-surface-gray-2"
									>
										<LucideDownload class="h-4 w-4" aria-hidden="true" />
										{{ __("Download SEPA file") }}
									</a>
									<Button
										v-if="run.preflight.can_cancel_release"
										variant="outline"
										theme="red"
										@click="cancelling = true"
									>
										{{ __("Cancel release") }}
									</Button>
								</div>
							</div>
						</Panel>
					</div>
					<Panel :title="__('Per-line status')" flush>
						<RunLinesTable
							:groups="run.groups"
							:total="run.total"
							:currency="currency"
							mode="track"
							:can-return="run.docstatus === 1"
							@return="openReturn"
						/>
					</Panel>
				</template>
			</template>
		</AsyncState>

		<ConfirmIbanDialog
			v-model:open="confirming.open"
			:bank-account="confirming.bankAccount"
			@confirmed="reload"
		/>
		<BankDetailsDialog
			v-model:open="fix.open"
			:payment-order="name"
			:reference-row-idx="fix.row"
			@saved="reload"
		/>
		<ReleaseConfirmDialog
			v-if="run"
			v-model:open="release.open"
			lane="pay"
			:name="run.name"
			:total="run.total"
			:count="run.number_of_transfers"
			:currency="currency"
			:date="run.preflight.execution_date || run.execution_date"
			:bank-account="hub.bankAccountLabel(run.company_bank_account)"
			:transit-account="run.transit_account || run.preflight.transit_account"
			:has-file="Boolean(run.file)"
			:loading="busy.busy.value === 'release'"
			@confirm="doRelease"
		/>
		<ConfirmDialog
			v-model:open="cancelling"
			:title="__('Cancel the release?')"
			:message="
				__(
					'The Payment Entries booked on the transit account are cancelled and the SEPA file is superseded. Only do this if the bank has not executed the file.'
				)
			"
			:confirm-label="__('Cancel release')"
			danger
			:loading="busy.busy.value === 'cancel'"
			@confirm="doCancel"
		/>
		<ReturnDialog
			v-model:open="returning.open"
			:party="returning.party"
			:amount="returning.amount"
			:currency="currency"
			:bank-account="run?.company_bank_account"
			direction="deposit"
			:loading="busy.busy.value === 'return'"
			@confirm="doReturn"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from "vue";
import { Button, Select, TextInput } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import Panel from "../../components/Panel.vue";
import StatusPill from "../../components/StatusPill.vue";
import RunStepper from "../../components/RunStepper.vue";
import RunLinesTable from "../../components/RunLinesTable.vue";
import PreflightChecklist from "../../components/PreflightChecklist.vue";
import Timeline from "../../components/Timeline.vue";
import BankDetailsDialog from "../../components/BankDetailsDialog.vue";
import ConfirmIbanDialog from "../../components/ConfirmIbanDialog.vue";
import ReleaseConfirmDialog from "../../components/ReleaseConfirmDialog.vue";
import ConfirmDialog from "../../components/ConfirmDialog.vue";
import ReturnDialog from "../../components/ReturnDialog.vue";
import { api } from "../../api";
import { __ } from "../../translation";
import { formatMoney, sum, todayISO } from "../../lib/format";
import { openForm, setRoute, toast } from "../../lib/desk";
import { useBusy, useHub, useLoader } from "../../lib/hub";
import { isApprovalPending, runStage } from "../../lib/runs";
import type { PreflightIssue, ReturnValues, Run, RunGroup, RunLine } from "../../types";

const props = defineProps<{ name: string }>();
const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const busy = useBusy();

const { data: run, loading, error, reload } = useLoader(() => api.getRun(props.name));

const currency = computed(() => run.value?.currency || hub.currency.value);
const money = (value: number) => formatMoney(value, currency.value);
const threshold = computed(() => hub.context.value?.approval_threshold || 0);
const lineCount = computed(() => sum(run.value?.groups || [], (group) => group.lines.length));
const hasErrors = computed(() =>
	(run.value?.preflight.issues || []).some((issue) => issue.level === "error")
);
const approvalPending = computed(() => (run.value ? isApprovalPending(run.value) : false));
/**
 * `preflight.needs_approval` means "approval still pending" and is only set once the run is
 * submitted: a draft predicts it from the threshold, a submitted run reads its status.
 */
const approvalRequired = computed(() => {
	if (!run.value) return false;
	if (run.value.docstatus === 0) return threshold.value > 0 && run.value.total > threshold.value;
	return (
		run.value.preflight.needs_approval || /^(pending|approved)$/i.test(run.value.approval_status || "")
	);
});
const stage = computed(() => (run.value ? runStage(run.value) : 0));
const fileName = computed(() => `${props.name}.xml`);

const bankOptions = computed(() =>
	(hub.context.value?.bank_accounts || []).map((account) => ({
		label: hub.bankAccountLabel(account.name),
		value: account.name,
	}))
);

const steps = computed(() => [
	{ key: "review", label: __("Review"), hint: __("Lines and pre-flight checks") },
	{
		key: "approve",
		label: __("Approve"),
		hint: approvalRequired.value
			? threshold.value
				? __("Second approver above {0}", [money(threshold.value)])
				: __("Second approver")
			: __("Not needed for this amount"),
	},
	{ key: "release", label: __("Export & release"), hint: __("SEPA file, then release to the bank") },
	{ key: "track", label: __("Track"), hint: __("Bank debit and reconciliation") },
]);

/** Every action answers with the fresh run: show it as is. */
async function act(key: string, action: () => Promise<Run>, success?: string) {
	const result = await busy.run(key, action);
	if (!result) return;
	run.value = result;
	if (success) toast(success);
}

function update(values: { executionDate?: string; companyBankAccount?: string }) {
	if (values.executionDate === run.value?.execution_date) return;
	if (values.companyBankAccount === run.value?.company_bank_account) return;
	act("update", () => api.updateRun(props.name, values), __("Run updated"));
}

function removeLine(line: RunLine) {
	act(
		line.row,
		() => api.removeRunLine(props.name, line.row),
		__("{0} removed from the run", [line.bill_no || line.invoice])
	);
}

function submit() {
	act(
		"submit",
		() => api.submitRun(props.name),
		approvalRequired.value ? __("Run submitted for approval") : __("Run confirmed")
	);
}

function generate() {
	act("file", () => api.generateRunFile(props.name), __("SEPA file generated"));
}

const release = reactive({ open: false });
async function doRelease() {
	const hadFile = Boolean(run.value?.file);
	const result = await busy.run("release", () => api.releaseRun(props.name));
	release.open = false;
	if (!result) return;
	run.value = result;
	// the frozen file is the one to upload: say so when it is not the one downloaded before
	if (hadFile && result.release?.file_regenerated) {
		toast(
			__(
				"The run changed since its file was generated: version {0} was produced and released. Download it and upload this version to your bank.",
				[result.release.file_version]
			),
			"warning"
		);
	} else {
		toast(__("Run released: download the released file and upload it to your bank"));
	}
}

const cancelling = ref(false);
async function doCancel() {
	await act("cancel", () => api.cancelRunRelease(props.name), __("Release cancelled"));
	cancelling.value = false;
}

// ---- fixes ------------------------------------------------------------------------

const BANK_CODES = ["missing_iban", "missing_bank_account"];
const fix = reactive({ open: false, row: null as number | null });

function canFix(issue: PreflightIssue): boolean {
	if (issue.code === "iban_changed") return Boolean(issue.bank_account);
	if (!issue.code || !BANK_CODES.includes(issue.code) || !issue.reference_row) return false;
	// the rows of a submitted order can't change: only an existing account can get its IBAN
	return issue.code === "missing_iban" || run.value?.docstatus === 0;
}

const confirming = reactive({ open: false, bankAccount: null as string | null });

function openFix(issue: PreflightIssue) {
	if (issue.code === "iban_changed") {
		confirming.bankAccount = issue.bank_account || null;
		confirming.open = true;
		return;
	}
	fix.row = issue.reference_row ?? null;
	fix.open = true;
}

// ---- returns ----------------------------------------------------------------------

const returning = reactive({ open: false, row: "", party: "", amount: 0 });

function openReturn(line: RunLine, group: RunGroup) {
	returning.row = line.row;
	returning.party = group.supplier_name || group.supplier;
	returning.amount = line.amount;
	returning.open = true;
}

async function doReturn(value: ReturnValues) {
	await act(
		"return",
		() =>
			api.recordRunReturn(
				props.name,
				returning.row,
				value.reasonCode,
				value.bankTransaction || undefined
			),
		__("Return recorded: the invoice is open again")
	);
	returning.open = false;
}

function closeOverlays() {
	fix.open = false;
	release.open = false;
	cancelling.value = false;
	returning.open = false;
}

defineExpose({ focusHeading: () => head.value?.focus(), closeOverlays });
</script>
