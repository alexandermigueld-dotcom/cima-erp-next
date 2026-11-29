frappe.pages["clientes-consumo"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Consumo por Cliente",
		single_column: true,
	});
	new CimaClientConsumption(page, wrapper);
};

class CimaClientConsumption {
	constructor(page, wrapper) {
		this.page = page;
		this.wrapper = $(wrapper);
		this.data = null;
		this.currentPage = 1;
		this.pageSize = 25;
		this.activeClientPackageProposals = [];
		this.activeClientForPackages = null;
		const today = frappe.datetime.get_today();
		this.filters = {
			from_date: frappe.datetime.add_days(today, -89),
			to_date: today,
			seller: "",
			search: "",
		};
		this.renderShell();
		this.wrapper.find("#cc-from-date").val(this.filters.from_date);
		this.wrapper.find("#cc-to-date").val(this.filters.to_date);
		this.bindEvents();
		this.loadData();
	}

	renderShell() {
		const html = `
			<div class="cima-cc-shell">
				<div class="cima-cc-hero">
					<div class="cima-hero-brand">
						<img src="/assets/cima_ve/images/cima-logo-blanco.png" alt="CIMA" class="cima-hero-logo" onerror="this.style.display='none'" />
						<div>
							<h2>Consumo por Cliente y Desglose por Vendedor</h2>
							<p>Visualiza cuánto ha consumido cada cliente en total y el detalle exacto de sus compras con cada vendedor.</p>
						</div>
					</div>
					<div class="d-flex" style="gap:8px;flex-wrap:wrap;align-items:center;">
						<button type="button" class="cima-btn-primary" data-action="export-csv">Exportar CSV</button>
						<button type="button" class="cima-btn-ghost" data-action="go-notes">Notas de Entrega</button>
						<button type="button" class="cima-btn-ghost" data-action="go-metrics">Métricas de Ventas</button>
						<button type="button" class="cima-btn-ghost" data-action="refresh">Actualizar</button>
					</div>
				</div>

				<div class="cima-cc-card">
					<div class="cima-cc-filters">
						<div>
							<label class="small text-muted">Desde</label>
							<input type="date" id="cc-from-date" class="form-control input-sm" />
						</div>
						<div>
							<label class="small text-muted">Hasta</label>
							<input type="date" id="cc-to-date" class="form-control input-sm" />
						</div>
						<div>
							<label class="small text-muted">Vendedor</label>
							<select id="cc-seller" class="form-control input-sm">
								<option value="">Todos los vendedores</option>
							</select>
						</div>
						<div>
							<label class="small text-muted">Buscar Cliente</label>
							<input type="text" id="cc-search" class="form-control input-sm" placeholder="Nombre o RIF..." />
						</div>
					</div>
				</div>

				<div class="cima-cc-kpis" id="cc-kpis"></div>

				<div class="cima-cc-card">
					<div class="table-responsive">
						<table class="table table-bordered table-hover table-sm">
							<thead>
								<tr>
									<th>Cliente</th>
									<th>RIF / Cédula</th>
									<th class="text-right">Facturas</th>
									<th class="text-right">Total Consumido</th>
									<th class="text-right">Notas Entrega Pend.</th>
									<th>Última Compra</th>
									<th>Compras por Vendedor</th>
									<th class="text-center">Detalle</th>
								</tr>
							</thead>
							<tbody id="cc-table-body">
								<tr><td colspan="8" class="text-center text-muted p-4">Cargando consumo de clientes...</td></tr>
							</tbody>
						</table>
					</div>
					<div class="cima-cc-pagination" style="display:flex;justify-content:space-between;align-items:center;margin-top:12px;">
						<span id="cc-page-status" class="small text-muted"></span>
						<div style="display:flex;gap:8px;">
							<button type="button" class="btn btn-xs btn-default" id="cc-page-prev">Anterior</button>
							<button type="button" class="btn btn-xs btn-default" id="cc-page-next">Siguiente</button>
						</div>
					</div>
				</div>
			</div>
		`;
		this.wrapper.find(".layout-main-section").html(html);
	}

	bindEvents() {
		const root = this.wrapper;
		root.on("click", "[data-action='refresh']", () => this.loadData());
		root.on("click", "[data-action='go-notes']", () => frappe.set_route("notas-entrega"));
		root.on("click", "[data-action='go-metrics']", () => frappe.set_route("metricas-ventas"));
		root.on("click", "[data-action='export-csv']", () => this.exportCsv());
		root.on("click", "#cc-page-prev", () => {
			if (this.currentPage <= 1) return;
			this.currentPage -= 1;
			this.loadData();
		});
		root.on("click", "#cc-page-next", () => {
			const totalPages = Number(this.data?.pagination?.total_pages || 1);
			if (this.currentPage >= totalPages) return;
			this.currentPage += 1;
			this.loadData();
		});

		root.on("change", "#cc-from-date, #cc-to-date, #cc-seller", () => {
			this.filters.from_date = root.find("#cc-from-date").val() || "";
			this.filters.to_date = root.find("#cc-to-date").val() || "";
			this.filters.seller = root.find("#cc-seller").val() || "";
			this.currentPage = 1;
			this.loadData();
		});

		let timer = null;
		root.on("input", "#cc-search", (e) => {
			clearTimeout(timer);
			timer = setTimeout(() => {
				this.filters.search = $(e.target).val() || "";
				this.currentPage = 1;
				this.loadData();
			}, 300);
		});

		root.on("click", "[data-client-detail]", (e) => {
			const custId = $(e.currentTarget).attr("data-client-detail");
			const client = (this.data?.clients || []).find((c) => c.customer === custId);
			if (client) this.openClientDialog(client);
		});
	}

	loadData() {
		frappe.call({
			method: "cima_ve.api.client_consumption.get_client_consumption",
			args: { ...this.filters, page: this.currentPage, page_size: this.pageSize },
			callback: (r) => {
				if (!r.message) return;
				this.data = r.message;
				this.renderSellerOptions();
				this.renderKpis();
				this.renderTable();
				this.renderPagination();
			},
		});
	}

	renderSellerOptions() {
		const sel = this.wrapper.find("#cc-seller");
		const cur = this.filters.seller || "";
		const sellers = this.data?.filter_options?.sellers || [];
		const opts = [`<option value="">Todos los vendedores</option>`].concat(
			sellers.map((s) => `<option value="${frappe.utils.escape_html(s.user)}">${frappe.utils.escape_html(s.fullname)}</option>`)
		);
		sel.html(opts.join("")).val(cur);
	}

	renderKpis() {
		const s = this.data?.summary || {};
		const cur = s.currency || "USD";
		this.wrapper.find("#cc-kpis").html(`
			<div class="cima-cc-kpi">
				<div class="cima-cc-kpi-label">Clientes Activos</div>
				<div class="cima-cc-kpi-val">${s.total_customers || 0}</div>
			</div>
			<div class="cima-cc-kpi">
				<div class="cima-cc-kpi-label">Total Consumido (Facturado)</div>
				<div class="cima-cc-kpi-val" style="color:#15803d;">${cur} ${Number(s.total_consumed || 0).toFixed(2)}</div>
			</div>
			<div class="cima-cc-kpi">
				<div class="cima-cc-kpi-label">Notas Entrega Pendientes</div>
				<div class="cima-cc-kpi-val" style="color:#b45309;">${cur} ${Number(s.total_pending_dn || 0).toFixed(2)}</div>
			</div>
			<div class="cima-cc-kpi">
				<div class="cima-cc-kpi-label">Promedio por Cliente</div>
				<div class="cima-cc-kpi-val">${cur} ${Number(s.avg_per_customer || 0).toFixed(2)}</div>
			</div>
			<div class="cima-cc-kpi">
				<div class="cima-cc-kpi-label">Cliente Principal</div>
				<div class="cima-cc-kpi-val" style="font-size:16px;">${frappe.utils.escape_html(s.top_customer || "-")}</div>
			</div>
		`);
	}

	renderTable() {
		const clients = this.data?.clients || [];
		const currency = this.data?.summary?.currency || "USD";
		const tbody = this.wrapper.find("#cc-table-body");
		if (!clients.length) {
			tbody.html(`<tr><td colspan="8" class="text-center text-muted p-4">No hay consumo registrado para los filtros seleccionados.</td></tr>`);
			return;
		}

		tbody.html(
			clients
				.map((c) => {
					const sellerPills = (c.by_seller || [])
						.map((sb) => {
							const mainTxt = `${frappe.utils.escape_html(sb.seller_name)}: ${frappe.utils.escape_html(currency)} ${Number(sb.total_amount || 0).toFixed(2)} (${sb.share_pct}%)`;
							const pendTxt = sb.pending_dn_amount > 0 ? ` + ${frappe.utils.escape_html(currency)} ${Number(sb.pending_dn_amount).toFixed(2)} NE` : "";
							return `<span class="cima-seller-pill">${mainTxt}${pendTxt}</span>`;
						})
						.join("");

					return `
						<tr>
							<td><a href="/app/customer/${encodeURIComponent(c.customer)}"><strong>${frappe.utils.escape_html(c.customer_name)}</strong></a></td>
							<td>${frappe.utils.escape_html(c.rif_cedula || "-")}</td>
							<td class="text-right">${c.invoice_count || 0}</td>
							<td class="text-right font-weight-bold">${frappe.utils.escape_html(currency)} ${Number(c.total_consumed || 0).toFixed(2)}</td>
							<td class="text-right">${c.pending_dn_count ? `${frappe.utils.escape_html(currency)} ${Number(c.pending_dn_amount).toFixed(2)} (${c.pending_dn_count})` : "-"}</td>
							<td>${frappe.utils.escape_html(c.last_purchase_date || "-")}</td>
							<td>${sellerPills || "<span class='text-muted small'>-</span>"}</td>
							<td class="text-center">
								<button type="button" class="btn btn-xs btn-default" data-client-detail="${frappe.utils.escape_html(c.customer)}">
									Ver Desglose
								</button>
							</td>
						</tr>
					`;
				})
				.join("")
		);
	}

	renderPagination() {
		const pagination = this.data?.pagination || { page: 1, page_size: this.pageSize, total_count: 0, total_pages: 1 };
		const start = pagination.total_count ? ((pagination.page - 1) * pagination.page_size) + 1 : 0;
		const end = Math.min(pagination.page * pagination.page_size, pagination.total_count);
		this.wrapper.find("#cc-page-status").text(`${start}-${end} de ${pagination.total_count} clientes`);
		this.wrapper.find("#cc-page-prev").prop("disabled", pagination.page <= 1);
		this.wrapper.find("#cc-page-next").prop("disabled", pagination.page >= pagination.total_pages);
	}

	openClientDialog(client) {
		const dialog = new frappe.ui.Dialog({
			title: `Ficha comercial · ${frappe.utils.escape_html(client.customer_name)}`,
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "profile_html", options: '<div id="cc-profile-loading" class="text-muted p-4">Cargando ficha y factores...</div>' }],
			primary_action_label: "Cerrar",
			primary_action: () => dialog.hide(),
		});
		dialog.show();
		frappe.call({
			method: "cima_ve.api.client_consumption.get_client_profile",
			args: {
				customer: client.customer,
				from_date: this.filters.from_date,
				to_date: this.filters.to_date,
			},
			freeze: true,
			freeze_message: "Analizando historial del cliente...",
			callback: (r) => {
				if (!r.message) return;
				dialog.$wrapper.find("#cc-profile-loading").replaceWith(this.renderClientProfile(r.message));
				this.activeClientPackageProposals = r.message.package_proposals?.packages || [];
				this.activeClientForPackages = r.message.customer || client;
				dialog.$wrapper.on("click", "[data-open-meeting]", (e) => {
					const meeting = $(e.currentTarget).attr("data-open-meeting");
					dialog.hide();
					frappe.set_route("Form", "Event", meeting);
				});
				dialog.$wrapper.on("click", "[data-open-package]", (e) => {
					const opened = this.openPackageInQuickSale(Number($(e.currentTarget).attr("data-open-package")));
					if (opened) dialog.hide();
				});
			},
		});
	}

	renderClientProfile(profile) {
		const customer = profile.customer || {};
		const metrics = profile.purchase_metrics || {};
		const score = profile.credit_score || {};
		const quality = profile.quality || {};
		const esc = (value) => frappe.utils.escape_html(String(value ?? ""));
		const moneyBuckets = (rows) => (rows || []).map((row) => `${esc(row.currency)} ${Number(row.amount || 0).toFixed(2)}`).join("<br>") || "—";
		const table = (headers, rows, colspan = headers.length) => `
			<div class="table-responsive"><table class="table table-bordered table-sm">
				<thead><tr>${headers.map((header) => `<th>${header}</th>`).join("")}</tr></thead>
				<tbody>${rows.length ? rows.join("") : `<tr><td colspan="${colspan}" class="text-center text-muted">Sin datos en el período</td></tr>`}</tbody>
			</table></div>`;
		const tickets = (metrics.typical_ticket_by_currency || []).map((row) => `${esc(row.currency)} ${Number(row.amount || 0).toFixed(2)} (${row.purchase_count} compras)`).join("<br>") || "—";
		const sellerRows = (profile.seller_relationship || []).map((seller) => `
			<tr><td>${esc(seller.seller_name)}<div class="small text-muted">${esc(seller.seller_user)}</div></td>
			<td class="text-right">${seller.purchase_count || 0}</td><td>${moneyBuckets(seller.amount_by_currency)}</td></tr>`);
		const productRows = (profile.products || []).map((product) => `
			<tr><td>${esc(product.item_code)}</td><td>${esc(product.item_name)}</td><td class="text-right">${Number(product.qty || 0).toFixed(2)}</td>
			<td>${esc(product.currency)} ${Number(product.amount || 0).toFixed(2)}</td></tr>`);
		const scoreValue = score.value === null || score.value === undefined
			? `<span class="text-muted">${esc(score.label || "Sin datos suficientes")}</span>`
			: `<strong style="font-size:28px;color:#0b6e68;">${Number(score.value)}/10</strong>`;
		const obligationRows = (score.obligations || []).map((row) => `
			<tr><td>${esc(row.invoice)}</td><td>${esc(row.due_date)}</td><td>${esc(row.currency)} ${Number(row.amount || 0).toFixed(2)}</td>
			<td>${esc(row.currency)} ${Number(row.paid_by_due || 0).toFixed(2)}</td><td>${esc(row.currency)} ${Number(row.balance_at_cutoff || 0).toFixed(2)}</td></tr>`);
		const creditDetails = score.value === null || score.value === undefined
			? `<p class="small text-muted">Muestra: ${score.obligations_count || 0}/${score.sample_minimum || 3} obligaciones vencidas en el período. No se asigna una nota baja cuando faltan datos.</p>`
			: `<p>Pagado en plazo: <strong>${score.timely_payment_pct}%</strong> × ${score.timely_weight_pct}% · Sin saldo vencido al corte: <strong>${score.no_overdue_balance_pct}%</strong> × ${score.no_overdue_weight_pct}%.</p>
			<p class="small text-muted">Muestra: ${score.obligations_count} obligaciones vencidas · moneda ${esc(score.currency)} · corte ${esc(score.cutoff_date)}.</p>
			${table(["Factura", "Vencimiento", "Obligación", "Pagado al vencimiento", "Saldo al corte"], obligationRows, 5)}`;
		const contactBox = metrics.contact_recommended
			? `<div class="alert alert-warning"><strong>Recomendación de contacto:</strong> ${esc(metrics.contact_reason)}<br>Vendedor sugerido: ${esc(metrics.suggested_seller?.seller_name || "Sin vendedor identificado")}.</div>`
			: `<p class="small text-muted">${Number(metrics.distinct_purchase_dates || 0) < 3 ? "No hay tres fechas de compra distintas para estimar la cadencia." : "No supera el intervalo habitual de compra."}</p>`;
		const warnings = (quality.warnings || []).map((warning) => `<li>${esc(warning)}</li>`).join("");
		const balance = profile.balance_at_cutoff || {};
		const meetings = profile.meetings || { upcoming: [], overdue_open: [], available: true };
		const renderMeetings = (heading, rows) => `
			<h6>${heading}</h6>${rows.length ? `<div class="table-responsive"><table class="table table-bordered table-sm"><thead><tr><th>Reunión</th><th>Inicio</th><th>Responsable</th><th>Vendedores / participantes</th><th></th></tr></thead><tbody>${rows.map((meeting) => {
				const participants = (meeting.participants || []).map((person) => esc(person.full_name || person.user || person.email)).filter(Boolean).join(", ");
				return `<tr><td>${esc(meeting.subject || "Reunión")}</td><td>${esc(meeting.starts_on || "—")}</td><td>${esc(meeting.responsible_name || meeting.responsible_user || "—")}</td><td>${participants || "—"}</td><td><button type="button" class="btn btn-xs btn-default" data-open-meeting="${esc(meeting.name)}">Abrir</button></td></tr>`;
			}).join("")}</tbody></table></div>` : '<p class="small text-muted">Sin reuniones.</p>'}`;
		const meetingHtml = meetings.available === false
			? `<div class="alert alert-warning">${esc(meetings.warning || "No se pudo consultar el calendario.")}</div>`
			: `${renderMeetings("Próximas reuniones", meetings.upcoming || [])}${renderMeetings("Reuniones vencidas aún abiertas", meetings.overdue_open || [])}`;
		const packageProposals = profile.package_proposals || {};
		const packageCards = (packageProposals.packages || []).map((suggestion, index) => {
			const packageItems = (suggestion.items || []).map((item) => `<li>${esc(item.item_name)} (${esc(item.item_code)}) · ${Number(item.qty || 0)} uds · ${esc(item.currency || suggestion.currency || "")} ${Number(item.rate || 0).toFixed(2)}/u · stock ${Number(item.stock_qty || 0)}</li>`).join("");
			const warningsForPackage = (suggestion.warnings || []).map((warning) => `<li>${esc(warning)}</li>`).join("");
			const discountText = suggestion.discount_eligible
				? `Descuento vigente sugerido: ${Number(suggestion.suggested_discount_pct || 0)}% (${esc(suggestion.discount_rule_label || "regla actual")})`
				: "Sin descuento sugerido";
			const currentMarginText = suggestion.current_price_margin_pct === null || suggestion.current_price_margin_pct === undefined
				? "Margen del precio vigente no disponible"
				: `Margen del precio vigente: ${Number(suggestion.current_price_margin_pct).toFixed(2)}%`;
			const pricingRuleText = suggestion.pricing_rules_applied ? "El preview actual incluye reglas de precio ERPNext." : "";
			return `<div class="cima-cc-card mb-2"><div class="d-flex justify-content-between align-items-start" style="gap:12px;">
				<div><strong>${esc(suggestion.name)}</strong><div class="small text-muted">${esc(suggestion.source)} · ${suggestion.recurrence_count} compras</div>
				<ul class="small mt-2">${packageItems}</ul><p class="small mb-1">Subtotal actual: ${esc(suggestion.currency || "")} ${Number(suggestion.subtotal || 0).toFixed(2)} · ${discountText}</p>
				<p class="small text-muted">${currentMarginText}${pricingRuleText ? ` · ${pricingRuleText}` : ""}</p>
				${suggestion.estimated_margin_pct === null ? '<p class="small text-muted">Margen después del descuento no disponible.</p>' : `<p class="small text-muted">Margen estimado después del descuento sugerido: ${Number(suggestion.estimated_margin_pct).toFixed(2)}% (mínimo ${Number(suggestion.minimum_margin_pct).toFixed(2)}%).</p>`}
				${warningsForPackage ? `<ul class="small text-warning">${warningsForPackage}</ul>` : ""}</div>
				<button type="button" class="btn btn-sm btn-primary" data-open-package="${index}" ${suggestion.available ? "" : "disabled"}>Abrir en Venta Rápida</button>
			</div></div>`;
		}).join("");
		const packageHtml = packageCards || '<p class="small text-muted">Aún no hay compras repetidas suficientes para sugerir paquetes.</p>';
		const balanceHtml = balance.reliable
			? `<p><strong>Saldo al corte (${esc(balance.as_of)}):</strong><br>${moneyBuckets(balance.by_currency)}</p>`
			: `<div class="alert alert-warning">${esc(balance.note || "No fue posible reconstruir el saldo al corte de forma fiable.")}</div>`;

		return `<div class="cc-profile-content" style="max-height:70vh;overflow:auto;padding-right:6px;">
			<div class="mb-3"><strong>${esc(customer.customer_name)}</strong> · RIF/Cédula: ${esc(customer.tax_id || "—")}<br><span class="small text-muted">Período ${esc(profile.period?.from_date)} a ${esc(profile.period?.to_date)}</span></div>
			<div class="row mb-3">
				<div class="col-sm-3"><div class="cima-cc-kpi"><div class="cima-cc-kpi-label">Compras únicas</div><div class="cima-cc-kpi-val">${metrics.purchase_count || 0}</div></div></div>
				<div class="col-sm-3"><div class="cima-cc-kpi"><div class="cima-cc-kpi-label">Frecuencia media</div><div class="cima-cc-kpi-val">${metrics.average_days_between_purchases === null ? "—" : `${metrics.average_days_between_purchases} días`}</div></div></div>
				<div class="col-sm-3"><div class="cima-cc-kpi"><div class="cima-cc-kpi-label">Última compra</div><div class="cima-cc-kpi-val">${esc(metrics.last_purchase_date || "—")}</div></div></div>
				<div class="col-sm-3"><div class="cima-cc-kpi"><div class="cima-cc-kpi-label">Ticket típico</div><div class="small">${tickets}</div></div></div>
			</div>
			${contactBox}
			<h5>Relación con vendedores</h5>
			${table(["Vendedor", "Compras", "Monto por moneda"], sellerRows, 3)}
			<h5>Consumo de productos</h5>
			${table(["Referencia", "Producto", "Unidades netas", "Venta neta por moneda"], productRows, 4)}
			<div class="row"><div class="col-md-4"><h5>Facturado en el período</h5>${moneyBuckets(profile.billing?.by_currency)}</div>
			<div class="col-md-4"><h5>Cobrado en el período</h5>${moneyBuckets(profile.collections?.by_currency)}</div>
			<div class="col-md-4"><h5>Saldo al corte</h5>${balanceHtml}</div></div>
			<div class="cima-cc-card mt-3"><h5>Score orientativo de crédito</h5><div>${scoreValue}</div>${creditDetails}
			<p class="small text-muted">El score es informativo; no modifica límites, plazos ni condiciones de crédito.</p></div>
			<div class="cima-cc-card mt-3"><h5>Reuniones y seguimiento</h5>${meetingHtml}</div>
			<div class="cima-cc-card mt-3"><h5>Paquetes editables</h5><p class="small text-muted">${esc(packageProposals.note || "Los precios y el stock se revalidan al abrir Venta Rápida. Nada se emite desde esta ficha.")}</p>${packageHtml}</div>
			${warnings ? `<div class="small text-muted"><strong>Calidad del dato</strong><ul>${warnings}</ul></div>` : ""}
		</div>`;
	}

	openPackageInQuickSale(index) {
		const packageSuggestion = this.activeClientPackageProposals[index];
		if (!packageSuggestion || !packageSuggestion.available || !this.activeClientForPackages?.name) {
			frappe.msgprint("El paquete ya no está disponible para abrir. Actualiza la ficha y revisa el stock.");
			return false;
		}
		frappe.cimaClientPackageDraft = {
			customer: this.activeClientForPackages.name,
			customer_name: this.activeClientForPackages.customer_name,
			package_id: packageSuggestion.package_id,
			price_list: packageSuggestion.price_list,
			warehouse: packageSuggestion.warehouse,
			items: packageSuggestion.items.map((item) => ({
				item_code: item.item_code,
				item_name: item.item_name,
				qty: Number(item.qty || 0),
			})),
		};
		frappe.set_route("venta-rapida");
		return true;
	}

	exportCsv() {
		const clients = this.data?.clients || [];
		if (!clients.length) {
			frappe.msgprint("No hay datos para exportar.");
			return;
		}
		const currency = this.data?.summary?.currency || "USD";
		const headers = ["Cliente", "RIF/Cedula", "Facturas", "Moneda", "Total Consumido", "Notas Entrega Pend.", "Vendedor", "Monto por Vendedor", "% Cliente"];
		const lines = [headers.join(",")];
		clients.forEach((c) => {
			(c.by_seller || [{}]).forEach((sb) => {
				lines.push(
					[
						`"${String(c.customer_name || "").replace(/"/g, '""')}"`,
						`"${String(c.rif_cedula || "").replace(/"/g, '""')}"`,
						c.invoice_count || 0,
						`"${currency}"`,
						Number(c.total_consumed || 0).toFixed(2),
						Number(c.pending_dn_amount || 0).toFixed(2),
						`"${String(sb.seller_name || "").replace(/"/g, '""')}"`,
						Number(sb.total_amount || 0).toFixed(2),
						sb.share_pct || 0,
					].join(",")
				);
			});
		});
		const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		a.href = url;
		a.download = "consumo_clientes_por_vendedor.csv";
		a.click();
		URL.revokeObjectURL(url);
	}
}
