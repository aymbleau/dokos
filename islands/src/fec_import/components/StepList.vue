<script setup>
import { Button } from "frappe-ui";

// The import as a checklist: each step says what it does, whether it is done, and
// carries its own action. Done and locked are said in words, not only by the icon.

defineProps({
	steps: { type: Array, required: true },
	next: { type: String, default: null },
	readOnly: { type: Boolean, default: false },
});
const emit = defineEmits(["run"]);

const __ = window.__;
</script>

<template>
	<section class="rounded-6 border border-outline-gray-2 bg-surface-base" :aria-label="__('Import steps')">
		<ol class="divide-y divide-outline-gray-1">
			<li
				v-for="(step, index) in steps"
				:key="step.key"
				class="flex flex-wrap items-center gap-x-4 gap-y-2 px-6 py-4"
				:aria-current="step.key === next ? 'step' : undefined"
			>
				<span
					class="flex size-7 shrink-0 items-center justify-center rounded-full text-sm-medium"
					:class="
						step.done
							? 'bg-surface-green-2 text-ink-green-6'
							: step.key === next
							? 'bg-surface-gray-10 text-ink-base'
							: 'border border-outline-gray-3 text-ink-gray-6'
					"
					aria-hidden="true"
				>
					<span v-if="step.done" class="lucide-check size-4" />
					<template v-else>{{ index + 1 }}</template>
				</span>
				<div class="flex min-w-0 flex-1 flex-col gap-0.5">
					<span
						class="text-base-medium"
						:class="step.locked ? 'text-ink-gray-5' : 'text-ink-gray-9'"
					>
						{{ step.label }}
						<span class="sr-only">
							{{ step.done ? __("(done)") : step.locked ? __("(not available yet)") : "" }}
						</span>
					</span>
					<span class="text-p-sm" :class="step.warning ? 'text-ink-amber-7' : 'text-ink-gray-6'">
						{{ step.detail }}
					</span>
				</div>
				<Button
					v-if="step.action && !readOnly"
					:variant="step.key === next ? 'solid' : 'subtle'"
					:icon-left="step.icon"
					:label="step.action"
					:disabled="step.locked"
					:loading="step.loading"
					@click="emit('run', step.key)"
				/>
			</li>
		</ol>
	</section>
</template>
