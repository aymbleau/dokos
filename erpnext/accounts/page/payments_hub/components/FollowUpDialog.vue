<template>
	<Dialog :open="open" :title="title" size="lg" @update:open="(value) => emit('update:open', value)">
		<template #default>
			<FollowUpForm
				:reference="reference"
				:follow-up="followUp"
				:initial-mode="initialMode"
				@done="done"
				@cancel="emit('update:open', false)"
			/>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Dialog } from "frappe-ui";
import FollowUpForm from "./FollowUpForm.vue";
import { __ } from "../translation";
import type { FollowUpDoctype, FollowUpMode, FollowUpState } from "../types";

const props = defineProps<{
	open: boolean;
	reference: { doctype: FollowUpDoctype; name: string; label: string } | null;
	followUp?: FollowUpState | null;
	initialMode?: FollowUpMode;
}>();
const emit = defineEmits<{
	(e: "update:open", value: boolean): void;
	(e: "done", mode: FollowUpMode): void;
}>();

const title = computed(() => props.reference?.label || __("Follow up"));

function done(mode: FollowUpMode) {
	emit("done", mode);
	emit("update:open", false);
}
</script>
