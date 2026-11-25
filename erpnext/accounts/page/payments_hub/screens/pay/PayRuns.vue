<template>
	<PayRunDetail v-if="hub.route.value.id" ref="detail" :name="hub.route.value.id" />
	<div v-else class="flex flex-col gap-4">
		<PageHead
			ref="head"
			:title="__('Payment runs')"
			:subtitle="
				__(
					'A payment run is a Payment Order: one company account, one execution date, one SEPA file.'
				)
			"
		>
			<template #actions>
				<Button variant="solid" @click="hub.go({ screen: 'inbox' })">{{
					__("Pick invoices to pay")
				}}</Button>
			</template>
		</PageHead>
		<AsyncState
			:loading="loading"
			:error="error"
			:has-data="Boolean(data)"
			:empty="Boolean(data) && !open.length"
			:empty-title="__('No open payment run')"
			:empty-text="
				__(
					'Pick invoices in To pay and choose Add to payment run. Dokos creates the run and checks it before anything leaves.'
				)
			"
			@retry="reload"
		>
			<template #emptyActions>
				<Button variant="solid" @click="hub.go({ screen: 'inbox' })">{{ __("Go to To pay") }}</Button>
			</template>
			<Panel :title="__('Open runs')" :hint="__('Executed and cancelled runs are in Tracking')" flush>
				<RunsTable
					:runs="open"
					:currency="hub.currency.value"
					:caption="__('Open payment runs')"
					:date-label="__('Execution date')"
					@open="(name) => hub.go({ screen: 'runs', id: name })"
				/>
			</Panel>
		</AsyncState>
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { Button } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import Panel from "../../components/Panel.vue";
import RunsTable from "../../components/RunsTable.vue";
import PayRunDetail from "./PayRunDetail.vue";
import { api } from "../../api";
import { __ } from "../../translation";
import { useHub, useLoader } from "../../lib/hub";

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const detail = ref<InstanceType<typeof PayRunDetail> | null>(null);

const { data, loading, error, reload } = useLoader(async () =>
	hub.route.value.id ? [] : api.listRuns(hub.company.value, "pay", 50)
);
const CLOSED = ["Executed", "Cancelled"];
const open = computed(() => (data.value || []).filter((run) => !CLOSED.includes(run.status)));

defineExpose({
	focusHeading: () => (detail.value ? detail.value.focusHeading() : head.value?.focus()),
	closeOverlays: () => detail.value?.closeOverlays(),
});
</script>
