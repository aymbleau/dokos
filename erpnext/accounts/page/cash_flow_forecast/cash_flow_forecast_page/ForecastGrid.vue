<template>
	<div class="forecast-grid-card" :class="{ 'forecast-grid-loading': loading }">
		<div class="forecast-grid-scroll">
			<table class="forecast-grid">
				<thead>
					<tr>
						<th class="forecast-label-cell">{{ __("Cash Flow") }}</th>
						<th v-for="col in period_columns" :key="col.fieldname" class="text-right">
							{{ col.label }}
						</th>
					</tr>
				</thead>
				<tbody>
					<template v-for="line in lines" :key="line.id">
						<tr v-if="line.type === 'spacer'" class="forecast-spacer">
							<td :colspan="period_columns.length + 1"></td>
						</tr>

						<tr v-else-if="line.type === 'section'" class="forecast-section">
							<td class="forecast-label-cell">
								<span>{{ line.row.label }}</span>
								<button
									class="btn btn-xs btn-default forecast-add-btn"
									:title="__('New Forecast Entry')"
									@click="$emit('add-entry', line.row.category)"
								>
									+
								</button>
							</td>
							<td v-for="col in period_columns" :key="col.fieldname"></td>
						</tr>

						<tr
							v-else
							:class="{
								'forecast-group': line.type === 'group',
								'forecast-detail': line.type === 'detail',
								'forecast-total': line.type === 'total',
								'forecast-hidden': line.type === 'detail' && !is_expanded(line.parent_id),
							}"
						>
							<td class="forecast-label-cell">
								<a
									v-if="line.type === 'group' && line.has_details"
									href="#"
									class="forecast-toggle text-muted"
									@click.prevent="toggle(line.id)"
								>
									{{ is_expanded(line.id) ? "▾" : "▸" }}
								</a>
								<template v-if="line.type === 'detail'">
									<span>{{ line.row.party }}</span>
									<span
										v-if="line.row.vouchers && line.row.vouchers.length"
										class="text-muted small"
									>
										| {{ line.row.vouchers.join(", ") }}
									</span>
								</template>
								<template v-else>
									<span>{{ line.row.label }}</span>
								</template>
								<button
									v-if="line.row.can_be_deleted"
									class="btn btn-xs btn-default forecast-delete-btn"
									:title="__('Delete')"
									@click="$emit('delete-entry', line.row.docname)"
								>
									×
								</button>
							</td>
							<td
								v-for="col in period_columns"
								:key="col.fieldname"
								class="text-right"
								:class="{
									'forecast-negative': to_number(line.row[col.fieldname]) < 0,
									'forecast-breach': is_breach(line.row, col.fieldname),
								}"
							>
								{{ format_value(line.row[col.fieldname]) }}
							</td>
						</tr>
					</template>
				</tbody>
			</table>
		</div>
	</div>
</template>

<script>
export default {
	name: "ForecastGrid",
	props: {
		columns: { type: Array, required: true },
		rows: { type: Array, required: true },
		currency: { type: String, default: null },
		loading: { type: Boolean, default: false },
	},
	emits: ["add-entry", "delete-entry"],
	data() {
		return { expanded: {} };
	},
	computed: {
		period_columns() {
			return this.columns.filter((col) => col.fieldname !== "label");
		},
		lines() {
			const lines = [];
			let current_group = null;

			this.rows.forEach((row, index) => {
				const id = `row-${index}`;

				if (!row.label && !row.details) {
					lines.push({ id, type: "spacer", row });
					current_group = null;
				} else if (row.can_be_edited) {
					lines.push({ id, type: "section", row });
					current_group = null;
				} else if (row.details) {
					if (current_group) {
						current_group.has_details = true;
					}
					lines.push({ id, type: "detail", row, parent_id: current_group?.id });
				} else if (row.is_total) {
					lines.push({ id, type: "total", row });
					current_group = null;
				} else {
					const line = { id, type: "group", row, has_details: false };
					lines.push(line);
					current_group = line;
				}
			});

			return lines;
		},
	},
	methods: {
		toggle(id) {
			this.expanded = { ...this.expanded, [id]: !this.expanded[id] };
		},
		is_expanded(id) {
			return Boolean(id && this.expanded[id]);
		},
		to_number(value) {
			return typeof value === "number" ? value : 0;
		},
		format_value(value) {
			if (value == null || value === "") return "";
			if (typeof value !== "number") return value;
			return format_currency(value, this.currency);
		},
		is_breach(row, fieldname) {
			return Array.isArray(row.threshold_breaches) && row.threshold_breaches.includes(fieldname);
		},
	},
};
</script>

<style scoped>
.forecast-grid-card {
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-md);
	background-color: var(--card-bg);
	margin-bottom: var(--margin-xl);
	overflow: hidden;
}

.forecast-grid-loading {
	opacity: 0.5;
	pointer-events: none;
}

.forecast-grid-scroll {
	overflow: auto;
	max-height: 70vh;
}

.forecast-grid {
	width: 100%;
	border-collapse: separate;
	border-spacing: 0;
	font-size: var(--text-md);
}

.forecast-grid th,
.forecast-grid td {
	padding: 6px 12px;
	border-bottom: 1px solid var(--border-color);
	white-space: nowrap;
	min-width: 140px;
}

.forecast-grid thead th {
	position: sticky;
	top: 0;
	z-index: 3;
	background-color: var(--card-bg);
	border-bottom: 1px solid var(--gray-400);
	font-weight: 600;
}

.forecast-label-cell {
	position: sticky;
	left: 0;
	z-index: 2;
	background-color: var(--card-bg);
	min-width: 280px;
	max-width: 420px;
	overflow: hidden;
	text-overflow: ellipsis;
}

.forecast-grid thead .forecast-label-cell {
	z-index: 4;
}

.forecast-section td {
	background-color: var(--bg-light-gray);
	font-weight: 600;
}

.forecast-section .forecast-label-cell {
	background-color: var(--bg-light-gray);
}

.forecast-group {
	font-weight: 500;
}

.forecast-detail .forecast-label-cell {
	padding-left: 32px;
	font-weight: 400;
}

.forecast-detail td {
	color: var(--text-muted);
}

.forecast-total {
	font-weight: 700;
}

.forecast-total td {
	border-top: 1px solid var(--gray-400);
}

.forecast-hidden {
	display: none;
}

.forecast-spacer td {
	border-bottom: none;
	height: 8px;
	padding: 0;
}

.forecast-negative {
	color: var(--text-on-red);
}

.forecast-breach {
	color: var(--text-on-red);
	font-weight: 700;
	background-color: var(--bg-red);
}

.forecast-toggle {
	display: inline-block;
	width: 16px;
	text-decoration: none;
}

.forecast-add-btn,
.forecast-delete-btn {
	margin-left: 8px;
	padding: 0 6px;
	line-height: 1.2;
}
</style>
