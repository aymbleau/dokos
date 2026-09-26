<template>
	<!-- lucide octagon-x / triangle-alert / info, in the theme's ink rather than emoji colours -->
	<svg
		aria-hidden="true"
		class="h-4 w-4 shrink-0"
		:class="
			severity === 'critical'
				? 'text-ink-red-7'
				: severity === 'warning'
				? 'text-ink-amber-7'
				: 'text-ink-blue-7'
		"
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="2"
		stroke-linecap="round"
		stroke-linejoin="round"
	>
		<template v-if="severity === 'critical'">
			<path
				d="M2.586 16.726A2 2 0 0 1 2 15.312V8.688a2 2 0 0 1 .586-1.414l4.688-4.688A2 2 0 0 1 8.688 2h6.624a2 2 0 0 1 1.414.586l4.688 4.688A2 2 0 0 1 22 8.688v6.624a2 2 0 0 1-.586 1.414l-4.688 4.688a2 2 0 0 1-1.414.586H8.688a2 2 0 0 1-1.414-.586z"
			/>
			<path d="m15 9-6 6M9 9l6 6" />
		</template>
		<path
			v-else-if="severity === 'warning'"
			d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3M12 9v4M12 17h.01"
		/>
		<template v-else>
			<circle cx="12" cy="12" r="10" />
			<path d="M12 16v-4M12 8h.01" />
		</template>
	</svg>
</template>

<script setup lang="ts">
defineProps<{ severity: string }>();
</script>
