<script setup>
import { useId } from "vue";

// A titled block, drawn as Payments Hub draws its panels.

defineProps({
	title: { type: String, default: null },
	flush: { type: Boolean, default: false },
});
const heading = `ai-panel-${useId()}`;
</script>

<template>
	<section
		class="min-w-0 rounded-6 border border-outline-gray-2 bg-surface-base"
		:aria-labelledby="title ? heading : undefined"
	>
		<header
			v-if="title || $slots.actions"
			class="flex flex-wrap items-center gap-2 border-b border-outline-gray-1 px-4 py-2.5"
		>
			<h2 :id="heading" class="text-base font-semibold text-ink-gray-9">{{ title }}</h2>
			<slot name="badge" />
			<span class="flex-1" />
			<slot name="actions" />
		</header>
		<div :class="flush ? '' : 'p-4'">
			<slot />
		</div>
	</section>
</template>
