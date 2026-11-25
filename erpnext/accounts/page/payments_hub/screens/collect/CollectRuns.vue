<template>
	<CollectRunDetail v-if="hub.route.value.id" ref="detail" :name="hub.route.value.id" />
	<div v-else class="flex flex-col gap-4">
		<PageHead
			ref="head"
			:title="__('Direct debit runs')"
			:subtitle="
				__(
					'A direct debit run is a SEPA direct debit file (pain.008) under your customers\' mandates.'
				)
			"
		>
			<template #actions>
				<Button variant="solid" @click="hub.go({ screen: 'inbox' })">{{
					__("Pick invoices to collect")
				}}</Button>
			</template>
		</PageHead>
		<AsyncState
			:loading="loading"
			:error="error"
			:has-data="Boolean(data)"
			:empty="Boolean(data) && !data?.length"
			:empty-title="__('No direct debit run')"
			:empty-text="
				__(
					'In To collect, select invoices whose customer has an active mandate and create a direct debit run.'
				)
			"
			@retry="reload"
		>
			<template #emptyActions>
				<Button variant="solid" @click="hub.go({ screen: 'inbox' })">{{
					__("Go to To collect")
				}}</Button>
			</template>
			<Panel flush>
				<RunsTable
					:runs="data || []"
					:currency="hub.currency.value"
					:caption="__('Direct debit runs')"
					:date-label="__('Collection date')"
					@open="(name) => hub.go({ screen: 'runs', id: name })"
				/>
			</Panel>
		</AsyncState>
	</div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { Button } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import Panel from "../../components/Panel.vue";
import RunsTable from "../../components/RunsTable.vue";
import CollectRunDetail from "./CollectRunDetail.vue";
import { api } from "../../api";
import { __ } from "../../translation";
import { useHub, useLoader } from "../../lib/hub";

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const detail = ref<InstanceType<typeof CollectRunDetail> | null>(null);
const { data, loading, error, reload } = useLoader(async () =>
	hub.route.value.id ? [] : api.listRuns(hub.company.value, "collect", 50)
);

defineExpose({
	focusHeading: () => (detail.value ? detail.value.focusHeading() : head.value?.focus()),
	closeOverlays: () => detail.value?.closeOverlays(),
});
</script>
