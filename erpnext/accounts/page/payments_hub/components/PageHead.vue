<template>
	<div class="flex flex-wrap items-start gap-3">
		<div class="min-w-0 flex-1">
			<h1
				ref="heading"
				tabindex="-1"
				class="flex flex-wrap items-center gap-2 text-xl font-semibold text-ink-gray-9 outline-none"
			>
				{{ title }}
				<slot name="badge" />
			</h1>
			<p v-if="subtitle || $slots.subtitle" class="mt-0.5 text-sm text-ink-gray-5">
				<slot name="subtitle">{{ subtitle }}</slot>
			</p>
		</div>
		<div v-if="$slots.actions" class="flex flex-wrap items-center gap-2">
			<slot name="actions" />
		</div>
	</div>
</template>

<script setup lang="ts">
import { ref } from "vue";

defineProps<{ title: string; subtitle?: string }>();
const heading = ref<HTMLElement | null>(null);
/** The shell moves focus here when the screen changes, so screen readers hear the new title. */
defineExpose({ focus: () => heading.value?.focus() });
</script>
