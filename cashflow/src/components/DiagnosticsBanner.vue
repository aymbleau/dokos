<template>
	<section
		v-if="visible.length"
		class="rounded-md border border-outline-gray-2 bg-surface-gray-1"
		role="status"
		aria-live="polite"
	>
		<button
			type="button"
			class="flex w-full items-center gap-3 px-3 py-2 text-left text-sm"
			:aria-expanded="open"
			aria-controls="cf-diagnostics-list"
			@click="open = !open"
		>
			<span class="shrink-0 text-base" aria-hidden="true">{{ icon(visible[0].severity) }}</span>
			<span class="flex-1 truncate">
				<span class="font-medium">{{ headline }}</span>
				<span class="text-ink-gray-6"> · {{ visible[0].title }}</span>
			</span>
			<!-- self-contained strings: a bare "Review" collides with the noun sense elsewhere -->
			<span class="shrink-0 text-ink-gray-6">{{
				open ? __("Hide the checks") : __("Review the checks")
			}}</span>
		</button>

		<!-- v-if, not v-show: tailwind utilities carry !important here, so `.flex` would
		     beat the inline display:none and the panel would never collapse -->
		<ul v-if="open" id="cf-diagnostics-list" class="flex flex-col gap-2 px-3 pb-3">
			<li
				v-for="diagnostic in visible"
				:key="diagnostic.code"
				class="rounded border border-outline-gray-1 bg-surface-white p-3"
			>
				<div class="flex items-start gap-2">
					<span class="shrink-0 text-base" aria-hidden="true">{{ icon(diagnostic.severity) }}</span>
					<div class="flex-1">
						<p class="text-sm font-medium">
							<span class="sr-only">{{ severityLabel(diagnostic.severity) }} · </span>
							{{ diagnostic.title }}
						</p>
						<p class="mt-0.5 text-sm text-ink-gray-6">{{ diagnostic.message }}</p>

						<ul v-if="diagnostic.details.length" class="mt-2 flex flex-col gap-1">
							<li
								v-for="detail in diagnostic.details"
								:key="detail.label"
								class="flex items-baseline justify-between gap-3 text-xs text-ink-gray-7"
							>
								<button
									v-if="detail.route"
									type="button"
									class="truncate text-left underline underline-offset-2"
									@click="emit('navigate', detail.route)"
								>
									{{ detail.label }}
								</button>
								<span v-else class="truncate">{{ detail.label }}</span>
								<span v-if="detail.amount !== null" class="shrink-0 tabular-nums">{{
									money(detail.amount)
								}}</span>
							</li>
							<li v-if="diagnostic.more" class="text-xs text-ink-gray-5">
								{{ __("and {0} more", [diagnostic.more]) }}
							</li>
						</ul>
					</div>
					<div class="flex shrink-0 flex-col items-end gap-1">
						<Button
							v-if="diagnostic.action"
							variant="outline"
							size="sm"
							:loading="running === diagnostic.code"
							@click="run(diagnostic)"
							>{{ diagnostic.action.label }}</Button
						>
						<Button
							v-if="diagnostic.severity !== 'critical'"
							variant="ghost"
							size="sm"
							@click="dismiss(diagnostic)"
							>{{ __("Dismiss this check") }}</Button
						>
					</div>
				</div>
			</li>
			<li v-if="dismissedCount" class="text-xs text-ink-gray-5">
				<button
					type="button"
					class="underline underline-offset-2"
					@click="showDismissed = !showDismissed"
				>
					{{
						showDismissed
							? __("Hide dismissed checks")
							: __("Show {0} dismissed check(s)", [dismissedCount])
					}}
				</button>
			</li>
		</ul>
	</section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { Button } from "frappe-ui";
import { frappeRequest } from "frappe-ui";
import { __ } from "../translation";
import { formatMoney } from "../lib/format";
import type { Diagnostic } from "../types";

const props = defineProps<{
	diagnostics: Diagnostic[];
	currency: string;
	company: string;
}>();

const emit = defineEmits<{
	(event: "navigate", route: string): void;
	(event: "changed"): void;
}>();

const STORAGE_KEY = "erpnext:cashflow:dismissed";

const open = ref(false);
const showDismissed = ref(false);
const running = ref<string | null>(null);
const dismissedAt = ref<Record<string, string>>(stored());

function stored(): Record<string, string> {
	try {
		return JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
	} catch {
		return {};
	}
}

// a finding is dismissed for the shape it had: when the amount or the count moves,
// the situation changed and the user has to see it again
function signature(diagnostic: Diagnostic): string {
	return `${props.company}:${diagnostic.code}:${Math.round(diagnostic.amount || 0)}:${diagnostic.count}`;
}

const dismissedList = computed(() =>
	props.diagnostics.filter(
		(diagnostic) =>
			diagnostic.severity !== "critical" && dismissedAt.value[diagnostic.code] === signature(diagnostic)
	)
);
const dismissedCount = computed(() => dismissedList.value.length);
const visible = computed(() =>
	showDismissed.value
		? props.diagnostics
		: props.diagnostics.filter((diagnostic) => !dismissedList.value.includes(diagnostic))
);

const headline = computed(() => __("{0} check(s) need your attention", [visible.value.length]));
const money = (value: number) => formatMoney(value, props.currency);

function icon(severity: string): string {
	if (severity === "critical") return "⛔";
	return severity === "warning" ? "⚠️" : "ℹ️";
}

function severityLabel(severity: string): string {
	if (severity === "critical") return __("Critical");
	return severity === "warning" ? __("Warning") : __("Information");
}

function dismiss(diagnostic: Diagnostic) {
	dismissedAt.value = { ...dismissedAt.value, [diagnostic.code]: signature(diagnostic) };
	try {
		localStorage.setItem(STORAGE_KEY, JSON.stringify(dismissedAt.value));
	} catch {
		// a browser that refuses storage just gets the check back next time
	}
}

async function run(diagnostic: Diagnostic) {
	const action = diagnostic.action;
	if (!action) return;
	if (action.route) {
		emit("navigate", action.route);
		return;
	}
	if (!action.method) return;
	running.value = diagnostic.code;
	try {
		await frappeRequest({
			url: `/api/method/${action.method}`,
			method: "POST",
			params: action.args || {},
		});
		emit("changed");
	} finally {
		running.value = null;
	}
}
</script>
