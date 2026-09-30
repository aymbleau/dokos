<template>
	<section
		class="min-w-0 rounded-lg border border-outline-gray-2 bg-surface-base"
		:aria-labelledby="title ? headingId : undefined"
	>
		<header
			v-if="title || $slots.actions"
			class="flex flex-wrap items-center gap-2 border-b border-outline-gray-1 px-4 py-2.5"
		>
			<h2 :id="headingId" class="text-base font-semibold text-ink-gray-9">{{ title }}</h2>
			<slot name="badge" />
			<span v-if="hint" class="text-xs text-ink-gray-5">{{ hint }}</span>
			<span class="flex-1" />
			<slot name="actions" />
		</header>
		<div :class="flush ? '' : 'p-4'">
			<slot />
		</div>
	</section>
</template>

<script setup lang="ts">
import { useId } from "vue";

defineProps<{ title?: string; hint?: string; flush?: boolean }>();
const headingId = `ph-panel-${useId()}`;
</script>
