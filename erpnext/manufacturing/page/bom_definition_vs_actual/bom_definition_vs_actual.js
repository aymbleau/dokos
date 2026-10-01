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

// @dokos: statuses resolve through the shared status map; "Added (not in BOM)" is not in it
// (the map knows "Added"), so it is aliased here.
const status_tone = (status) =>
	status === "Added (not in BOM)" ? "red" : erpnext.dokos.ui.status_theme(status);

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
		$(this.filters.wrapper).addClass("dk-card bom-dva-filters"); // @dokos
	}

	// @dokos: dk-card columns with dk-sh headers; layout lives in bom_definition_vs_actual.scss
	make_layout() {
		this.$summary = $(`<div class="bom-dva-summary"></div>`).appendTo(this.page.body);

		this.layout = $(`
			<div class="bom-dva-layout">
				<div class="bom-dva-col dk-card">
					<div class="bom-dva-head dk-sh">
						<span class="dk-sh__title">${__("Definition BOM", null, PANEL_CONTEXT)}</span>
					</div>
					<div class="bom-dva-tree"></div>
				</div>
				<div class="bom-dva-col dk-card">
					<div class="bom-dva-head dk-sh">
						<span class="dk-sh__title">${__("Actual Consumption", null, PANEL_CONTEXT)}</span>
						<span class="bom-dva-legend dk-legend dk-sh__actions">${this.legend_html()}</span>
					</div>
					<div class="bom-dva-actual"></div>
				</div>
			</div>
		`).appendTo(this.page.body);

		this.$tree = this.layout.find(".bom-dva-tree");
		this.$actual = this.layout.find(".bom-dva-actual");
		this.placeholder(this.$tree, __("Select a BOM to load the definition."));
		this.placeholder(this.$actual, __("Select a BOM to load actual consumption."));
	}

	// @dokos: dk-legend swatches coloured through the status map
	legend_html() {
		// Skip "Match" — the legend is about what to look for, not the non-events.
		return STATUS_ORDER.filter((s) => s !== "Match")
			.map(
				(status) =>
					`<span><span class="dk-swatch" data-tone="${status_tone(status)}"></span>${
						STATUS_SHORT[status]
					}</span>`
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

	// @dokos: dk-sh header + dk-stat tiles; colour on the value (over/added → red, under → amber)
	draw_summary(bom_no, data) {
		const counts = data.counts || {};
		const wo = data.work_orders || 0;
		const stats = ["Match", "Over-consumed", "Under-consumed", "Added (not in BOM)", "Not used"]
			.filter((s) => s !== "Added (not in BOM)" || counts[s])
			.map((s) => {
				const tone = status_tone(s);
				return {
					label: STATUS_SHORT[s],
					value: format_number(counts[s] || 0, null, 0),
					tone: counts[s] && ["red", "amber"].includes(tone) ? tone : null,
				};
			});

		this.$summary.empty().append(
			erpnext.dokos.ui.section_header({
				title: data.item_name || data.production_item || bom_no,
				meta: [data.production_item, bom_no, __("across {0} work orders", [wo])]
					.filter(Boolean)
					.join(" · "),
			}),
			erpnext.dokos.ui.stat_grid(stats)
		);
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

	// @dokos: façade pill
	render_qty_pill(node) {
		if (node.is_root || !node.data || node.data.qty == null) {
			return;
		}
		const qty = format_number(node.data.qty);
		const uom = node.data.uom || "";
		$(
			erpnext.dokos.ui.pill.html({
				label: `${qty} ${__(uom)}`,
				theme: "gray",
				css_class: "pull-right bom-dva-node-meta dk-num",
			})
		).insertBefore(node.$ul);
	}

	// @dokos: façade pill, tone classes instead of inline colours
	render_actual_pill(node) {
		if (node.is_root || !node.data || !node.data.status) {
			return;
		}
		const d = node.data;
		const tone = status_tone(d.status);
		const is_match = d.status === "Match";
		const dev = flt(d.deviation_qty);
		const dev_str = `${dev > 0 ? "+" : ""}${format_number(dev)}`;
		const ink = ["red", "amber", "green"].includes(tone) ? `dk-ink-${tone}` : "dk-muted";

		const $pill = $(`
			<div class="pull-right bom-dva-node-meta bom-dva-actual-meta ${is_match ? "is-match" : ""}">
				<span class="bom-dva-ratio dk-muted dk-num">
					${format_number(d.net_consumed_qty)} / ${format_number(d.required_qty)}</span>
				${this.variance_bar(d)}
				<span class="bom-dva-dev dk-num ${ink}">${dev_str}</span>
				${erpnext.dokos.ui.pill.html({
					label: STATUS_SHORT[d.status] || d.status,
					theme: tone,
				})}
			</div>
		`).insertBefore(node.$ul);

		// Mute matching rows so deviations carry the contrast.
		if (is_match) {
			node.$tree_link.addClass("bom-dva-muted");
		}
		return $pill;
	}

	// Fixed-width track where the midline = "as planned". Fill up to the midline is consumption
	// within plan; anything past the midline is overage, drawn in red. Shortfall reads as the gap
	// before the midline. Items added (no plan) are a full red bar.
	// @dokos: classes in bom_definition_vs_actual.scss; only the fill widths stay inline
	variance_bar(d) {
		const R = flt(d.required_qty);
		const C = flt(d.net_consumed_qty);

		if (R <= 0) {
			return `<div class="bom-dva-var" aria-hidden="true">
				<div class="bom-dva-var__added"></div>
			</div>`;
		}

		const fill_pct = Math.max(0, Math.min(C / (2 * R), 1)) * 100;
		const over_pct = Math.max(0, fill_pct - 50);
		const over = over_pct ? `<div class="bom-dva-var__over" style="width: ${over_pct}%"></div>` : "";
		return `<div class="bom-dva-var" aria-hidden="true">
			<div class="bom-dva-var__fill" style="width: ${fill_pct}%"></div>
			${over}<div class="bom-dva-var__tick"></div>
		</div>`;
	}

	// @dokos: Espresso empty state
	placeholder($el, text) {
		$el.empty().append(
			erpnext.dokos.ui.empty_state({ icon: "list-tree", title: text, css_class: "bom-dva-empty" })
		);
	}
};
