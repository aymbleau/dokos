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
		container.className = "procedure-hierarchy-section";

		const current_type = this.get_current_type();

		// Create header
		const header = this.create_header();
		container.appendChild(header);

		// Create type selector
		const typeSelector = this.create_type_selector(current_type);
		container.appendChild(typeSelector);

		// Add conditional sections based on type
		if (current_type === "child") {
			const parentSection = this.create_parent_selector();
			container.appendChild(parentSection);
		}

		if (current_type === "group") {
			const childrenSection = this.create_children_preview();
			container.appendChild(childrenSection);
		}

		this.wrapper.appendChild(container);

		// Setup event listeners
		this.setup_type_selector_events(typeSelector);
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
		const header = document.createElement("div");
		header.className = "hierarchy-header";
		header.innerHTML = `<h6 class="hierarchy-title">${__("Procedure Hierarchy")}</h6>`;
		return header;
	}

	create_type_selector(current_type) {
		const typeSelector = document.createElement("div");
		typeSelector.className = "hierarchy-type-selector";

		const types = [
			{
				value: "standalone",
				icon: "file-text",
				label: __("Standalone"),
				description: __("Independent procedure"),
			},
			{
				value: "child",
				icon: "corner-down-right",
				label: __("Sub-Procedure"),
				description: __("Part of another procedure"),
			},
			{
				value: "group",
				icon: "folder",
				label: __("Group"),
				description: __("Contains sub-procedures"),
			},
		];

		types.forEach((type) => {
			const option = document.createElement("div");
			option.className = `hierarchy-type-option ${current_type === type.value ? "active" : ""}`;
			option.dataset.type = type.value;
			option.innerHTML = `
				<div class="type-icon">
					<svg class="icon icon-md">
						<use href="#icon-${type.icon}"></use>
					</svg>
				</div>
				<div class="type-content">
					<div class="type-label">${type.label}</div>
					<div class="type-description">${type.description}</div>
				</div>
			`;
			typeSelector.appendChild(option);
		});

		return typeSelector;
	}

	create_parent_selector() {
		const section = document.createElement("div");
		section.className = "parent-selector-section";

		// If parent is already selected, show read-only view with modify button
		if (this.frm.doc.parent_quality_procedure) {
			section.innerHTML = `
				<div class="parent-selector-header">
					<label class="parent-selector-label">${__("Parent Procedure")}</label>
					<button class="btn btn-xs btn-secondary btn-modify-parent">
						<svg class="icon icon-xs"><use href="#icon-edit"></use></svg>
						<span>${__("Modify")}</span>
					</button>
				</div>
				<div class="hierarchy-breadcrumb">
					<a href="#" class="breadcrumb-link" data-procedure="${this.frm.doc.parent_quality_procedure}">
						<svg class="icon icon-xs"><use href="#icon-folder"></use></svg>
						<span>${frappe.utils.escape_html(this.frm.doc.parent_quality_procedure)}</span>
					</a>
					<svg class="icon icon-xs breadcrumb-separator"><use href="#icon-chevron-right"></use></svg>
					<span class="current-procedure">${frappe.utils.escape_html(
						this.frm.doc.quality_procedure_name || this.frm.doc.name
					)}</span>
				</div>
			`;

			// Add event listeners
			setTimeout(() => {
				const modifyBtn = section.querySelector(".btn-modify-parent");
				if (modifyBtn) {
					modifyBtn.addEventListener("click", (e) => {
						e.preventDefault();
						this.modify_parent();
					});
				}

				const breadcrumbLink = section.querySelector(".breadcrumb-link");
				if (breadcrumbLink) {
					breadcrumbLink.addEventListener("click", (e) => {
						e.preventDefault();
						const procedure = breadcrumbLink.dataset.procedure;
						frappe.set_route("Form", "Quality Procedure", procedure);
					});
				}
			}, 0);
		} else {
			// No parent selected - show selector
			section.innerHTML = `
				<div class="parent-selector-header">
					<label class="parent-selector-label">${__("Parent Procedure")}</label>
				</div>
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

	create_children_preview() {
		const section = document.createElement("div");
		section.className = "children-preview-section";

		section.innerHTML = `
			<div class="children-preview-header">
				<label class="children-preview-label">${__("Sub-Procedures")}</label>
				<span class="children-count-badge">
					<svg class="icon icon-xs"><use href="#icon-loader"></use></svg>
					<span>${__("Loading...")}</span>
				</span>
			</div>
			<div class="children-list"></div>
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
		const countBadge = section.querySelector(".children-count-badge");
		const childrenList = section.querySelector(".children-list");

		countBadge.innerHTML = `
			<svg class="icon icon-xs"><use href="#icon-file-text"></use></svg>
			<span>${children.length} ${children.length === 1 ? __("procedure") : __("procedures")}</span>
		`;

		if (children.length === 0) {
			childrenList.innerHTML = `
				<div class="children-empty-state">
					<svg class="icon icon-lg"><use href="#icon-folder"></use></svg>
					<p class="empty-text">${__("No sub-procedures yet")}</p>
					<p class="empty-hint">${__("Create sub-procedures and link them to this group")}</p>
				</div>
			`;
		} else {
			const list = document.createElement("ul");
			list.className = "children-items";

			children.forEach((child) => {
				const item = document.createElement("li");
				item.className = "child-item";
				item.innerHTML = `
					<div class="child-info">
						<svg class="icon icon-sm"><use href="#icon-file-text"></use></svg>
						<span class="child-name">${frappe.utils.escape_html(child.quality_procedure_name || child.name)}</span>
					</div>
					<button class="btn btn-xs btn-secondary btn-view-child" data-name="${child.name}">
						<svg class="icon icon-xs"><use href="#icon-external-link"></use></svg>
						<span>${__("View")}</span>
					</button>
				`;
				list.appendChild(item);
			});

			childrenList.appendChild(list);

			// Add event listeners for view buttons
			list.querySelectorAll(".btn-view-child").forEach((btn) => {
				btn.addEventListener("click", (e) => {
					e.preventDefault();
					const name = btn.dataset.name;
					frappe.set_route("Form", "Quality Procedure", name);
				});
			});
		}
	}

	setup_type_selector_events(typeSelector) {
		typeSelector.querySelectorAll(".hierarchy-type-option").forEach((option) => {
			option.addEventListener("click", (e) => {
				// Prevent any default behavior and event bubbling
				e.preventDefault();
				e.stopPropagation();

				const selectedType = option.dataset.type;

				// Get current type before changes
				const current_type = this.get_current_type();

				// Don't do anything if already selected
				if (current_type === selectedType) {
					return;
				}

				// Remove active class from all options
				typeSelector.querySelectorAll(".hierarchy-type-option").forEach((opt) => {
					opt.classList.remove("active");
				});

				// Add active class to selected option
				option.classList.add("active");

				// Update the document based on selected type
				this.update_type(selectedType);

				// Re-render the section after a short delay to allow field updates
				setTimeout(() => {
					this.render(selectedType);
				}, 150);
			});
		});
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

	render_builder() {
		const container = document.createElement("div");
		container.className = "quality-procedure-section";

		const header = document.createElement("div");
		header.className = "section-header";
		header.innerHTML = `
			<div class="section-title-group">
				<h5 class="section-title">${__("Processes")}</h5>
			</div>
			<div class="procedure-actions">
				<button class="btn btn-sm btn-primary btn-add-step">
					<svg class="icon icon-xs">
						<use href="#icon-add"></use>
					</svg>
					<span>${__("Add Process")}</span>
				</button>
			</div>
		`;

		const builderContent = document.createElement("div");
		builderContent.className = "procedure-builder";

		const list = document.createElement("div");
		list.className = "procedure-steps";
		list.id = "steps-sortable";

		const processes = this.frm.doc.processes || [];

		if (processes.length === 0) {
			const emptyMsg = document.createElement("div");
			emptyMsg.className = "empty-state";
			emptyMsg.innerHTML = `
				<div class="empty-state-icon">
					<svg class="icon icon-xl">
						<use href="#icon-list"></use>
					</svg>
				</div>
				<p class="empty-state-text">${__("No processes added yet")}</p>
				<p class="empty-state-hint">${__("Click 'Add Process' to begin building your procedure")}</p>
			`;
			list.appendChild(emptyMsg);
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
		const row = document.createElement("div");
		row.className = "procedure-step";
		row.draggable = true;
		row.dataset.name = process.name || `temp_${index}`;

		row.innerHTML = `
			<div class="step-drag-handle">
				<svg class="icon icon-sm">
					<use href="#icon-drag"></use>
				</svg>
			</div>
			<div class="step-content">
				<div class="step-main">
					<div class="step-index">${index + 1}</div>
					<div class="step-description">${process.process_description || __("No description")}</div>
				</div>
				${
					process.procedure
						? `
					<div class="step-linked-procedure">
						<svg class="icon icon-xs">
							<use href="#icon-link"></use>
						</svg>
						<span>${frappe.utils.escape_html(process.procedure)}</span>
					</div>
				`
						: ""
				}
			</div>
			<div class="step-actions">
				<button class="btn btn-icon btn-xs btn-edit" title="${__("Edit")}">
					<svg class="icon icon-sm">
						<use href="#icon-edit"></use>
					</svg>
				</button>
				<button class="btn btn-icon btn-xs btn-delete" title="${__("Delete")}">
					<svg class="icon icon-sm">
						<use href="#icon-delete"></use>
					</svg>
				</button>
			</div>
		`;

		row.querySelector(".btn-edit").addEventListener("click", () => this.open_step_editor(process));
		row.querySelector(".btn-delete").addEventListener("click", () => this.delete_step(process));

		const linkedProcedure = row.querySelector(".step-linked-procedure");
		if (linkedProcedure) {
			linkedProcedure.addEventListener("click", (e) => {
				e.stopPropagation();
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
