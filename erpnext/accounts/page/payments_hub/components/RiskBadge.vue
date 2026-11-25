<template>
	<!-- the band is spelled out: the colour only repeats it -->
	<Badge
		v-if="risk"
		:theme="riskTone(risk.band)"
		variant="subtle"
		size="md"
		:label="`${risk.score} · ${riskBandLabel(risk.band)}`"
		:aria-label="__('Risk score {0} out of 100: {1}', [risk.score, riskBandLabel(risk.band)])"
	/>
	<span v-else class="text-ink-gray-5">—</span>
</template>

<script setup lang="ts">
import { Badge } from "frappe-ui";
import { __ } from "../translation";
import { riskBandLabel, riskTone } from "../lib/risk";
import type { Risk } from "../types";

defineProps<{ risk: Risk | null | undefined }>();
</script>
