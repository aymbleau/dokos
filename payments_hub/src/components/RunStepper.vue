<template>
	<ol class="grid grid-cols-2 gap-2 md:grid-cols-4" :aria-label="__('Progress of the run')">
		<li
			v-for="(step, index) in steps"
			:key="step.key"
			:aria-current="index === current ? 'step' : undefined"
			class="flex items-start gap-2.5 rounded-lg border px-3 py-2.5"
			:class="
				index === current
					? 'border-outline-gray-4 bg-surface-gray-2'
					: 'border-outline-gray-2 bg-surface-base'
			"
		>
			<span
				aria-hidden="true"
				class="ph-num flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold"
				:class="
					index < current
						? 'bg-surface-green-2 text-ink-green-7'
						: index === current
						? 'bg-surface-gray-9 text-ink-white'
						: 'bg-surface-gray-2 text-ink-gray-5'
				"
			>
				<LucideCheck v-if="index < current" class="h-3.5 w-3.5" />
				<template v-else>{{ index + 1 }}</template>
			</span>
			<span class="min-w-0">
				<span
					class="block text-sm font-semibold"
					:class="index > current ? 'text-ink-gray-5' : 'text-ink-gray-9'"
				>
					{{ step.label }}
					<span class="sr-only">
						·
						{{
							index < current
								? __("done")
								: index === current
								? __("current step")
								: __("to do")
						}}
					</span>
				</span>
				<span class="block text-xs text-ink-gray-5">{{ step.hint }}</span>
			</span>
		</li>
	</ol>
</template>

<script setup lang="ts">
import { __ } from "../translation";

defineProps<{ steps: { key: string; label: string; hint: string }[]; current: number }>();
</script>
