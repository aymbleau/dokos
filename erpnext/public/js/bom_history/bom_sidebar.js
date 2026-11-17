import { render_change_status, render_link, render_pill, render_timeline } from "./timeline";

const SIDEBAR_EVENTS = 5;
const SIDEBAR_CHANGES = 3;

export class BOMSidebarHistory {
	constructor(frm) {
		this.frm = frm;
	}

	async refresh() {
		const $sidebar = this.frm.sidebar?.sidebar;
		if (!$sidebar || this.frm.is_new()) return;

		const { message } = await frappe.call({
			method: "erpnext.manufacturing.bom_history.api.get_bom_history",
			args: { bom: this.frm.doc.name },
		});
		this.render($sidebar, message);
	}

	render($sidebar, { events, child_boms, changes }) {
		$sidebar.find(".bom-history-section").remove();
		const $anchor = $sidebar.find(".sidebar-meta-details");
		$(this.get_history_section(events)).insertAfter($anchor);
		if (changes.length) {
			$(this.get_change_section(changes)).insertAfter($anchor);
		}
		if (child_boms.length) {
			$(this.get_child_section(child_boms)).insertAfter($anchor);
		}
	}

	get_child_section(child_boms) {
		const rows = child_boms.map((row) => this.get_child_row(row)).join("");
		return `<section class="sidebar-section border-bottom bom-history-section">
			<div class="dk-sh"><span class="dk-sh__title">${__("Sub-assembly BOMs")}</span></div>
			<ul class="bom-history-children">${rows}</ul>
		</section>`;
	}

	get_change_section(changes) {
		const rows = changes
			.slice(0, SIDEBAR_CHANGES)
			.map(
				(change) => `<li>
					<div class="bom-history-child-head">
						${render_link("BOM Engineering Change", change.name, change.title || change.name)}
						${render_change_status(change.status)}
					</div>
				</li>`
			)
			.join("");
		const all = `<a href="/app/bom-engineering-change?item=${encodeURIComponent(this.frm.doc.item)}">${__(
			"All changes of this item"
		)}</a>`;

		return `<section class="sidebar-section border-bottom bom-history-section">
			<div class="dk-sh"><span class="dk-sh__title">${__("Engineering Changes")}</span></div>
			<ul class="bom-history-children">${rows}</ul>
			${changes.length > SIDEBAR_CHANGES ? all : ""}
		</section>`;
	}

	get_child_row(row) {
		const status = row.outdated
			? render_pill(__("Newer BOM: {0}", [row.default_bom]), "amber")
			: render_pill(
					row.is_default ? __("Default") : __("Not default"),
					row.is_default ? "green" : "gray"
			  );
		const revision = row.revision ? ` · ${__("rev. {0}", [row.revision])}` : "";
		const bom = row.readable ? render_link("BOM", row.bom) : frappe.utils.escape_html(row.bom);

		return `<li style="--bom-level: ${row.level}">
			<div class="bom-history-child-head">${bom}${status}</div>
			<span class="dk-muted">${frappe.utils.escape_html(
				`${row.item_name || row.item_code} · ×${format_number(row.qty)}`
			)}${revision}</span>
		</li>`;
	}

	get_history_section(events) {
		const more =
			events.length > SIDEBAR_EVENTS
				? `<span class="dk-muted">${__("{0} older changes", [events.length - SIDEBAR_EVENTS])}</span>`
				: "";
		return `<section class="sidebar-section border-bottom bom-history-section">
			<div class="dk-sh"><span class="dk-sh__title">${__("Change History")}</span></div>
			${render_timeline(events.slice(0, SIDEBAR_EVENTS))}
			${more}
		</section>`;
	}
}
