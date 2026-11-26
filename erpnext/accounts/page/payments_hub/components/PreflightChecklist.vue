<template>
	<div>
		<p v-if="!issues.length" class="flex items-center gap-2 text-sm text-ink-green-7">
			<LucideCircleCheck class="h-4 w-4 shrink-0" aria-hidden="true" />
			{{ okText || __("Every check passes") }}
		</p>
		<ul v-else class="flex flex-col gap-2.5">
			<li v-for="(issue, index) in issues" :key="index" class="flex items-start gap-2.5">
				<span
					class="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full"
					:class="
						issue.level === 'error'
							? 'bg-surface-red-2 text-ink-red-7'
							: 'bg-surface-amber-2 text-ink-amber-7'
					"
				>
					<LucideX v-if="issue.level === 'error'" class="h-3 w-3" aria-hidden="true" />
					<LucideTriangleAlert v-else class="h-3 w-3" aria-hidden="true" />
				</span>
				<div class="min-w-0 flex-1 text-sm text-ink-gray-8">
					<span class="sr-only">{{ issue.level === "error" ? __("Error") : __("Warning") }}: </span>
					<!-- server-built, translated message: only its formatting tags are kept (lib/html.ts) -->
					<span class="ph-html" v-html="safeHtml(issue.message)" />
					<div v-if="fixable(issue)" class="mt-1">
						<Button size="sm" variant="outline" @click="emit('fix', issue)">{{
							issue.code === "iban_changed"
								? __("Confirm the new IBAN…")
								: __("Add bank details")
						}}</Button>
					</div>
				</div>
			</li>
		</ul>
	</div>
</template>

<script setup lang="ts">
import { Button } from "frappe-ui";
import { __ } from "../translation";
import { safeHtml } from "../lib/html";
import type { PreflightIssue } from "../types";

const props = defineProps<{
	issues: PreflightIssue[];
	okText?: string;
	canFix?: (issue: PreflightIssue) => boolean;
}>();
const emit = defineEmits<{ (e: "fix", issue: PreflightIssue): void }>();
const fixable = (issue: PreflightIssue) => (props.canFix ? props.canFix(issue) : false);
</script>
