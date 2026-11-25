<template>
	<!-- the label is always spelled out: the colour only repeats it -->
	<Badge :theme="tone" variant="subtle" size="md" :label="text" />
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Badge } from "frappe-ui";
import { statusLabel, statusTone } from "../lib/status";

const props = defineProps<{ status: string | null | undefined; label?: string }>();
const tone = computed(() => statusTone(props.status));
const text = computed(() => props.label || statusLabel(props.status));
</script>
