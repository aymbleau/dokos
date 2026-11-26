<script setup>
import { computed, ref } from "vue";
import { Badge, Button, Dropdown } from "frappe-ui";
import ActivityList from "./ActivityList.vue";
import ExchangeCard from "./ExchangeCard.vue";
import FiscalYearDialog from "./FiscalYearDialog.vue";
import ImportReviewPanel from "./ImportReviewPanel.vue";
import Panel from "./Panel.vue";
import PeriodDialog from "./PeriodDialog.vue";
import SettingsDialog from "./SettingsDialog.vue";
import SetupList from "./SetupList.vue";
import { STATES, call, open_route, when } from "../utils.js";

// One provider's tab: what it is connected to, what needs a person, its exchanges,
// what ran lately and how the folder is set up.

const props = defineProps({
	company: { type: String, required: true },
	provider: { type: Object, required: true },
});
const emit = defineEmits(["reload"]);

const frappe = window.frappe;
const __ = window.__;

const state = computed(() => STATES[props.provider.status.state]);
const configured = computed(() => props.provider.status.state !== "not_configured");
const can_write = computed(() => props.provider.can_write);

const summary = computed(() => {
	const status = props.provider.status;
	const parts = [];
	if (status.society_id) parts.push(__("Society {0}", [status.society_id]));
	if (status.access_type) parts.push(status.access_type);
	if (status.health) parts.push(__("checked {0}", [when(status.health.at)]));
	return parts.join(" · ");
});

const settings_open = ref(false);
const period = ref({ open: false, action: null, card: null });
const fiscal_year = ref({ open: false, action: null });
const running = ref(null);
// side panels an action can open, by the name the provider gives
const panels = ref({ import_review: false });

/** Every button of the tab goes through here. */
function trigger(action, card = null) {
	if (action.route) return open_route(action.route);
	if (action.panel) return (panels.value[action.panel] = true);
	if (action.args === "period") {
		period.value = { open: true, action, card };
	} else if (action.args === "fiscal_year") {
		fiscal_year.value = { open: true, action };
	} else {
		run(action.id);
	}
}

/** Runs one of the provider's actions and says how it went. */
async function run(id, args = {}) {
	running.value = id;
	try {
		const result = await call("run_action", {
			company: props.company,
			provider: props.provider.name,
			action: id,
			args,
		});
		if (result.message) {
			frappe.show_alert({ message: result.message, indicator: result.indicator }, 7);
		}
		emit("reload");
		return result;
	} finally {
		running.value = null;
	}
}

const more_options = computed(() => [
	...props.provider.more_actions
		.filter((action) => action.route || can_write.value)
		.map((action) => ({ label: action.label, onClick: () => trigger(action) })),
	{
		label: __("Open the full form"),
		icon: "lucide-external-link",
		onClick: open_form,
	},
]);

function open_form() {
	const { doctype, name } = props.provider.connection;
	frappe.set_route("Form", doctype, name);
}

// the settings dialog sets the connection up when the company has none
function set_up() {
	settings_open.value = true;
}

// the actions a reader cannot run are hidden, and those that only open a page stay
const allowed = (action) => action && (action.route || can_write.value);
</script>

<template>
	<div class="flex flex-col gap-4">
		<!-- the title row, as Payments Hub heads its screens -->
		<div class="flex flex-wrap items-start gap-3">
			<div class="min-w-0 flex-1">
				<h1 class="flex flex-wrap items-center gap-2 text-xl font-semibold text-ink-gray-9">
					{{ provider.label }}
					<Badge :label="state.label" :theme="state.theme" />
				</h1>
				<p class="mt-0.5 text-sm text-ink-gray-5">
					{{ company }}<template v-if="summary"> · {{ summary }}</template>
				</p>
			</div>
			<div v-if="configured" class="flex flex-wrap items-center gap-2">
				<Button
					v-if="can_write"
					:label="__('Test connection')"
					:loading="running === 'test_connection'"
					@click="run('test_connection')"
				>
					<template #prefix><span class="lucide-activity size-4" aria-hidden="true" /></template>
				</Button>
				<Button
					:label="can_write ? __('Settings') : __('View settings')"
					variant="solid"
					@click="settings_open = true"
				>
					<template #prefix><span class="lucide-settings size-4" aria-hidden="true" /></template>
				</Button>
				<Dropdown :options="more_options" align="end">
					<Button icon="lucide-ellipsis" variant="ghost" :label="__('More actions')" />
				</Dropdown>
			</div>
		</div>

		<Panel v-if="!configured" :title="__('{0} is not set up for {1}', [provider.label, company])">
			<p class="text-sm text-ink-gray-6">
				{{ __("Add the connection with the credentials your accountant gave you.") }}
			</p>
			<Button
				v-if="provider.can_create"
				class="mt-3"
				:label="__('Set up {0}', [provider.label])"
				variant="solid"
				@click="set_up"
			/>
		</Panel>

		<template v-else>
			<Panel v-if="provider.attention.length" :title="__('Needs attention')">
				<ul class="flex flex-col gap-3">
					<li v-for="item in provider.attention" :key="item.id" class="flex items-start gap-2.5">
						<span
							aria-hidden="true"
							class="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-surface-amber-2 text-ink-amber-7"
						>
							<span class="lucide-triangle-alert size-3" />
						</span>
						<div class="min-w-0 flex-1 text-sm">
							<p class="font-semibold text-ink-gray-9">{{ item.message }}</p>
							<div v-if="allowed(item.action)" class="mt-1.5 flex flex-wrap gap-2">
								<Button
									:label="item.action.label"
									:loading="running === item.action.id"
									@click="trigger(item.action)"
								/>
							</div>
						</div>
					</li>
				</ul>
			</Panel>

			<section :aria-label="__('Exchanges')">
				<div class="grid grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-3">
					<ExchangeCard
						v-for="card in provider.exchanges"
						:key="card.id"
						:card="card"
						:allowed="allowed"
						:running="running"
						@trigger="(action) => trigger(action, card)"
					/>
				</div>
			</section>

			<div class="flex flex-wrap items-start gap-4">
				<ActivityList class="min-w-0 flex-[999_1_560px]" :company="company" :provider="provider" />
				<SetupList
					class="min-w-0 flex-[1_1_300px]"
					:rows="provider.setup"
					:allowed="allowed"
					:running="running"
					@trigger="trigger"
				/>
			</div>
		</template>

		<SettingsDialog
			v-model:open="settings_open"
			:company="company"
			:provider="provider"
			@saved="emit('reload')"
			@open-form="open_form"
		/>
		<PeriodDialog
			v-model:open="period.open"
			:action="period.action"
			:card="period.card"
			:company="company"
			:provider="provider.name"
			:run="run"
		/>
		<ImportReviewPanel
			v-model:open="panels.import_review"
			:company="company"
			:provider="provider"
			:run="run"
		/>
		<FiscalYearDialog
			v-model:open="fiscal_year.open"
			:action="fiscal_year.action"
			:company="company"
			:run="run"
		/>
	</div>
</template>
