<script setup>
import { computed } from "vue";
import { Badge, Button } from "frappe-ui";
import { RUN_TONES, when } from "../utils.js";

// One exchange: how often it runs, its key count, its last run and its buttons.

const props = defineProps({
	card: { type: Object, required: true },
	allowed: { type: Function, required: true },
	running: { type: String, default: null },
});
const emit = defineEmits(["trigger"]);

const __ = window.__;

const ICONS = {
	send: "lucide-arrow-right",
	import: "lucide-arrow-left",
	attachments: "lucide-paperclip",
	balance_check: "lucide-scale",
};

const last = computed(() => props.card.last_run);
const actions = computed(() => props.card.actions.filter(props.allowed));
</script>

<template>
	<article
		class="flex min-w-0 flex-col gap-3 rounded-6 border border-outline-gray-2 bg-surface-base p-4"
		:aria-labelledby="`card-${card.id}`"
	>
		<div class="flex items-center justify-between gap-2">
			<div class="flex items-center gap-2">
				<span
					:class="[ICONS[card.id] || 'lucide-repeat', 'size-4 text-ink-gray-6']"
					aria-hidden="true"
				/>
				<h3 :id="`card-${card.id}`" class="text-base font-semibold text-ink-gray-9">
					{{ card.label }}
				</h3>
			</div>
			<Badge :label="card.schedule" :theme="card.scheduled ? 'blue' : 'gray'" />
		</div>

		<div v-if="card.metric" class="flex items-baseline gap-1.5">
			<span class="text-2xl font-semibold text-ink-gray-9">{{ card.metric.value }}</span>
			<span class="text-sm text-ink-gray-6">{{ card.metric.label }}</span>
		</div>

		<dl class="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
			<dt class="text-ink-gray-5">{{ __("Last run") }}</dt>
			<dd v-if="last" class="flex min-w-0 items-center gap-1.5 text-ink-gray-7">
				<span
					class="size-1.5 shrink-0 rounded-full"
					:class="{
						'bg-surface-green-7': RUN_TONES[last.status] === 'green',
						'bg-surface-amber-7': RUN_TONES[last.status] === 'amber',
						'bg-surface-red-7': RUN_TONES[last.status] === 'red',
					}"
					aria-hidden="true"
				/>
				<span class="sr-only">{{ __(last.status) }}:</span>
				<span class="truncate" :title="last.summary"> {{ when(last.at) }} · {{ last.summary }} </span>
			</dd>
			<dd v-else class="text-ink-gray-5">{{ __("Never") }}</dd>
			<template v-for="detail in card.details" :key="detail.label">
				<dt class="text-ink-gray-5">{{ detail.label }}</dt>
				<dd class="text-ink-gray-7">{{ detail.value || __("None") }}</dd>
			</template>
		</dl>

		<div v-if="actions.length" class="mt-auto flex flex-wrap gap-1.5">
			<Button
				v-for="action in actions"
				:key="action.id"
				:label="action.label"
				:variant="action.primary ? 'solid' : 'subtle'"
				:disabled="action.disabled"
				:loading="running === action.id"
				@click="emit('trigger', action)"
			/>
		</div>
	</article>
</template>
