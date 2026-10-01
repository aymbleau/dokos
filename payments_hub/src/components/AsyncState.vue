<template>
	<div
		v-if="loading && !hasData"
		class="flex items-center gap-2 py-10 text-sm text-ink-gray-5"
		role="status"
	>
		<LoadingIndicator class="h-4 w-4" aria-hidden="true" />
		{{ loadingText || __("Loading...") }}
	</div>
	<div
		v-else-if="error"
		role="alert"
		class="flex flex-wrap items-center gap-3 rounded-md border border-outline-red-2 bg-surface-red-1 px-3 py-2 text-sm text-ink-red-7"
	>
		<span class="flex-1">{{ error }}</span>
		<Button variant="outline" size="sm" @click="emit('retry')">{{ __("Try again") }}</Button>
	</div>
	<div
		v-else-if="empty"
		class="rounded-lg border border-dashed border-outline-gray-3 px-4 py-8 text-center"
	>
		<p class="text-base text-ink-gray-7">{{ emptyTitle }}</p>
		<p v-if="emptyText" class="mx-auto mt-1 max-w-prose text-sm text-ink-gray-5">{{ emptyText }}</p>
		<div v-if="$slots.emptyActions" class="mt-3 flex justify-center gap-2">
			<slot name="emptyActions" />
		</div>
	</div>
	<slot v-else />
</template>

<script setup lang="ts">
import { Button, LoadingIndicator } from "frappe-ui";
import { __ } from "../translation";

defineProps<{
	loading: boolean;
	error: string | null;
	hasData: boolean;
	empty?: boolean;
	emptyTitle?: string;
	emptyText?: string;
	loadingText?: string;
}>();
const emit = defineEmits<{ (e: "retry"): void }>();
</script>
