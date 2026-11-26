// What the page's parts share: the API and how a run, a status and a time look.

export const API = "erpnext.regional.france.integrations.api";

const frappe = window.frappe;
const __ = window.__;

/** A call to the integrations API. The server's own message shows when it refuses. */
export function call(method, args) {
	return frappe.xcall(`${API}.${method}`, args, "POST");
}

/** Log statuses, as the activity list and the cards show them. */
export const RUN_TONES = {
	Success: "green",
	Partial: "amber",
	Failed: "red",
	"To Review": "amber",
};

/** Provider states, as the tab badge and the header show them. */
export const STATES = {
	connected: { label: __("Connected"), theme: "green" },
	disabled: { label: __("Disabled"), theme: "gray" },
	error: { label: __("Connection failed"), theme: "red" },
	not_configured: { label: __("Not set up"), theme: "gray" },
};

/** "Today 20:54", or the date in the user's format and the time. */
export function when(value) {
	if (!value) return "";
	const [date, time = ""] = String(value).split(" ");
	const hour = time.slice(0, 5);
	if (date === frappe.datetime.get_today()) return __("Today {0}", [hour]);
	return `${frappe.datetime.str_to_user(date)} ${hour}`.trim();
}

/** A document's Desk link, so it also opens in a new tab. */
export function doc_url(doctype, name) {
	return frappe.utils.get_form_link(doctype, name);
}

/** Opens an action's Desk route: ["List", doctype, filters] and the like. */
export function open_route(route) {
	frappe.set_route(...route);
}
