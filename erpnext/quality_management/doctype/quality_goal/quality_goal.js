frappe.ui.form.on("Quality Goal", {
	refresh: function (frm) {
		if (!frm.is_new()) {
			render_objective_cards(frm);
			render_quality_risks(frm);
			render_quality_reviews(frm);

			frm.procedure_editor = new ProcedureEditor(frm);
			frm.procedure_editor.render();
		}
	},

	before_save: async function (frm) {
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

	const container = document.createElement("div");
	container.className = "quality-goal-section";

	const header = document.createElement("div");
	header.className = "section-header";
	header.innerHTML = `
		<h5 class="section-title">${__("Objectives")}</h5>
		<button class="btn btn-sm btn-primary add-objective-btn">
			<svg class="icon icon-xs">
				<use href="#icon-add"></use>
			</svg>
			<span>${__("Add Objective")}</span>
		</button>
	`;

	const grid = document.createElement("div");
	grid.className = "objective-card-grid";

	const objectives = frm.doc.objectives || [];

	if (objectives.length === 0) {
		const emptyState = document.createElement("div");
		emptyState.className = "empty-state";
		emptyState.innerHTML = `
			<div class="empty-state-icon">
				<svg class="icon icon-xl">
					<use href="#icon-target"></use>
				</svg>
			</div>
			<p class="empty-state-text">${__("No objectives defined yet")}</p>
			<p class="empty-state-hint">${__("Click 'Add Objective' to get started")}</p>
		`;
		grid.appendChild(emptyState);
	} else {
		objectives.forEach((obj, idx) => {
			const card = document.createElement("div");
			card.className = "objective-card";
			card.innerHTML = `
				<div class="objective-card-header">
					<h6 class="objective-title">${frappe.utils.escape_html(obj.objective || "")}</h6>
					<button class="btn btn-xs btn-icon edit-obj-btn" data-idx="${idx}">
						<svg class="icon icon-sm">
							<use href="#icon-edit"></use>
						</svg>
					</button>
				</div>
				<div class="objective-card-body">
					<div class="objective-metric">
						<span class="metric-label">${__("Target")}</span>
						<div class="metric-value-group">
							<span class="metric-value">${obj.target || "0"}</span>
							<span class="metric-unit">${frappe.utils.escape_html(obj.uom || "")}</span>
						</div>
					</div>
				</div>
			`;
			grid.appendChild(card);
		});
	}

	container.appendChild(header);
	container.appendChild(grid);
	wrapper.appendChild(container);

	header.querySelector(".add-objective-btn").addEventListener("click", () => {
		const new_row = frm.add_child("objectives");
		open_objective_dialog(frm, new_row);
	});

	grid.querySelectorAll(".edit-obj-btn").forEach((btn) => {
		btn.addEventListener("click", () => {
			const idx = btn.getAttribute("data-idx");
			const row = frm.doc.objectives[idx];
			open_objective_dialog(frm, row);
		});
	});
}

function open_objective_dialog(frm, row) {
	const d = new frappe.ui.Dialog({
		title: row.name ? __("Edit Objective") : __("New Objective"),
		fields: [
			{
				label: __("Objective"),
				fieldname: "objective",
				fieldtype: "Data",
				reqd: 1,
				default: row.objective,
			},
			{ fieldtype: "Column Break" },
			{
				label: __("Target"),
				fieldname: "target",
				fieldtype: "Float",
				default: row.target,
				reqd: 1,
			},
			{
				label: __("UOM"),
				fieldname: "uom",
				fieldtype: "Link",
				options: "UOM",
				default: row.uom,
				reqd: 1,
			},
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

	if (row.name) {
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
			const btn_el = secondary_btn.length ? secondary_btn[0] : secondary_btn;
			btn_el.classList.add("btn-danger");
		}
	}

	d.show();
}

/**
 * Quality Risk Management
 */
function render_quality_risks(frm) {
	const wrapper = frm.fields_dict.risks_html.wrapper;
	wrapper.innerHTML = "";

	const container = document.createElement("div");
	container.className = "quality-goal-section";

	const header = document.createElement("div");
	header.className = "section-header";
	header.innerHTML = `
		<h5 class="section-title">${__("Quality Risks")}</h5>
		<button class="btn btn-sm btn-primary add-risk-btn">
			<svg class="icon icon-xs">
				<use href="#icon-add"></use>
			</svg>
			<span>${__("Add Risk")}</span>
		</button>
	`;

	const grid = document.createElement("div");
	grid.className = "risk-card-grid";

	const risks = frm.doc.risks || [];

	if (risks.length === 0) {
		const emptyState = document.createElement("div");
		emptyState.className = "empty-state";
		emptyState.innerHTML = `
			<div class="empty-state-icon">
				<svg class="icon icon-xl">
					<use href="#icon-alert-triangle"></use>
				</svg>
			</div>
			<p class="empty-state-text">${__("No risks identified yet")}</p>
			<p class="empty-state-hint">${__("Click 'Add Risk' to identify potential risks")}</p>
		`;
		grid.appendChild(emptyState);
		container.appendChild(header);
		container.appendChild(grid);
		wrapper.appendChild(container);

		header.querySelector(".add-risk-btn").addEventListener("click", () => {
			open_risk_dialog(frm, null);
		});
	} else {
		const risk_names = risks.map((r) => r.risk).filter(Boolean);

		if (risk_names.length === 0) {
			render_risk_cards(frm, container, header, grid, risks, {});
			wrapper.appendChild(container);
			return;
		}

		frappe.call({
			method: "frappe.client.get_list",
			args: {
				doctype: "Quality Risk",
				filters: [["name", "in", risk_names]],
				fields: ["name", "risk_name", "description", "risk_category", "severity"],
			},
			callback: (r) => {
				const risk_data = {};
				(r.message || []).forEach((risk) => {
					risk_data[risk.name] = risk;
				});
				render_risk_cards(frm, container, header, grid, risks, risk_data);
				wrapper.appendChild(container);
			},
		});
	}
}

function render_risk_cards(frm, container, header, grid, risks, risk_data) {
	grid.innerHTML = "";

	risks.forEach((risk, idx) => {
		const risk_info = risk_data[risk.risk] || {};
		const card = document.createElement("div");
		card.className = "risk-card";

		const severityClass = getSeverityClass(risk_info.severity);

		card.innerHTML = `
			<div class="risk-card-header">
				<div class="risk-title-group">
					<h6 class="risk-title">${frappe.utils.escape_html(
						risk_info.risk_name || risk.risk || __("Unnamed Risk")
					)}</h6>
					${
						risk_info.severity
							? `<span class="badge badge-${severityClass} badge-sm">${__(
									risk_info.severity
							  )}</span>`
							: ""
					}
				</div>
				<button class="btn btn-xs btn-icon edit-risk-btn" data-idx="${idx}">
					<svg class="icon icon-sm">
						<use href="#icon-edit"></use>
					</svg>
				</button>
			</div>
			<div class="risk-card-body">
				${
					risk_info.description
						? `
					<p class="risk-description">${risk_info.description}</p>
				`
						: ""
				}
				${
					risk_info.risk_category
						? `
					<div class="risk-category">
						<svg class="icon icon-xs">
							<use href="#icon-tag"></use>
						</svg>
						<span>${risk_info.risk_category}</span>
					</div>
				`
						: ""
				}
			</div>
		`;
		grid.appendChild(card);
	});

	container.appendChild(header);
	container.appendChild(grid);

	header.querySelector(".add-risk-btn").addEventListener("click", () => {
		open_risk_dialog(frm, null);
	});

	grid.querySelectorAll(".edit-risk-btn").forEach((btn) => {
		btn.addEventListener("click", () => {
			const idx = btn.getAttribute("data-idx");
			const row = frm.doc.risks[idx];
			open_risk_dialog(frm, row);
		});
	});
}

function getSeverityClass(severity) {
	const severityMap = {
		High: "danger",
		Medium: "warning",
		Low: "info",
	};
	return severityMap[severity] || "secondary";
}

function open_risk_dialog(frm, row) {
	const is_new = !row;
	if (is_new) {
		row = frm.add_child("risks");
	}

	// If editing existing risk, go directly to edit
	if (!is_new) {
		open_edit_risk_dialog(frm, row);
		return;
	}

	// For new risk, show selection list
	const d = new frappe.ui.Dialog({
		title: __("Add Risk"),
		fields: [
			{
				label: __("Select an existing risk"),
				fieldname: "risk",
				fieldtype: "Link",
				options: "Quality Risk",
				reqd: 1,
			},
		],
		primary_action_label: __("Add"),
		primary_action(values) {
			if (!values.risk) {
				frappe.msgprint(__("Please select a risk"));
				return;
			}

			row.risk = values.risk;
			frm.refresh_field("risks");
			render_quality_risks(frm);
			d.hide();
			frm.dirty();
		},
	});

	d.show();
}

function open_edit_risk_dialog(frm, row) {
	const d = new frappe.ui.Dialog({
		title: __("Edit Risk"),
		fields: [
			{
				label: __("Risk"),
				fieldname: "risk",
				fieldtype: "Link",
				options: "Quality Risk",
				reqd: 1,
				default: row.risk,
				read_only: 1,
			},
		],
		primary_action_label: __("Update"),
		primary_action(values) {
			frm.refresh_field("risks");
			render_quality_risks(frm);
			d.hide();
			frm.dirty();
		},
	});

	d.set_secondary_action_label(__("Delete"));
	d.set_secondary_action(() => {
		frappe.confirm(__("Are you sure you want to delete this risk?"), () => {
			const risks = frm.doc.risks || [];
			const index = risks.findIndex((item) => item.name === row.name || item.idx === row.idx);

			if (index > -1) {
				risks.splice(index, 1);
				risks.forEach((item, i) => {
					item.idx = i + 1;
				});
				frm.refresh_field("risks");
				render_quality_risks(frm);
				d.hide();
				frm.dirty();
			}
		});
	});

	const secondary_btn = d.get_secondary_btn();
	if (secondary_btn) {
		const btn_el = secondary_btn.length ? secondary_btn[0] : secondary_btn;
		btn_el.classList.add("btn-danger");
	}

	d.show();
}

/**
 * Quality Review Management
 */
function render_quality_reviews(frm) {
	const wrapper = frm.fields_dict.quality_reviews_html.wrapper;
	wrapper.innerHTML = "";

	frappe.call({
		method: "frappe.client.get_list",
		args: {
			doctype: "Quality Review",
			filters: { goal: frm.doc.name },
			fields: ["name", "date", "status"],
			order_by: "date desc",
		},
		callback: (r) => {
			const reviews = r.message || [];
			render_review_container(frm, wrapper, reviews);
		},
	});
}

function render_review_container(frm, wrapper, reviews) {
	const container = document.createElement("div");
	container.className = "quality-goal-section";

	const header = document.createElement("div");
	header.className = "section-header";
	header.innerHTML = `
		<h5 class="section-title">${__("Quality Reviews")}</h5>
		<button class="btn btn-sm btn-primary btn-create-review">
			<svg class="icon icon-xs">
				<use href="#icon-add"></use>
			</svg>
			<span>${__("New Review")}</span>
		</button>
	`;
	header.querySelector(".btn-create-review").onclick = () => create_new_review(frm);

	const list = document.createElement("div");
	list.className = "review-list";

	if (reviews.length === 0) {
		const emptyState = document.createElement("div");
		emptyState.className = "empty-state";
		emptyState.innerHTML = `
			<div class="empty-state-icon">
				<svg class="icon icon-xl">
					<use href="#icon-list"></use>
				</svg>
			</div>
			<p class="empty-state-text">${__("No reviews recorded yet")}</p>
			<p class="empty-state-hint">${__("Create your first quality review")}</p>
		`;
		list.appendChild(emptyState);
	} else {
		reviews.forEach((rev) => {
			const item = document.createElement("div");
			item.className = "review-item";

			const statusClass =
				rev.status === "Passed" ? "success" : rev.status === "Failed" ? "danger" : "warning";

			item.innerHTML = `
				<div class="review-item-main">
					<div class="review-info">
						<span class="review-date">${frappe.datetime.str_to_user(rev.date)}</span>
						<span class="review-name">${rev.name}</span>
					</div>
					<span class="badge badge-${statusClass}">${rev.status}</span>
				</div>
				<button class="btn btn-xs btn-secondary btn-view-review" data-name="${rev.name}">
					<svg class="icon icon-xs">
						<use href="#icon-arrow-right"></use>
					</svg>
					<span>${__("View")}</span>
				</button>
			`;

			item.querySelector(".btn-view-review").onclick = () => {
				frappe.set_route("Form", "Quality Review", rev.name);
			};

			list.appendChild(item);
		});
	}

	container.appendChild(header);
	container.appendChild(list);
	wrapper.appendChild(container);
}

function create_new_review(frm) {
	const objectives = frm.doc.objectives || [];

	if (objectives.length === 0) {
		frappe.msgprint({
			title: __("No Objectives"),
			message: __("Please add objectives to this goal before creating a review."),
			indicator: "orange",
		});
		return;
	}

	// Build fields for the dialog
	const fields = [
		{
			label: __("Review Date"),
			fieldname: "date",
			fieldtype: "Date",
			default: frappe.datetime.nowdate(),
			reqd: 1,
		},
		{
			fieldtype: "Section Break",
			label: __("Objective Reviews"),
		},
	];

	// Add a field group for each objective
	objectives.forEach((obj, idx) => {
		fields.push(
			{
				fieldtype: "Section Break",
				label: `${idx + 1}. ${obj.objective}`,
				collapsible: 0,
			},
			{
				label: __("Target"),
				fieldname: `target_${idx}`,
				fieldtype: "Float",
				default: obj.target,
				read_only: 1,
			},
			{
				label: __("UOM"),
				fieldname: `uom_${idx}`,
				fieldtype: "Data",
				default: obj.uom,
				read_only: 1,
			},
			{
				fieldtype: "Column Break",
			},
			{
				label: __("Actual Reading"),
				fieldname: `reading_${idx}`,
				fieldtype: "Float",
				reqd: 1,
			},
			{
				label: __("Status"),
				fieldname: `status_${idx}`,
				fieldtype: "Select",
				options: "Open\nPassed\nFailed",
				default: "Open",
				reqd: 1,
			}
		);
	});

	fields.push(
		{
			fieldtype: "Section Break",
			label: __("Additional Information"),
		},
		{
			label: __("Notes"),
			fieldname: "additional_information",
			fieldtype: "Small Text",
		}
	);

	const d = new frappe.ui.Dialog({
		title: __("New Quality Review"),
		fields: fields,
		size: "large",
		primary_action_label: __("Create Review"),
		primary_action(values) {
			// Build reviews child table
			const reviews = objectives.map((obj, idx) => ({
				objective: obj.objective,
				target: obj.target,
				uom: obj.uom,
				reading: values[`reading_${idx}`],
				status: values[`status_${idx}`],
			}));

			// Create the Quality Review document
			frappe.call({
				method: "frappe.client.insert",
				args: {
					doc: {
						doctype: "Quality Review",
						goal: frm.doc.name,
						date: values.date,
						additional_information: values.additional_information,
						procedure: frm.doc.procedure,
						reviews: reviews,
					},
				},
				callback: (r) => {
					if (!r.exc) {
						d.hide();
						render_quality_reviews(frm);
						frappe.show_alert({
							message: __("Review created successfully"),
							indicator: "green",
						});
					}
				},
			});
		},
	});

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
		this.load_doc().then((doc) => {
			this.wrapper.innerHTML = "";
			if (!doc) {
				this.render_empty_state();
			} else {
				this.render_builder(doc);
			}
		});
	}

	render_empty_state() {
		const container = document.createElement("div");
		container.className = "quality-goal-section";

		const header = document.createElement("div");
		header.className = "section-header";
		header.innerHTML = `<h5 class="section-title">${__("Quality Procedure")}</h5>`;

		const emptyState = document.createElement("div");
		emptyState.className = "procedure-empty-state";
		emptyState.innerHTML = `
			<div class="empty-state-actions">
				<div class="empty-state-card btn-create-new">
					<div class="card-icon">
						<svg class="icon icon-xl">
							<use href="#icon-add"></use>
						</svg>
					</div>
					<h5 class="card-title">${__("Create New")}</h5>
					<p class="card-description">${__("Design a bespoke procedure for this goal")}</p>
				</div>
				<div class="empty-state-card btn-select-existing">
					<div class="card-icon">
						<svg class="icon icon-xl">
							<use href="#icon-link"></use>
						</svg>
					</div>
					<h5 class="card-title">${__("Link Existing")}</h5>
					<p class="card-description">${__("Select a procedure from your library")}</p>
				</div>
			</div>
		`;

		emptyState.querySelector(".btn-create-new").addEventListener("click", () => {
			this.open_init_dialog();
		});

		emptyState.querySelector(".btn-select-existing").addEventListener("click", () => {
			this.open_selection_dialog();
		});

		container.appendChild(header);
		container.appendChild(emptyState);
		this.wrapper.appendChild(container);
	}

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
			primary_action_label: __("Create"),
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
				this.is_dirty = false;
				this.render();
				d.hide();
			},
		});
		d.show();
	}

	render_builder(doc) {
		const container = document.createElement("div");
		container.className = "quality-goal-section";

		const header = document.createElement("div");
		header.className = "section-header";
		header.innerHTML = `
			<div class="section-title-group">
				<h5 class="section-title">${__("Quality Procedure")}</h5>
				<span class="section-subtitle">${frappe.utils.escape_html(doc.quality_procedure_name || doc.name)}</span>
				${this.is_draft ? '<span class="badge badge-warning badge-sm">Draft</span>' : ""}
			</div>
			<div class="procedure-actions">
				<button class="btn btn-sm btn-secondary btn-remove-procedure" title="${__("Remove Procedure")}">
					<svg class="icon icon-xs">
						<use href="#icon-close"></use>
					</svg>
					<span>${__("Remove")}</span>
				</button>
				<button class="btn btn-sm btn-primary btn-add-step">
					<svg class="icon icon-xs">
						<use href="#icon-add"></use>
					</svg>
					<span>${__("Add Step")}</span>
				</button>
			</div>
		`;

		const builderContent = document.createElement("div");
		builderContent.className = `procedure-builder ${this.is_draft ? "is-draft" : ""}`;

		const list = document.createElement("div");
		list.className = "procedure-steps";
		list.id = "steps-sortable";

		const processes = doc.processes || [];

		if (processes.length === 0) {
			const emptyMsg = document.createElement("div");
			emptyMsg.className = "empty-state";
			emptyMsg.innerHTML = `
				<div class="empty-state-icon">
					<svg class="icon icon-xl">
						<use href="#icon-list"></use>
					</svg>
				</div>
				<p class="empty-state-text">${__("No steps added yet")}</p>
				<p class="empty-state-hint">${__("Click 'Add Step' to begin building your procedure")}</p>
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
		this.setup_events(header, list, doc);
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
					<div class="step-description">${frappe.utils.escape_html(
						process.process_description || __("No description")
					)}</div>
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

	remove_procedure() {
		const message = this.is_draft
			? __("Are you sure you want to remove this draft procedure? This action cannot be undone.")
			: __("Are you sure you want to unlink this procedure from the goal?");

		frappe.confirm(message, () => {
			// Clear the procedure link
			this.frm.set_value("procedure", "");

			// Clear the temp procedure if it exists
			if (this.frm.temp_procedure) {
				delete this.frm.temp_procedure;
			}

			// Reset the editor state
			this.doc = null;
			this.is_draft = true;
			this.is_dirty = false;

			// Re-render to show empty state
			this.render();

			frappe.show_alert({
				message: __("Procedure removed successfully"),
				indicator: "green",
			});
		});
	}

	setup_events(header, list, doc) {
		header.querySelector(".btn-add-step").addEventListener("click", () => this.add_step());

		// Handle remove procedure button
		const removeBtn = header.querySelector(".btn-remove-procedure");
		if (removeBtn) {
			removeBtn.addEventListener("click", () => this.remove_procedure());
		}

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

				if (this.is_draft || !this.frm.doc.procedure) {
					this.frm.set_value("procedure", saved_doc.name);
					this.is_draft = false;
					delete this.frm.temp_procedure;
				}

				this.doc = frappe.get_doc(saved_doc.doctype, saved_doc.name);
				this.is_dirty = false;

				return saved_doc;
			}
		} catch (error) {
			console.error("Procedure Sync Failed", error);
			throw error;
		}
	}
}
