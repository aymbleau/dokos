<template>
	<div class="ph-scroll">
		<table class="ph-table">
			<caption class="sr-only">
				{{
					caption
				}}
			</caption>
			<thead>
				<tr>
					<th scope="col">{{ __("Run", undefined, "Payments Hub") }}</th>
					<th scope="col">{{ dateLabel }}</th>
					<th scope="col" class="ph-r">{{ __("Lines") }}</th>
					<th scope="col" class="ph-r">{{ __("Total") }}</th>
					<th scope="col">{{ __("Status") }}</th>
				</tr>
			</thead>
			<tbody>
				<tr v-for="run in runs" :key="run.name">
					<td>
						<button
							type="button"
							class="ph-focus rounded-4 font-medium text-ink-gray-9 underline-offset-2 hover:underline"
							@click="emit('open', run.name)"
						>
							{{ run.name }}
						</button>
						<p v-if="run.kind === 'employees'" class="text-xs text-ink-gray-5">
							{{ __("Employees") }}
						</p>
						<p v-if="run.exceptions" class="text-xs text-ink-red-7">
							{{ __("{0} returned", [run.exceptions]) }}
						</p>
					</td>
					<td>{{ formatDate(run.execution_date) }}</td>
					<td class="ph-r ph-num">{{ run.count }}</td>
					<td class="ph-r ph-num">{{ formatMoney(run.total, currency) }}</td>
					<td class="flex flex-wrap gap-1">
						<StatusPill :status="run.status" />
						<StatusPill
							v-if="
								run.approval_status &&
								!/^approved$/i.test(run.approval_status) &&
								run.status !== 'Draft'
							"
							:status="run.approval_status"
						/>
					</td>
				</tr>
			</tbody>
		</table>
	</div>
</template>

<script setup lang="ts">
import StatusPill from "./StatusPill.vue";
import { __ } from "../translation";
import { formatDate, formatMoney } from "../lib/format";
import type { RunSummary } from "../types";

defineProps<{ runs: RunSummary[]; currency: string; caption: string; dateLabel: string }>();
const emit = defineEmits<{ (e: "open", name: string): void }>();
</script>
