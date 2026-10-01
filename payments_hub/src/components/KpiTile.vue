<template>
	<button
		type="button"
		class="ph-focus flex min-w-0 flex-col items-start gap-1 rounded-lg border border-outline-gray-2 bg-surface-base p-3 text-left transition-colors hover:bg-surface-gray-1"
		@click="emit('select')"
	>
		<span class="flex items-center gap-1.5 text-sm text-ink-gray-6">
			<span aria-hidden="true" class="h-2 w-2 shrink-0 rounded-full" :class="DOTS[tone]" />
			{{ label }}
		</span>
		<span class="ph-num text-2xl font-semibold text-ink-gray-9">{{ value }}</span>
		<span class="text-xs text-ink-gray-5">{{ foot }}</span>
	</button>
</template>

<script setup lang="ts">
import type { Tone } from "../lib/status";

withDefaults(defineProps<{ label: string; value: string; foot: string; tone?: Tone }>(), {
	tone: "gray",
});
const emit = defineEmits<{ (e: "select"): void }>();

const DOTS: Record<Tone, string> = {
	gray: "bg-surface-gray-5",
	blue: "bg-surface-blue-5",
	green: "bg-surface-green-5",
	amber: "bg-surface-amber-5",
	red: "bg-surface-red-5",
	violet: "bg-surface-violet-5",
};
</script>
