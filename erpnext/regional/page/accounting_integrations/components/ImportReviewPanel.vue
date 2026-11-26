<script setup>
import { computed, ref, watch } from "vue";
import {
	DialogClose,
	DialogContent,
	DialogDescription,
	DialogOverlay,
	DialogPortal,
	DialogRoot,
	DialogTitle,
} from "reka-ui";
import { Badge, Button, Combobox, LoadingIndicator, Textarea, usePortalTarget } from "frappe-ui";
import { call, doc_url } from "../utils.js";

// The entries typed in the provider's tool, one at a time: what they post, what blocks
// them, and the decision. Nothing is created in Dokos until an entry is accepted.

const props = defineProps({
	company: { type: String, required: true },
	provider: { type: Object, required: true },
	run: { type: Function, required: true },
});
const open = defineModel("open", { type: Boolean, default: false });

const frappe = window.frappe;
const __ = window.__;
const portal = usePortalTarget();

const queue = ref(null);
const selected = ref(null);
const detail = ref(null);
// what was decided while the panel was open, by entry name
const decided = ref({});
const busy = ref(null);
const rejecting = ref(false);
const reason = ref("");

/** Reads go straight to the API: they change nothing, so the page does not reload. */
function read(action, args = {}) {
	return call("run_action", {
		company: props.company,
		provider: props.provider.name,
		action,
		args,
	}).then((result) => result.data);
}

async function load_queue() {
	queue.value = await read("review_queue");
	if (!queue.value.some((item) => item.name === selected.value)) {
		selected.value = queue.value[0]?.name || null;
	}
}

async function load_detail() {
	detail.value = null;
	rejecting.value = false;
	if (selected.value) detail.value = await read("import_detail", { name: selected.value });
}

watch(open, (is_open) => {
	if (!is_open) return;
	decided.value = {};
	load_queue();
});
watch(selected, load_detail);

const items = computed(() => queue.value || []);
const decision = computed(() => decided.value[selected.value]);

function state(item) {
	const done = decided.value[item.name];
	if (done)
		return done.accepted
			? { label: __("Accepted"), theme: "green" }
			: { label: __("Rejected"), theme: "gray" };
	return item.blocked ? { label: __("Blocked"), theme: "red" } : { label: __("Ready"), theme: "blue" };
}

function money(value) {
	return frappe.format(value, { fieldtype: "Currency" });
}

// --- link an account

const linking = ref(null);
const account = ref(null);
const account_query = ref("");
const account_options = ref([]);

watch(account_query, async (txt) => {
	const results = await frappe.xcall("frappe.desk.search.search_link", {
		doctype: "Account",
		txt: txt || "",
		filters: { company: props.company, is_group: 0 },
		page_length: 20,
	});
	account_options.value = results.map((r) => ({
		label: r.value,
		value: r.value,
		description: r.description,
	}));
});

function start_link(number) {
	linking.value = number;
	account.value = null;
	account_query.value = number;
}

async function link() {
	busy.value = "link";
	try {
		await props.run("link_account", { myunisoft_number: linking.value, account: account.value });
		linking.value = null;
		await Promise.all([load_queue(), load_detail()]);
	} finally {
		busy.value = null;
	}
}

// --- decide

async function accept() {
	busy.value = "accept";
	try {
		const result = await props.run("accept_import", { name: selected.value });
		if (result.data.accepted) {
			decided.value = { ...decided.value, [selected.value]: result.data };
		} else {
			await load_detail();
		}
	} finally {
		busy.value = null;
	}
}

async function reject() {
	busy.value = "reject";
	try {
		await props.run("reject_import", { name: selected.value, reason: reason.value || null });
		decided.value = { ...decided.value, [selected.value]: { accepted: false } };
		rejecting.value = false;
		reason.value = "";
	} finally {
		busy.value = null;
	}
}

function open_full_list() {
	open.value = false;
	frappe.set_route("List", "MyUnisoft Import Log", { company: props.company });
}
</script>

<template>
	<DialogRoot v-model:open="open">
		<DialogPortal :to="portal">
			<DialogOverlay class="fixed inset-0 z-50 bg-black/20" />
			<DialogContent
				class="fixed inset-y-0 right-0 z-50 flex w-full max-w-[640px] flex-col bg-surface-base shadow-2xl focus:outline-none"
			>
				<header
					class="flex items-start justify-between gap-3 border-b border-outline-gray-1 px-5 py-4"
				>
					<div>
						<DialogTitle class="text-xl font-semibold text-ink-gray-9">
							{{ __("Entries from {0}", [provider.label]) }}
						</DialogTitle>
						<DialogDescription class="mt-0.5 text-sm text-ink-gray-5">
							{{
								__(
									"Typed by the accountant. Nothing is created in Dokos until you accept it."
								)
							}}
						</DialogDescription>
					</div>
					<DialogClose as-child>
						<Button icon="lucide-x" variant="ghost" :label="__('Close')" />
					</DialogClose>
				</header>

				<div class="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-5 py-4">
					<div v-if="!queue" class="flex justify-center py-10">
						<LoadingIndicator class="size-6 text-ink-gray-5" />
					</div>
					<p v-else-if="!items.length" class="text-sm text-ink-gray-5">
						{{ __("No entry is waiting for review.") }}
					</p>

					<ul v-else class="flex flex-col gap-2" :aria-label="__('Entries to review')">
						<li v-for="item in items" :key="item.name">
							<button
								type="button"
								class="flex w-full flex-col gap-1 rounded-6 border px-3 py-2.5 text-left hover:bg-surface-gray-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
								:class="
									selected === item.name ? 'border-outline-gray-5' : 'border-outline-gray-2'
								"
								:aria-pressed="selected === item.name"
								@click="selected = item.name"
							>
								<span class="flex w-full items-center justify-between gap-2">
									<span class="text-sm font-medium text-ink-gray-9">
										{{ __("Entry {0}", [item.entry_id]) }} · {{ money(item.total) }}
									</span>
									<Badge :label="state(item).label" :theme="state(item).theme" />
								</span>
								<span class="text-xs text-ink-gray-6">
									{{ frappe.datetime.str_to_user(item.posting_date) }} · {{ item.diary }}
									<template v-if="item.journal"> → {{ item.journal }}</template>
								</span>
							</button>
						</li>
					</ul>

					<section
						v-if="detail"
						aria-labelledby="entry-title"
						class="rounded-6 border border-outline-gray-2"
					>
						<div class="flex flex-col gap-2.5 p-3.5">
							<h3 id="entry-title" class="text-base font-semibold text-ink-gray-9">
								{{ __("Entry {0}", [detail.entry_id]) }}
							</h3>
							<dl
								class="grid grid-cols-[repeat(auto-fit,minmax(130px,1fr))] gap-x-4 gap-y-2 text-sm"
							>
								<div>
									<dt class="text-ink-gray-5">{{ __("Date") }}</dt>
									<dd>{{ frappe.datetime.str_to_user(detail.posting_date) }}</dd>
								</div>
								<div>
									<dt class="text-ink-gray-5">{{ __("{0} journal", [provider.label]) }}</dt>
									<dd>{{ detail.diary || "—" }}</dd>
								</div>
								<div>
									<dt class="text-ink-gray-5">{{ __("Dokos journal") }}</dt>
									<dd>{{ detail.journal || __("Not linked") }}</dd>
								</div>
								<div>
									<dt class="text-ink-gray-5">{{ __("Reference") }}</dt>
									<dd>{{ detail.reference || "—" }}</dd>
								</div>
							</dl>
						</div>

						<div class="overflow-x-auto">
							<table class="w-full min-w-[460px] border-collapse text-sm">
								<thead>
									<tr class="text-left text-xs text-ink-gray-5">
										<th
											scope="col"
											class="border-y border-outline-gray-1 px-3.5 py-2 font-medium"
										>
											{{ __("{0} account", [provider.label]) }}
										</th>
										<th
											scope="col"
											class="border-y border-outline-gray-1 px-3.5 py-2 font-medium"
										>
											{{ __("Dokos account") }}
										</th>
										<th
											scope="col"
											class="border-y border-outline-gray-1 px-3.5 py-2 text-right font-medium"
										>
											{{ __("Debit") }}
										</th>
										<th
											scope="col"
											class="border-y border-outline-gray-1 px-3.5 py-2 text-right font-medium"
										>
											{{ __("Credit") }}
										</th>
									</tr>
								</thead>
								<tbody>
									<tr v-for="(line, index) in detail.lines" :key="index">
										<td
											class="border-b border-outline-gray-1 px-3.5 py-2 text-ink-gray-6"
										>
											{{ line.source_account }}
										</td>
										<td
											class="border-b border-outline-gray-1 px-3.5 py-2"
											:class="
												line.account
													? 'text-ink-gray-9'
													: 'font-medium text-ink-red-7'
											"
										>
											{{ line.account || __("No matching account") }}
										</td>
										<td class="border-b border-outline-gray-1 px-3.5 py-2 text-right">
											{{ line.debit ? money(line.debit) : "" }}
										</td>
										<td class="border-b border-outline-gray-1 px-3.5 py-2 text-right">
											{{ line.credit ? money(line.credit) : "" }}
										</td>
									</tr>
								</tbody>
							</table>
						</div>

						<div
							v-if="decision?.accepted"
							role="status"
							class="m-3.5 rounded-6 bg-surface-green-1 px-3 py-2.5 text-sm text-ink-green-7"
						>
							{{ __("Created") }}
							<a
								:href="doc_url('Journal Entry', decision.voucher_no)"
								class="font-semibold underline"
							>
								{{ decision.voucher_no }}</a
							>. {{ __("It will not be sent back to {0}.", [provider.label]) }}
						</div>
						<div
							v-else-if="decision"
							role="status"
							class="m-3.5 rounded-6 bg-surface-gray-1 px-3 py-2.5 text-sm text-ink-gray-7"
						>
							{{ __("Rejected. It will not be imported.") }}
						</div>
						<div
							v-else-if="detail.problems.length"
							class="m-3.5 flex flex-col gap-2.5 rounded-6 bg-surface-red-1 px-3 py-2.5"
						>
							<p
								v-for="problem in detail.problems"
								:key="problem.code"
								class="text-sm text-ink-red-7"
							>
								{{ problem.message }}
							</p>
							<div v-for="number in detail.to_link" :key="number" class="flex flex-col gap-2">
								<Button
									v-if="linking !== number"
									class="self-start"
									:label="__('Link {0} to an account', [number])"
									@click="start_link(number)"
								/>
								<div v-else class="flex flex-wrap items-end gap-2">
									<Combobox
										v-model="account"
										v-model:query="account_query"
										class="min-w-[240px] flex-1"
										:options="account_options"
										:placeholder="__('Dokos account for {0}', [number])"
										:aria-label="__('Dokos account for {0}', [number])"
									/>
									<Button
										:label="__('Link account')"
										variant="solid"
										:disabled="!account"
										:loading="busy === 'link'"
										@click="link"
									/>
									<Button :label="__('Cancel')" variant="ghost" @click="linking = null" />
									<p class="w-full text-xs text-ink-gray-6">
										{{
											__("Dokos will also send this account's entries under {0}.", [
												number,
											])
										}}
									</p>
								</div>
							</div>
						</div>

						<div v-if="rejecting && !decision" class="m-3.5 flex flex-col gap-2">
							<Textarea v-model="reason" :label="__('Why reject it? (optional)')" :rows="2" />
						</div>
					</section>
				</div>

				<footer
					class="flex flex-wrap items-center justify-between gap-2 border-t border-outline-gray-1 px-5 py-3"
				>
					<button
						type="button"
						class="rounded text-sm text-ink-gray-5 hover:text-ink-gray-8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
						@click="open_full_list"
					>
						{{ __("Open the full list") }}
					</button>
					<div v-if="detail && !decision" class="flex gap-2">
						<template v-if="rejecting">
							<Button :label="__('Keep it')" @click="rejecting = false" />
							<Button
								:label="__('Reject')"
								theme="red"
								variant="solid"
								:loading="busy === 'reject'"
								@click="reject"
							/>
						</template>
						<template v-else>
							<Button :label="__('Reject')" @click="rejecting = true" />
							<Button
								:label="__('Accept')"
								variant="solid"
								:disabled="!detail.can_accept"
								:loading="busy === 'accept'"
								@click="accept"
							/>
						</template>
					</div>
				</footer>
			</DialogContent>
		</DialogPortal>
	</DialogRoot>
</template>
