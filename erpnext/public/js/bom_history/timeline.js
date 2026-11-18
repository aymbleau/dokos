const escape = (value) => frappe.utils.escape_html(value ?? "");

const KIND_THEMES = { change: "blue", workflow: "amber", bom: "green", failed: "red" };

export function render_timeline(events) {
	if (!events.length) {
		return `<p class="dk-muted bom-history-empty">${escape(__("No changes recorded yet."))}</p>`;
	}

	return `<div class="dk-timeline bom-history-timeline">${events.map(render_event).join("")}</div>`;
}

export function render_link(doctype, name, label) {
	if (!name) return "";
	const url = frappe.utils.get_form_link(doctype, name);
	return `<a href="${url}">${escape(label || name)}</a>`;
}

export function render_pill(label, theme) {
	return erpnext.dokos.ui.pill.html({ label, theme });
}

const CHANGE_THEMES = {
	Open: "amber",
	Approved: "blue",
	"BOM Created": "blue",
	"Rolled Out": "green",
	Failed: "red",
	Cancelled: "gray",
};

export function render_change_status(status) {
	return render_pill(__(status), CHANGE_THEMES[status] || "gray");
}

function render_event(event) {
	const reference = render_link(event.reference_doctype, event.reference_name);
	const user = event.user ? escape(frappe.user.full_name(event.user)) : "";
	const meta = [user, reference].filter(Boolean).join(" · ");

	return `<div class="dk-tl">
		<span class="dk-tl__dot" data-tone="${KIND_THEMES[event.kind] || "blue"}"></span>
		<div class="bom-history-body">
			<span class="bom-history-title">${escape(event.title)}</span>
			${event.detail ? `<span>${escape(event.detail)}</span>` : ""}
			${meta ? `<span class="dk-muted">${meta}</span>` : ""}
		</div>
		<span class="dk-tl__time">${escape(frappe.datetime.str_to_user(event.timestamp))}</span>
	</div>`;
}
