<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Badge, LoadingIndicator, Select } from "frappe-ui";
import ProviderView from "./components/ProviderView.vue";
import { STATES, call } from "./utils.js";

// One page for every accounting tool a company sends its books to. Each tab is a provider
// from the `accounting_integration_providers` hook: the page never names one.

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;

const PAGE = "accounting-integrations";

const companies = ref([]);
const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);
const overview = ref(null);
const error = ref(null);
const active = ref(props.route[0] || null);
// a company switch faster than a load shows only the last load
let last_load = 0;

const providers = computed(() => overview.value?.providers || []);
const provider = computed(() => providers.value.find((p) => p.name === active.value));

const tabs = computed(() =>
	providers.value.map((p) => ({
		value: p.name,
		label: p.label,
		disabled: p.coming_soon,
	}))
);

function tab_badge(name) {
	const p = providers.value.find((item) => item.name === name);
	if (!p) return null;
	if (p.coming_soon) return { label: __("Soon"), theme: "gray" };
	return STATES[p.status.state];
}

async function load() {
	if (!company.value) return;
	const this_load = ++last_load;
	error.value = null;
	let data;
	try {
		data = await call("get_overview", { company: company.value });
	} catch (e) {
		if (this_load === last_load) {
			overview.value = null;
			error.value = __("You do not have access to the accounting integrations of {0}.", [
				company.value,
			]);
		}
		return;
	}
	if (this_load !== last_load) return;
	overview.value = data;
	const open = data.providers.filter((p) => !p.coming_soon);
	if (!open.some((p) => p.name === active.value)) active.value = open[0]?.name || null;
}

// The provider is in the path and the company in the query, so a reload or a shared
// link opens the same view.
function keep_in_url() {
	const url = new URL(window.location.href);
	const parts = url.pathname.split("/");
	const at = parts.indexOf(PAGE);
	if (at === -1) return;
	url.pathname = [...parts.slice(0, at + 1), active.value].filter(Boolean).join("/");
	if (company.value) url.searchParams.set("company", company.value);
	if (url.href !== window.location.href) history.replaceState(history.state, "", url);
}

watch(company, () => {
	overview.value = null;
	load();
});
watch([company, active], keep_in_url);

// A queued run logs its result when it ends: the cards and the activity follow.
function on_run(data) {
	if (data?.company === company.value) load();
}

onMounted(async () => {
	emit("title", __("Accounting Integrations"));
	companies.value = await frappe.xcall("frappe.client.get_list", {
		doctype: "Company",
		fields: ["name"],
		order_by: "name asc",
		limit_page_length: 0,
	});
	if (!company.value) company.value = companies.value[0]?.name || null;
	load();
	frappe.realtime.on("accounting_integration_run", on_run);
});
onUnmounted(() => frappe.realtime.off("accounting_integration_run", on_run));

const company_options = computed(() => companies.value.map((c) => ({ label: c.name, value: c.name })));
</script>

<template>
	<div class="ai-app flex flex-col gap-4 text-base text-ink-gray-8">
		<div class="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-outline-gray-2 pb-2">
			<!-- one segment per provider, as Payments Hub switches lanes -->
			<ul
				v-if="tabs.length"
				class="flex rounded-5 bg-surface-gray-2 p-0.5"
				:aria-label="__('Accounting tools')"
			>
				<li v-for="tab in tabs" :key="tab.value">
					<button
						type="button"
						class="flex items-center gap-1.5 rounded-4 px-3 py-1 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
						:class="
							active === tab.value
								? 'bg-surface-base text-ink-gray-9 shadow-sm'
								: tab.disabled
								? 'cursor-default text-ink-gray-4'
								: 'text-ink-gray-6 hover:text-ink-gray-8'
						"
						:disabled="tab.disabled"
						:aria-current="active === tab.value ? 'true' : undefined"
						@click="active = tab.value"
					>
						{{ tab.label }}
						<Badge
							v-if="tab_badge(tab.value)"
							:label="tab_badge(tab.value).label"
							:theme="tab_badge(tab.value).theme"
							size="sm"
						/>
					</button>
				</li>
			</ul>
			<span class="flex-1" />
			<Select
				v-if="company_options.length > 1"
				v-model="company"
				class="w-56"
				:options="company_options"
				:aria-label="__('Company')"
			/>
		</div>

		<p v-if="error" role="alert" class="text-base text-ink-red-7">{{ error }}</p>
		<div v-else-if="!overview" class="flex justify-center py-16">
			<LoadingIndicator class="size-6 text-ink-gray-5" />
		</div>
		<ProviderView
			v-else-if="provider"
			:key="`${company}-${provider.name}`"
			:company="company"
			:provider="provider"
			@reload="load"
		/>
	</div>
</template>
