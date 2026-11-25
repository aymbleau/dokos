<template>
	<div class="flex flex-col gap-4">
		<PageHead
			ref="head"
			:title="__('Tracking')"
			:subtitle="__('Direct debits from release to the bank statement, and returned debits')"
		/>

		<Panel :title="__('Returned debits')">
			<template #badge>
				<Badge
					v-if="exceptions.data.value?.length"
					theme="red"
					variant="subtle"
					:label="String(exceptions.data.value.length)"
				/>
			</template>
			<AsyncState
				:loading="exceptions.loading.value"
				:error="exceptions.error.value"
				:has-data="Boolean(exceptions.data.value)"
				:empty="Boolean(exceptions.data.value) && !exceptions.data.value?.length"
				:empty-title="__('No returned debit')"
				@retry="exceptions.reload"
			>
				<ExceptionList
					:items="exceptions.data.value || []"
					:currency="hub.currency.value"
					lane="collect"
				>
					<template #actions="{ item }">
						<Button size="sm" variant="outline" @click="hub.go({ screen: 'runs', id: item.run })">
							{{ __("Open {0}", [item.run]) }}
						</Button>
						<Button size="sm" variant="ghost" @click="hub.go({ screen: 'inbox' })">{{
							__("Back to To collect")
						}}</Button>
					</template>
				</ExceptionList>
			</AsyncState>
		</Panel>

		<Panel :title="__('Direct debit runs')" flush>
			<AsyncState
				:loading="runs.loading.value"
				:error="runs.error.value"
				:has-data="Boolean(runs.data.value)"
				:empty="Boolean(runs.data.value) && !runs.data.value?.length"
				:empty-title="__('No direct debit run yet')"
				@retry="runs.reload"
			>
				<RunsTable
					:runs="runs.data.value || []"
					:currency="hub.currency.value"
					:caption="__('Direct debit runs')"
					:date-label="__('Collection date')"
					@open="(name) => hub.go({ screen: 'runs', id: name })"
				/>
			</AsyncState>
		</Panel>
	</div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { Badge, Button } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import Panel from "../../components/Panel.vue";
import RunsTable from "../../components/RunsTable.vue";
import ExceptionList from "../../components/ExceptionList.vue";
import { api } from "../../api";
import { __ } from "../../translation";
import { useHub, useLoader } from "../../lib/hub";

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const exceptions = useLoader(() => api.getExceptions(hub.company.value, "collect"));
const runs = useLoader(() => api.listRuns(hub.company.value, "collect", 50));

defineExpose({ focusHeading: () => head.value?.focus(), closeOverlays: () => {} });
</script>
