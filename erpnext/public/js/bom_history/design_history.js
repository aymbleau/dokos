import { render_change_status, render_link, render_timeline } from "./timeline";

export class DesignHistoryView {
	constructor(frm, wrapper) {
		this.frm = frm;
		this.$wrapper = $(wrapper);
		this.filter = null;
		this.$wrapper.on("click", "[data-design-filter]", (event) => {
			this.filter = $(event.currentTarget).attr("data-design-filter") || null;
			this.render();
		});
	}

	async refresh() {
		if (this.frm.is_new()) {
			this.$wrapper.empty();
			return;
		}

		const { message } = await frappe.call({
			method: "erpnext.manufacturing.bom_history.api.get_design_history",
			args: { bom_creator: this.frm.doc.name },
		});
		this.history = message;
		this.render();
	}

	render() {
		const { revisions, events } = this.history;
		const shown = this.filter ? events.filter((event) => event.design === this.filter) : events;

		this.$wrapper.html(`<div class="bom-history-design">
			<section class="bom-history-revisions" aria-labelledby="bom-history-revisions-title">
				<div class="dk-sh"><h4 class="dk-sh__title" id="bom-history-revisions-title">${__(
					"Design Revisions"
				)}</h4></div>
				${revisions.map((revision) => this.get_revision_card(revision)).join("")}
			</section>
			<section class="bom-history-journal" aria-labelledby="bom-history-journal-title">
				<div class="dk-sh">
					<h4 class="dk-sh__title" id="bom-history-journal-title">${__("Change Log")}</h4>
					<div class="dk-sh__actions">${this.get_filters(revisions)}</div>
				</div>
				${render_timeline(shown)}
			</section>
		</div>`);
	}

	get_revision_card(revision) {
		const is_current = revision.name === this.frm.doc.name;
		const boms = revision.boms
			.map((bom) => `${render_link("BOM", bom.name)}${bom.is_default ? ` · ${__("default")}` : ""}`)
			.join("<br>");

		return `<article class="dk-card ${is_current ? "dk-card--selected" : ""}">
			<div class="dk-card__body">
				<div class="bom-history-child-head">
					<strong>${__("Revision {0}", [revision.revision])}</strong>
					${erpnext.dokos.ui.pill.html({ status: revision.status })}
				</div>
				<span>${render_link("BOM Creator", revision.name)}${is_current ? ` · ${__("this design")}` : ""}</span>
				<span class="dk-muted">${boms || __("No BOM created")}</span>
				${this.get_change_link(revision.change)}
			</div>
		</article>`;
	}

	get_change_link(change) {
		if (!change) return "";
		return `<div class="bom-history-child-head">
			${render_link("BOM Engineering Change", change.name)}
			${render_change_status(change.status)}
		</div>`;
	}

	get_filters(revisions) {
		if (revisions.length < 2) return "";

		const button = (label, design) => {
			const pressed = (design || null) === this.filter;
			return `<button type="button" class="btn btn-xs ${pressed ? "btn-primary" : "btn-default"}"
				aria-pressed="${pressed}" data-design-filter="${frappe.utils.escape_html(design || "")}">
				${frappe.utils.escape_html(label)}</button>`;
		};

		return `<div class="bom-history-filters" role="group" aria-label="${frappe.utils.escape_html(
			__("Filter by revision")
		)}">
			${button(__("All"), "")}
			${revisions.map((revision) => button(__("Rev. {0}", [revision.revision]), revision.name)).join("")}
		</div>`;
	}
}
