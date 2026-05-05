frappe.provide("erpnext.manufacturing");

erpnext.manufacturing.WorkOrderOperatorDashboard = class WorkOrderOperatorDashboard {
	constructor(frm) {
		this.frm = frm;
		this.doc = frm.doc;
	}

	async render() {
		const jobCards = await this._fetchJobCards();
		this._renderHTML(jobCards);
		this._bindEvents(jobCards);
	}

	async _fetchJobCards() {
		const r = await frappe.call({
			method: "frappe.client.get_list",
			args: {
				doctype: "Job Card",
				filters: { work_order: this.doc.name },
				fields: [
					"name",
					"operation",
					"workstation",
					"status",
					"for_quantity",
					"total_completed_qty",
					"time_required",
					"total_time_in_mins",
				],
				order_by: "creation asc",
				limit: 200,
			},
		});
		return r.message || [];
	}

	_renderHTML(jobCards) {
		const wrapper = $(this.frm.fields_dict.operator_dashboard_html.wrapper);
		wrapper.html(this._buildHTML(jobCards));
	}

	_buildHTML(jobCards) {
		const doc = this.doc;
		const produced = flt(doc.produced_qty);
		const qty = flt(doc.qty);
		const transferred = flt(doc.material_transferred_for_manufacturing);
		const progressPct = qty > 0 ? Math.min(100, Math.round((produced / qty) * 100)) : 0;
		const { bg: statusBg, color: statusColor } = this._statusStyle(doc.status);

		const materialsHtml = this._buildMaterialsHTML(doc, transferred);
		const jobCardsHtml = this._buildJobCardsHTML(jobCards);
		const actionsHtml = this._buildActionsHTML(doc, transferred, produced);

		return `
<div style="padding:20px 4px; font-family:var(--font-stack); background:#F8FAFC; min-height:200px;">

	<!-- Summary Card -->
	<div style="background:#fff; border-radius:12px; box-shadow:0 1px 3px rgba(0,0,0,0.08); padding:20px 24px; margin-bottom:16px;">
		<div style="display:flex; justify-content:space-between; align-items:flex-start; gap:16px; flex-wrap:wrap;">
			<div>
				<div style="font-size:18px; font-weight:700; color:#1E293B; margin-bottom:2px;">
					${frappe.utils.escape_html(doc.item_name || doc.production_item)}
				</div>
				<div style="font-size:13px; color:#64748B;">
					${frappe.utils.escape_html(doc.production_item)}
					${doc.bom_no ? ` &nbsp;·&nbsp; BOM: ${frappe.utils.escape_html(doc.bom_no)}` : ""}
					${
						doc.planned_start_date
							? ` &nbsp;·&nbsp; ${frappe.format(doc.planned_start_date, { fieldtype: "Date" })}`
							: ""
					}
					${doc.planned_end_date ? ` → ${frappe.format(doc.planned_end_date, { fieldtype: "Date" })}` : ""}
				</div>
			</div>
			<span style="background:${statusBg}; color:${statusColor}; font-size:12px; font-weight:600;
				padding:4px 12px; border-radius:20px; white-space:nowrap; flex-shrink:0;">
				${frappe.utils.escape_html(doc.status)}
			</span>
		</div>

		<div style="margin-top:16px;">
			<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
				<span style="font-size:13px; color:#475569; font-weight:500;">Production Progress</span>
				<span style="font-size:13px; font-weight:700; color:#1E293B;">${produced} / ${qty} ${frappe.utils.escape_html(
			doc.stock_uom || ""
		)}</span>
			</div>
			${this._progressBar(produced, qty, "#22C55E")}
		</div>

		<div style="margin-top:12px; display:flex; gap:24px; flex-wrap:wrap;">
			<div style="font-size:12px; color:#64748B;">
				<span style="font-weight:600; color:#1E293B;">${transferred}</span> / ${qty} transferred
			</div>
			<div style="font-size:12px; color:#64748B;">
				<span style="font-weight:600; color:#1E293B;">${progressPct}%</span> complete
			</div>
		</div>
	</div>

	${materialsHtml}
	${jobCardsHtml}
	${actionsHtml}

</div>`;
	}

	_buildMaterialsHTML(doc, transferred) {
		if (!doc.required_items || !doc.required_items.length) return "";

		const showTransferBtn =
			flt(doc.material_transferred_for_manufacturing) < flt(doc.qty) && !doc.skip_transfer;

		const rows = doc.required_items
			.map((item) => {
				const req = flt(item.required_qty);
				const trans = flt(item.transferred_qty);
				const pct = req > 0 ? Math.min(100, Math.round((trans / req) * 100)) : 0;
				const color = pct >= 100 ? "#22C55E" : pct > 0 ? "#F97316" : "#94A3B8";
				return `
			<div style="display:grid; grid-template-columns:1fr auto 200px auto; gap:12px; align-items:center;
				padding:8px 0; border-bottom:1px solid #F1F5F9;">
				<div style="font-size:13px; color:#1E293B; font-weight:500; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
					${frappe.utils.escape_html(item.item_name || item.item_code)}
					<span style="font-size:11px; color:#94A3B8; margin-left:4px;">${frappe.utils.escape_html(
						item.item_code
					)}</span>
				</div>
				<div style="font-size:12px; color:#64748B; white-space:nowrap;">${req} req</div>
				<div>${this._progressBar(trans, req, color)}</div>
				<div style="font-size:12px; font-weight:600; color:${color}; white-space:nowrap; text-align:right;">${trans} / ${req}</div>
			</div>`;
			})
			.join("");

		return `
	<div style="background:#fff; border-radius:12px; box-shadow:0 1px 3px rgba(0,0,0,0.08); padding:20px 24px; margin-bottom:16px;">
		<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
			<h4 style="margin:0; font-size:14px; font-weight:700; color:#475569; text-transform:uppercase; letter-spacing:0.05em;">
				Raw Materials
			</h4>
			${
				showTransferBtn
					? `<button class="btn btn-sm btn-primary wo-transfer-btn" style="border-radius:8px; font-size:12px; font-weight:600;">
					Transfer Materials
				</button>`
					: ""
			}
		</div>
		<div>${rows}</div>
	</div>`;
	}

	_buildJobCardsHTML(jobCards) {
		if (!jobCards.length) {
			return `
		<div style="background:#fff; border-radius:12px; box-shadow:0 1px 3px rgba(0,0,0,0.08); padding:20px 24px; margin-bottom:16px;">
			<h4 style="margin:0 0 12px; font-size:14px; font-weight:700; color:#475569; text-transform:uppercase; letter-spacing:0.05em;">
				Job Cards
			</h4>
			<p style="color:#94A3B8; font-size:13px; margin:0;">No job cards yet.</p>
		</div>`;
		}

		const cards = jobCards
			.map((jc) => {
				const { bg, color } = this._statusStyle(jc.status);
				const done = flt(jc.total_completed_qty);
				const forQty = flt(jc.for_quantity);
				const timeActual = flt(jc.total_time_in_mins);
				const timePlanned = flt(jc.time_required);
				const canComplete = !["Completed", "Cancelled"].includes(jc.status);

				return `
			<div style="background:#fff; border:1px solid #E2E8F0; border-radius:12px; padding:16px; display:flex; flex-direction:column; gap:10px; min-width:200px;">
				<div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px;">
					<div style="font-size:14px; font-weight:700; color:#1E293B; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${frappe.utils.escape_html(
						jc.operation
					)}">
						${frappe.utils.escape_html(jc.operation)}
					</div>
					<span style="background:${bg}; color:${color}; font-size:10px; font-weight:700; padding:3px 8px; border-radius:20px; white-space:nowrap; flex-shrink:0;">
						${frappe.utils.escape_html(jc.status)}
					</span>
				</div>
				${
					jc.workstation
						? `<div style="font-size:12px; color:#64748B;">${frappe.utils.escape_html(
								jc.workstation
						  )}</div>`
						: ""
				}

				<div>
					<div style="display:flex; justify-content:space-between; font-size:11px; color:#94A3B8; margin-bottom:4px;">
						<span>Qty</span><span style="font-weight:600; color:#1E293B;">${done} / ${forQty}</span>
					</div>
					${this._progressBar(done, forQty, color)}
				</div>

				<div style="font-size:11px; color:#64748B;">
					⏱ ${timeActual} / ${timePlanned} min
				</div>

				<div style="display:flex; gap:8px; margin-top:4px;">
					<a href="/app/job-card/${encodeURIComponent(jc.name)}" target="_blank"
						style="font-size:12px; font-weight:500; color:#3B82F6; text-decoration:none; padding:6px 10px;
						border:1px solid #BFDBFE; border-radius:6px; background:#EFF6FF; white-space:nowrap; flex:1; text-align:center;">
						View ↗
					</a>
					${
						canComplete
							? `<button class="btn-complete-jc" data-jc="${frappe.utils.escape_html(
									jc.name
							  )}" data-qty="${forQty}"
						style="font-size:12px; font-weight:600; color:#fff; background:#22C55E; border:none; border-radius:6px;
						padding:6px 10px; cursor:pointer; white-space:nowrap; flex:1;">
						✓ Complete
					</button>`
							: ""
					}
				</div>
			</div>`;
			})
			.join("");

		return `
	<div style="background:#F8FAFC; border-radius:12px; border:1px solid #E2E8F0; padding:20px 24px; margin-bottom:16px;">
		<h4 style="margin:0 0 16px; font-size:14px; font-weight:700; color:#475569; text-transform:uppercase; letter-spacing:0.05em;">
			Job Cards
		</h4>
		<div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(220px, 1fr)); gap:12px;">
			${cards}
		</div>
	</div>`;
	}

	_buildActionsHTML(doc, transferred, produced) {
		const canFinish = produced < transferred || (doc.skip_transfer && produced < flt(doc.qty));
		if (!canFinish) return "";

		return `
	<div style="display:flex; justify-content:flex-end; padding:4px 0 8px;">
		<button class="wo-finish-btn" style="background:#7C3AED; color:#fff; border:none; border-radius:8px;
			padding:10px 20px; font-size:13px; font-weight:600; cursor:pointer;">
			Create Finished Goods →
		</button>
	</div>`;
	}

	_bindEvents(jobCards) {
		const frm = this.frm;
		const wrapper = $(frm.fields_dict.operator_dashboard_html.wrapper);

		wrapper.find(".wo-transfer-btn").on("click", () => this._transferMaterials());
		wrapper.find(".wo-finish-btn").on("click", () => this._createFinishedGoods());

		wrapper.find(".btn-complete-jc").on("click", (e) => {
			const btn = $(e.currentTarget);
			const jcName = btn.data("jc");
			const forQty = flt(btn.data("qty"));
			this._openCompleteDialog(jcName, forQty);
		});
	}

	_openCompleteDialog(jcName, forQty) {
		frappe.prompt(
			[
				{
					fieldtype: "Float",
					label: "Completed Qty",
					fieldname: "completed_qty",
					reqd: 1,
					default: forQty,
				},
				{
					fieldtype: "Float",
					label: "Time Spent (minutes)",
					fieldname: "time_in_mins",
					reqd: 0,
				},
			],
			(data) => {
				if (flt(data.completed_qty) <= 0) {
					frappe.throw(__("Quantity must be greater than 0"));
					return;
				}
				this._submitCompletion(jcName, data.completed_qty, data.time_in_mins);
			},
			__("Complete Job Card"),
			__("Submit")
		);
	}

	async _submitCompletion(jcName, completedQty, timeInMins) {
		frappe.show_progress(__("Completing Job Card…"), 0, 100, __("Please wait"));
		try {
			await frappe.call({
				method: "erpnext.manufacturing.doctype.job_card.job_card.quick_complete_job_card",
				args: {
					job_card: jcName,
					completed_qty: completedQty,
					time_in_mins: timeInMins || 0,
					end_time: frappe.datetime.now_datetime(),
				},
				freeze: false,
			});
			frappe.hide_progress();
			await this.frm.reload_doc();
			await this.render();
		} catch (e) {
			frappe.hide_progress();
		}
	}

	_transferMaterials() {
		erpnext.work_order.make_se(this.frm, "Material Transfer for Manufacture");
	}

	_createFinishedGoods() {
		erpnext.work_order.make_se(this.frm, "Manufacture");
	}

	_statusStyle(status) {
		const map = {
			Open: { bg: "#EFF6FF", color: "#3B82F6" },
			"Work In Progress": { bg: "#FFF7ED", color: "#F97316" },
			"Material Transferred": { bg: "#FAF5FF", color: "#A855F7" },
			"In Process": { bg: "#FFF7ED", color: "#F97316" },
			Completed: { bg: "#F0FDF4", color: "#16A34A" },
			Cancelled: { bg: "#FEF2F2", color: "#EF4444" },
			Stopped: { bg: "#FEF2F2", color: "#EF4444" },
			Draft: { bg: "#F1F5F9", color: "#64748B" },
		};
		return map[status] || { bg: "#F1F5F9", color: "#64748B" };
	}

	_progressBar(value, total, color) {
		const pct = total > 0 ? Math.min(100, Math.round((flt(value) / flt(total)) * 100)) : 0;
		return `
		<div style="background:#E2E8F0; border-radius:4px; height:6px; overflow:hidden; width:100%;">
			<div style="background:${color}; width:${pct}%; height:100%; border-radius:4px; transition:width 0.4s ease;"></div>
		</div>`;
	}
};
