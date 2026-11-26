<template>
	<ul class="flex flex-col gap-3">
		<li v-for="item in items" :key="`${item.run}:${item.row}`" class="flex items-start gap-2.5">
			<span
				aria-hidden="true"
				class="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-surface-red-2 text-ink-red-7"
			>
				<LucideUndo2 class="h-3 w-3" />
			</span>
			<div class="min-w-0 flex-1 text-sm">
				<p class="font-semibold text-ink-gray-9">
					{{ __("{0}: {1} returned", [item.party, formatMoney(item.amount, currency)]) }}
				</p>
				<p class="text-ink-gray-6">
					{{ __("From {0}", [item.run])
					}}<template v-if="item.date"> · {{ formatDate(item.date) }}</template
					><template v-if="item.reason_code">
						· {{ __("reason {0}", [item.reason_code]) }}</template
					>
				</p>
				<p class="text-xs text-ink-gray-5">
					{{
						lane === "pay"
							? __(
									"The invoice is open again. Ask the supplier for valid bank details, then add it to the next run."
							  )
							: __(
									"The invoice is open again. Present it in the next direct debit run or send a payment link."
							  )
					}}
				</p>
				<div class="mt-1.5 flex flex-wrap gap-2"><slot name="actions" :item="item" /></div>
			</div>
		</li>
	</ul>
</template>

<script setup lang="ts">
import { __ } from "../translation";
import { formatDate, formatMoney } from "../lib/format";
import type { RunLane } from "../lib/route";
import type { HubException } from "../types";

defineProps<{ items: HubException[]; currency: string; lane: RunLane }>();
</script>
