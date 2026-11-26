<template>
	<div class="flex flex-col items-start gap-0.5">
		<button
			v-if="item.order && ['in_file', 'needs_approval', 'sent'].includes(key)"
			type="button"
			class="ph-focus rounded-4"
			:aria-label="__('Open the transfer file {0}', [item.order.name])"
			@click="emit('open-run', item.order.name)"
		>
			<Badge :theme="tone" variant="subtle" :label="label" />
		</button>
		<Badge v-else :theme="tone" variant="subtle">
			<template v-if="key === 'ready'" #prefix>
				<LucideCheck class="h-3 w-3" aria-hidden="true" />
			</template>
			<template v-else-if="blocked" #prefix>
				<LucideCircleAlert class="h-3 w-3" aria-hidden="true" />
			</template>
			{{ label }}
		</Badge>
		<span v-if="detail" class="text-xs text-ink-gray-5">{{ detail }}</span>
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Badge } from "frappe-ui";
import { __ } from "../translation";
import { formatDate, formatMoney, formatNumber } from "../lib/format";
import type { SupplierItem } from "../types";

const props = defineProps<{ item: SupplierItem }>();
const emit = defineEmits<{ (e: "open-run", name: string): void }>();

const key = computed(() => props.item.readiness.key);
const blocked = computed(() => props.item.readiness.blocked);

const tone = computed(() => {
	switch (key.value) {
		case "ready":
		case "discount":
			return "green";
		case "in_file":
		case "sent":
			return "blue";
		case "needs_approval":
		case "on_hold":
		case "hold_expired":
			return "amber";
		case "no_bank_account":
		case "no_iban":
		case "returned":
			return "red";
		default:
			return "gray";
	}
});

const label = computed(() => {
	const { item } = props;
	switch (key.value) {
		case "ready":
			return item.bic_ok ? __("IBAN · BIC") : __("IBAN · BIC derived");
		case "discount":
			return __("{0} % off if paid by {1} · {2}", [
				formatNumber(item.discount?.percent || 0, 2),
				formatDate(item.discount?.until),
				formatMoney(item.discount?.amount || 0, item.currency),
			]);
		case "other_method":
			return __("Paid by {0}", [item.pay_by.mode || ""]);
		case "in_file":
			return __("In {0}", [item.order?.name || ""]);
		case "needs_approval":
			return __("Needs approval · {0}", [item.order?.name || ""]);
		case "sent":
			return item.execution_date
				? __("Sent for {0} · {1}", [formatDate(item.execution_date), item.order?.name || ""])
				: __("Sent · {0}", [item.order?.name || ""]);
		case "returned":
			return item.return_reason_code
				? __("Returned · {0}", [item.return_reason_code])
				: __("Returned by the bank");
		case "on_hold":
			return item.release_date
				? __("On hold until {0}", [formatDate(item.release_date)])
				: __("On hold");
		case "hold_expired":
			return __("Hold ended on {0}", [formatDate(item.release_date)]);
		case "no_bank_account":
			return __("No bank account");
		case "no_iban":
			return __("IBAN missing");
		default:
			return "";
	}
});

// the hold comment says why: shown, not hidden in a tooltip
const detail = computed(() =>
	["on_hold", "hold_expired"].includes(key.value) ? props.item.hold_comment || "" : ""
);
</script>
