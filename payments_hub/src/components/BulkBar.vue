<template>
	<div
		role="region"
		:aria-label="__('Selection')"
		class="sticky bottom-3 z-10 flex flex-wrap items-center gap-3 rounded-lg border border-outline-gray-3 bg-surface-elevation-2 px-4 py-2.5 shadow-lg"
	>
		<p class="text-sm font-semibold text-ink-gray-9" aria-live="polite">
			{{ summary }}
		</p>
		<p v-if="note" class="text-sm text-ink-gray-6">{{ note }}</p>
		<span class="flex-1" />
		<Button variant="ghost" @click="emit('clear')">{{ __("Clear selection") }}</Button>
		<slot />
	</div>
</template>

<script setup lang="ts">
import { Button } from "frappe-ui";
import { __ } from "../translation";

defineProps<{ summary: string; note?: string }>();
const emit = defineEmits<{ (e: "clear"): void }>();
</script>
