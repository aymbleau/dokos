<template>
	<ol class="flex flex-col gap-0" :aria-label="__('Timeline')">
		<li v-for="(step, index) in steps" :key="step.key" class="relative flex gap-3 pb-4 last:pb-0">
			<span
				v-if="index < steps.length - 1"
				aria-hidden="true"
				class="absolute left-[9px] top-5 h-full w-px"
				:class="step.done ? 'bg-surface-green-3' : 'bg-surface-gray-3'"
			/>
			<span
				aria-hidden="true"
				class="relative z-[1] mt-0.5 flex h-[19px] w-[19px] shrink-0 items-center justify-center rounded-full border-2"
				:class="
					step.done
						? 'border-outline-green-3 bg-surface-green-2 text-ink-green-7'
						: index === current
						? 'border-outline-gray-5 bg-surface-base'
						: 'border-outline-gray-2 bg-surface-base'
				"
			>
				<LucideCheck v-if="step.done" class="h-2.5 w-2.5" />
			</span>
			<div :aria-current="index === current ? 'step' : undefined" class="min-w-0">
				<p
					class="text-sm font-semibold"
					:class="step.done || index === current ? 'text-ink-gray-9' : 'text-ink-gray-5'"
				>
					{{ step.label }}
					<span class="sr-only"
						>· {{ step.done ? __("done") : index === current ? __("next") : __("to come") }}</span
					>
				</p>
				<p class="text-xs text-ink-gray-5">
					<template v-if="step.date">{{ formatDateTime(step.date) }}</template>
					<template v-if="step.date && step.by"> · </template>
					<template v-if="step.by">{{ step.by }}</template>
					<template v-if="!step.date && !step.by && index === current">{{ pendingText }}</template>
				</p>
			</div>
		</li>
	</ol>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { __ } from "../translation";
import { formatDateTime } from "../lib/format";
import type { TimelineStep } from "../types";

const props = defineProps<{ steps: TimelineStep[]; pendingText?: string }>();
const current = computed(() => props.steps.findIndex((step) => !step.done));
</script>
