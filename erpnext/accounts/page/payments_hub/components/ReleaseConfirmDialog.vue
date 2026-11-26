<template>
	<Dialog
		:open="open"
		:title="__('Release {0} to the bank?', [name])"
		size="lg"
		@update:open="(value) => emit('update:open', value)"
	>
		<template #default>
			<div class="flex flex-col gap-3 text-sm text-ink-gray-8">
				<dl class="grid grid-cols-2 gap-x-4 gap-y-2 rounded-5 bg-surface-gray-1 p-3">
					<dt class="text-ink-gray-5">{{ __("Total") }}</dt>
					<dd class="ph-num text-right font-semibold">{{ formatMoney(total, currency) }}</dd>
					<dt class="text-ink-gray-5">{{ countLabel }}</dt>
					<dd class="ph-num text-right">{{ count }}</dd>
					<dt class="text-ink-gray-5">{{ dateLabel }}</dt>
					<dd class="text-right">{{ formatDate(date, true) }}</dd>
					<template v-if="bankAccount">
						<dt class="text-ink-gray-5">
							{{ lane === "pay" ? __("Paid from") : __("Collected on") }}
						</dt>
						<dd class="text-right">{{ bankAccount }}</dd>
					</template>
				</dl>

				<div
					v-if="transitAccount"
					class="rounded-5 border border-outline-blue-2 bg-surface-blue-1 p-3 text-ink-blue-8"
				>
					<p class="font-semibold">{{ __("What gets booked now") }}</p>
					<p v-if="lane === 'pay'" class="mt-1">
						{{
							__(
								"One Payment Entry per supplier, dated {0}: debit the supplier, credit the transit account {1}. The invoices are closed now.",
								[formatDate(date, true), transitAccount]
							)
						}}
					</p>
					<p v-else class="mt-1">
						{{
							__(
								"One Payment Entry per customer, dated {0}: debit the transit account {1}, credit the customer. The invoices are closed now.",
								[formatDate(date, true), transitAccount]
							)
						}}
					</p>
					<p class="mt-1">
						{{
							__(
								"The bank account moves only when its statement line is reconciled: the transit account is cleared then."
							)
						}}
					</p>
				</div>
				<div
					v-else
					class="rounded-5 border border-outline-amber-2 bg-surface-amber-1 p-3 text-ink-amber-8"
				>
					{{
						__(
							"No transit account is configured in the Sepa Direct Debit Settings: the payments are booked when the bank statement line is reconciled."
						)
					}}
				</div>

				<p class="rounded-5 bg-surface-gray-1 p-3 text-ink-gray-7">
					{{ fileText }}
				</p>
			</div>
		</template>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button variant="solid" :loading="loading" @click="emit('confirm')">
					{{ __("Release to bank") }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Button, Dialog } from "frappe-ui";
import { __ } from "../translation";
import { formatDate, formatMoney } from "../lib/format";
import type { RunLane } from "../lib/route";

const props = defineProps<{
	open: boolean;
	lane: RunLane;
	name: string;
	total: number;
	count: number;
	currency: string;
	date: string | null;
	bankAccount?: string | null;
	transitAccount: string | null;
	/** A file was generated before the release: it is frozen as is unless the run changed. */
	hasFile?: boolean;
	loading?: boolean;
}>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "confirm"): void }>();

const countLabel = computed(() => (props.lane === "pay" ? __("Transfers") : __("Debits")));
const dateLabel = computed(() => (props.lane === "pay" ? __("Execution date") : __("Collection date")));
// the release freezes the file: the one to upload to the bank is the released one
const fileText = computed(() =>
	props.hasFile
		? __(
				"The SEPA file already generated is frozen as is, unless the run changed since: a new version is then produced. Once released, download the released file and upload it to your bank."
		  )
		: __(
				"The SEPA file is generated and frozen by the release. Once released, download the released file and upload it to your bank."
		  )
);
</script>
