<template>
	<Dialog :open="open" :title="title" size="sm" @update:open="(value) => emit('update:open', value)">
		<template #default>
			<p class="text-sm text-ink-gray-7">{{ message }}</p>
		</template>
		<template #actions>
			<div class="flex justify-end gap-2">
				<Button variant="ghost" @click="emit('update:open', false)">{{ __("Cancel") }}</Button>
				<Button
					variant="solid"
					:theme="danger ? 'red' : 'gray'"
					:loading="loading"
					@click="emit('confirm')"
				>
					{{ confirmLabel }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { Button, Dialog } from "frappe-ui";
import { __ } from "../translation";

defineProps<{
	open: boolean;
	title: string;
	message: string;
	confirmLabel: string;
	danger?: boolean;
	loading?: boolean;
}>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void; (e: "confirm"): void }>();
</script>
