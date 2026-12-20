frappe.pages["metricas-ventas"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Métricas de Ventas por Vendedor",
		single_column: true,
	});

	new CimaSalesMetrics(page, wrapper);
};

class CimaSalesMetrics {
	constructor(page, wrapper) {
		this.page = page;
		this.wrapper = $(wrapper);

		const today = frappe.datetime.get_today();
		const monthStart = frappe.datetime.month_start(today);

		this.state = {
			preset: "month",
			from_date: monthStart,
			to_date: today,
			user: "",
			sales_channel: "",
			company: "",
			collection_filter: "all",
			payment_method: "",
			data: null,
		};

		this.renderShell();
		this.bindEvents();
		this.loadMetrics();
	}

	renderShell() {
		const html = `
			<div class="cima-metrics-shell">
				<div class="cima-metrics-hero">
					<div class="cima-hero-brand">
						<img src="/assets/cima_ve/images/cima-logo-blanco.png" alt="CIMA" class="cima-hero-logo" onerror="this.style.display='none'" />
						<div>
							<h2>Métricas de Ventas e Ingresos — Total y por Vendedor</h2>
							<p>Separación exacta sin duplicidad entre <strong>Facturación emitida</strong> (fecha de venta) y <strong>Dinero ingresado</strong> (fecha real de pago).</p>
						</div>
					</div>
					<div class="cima-metrics-actions">
						<button type="button" class="cima-btn-primary" data-action="go-pos">
							+ Facturación Rápida
						</button>
						<button type="button" class="cima-metrics-btn-ghost" data-action="export-csv">
							Exportar CSV (Vendedores)
						</button>
						<button type="button" class="cima-metrics-btn-ghost" data-action="refresh">
							Actualizar
						</button>
					</div>
				</div>

				<div class="cima-metrics-filters">
					<div class="cima-filter-group" style="flex: 1 1 280px;">
						<label>Período rápido</label>
						<div class="cima-preset-pills">
							<button type="button" class="cima-preset-btn" data-preset="today">Hoy</button>
							<button type="button" class="cima-preset-btn" data-preset="week">7 días</button>
							<button type="button" class="cima-preset-btn active" data-preset="month">Este Mes</button>
							<button type="button" class="cima-preset-btn" data-preset="30d">30 días</button>
							<button type="button" class="cima-preset-btn" data-preset="all">Todo</button>
						</div>
					</div>
					<div class="cima-filter-group">
						<label>Desde</label>
						<input type="date" id="cm-from-date" class="form-control input-sm" value="${this.state.from_date}" />
					</div>
					<div class="cima-filter-group">
						<label>Hasta</label>
						<input type="date" id="cm-to-date" class="form-control input-sm" value="${this.state.to_date}" />
					</div>
					<div class="cima-filter-group" style="min-width: 190px;">
						<label>Vendedor (Usuario)</label>
						<select id="cm-user-filter" class="form-control input-sm">
							<option value="">Todos los vendedores</option>
						</select>
					</div>
					<div class="cima-filter-group" style="min-width: 150px;">
						<label>Canal de Venta</label>
						<select id="cm-channel-filter" class="form-control input-sm">
							<option value="">Todos los canales</option>
						</select>
					</div>
					<div class="cima-filter-group" style="min-width: 160px;">
						<label>Empresa</label>
						<select id="cm-company-filter" class="form-control input-sm">
							<option value="">Todas</option>
						</select>
					</div>
				</div>

				<div class="cima-kpi-section">
					<div class="cima-kpi-section-header">
						<div class="cima-kpi-section-title is-sales">📦 Ventas Emitidas en el Período (Facturación por Fecha de Venta)</div>
						<div class="cima-kpi-section-sub">Solo notas emitidas dentro del rango seleccionado — estén pagadas, parciales o pendientes</div>
					</div>
					<div id="cm-kpi-sales-grid" class="cima-kpi-grid"></div>
				</div>

				<div class="cima-kpi-section">
					<div class="cima-kpi-section-header">
						<div class="cima-kpi-section-title is-cash">💵 Dinero Ingresado en el Período (Cobranza Real por Fecha de Pago)</div>
						<div class="cima-kpi-section-sub">Todo el dinero que entró a caja/banco en este rango, separando ventas del período vs. cartera anterior</div>
					</div>
					<div id="cm-kpi-cash-grid" class="cima-kpi-grid"></div>
				</div>

				<div class="cima-reconcile-banner" id="cm-reconcile-banner"></div>

				<div class="cima-metrics-card">
					<div class="cima-metrics-card-header">
						<div class="cima-metrics-card-title">Desglose por Vendedor — Vendido vs. Ingresado</div>
						<div class="text-muted small" id="cm-user-hint">Haz clic en un vendedor para filtrar sus ventas e ingresos (ventas compartidas se reparten según %)</div>
					</div>
					<div class="table-responsive">
						<table class="table table-bordered table-hover">
							<thead>
								<tr>
									<th>Vendedor (Usuario)</th>
									<th class="text-right">Notas Emitidas</th>
									<th class="text-right">Vendido (Período)</th>
									<th>Participación</th>
									<th class="text-right">Cobrado (Estas Ventas)</th>
									<th class="text-right">Pendiente (Estas Ventas)</th>
									<th class="text-right">💵 Ingresado Total</th>
									<th class="text-right">Ingr. Mismo Período</th>
									<th class="text-right">Ingr. Cartera Ant.</th>
									<th class="text-right">Ticket Prom.</th>
								</tr>
							</thead>
							<tbody id="cm-by-user-body">
								<tr><td colspan="10" class="text-center text-muted">Cargando métricas...</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="cima-metrics-grid-2">
					<div class="cima-metrics-card">
						<div class="cima-metrics-card-header">
							<div class="cima-metrics-card-title">Tendencia Diaria: Vendido vs. Ingresado</div>
							<div class="cima-trend-legend">
								<span><span class="cima-legend-dot" style="background:#00ada4;"></span>Vendido</span>
								<span><span class="cima-legend-dot" style="background:#16a34a;"></span>Ingresado</span>
							</div>
						</div>
						<div id="cm-daily-trend"></div>
					</div>
					<div class="cima-metrics-card">
						<div class="cima-metrics-card-header">
							<div class="cima-metrics-card-title">Ingresos por Método de Pago</div>
							<div class="text-muted small">Haz clic en un método para ver su desglose de pagos y captures</div>
						</div>
						<div id="cm-by-payment-method"></div>
					</div>
				</div>

				<div class="cima-metrics-grid-2">
					<div class="cima-metrics-card">
						<div class="cima-metrics-card-header">
							<div class="cima-metrics-card-title">Ventas Emitidas por Canal</div>
						</div>
						<div id="cm-by-channel"></div>
					</div>
					<div class="cima-metrics-card">
						<div class="cima-metrics-card-header">
							<div class="cima-metrics-card-title">Top 10 Clientes (Ventas del Período)</div>
						</div>
						<div id="cm-top-customers"></div>
					</div>
				</div>

				<div class="cima-metrics-card">
					<div class="cima-metrics-card-header">
						<div class="cima-metrics-card-title">Top 10 Productos Vendidos en el Período</div>
					</div>
					<div id="cm-top-items"></div>
				</div>

				<div class="cima-metrics-card">
					<div class="cima-metrics-card-header">
						<div>
							<div class="cima-metrics-card-title">📦 Detalle de Ventas Emitidas en el Período</div>
							<div class="text-muted small">Filtrado estrictamente por fecha de emisión — no incluye pagos de facturas de meses o semanas anteriores</div>
						</div>
						<div class="text-muted small" id="cm-invoices-count"></div>
					</div>
					<div class="table-responsive">
						<table class="table table-bordered table-hover">
							<thead>
								<tr>
									<th>Nota / Doc.</th>
									<th>Fecha Emisión</th>
									<th>Vendedor</th>
									<th>Cliente</th>
									<th>Canal</th>
									<th>Estado Pago</th>
									<th class="text-right">Total Vendido</th>
									<th class="text-right">Cobrado</th>
									<th class="text-right">Pendiente</th>
									<th>Factura / Fiscal</th>
								</tr>
							</thead>
							<tbody id="cm-invoices-body"></tbody>
						</table>
					</div>
				</div>

				<div class="cima-metrics-card" id="cm-collections-card">
					<div class="cima-metrics-card-header">
						<div>
							<div class="cima-metrics-card-title">💵 Detalle de Ingresos / Pagos Registrados en el Período</div>
							<div class="text-muted small">Filtrado estrictamente por fecha real de pago — revisa referencias, bolívares y el capture de cada pago para confirmar</div>
						</div>
						<div class="cima-collections-controls">
							<select id="cm-payment-method-filter" class="form-control input-sm" style="width: auto; min-width: 170px;">
								<option value="">Todos los métodos</option>
							</select>
							<div class="cima-pill-tabs" id="cm-collection-tabs">
								<button type="button" class="cima-pill-tab active" data-col-filter="all">Todos</button>
								<button type="button" class="cima-pill-tab" data-col-filter="same_period">Mismo período</button>
								<button type="button" class="cima-pill-tab" data-col-filter="prior_period">Cartera anterior</button>
							</div>
							<button type="button" class="btn btn-xs btn-default" data-action="export-collections-csv">
								⬇ Exportar CSV (Pagos)
							</button>
						</div>
					</div>
					<div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
						<div class="text-muted small" id="cm-collections-count"></div>
						<div id="cm-active-method-chip"></div>
					</div>
					<div class="table-responsive">
						<table class="table table-bordered table-hover">
							<thead>
								<tr>
									<th>Fecha Pago</th>
									<th>Nota / Pago</th>
									<th>Fecha Venta Orig.</th>
									<th>Origen</th>
									<th>Cliente</th>
									<th>Vendedor</th>
									<th>Método de Pago</th>
									<th>Referencia</th>
									<th>Capture</th>
									<th class="text-right">Monto Ingresado</th>
								</tr>
							</thead>
							<tbody id="cm-collections-body"></tbody>
							<tfoot id="cm-collections-tfoot" class="cima-collections-tfoot"></tfoot>
						</table>
					</div>
				</div>
			</div>
		`;
		this.wrapper.find(".layout-main-section").html(html);
	}

	bindEvents() {
		const root = this.wrapper;

		root.on("click", "[data-action='go-pos']", () => {
			frappe.set_route("venta-rapida");
		});

		root.on("click", "[data-action='refresh']", () => {
			this.loadMetrics();
		});

		root.on("click", "[data-action='export-csv']", () => {
			this.exportByUserCsv();
		});

		root.on("click", "[data-action='export-collections-csv']", () => {
			this.exportCollectionsCsv();
		});

		root.on("click", "[data-preset]", (e) => {
			const preset = $(e.currentTarget).attr("data-preset");
			const today = frappe.datetime.get_today();
			let from = "";
			let to = today;

			if (preset === "today") {
				from = today;
			} else if (preset === "week") {
				from = frappe.datetime.add_days(today, -6);
			} else if (preset === "month") {
				from = frappe.datetime.month_start(today);
			} else if (preset === "30d") {
				from = frappe.datetime.add_days(today, -29);
			} else if (preset === "all") {
				from = "";
				to = "";
			}

			this.state.preset = preset;
			this.state.from_date = from;
			this.state.to_date = to;
			root.find("[data-preset]").removeClass("active");
			$(e.currentTarget).addClass("active");
			root.find("#cm-from-date").val(from);
			root.find("#cm-to-date").val(to);
			this.loadMetrics();
		});

		root.on("change", "#cm-from-date, #cm-to-date", () => {
			this.state.preset = "custom";
			root.find("[data-preset]").removeClass("active");
			this.state.from_date = root.find("#cm-from-date").val() || "";
			this.state.to_date = root.find("#cm-to-date").val() || "";
			this.loadMetrics();
		});

		root.on("change", "#cm-user-filter", (e) => {
			this.state.user = $(e.currentTarget).val() || "";
			this.loadMetrics();
		});

		root.on("change", "#cm-channel-filter", (e) => {
			this.state.sales_channel = $(e.currentTarget).val() || "";
			this.loadMetrics();
		});

		root.on("change", "#cm-company-filter", (e) => {
			this.state.company = $(e.currentTarget).val() || "";
			this.loadMetrics();
		});

		root.on("click", "[data-filter-user]", (e) => {
			const clickedUser = $(e.currentTarget).attr("data-filter-user");
			this.state.user = this.state.user === clickedUser ? "" : clickedUser;
			root.find("#cm-user-filter").val(this.state.user);
			this.loadMetrics();
		});

		root.on("click", "[data-col-filter]", (e) => {
			const filterVal = $(e.currentTarget).attr("data-col-filter") || "all";
			this.state.collection_filter = filterVal;
			root.find("[data-col-filter]").removeClass("active");
			$(e.currentTarget).addClass("active");
			const data = this.state.data || {};
			const cur = (data.summary && data.summary.currency) || "USD";
			this.renderCollections(data.collections || [], cur);
		});

		root.on("click", "[data-filter-method]", (e) => {
			const clickedMethod = $(e.currentTarget).attr("data-filter-method") || "";
			this.state.payment_method = this.state.payment_method === clickedMethod ? "" : clickedMethod;
			const data = this.state.data || {};
			const cur = (data.summary && data.summary.currency) || "USD";
			this.renderByPaymentMethod(data.by_payment_method || [], cur);
			this.renderCollections(data.collections || [], cur);
			if (this.state.payment_method) {
				const target = root.find("#cm-collections-card")[0];
				if (target && target.scrollIntoView) {
					target.scrollIntoView({ behavior: "smooth", block: "start" });
				}
			}
		});

		root.on("change", "#cm-payment-method-filter", (e) => {
			this.state.payment_method = $(e.currentTarget).val() || "";
			const data = this.state.data || {};
			const cur = (data.summary && data.summary.currency) || "USD";
			this.renderByPaymentMethod(data.by_payment_method || [], cur);
			this.renderCollections(data.collections || [], cur);
		});

		root.on("click", "[data-action='clear-method-filter']", () => {
			this.state.payment_method = "";
			const data = this.state.data || {};
			const cur = (data.summary && data.summary.currency) || "USD";
			this.renderByPaymentMethod(data.by_payment_method || [], cur);
			this.renderCollections(data.collections || [], cur);
		});
	}

	fmtMoney(amount, currency = "USD") {
		const num = Number(amount || 0).toLocaleString("en-US", {
			minimumFractionDigits: 2,
			maximumFractionDigits: 2,
		});
		return `${frappe.utils.escape_html(currency)} ${num}`;
	}

	fmtBs(amount) {
		const num = Number(amount || 0).toLocaleString("es-VE", {
			minimumFractionDigits: 2,
			maximumFractionDigits: 2,
		});
		return `Bs ${num}`;
	}

	sanitizeProofUrl(rawUrl) {
		const href = String(rawUrl || "").trim();
		const isLocalPath = href.startsWith("/") && !href.startsWith("//") && !href.includes("\\");
		const isHttpUrl = /^https?:\/\/[^\\/?#\s]+(?:[/?#][^\s]*)?$/i.test(href);
		if (!href || /[\u0000-\u001f\u007f]/.test(href) || (!isLocalPath && !isHttpUrl)) {
			return "";
		}
		return href;
	}

	renderCaptureCell(rawUrl, method, titleText) {
		const href = this.sanitizeProofUrl(rawUrl);
		if (href) {
			return `<a href="${frappe.utils.escape_html(href)}" class="cima-capture-btn" data-cima-capture-url="${frappe.utils.escape_html(href)}" data-cima-title="${frappe.utils.escape_html(titleText || "Capture de pago")}">📎 Ver capture</a>`;
		}
		const lowerMethod = String(method || "").toLowerCase();
		if (lowerMethod.includes("efectivo")) {
			return `<span class="cima-badge-pill cima-badge-info">Efectivo</span>`;
		}
		return `<span class="cima-badge-pill cima-badge-warn">Sin capture</span>`;
	}

	loadMetrics() {
		frappe.call({
			method: "cima_ve.api.sales_metrics.get_sales_metrics",
			args: {
				from_date: this.state.from_date,
				to_date: this.state.to_date,
				user: this.state.user,
				sales_channel: this.state.sales_channel,
				company: this.state.company,
			},
			callback: (r) => {
				if (!r.message) return;
				this.state.data = r.message;
				this.populateFilterOptions(r.message.filter_options || {});
				this.renderAll();
			},
		});
	}

	populateFilterOptions(opts) {
		const userSel = this.wrapper.find("#cm-user-filter");
		const usersHtml =
			`<option value="">Todos los vendedores</option>` +
			(opts.users || [])
				.map(
					(u) =>
						`<option value="${frappe.utils.escape_html(u.user)}">${frappe.utils.escape_html(u.fullname)} (${frappe.utils.escape_html(u.user)})</option>`
				)
				.join("");
		userSel.html(usersHtml).val(this.state.user);

		const chSel = this.wrapper.find("#cm-channel-filter");
		const chHtml =
			`<option value="">Todos los canales</option>` +
			(opts.channels || [])
				.map((c) => `<option value="${frappe.utils.escape_html(c)}">${frappe.utils.escape_html(c)}</option>`)
				.join("");
		chSel.html(chHtml).val(this.state.sales_channel);

		const compSel = this.wrapper.find("#cm-company-filter");
		const compHtml =
			`<option value="">Todas</option>` +
			(opts.companies || [])
				.map((c) => `<option value="${frappe.utils.escape_html(c)}">${frappe.utils.escape_html(c)}</option>`)
				.join("");
		compSel.html(compHtml).val(this.state.company);
	}

	renderAll() {
		const data = this.state.data || {};
		const s = data.summary || {};
		const cs = data.collections_summary || {};
		const cur = s.currency || cs.currency || "USD";

		this.renderKpis(s, cs, cur);
		this.renderByUser(data.by_user || [], cur);
		this.renderDailyTrend(data.daily_trend || [], cur);
		this.renderByPaymentMethod(data.by_payment_method || [], cur);
		this.renderByChannel(data.by_channel || [], cur);
		this.renderTopCustomers(data.top_customers || [], cur);
		this.renderTopItems(data.top_items || [], cur);
		this.renderInvoices(data.invoices || [], cur);
		this.renderCollections(data.collections || [], cur);
	}

	renderKpis(s, cs, cur) {
		const salesCards = [
			{
				cls: "",
				label: "Total Vendido (Período)",
				value: this.fmtMoney(s.total_sales, cur),
				sub: `${s.invoice_count || 0} notas emitidas · Ticket prom.: ${this.fmtMoney(s.avg_ticket, cur)}`,
			},
			{
				cls: "is-cash",
				label: "Cobrado de Estas Ventas",
				value: this.fmtMoney(s.paid_amount, cur),
				sub: `${s.paid_notes_count || 0} pagadas · ${s.partial_notes_count || 0} pago parcial`,
			},
			{
				cls: "is-pending",
				label: "Por Cobrar de Estas Ventas",
				value: this.fmtMoney(s.outstanding_amount, cur),
				sub: `${(s.pending_notes_count || 0) + (s.partial_notes_count || 0)} notas con saldo pendiente`,
			},
			{
				cls: "",
				label: "Actividad del Período",
				value: `${s.unique_sellers || 0} vendedores`,
				sub: `${s.unique_customers || 0} clientes · ${Number(s.total_qty || 0)} ítems · ${s.cashea_count || 0} Cashea`,
			},
		];

		const cashCards = [
			{
				cls: "is-cash",
				label: "Total Ingresado a Caja/Banco",
				value: this.fmtMoney(cs.total_collected, cur),
				sub: `${cs.payment_count || 0} pagos registrados en ${cs.notes_collected_count || 0} notas`,
			},
			{
				cls: "is-cash",
				label: "Ingresos de Ventas del Período",
				value: this.fmtMoney(cs.collected_same_period, cur),
				sub: `${cs.same_period_payment_count || 0} pagos de ventas emitidas en este rango`,
			},
			{
				cls: "is-prior",
				label: "Cobranza de Cartera Anterior",
				value: this.fmtMoney(cs.collected_prior_period, cur),
				sub: `${cs.prior_period_payment_count || 0} pagos de notas emitidas antes del período`,
			},
			{
				cls: "",
				label: "Facturación Fiscal & Cashea",
				value: `${s.fiscal_stamped_count || 0} timbradas`,
				sub: `Cashea: ${this.fmtMoney(s.cashea_total, cur)} · IGTF: ${this.fmtMoney(s.igtf_total, cur)}`,
			},
		];

		const renderGrid = (selector, cards) => {
			this.wrapper.find(selector).html(
				cards
					.map(
						(c) => `
							<div class="cima-kpi-card ${c.cls}">
								<div class="cima-kpi-label">${c.label}</div>
								<div class="cima-kpi-value">${c.value}</div>
								<div class="cima-kpi-sub">${c.sub}</div>
							</div>
						`
					)
					.join("")
			);
		};

		renderGrid("#cm-kpi-sales-grid", salesCards);
		renderGrid("#cm-kpi-cash-grid", cashCards);

		const bannerHtml = `
			<strong>Conciliación exacta (sin duplicidad):</strong>
			Vendido en período (<strong>${this.fmtMoney(s.total_sales, cur)}</strong>) =
			Cobrado de estas ventas (<strong>${this.fmtMoney(s.paid_amount, cur)}</strong>) +
			Pendiente de estas ventas (<strong>${this.fmtMoney(s.outstanding_amount, cur)}</strong>).
			&nbsp;|&nbsp;
			Ingresado a caja en período (<strong>${this.fmtMoney(cs.total_collected, cur)}</strong>) =
			Mismo período (<strong>${this.fmtMoney(cs.collected_same_period, cur)}</strong>) +
			Cartera anterior (<strong>${this.fmtMoney(cs.collected_prior_period, cur)}</strong>).
		`;
		this.wrapper.find("#cm-reconcile-banner").html(bannerHtml);
	}

	renderByUser(rows, cur) {
		const tbody = this.wrapper.find("#cm-by-user-body");
		if (!rows.length) {
			tbody.html(`<tr><td colspan="10" class="text-center text-muted">No hay ventas ni ingresos registrados para los filtros seleccionados.</td></tr>`);
			return;
		}
		tbody.html(
			rows
				.map((r) => {
					const isActive = this.state.user && this.state.user === r.user;
					const pct = Math.min(Math.max(Number(r.share_pct || 0), 0), 100);
					return `
						<tr class="cima-user-row ${isActive ? "active-seller" : ""}" data-filter-user="${frappe.utils.escape_html(r.user)}">
							<td>
								<div><strong>${frappe.utils.escape_html(r.fullname)}</strong></div>
								<div class="text-muted small">${frappe.utils.escape_html(r.user)}</div>
							</td>
							<td class="text-right"><strong>${r.invoice_count}</strong></td>
							<td class="text-right"><strong>${this.fmtMoney(r.total_sales, cur)}</strong></td>
							<td>
								<div class="cima-share-bar-wrap"><div class="cima-share-bar-fill" style="width: ${pct}%;"></div></div>
								<span>${pct.toFixed(1)}%</span>
							</td>
							<td class="text-right">${this.fmtMoney(r.paid_amount, cur)}</td>
							<td class="text-right">${this.fmtMoney(r.outstanding_amount, cur)}</td>
							<td class="text-right"><strong style="color:#15803d;">${this.fmtMoney(r.collected_total, cur)}</strong></td>
							<td class="text-right">${this.fmtMoney(r.collected_same_period, cur)}</td>
							<td class="text-right">${this.fmtMoney(r.collected_prior_period, cur)}</td>
							<td class="text-right">${this.fmtMoney(r.avg_ticket, cur)}</td>
						</tr>
					`;
				})
				.join("")
		);
	}

	renderDailyTrend(rows, cur) {
		const container = this.wrapper.find("#cm-daily-trend");
		if (!rows.length) {
			container.html(`<div class="text-muted text-center p-4">Sin datos de tendencia en el período.</div>`);
			return;
		}
		const maxVal = Math.max(
			...rows.map((r) => Math.max(Number(r.total_sales || 0), Number(r.total_collected || 0))),
			1
		);
		const barsHtml = rows
			.slice(-24)
			.map((r) => {
				const hSales = Number(r.total_sales || 0) > 0 ? Math.max(Math.round((Number(r.total_sales || 0) / maxVal) * 116), 4) : 2;
				const hCash = Number(r.total_collected || 0) > 0 ? Math.max(Math.round((Number(r.total_collected || 0) / maxVal) * 116), 4) : 2;
				const label = (r.date || "").slice(5);
				const title = `${r.date} — Vendido: ${this.fmtMoney(r.total_sales, cur)} (${r.invoice_count} notas) | Ingresado: ${this.fmtMoney(r.total_collected, cur)} (${r.payment_count} pagos: ${this.fmtMoney(r.collected_same_period, cur)} período + ${this.fmtMoney(r.collected_prior_period, cur)} cartera ant.)`;
				return `
					<div class="cima-trend-col" title="${frappe.utils.escape_html(title)}">
						<div class="cima-trend-pair">
							<div class="cima-trend-bar-sales" style="height: ${hSales}px; opacity: ${Number(r.total_sales || 0) > 0 ? 1 : 0.2};"></div>
							<div class="cima-trend-bar-cash" style="height: ${hCash}px; opacity: ${Number(r.total_collected || 0) > 0 ? 1 : 0.2};"></div>
						</div>
						<div class="cima-trend-date">${frappe.utils.escape_html(label)}</div>
					</div>
				`;
			})
			.join("");
		container.html(`<div class="cima-trend-bars">${barsHtml}</div>`);
	}

	renderByPaymentMethod(rows, cur) {
		const container = this.wrapper.find("#cm-by-payment-method");
		const methodSel = this.wrapper.find("#cm-payment-method-filter");
		const availableMethods = rows.map((r) => r.method).filter(Boolean);
		if (this.state.payment_method && !availableMethods.includes(this.state.payment_method)) {
			this.state.payment_method = "";
		}
		methodSel
			.html(
				`<option value="">Todos los métodos</option>` +
					availableMethods
						.map((m) => `<option value="${frappe.utils.escape_html(m)}">${frappe.utils.escape_html(m)}</option>`)
						.join("")
			)
			.val(this.state.payment_method);

		if (!rows.length) {
			container.html(`<div class="text-muted text-center p-4">Sin ingresos registrados en el período.</div>`);
			return;
		}
		container.html(`
			<table class="table table-sm table-bordered table-hover mb-0">
				<thead>
					<tr>
						<th>Método de Pago</th>
						<th class="text-right">Pagos</th>
						<th class="text-right">Ingresado</th>
						<th>%</th>
					</tr>
				</thead>
				<tbody>
					${rows
						.map((r) => {
							const pct = Math.min(Math.max(Number(r.share_pct || 0), 0), 100);
							const isActive = this.state.payment_method && this.state.payment_method === r.method;
							const capCount = Number(r.with_capture_count || 0);
							const capHint = capCount > 0 ? `<div class="text-muted small">📎 ${capCount}/${r.payment_count} con capture</div>` : "";
							return `
								<tr class="cima-method-row ${isActive ? "active-method" : ""}" data-filter-method="${frappe.utils.escape_html(r.method)}" title="Clic para filtrar los pagos de ${frappe.utils.escape_html(r.method)}">
									<td>
										<strong>${frappe.utils.escape_html(r.method)}</strong>
										${capHint}
									</td>
									<td class="text-right">${r.payment_count}</td>
									<td class="text-right"><strong>${this.fmtMoney(r.total_collected, cur)}</strong></td>
									<td>
										<div class="cima-share-bar-wrap" style="width: 65px;"><div class="cima-share-bar-fill" style="width: ${pct}%;"></div></div>
										${pct.toFixed(1)}%
									</td>
								</tr>
							`;
						})
						.join("")}
				</tbody>
			</table>
		`);
	}

	renderByChannel(rows, cur) {
		const container = this.wrapper.find("#cm-by-channel");
		if (!rows.length) {
			container.html(`<div class="text-muted text-center p-4">Sin datos por canal.</div>`);
			return;
		}
		container.html(`
			<table class="table table-sm table-bordered mb-0">
				<thead>
					<tr>
						<th>Canal</th>
						<th class="text-right">Notas</th>
						<th class="text-right">Vendido</th>
						<th>%</th>
					</tr>
				</thead>
				<tbody>
					${rows
						.map((r) => {
							const pct = Math.min(Math.max(Number(r.share_pct || 0), 0), 100);
							return `
								<tr>
									<td><strong>${frappe.utils.escape_html(r.channel)}</strong></td>
									<td class="text-right">${r.invoice_count}</td>
									<td class="text-right">${this.fmtMoney(r.total_sales, cur)}</td>
									<td>
										<div class="cima-share-bar-wrap" style="width: 70px;"><div class="cima-share-bar-fill" style="width: ${pct}%;"></div></div>
										${pct.toFixed(1)}%
									</td>
								</tr>
							`;
						})
						.join("")}
				</tbody>
			</table>
		`);
	}

	renderTopItems(rows, cur) {
		const container = this.wrapper.find("#cm-top-items");
		if (!rows.length) {
			container.html(`<div class="text-muted text-center p-4">Sin productos vendidos en el período.</div>`);
			return;
		}
		container.html(`
			<table class="table table-sm table-bordered mb-0">
				<thead>
					<tr>
						<th>Producto</th>
						<th class="text-right">Cant.</th>
						<th class="text-right">Notas</th>
						<th class="text-right">Total Vendido</th>
					</tr>
				</thead>
				<tbody>
					${rows
						.map(
							(r) => `
								<tr>
									<td>
										<div><strong>${frappe.utils.escape_html(r.item_name)}</strong></div>
										<div class="text-muted small">${frappe.utils.escape_html(r.item_code)}</div>
									</td>
									<td class="text-right">${Number(r.qty || 0)}</td>
									<td class="text-right">${r.invoice_count}</td>
									<td class="text-right"><strong>${this.fmtMoney(r.amount, cur)}</strong></td>
								</tr>
							`
						)
						.join("")}
				</tbody>
			</table>
		`);
	}

	renderTopCustomers(rows, cur) {
		const container = this.wrapper.find("#cm-top-customers");
		if (!rows.length) {
			container.html(`<div class="text-muted text-center p-4">Sin clientes en el período.</div>`);
			return;
		}
		container.html(`
			<table class="table table-sm table-bordered mb-0">
				<thead>
					<tr>
						<th>Cliente</th>
						<th class="text-right">Notas</th>
						<th class="text-right">Vendido</th>
					</tr>
				</thead>
				<tbody>
					${rows
						.map(
							(r) => `
								<tr>
									<td>
										<a href="/app/customer/${encodeURIComponent(r.customer)}"><strong>${frappe.utils.escape_html(r.customer_name)}</strong></a>
									</td>
									<td class="text-right">${r.invoice_count}</td>
									<td class="text-right"><strong>${this.fmtMoney(r.total_sales, cur)}</strong></td>
								</tr>
							`
						)
						.join("")}
				</tbody>
			</table>
		`);
	}

	renderInvoices(rows, cur) {
		this.wrapper.find("#cm-invoices-count").text(`${rows.length} ventas emitidas en este período`);
		const tbody = this.wrapper.find("#cm-invoices-body");
		if (!rows.length) {
			tbody.html(`<tr><td colspan="10" class="text-center text-muted">No se emitieron ventas en el rango seleccionado.</td></tr>`);
			return;
		}
		tbody.html(
			rows
				.map((r) => {
					const invCur = r.currency || cur;
					const docRoute = r.source_doctype === "Sales Invoice" ? "sales-invoice" : "delivery-note";
					const estado = r.ve_ne_estado || "Pendiente";
					const statusCls =
						estado === "Pagada"
							? "cima-badge-ok"
							: estado === "Pago Parcial"
								? "cima-badge-warn"
								: "cima-badge-danger";
					const sharedBadge = r.is_shared
						? ` <span class="cima-badge-pill cima-badge-info">Compartida</span>`
						: "";
					const invoiceCell = r.invoice_name
						? `<a href="/app/sales-invoice/${encodeURIComponent(r.invoice_name)}">${frappe.utils.escape_html(r.invoice_name)}</a>${
								r.ve_numero_control ? `<div class="text-muted small">Ctrl: ${frappe.utils.escape_html(r.ve_numero_control)}</div>` : ""
							}`
						: `<span class="text-muted small">Sin factura aún</span>`;
					const safeProof = this.sanitizeProofUrl(r.screenshot_url);
					const proofInline = safeProof
						? `<div class="mt-1"><a href="${frappe.utils.escape_html(safeProof)}" class="cima-capture-btn" data-cima-capture-url="${frappe.utils.escape_html(safeProof)}" data-cima-title="Capture — ${frappe.utils.escape_html(r.customer_name)} · ${frappe.utils.escape_html(r.name)}">📎 Capture</a></div>`
						: "";
					return `
						<tr>
							<td><a href="/app/${docRoute}/${encodeURIComponent(r.name)}"><strong>${frappe.utils.escape_html(r.name)}</strong></a></td>
							<td>${frappe.utils.escape_html(r.posting_date)}</td>
							<td>
								<div>${frappe.utils.escape_html(r.seller_name)}${sharedBadge}</div>
							</td>
							<td>${frappe.utils.escape_html(r.customer_name)}</td>
							<td>${frappe.utils.escape_html(r.canal_venta)}</td>
							<td>
								<span class="cima-badge-pill ${statusCls}">${frappe.utils.escape_html(estado)}</span>
								${proofInline}
							</td>
							<td class="text-right"><strong>${this.fmtMoney(r.grand_total, invCur)}</strong></td>
							<td class="text-right">${this.fmtMoney(r.paid_amount, invCur)}</td>
							<td class="text-right">${this.fmtMoney(r.outstanding_amount, invCur)}</td>
							<td>${invoiceCell}</td>
						</tr>
					`;
				})
				.join("")
		);
	}

	getFilteredCollections(rows) {
		const mode = this.state.collection_filter || "all";
		const methodFilter = this.state.payment_method || "";
		return (rows || []).filter((r) => {
			if (mode === "same_period" && r.origin_type !== "same_period") return false;
			if (mode === "prior_period" && r.origin_type !== "prior_period") return false;
			if (methodFilter && r.method !== methodFilter) return false;
			return true;
		});
	}

	renderCollections(rows, cur) {
		const filtered = this.getFilteredCollections(rows);
		const sumFiltered = filtered.reduce((acc, r) => acc + Number(r.amount || 0), 0);
		const sumFilteredBs = filtered.reduce((acc, r) => acc + Number(r.amount_bs || 0), 0);

		this.wrapper
			.find("#cm-collections-count")
			.text(
				`Mostrando ${filtered.length} de ${rows.length} pagos registrados — Subtotal vista: ${this.fmtMoney(sumFiltered, cur)}` +
					(sumFilteredBs > 0 ? ` (${this.fmtBs(sumFilteredBs)})` : "")
			);

		const chipBox = this.wrapper.find("#cm-active-method-chip");
		if (this.state.payment_method) {
			chipBox.html(
				`<button type="button" class="cima-active-chip" data-action="clear-method-filter" title="Quitar filtro de método">Método: ${frappe.utils.escape_html(this.state.payment_method)} ✕</button>`
			);
		} else {
			chipBox.empty();
		}

		const tbody = this.wrapper.find("#cm-collections-body");
		const tfoot = this.wrapper.find("#cm-collections-tfoot");
		if (!filtered.length) {
			tbody.html(`<tr><td colspan="10" class="text-center text-muted">No hay pagos registrados para este filtro.</td></tr>`);
			tfoot.empty();
			return;
		}
		tbody.html(
			filtered
				.map((r) => {
					const payCur = r.currency || cur;
					const docRoute = r.source_doctype === "Sales Invoice" ? "sales-invoice" : "delivery-note";
					const originCls = r.is_same_period ? "cima-badge-ok" : "cima-badge-warn";
					const daysHint = !r.is_same_period && r.days_to_pay > 0
						? `<div class="text-muted small">+${r.days_to_pay} días después</div>`
						: "";
					const sharedBadge = r.is_shared
						? ` <span class="cima-badge-pill cima-badge-info">Compartida</span>`
						: "";
					const peLink = r.payment_entry
						? `<div class="small"><a href="/app/payment-entry/${encodeURIComponent(r.payment_entry)}" class="text-muted">${frappe.utils.escape_html(r.payment_entry)}</a></div>`
						: "";
					const bankHint = r.bank
						? `<div class="text-muted small">${frappe.utils.escape_html(r.bank)}</div>`
						: "";
					const bsHint = Number(r.amount_bs || 0) > 0
						? `<div class="text-muted small">${this.fmtBs(r.amount_bs)}${Number(r.exchange_rate || 0) > 0 ? ` · Tasa ${Number(r.exchange_rate).toFixed(2)}` : ""}</div>`
						: "";
					const captureTitle = `Capture — ${r.customer_name || ""} · ${r.note_name || ""} · ${r.method || ""} (${this.fmtMoney(r.amount, payCur)})`;
					const captureCell = this.renderCaptureCell(r.screenshot_url, r.method, captureTitle);
					return `
						<tr>
							<td><strong>${frappe.utils.escape_html(r.paid_date)}</strong></td>
							<td>
								<a href="/app/${docRoute}/${encodeURIComponent(r.note_name)}"><strong>${frappe.utils.escape_html(r.note_name)}</strong></a>
								${peLink}
							</td>
							<td>
								<div>${frappe.utils.escape_html(r.sale_date)}</div>
								${daysHint}
							</td>
							<td><span class="cima-badge-pill ${originCls}">${frappe.utils.escape_html(r.origin_label)}</span></td>
							<td>${frappe.utils.escape_html(r.customer_name)}</td>
							<td>${frappe.utils.escape_html(r.seller_name)}${sharedBadge}</td>
							<td>
								<strong>${frappe.utils.escape_html(r.method)}</strong>
								${bankHint}
							</td>
							<td>${frappe.utils.escape_html(r.reference || "-")}</td>
							<td>${captureCell}</td>
							<td class="text-right">
								<strong style="color:#15803d;">${this.fmtMoney(r.amount, payCur)}</strong>
								${bsHint}
							</td>
						</tr>
					`;
				})
				.join("")
		);
		tfoot.html(`
			<tr>
				<td colspan="9" class="text-right">TOTAL VISTA (${filtered.length} pagos${this.state.payment_method ? ` · ${frappe.utils.escape_html(this.state.payment_method)}` : ""}):</td>
				<td class="text-right">
					<strong style="color:#15803d;">${this.fmtMoney(sumFiltered, cur)}</strong>
					${sumFilteredBs > 0 ? `<div class="text-muted small">${this.fmtBs(sumFilteredBs)}</div>` : ""}
				</td>
			</tr>
		`);
	}

	exportCollectionsCsv() {
		const allRows = (this.state.data && this.state.data.collections) || [];
		const rows = this.getFilteredCollections(allRows);
		if (!rows.length) {
			frappe.msgprint("No hay pagos filtrados para exportar.");
			return;
		}
		const headers = [
			"Fecha Pago",
			"Nota de Entrega",
			"Asiento Pago",
			"Fecha Venta Original",
			"Origen",
			"Cliente",
			"Vendedor",
			"Metodo de Pago",
			"Banco",
			"Referencia",
			"Monto USD",
			"Monto Bs",
			"Tasa",
			"Capture URL",
		];
		const lines = [headers.join(",")];
		rows.forEach((r) => {
			const cols = [
				r.paid_date,
				r.note_name,
				r.payment_entry,
				r.sale_date,
				r.origin_label,
				r.customer_name,
				r.seller_name,
				r.method,
				r.bank,
				r.reference,
				r.amount,
				r.amount_bs,
				r.exchange_rate,
				r.screenshot_url,
			].map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`);
			lines.push(cols.join(","));
		});
		const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		const methodSlug = this.state.payment_method ? `_${this.state.payment_method.toLowerCase().replace(/[^a-z0-9]+/g, "_")}` : "";
		a.href = url;
		a.download = `pagos_ingresados${methodSlug}_${this.state.from_date || "inicio"}_${this.state.to_date || "hoy"}.csv`;
		document.body.appendChild(a);
		a.click();
		document.body.removeChild(a);
		URL.revokeObjectURL(url);
	}

	exportByUserCsv() {
		const rows = (this.state.data && this.state.data.by_user) || [];
		if (!rows.length) {
			frappe.msgprint("No hay datos de vendedores para exportar.");
			return;
		}
		const headers = [
			"Usuario",
			"Nombre",
			"Notas Emitidas",
			"Items",
			"Clientes Unicos",
			"Total Vendido (Periodo)",
			"Participacion %",
			"Cobrado (Ventas Periodo)",
			"Pendiente (Ventas Periodo)",
			"Ingresado Total (Caja)",
			"Ingresado Mismo Periodo",
			"Ingresado Cartera Anterior",
			"Cantidad Pagos",
			"Ticket Promedio",
			"Timbradas",
			"Cashea Cantidad",
			"Cashea Total",
		];
		const lines = [headers.join(",")];
		rows.forEach((r) => {
			const cols = [
				r.user,
				r.fullname,
				r.invoice_count,
				r.total_qty,
				r.unique_customers,
				r.total_sales,
				r.share_pct,
				r.paid_amount,
				r.outstanding_amount,
				r.collected_total,
				r.collected_same_period,
				r.collected_prior_period,
				r.collection_count,
				r.avg_ticket,
				r.fiscal_stamped_count,
				r.cashea_count,
				r.cashea_total,
			].map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`);
			lines.push(cols.join(","));
		});
		const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		a.href = url;
		a.download = `ventas_e_ingresos_por_vendedor_${this.state.from_date || "inicio"}_${this.state.to_date || "hoy"}.csv`;
		document.body.appendChild(a);
		a.click();
		document.body.removeChild(a);
		URL.revokeObjectURL(url);
	}
}
