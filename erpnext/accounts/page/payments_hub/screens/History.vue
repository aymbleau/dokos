<template>
	<div class="flex flex-col gap-4">
		<PageHead
			ref="head"
			:title="__('History')"
			:subtitle="__('Every action taken from the payments hub: who did what, when, on which document.')"
		/>

		<form class="flex flex-wrap items-end gap-3" role="search" @submit.prevent="search">
			<TextInput
				v-model="query"
				type="search"
				class="w-72"
				:label="__('Party or document')"
				:placeholder="__('Customer, supplier, invoice, payment…')"
			/>
			<Checkbox v-model="mine" :label="__('Only my actions')" />
			<Button type="submit" variant="subtle">{{ __("Search") }}</Button>
		</form>

		<AsyncState
			:loading="loading && !rows.length"
			:error="error"
			:has-data="loaded"
			:empty="loaded && !rows.length"
			:empty-title="__('No action yet')"
			:empty-text="
				__('Payments recorded, links sent, retries, files approved, snoozes and notes show up here.')
			"
			@retry="load(true)"
		>
			<Panel flush>
				<div class="ph-scroll">
					<table class="ph-table">
						<caption class="sr-only">
							{{
								__("Actions taken from the payments hub, newest first")
							}}
						</caption>
						<thead>
							<tr>
								<th scope="col">{{ __("When") }}</th>
								<th scope="col">{{ __("Who") }}</th>
								<th scope="col">{{ __("What") }}</th>
								<th scope="col">{{ __("On") }}</th>
								<th scope="col">{{ __("Result") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr v-for="row in rows" :key="row.name">
								<td class="whitespace-nowrap text-sm text-ink-gray-7">
									{{ formatDateTime(row.on) }}
								</td>
								<td class="text-sm text-ink-gray-8">{{ row.user_name || row.user }}</td>
								<td>
									<p class="text-sm font-medium text-ink-gray-9">
										{{ actionLabel(row.action) }}
									</p>
									<p v-if="row.details" class="text-xs text-ink-gray-6">
										{{ row.details }}
									</p>
								</td>
								<td>
									<button
										type="button"
										class="ph-focus rounded-4 text-left text-sm text-ink-gray-9 underline-offset-2 hover:underline"
										@click="openForm(row.reference_doctype, row.reference_name)"
									>
										{{ __(row.reference_doctype) }} {{ row.reference_name }}
									</button>
									<p v-if="row.party_name || row.party" class="text-xs text-ink-gray-5">
										{{ row.party_name || row.party }}
									</p>
								</td>
								<td>
									<button
										v-if="
											row.document_type &&
											row.document_name &&
											row.document_type !== 'Comment'
										"
										type="button"
										class="ph-focus rounded-4 text-sm text-ink-gray-8 underline-offset-2 hover:underline"
										@click="openForm(row.document_type, row.document_name)"
									>
										{{ __(row.document_type) }} {{ row.document_name }}
									</button>
									<span v-else class="text-ink-gray-5">—</span>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</Panel>
			<div v-if="more" class="mt-3 flex justify-center">
				<Button :loading="loading" @click="load(false)">{{ __("Show older actions") }}</Button>
			</div>
		</AsyncState>
	</div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { Button, Checkbox, TextInput } from "frappe-ui";
import PageHead from "../components/PageHead.vue";
import AsyncState from "../components/AsyncState.vue";
import Panel from "../components/Panel.vue";
import { api } from "../api";
import { __ } from "../translation";
import { formatDateTime } from "../lib/format";
import { errorMessage, openForm } from "../lib/desk";
import { useHub } from "../lib/hub";
import { hubActionLabel as actionLabel } from "../lib/labels";
import type { HistoryRow } from "../types";

const PAGE_SIZE = 50;

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const query = ref("");
const mine = ref(false);
const rows = ref<HistoryRow[]>([]);
const loading = ref(false);
const loaded = ref(false);
const error = ref<string | null>(null);
const next = ref<number | null>(null);
const more = ref(false);
let ticket = 0;

async function load(reset: boolean) {
	const mineTicket = ++ticket;
	loading.value = true;
	error.value = null;
	try {
		const page = await api.getHistory(hub.company.value, {
			start: reset ? 0 : next.value ?? 0,
			limit: PAGE_SIZE,
			user: mine.value ? hub.context.value?.user : undefined,
			search: query.value.trim() || undefined,
		});
		if (mineTicket !== ticket) return;
		rows.value = reset ? page.rows : [...rows.value, ...page.rows];
		next.value = page.next;
		more.value = page.next !== null;
		loaded.value = true;
	} catch (e) {
		if (mineTicket === ticket) error.value = errorMessage(e);
	} finally {
		if (mineTicket === ticket) loading.value = false;
	}
}

function search() {
	load(true);
}

onMounted(() => load(true));

defineExpose({ focusHeading: () => head.value?.focus(), closeOverlays: () => {} });
</script>
