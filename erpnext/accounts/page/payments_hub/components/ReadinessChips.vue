<template>
	<ul class="flex flex-wrap items-center gap-1" :aria-label="__('Readiness')">
		<li v-if="row.in_order">
			<button type="button" class="ph-focus rounded-4" @click="emit('open-run', String(row.in_order))">
				<Badge theme="blue" variant="subtle" :label="__('In {0}', [String(row.in_order)])" />
			</button>
		</li>
		<li v-if="row.on_hold">
			<Badge
				theme="amber"
				variant="subtle"
				:label="
					row.release_date ? __('On hold until {0}', [formatDate(row.release_date)]) : __('On hold')
				"
				:title="row.hold_comment || undefined"
			/>
			<span v-if="row.hold_comment" class="sr-only">{{ row.hold_comment }}</span>
		</li>
		<li v-if="!row.iban_ok">
			<button
				type="button"
				class="ph-focus rounded-4"
				:aria-label="__('No IBAN for {0}: add bank details', [row.supplier_name || row.supplier])"
				@click="emit('fix', row)"
			>
				<Badge theme="red" variant="subtle">
					<template #prefix><LucideCircleAlert class="h-3 w-3" aria-hidden="true" /></template>
					{{ __("No IBAN · fix") }}
				</Badge>
			</button>
		</li>
		<li v-else>
			<Badge theme="green" variant="subtle">
				<template #prefix><LucideCheck class="h-3 w-3" aria-hidden="true" /></template>
				{{ __("IBAN") }}
			</Badge>
		</li>
		<li v-if="row.iban_ok && !row.bic_ok">
			<Badge
				theme="gray"
				variant="subtle"
				:label="__('BIC derived')"
				:title="__('Derived from the IBAN when the file is built')"
			/>
		</li>
		<li v-if="ready">
			<Badge theme="green" variant="subtle" :label="__('Ready to pay')" />
		</li>
	</ul>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Badge } from "frappe-ui";
import { __ } from "../translation";
import { formatDate } from "../lib/format";
import type { Payable } from "../types";

const props = defineProps<{ row: Payable }>();
const emit = defineEmits<{ (e: "fix", row: Payable): void; (e: "open-run", name: string): void }>();
const ready = computed(() => !props.row.on_hold && props.row.iban_ok && !props.row.in_order);
</script>
