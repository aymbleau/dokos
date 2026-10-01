// Copyright (c) 2018, Frappe and contributors
// For license information, please see license.txt

frappe.ui.form.on("Quality Procedure", {
	refresh: function (frm) {
		if (!frm.is_new()) {
			// Initialize the hierarchy editor
			frm.hierarchy_editor = new HierarchyEditor(frm);
			frm.hierarchy_editor.render();

			// Initialize the procedure editor
			frm.procedure_editor = new ProcedureEditor(frm);
			frm.procedure_editor.render();
		}

		frm.set_query("procedure", "processes", (frm) => {
			const filters = frm.parent_quality_procedure
				? [frm.parent_quality_procedure, frm.name]
				: [frm.name];
			return {
				filters: {
					name:
						frm.parent_quality_procedure == null
							? ["!=", frm.name]
							: ["not in", [frm.name, frm.parent_quality_procedure]],
				},
			};
		});
		frm.set_query("parent_quality_procedure", function () {
			return {
				filters: {
					is_group: 1,
					name: ["!=", frm.doc.name],
				},
			};
		});
	},
});

/**
 * Class-based Hierarchy Editor
 */
// @dokos: one dk-card — header with the type as a segmented control, then either the breadcrumb
// (parent › … › current) or the sub-procedures as outline pills. `qp-*` classes are layout only.
class HierarchyEditor {
	constructor(frm) {
		this.frm = frm;
		this.wrapper = frm.fields_dict.hierarchy_html.wrapper;
		this.selected_type = null;
	}

	render(selectedType = null) {
		this.selected_type = selectedType;
		this.wrapper.innerHTML = "";

		const container = document.createElement("div");
		container.className = "dk-card qp-hierarchy";

		const body = document.createElement("div");
		body.className = "dk-card__body";
		container.appendChild(body);

		const current_type = this.get_current_type();

		// Create header (title + type selector)
		const header = this.create_header();
		header.querySelector(".dk-sh__actions").appendChild(this.create_type_selector(current_type));
		body.appendChild(header);

		// Add conditional sections based on type
		if (current_type === "child") {
			const parentSection = this.create_parent_selector();
			body.appendChild(parentSection);
		}

		if (current_type === "group") {
			const childrenSection = this.create_children_preview();
			body.appendChild(childrenSection);
		}

		if (current_type === "standalone") {
			const hint = document.createElement("div");
			hint.className = "dk-muted";
			hint.textContent = __("Independent procedure");
			body.appendChild(hint);
		}

		this.wrapper.appendChild(container);
	}

	get_current_type() {
		// Determine current type
		// Priority: is_group flag first, then check if we have a parent set
		let current_type = "standalone";
		if (this.frm.doc.is_group === 1) {
			current_type = "group";
		} else if (this.frm.doc.parent_quality_procedure || this.selected_type === "child") {
			current_type = "child";
		}
		return current_type;
	}

	create_header() {
		return erpnext.dokos.ui.section_header({ title: __("Procedure Hierarchy") })[0];
	}

	// @dokos: the three types are one choice → Espresso segmented control (was three shadowed cards)
	create_type_selector(current_type) {
		const types = [
			{
				value: "standalone",
				icon_left: "file-text",
				label: __("Standalone"),
				title: __("Independent procedure"),
			},
			{
				value: "child",
				icon_left: "corner-down-right",
				label: __("Sub-Procedure"),
				title: __("Part of another procedure"),
			},
			{
				value: "group",
				icon_left: "folder",
				label: __("Group"),
				title: __("Contains sub-procedures"),
			},
		];

		const $selector = erpnext.dokos.ui.tab_buttons({
			options: types,
			value: current_type,
			label: __("Procedure Hierarchy"),
			css_class: "qp-type-selector hierarchy-type-selector",
			on_change: (selectedType) => this.select_type(selectedType),
		});

		return $selector[0];
	}

	// @dokos: link to a procedure form — a real <a> (middle-click, copy link), routed in-app on click
	procedure_link(name, label, css_class = "") {
		const escape = frappe.utils.escape_html;
		return `<a class="qp-crumb ${css_class}" href="${escape(
			frappe.utils.get_form_link("Quality Procedure", name)
		)}" data-procedure="${escape(name)}">${escape(label || name)}</a>`;
	}

	bind_procedure_links(section) {
		section.querySelectorAll("[data-procedure]").forEach((link) => {
			link.addEventListener("click", (e) => {
				if (e.ctrlKey || e.metaKey || e.shiftKey) return;
				e.preventDefault();
				frappe.set_route("Form", "Quality Procedure", link.dataset.procedure);
			});
		});
	}

	breadcrumb_html(ancestors) {
		const separator = `<span class="qp-crumb-sep">${frappe.utils.icon("chevron-right", "xs")}</span>`;
		const crumbs = ancestors.map((a) =>
			this.procedure_link(a.name, a.quality_procedure_name, "breadcrumb-link")
		);
		crumbs.push(
			`<span class="qp-crumb qp-crumb--current" aria-current="page">${frappe.utils.escape_html(
				this.frm.doc.quality_procedure_name || this.frm.doc.name
			)}</span>`
		);
		return crumbs.join(separator);
	}

	// @dokos: the whole ancestor chain (nested set), parent first shown immediately
	load_ancestors(section) {
		const parent = this.frm.doc.parent_quality_procedure;
		frappe.db
			.get_value("Quality Procedure", parent, ["lft", "rgt"])
			.then(({ message }) => {
				if (!message || message.lft == null) return;
				return frappe.db.get_list("Quality Procedure", {
					filters: [
						["lft", "<=", message.lft],
						["rgt", ">=", message.rgt],
					],
					fields: ["name", "quality_procedure_name"],
					order_by: "lft asc",
					limit: 50,
				});
			})
			.then((ancestors) => {
				// the parent may have changed while loading
				if (!ancestors?.length || this.frm.doc.parent_quality_procedure !== parent) return;
				const trail = section.querySelector(".hierarchy-breadcrumb");
				if (!trail) return;
				trail.innerHTML = this.breadcrumb_html(ancestors);
				this.bind_procedure_links(trail);
			});
	}

	create_parent_selector() {
		const section = document.createElement("div");
		section.className = "qp-block parent-selector-section";

		// If parent is already selected, show read-only view with modify button
		if (this.frm.doc.parent_quality_procedure) {
			section.innerHTML = `
				<div class="dk-sh">
					<span class="dk-overline">${__("Parent Procedure")}</span>
					<span class="dk-sh__actions">${erpnext.dokos.ui.button.html({
						label: __("Modify"),
						icon: "pencil",
						variant: "ghost",
						size: "xs",
						css_class: "btn-modify-parent",
					})}</span>
				</div>
				<nav class="qp-breadcrumb hierarchy-breadcrumb" aria-label="${__("Procedure Hierarchy")}">
					${this.breadcrumb_html([
						{
							name: this.frm.doc.parent_quality_procedure,
							quality_procedure_name: this.frm.doc.parent_quality_procedure,
						},
					])}
				</nav>
			`;

			section.querySelector(".btn-modify-parent").addEventListener("click", (e) => {
				e.preventDefault();
				this.modify_parent();
			});
			this.bind_procedure_links(section);
			this.load_ancestors(section);
		} else {
			// No parent selected - show selector
			section.innerHTML = `
				<span class="dk-overline">${__("Parent Procedure")}</span>
				<div class="parent-selector-field"></div>
			`;

			// Create the link field
			setTimeout(() => {
				const fieldWrapper = section.querySelector(".parent-selector-field");
				const linkField = frappe.ui.form.make_control({
					parent: fieldWrapper,
					df: {
						fieldtype: "Link",
						options: "Quality Procedure",
						fieldname: "parent_quality_procedure",
						placeholder: __("Select parent procedure..."),
						get_query: () => {
							return {
								filters: {
									is_group: 1,
									name: ["!=", this.frm.doc.name],
								},
							};
						},
						onchange: () => {
							const value = linkField.get_value();
							this.frm.set_value("parent_quality_procedure", value);
							if (value) {
								// Re-render to show breadcrumb view
								setTimeout(() => {
									this.render();
								}, 100);
							}
						},
					},
					only_input: false,
				});
				linkField.set_value(this.frm.doc.parent_quality_procedure);
				linkField.refresh();
			}, 0);
		}

		return section;
	}

	// @dokos: sub-procedures as outline pills with a count pill; skeleton while loading
	create_children_preview() {
		const ui = erpnext.dokos.ui;
		const section = document.createElement("div");
		section.className = "qp-block children-preview-section";

		section.innerHTML = `
			<div class="dk-sh">
				<span class="dk-overline">${__("Sub-Procedures")}</span>
				<span class="children-count-badge">${ui.skeleton.html({ width: "24px", height: "16px" })}</span>
			</div>
			<div class="qp-children children-list" aria-busy="true">
				${ui.skeleton.html({ width: "120px", height: "20px" })}
				${ui.skeleton.html({ width: "96px", height: "20px" })}
			</div>
		`;

		// Fetch children
		frappe.call({
			method: "frappe.client.get_list",
			args: {
				doctype: "Quality Procedure",
				filters: {
					parent_quality_procedure: this.frm.doc.name,
				},
				fields: ["name", "quality_procedure_name", "modified"],
				order_by: "modified desc",
			},
			callback: (r) => {
				this.render_children_list(section, r.message || []);
			},
		});

		return section;
	}

	render_children_list(section, children) {
		const ui = erpnext.dokos.ui;
		const countBadge = section.querySelector(".children-count-badge");
		const childrenList = section.querySelector(".children-list");

		countBadge.innerHTML = ui.pill.html({ label: String(children.length), theme: "gray" });
		childrenList.removeAttribute("aria-busy");
		childrenList.innerHTML = "";

		if (children.length === 0) {
			childrenList.appendChild(
				ui.empty_state({
					icon: "folder",
					title: __("No sub-procedures yet"),
					description: __("Create sub-procedures and link them to this group"),
					css_class: "qp-empty",
				})[0]
			);
		} else {
			childrenList.innerHTML = children
				.map(
					(child) =>
						`<a class="qp-child btn-view-child" href="${frappe.utils.escape_html(
							frappe.utils.get_form_link("Quality Procedure", child.name)
						)}" data-name="${frappe.utils.escape_html(child.name)}">${ui.pill.html({
							label: child.quality_procedure_name || child.name,
							icon: "file-text",
							variant: "outline",
						})}</a>`
				)
				.join("");

			// Add event listeners for view links (in-app routing; modifier-click opens a tab)
			childrenList.querySelectorAll(".btn-view-child").forEach((btn) => {
				btn.addEventListener("click", (e) => {
					if (e.ctrlKey || e.metaKey || e.shiftKey) return;
					e.preventDefault();
					const name = btn.dataset.name;
					frappe.set_route("Form", "Quality Procedure", name);
				});
			});
		}
	}

	// @dokos: was the click handler of the three type cards; now the segmented control's on_change
	select_type(selectedType) {
		// Get current type before changes
		const current_type = this.get_current_type();

		// Don't do anything if already selected
		if (current_type === selectedType) {
			return;
		}

		// Update the document based on selected type
		this.update_type(selectedType);

		// Re-render the section after a short delay to allow field updates
		setTimeout(() => {
			this.render(selectedType);
		}, 150);
	}

	update_type(selectedType) {
		switch (selectedType) {
			case "standalone":
				this.frm.set_value("is_group", 0);
				this.frm.set_value("parent_quality_procedure", "");
				break;
			case "child":
				this.frm.set_value("is_group", 0);
				// Don't clear parent_quality_procedure - let user set it
				break;
			case "group":
				this.frm.set_value("is_group", 1);
				this.frm.set_value("parent_quality_procedure", "");
				break;
		}
	}

	modify_parent() {
		// Clear the parent and re-render to show selector
		this.frm.set_value("parent_quality_procedure", "");
		setTimeout(() => {
			this.render("child");
		}, 100);
	}
}

/**
 * Class-based Procedure Builder
 */
class ProcedureEditor {
	constructor(frm) {
		this.frm = frm;
		this.wrapper = frm.fields_dict.procedure_html.wrapper;
	}

	render() {
		this.wrapper.innerHTML = "";
		this.render_builder();
	}

	// @dokos: processes as an ordered list inside one dk-card (was a shadowed builder box)
	render_builder() {
		const ui = erpnext.dokos.ui;
		const container = document.createElement("div");
		container.className = "qp-section";

		const header = ui.section_header({
			title: __("Processes"),
			actions: ui.button.html({
				label: __("Add Process"),
				icon: "plus",
				css_class: "btn-add-step",
			}),
		})[0];

		const builderContent = document.createElement("div");
		builderContent.className = "dk-card qp-procedure";

		const list = document.createElement("ol");
		list.className = "qp-steps procedure-steps";
		list.id = "steps-sortable";

		const processes = this.frm.doc.processes || [];

		if (processes.length === 0) {
			builderContent.appendChild(
				ui.empty_state({
					icon: "list",
					title: __("No processes added yet"),
					description: __("List the processes in the order they are carried out."),
					css_class: "qp-empty",
				})[0]
			);
		} else {
			processes
				.sort((a, b) => a.idx - b.idx)
				.forEach((p, i) => {
					const row = this.create_step_row(p, i);
					list.appendChild(row);
				});
		}

		builderContent.appendChild(list);
		container.appendChild(header);
		container.appendChild(builderContent);
		this.wrapper.appendChild(container);
		this.setup_events(header, list);
	}

	create_step_row(process, index) {
		const ui = erpnext.dokos.ui;
		const row = document.createElement("li");
		row.className = "qp-step procedure-step";
		row.draggable = true;
		row.dataset.name = process.name || `temp_${index}`;

		// @dokos: process_description is a Text Editor field (sanitised HTML)
		row.innerHTML = `
			<span class="qp-step__handle step-drag-handle">${frappe.utils.icon("grip-vertical", "sm")}</span>
			<span class="qp-step__index dk-num">${index + 1}</span>
			<div class="qp-step__content">
				<div class="qp-step__description">${process.process_description || __("No description")}</div>
				${
					process.procedure
						? `<a class="qp-child step-linked-procedure" href="${frappe.utils.escape_html(
								frappe.utils.get_form_link("Quality Procedure", process.procedure)
						  )}">${ui.pill.html({
								label: process.procedure,
								icon: "link",
								variant: "outline",
						  })}</a>`
						: ""
				}
			</div>
			<span class="qp-step__actions step-actions">
				${ui.button.html({
					icon: "pencil",
					variant: "ghost",
					size: "xs",
					title: __("Edit"),
					css_class: "btn-edit",
				})}
				${ui.button.html({
					icon: "trash-2",
					variant: "ghost",
					size: "xs",
					title: __("Delete"),
					css_class: "btn-delete",
				})}
			</span>
		`;

		row.querySelector(".btn-edit").addEventListener("click", () => this.open_step_editor(process));
		row.querySelector(".btn-delete").addEventListener("click", () => this.delete_step(process));

		const linkedProcedure = row.querySelector(".step-linked-procedure");
		if (linkedProcedure) {
			linkedProcedure.addEventListener("click", (e) => {
				e.stopPropagation();
				if (e.ctrlKey || e.metaKey || e.shiftKey) return;
				e.preventDefault();
				frappe.set_route("Form", "Quality Procedure", process.procedure);
			});
		}

		return row;
	}

	add_step() {
		const new_step = this.frm.add_child("processes");
		this.open_step_editor(new_step, true);
	}

	open_step_editor(process, is_new = false) {
		const d = new frappe.ui.Dialog({
			title: is_new ? __("New Process") : __("Edit Process"),
			fields: [
				{
					label: __("Description"),
					fieldname: "process_description",
					fieldtype: "Text Editor",
					reqd: 1,
					default: process.process_description,
				},
				{
					label: __("Sub Procedure"),
					fieldname: "procedure",
					fieldtype: "Link",
					options: "Quality Procedure",
					default: process.procedure,
					get_query: () => {
						const filters = [this.frm.doc.name];
						if (this.frm.doc.parent_quality_procedure) {
							filters.push(this.frm.doc.parent_quality_procedure);
						}
						return {
							filters: {
								name: ["not in", filters],
							},
						};
					},
				},
			],
			primary_action_label: is_new ? __("Add Process") : __("Update"),
			primary_action: (values) => {
				Object.assign(process, values);
				this.frm.refresh_field("processes");
				this.frm.dirty();
				this.render();
				d.hide();
			},
		});

		d.show();
	}

	delete_step(process) {
		frappe.confirm(__("Remove this process?"), () => {
			const processes = this.frm.doc.processes || [];
			const index = processes.findIndex((p) => p.name === process.name || p.idx === process.idx);
			if (index > -1) {
				processes.splice(index, 1);
				processes.forEach((p, i) => {
					p.idx = i + 1;
				});
				this.frm.refresh_field("processes");
				this.frm.dirty();
				this.render();
			}
		});
	}

	setup_events(header, list) {
		header.querySelector(".btn-add-step").addEventListener("click", () => this.add_step());

		let draggedItem = null;

		list.addEventListener("dragstart", (e) => {
			if (e.target.classList.contains("procedure-step")) {
				draggedItem = e.target;
				e.target.classList.add("is-dragging");
			}
		});

		list.addEventListener("dragend", (e) => {
			if (e.target.classList.contains("procedure-step")) {
				e.target.classList.remove("is-dragging");
				const rows = [...list.querySelectorAll(".procedure-step")];

				if (!this.frm.doc.processes) return;

				const new_processes = rows
					.map((row, i) => {
						const process = this.frm.doc.processes.find(
							(p) =>
								(p.name || `temp_${this.frm.doc.processes.indexOf(p)}`) === row.dataset.name
						);
						if (process) process.idx = i + 1;
						return process;
					})
					.filter((p) => p !== undefined);

				this.frm.doc.processes = new_processes;
				this.frm.refresh_field("processes");
				this.frm.dirty();
				this.render();
			}
		});

		list.addEventListener("dragover", (e) => {
			e.preventDefault();
			const afterElement = this.getDragAfterElement(list, e.clientY);
			if (draggedItem) {
				if (afterElement == null) {
					list.appendChild(draggedItem);
				} else {
					list.insertBefore(draggedItem, afterElement);
				}
			}
		});
	}

	getDragAfterElement(container, y) {
		const draggableElements = [...container.querySelectorAll(".procedure-step:not(.is-dragging)")];
		return draggableElements.reduce(
			(closest, child) => {
				const box = child.getBoundingClientRect();
				const offset = y - box.top - box.height / 2;
				if (offset < 0 && offset > closest.offset) {
					return { offset: offset, element: child };
				} else {
					return closest;
				}
			},
			{ offset: Number.NEGATIVE_INFINITY }
		).element;
	}
}
