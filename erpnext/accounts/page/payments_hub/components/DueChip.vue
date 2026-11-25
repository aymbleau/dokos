<template>
	<span class="flex flex-col">
		<span class="text-sm" :class="tone">{{ formatDate(date) }}</span>
		<span class="text-xs" :class="days < 0 ? 'text-ink-red-6' : 'text-ink-gray-5'">{{ relative }}</span>
	</span>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { __ } from "../translation";
import { daysFrom, formatDate } from "../lib/format";

const props = defineProps<{ date: string | null | undefined }>();
const days = computed(() => daysFrom(props.date));
// the words carry the meaning, the red only repeats it
const relative = computed(() => {
	if (!props.date) return "";
	if (days.value === 0) return __("due today");
	if (days.value < 0) return __("{0} d overdue", [-days.value]);
	return __("in {0} d", [days.value]);
});
const tone = computed(() =>
	days.value < 0 ? "font-medium text-ink-red-7" : days.value <= 7 ? "text-ink-gray-9" : "text-ink-gray-7"
);
</script>
