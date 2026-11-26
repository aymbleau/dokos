<template>
	<div class="flex flex-col gap-4">
		<PageHead ref="head" :title="__('Collect from customers')">
			<template #subtitle>
				{{ hub.company.value }} · {{ __("as of {0}", [formatDate(todayISO(), true)]) }}
			</template>
			<template #actions>
				<Button variant="solid" @click="hub.go({ screen: 'inbox' })">{{
					__("Review invoices to collect")
				}}</Button>
			</template>
		</PageHead>

		<AsyncState :loading="loading" :error="error" :has-data="Boolean(data)" @retry="reload">
			<template v-if="data">
				<div class="grid grid-cols-2 gap-2 lg:grid-cols-5">
					<KpiTile
						:label="__('Failed payments')"
						tone="red"
						:value="money(data.kpis.failed.amount)"
						:foot="__('{0} card payments or debits to follow up', [data.kpis.failed.count])"
						@select="hub.go({ screen: 'inbox', id: 'failed' })"
					/>
					<KpiTile
						:label="__('Overdue')"
						tone="amber"
						:value="money(data.kpis.overdue.amount)"
						:foot="__('{0} invoices', [data.kpis.overdue.count])"
						@select="hub.go({ screen: 'inbox' })"
					/>
					<KpiTile
						:label="__('Collectable by direct debit')"
						tone="green"
						:value="money(data.kpis.collectable_dd.amount)"
						:foot="__('{0} invoices with an active mandate', [data.kpis.collectable_dd.count])"
						@select="hub.go({ screen: 'inbox' })"
					/>
					<KpiTile
						:label="__('Payment links out')"
						tone="blue"
						:value="String(data.kpis.links_out.count)"
						:foot="__('online card or transfer payment')"
						@select="hub.go({ screen: 'inbox' })"
					/>
					<KpiTile
						:label="__('DSO (90 days)')"
						tone="gray"
						:value="
							data.kpis.dso.days === null
								? '—'
								: __('{0} d', [formatNumber(data.kpis.dso.days)])
						"
						:foot="
							data.kpis.dso.target
								? __('target {0} d', [formatNumber(data.kpis.dso.target)])
								: __('days sales outstanding')
						"
						@select="hub.go({ screen: 'track' })"
					/>
				</div>
				<Panel :title="__('Next steps')">
					<ul class="flex flex-col gap-3 text-sm">
						<li v-if="data.kpis.failed.count" class="flex flex-wrap items-center gap-3">
							<span class="flex-1">
								{{
									__(
										"{0} customer payments failed or came back ({1}): retry, re-present or send a new link.",
										[data.kpis.failed.count, money(data.kpis.failed.amount)]
									)
								}}
							</span>
							<Button
								size="sm"
								variant="solid"
								@click="hub.go({ screen: 'inbox', id: 'failed' })"
								>{{ __("See failed payments") }}</Button
							>
						</li>
						<li v-if="data.kpis.at_risk.count" class="flex flex-wrap items-center gap-3">
							<span class="flex-1">
								{{
									__(
										"{0} overdue invoices are at high risk ({1}): remind the customer or send a new link before a payment fails.",
										[data.kpis.at_risk.count, money(data.kpis.at_risk.amount)]
									)
								}}
							</span>
							<Button size="sm" @click="hub.go({ screen: 'inbox', id: 'risk' })">{{
								__("See invoices at risk")
							}}</Button>
						</li>
						<li v-if="data.kpis.collectable_dd.count" class="flex flex-wrap items-center gap-3">
							<span class="flex-1">
								{{
									__("{0} invoices ({1}) can be collected by SEPA direct debit.", [
										data.kpis.collectable_dd.count,
										money(data.kpis.collectable_dd.amount),
									])
								}}
							</span>
							<Button size="sm" variant="outline" @click="hub.go({ screen: 'inbox' })">{{
								__("Prepare a direct debit run")
							}}</Button>
						</li>
						<li v-if="data.kpis.overdue.count" class="flex flex-wrap items-center gap-3">
							<span class="flex-1">
								{{
									__("{0} invoices ({1}) are overdue: send a payment link or a reminder.", [
										data.kpis.overdue.count,
										money(data.kpis.overdue.amount),
									])
								}}
							</span>
							<Button
								size="sm"
								variant="outline"
								@click="hub.go({ screen: 'inbox', id: 'open' })"
								>{{ __("Follow up") }}</Button
							>
						</li>
						<li
							v-if="
								!data.kpis.failed.count &&
								!data.kpis.at_risk.count &&
								!data.kpis.collectable_dd.count &&
								!data.kpis.overdue.count
							"
							class="flex items-center gap-2 text-ink-green-7"
						>
							<LucideCircleCheck class="h-4 w-4" aria-hidden="true" />
							{{ __("Nothing to follow up today.") }}
						</li>
					</ul>
				</Panel>
			</template>
		</AsyncState>
	</div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { Button } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import KpiTile from "../../components/KpiTile.vue";
import Panel from "../../components/Panel.vue";
import { api } from "../../api";
import { __ } from "../../translation";
import { formatDate, formatMoney, formatNumber, todayISO } from "../../lib/format";
import { useHub, useLoader } from "../../lib/hub";

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);
const { data, loading, error, reload } = useLoader(() => api.getCollectOverview(hub.company.value));
const money = (value: number) => formatMoney(value, hub.currency.value);

defineExpose({ focusHeading: () => head.value?.focus(), closeOverlays: () => {} });
</script>
