<template>
	<div class="ph-scroll">
		<table class="ph-table">
			<caption class="sr-only">
				{{
					__("Lines of the run")
				}}
			</caption>
			<thead>
				<tr>
					<th scope="col">{{ employees ? __("Employee") : __("Supplier") }}</th>
					<th scope="col">{{ employees ? __("Document") : __("Invoice") }}</th>
					<th v-if="mode !== 'track'" scope="col">{{ __("Pays to") }}</th>
					<th scope="col" class="ph-r">{{ __("Amount") }}</th>
					<template v-if="mode === 'track'">
						<th scope="col">{{ __("Payment Entry") }}</th>
						<th scope="col">{{ __("Status") }}</th>
					</template>
					<th v-if="mode !== 'view'" scope="col">
						<span class="sr-only">{{ __("Actions") }}</span>
					</th>
				</tr>
			</thead>
			<tbody>
				<template v-for="group in groups" :key="`${group.supplier}:${group.bank_account}`">
					<tr v-for="(line, index) in group.lines" :key="line.row">
						<th
							v-if="index === 0"
							scope="rowgroup"
							:rowspan="group.lines.length"
							class="!border-b !border-outline-gray-1 !px-3 !py-2 align-top !text-sm !font-medium !text-ink-gray-9"
						>
							{{ group.supplier_name || group.supplier }}
							<span
								v-if="group.lines.length > 1"
								class="block text-xs font-normal text-ink-gray-5"
							>
								{{ __("{0} in one transfer", [formatMoney(group.total, currency)]) }}
							</span>
						</th>
						<td>
							<button
								type="button"
								class="ph-focus rounded-4 text-left text-sm underline-offset-2 hover:underline"
								@click="openForm(line.reference_doctype || 'Purchase Invoice', line.invoice)"
							>
								{{ line.bill_no || line.invoice }}
							</button>
							<span class="block text-xs text-ink-gray-5">
								{{ line.invoice
								}}<template v-if="line.due_date">
									· {{ __("due {0}", [formatDate(line.due_date)]) }}</template
								>
							</span>
						</td>
						<td v-if="mode !== 'track'" class="ph-mono text-sm">
							<template v-if="group.iban_masked">{{ group.iban_masked }}</template>
							<span v-else class="text-ink-red-7">{{ __("No bank account") }}</span>
						</td>
						<td class="ph-r ph-num">{{ formatMoney(line.amount, currency) }}</td>
						<template v-if="mode === 'track'">
							<td>
								<button
									v-if="line.payment_entry"
									type="button"
									class="ph-focus rounded-4 text-sm underline-offset-2 hover:underline"
									@click="openForm('Payment Entry', line.payment_entry)"
								>
									{{ line.payment_entry }}
								</button>
								<span v-else class="text-ink-gray-5">—</span>
							</td>
							<td><StatusPill :status="line.execution_status || 'Released'" /></td>
						</template>
						<td v-if="mode === 'edit'" class="ph-r">
							<Button
								size="sm"
								variant="ghost"
								:aria-label="__('Remove {0} from the run', [line.bill_no || line.invoice])"
								:loading="busyRow === line.row"
								@click="emit('remove', line)"
							>
								{{ __("Remove") }}
							</Button>
						</td>
						<td v-else-if="mode === 'track'" class="ph-r">
							<Button
								v-if="canReturn && line.execution_status !== 'Returned'"
								size="sm"
								variant="ghost"
								:aria-label="__('Record a return for {0}', [line.bill_no || line.invoice])"
								@click="emit('return', line, group)"
							>
								{{ __("Record return") }}
							</Button>
						</td>
					</tr>
				</template>
				<tr>
					<th
						scope="row"
						:colspan="mode === 'track' ? 2 : 3"
						class="!text-left !text-sm !font-semibold !text-ink-gray-9"
					>
						{{ __("Total") }}
					</th>
					<td class="ph-r ph-num font-semibold text-ink-gray-9">
						{{ formatMoney(total, currency) }}
					</td>
					<td v-if="mode === 'track'" colspan="2" />
					<td v-if="mode !== 'view'" />
				</tr>
			</tbody>
		</table>
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Button } from "frappe-ui";
import StatusPill from "./StatusPill.vue";
import { __ } from "../translation";
import { formatDate, formatMoney } from "../lib/format";
import { openForm } from "../lib/desk";
import type { RunGroup, RunLine } from "../types";

const props = defineProps<{
	groups: RunGroup[];
	total: number;
	currency: string;
	mode: "edit" | "view" | "track";
	busyRow?: string | null;
	canReturn?: boolean;
}>();
const emit = defineEmits<{
	(e: "remove", line: RunLine): void;
	(e: "return", line: RunLine, group: RunGroup): void;
}>();

/** a salary or expense claim file pays employees */
const employees = computed(() => props.groups.some((group) => group.party_type === "Employee"));
</script>
