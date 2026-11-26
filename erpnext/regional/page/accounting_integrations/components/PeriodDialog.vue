<script setup>
import { computed, ref, watch } from "vue";
import { Button, Dialog, FormControl, TabButtons } from "frappe-ui";

// An action over a period: pick it, check what would happen, then run it. The check
// is the action's `preview`, which writes nothing.

const props = defineProps({
	action: { type: Object, default: null },
	card: { type: Object, default: null },
	company: { type: String, required: true },
	provider: { type: String, required: true },
	run: { type: Function, required: true },
});
const open = defineModel("open", { type: Boolean, default: false });

const frappe = window.frappe;
const __ = window.__;
const dt = frappe.datetime;

const preset = ref("month");
const from_date = ref(null);
const to_date = ref(null);
const preview = ref(null);
const checking = ref(false);
const running = ref(false);

const presets = computed(() => {
	const today = dt.get_today();
	const month_start = dt.month_start();
	const list = [
		{ value: "month", label: __("This month"), from: month_start, to: today },
		{
			value: "last_month",
			label: __("Last month"),
			from: dt.add_months(month_start, -1),
			to: dt.add_days(month_start, -1),
		},
	];
	const fiscal_year = frappe.boot.current_fiscal_year;
	if (fiscal_year) {
		list.push({
			value: "fiscal_year",
			label: __("Fiscal year {0}", [fiscal_year[0]]),
			from: fiscal_year[1],
			to: fiscal_year[2],
		});
	}
	const last = props.card?.last_run?.at;
	if (last) {
		list.push({
			value: "since_last",
			label: __("Since the last run"),
			from: String(last).split(" ")[0],
			to: today,
		});
	}
	return list;
});

function pick(value) {
	const item = presets.value.find((p) => p.value === value);
	if (!item) return;
	from_date.value = item.from;
	to_date.value = item.to;
}

watch(preset, pick);
watch([from_date, to_date], () => (preview.value = null));
watch(open, (is_open) => {
	if (!is_open) return;
	preset.value = props.card?.last_run ? "since_last" : "month";
	pick(preset.value);
	preview.value = null;
});

const period = computed(() => ({ from_date: from_date.value, to_date: to_date.value }));
const valid = computed(() => from_date.value && to_date.value && from_date.value <= to_date.value);
const problems = computed(() => preview.value?.problems || []);

async function check() {
	checking.value = true;
	try {
		preview.value = (await props.run(props.action.preview, period.value)).data;
	} finally {
		checking.value = false;
	}
}

async function confirm() {
	running.value = true;
	try {
		await props.run(props.action.id, period.value);
		open.value = false;
	} finally {
		running.value = false;
	}
}
</script>

<template>
	<Dialog v-model:open="open" size="xl" :title="card?.label || action?.label">
		<div v-if="action" class="flex flex-col gap-4">
			<p class="text-base text-ink-gray-6">
				{{
					action.preview
						? __(
								"Check the period first. Running it twice is safe: what is already there is skipped."
						  )
						: __("Pick the period.")
				}}
			</p>
			<TabButtons v-model="preset" :options="presets" :aria-label="__('Period')" />
			<div class="grid grid-cols-2 gap-3">
				<FormControl v-model="from_date" type="date" :label="__('From')" />
				<FormControl v-model="to_date" type="date" :label="__('To')" />
			</div>

			<div v-if="preview" class="flex flex-col gap-3" aria-live="polite">
				<div class="grid grid-cols-3 gap-2">
					<div class="flex flex-col rounded-lg bg-surface-green-1 px-3 py-2.5">
						<span class="text-xl font-semibold text-ink-green-7">{{ preview.ready }}</span>
						<span class="text-sm text-ink-green-7">{{ __("ready") }}</span>
					</div>
					<div class="flex flex-col rounded-lg bg-surface-gray-1 px-3 py-2.5">
						<span class="text-xl font-semibold text-ink-gray-7">{{ preview.skipped }}</span>
						<span class="text-sm text-ink-gray-6">{{ __("skipped") }}</span>
					</div>
					<div class="flex flex-col rounded-lg bg-surface-red-1 px-3 py-2.5">
						<span class="text-xl font-semibold text-ink-red-7">{{ preview.blocked }}</span>
						<span class="text-sm text-ink-red-7">{{ __("blocked") }}</span>
					</div>
				</div>
				<ul v-if="problems.length" class="flex flex-col gap-2">
					<li
						v-for="problem in problems"
						:key="problem.code"
						class="rounded-lg border px-3 py-2.5 text-base"
						:class="
							problem.severity === 'error' ? 'border-outline-red-2' : 'border-outline-amber-2'
						"
					>
						<p class="font-medium text-ink-gray-9">
							{{ __("{0} entries", [problem.count]) }} · {{ problem.examples[0] }}
						</p>
						<p
							v-for="example in problem.examples.slice(1)"
							:key="example"
							class="text-sm text-ink-gray-6"
						>
							{{ example }}
						</p>
					</li>
				</ul>
				<p v-if="!preview.ready" class="text-sm text-ink-gray-5">
					{{ __("Nothing to do for this period.") }}
				</p>
			</div>
		</div>

		<template #actions>
			<div class="flex justify-end gap-2">
				<template v-if="action?.preview && !preview">
					<Button :label="__('Cancel')" @click="open = false" />
					<Button
						:label="__('Check period')"
						variant="solid"
						:disabled="!valid"
						:loading="checking"
						@click="check"
					/>
				</template>
				<template v-else>
					<Button v-if="preview" :label="__('Change period')" @click="preview = null" />
					<Button
						:label="preview ? `${action.label} (${preview.ready})` : action?.label"
						variant="solid"
						:disabled="!valid || (preview && !preview.ready)"
						:loading="running"
						@click="confirm"
					/>
				</template>
			</div>
		</template>
	</Dialog>
</template>
