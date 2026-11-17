// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.provide("erpnext.projects");

frappe.ui.form.on("Task", {
	setup: function (frm) {
		frm.add_fetch("type", "weight", "task_weight");
		frm.make_methods = {
			Timesheet: () =>
				frappe.model.open_mapped_doc({
					method: "erpnext.projects.doctype.task.task.make_timesheet",
					frm: frm,
				}),
		};
	},
	onload: function (frm) {
		frm.set_query("project", function () {
			return {
				query: "erpnext.controllers.queries.get_project_name",
			};
		});

		frm.set_query("task", "depends_on", function () {
			const filters = {
				name: ["!=", frm.doc.name],
			};
			if (frm.doc.project) filters["project"] = frm.doc.project;
			return {
				filters: filters,
			};
		});

		frm.set_query("parent_task", function () {
			let filters = {
				is_group: 1,
				name: ["!=", frm.doc.name],
			};
			if (frm.doc.project) filters["project"] = frm.doc.project;
			return {
				filters: filters,
			};
		});

		// @dokos
		frm.fields_dict.project.get_query = function () {
			return {
				query: "erpnext.projects.doctype.task.task.get_project",
			};
		};
	},

	is_group: function (frm) {
		if (frm.is_new()) return;

		frappe.call({
			method: "erpnext.projects.doctype.task.task.check_if_child_exists",
			args: {
				name: frm.doc.name,
			},
			callback: function (r) {
				if (r.message.length > 0) {
					let message = __(
						"Cannot convert Task to non-group because the following child Tasks exist: {0}.",
						[r.message.join(", ")]
					);
					frappe.msgprint(message);
					frm.reload_doc();
				}
			},
		});
	},

	refresh: function (frm) {
		// @dokos: Overdue and Template are set by the system, not picked by hand.
		erpnext.projects.set_task_status_options(frm);
	},

	validate: function (frm) {
		frm.doc.project && frappe.model.remove_from_locals("Project", frm.doc.project);
	},
});

// @dokos
const SYSTEM_TASK_STATUSES = ["Overdue", "Template"];
let all_task_statuses = null;

erpnext.projects.set_task_status_options = function (frm) {
	const df = frm.fields_dict.status && frm.fields_dict.status.df;
	if (!df) return;

	// set_df_property edits the shared field definition: remember the full list on first use.
	if (!all_task_statuses) all_task_statuses = (df.options || "").split("\n");

	// Keep the current value in the list, or the select would show it blank.
	const options = all_task_statuses.filter(
		(option) => !SYSTEM_TASK_STATUSES.includes(option) || option === frm.doc.status
	);
	frm.set_df_property("status", "options", options.join("\n"));
};
