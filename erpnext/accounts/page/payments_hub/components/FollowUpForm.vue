<template>
	<form class="flex flex-col gap-4" @submit.prevent="submit">
		<p v-if="reference" class="text-sm text-ink-gray-6">
			{{ reference.label }} · {{ __(reference.doctype) }} {{ reference.name }}
		</p>

		<TabButtons
			:model-value="mode"
			:options="modeOptions"
			:aria-label="__('What to do')"
			class="self-start"
			@update:model-value="(value) => (mode = value as FollowUpMode)"
		/>

		<!-- owner: results are listed in the dialog, not in a popover (a teleported popover
		misreads clicks in the island's shadow root) -->
		<template v-if="mode === 'assign'">
			<p v-if="currentOwners" class="text-sm text-ink-gray-6">
				{{ __("Followed up by {0}", [currentOwners]) }}
			</p>
			<div v-if="owner" class="flex items-center gap-2">
				<p class="text-sm">
					<span class="text-ink-gray-6">{{ __("Owner") }}:</span>
					<span class="font-medium text-ink-gray-9">{{ owner.label }}</span>
				</p>
				<Button size="sm" variant="ghost" @click="owner = null">{{ __("Change") }}</Button>
			</div>
			<div v-else class="flex flex-col gap-1.5">
				<TextInput
					v-model="ownerQuery"
					type="search"
					:label="__('Owner')"
					:placeholder="__('Search a colleague')"
					autocomplete="off"
				/>
				<p v-if="searching" class="text-xs text-ink-gray-5">{{ __("Searching…") }}</p>
				<p v-else-if="ownerQuery.trim() && !owners.length" class="text-xs text-ink-gray-5">
					{{ __("No accounting user matches") }}
				</p>
				<ul
					v-else-if="owners.length"
					class="max-h-48 overflow-y-auto rounded-5 border border-outline-gray-2"
					:aria-label="__('Search results')"
				>
					<li v-for="option in owners" :key="option.value">
						<button
							type="button"
							class="ph-focus w-full px-3 py-1.5 text-left hover:bg-surface-gray-2"
							@click="owner = option"
						>
							<span class="block text-sm text-ink-gray-9">{{ option.label }}</span>
							<span class="block truncate text-xs text-ink-gray-5">{{ option.value }}</span>
						</button>
					</li>
				</ul>
			</div>
			<Textarea
				v-model="text"
				:label="__('Message to the owner (optional)')"
				:rows="3"
				:placeholder="__('What they should do')"
			/>
		</template>

		<!-- snooze: a date and a reason a colleague can read -->
		<template v-else-if="mode === 'snooze'">
			<p v-if="followUp?.snoozed_until" class="text-sm text-ink-gray-6">
				{{
					__("Snoozed until {0}: {1}", [
						formatDate(followUp.snoozed_until),
						followUp.snooze_reason || "",
					])
				}}
			</p>
			<div class="flex flex-wrap items-end gap-2">
				<TextInput v-model="until" type="date" :label="__('Until')" :min="todayISO(1)" required />
				<Button
					v-for="choice in dateChoices"
					:key="choice.key"
					size="sm"
					variant="ghost"
					:aria-pressed="until === choice.date"
					@click="until = choice.date"
				>
					{{ choiceLabel[choice.key] }}
				</Button>
			</div>
			<fieldset class="flex flex-col gap-1.5">
				<legend class="mb-1 text-sm text-ink-gray-7">{{ __("Why") }}</legend>
				<div class="flex flex-wrap gap-1.5">
					<Button
						v-for="preset in reasonPresets"
						:key="preset"
						size="sm"
						:variant="text === preset ? 'subtle' : 'outline'"
						:aria-pressed="text === preset"
						@click="text = preset"
					>
						{{ preset }}
					</Button>
				</div>
				<Textarea
					v-model="text"
					:aria-label="__('Why')"
					:rows="2"
					:placeholder="__('A colleague will read it')"
				/>
			</fieldset>
			<p class="text-xs text-ink-gray-5">
				{{ __("The item leaves Needs action and comes back on that date, with its severity.") }}
			</p>
		</template>

		<!-- note -->
		<template v-else>
			<Textarea
				v-model="text"
				:label="__('Note')"
				:rows="4"
				:placeholder="__('What happened, what was agreed')"
			/>
			<p class="text-xs text-ink-gray-5">
				{{ __("Saved as a comment on the document: it shows on its form too.") }}
			</p>
		</template>

		<p v-if="error" role="alert" class="rounded-5 bg-surface-red-1 px-3 py-2 text-sm text-ink-red-7">
			{{ error }}
		</p>
		<div class="flex flex-wrap items-center justify-end gap-2">
			<Button
				v-if="mode === 'snooze' && followUp?.snoozed_until"
				variant="ghost"
				:loading="busy === 'wake'"
				@click="wakeNow"
			>
				{{ __("Bring it back now") }}
			</Button>
			<span class="flex-1" />
			<Button variant="ghost" @click="emit('cancel')">{{ __("Cancel") }}</Button>
			<Button variant="solid" type="submit" :loading="busy === 'submit'">
				{{ submitLabel }}
			</Button>
		</div>
	</form>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Button, TabButtons, Textarea, TextInput } from "frappe-ui";
import { api } from "../api";
import { __ } from "../translation";
import { formatDate, todayISO } from "../lib/format";
import { errorMessage, toast } from "../lib/desk";
import { snoozeChoices } from "../lib/actions";
import type { FollowUpDoctype, FollowUpMode, FollowUpState } from "../types";

const props = defineProps<{
	/** the document followed up, and how the user knows it (the party) */
	reference: { doctype: FollowUpDoctype; name: string; label: string } | null;
	followUp?: FollowUpState | null;
	initialMode?: FollowUpMode;
}>();
const emit = defineEmits<{
	(e: "done", mode: FollowUpMode): void;
	(e: "cancel"): void;
}>();

const mode = ref<FollowUpMode>("snooze");
const text = ref("");
const until = ref(todayISO(7));
const owner = ref<{ value: string; label: string } | null>(null);
const ownerQuery = ref("");
const owners = ref<{ value: string; label: string }[]>([]);
const searching = ref(false);
const busy = ref<"submit" | "wake" | null>(null);
const error = ref<string | null>(null);

const modeOptions = [
	{ value: "assign", label: __("Assign") },
	{ value: "snooze", label: __("Snooze") },
	{ value: "note", label: __("Add note") },
];
const submitLabel = computed(
	() => ({ assign: __("Assign"), snooze: __("Snooze"), note: __("Save note") }[mode.value])
);
const dateChoices = computed(() => snoozeChoices());
const choiceLabel = {
	tomorrow: __("Tomorrow"),
	week: __("In a week"),
	month: __("1st of next month"),
};
const reasonPresets = [
	__("Promise to pay"),
	__("Dispute"),
	__("Waiting for a credit note"),
	__("Waiting for the customer"),
];
const currentOwners = computed(() =>
	(props.followUp?.owners || []).map((row) => row.full_name || row.user).join(", ")
);

watch(
	() => [props.reference?.name, props.initialMode],
	() => {
		mode.value = props.initialMode || "snooze";
		text.value = "";
		until.value = todayISO(7);
		owner.value = null;
		ownerQuery.value = "";
		owners.value = [];
		error.value = null;
	},
	{ immediate: true }
);
// the reason or the note of one mode is not the text of another
watch(mode, () => {
	text.value = "";
	error.value = null;
});

let ticket = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
watch(ownerQuery, (txt) => {
	clearTimeout(timer);
	if (!txt.trim()) {
		ticket++;
		owners.value = [];
		searching.value = false;
		return;
	}
	timer = setTimeout(async () => {
		const mine = ++ticket;
		searching.value = true;
		try {
			const results = await api.searchOwners(txt);
			if (mine === ticket) owners.value = results;
		} catch {
			if (mine === ticket) owners.value = [];
		} finally {
			if (mine === ticket) searching.value = false;
		}
	}, 250);
});

async function submit() {
	const reference = props.reference;
	if (!reference || busy.value) return;
	error.value = null;
	if (mode.value === "assign" && !owner.value) {
		error.value = __("Pick the colleague who follows it up");
		return;
	}
	if (mode.value !== "assign" && !text.value.trim()) {
		error.value = mode.value === "snooze" ? __("Say why it is snoozed") : __("The note is empty");
		return;
	}
	if (mode.value === "snooze" && (!until.value || until.value <= todayISO())) {
		error.value = __("Snooze until a date after today");
		return;
	}
	busy.value = "submit";
	try {
		if (mode.value === "assign" && owner.value) {
			await api.assign(
				reference.doctype,
				reference.name,
				owner.value.value,
				text.value.trim() || undefined
			);
			toast(__("{0} now follows up {1}", [owner.value.label, reference.name]));
		} else if (mode.value === "snooze") {
			await api.snooze(reference.doctype, reference.name, until.value, text.value.trim());
			toast(__("{0} is snoozed until {1}", [reference.name, formatDate(until.value)]));
		} else {
			await api.addNote(reference.doctype, reference.name, text.value.trim());
			toast(__("Note added to {0}", [reference.name]));
		}
		emit("done", mode.value);
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		busy.value = null;
	}
}

async function wakeNow() {
	const reference = props.reference;
	if (!reference || busy.value) return;
	busy.value = "wake";
	try {
		await api.wake(reference.doctype, reference.name);
		toast(__("{0} is back in Needs action", [reference.name]));
		emit("done", "snooze");
	} catch (e) {
		error.value = errorMessage(e);
	} finally {
		busy.value = null;
	}
}
</script>
