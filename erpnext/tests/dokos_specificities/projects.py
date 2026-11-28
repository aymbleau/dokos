# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — projects.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import types
from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosProjectTasksFromSalesOrder(ERPNextTestSuite):
	"""@dokos: Project.create_tasks_from_sales_order() populates a project created from a
	Sales Order with one Task per SO item, when Selling Settings
	``create_tasks_from_sales_order`` is enabled. This is a Dokos-specific feature (added by
	chdecultot in 1eea396f12 — itself a *restore* after an earlier upstream merge had already
	dropped it once). Upstream PR #55897 rewrote Project.after_insert to extract
	link_with_sales_order() and once again dropped the task-creation block (it carries no
	@dokos marker because it predates the tagging convention). This guards that the feature
	survives, decoupled from the back-link guard so tasks are still created when the SO is
	already linked to another project."""

	def _project(self):
		return types.SimpleNamespace(
			sales_order="SO-DOKOS-0001",
			name="PROJ-DOKOS-0001",
			priority="Medium",
			expected_start_date="2026-01-01",
		)

	def test_tasks_are_created_from_sales_order_items(self):
		from erpnext.projects.doctype.project import project as prjmod

		so = types.SimpleNamespace(
			items=[
				types.SimpleNamespace(item_name="Widget", description="A widget", delivery_date="2026-01-10"),
				types.SimpleNamespace(item_name="Gadget", description="A gadget", delivery_date="2026-01-20"),
			]
		)
		created = []

		class _FakeTask:
			def __init__(self, payload):
				self.payload = payload

			def insert(self):
				created.append(self.payload)

		def fake_get_doc(arg, *args, **kwargs):
			return so if arg == "Sales Order" else _FakeTask(arg)

		with patch.object(prjmod.frappe.db, "get_single_value", return_value=1), patch.object(
			prjmod.frappe, "get_doc", side_effect=fake_get_doc
		):
			prjmod.Project.create_tasks_from_sales_order(self._project())

		self.assertEqual(len(created), 2, "one Task must be created per Sales Order item")
		self.assertTrue(all(t["doctype"] == "Task" for t in created))
		self.assertEqual({t["subject"] for t in created}, {"Widget", "Gadget"})
		self.assertTrue(all(t["project"] == "PROJ-DOKOS-0001" for t in created))

	def test_no_tasks_when_setting_disabled(self):
		from erpnext.projects.doctype.project import project as prjmod

		with patch.object(prjmod.frappe.db, "get_single_value", return_value=0), patch.object(
			prjmod.frappe, "get_doc"
		) as get_doc:
			prjmod.Project.create_tasks_from_sales_order(self._project())
			get_doc.assert_not_called()


class TestDokosTaskFromTemplateKeepsDuration(ERPNextTestSuite):
	"""PR #69182 took create_task_from_template with -Xtheirs and dropped the fork's duration= kwarg."""

	def test_task_from_template_copies_duration(self):
		from erpnext.projects.doctype.project.project import Project

		project = frappe.new_doc("Project")
		project.name = "_Test Dokos Template Project"
		template_task = frappe._dict(
			name="TASK-TPL", subject="Template", duration=4, expected_time=8, is_milestone=1
		)
		captured = {}

		def fake_get_doc(*args, **kwargs):
			captured.update(kwargs)
			return types.SimpleNamespace(insert=lambda: None)

		with (
			patch.object(Project, "calculate_start_date", return_value=None),
			patch.object(Project, "calculate_end_date", return_value=None),
			patch("frappe.get_doc", side_effect=fake_get_doc),
		):
			project.create_task_from_template(template_task)

		self.assertEqual(captured.get("duration"), 4)
		self.assertEqual(captured.get("expected_time"), 8)
		self.assertEqual(captured.get("is_milestone"), 1)


class TestDokosProjectTypeFromSalesOrder(ERPNextTestSuite):
	"""@dokos: a Project made from a Sales Order takes the default Project Type, where upstream
	hard-codes "External". Upstream PR #61087 dropped the runtime test as redundant; the
	mapper source guard alone does not prove the default type reaches the project."""

	def test_project_from_sales_order_takes_the_default_project_type(self):
		from erpnext.selling.doctype.sales_order.mapper import make_project
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		if not frappe.db.exists("Project Type", "_Test Dokos Default Type"):
			frappe.get_doc({"doctype": "Project Type", "project_type": "_Test Dokos Default Type"}).insert()
		# saving a default Project Type clears the flag on the others
		project_type = frappe.get_doc("Project Type", "_Test Dokos Default Type")
		project_type.is_default = 1
		project_type.save()
		frappe.db.delete("Project Type", "External")

		project = make_project(make_sales_order().name)
		project.insert()

		self.assertEqual(project.project_type, "_Test Dokos Default Type")


class TestDokosTimesheetTimeLogs(ERPNextTestSuite):
	"""@dokos: timesheet.get_time_logs / get_timesheet_details are the whitelisted backends
	for the dokos calendar -> timesheet feature. get_time_logs builds its query with
	Coalesce/IfNull (overlap window on Timesheet Detail); get_timesheet_details fills the
	calendar day buckets with add_to_date. Both names came in via two module-level imports
	(the @dokos-tagged ``from frappe.query_builder.functions import Coalesce, IfNull  # @dokos``
	and ``from frappe.utils import add_to_date, ...``).

	The Projects postgres query-builder port (PR #56142) rewrote both import lines for the
	newly-ported queries (-> ``Concat, Date, Round`` and ``flt, get_datetime, getdate``),
	dropping Coalesce/IfNull (+ the @dokos marker) and add_to_date while every call site
	stayed in place -> NameError on every calendar -> timesheet call (mode A: dropped
	import, live call site).

	Recurrence: the Coalesce-not-bitwise-OR portal fix (PR #56233, commit fcf4a592c6) again
	collapsed the multi-line query-builder import to one line and re-dropped IfNull (and
	add_to_date from frappe.utils) -- same mode A drop, same live call sites. Restored with
	the marker; both call sites now also carry an inline ``# @dokos:`` note on the imports.

	Recurrence 2: the task/project access check port (PR #65707) was cherry-picked with
	-Xtheirs and replaced the whole import block with upstream's one-liners, dropping IfNull,
	add_days, add_to_date, formatdate, get_first_day_of_week and _get_leaves. The last four
	are only reached by warn_time_on_leave and find_ts_for_time_log, so the module-level
	guard below checks every fork import directly.

	Recurrence 3: the task completed-on port (PR #69632) was cherry-picked with -Xtheirs and
	collapsed both import blocks to upstream's one-liners again, dropping IfNull, add_days,
	add_to_date, formatdate and get_first_day_of_week.

	Recurrence 4: the start-date exchange rate port (PR #69398) did the same -Xtheirs
	import-block swap and dropped the same names again.

	Recurrence 5: the missing exchange rate port (PR #69399, MR !16252) did the same -Xtheirs
	import-block swap and dropped the same names again."""

	def test_fork_imports_are_bound(self):
		from erpnext.projects.doctype.timesheet import timesheet

		for name in (
			"IfNull",
			"add_days",
			"add_to_date",
			"formatdate",
			"get_first_day_of_week",
			"_get_leaves",
		):
			self.assertTrue(hasattr(timesheet, name), f"timesheet.py no longer imports {name}")

	def test_get_time_logs_runs(self):
		# Execution guard: with no matching timesheets the query is still built & run, so a
		# dangling Coalesce/IfNull reference raises NameError right here. Returns a list.
		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		result = get_time_logs(start="2026-01-01 00:00:00", end="2026-01-02 00:00:00")
		self.assertIsInstance(result, list)

	def test_get_timesheet_details_runs(self):
		# Execution guard: the day-bucket loop calls add_to_date, so a dropped import raises
		# NameError here. range="today" gives a one-day window that exercises the loop.
		from erpnext.projects.doctype.timesheet.timesheet import get_timesheet_details

		result = get_timesheet_details(range="today")
		self.assertIsInstance(result, dict)

	# @dokos: get_time_logs used to ignore its ``filters`` and skip permission checks, so the
	# PM view "Log Time" calendar showed every employee's logs to everyone.
	def _make_logs_for_two_employees(self):
		from erpnext.projects.doctype.timesheet.test_timesheet import make_timesheet
		from erpnext.setup.doctype.employee.test_employee import make_employee

		emp1 = make_employee("dokos-tl-emp1@example.com", company="_Test Company")
		emp2 = make_employee("dokos-tl-emp2@example.com", company="_Test Company")
		ts1 = make_timesheet(emp1, simulate=True, do_not_submit=True)
		ts2 = make_timesheet(emp2, simulate=True, do_not_submit=True)
		return emp1, emp2, ts1, ts2

	def _window(self, *timesheets):
		from frappe.utils import add_days, getdate

		dates = [getdate(tl.from_time) for ts in timesheets for tl in ts.time_logs]
		return f"{add_days(min(dates), -1)} 00:00:00", f"{add_days(max(dates), 1)} 23:59:59"

	def test_get_time_logs_applies_employee_filter(self):
		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		emp1, emp2, ts1, ts2 = self._make_logs_for_two_employees()
		start, end = self._window(ts1, ts2)

		unfiltered = {r.parent for r in get_time_logs(start, end)}
		self.assertTrue({ts1.name, ts2.name} <= unfiltered)

		# list-style filter, as sent by eventSources.js (JSON string over the wire)
		filtered = get_time_logs(start, end, frappe.as_json([["Timesheet", "employee", "=", emp1]]))
		self.assertIn(ts1.name, {r.parent for r in filtered})
		self.assertEqual({r.employee for r in filtered}, {emp1})

		# 3-element and dict forms, plus a Timesheet Detail field
		self.assertEqual(
			{r.employee for r in get_time_logs(start, end, [["employee", "in", [emp2]]])}, {emp2}
		)
		self.assertEqual(
			get_time_logs(
				start, end, {"employee": emp1, "activity_type": "_Test Activity Type That Doesnt Exist"}
			),
			[],
		)

		# the returned field set is what the JS relies on
		row = next(r for r in filtered if r.parent == ts1.name)
		for key in (
			"parent",
			"docstatus",
			"name",
			"from_time",
			"to_time",
			"hours",
			"activity_type",
			"project",
			"task",
			"description",
			"employee",
		):
			self.assertIn(key, row)

	def test_get_time_logs_refuses_unknown_filters(self):
		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		with self.assertRaises(frappe.ValidationError):
			get_time_logs("2026-01-01", "2026-01-02", [["Timesheet", "owner", "=", "x"]])
		with self.assertRaises(frappe.ValidationError):
			get_time_logs("2026-01-01", "2026-01-02", [["Timesheet", "employee", ">", "x"]])

	def test_get_time_logs_hides_other_employees_logs(self):
		# A plain Employee user is restricted to their own Employee by User Permission, so
		# they must not see another employee's time logs, even without any filter.
		from frappe.permissions import add_user_permission

		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		emp1, emp2, ts1, ts2 = self._make_logs_for_two_employees()
		start, end = self._window(ts1, ts2)
		user = "dokos-tl-emp1@example.com"
		if not frappe.db.exists("User Permission", {"user": user, "allow": "Employee", "for_value": emp1}):
			add_user_permission("Employee", emp1, user, ignore_permissions=True)
		frappe.get_doc("User", user).add_roles("Employee")

		with self.set_user(user):
			parents = {r.parent for r in get_time_logs(start, end)}

		self.assertIn(ts1.name, parents)
		self.assertNotIn(ts2.name, parents)

	def test_get_time_logs_requires_timesheet_read_permission(self):
		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		with self.set_user("Guest"), self.assertRaises(frappe.PermissionError):
			get_time_logs("2026-01-01 00:00:00", "2026-01-02 00:00:00")


class TestDokosProjectPortalTemplates(ERPNextTestSuite):
	"""@dokos: the project portal templates (project_row / project_timesheets) are
	dokos-customized and carry no ``@dokos`` source marker (Jinja templates are a
	marker-less clobber hotspot, like DocType JSON and patches.txt).

	Upstream PR #56269 ("escape user image url") is a *one-line* security fix: it only
	appends the Jinja ``| e`` filter to the user image ``src``. The dokos port of that PR
	instead re-imported the whole upstream template for these two files, silently
	clobbering dokos specificities:
	  - project_row: the ``status != "Cancelled"`` portal filter (upstream shows only
	    ``status == "Open"``), the expected start/end dates column (upstream shows the
	    modified date), and the ``_("Link")`` i18n wrapper (upstream hardcodes "Link").
	  - project_timesheets: the ``_("Link")`` and ``_(timesheet.status)`` i18n wrappers
	    (upstream drops both — matters for the FR market).

	Upstream PR #58273 ("escape assigned user full name in project portal row templates")
	hit the exact same clobber again: a *four-line* fix appending ``| e`` to
	``user_details.full_name`` was ported by re-importing the whole upstream file (whose
	pre-image already carried the unported #56269-era restructuring), dropping the same
	dokos specificities a second time.

	Upstream PR #58286 ("escape project name and task subject in project portal templates")
	hit the exact same clobber a third time on project_row.html: a small
	``doc.project_name | e`` addition was ported by re-importing the whole current-upstream
	file, again reverting the dokos structure. It also touches project_tasks.html
	(``task.subject | e``, a clean minimal diff, not a clobber).

	These tests enforce the invariant: the dokos behaviour stays, AND all security escapes
	are present. Same clobber pattern as project_upstream_port_doctype_clobber."""

	def _read(self, relpath: str) -> str:
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), relpath)
		with open(path) as f:
			return f.read()

	def test_project_row_keeps_dokos_specificities_and_escapes_image(self):
		content = self._read("templates/includes/projects/project_row.html")
		# security fix from upstream PR #56269 must be present
		self.assertIn("user_details.user_image | e", content, "user image src not escaped (PR #56269)")
		# security fix from upstream PR #58273 must be present
		self.assertIn(
			"user_details.full_name | e", content, "assigned user full_name not escaped (PR #58273)"
		)
		# security fix from upstream PR #58286
		self.assertIn("doc.project_name | e", content, "project name not escaped (PR #58286)")
		# dokos portal filter: all non-cancelled projects, not only Open
		self.assertIn('doc.status!="Cancelled"', content, "@dokos non-Cancelled portal filter clobbered")
		self.assertNotIn(
			'doc.status == "Open"', content, "upstream 'Open'-only filter re-imported over dokos"
		)
		# dokos expected-dates column + i18n Link
		self.assertIn("project-expected-dates", content, "@dokos expected-dates column clobbered")
		self.assertIn('{{ _("Link") }}', content, "@dokos i18n _() wrapper on Link dropped")

	def test_project_timesheets_keeps_i18n_and_escapes_image(self):
		content = self._read("templates/includes/projects/project_timesheets.html")
		self.assertIn("user_details.user_image | e", content, "user image src not escaped (PR #56269)")
		self.assertIn(
			"user_details.full_name | e", content, "assigned user full_name not escaped (PR #58273)"
		)
		self.assertIn('{{ _("Link") }}', content, "@dokos i18n _() wrapper on Link dropped")
		self.assertIn("_(timesheet.status)", content, "@dokos i18n _() wrapper on timesheet status dropped")

	def test_project_tasks_escapes_subject(self):
		# clean minimal upstream diff (PR #58286), no dokos customization in this file
		content = self._read("templates/includes/projects/project_tasks.html")
		self.assertIn("task.subject | e", content, "task subject not escaped (PR #58286)")


class TestDokosPlanningFields(ERPNextTestSuite):
	"""@dokos: the Project Management view planning redesign (Plan / Assign / Log Time)
	relies on two fields added by Dokos:
	  - ``Activity Type.color`` — colours the plan chips; Activity Type is an *upstream*
	    DocType, so an upstream JSON re-export would silently drop the field (DocType JSON
	    is a marker-less clobber hotspot);
	  - ``Task Assignment.activity_type`` — the activity carried by an assignment (dokos-owned
	    DocType), used for chips, capacity load and the weekly time grid;
	  - ``Project Type.health_active_days`` / ``health_idle_days`` — the delays of the derived
	    project health (erpnext.projects.project_health), on an *upstream* DocType."""

	def test_activity_type_has_color(self):
		self.assertTrue(frappe.get_meta("Activity Type").has_field("color"))

	def test_task_assignment_has_activity_type(self):
		field = frappe.get_meta("Task Assignment").get_field("activity_type")
		self.assertIsNotNone(field)
		self.assertEqual(field.options, "Activity Type")

	def test_project_type_has_health_delays(self):
		meta = frappe.get_meta("Project Type")
		for fieldname in ("health_active_days", "health_idle_days"):
			with self.subTest(fieldname=fieldname):
				self.assertEqual(meta.get_field(fieldname).fieldtype, "Int")


class TestDokosWeeklyTimesheetBucketing(ERPNextTestSuite):
	"""@dokos: timesheet.find_ts_for_time_log only reuses a draft Timesheet whose dates lie in
	the week of the new time log, so ``add_time_log`` keeps one draft Timesheet per employee
	and per week (the PM view "Log Time" weekly grid is built on that). Upstream appends every
	time log to the first draft Timesheet of the employee, whatever its dates: an upstream
	re-sync of find_ts_for_time_log would silently drop the week filter."""

	def test_time_logs_of_two_weeks_land_in_two_timesheets(self):
		from erpnext.projects.doctype.task_assignment.test_task_assignment import ensure_activity_type
		from erpnext.projects.doctype.timesheet.timesheet import add_time_log
		from erpnext.setup.doctype.employee.test_employee import make_employee

		employee = make_employee("dokos-weekly-ts@example.com", company="_Test Company")
		activity_type = ensure_activity_type("_Test Dokos Weekly Activity")
		names = [
			add_time_log(
				frappe._dict(
					employee=employee,
					activity_type=activity_type,
					hours=1,
					from_time=f"{day} 09:00:00",
				)
			)
			for day in ("2027-05-04", "2027-05-11")  # two Tuesdays, one week apart
		]
		self.assertNotEqual(names[0], names[1], "time logs of two weeks share one draft Timesheet")
		self.assertEqual(frappe.db.get_value("Timesheet", names[0], "docstatus"), 0)
		self.assertEqual(frappe.db.get_value("Timesheet", names[1], "docstatus"), 0)


class TestDokosPMViewEndpoints(ERPNextTestSuite):
	"""@dokos: the Project Management view (erpnext/public/js/projects/pm) calls a set of
	dokos-only whitelisted endpoints in erpnext.projects.project_management and
	erpnext.projects.capacity. A renamed or un-whitelisted endpoint breaks the Plan and Log
	Time modes only at runtime, in the browser."""

	ENDPOINTS = (
		"erpnext.projects.project_management.get_plan",
		"erpnext.projects.project_management.create_task_quick",
		"erpnext.projects.project_management.create_project_with_plan",
		"erpnext.projects.project_management.assign_task_to_employees",
		"erpnext.projects.project_management.get_week",
		"erpnext.projects.project_management.save_week",
		"erpnext.projects.project_management.submit_week",
		"erpnext.projects.project_management.cancel_week",
		"erpnext.projects.capacity.get_availability",
		"erpnext.projects.project_health.get_projects_health",
		"erpnext.projects.project_management.get_portfolio",
		"erpnext.projects.doctype.project_status_update.project_status_update.get_projects_status",
		"erpnext.projects.doctype.project_status_update.project_status_update.set_project_status",
	)

	def test_endpoints_are_whitelisted(self):
		for path in self.ENDPOINTS:
			with self.subTest(path=path):
				self.assertIn(frappe.get_attr(path), frappe.whitelisted, f"{path} is not whitelisted")


class TestDokosProjectFormUXPort(ERPNextTestSuite):
	"""@dokos: upstream PR #59586 ("Project UX cleanup") reworked the Project form. Dokos
	already had a ``tasks_tab`` / ``tasks_html`` pair, which hosts the dokos project task
	manager (``project.bundle.js``). Upstream added a field with the same name for its own
	embedded Task list. The port kept upstream's ``refresh`` and so:
	  - dropped the ``setup_project_ui`` / ``render_financial_cards`` triggers (both
	    ``// @dokos``) and the ``show_dashboard`` trigger (timesheet activity summary;
	    upstream deleted that method long ago, dokos kept it). The handlers stayed in
	    place with nothing calling them;
	  - rendered upstream's embedded list into ``tasks_html`` instead of the task manager.
	It also opened the duplicated project with a lookup by ``project_name``, which upstream
	makes unique and dokos does not, and dropped ``in_preview`` from customer and
	expected_end_date (``show_preview_popup`` is a dokos setting)."""

	def _project_js(self) -> str:
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "projects/doctype/project/project.js")
		with open(path) as f:
			return f.read()

	def _refresh_body(self) -> str:
		source = self._project_js()
		start = source.index("\trefresh: function (frm) {")
		return source[start : source.index("\n\t},", start)]

	def test_refresh_triggers_dokos_panels(self):
		body = self._refresh_body()
		for handler in ("show_dashboard", "setup_project_ui", "render_financial_cards"):
			with self.subTest(handler=handler):
				self.assertIn(f'frm.trigger("{handler}")', body)

	def test_tasks_html_is_not_taken_by_upstream_task_list(self):
		source = self._project_js()
		self.assertIn("erpnext.ui.project_task_manager", source)
		# upstream's Budgets tab uses an EmbeddedList on budgets_html, which is fine; the Tasks
		# list (re-added by PR #63053) must not come back into tasks_html
		for upstream_handler in ("load_tasks_tab", "render_tasks", "frm.tasks_list"):
			with self.subTest(handler=upstream_handler):
				self.assertNotIn(upstream_handler, source)

	def test_every_frm_events_call_has_a_handler(self):
		# PR #64077 (Overview as a Vue island) brought back upstream's Task list, which calls
		# open_task / assign_task that dokos never had, and its Overview "New Task" action needs
		# create_task, which the dokos form had lost
		import re

		source = self._project_js()
		called = set(re.findall(r"frm\.events\.(\w+)\(", source))
		defined = set(re.findall(r"^\t(\w+)(?:: (?:async )?function)? ?\(", source, re.MULTILINE))
		self.assertIn("create_task", called)
		self.assertEqual(called - defined, set())

	def test_duplicate_opens_the_project_created_by_the_server(self):
		from erpnext.projects.doctype.project import project as prjmod

		class _FakeProject(types.SimpleNamespace):
			def insert(self):
				# the naming series names the project, whatever name the copy carried
				self.name = "PROJ-DOKOS-0002"

			def db_set(self, *args):
				pass

		new_project = _FakeProject()
		with (
			patch.object(prjmod.frappe, "has_permission"),
			patch.object(prjmod.frappe, "copy_doc", return_value=new_project),
			patch.object(prjmod.frappe, "get_all", return_value=[]),
		):
			name = prjmod.create_duplicate_project(
				{"name": "PROJ-DOKOS-0001", "project_name": "Dokos"}, "Dokos copy"
			)

		self.assertEqual(name, "PROJ-DOKOS-0002")
		self.assertNotIn("project_name: values.project_name }", self._project_js())

	def test_preview_popup_fields(self):
		# read the shipped JSON, not the site's synced meta, so an unmigrated site can't hide a drop
		doctype = frappe.get_file_json(
			frappe.get_app_path("erpnext", "projects/doctype/project/project.json")
		)
		fields = {df["fieldname"]: df for df in doctype["fields"]}
		self.assertTrue(doctype.get("show_preview_popup"))
		for fieldname in ("customer", "expected_end_date"):
			with self.subTest(fieldname=fieldname):
				self.assertTrue(fields[fieldname].get("in_preview"))


class TestDokosProjectCostingPort(ERPNextTestSuite):
	"""@dokos: upstream PR #63053 ("Projects costing tab", MR !14404) moved the cost queries to
	``costing/queries.py`` and replaced the Financial Information tab with a Vue dashboard. The
	port took upstream's side of the conflicts and so:
	  - dropped ``COST_TYPES`` while ``Project.get_cost_by_type()`` still loops on it, so every
	    Project form load raised NameError (``onload`` calls it);
	  - dropped ``calculate_expected_margin()`` from ``update_sales_amount()``, so the expected
	    margin stopped following the sales amount;
	  - dropped ``cost_estimate_section`` / ``cost_estimate`` / ``cost_by_type_html`` from the
	    field order (Frappe then puts them at the end of the last tab), and the JS helpers
	    ``render_cost_by_type`` / ``set_estimated_costing`` the form still calls;
	  - added a "Set estimate" dialog that writes ``estimated_costing``, which dokos recomputes
	    from the cost estimate rows on save."""

	def _project(self, **values):
		project = frappe.new_doc("Project")
		project.update({"name": "PROJ-DOKOS-GUARD", "company": "_Test Company", **values})
		return project

	def test_cost_by_type_runs_on_the_cost_estimate(self):
		project = self._project()
		project.append("cost_estimate", {"cost_type": "Materials", "estimated_amount": 600})
		cost = {row["cost_type"]: row for row in project.get_cost_by_type()}
		# cost types with nothing estimated, spent or ordered are left out
		self.assertEqual(set(cost), {"Materials"})
		self.assertEqual(cost["Materials"]["estimated_amount"], 600)

	def test_sales_amount_sets_the_expected_margin(self):
		from erpnext.projects.doctype.project import project as prjmod

		project = self._project(estimated_costing=600)
		with patch.object(prjmod.ProjectCostQueries, "sales_order_amount", return_value=1000):
			project.update_sales_amount()
		self.assertEqual(project.expected_margin, 400)
		self.assertEqual(project.expected_margin_percentage, 40)

	def test_cost_estimate_stays_in_the_financial_tab(self):
		import json
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "projects/doctype/project/project.json")
		with open(path) as f:
			field_order = json.load(f)["field_order"]
		tab = field_order.index("costing_tab")
		next_tab = field_order.index("budgets_tab") if "budgets_tab" in field_order else len(field_order)
		for fieldname in ("cost_estimate_section", "cost_estimate", "cost_by_type_html"):
			with self.subTest(fieldname=fieldname):
				self.assertIn(fieldname, field_order[tab:next_tab])

	def test_form_keeps_the_cost_estimate_helpers(self):
		source = TestDokosProjectFormUXPort._project_js(self)
		for helper in ("function render_cost_by_type(frm)", "function set_estimated_costing(frm)"):
			with self.subTest(helper=helper):
				self.assertIn(helper, source)
		start = source.index("\tset_estimate: function (frm) {")
		body = source[start : source.index("\n\t},", start)]
		self.assertIn('scroll_to_field("cost_estimate")', body)


class TestDokosTaskProgressMessageNotPythonFormat(ERPNextTestSuite):
	"""@dokos: Task.validate_progress raises a msgid without "%". Babel flags any msgid containing
	"% f" (e.g. "Progress % for ...") as python-format, and the catalog check then rejects a
	translation that drops the spec. Dokos reworded it to "Progress percentage ...". PR #59870
	widened the check to refuse negative progress and pasted upstream's "Progress % for a task
	must be between 0 and 100." back."""

	def test_progress_msgid_is_not_python_format(self):
		from babel.messages.catalog import Message

		from erpnext.projects.doctype.task import task as taskmod

		doc = types.SimpleNamespace(progress=-5, status="Open")
		with (
			patch.object(taskmod, "_", side_effect=lambda msg: msg),
			self.assertRaises(frappe.ValidationError) as cm,
		):
			taskmod.Task.validate_progress(doc)

		msgid = str(cm.exception)
		self.assertIn("between 0 and 100", msgid)
		self.assertFalse(Message(msgid).python_format, msgid)
