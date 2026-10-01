<template>
	<div class="flex flex-col gap-4">
		<PageHead ref="head" :title="__('Pay suppliers')">
			<template #subtitle>
				{{ hub.company.value }} · {{ __("as of {0}", [formatDate(todayISO(), true)]) }}
			</template>
			<template #actions>
				<Select
					v-if="bankOptions.length > 1"
					v-model="bankAccount"
					:options="bankOptions"
					:aria-label="__('Bank account')"
					class="w-64"
				/>
				<Button variant="solid" @click="hub.go({ screen: 'inbox' })">{{
					__("Review invoices to pay")
				}}</Button>
			</template>
		</PageHead>

		<AsyncState :loading="loading" :error="error" :has-data="Boolean(data)" @retry="reload">
			<template v-if="data">
				<div class="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-5">
					<KpiTile
						:label="__('Overdue')"
						tone="red"
						:value="money(data.kpis.overdue.amount)"
						:foot="__('{0} invoices', [data.kpis.overdue.count])"
						@select="hub.go({ screen: 'inbox' })"
					/>
					<KpiTile
						:label="__('Due in 7 days')"
						tone="amber"
						:value="money(data.kpis.due_7.amount)"
						:foot="__('{0} invoices', [data.kpis.due_7.count])"
						@select="hub.go({ screen: 'inbox' })"
					/>
					<KpiTile
						:label="__('Blocked')"
						tone="gray"
						:value="String(data.kpis.blocked.count)"
						:foot="__('missing bank details or on hold')"
						@select="hub.go({ screen: 'inbox' })"
					/>
					<KpiTile
						:label="__('Scheduled')"
						tone="blue"
						:value="money(data.kpis.scheduled.amount)"
						:foot="__('{0} payments in open runs', [data.kpis.scheduled.count])"
						@select="hub.go({ screen: 'runs' })"
					/>
					<KpiTile
						:label="__('Awaiting bank debit')"
						tone="violet"
						:value="money(data.kpis.awaiting_debit.amount)"
						:foot="__('released, not yet on a statement')"
						@select="hub.go({ screen: 'track' })"
					/>
				</div>

				<div class="grid gap-4 lg:grid-cols-2">
					<Panel :title="__('Projected balance')" :hint="balanceHint">
						<BalanceChart
							:points="data.projection"
							:currency="hub.currency.value"
							:caption="
								__('Bank balance, minus open payment runs and supplier invoices by due date.')
							"
						/>
					</Panel>
					<Panel :title="__('Needs attention')">
						<p
							v-if="!data.attention.length"
							class="flex items-center gap-2 text-sm text-ink-green-7"
						>
							<LucideCircleCheck class="h-4 w-4" aria-hidden="true" />
							{{ __("Nothing blocks the next payments.") }}
						</p>
						<ul v-else class="flex flex-col gap-3">
							<li
								v-for="(item, index) in data.attention"
								:key="index"
								class="flex items-start gap-2.5"
							>
								<span
									class="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-bold"
									:class="ATTENTION[item.kind].class"
									aria-hidden="true"
								>
									<component :is="ATTENTION[item.kind].icon" class="h-3 w-3" />
								</span>
								<div class="min-w-0 flex-1 text-sm">
									<p>
										<span class="sr-only">{{ ATTENTION[item.kind].label }}: </span>
										<span class="font-semibold text-ink-gray-9">{{
											item.supplier_name || item.supplier
										}}</span>
										<template v-if="item.amount">
											· <span class="ph-num">{{ money(item.amount) }}</span></template
										>
									</p>
									<p class="text-ink-gray-6">{{ stripHtml(item.message) }}</p>
									<div class="mt-1 flex flex-wrap gap-2">
										<Button
											v-if="item.kind === 'missing_iban'"
											size="sm"
											variant="outline"
											@click="fixBankDetails(item)"
										>
											{{ __("Add bank details") }}
										</Button>
										<Button
											v-if="item.kind === 'discount'"
											size="sm"
											variant="outline"
											@click="hub.go({ screen: 'inbox' })"
										>
											{{ __("Pay early") }}
										</Button>
										<Button
											v-if="item.invoice"
											size="sm"
											variant="ghost"
											@click="openForm('Purchase Invoice', item.invoice)"
										>
											{{ __("Open {0}", [item.invoice]) }}
										</Button>
									</div>
								</div>
							</li>
						</ul>
					</Panel>
				</div>
			</template>
		</AsyncState>
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { Button, Select } from "frappe-ui";
import PageHead from "../../components/PageHead.vue";
import AsyncState from "../../components/AsyncState.vue";
import KpiTile from "../../components/KpiTile.vue";
import Panel from "../../components/Panel.vue";
import BalanceChart from "../../components/BalanceChart.vue";
import LucideCircleAlert from "~icons/lucide/circle-alert";
import LucideCircleHelp from "~icons/lucide/circle-help";
import LucidePause from "~icons/lucide/pause";
import LucidePercent from "~icons/lucide/percent";
import { api } from "../../api";
import { __ } from "../../translation";
import { formatDate, formatMoney, todayISO } from "../../lib/format";
import { openBankDetails, openForm, stripHtml } from "../../lib/desk";
import { useHub, useLoader } from "../../lib/hub";
import type { AttentionItem, AttentionKind } from "../../types";

const hub = useHub();
const head = ref<InstanceType<typeof PageHead> | null>(null);

const bankAccount = computed({
	get: () => hub.bankAccount.value || "",
	set: (value: string) => (hub.bankAccount.value = value || null),
});
const bankOptions = computed(() =>
	(hub.context.value?.bank_accounts || []).map((account) => ({
		label: hub.bankAccountLabel(account.name),
		value: account.name,
	}))
);

const { data, loading, error, reload } = useLoader(
	() => api.getPayOverview(hub.company.value, hub.bankAccount.value),
	[() => hub.bankAccount.value]
);

const money = (value: number) => formatMoney(value, hub.currency.value);

const balanceHint = computed(() => {
	const account = hub.findBankAccount(hub.bankAccount.value);
	if (!account || account.balance === null || account.balance === undefined) return undefined;
	return __("{0} on {1}", [money(account.balance), formatDate(account.balance_date)]);
});

const ATTENTION: Record<AttentionKind, { label: string; class: string; icon: unknown }> = {
	missing_iban: { label: __("Error"), class: "bg-surface-red-2 text-ink-red-7", icon: LucideCircleAlert },
	missing_bic: {
		label: __("Warning"),
		class: "bg-surface-amber-2 text-ink-amber-7",
		icon: LucideCircleHelp,
	},
	on_hold: { label: __("On hold"), class: "bg-surface-amber-2 text-ink-amber-7", icon: LucidePause },
	discount: { label: __("Discount"), class: "bg-surface-green-2 text-ink-green-7", icon: LucidePercent },
};

function fixBankDetails(item: AttentionItem) {
	openBankDetails(item.supplier, item.bank_account);
}

defineExpose({ focusHeading: () => head.value?.focus(), closeOverlays: () => {} });
</script>
