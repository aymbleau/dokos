// quality_goal.js

frappe.ui.form.on("Quality Goal", {
	refresh: function (frm) {
		render_objective_cards(frm);

		// Initialize the class-based editor
		frm.procedure_editor = new ProcedureEditor(frm);
		frm.procedure_editor.render();
	},

	before_save: async function (frm) {
		// Only trigger background save if the procedure builder was actually modified
		if (frm.procedure_editor && frm.procedure_editor.is_dirty) {
			await frm.procedure_editor.sync_to_db();
		}
	},
});

/**
 * Objective Management
 */
function render_objective_cards(frm) {
	const wrapper = frm.fields_dict.objectives_cards_html.wrapper;
	wrapper.innerHTML = "";

	const grid = document.createElement("div");
	grid.className = "objective-card-grid";

	const objectives = frm.doc.objectives || [];

	objectives.forEach((obj, idx) => {
		const card = document.createElement("div");
		card.className = "objective-card";
		card.innerHTML = `
			<div class="card-header-flex">
				<strong class="objective-title">${obj.objective || ""}</strong>
				<button class="btn btn-xs btn-outline-secondary edit-obj-btn" data-idx="${idx}">
					${__("Edit")}
				</button>
			</div>
			<div class="card-body-content">
				<span class="objective-badge">
					${obj.target || "0"} ${obj.uom || ""}
				</span>
			</div>
		`;
		grid.appendChild(card);
	});

	const addCard = document.createElement("div");
	addCard.className = "add-objective-card";
	addCard.innerHTML = `
		<i class="fa fa-plus-circle"></i>
		<div class="add-label">${__("Add New Objective")}</div>
	`;
	grid.appendChild(addCard);
	wrapper.appendChild(grid);

	grid.addEventListener("click", (e) => {
		const editBtn = e.target.closest(".edit-obj-btn");
		const addBtn = e.target.closest(".add-objective-card");

		if (editBtn) {
			const idx = editBtn.getAttribute("data-idx");
			const row = frm.doc.objectives[idx];
			open_objective_dialog(frm, row);
		}

		if (addBtn) {
			const new_row = frm.add_child("objectives");
			open_objective_dialog(frm, new_row);
		}
	});
}

function open_objective_dialog(frm, row) {
	const d = new frappe.ui.Dialog({
		title: __("Edit Objective"),
		fields: [
			{
				label: __("Objective"),
				fieldname: "objective",
				fieldtype: "Data",
				reqd: 1,
				default: row.objective,
			},
			{ fieldtype: "Column Break" },
			{ label: __("Target"), fieldname: "target", fieldtype: "Float", default: row.target },
			{ label: __("UOM"), fieldname: "uom", fieldtype: "Link", options: "UOM", default: row.uom },
		],
		primary_action_label: __("Save"),
		primary_action(values) {
			Object.assign(row, values);
			frm.refresh_field("objectives");
			render_objective_cards(frm);
			d.hide();
			frm.dirty();
		},
	});

	d.set_secondary_action_label(__("Delete"));
	d.set_secondary_action(() => {
		frappe.confirm(__("Are you sure you want to delete this objective?"), () => {
			const objectives = frm.doc.objectives || [];
			const index = objectives.findIndex((item) => item.name === row.name || item.idx === row.idx);

			if (index > -1) {
				objectives.splice(index, 1);
				objectives.forEach((item, i) => {
					item.idx = i + 1;
				});
				frm.refresh_field("objectives");
				render_objective_cards(frm);
				d.hide();
				frm.dirty();
			}
		});
	});

	const secondary_btn = d.get_secondary_btn();
	if (secondary_btn) {
		// Handle both jQuery and Vanilla wrappers
		const btn_el = secondary_btn.length ? secondary_btn[0] : secondary_btn;
		btn_el.classList.add("btn-danger", "btn-ghost");
	}

	d.show();
}

/**
 * Class-based Procedure Builder
 */
class ProcedureEditor {
	constructor(frm) {
		this.frm = frm;
		this.wrapper = frm.fields_dict.procedure_builder_html.wrapper;
		this.is_draft = !frm.doc.procedure;
		this.doc = null;
		this.is_dirty = false;
	}

	async load_doc() {
		if (this.doc) return this.doc;

		if (this.frm.doc.procedure) {
			return new Promise((resolve) => {
				frappe.model.with_doc("Quality Procedure", this.frm.doc.procedure, () => {
					this.doc = frappe.get_doc("Quality Procedure", this.frm.doc.procedure);
					resolve(this.doc);
				});
			});
		} else if (this.frm.temp_procedure) {
			this.doc = this.frm.temp_procedure;
			return this.doc;
		}
		return null;
	}

	render() {
		this.wrapper.innerHTML = "";
		this.load_doc().then((doc) => {
			if (!doc) {
				this.render_empty_state();
			} else {
				this.render_builder(doc);
			}
		});
	}

	render_empty_state() {
		const div = document.createElement("div");
		div.className = "procedure-empty-state-container";
		div.innerHTML = `
            <div class="empty-state-choices">
                <div class="choice-card btn-create-new">
                    <div class="icon-wrapper"><i class="fa fa-plus-circle fa-2x"></i></div>
                    <h5>${__("Create New")}</h5>
                    <p>${__("Design a bespoke procedure for this goal.")}</p>
                </div>
                <div class="choice-card btn-select-existing">
                    <div class="icon-wrapper"><i class="fa fa-search fa-2x"></i></div>
                    <h5>${__("Link Existing")}</h5>
                    <p>${__("Select a procedure from your library.")}</p>
                </div>
            </div>
        `;

		// Choice 1: Create New
		div.querySelector(".btn-create-new").addEventListener("click", () => {
			this.open_init_dialog();
		});

		// Choice 2: Select Existing
		div.querySelector(".btn-select-existing").addEventListener("click", () => {
			this.open_selection_dialog();
		});

		this.wrapper.appendChild(div);
	}

	/**
	 * Dialog to name and initialize a new Draft Procedure
	 */
	open_init_dialog() {
		const d = new frappe.ui.Dialog({
			title: __("New Procedure"),
			fields: [
				{
					label: __("Procedure Name"),
					fieldname: "procedure_name",
					fieldtype: "Data",
					reqd: 1,
					default: `${this.frm.doc.name || __("New")} Procedure`,
				},
			],
			primary_action_label: __("Initialize"),
			primary_action: (values) => {
				this.frm.temp_procedure = {
					doctype: "Quality Procedure",
					procedure_name: values.procedure_name,
					processes: [],
				};
				this.is_dirty = true;
				this.frm.dirty();
				this.render();
				d.hide();
			},
		});
		d.show();
	}

	/**
	 * Dialog to link an existing Quality Procedure
	 */
	open_selection_dialog() {
		const d = new frappe.ui.Dialog({
			title: __("Link Existing Procedure"),
			fields: [
				{
					label: __("Select Procedure"),
					fieldname: "procedure",
					fieldtype: "Link",
					options: "Quality Procedure",
					reqd: 1,
				},
			],
			primary_action_label: __("Link"),
			primary_action: (values) => {
				this.frm.set_value("procedure", values.procedure);
				this.is_dirty = false; // It's already in DB, just linked
				this.render();
				d.hide();
			},
		});
		d.show();
	}

	render_builder(doc) {
		const container = document.createElement("div");
		container.className = `procedure-builder-container ${this.is_draft ? "is-draft" : ""}`;

		container.innerHTML = `
			<div class="builder-header">
				<div class="proc-info">
					<span class="proc-name">${doc.quality_procedure_name || doc.name}</span>
				</div>
				<button class="btn btn-xs btn-primary btn-add-step">
					<i class="fa fa-plus"></i> ${__("Add Step")}
				</button>
			</div>
			<div class="builder-steps-list" id="steps-sortable"></div>
		`;

		const list = container.querySelector("#steps-sortable");
		const processes = doc.processes || [];

		processes
			.sort((a, b) => a.idx - b.idx)
			.forEach((p, i) => {
				const row = this.create_step_row(p, i);
				list.appendChild(row);
			});

		this.wrapper.appendChild(container);
		this.setup_events(container, doc);
	}

	create_step_row(process, index) {
		const row = document.createElement("div");
		row.className = "builder-step-row";
		row.draggable = true;
		row.dataset.name = process.name || `temp_${index}`;

		row.innerHTML = `
			<div class="drag-handle"><i class="fa fa-grip-vertical"></i></div>
			<div class="step-main-card">
				<div class="step-card-body">
					<div class="step-title-row">
						<span class="step-number">${index + 1}</span>
						<div class="step-desc">${process.process_description || __("No description")}</div>
						<div class="step-actions">
							<button class="btn btn-link-secondary btn-edit"><i class="fa fa-pencil-alt"></i></button>
							<button class="btn btn-link-danger btn-delete"><i class="fa fa-times"></i></button>
						</div>
					</div>
					${process.procedure ? `<div class="sub-proc-pill">${process.procedure}</div>` : ""}
				</div>
			</div>
		`;

		row.querySelector(".btn-edit").addEventListener("click", () => this.open_step_editor(process));
		row.querySelector(".btn-delete").addEventListener("click", () => this.delete_step(process));

		return row;
	}

	add_step() {
		const new_step = {
			process_description: "",
			idx: (this.doc.processes || []).length + 1,
		};
		this.open_step_editor(new_step, true);
	}

	open_step_editor(process, is_new = false) {
		const d = new frappe.ui.Dialog({
			title: is_new ? __("New Procedure Step") : __("Edit Step"),
			fields: [
				{
					label: __("Description"),
					fieldname: "process_description",
					fieldtype: "Small Text",
					reqd: 1,
					default: process.process_description,
				},
				{
					label: __("Linked Procedure"),
					fieldname: "procedure",
					fieldtype: "Link",
					options: "Quality Procedure",
					default: process.procedure,
				},
			],
			primary_action_label: is_new ? __("Add Step") : __("Update"),
			primary_action: (values) => {
				Object.assign(process, values);
				if (is_new) {
					if (!this.doc.processes) this.doc.processes = [];
					this.doc.processes.push(process);
				}
				this.is_dirty = true;
				this.frm.dirty();
				this.render();
				d.hide();
			},
		});
		d.show();
	}

	delete_step(process) {
		frappe.confirm(__("Remove this step?"), () => {
			this.doc.processes = (this.doc.processes || []).filter((p) => p !== process);
			this.is_dirty = true;
			this.frm.dirty();
			this.render();
		});
	}

	setup_events(container, doc) {
		container.querySelector(".btn-add-step").addEventListener("click", () => this.add_step());

		const list = container.querySelector("#steps-sortable");
		let draggedItem = null;

		list.addEventListener("dragstart", (e) => {
			draggedItem = e.target;
			e.target.classList.add("dragging");
		});

		list.addEventListener("dragend", (e) => {
			e.target.classList.remove("dragging");
			const rows = [...list.querySelectorAll(".builder-step-row")];

			if (!this.doc.processes) return;

			const new_processes = rows
				.map((row, i) => {
					const process = this.doc.processes.find(
						(p) => (p.name || `temp_${this.doc.processes.indexOf(p)}`) === row.dataset.name
					);
					if (process) process.idx = i + 1;
					return process;
				})
				.filter((p) => p !== undefined);

			this.doc.processes = new_processes;
			this.is_dirty = true;
			this.frm.dirty();
			this.render();
		});

		list.addEventListener("dragover", (e) => {
			e.preventDefault();
			const afterElement = this.getDragAfterElement(list, e.clientY);
			if (afterElement == null) {
				list.appendChild(draggedItem);
			} else {
				list.insertBefore(draggedItem, afterElement);
			}
		});
	}

	getDragAfterElement(container, y) {
		const draggableElements = [...container.querySelectorAll(".builder-step-row:not(.dragging)")];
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

	async sync_to_db() {
		if (!this.doc) return;

		try {
			const response = await frappe.call({
				method: "frappe.client.save",
				args: { doc: this.doc },
			});
			if (response.message) {
				const saved_doc = response.message;

				frappe.model.sync(saved_doc);

				// Critical: Link the new ID to the form field immediately
				if (this.is_draft || !this.frm.doc.procedure) {
					this.frm.set_value("procedure", saved_doc.name);
					this.is_draft = false;
					// Clean up the temporary object
					delete this.frm.temp_procedure;
				}

				this.doc = frappe.get_doc(saved_doc.doctype, saved_doc.name);
				this.is_dirty = false;

				// We don't render() here during save to avoid UI flickering
				// while the main form is processing.
				return saved_doc;
			}
		} catch (error) {
			console.error("Procedure Sync Failed", error);
			throw error; // Let before_save handle the rejection
		}
	}
}
