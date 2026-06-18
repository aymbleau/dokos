// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
frappe.pages["bom-definition-vs-actual"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("BOM Definition vs Actual"),
		single_column: true,
	});

	new erpnext.BOMDefinitionVsActual(page);
};

const STATUS_COLORS = {
	"Added (not in BOM)": "red",
	"Over-consumed": "red",
	"Under-consumed": "orange",
	"Not used": "gray",
	Match: "green",
};

// Short labels for the dense summary band and legend. Scoped with a translation context so the
// bare words ("Over", "Under", "Added", "Match"...) are translated as production consumption
// statuses, not their everyday meanings.
const STATUS_CONTEXT = "BOM consumption deviation status";
// Context for the two comparison panel headers on this page.
const PANEL_CONTEXT = "BOM Definition vs Actual page";
const STATUS_SHORT = {
	"Over-consumed": __("Over", null, STATUS_CONTEXT),
	"Under-consumed": __("Under", null, STATUS_CONTEXT),
	"Added (not in BOM)": __("Added", null, STATUS_CONTEXT),
	"Not used": __("Not used", null, STATUS_CONTEXT),
	Match: __("Match", null, STATUS_CONTEXT),
};

// Deviations first (they carry the contrast), matches last.
const STATUS_ORDER = ["Over-consumed", "Under-consumed", "Added (not in BOM)", "Not used", "Match"];

const DEFINITION_METHOD =
	"erpnext.manufacturing.page.bom_definition_vs_actual.bom_definition_vs_actual.get_definition_children";
const ACTUAL_METHOD =
	"erpnext.manufacturing.page.bom_definition_vs_actual.bom_definition_vs_actual.get_actual_children";
const SUMMARY_METHOD =
	"erpnext.manufacturing.page.bom_definition_vs_actual.bom_definition_vs_actual.get_actual_summary";

erpnext.BOMDefinitionVsActual = class BOMDefinitionVsActual {
	constructor(page) {
		this.page = page;
		this.make_filters();
		this.make_layout();
	}

	make_filters() {
		this.filters = new frappe.ui.FieldGroup({
			fields: [
				{
					label: __("Company"),
					fieldname: "company",
					fieldtype: "Link",
					options: "Company",
					default: frappe.defaults.get_user_default("Company"),
					reqd: 1,
					change: () => this.refresh(),
				},
				{ fieldtype: "Column Break" },
				{
					label: __("BOM"),
					fieldname: "bom_no",
					fieldtype: "Link",
					options: "BOM",
					change: () => this.refresh(),
				},
			],
			body: this.page.body,
		});
		this.filters.make();
		$(this.filters.wrapper)
			.addClass("frappe-card")
			.css({ padding: "var(--padding-md)", margin: "var(--margin-md) var(--margin-md) 0" });
	}

	make_layout() {
		this.$summary = $(
			`<div class="bom-dva-summary" style="margin: var(--margin-md) var(--margin-md) 0;"></div>`
		).appendTo(this.page.body);

		this.layout = $(`
			<div class="bom-dva-layout" style="display:flex; flex-wrap:wrap; gap:var(--margin-md); margin:var(--margin-md); align-items:flex-start;">
				<div class="bom-dva-col frappe-card" style="flex:1; min-width:320px; padding:var(--padding-md);">
					<div class="bom-dva-head text-muted" style="font-weight:600; margin-bottom:var(--margin-sm);">${__(
						"Definition BOM",
						null,
						PANEL_CONTEXT
					)}</div>
					<div class="bom-dva-tree" style="min-height:300px; overflow:auto;"></div>
				</div>
				<div class="bom-dva-col frappe-card" style="flex:1; min-width:320px; padding:var(--padding-md);">
					<div class="bom-dva-head" style="display:flex; justify-content:space-between; align-items:center; gap:var(--margin-sm); margin-bottom:var(--margin-sm); flex-wrap:wrap;">
						<span class="text-muted" style="font-weight:600;">${__("Actual Consumption", null, PANEL_CONTEXT)}</span>
						<span class="bom-dva-legend">${this.legend_html()}</span>
					</div>
					<div class="bom-dva-actual" style="min-height:300px; overflow:auto;"></div>
				</div>
			</div>
		`).appendTo(this.page.body);

		this.$tree = this.layout.find(".bom-dva-tree");
		this.$actual = this.layout.find(".bom-dva-actual");
		this.placeholder(this.$tree, __("Select a BOM to load the definition."));
		this.placeholder(this.$actual, __("Select a BOM to load actual consumption."));
	}

	legend_html() {
		// Skip "Match" — the legend is about what to look for, not the non-events.
		return STATUS_ORDER.filter((s) => s !== "Match")
			.map(
				(status) =>
					`<span class="small text-muted" style="margin-left:var(--margin-sm); white-space:nowrap;">
						<span class="indicator ${STATUS_COLORS[status]}"></span>${STATUS_SHORT[status]}</span>`
			)
			.join("");
	}

	refresh() {
		this.render_summary();
		this.render_tree();
		this.render_actual_tree();
	}

	root_label(bom_no) {
		return frappe.db.get_value("BOM", bom_no, ["item_name", "item"]).then((r) => {
			const v = r.message || {};
			return v.item_name || v.item || bom_no;
		});
	}

	render_summary() {
		const bom_no = this.filters.get_value("bom_no");
		if (!bom_no) {
			return this.$summary.empty();
		}

		frappe
			.call(SUMMARY_METHOD, { bom_no, company: this.filters.get_value("company") || undefined })
			.then((r) => this.draw_summary(bom_no, r.message || {}));
	}

	draw_summary(bom_no, data) {
		const counts = data.counts || {};
		const wo = data.work_orders || 0;
		const pills = STATUS_ORDER.filter((s) => counts[s]).map(
			(s) =>
				`<span class="indicator-pill ${STATUS_COLORS[s]}" style="font-variant-numeric:tabular-nums;">
					${counts[s]} ${STATUS_SHORT[s]}</span>`
		);

		this.$summary.html(`
			<div class="frappe-card" style="padding:var(--padding-md); display:flex; justify-content:space-between;
				align-items:center; gap:var(--margin-md); flex-wrap:wrap;">
				<div>
					<span style="font-weight:600;">${frappe.utils.escape_html(
						data.item_name || data.production_item || bom_no
					)}</span>
					<span class="text-muted"> · ${frappe.utils.escape_html(
						[data.production_item, bom_no].filter(Boolean).join(" · ")
					)}</span>
				</div>
				<div style="display:flex; gap:var(--margin-xs); align-items:center; flex-wrap:wrap;">
					${pills.join("")}
					<span class="text-muted small" style="margin-left:var(--margin-sm);">
						${__("across {0} work orders", [wo])}</span>
				</div>
			</div>
		`);
	}

	render_tree() {
		const bom_no = this.filters.get_value("bom_no");
		this.$tree.empty();

		if (!bom_no) {
			return this.placeholder(this.$tree, __("Select a BOM to load the definition."));
		}

		this.root_label(bom_no).then((label) => {
			this.$tree.empty();
			this.tree = new frappe.ui.Tree({
				parent: this.$tree,
				label: label,
				root_value: bom_no,
				expandable: true,
				args: { doctype: "BOM" },
				method: DEFINITION_METHOD,
				get_label: (node) =>
					frappe.utils.escape_html(node.is_root ? node.label : node.data.title || node.label),
				on_render: (node) => this.render_qty_pill(node),
			});
		});
	}

	render_actual_tree() {
		const bom_no = this.filters.get_value("bom_no");
		this.$actual.empty();

		if (!bom_no) {
			return this.placeholder(this.$actual, __("Select a BOM to load actual consumption."));
		}

		const args = { doctype: "BOM", company: this.filters.get_value("company") || undefined };

		this.root_label(bom_no).then((label) => {
			this.$actual.empty();
			this.actual_tree = new frappe.ui.Tree({
				parent: this.$actual,
				label: label,
				root_value: bom_no,
				expandable: true,
				args: args,
				method: ACTUAL_METHOD,
				get_label: (node) =>
					frappe.utils.escape_html(node.is_root ? node.label : node.data.title || node.label),
				on_render: (node) => this.render_actual_pill(node),
			});
		});
	}

	render_qty_pill(node) {
		if (node.is_root || !node.data || node.data.qty == null) {
			return;
		}
		const qty = format_number(node.data.qty);
		const uom = node.data.uom || "";
		$(`
			<div class="pill small pull-right" style="
				background-color: var(--bg-white);
				color: var(--text-on-gray);
				border: 1px solid var(--bg-gray);
				margin-right: var(--margin-lg);
				font-weight: 450;
				font-variant-numeric: tabular-nums;
			">
				<span>${qty} ${__(uom)}</span>
			</div>
		`).insertBefore(node.$ul);
	}

	render_actual_pill(node) {
		if (node.is_root || !node.data || !node.data.status) {
			return;
		}
		const d = node.data;
		const color = STATUS_COLORS[d.status] || "";
		const is_match = d.status === "Match";
		const dev = flt(d.deviation_qty);
		const dev_str = `${dev > 0 ? "+" : ""}${format_number(dev)}`;

		const $pill = $(`
			<div class="pull-right" style="margin-right:var(--margin-lg); display:inline-flex;
				gap:var(--margin-sm); align-items:center; ${is_match ? "opacity:0.5;" : ""}">
				<span class="text-muted small" style="font-variant-numeric:tabular-nums; min-width:72px; text-align:right;">
					${format_number(d.net_consumed_qty)} / ${format_number(d.required_qty)}</span>
				${this.variance_bar(d)}
				<span class="small" style="color:var(--text-on-${color}); font-variant-numeric:tabular-nums; min-width:36px; text-align:right;">${dev_str}</span>
				<span class="indicator-pill ${color}">${STATUS_SHORT[d.status] || frappe.utils.escape_html(d.status)}</span>
			</div>
		`).insertBefore(node.$ul);

		// Mute matching rows so deviations carry the contrast.
		if (is_match) {
			node.$tree_link.css("opacity", 0.6);
		}
		return $pill;
	}

	// Fixed-width track where the midline = "as planned". Fill up to the midline is consumption
	// within plan; anything past the midline is overage, drawn in red. Shortfall reads as the gap
	// before the midline. Items added (no plan) are a full red bar.
	variance_bar(d) {
		const R = flt(d.required_qty);
		const C = flt(d.net_consumed_qty);
		const track = `position:relative; width:72px; height:8px; border-radius:3px; background:var(--gray-200);`;
		const tick = `<div style="position:absolute; left:50%; top:-1px; height:10px; width:1px; background:var(--gray-500);"></div>`;

		if (R <= 0) {
			return `<div style="${track}">
				<div style="position:absolute; left:0; top:0; height:100%; width:100%; border-radius:3px; background:var(--red-500);"></div>
			</div>`;
		}

		const fill_pct = Math.max(0, Math.min(C / (2 * R), 1)) * 100;
		const over_pct = Math.max(0, fill_pct - 50);
		const over = over_pct
			? `<div style="position:absolute; left:50%; top:0; height:100%; width:${over_pct}%; background:var(--red-500);"></div>`
			: "";
		return `<div style="${track}">
			<div style="position:absolute; left:0; top:0; height:100%; width:${fill_pct}%; border-radius:3px 0 0 3px; background:var(--gray-500);"></div>
			${over}${tick}
		</div>`;
	}

	placeholder($el, text) {
		$el.html(`<div class="text-muted" style="padding:var(--padding-lg) 0;">${text}</div>`);
	}
};
