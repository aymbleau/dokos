// Pure helpers of the FEC import tab: no Vue, no frappe, so node --test can load them.

const STATUS_THEMES = {
	Draft: "gray",
	Queued: "gray",
	"In Progress": "blue",
	Completed: "green",
	"Partially Completed": "amber",
	Failed: "red",
	Pending: "gray",
	Error: "red",
};

export const status_theme = (status) => STATUS_THEMES[status] || "gray";

export const is_running = (status) => status === "Queued" || status === "In Progress";

export function percent(current, total) {
	if (!total) return 0;
	return Math.min(100, Math.max(0, Math.floor((current * 100) / total)));
}

// The step whose action comes next: the first that is not done.
export function next_step(steps) {
	const step = steps.find((step) => !step.done && !step.locked);
	return step ? step.key : null;
}
