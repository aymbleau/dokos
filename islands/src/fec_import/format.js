// Display helpers that lean on desk when it is there.

const frappe = () => window.frappe;

export function date(value) {
	if (!value) return "";
	return frappe()?.datetime?.str_to_user?.(value) || value;
}

export function money(value, currency) {
	if (window.format_currency) return window.format_currency(value, currency);
	return new Intl.NumberFormat(undefined, { minimumFractionDigits: 2 }).format(value || 0);
}

export function number(value) {
	return new Intl.NumberFormat().format(value || 0);
}

export function file_name(url) {
	return (url || "").split("/").pop();
}

export function form_link(doctype, name) {
	return (
		frappe()?.utils?.get_form_link?.(doctype, name) ||
		`/desk/${doctype.toLowerCase().replace(/ /g, "-")}/${encodeURIComponent(name)}`
	);
}
