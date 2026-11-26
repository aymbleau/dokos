<script setup>
import { computed, ref } from "vue";
import { Badge, Button, Dropdown } from "frappe-ui";
import ActivityList from "./ActivityList.vue";
import ExchangeCard from "./ExchangeCard.vue";
import FiscalYearDialog from "./FiscalYearDialog.vue";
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

/** Every button of the tab goes through here. */
function trigger(action, card = null) {
	if (action.route) return open_route(action.route);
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

function set_up() {
	frappe.new_doc(props.provider.connection.doctype, { company: props.company });
}

// the actions a reader cannot run are hidden, and those that only open a page stay
const allowed = (action) => action && (action.route || can_write.value);
</script>

<template>
	<div class="flex flex-col gap-5">
		<section :aria-label="__('Connection')" class="flex flex-wrap items-center justify-between gap-4">
			<div class="flex min-w-0 items-center gap-3.5">
				<div
					aria-hidden="true"
					class="grid size-11 shrink-0 place-items-center rounded-xl bg-surface-gray-2 text-lg font-semibold text-ink-gray-7"
				>
					{{ provider.label.slice(0, 2).toUpperCase() }}
				</div>
				<div class="flex min-w-0 flex-col gap-1">
					<div class="flex items-center gap-2">
						<h1 class="text-2xl font-semibold text-ink-gray-9">{{ provider.label }}</h1>
						<Badge :label="state.label" :theme="state.theme" />
					</div>
					<p v-if="summary" class="truncate text-base text-ink-gray-6">{{ summary }}</p>
				</div>
			</div>
			<div v-if="configured" class="flex flex-wrap gap-2">
				<Button
					v-if="can_write"
					:label="__('Test connection')"
					icon-left="lucide-activity"
					:loading="running === 'test_connection'"
					@click="run('test_connection')"
				/>
				<Button
					:label="can_write ? __('Settings') : __('View settings')"
					icon-left="lucide-settings"
					variant="solid"
					@click="settings_open = true"
				/>
				<Dropdown :options="more_options" align="end">
					<Button icon="lucide-ellipsis" variant="ghost" :label="__('More actions')" />
				</Dropdown>
			</div>
		</section>

		<section
			v-if="!configured"
			class="flex flex-col items-start gap-3 rounded-xl border border-outline-gray-1 p-6"
		>
			<h2 class="text-lg font-semibold text-ink-gray-9">
				{{ __("{0} is not set up for {1}", [provider.label, company]) }}
			</h2>
			<p class="text-base text-ink-gray-6">
				{{ __("Add the connection with the credentials your accountant gave you.") }}
			</p>
			<Button
				v-if="provider.can_create"
				:label="__('Set up {0}', [provider.label])"
				variant="solid"
				@click="set_up"
			/>
		</section>

		<template v-else>
			<section
				v-if="provider.attention.length"
				:aria-label="__('Needs attention')"
				class="divide-y divide-outline-amber-1 rounded-xl border border-outline-amber-1 bg-surface-amber-1"
			>
				<div
					v-for="item in provider.attention"
					:key="item.id"
					class="flex flex-wrap items-center gap-3 px-4 py-2.5"
				>
					<span
						class="lucide-triangle-alert size-4 shrink-0 text-ink-amber-6"
						role="img"
						:aria-label="__('Warning')"
					/>
					<p class="min-w-[240px] flex-1 text-base font-medium text-ink-gray-9">
						{{ item.message }}
					</p>
					<Button
						v-if="allowed(item.action)"
						:label="item.action.label"
						variant="outline"
						:loading="running === item.action.id"
						@click="trigger(item.action)"
					/>
				</div>
			</section>

			<section aria-labelledby="exchanges-title" class="flex flex-col gap-2.5">
				<h2 id="exchanges-title" class="text-lg font-semibold text-ink-gray-9">
					{{ __("Exchanges") }}
				</h2>
				<div class="grid grid-cols-[repeat(auto-fit,minmax(260px,1fr))] gap-3">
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

			<div class="flex flex-wrap items-start gap-5">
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
			v-if="configured"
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
		<FiscalYearDialog
			v-model:open="fiscal_year.open"
			:action="fiscal_year.action"
			:company="company"
			:run="run"
		/>
	</div>
</template>
