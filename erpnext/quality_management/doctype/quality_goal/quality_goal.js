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

// @dokos: the goal sections draw through the shared Espresso layer (erpnext.dokos.ui + dk-*
// primitives); `qg-*` classes only carry this form's layout. Bindings keep their own hook classes
// (add-objective-btn, edit-obj-btn, add-risk-btn, edit-risk-btn, btn-create-review,
// btn-view-review, btn-create-new, btn-select-existing, btn-remove-procedure, btn-add-step,
// btn-edit, btn-delete, procedure-step).

// @dokos: Quality Risk severity and Quality Review status are not document statuses of the shared
// map ("Passed", "High"…), so their tone is pinned here; anything else goes through the map.
const QG_SEVERITY_THEMES = { High: "red", Medium: "amber", Low: "blue" };
const QG_REVIEW_THEMES = { Passed: "green", Failed: "red", Open: "blue" };

// @dokos: one section = a header row (title, count, actions) above its content
function make_qg_section({ title, count, actions } = {}) {
	const container = document.createElement("div");
	container.className = "qg-section";

	const header = erpnext.dokos.ui.section_header({
		title,
		meta: count ? String(count) : "",
		actions,
	})[0];
	header.classList.add("qg-section__header");
	container.appendChild(header);

	return { container, header };
}

/**
 * Objective Management
 */
// @dokos: objectives as flat dk-cards; empty list → shared empty state carrying the add action
function render_objective_cards(frm) {
	const wrapper = frm.fields_dict.objectives_cards_html.wrapper;
	wrapper.innerHTML = "";

	const objectives = frm.doc.objectives || [];
	const add_objective = () => {
		const new_row = frm.add_child("objectives");
		open_objective_dialog(frm, new_row);
	};

	const { container, header } = make_qg_section({
		title: __("Objectives"),
		count: objectives.length,
		actions: objectives.length
			? erpnext.dokos.ui.button.html({
					label: __("Add Objective"),
					icon: "plus",
					css_class: "add-objective-btn",
			  })
			: "",
	});

	if (objectives.length === 0) {
		container.appendChild(
			erpnext.dokos.ui.empty_state({
				icon: "target",
				title: __("No objectives defined yet"),
				description: __("Objectives are the measurable targets this goal is reviewed against."),
				actions: [
					{
						label: __("Add Objective"),
						icon: "plus",
						css_class: "add-objective-btn",
						onclick: add_objective,
					},
				],
				css_class: "qg-empty",
			})[0]
		);
	} else {
		const grid = document.createElement("div");
		grid.className = "qg-grid";

		objectives.forEach((obj, idx) => {
			const card = document.createElement("div");
			card.className = "dk-card qg-card";
			card.innerHTML = `
				<div class="dk-card__body">
					<div class="dk-sh">
						<span class="dk-sh__title qg-card__title">${frappe.utils.escape_html(obj.objective || "")}</span>
						<span class="dk-sh__actions">${erpnext.dokos.ui.button.html({
							icon: "pencil",
							variant: "ghost",
							size: "xs",
							title: __("Edit"),
							css_class: "edit-obj-btn",
							attrs: { "data-idx": String(idx) },
						})}</span>
					</div>
					<div class="qg-metric">
						<span class="dk-overline">${__("Target")}</span>
						<span class="qg-metric__value dk-num">${frappe.utils.escape_html(
							String(obj.target || "0")
						)}<span class="qg-metric__unit">${frappe.utils.escape_html(
				obj.uom || ""
			)}</span></span>
					</div>
				</div>
			`;
			grid.appendChild(card);
		});

		container.appendChild(grid);

		header.querySelector(".add-objective-btn").addEventListener("click", add_objective);

		grid.querySelectorAll(".edit-obj-btn").forEach((btn) => {
			btn.addEventListener("click", () => {
				const idx = btn.getAttribute("data-idx");
				const row = frm.doc.objectives[idx];
				open_objective_dialog(frm, row);
			});
		});
	}

	wrapper.appendChild(container);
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
// @dokos: risks as flat dk-cards (severity pill through the theme map, category as a tag pill)
function render_quality_risks(frm) {
	const wrapper = frm.fields_dict.risks_html.wrapper;
	wrapper.innerHTML = "";

	const risks = frm.doc.risks || [];

	const { container, header } = make_qg_section({
		title: __("Quality Risks"),
		count: risks.length,
		actions: risks.length
			? erpnext.dokos.ui.button.html({
					label: __("Add Risk"),
					icon: "plus",
					css_class: "add-risk-btn",
			  })
			: "",
	});

	if (risks.length === 0) {
		container.appendChild(
			erpnext.dokos.ui.empty_state({
				icon: "triangle-alert",
				title: __("No risks identified yet"),
				description: __("Add the risks that threaten this goal and how they are controlled."),
				actions: [
					{
						label: __("Add Risk"),
						icon: "plus",
						css_class: "add-risk-btn",
						onclick: () => open_risk_dialog(frm, null),
					},
				],
				css_class: "qg-empty",
			})[0]
		);
		wrapper.appendChild(container);
	} else {
		const grid = document.createElement("div");
		grid.className = "qg-grid qg-grid--wide";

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
	const ui = erpnext.dokos.ui;
	grid.innerHTML = "";

	risks.forEach((risk, idx) => {
		const risk_info = risk_data[risk.risk] || {};
		const card = document.createElement("div");
		card.className = "dk-card qg-card";

		// @dokos: description is a Text Editor field (sanitised HTML); names are escaped
		card.innerHTML = `
			<div class="dk-card__body">
				<div class="dk-sh">
					<span class="dk-sh__title qg-card__title">${frappe.utils.escape_html(
						risk_info.risk_name || risk.risk || __("Unnamed Risk")
					)}</span>
					${
						risk_info.severity
							? ui.pill.html({
									label: __(risk_info.severity),
									theme: get_severity_theme(risk_info.severity),
							  })
							: ""
					}
					<span class="dk-sh__actions">${ui.button.html({
						icon: "pencil",
						variant: "ghost",
						size: "xs",
						title: __("Edit"),
						css_class: "edit-risk-btn",
						attrs: { "data-idx": String(idx) },
					})}</span>
				</div>
				${risk_info.description ? `<div class="qg-card__text">${risk_info.description}</div>` : ""}
				${
					risk_info.risk_category
						? `<div>${ui.pill.html({
								label: risk_info.risk_category,
								icon: "tag",
								theme: "gray",
						  })}</div>`
						: ""
				}
			</div>
		`;
		grid.appendChild(card);
	});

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

// @dokos: severity → pill theme (was a Bootstrap badge-* class)
function get_severity_theme(severity) {
	return QG_SEVERITY_THEMES[severity] || "gray";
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

// @dokos: reviews as a dk-table (date, reference, status pill, open action) instead of hover cards
function render_review_container(frm, wrapper, reviews) {
	const ui = erpnext.dokos.ui;
	const { container, header } = make_qg_section({
		title: __("Quality Reviews"),
		count: reviews.length,
		actions: reviews.length
			? ui.button.html({
					label: __("New Review"),
					icon: "plus",
					css_class: "btn-create-review",
			  })
			: "",
	});

	if (reviews.length === 0) {
		container.appendChild(
			ui.empty_state({
				icon: "clipboard-check",
				title: __("No reviews recorded yet"),
				description: __("Record a review to compare each objective's reading with its target."),
				actions: [
					{
						label: __("New Review"),
						icon: "plus",
						css_class: "btn-create-review",
						onclick: () => create_new_review(frm),
					},
				],
				css_class: "qg-empty",
			})[0]
		);
	} else {
		header.querySelector(".btn-create-review").onclick = () => create_new_review(frm);

		const table = document.createElement("div");
		table.className = "dk-table-wrap";
		table.innerHTML = `
			<table class="dk-table">
				<thead>
					<tr>
						<th>${__("Date")}</th>
						<th>${__("Quality Review")}</th>
						<th>${__("Status")}</th>
						<th class="dk-act"></th>
					</tr>
				</thead>
				<tbody></tbody>
			</table>
		`;
		const tbody = table.querySelector("tbody");

		reviews.forEach((rev) => {
			const item = document.createElement("tr");
			item.innerHTML = `
				<td class="dk-num">${frappe.datetime.str_to_user(rev.date)}</td>
				<td>${frappe.utils.escape_html(rev.name)}</td>
				<td>${ui.pill.html({
					label: __(rev.status),
					theme: QG_REVIEW_THEMES[rev.status] || ui.status_theme(rev.status),
				})}</td>
				<td class="dk-act">${ui.button.html({
					label: __("View"),
					icon_right: "arrow-right",
					variant: "ghost",
					size: "xs",
					css_class: "btn-view-review",
					attrs: { "data-name": rev.name },
				})}</td>
			`;

			item.querySelector(".btn-view-review").onclick = () => {
				frappe.set_route("Form", "Quality Review", rev.name);
			};

			tbody.appendChild(item);
		});

		container.appendChild(table);
	}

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

	// @dokos: no procedure yet → the shared empty state with both ways in (create / link)
	render_empty_state() {
		const { container } = make_qg_section({ title: __("Quality Procedure") });

		const emptyState = erpnext.dokos.ui.empty_state({
			icon: "list-ordered",
			title: __("No procedure linked yet"),
			description: __("Create a procedure for this goal or link one from your library."),
			actions: [
				{
					label: __("Create New"),
					icon: "plus",
					variant: "solid",
					css_class: "btn-create-new",
					onclick: () => this.open_init_dialog(),
				},
				{
					label: __("Link Existing"),
					icon: "link",
					css_class: "btn-select-existing",
					onclick: () => this.open_selection_dialog(),
				},
			],
			css_class: "qg-empty",
		})[0];

		container.appendChild(emptyState);
		this.wrapper.appendChild(container);
	}

	open_init_dialog() {
		const d = new frappe.ui.Dialog({
			title: __("New Procedure"),
			fields: [
				{
					label: __("Procedure Name"),
					fieldname: "quality_procedure_name",
					fieldtype: "Data",
					reqd: 1,
					default: `${this.frm.doc.name || __("New")} Procedure`,
				},
			],
			primary_action_label: __("Create"),
			primary_action: (values) => {
				this.frm.temp_procedure = {
					doctype: "Quality Procedure",
					quality_procedure_name: values.quality_procedure_name,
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

	// @dokos: steps as an ordered list inside one dk-card; draft state is a pill, not a 2px border
	render_builder(doc) {
		const ui = erpnext.dokos.ui;
		const container = document.createElement("div");
		container.className = "qg-section";

		const header = document.createElement("div");
		header.className = "dk-sh qg-section__header";
		header.innerHTML = `
			<span class="dk-sh__title">${__("Quality Procedure")}</span>
			<span class="dk-sh__meta">${frappe.utils.escape_html(doc.quality_procedure_name || doc.name)}</span>
			${this.is_draft ? ui.pill.html({ status: "Draft" }) : ""}
			<span class="dk-sh__actions">
				${ui.button.html({
					label: __("Remove"),
					icon: "x",
					variant: "ghost",
					title: __("Remove Procedure"),
					css_class: "btn-remove-procedure",
				})}
				${ui.button.html({
					label: __("Add Step"),
					icon: "plus",
					css_class: "btn-add-step",
				})}
			</span>
		`;

		const builderContent = document.createElement("div");
		builderContent.className = `dk-card qg-procedure ${this.is_draft ? "is-draft" : ""}`;

		const list = document.createElement("ol");
		list.className = "qg-steps procedure-steps";
		list.id = "steps-sortable";

		const processes = doc.processes || [];

		if (processes.length === 0) {
			builderContent.appendChild(
				ui.empty_state({
					icon: "list",
					title: __("No steps added yet"),
					description: __("List the steps in the order they are carried out."),
					css_class: "qg-empty",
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
		this.setup_events(header, list, doc);
	}

	create_step_row(process, index) {
		const ui = erpnext.dokos.ui;
		const row = document.createElement("li");
		row.className = "qg-step procedure-step";
		row.draggable = true;
		row.dataset.name = process.name || `temp_${index}`;

		// @dokos: process_description is a Text Editor field (sanitised HTML)
		row.innerHTML = `
			<span class="qg-step__handle step-drag-handle">${frappe.utils.icon("grip-vertical", "sm")}</span>
			<span class="qg-step__index dk-num">${index + 1}</span>
			<div class="qg-step__content">
				<div class="qg-step__description">${process.process_description || __("No description")}</div>
				${
					process.procedure
						? ui.pill.html({
								label: process.procedure,
								icon: "link",
								variant: "outline",
								css_class: "step-linked-procedure",
						  })
						: ""
				}
			</div>
			<span class="qg-step__actions step-actions">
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
