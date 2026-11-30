<template>
	<div class="ph-app flex flex-col gap-4 text-base text-ink-gray-8">
		<div class="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-outline-gray-2 pb-2">
			<nav
				:aria-label="__('Payments hub')"
				class="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-2"
			>
				<ul class="flex flex-wrap rounded-5 bg-surface-gray-2 p-0.5" :aria-label="__('Tabs')">
					<li v-for="lane in lanes" :key="lane.value">
						<button
							type="button"
							class="ph-focus rounded-4 px-3 py-1 text-sm font-medium transition-colors"
							:class="
								route.lane === lane.value
									? 'bg-surface-base text-ink-gray-9 shadow-sm'
									: 'text-ink-gray-6 hover:text-ink-gray-8'
							"
							:aria-current="route.lane === lane.value ? 'true' : undefined"
							@click="go({ lane: lane.value, screen: 'overview' })"
						>
							{{ lane.label }}
							<span
								v-if="lane.value === 'action' && actionCount"
								class="ms-1 rounded-full bg-surface-red-2 px-1.5 text-xs font-semibold text-ink-red-7"
							>
								{{ actionCount }}
								<span class="sr-only">{{ __("items") }}</span>
							</span>
						</button>
					</li>
				</ul>
				<ul
					v-if="hasScreens(route.lane)"
					class="flex flex-wrap items-center gap-1"
					:aria-label="__('Screens')"
				>
					<li v-for="screen in screens" :key="screen.value">
						<button
							type="button"
							class="ph-focus flex items-center gap-1.5 rounded-4 px-2.5 py-1 text-sm transition-colors"
							:class="
								route.screen === screen.value
									? 'bg-surface-gray-3 font-medium text-ink-gray-9'
									: 'text-ink-gray-6 hover:bg-surface-gray-2 hover:text-ink-gray-8'
							"
							:aria-current="route.screen === screen.value ? 'page' : undefined"
							@click="go({ screen: screen.value })"
						>
							<component :is="screen.icon" class="h-4 w-4" aria-hidden="true" />
							{{ screen.label }}
						</button>
					</li>
				</ul>
			</nav>
			<div class="flex items-center gap-2">
				<Select
					v-if="companyOptions.length > 1"
					:model-value="company"
					:options="companyOptions"
					:aria-label="__('Company')"
					class="w-56"
					@update:model-value="(value) => setCompany(String(value ?? ''))"
				/>
				<!-- the tabs of one side record that side's payments; elsewhere the user says which way -->
				<Button
					v-if="context && recordTypes.length === 1"
					variant="solid"
					@click="record(recordTypes[0])"
				>
					<template #prefix><LucidePlus class="h-4 w-4" aria-hidden="true" /></template>
					{{ __("Record payment") }}
				</Button>
				<template v-else-if="context">
					<Button v-if="recordTypes.includes('Pay')" variant="outline" @click="record('Pay')">
						<template #prefix><LucidePlus class="h-4 w-4" aria-hidden="true" /></template>
						{{ __("Pay a supplier") }}
					</Button>
					<Button
						v-if="recordTypes.includes('Receive')"
						variant="outline"
						@click="record('Receive')"
					>
						<template #prefix><LucidePlus class="h-4 w-4" aria-hidden="true" /></template>
						{{ __("Record money received") }}
					</Button>
				</template>
				<Button variant="ghost" @click="openShortcut">
					<template #prefix><LucideLandmark class="h-4 w-4" aria-hidden="true" /></template>
					{{ __("Bank reconciliation") }}
				</Button>
			</div>
		</div>

		<AsyncState
			:loading="contextLoading"
			:error="contextError"
			:has-data="Boolean(context)"
			:loading-text="__('Loading the payments hub...')"
			@retry="loadContext"
		>
			<component :is="currentScreen" v-if="context" :key="screenKey" ref="screenRef" />
		</AsyncState>
		<!-- from the header, the party is picked first; the lane says which way the money goes -->
		<PayDialog
			v-if="context"
			v-model:open="recording.open"
			:payment-type="recording.type"
			:invoices="[]"
			@recorded="refreshes++"
		/>
	</div>
</template>

<script setup lang="ts">
import {
	computed,
	nextTick,
	onBeforeUnmount,
	onMounted,
	provide,
	reactive,
	ref,
	shallowRef,
	watch,
	type Component,
} from "vue";
import { Button, Select } from "frappe-ui";
import AsyncState from "./components/AsyncState.vue";
import PayDialog from "./components/PayDialog.vue";
import PayOverview from "./screens/pay/PayOverview.vue";
import PayInbox from "./screens/pay/PayInbox.vue";
import PayRuns from "./screens/pay/PayRuns.vue";
import PayTracking from "./screens/pay/PayTracking.vue";
import CollectOverview from "./screens/collect/CollectOverview.vue";
import CollectInbox from "./screens/collect/CollectInbox.vue";
import CollectRuns from "./screens/collect/CollectRuns.vue";
import CollectTracking from "./screens/collect/CollectTracking.vue";
import NeedsAction from "./screens/NeedsAction.vue";
import History from "./screens/History.vue";
import LucideLayoutDashboard from "~icons/lucide/layout-dashboard";
import LucideInbox from "~icons/lucide/inbox";
import LucideListChecks from "~icons/lucide/list-checks";
import LucideActivity from "~icons/lucide/activity";
import { api } from "./api";
import { __ } from "./translation";
import { desk, errorMessage, getRoute, PAGE, setRoute, setSidebarCount, toast } from "./lib/desk";
import { HubKey } from "./lib/hub";
import {
	hasScreens,
	parseRoute,
	routeSegments,
	sameRoute,
	type HubRoute,
	type Lane,
	type Screen,
} from "./lib/route";
import type { HubContext, PaymentType } from "./types";

// @dokos: desk hands a page island the route below the page and the query string, and reads
// its title back (frappe/ui/island/decisions/0010-a-page-island-reports-title-and-actions.md)
const props = withDefaults(defineProps<{ route?: string[]; query?: Record<string, string> }>(), {
	route: () => [],
	query: () => ({}),
});
const emit = defineEmits<{ title: [title: string | null]; actions: [actions: unknown[]] }>();

// ---- company & context ------------------------------------------------------

const STORAGE_KEY = "erpnext:payments-hub:bank-account";
const context = ref<HubContext | null>(null);
const company = ref(props.query.company || "");
const bankAccount = ref<string | null>(null);
const contextLoading = ref(false);
const contextError = ref<string | null>(null);

function storedBankAccount(): string | null {
	try {
		return localStorage.getItem(`${STORAGE_KEY}:${company.value}`);
	} catch {
		return null;
	}
}

async function loadContext() {
	contextLoading.value = true;
	contextError.value = null;
	try {
		const value = await api.getContext(company.value || undefined);
		context.value = value;
		company.value = value.company;
		const stored = storedBankAccount();
		bankAccount.value =
			stored && value.bank_accounts.some((account) => account.name === stored)
				? stored
				: value.default_bank_account || value.bank_accounts[0]?.name || null;
	} catch (e) {
		contextError.value = errorMessage(e, __("Could not load the payments hub"));
	} finally {
		contextLoading.value = false;
	}
}

function setCompany(value: string) {
	if (!value || value === company.value) return;
	company.value = value;
	context.value = null;
	actionCount.value = null;
	loadContext();
}

watch(bankAccount, (value) => {
	try {
		if (value) localStorage.setItem(`${STORAGE_KEY}:${company.value}`, value);
	} catch {
		/* private mode: the choice is simply not remembered */
	}
});

const companyOptions = computed(() =>
	(context.value?.companies || []).map((name) => ({ label: name, value: name }))
);
const currency = computed(() => context.value?.currency || "EUR");

function findBankAccount(name: string | null | undefined) {
	return context.value?.bank_accounts.find((account) => account.name === name);
}

function bankAccountLabel(name: string | null | undefined): string {
	const account = findBankAccount(name);
	if (!account) return name || "";
	return [account.account_name || account.name, account.iban_masked].filter(Boolean).join(" · ");
}

// ---- routing ------------------------------------------------------------------

const route = ref<HubRoute>(parseRoute(props.route));
let active = true;

/** Move to another screen; the desk route follows so the browser's back button works. */
function go(next: Partial<HubRoute>) {
	const target: HubRoute = { ...route.value, id: null, ...next };
	target.id = parseRoute(routeSegments(target)).id;
	if (sameRoute(target, route.value)) return;
	route.value = target;
	setRoute(PAGE, ...routeSegments(target));
}

// desk updates the props on every route change inside the page (back button, links)
watch(
	() => props.route,
	(segments) => {
		const parsed = parseRoute(segments);
		if (!sameRoute(parsed, route.value)) route.value = parsed;
	}
);

/**
 * Desk keeps the island mounted while another page is shown, and dialogs sit in the
 * island's top-layer portal: close them when the route leaves the page.
 */
function onDeskRouteChange() {
	if (!active) return;
	if (getRoute()[0] !== PAGE) closeOverlays();
}

onMounted(() => {
	emit("title", __("Payments"));
	// frappe's emitter has no working `off`: the flag retires the handler on unmount
	desk()?.router?.on("change", onDeskRouteChange);
	desk()?.realtime?.on(LIVE_EVENT, onLiveUpdate);
	loadContext();
});
onBeforeUnmount(() => {
	active = false;
	desk()?.realtime?.off(LIVE_EVENT, onLiveUpdate);
});

// ---- realtime: a failure, a return or a file to approve reaches the open hub at once ---------

const LIVE_EVENT = "payments_hub_update";
const updates = ref(0);
const actionCount = ref<number | null>(null);

function onLiveUpdate(message: { company?: string; kind?: string } | null) {
	if (!active || !message || message.company !== company.value) return;
	const text =
		{
			failed: __("A customer payment just failed"),
			returned: __("A direct debit just came back from the bank"),
			to_approve: __("A transfer file waits for approval"),
			iban: __("A new supplier IBAN was confirmed"),
		}[message.kind || ""] || __("Something needs action");
	toast(text, message.kind === "to_approve" || message.kind === "iban" ? "info" : "warning");
	updates.value++;
}

// the sidebar counts the items of the user's default company: keep it in step with the hub
watch(actionCount, (count) => {
	if (count !== null && company.value === context.value?.default_company) setSidebarCount(count);
});

// Needs action sets the count when it loads; opened on another tab, the hub asks for it
let countTicket = 0;
async function loadActionCount() {
	if (!context.value || !company.value || route.value.lane === "action") return;
	const ticket = ++countTicket;
	const forCompany = company.value;
	try {
		const result = await api.getActionItems(forCompany);
		if (ticket === countTicket && forCompany === company.value) actionCount.value = result.items.length;
	} catch {
		/* the count is a hint: the tab still opens */
	}
}
watch([context, updates], loadActionCount);

// ---- screens ------------------------------------------------------------------

// each side shows only to a user who can read its invoices
const lanes = computed<{ value: Lane; label: string }[]>(() => {
	const sides = context.value?.sides || { customers: true, suppliers: true };
	return [
		{ value: "action" as Lane, label: __("Needs action") },
		...(sides.customers ? [{ value: "collect" as Lane, label: __("Customers") }] : []),
		...(sides.suppliers ? [{ value: "pay" as Lane, label: __("Suppliers") }] : []),
		{ value: "history" as Lane, label: __("History") },
	];
});

const screens = computed<{ value: Screen; label: string; icon: Component }[]>(() => [
	{ value: "overview", label: __("Overview"), icon: LucideLayoutDashboard },
	{
		value: "inbox",
		label: route.value.lane === "pay" ? __("To pay") : __("To collect"),
		icon: LucideInbox,
	},
	{
		value: "runs",
		label: route.value.lane === "pay" ? __("Payment runs") : __("Direct debit runs"),
		icon: LucideListChecks,
	},
	{ value: "track", label: __("Tracking"), icon: LucideActivity },
]);

const SCREENS: Record<"pay" | "collect", Record<Screen, Component>> = {
	pay: { overview: PayOverview, inbox: PayInbox, runs: PayRuns, track: PayTracking },
	collect: { overview: CollectOverview, inbox: CollectInbox, runs: CollectRuns, track: CollectTracking },
};

const currentScreen = computed(() => {
	const lane = route.value.lane;
	if (lane === "action") return NeedsAction;
	if (lane === "history") return History;
	return SCREENS[lane][route.value.screen];
});
// a new company or run remounts the screen, so nothing of the previous one lingers
// (a view of the collect inbox is not a new screen: the inbox keeps its data and selection)
// a payment recorded from the header reloads the screen under it
const recording = reactive({ open: false, type: "Pay" as PaymentType });
const recordTypes = computed<PaymentType[]>(() => {
	const sides = context.value?.sides || { customers: true, suppliers: true };
	if (route.value.lane === "pay") return ["Pay"];
	if (route.value.lane === "collect") return ["Receive"];
	return [...(sides.suppliers ? ["Pay" as const] : []), ...(sides.customers ? ["Receive" as const] : [])];
});

function record(type: PaymentType) {
	recording.type = type;
	recording.open = true;
}
const refreshes = ref(0);
const screenKey = computed(() => {
	const id = route.value.screen === "runs" ? route.value.id || "" : "";
	return `${company.value}:${route.value.lane}:${route.value.screen}:${id}:${refreshes.value}`;
});
const screenRef = shallowRef<{ focusHeading?: () => void; closeOverlays?: () => void } | null>(null);

// the new screen's title takes the focus, so a screen reader announces where the user landed
watch(screenKey, async (key, old) => {
	if (!old) return;
	await nextTick();
	screenRef.value?.focusHeading?.();
});

function openShortcut() {
	setRoute("bank-reconciliation");
}

// ---- overlays -------------------------------------------------------------------

function closeOverlays() {
	recording.open = false;
	screenRef.value?.closeOverlays?.();
}

provide(HubKey, {
	context,
	company,
	bankAccount,
	currency,
	route,
	go,
	bankAccountLabel,
	findBankAccount,
	reloadContext: loadContext,
	updates,
	actionCount,
});
</script>
