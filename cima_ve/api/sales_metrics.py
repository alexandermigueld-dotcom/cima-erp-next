from __future__ import annotations

from cima_ve.api._compat import whitelist
from cima_ve.services.sales_metrics_service import (
    compute_separated_sales_and_collections_metrics,
)


def _in_date_bounds(day_str: str, from_date: str, to_date: str) -> bool:
    if not from_date and not to_date:
        return True
    if not day_str:
        return False
    if from_date and day_str < from_date:
        return False
    if to_date and day_str > to_date:
        return False
    return True


@whitelist()
def get_sales_metrics(
    from_date: str = "",
    to_date: str = "",
    user: str = "",
    sales_channel: str = "",
    company: str = "",
    include_returns: int | bool = 0,
) -> dict:
    """Devuelve métricas separadas sin duplicidad:
    1) Ventas Emitidas en el período (por fecha de emisión `posting_date` de Nota de Entrega).
    2) Dinero Ingresado en el período (por fecha real de pago `paid_at`, separando mismo período vs cartera anterior).
    """
    import frappe

    frappe.only_for("System Manager")

    clean_from = str(from_date or "").strip()[:10]
    clean_to = str(to_date or "").strip()[:10]
    clean_user = str(user or "").strip()
    clean_channel = str(sales_channel or "").strip()
    clean_company = str(company or "").strip()

    dn_meta = frappe.get_meta("Delivery Note")
    has_dn_vendedor_user = dn_meta.has_field("ve_vendedor_usuario")
    has_dn_vendedor_name = dn_meta.has_field("ve_vendedor_nombre")
    has_dn_co_user = dn_meta.has_field("ve_co_vendedor_usuario")
    has_dn_co_name = dn_meta.has_field("ve_co_vendedor_nombre")
    has_dn_vendedor_pct = dn_meta.has_field("ve_vendedor_pct")
    has_dn_canal = dn_meta.has_field("canal_venta")
    has_dn_estado = dn_meta.has_field("ve_ne_estado")
    has_dn_fecha_res = dn_meta.has_field("ve_ne_fecha_resolucion")
    has_dn_user_res = dn_meta.has_field("ve_ne_usuario_resolucion")
    has_dn_metodo = dn_meta.has_field("ve_ne_metodo_pago")
    has_dn_ref = dn_meta.has_field("ve_ne_referencia_pago")
    has_dn_banco = dn_meta.has_field("ve_ne_banco_pago")
    has_dn_comprobante = dn_meta.has_field("ve_ne_comprobante_url")
    has_dn_factura = dn_meta.has_field("ve_ne_factura")
    has_dn_monto_total = dn_meta.has_field("ve_ne_monto_total")
    has_dn_monto_pagado = dn_meta.has_field("ve_ne_monto_pagado")
    has_dn_saldo_pend = dn_meta.has_field("ve_ne_saldo_pendiente")
    has_dn_historial = dn_meta.has_field("ve_ne_historial_pagos")
    has_dn_monto_pagado_bs = dn_meta.has_field("ve_ne_monto_pagado_bs")
    has_dn_tasa_cambio = dn_meta.has_field("ve_ne_tasa_cambio")

    dn_conditions = ["dn.docstatus = 1"]
    dn_params: dict = {}

    if has_dn_estado:
        dn_conditions.append("COALESCE(dn.ve_ne_estado, '') != 'Cancelada'")
    if clean_company:
        dn_conditions.append("dn.company = %(company)s")
        dn_params["company"] = clean_company
    if clean_channel and has_dn_canal:
        dn_conditions.append("dn.canal_venta = %(sales_channel)s")
        dn_params["sales_channel"] = clean_channel
    if clean_user:
        if has_dn_vendedor_user:
            primary_expr = "COALESCE(NULLIF(dn.ve_vendedor_usuario, ''), dn.owner) = %(user)s"
            if has_dn_co_user:
                dn_conditions.append(f"({primary_expr} OR COALESCE(dn.ve_co_vendedor_usuario, '') = %(user)s)")
            else:
                dn_conditions.append(primary_expr)
        else:
            dn_conditions.append("dn.owner = %(user)s")
        dn_params["user"] = clean_user

    # Ventana de fechas: incluir notas EMITIDAS en el período O notas con pagos cuya última resolución >= from_date
    if clean_from or clean_to:
        emitted_parts: list[str] = []
        if clean_from:
            emitted_parts.append("dn.posting_date >= %(from_date)s")
            dn_params["from_date"] = clean_from
        if clean_to:
            emitted_parts.append("dn.posting_date <= %(to_date)s")
            dn_params["to_date"] = clean_to
        emitted_sql = " AND ".join(emitted_parts)

        paid_signals: list[str] = []
        if has_dn_estado:
            paid_signals.append("COALESCE(dn.ve_ne_estado, '') IN ('Pagada', 'Pago Parcial')")
        if has_dn_monto_pagado:
            paid_signals.append("COALESCE(dn.ve_ne_monto_pagado, 0) > 0")
        if has_dn_historial:
            paid_signals.append("COALESCE(dn.ve_ne_historial_pagos, '') != ''")

        if paid_signals:
            collected_cond = f"({' OR '.join(paid_signals)})"
            if clean_from and has_dn_fecha_res:
                collected_cond = f"({collected_cond} AND (dn.ve_ne_fecha_resolucion IS NULL OR DATE(dn.ve_ne_fecha_resolucion) >= %(from_date)s))"
            dn_conditions.append(f"(({emitted_sql}) OR {collected_cond})")
        else:
            dn_conditions.append(f"({emitted_sql})")

    dn_select = [
        "dn.name",
        "dn.docstatus",
        "dn.posting_date",
        "dn.owner",
        "dn.customer",
        "dn.customer_name",
        "dn.currency",
        "dn.grand_total",
        "dn.net_total",
        "dn.total_taxes_and_charges",
        "dn.total_qty",
        "COALESCE(NULLIF(dn.ve_vendedor_usuario, ''), dn.owner) AS seller_user" if has_dn_vendedor_user else "dn.owner AS seller_user",
        "dn.ve_vendedor_nombre AS seller_name" if has_dn_vendedor_name else "'' AS seller_name",
        "dn.ve_co_vendedor_usuario AS co_seller_user" if has_dn_co_user else "'' AS co_seller_user",
        "dn.ve_co_vendedor_nombre AS co_seller_name" if has_dn_co_name else "'' AS co_seller_name",
        "dn.ve_vendedor_pct AS ve_vendedor_pct" if has_dn_vendedor_pct else "100 AS ve_vendedor_pct",
        "dn.canal_venta AS canal_venta" if has_dn_canal else "'' AS canal_venta",
        "dn.ve_ne_estado AS ve_ne_estado" if has_dn_estado else "'' AS ve_ne_estado",
        "dn.ve_ne_fecha_resolucion AS ve_ne_fecha_resolucion" if has_dn_fecha_res else "NULL AS ve_ne_fecha_resolucion",
        "dn.ve_ne_usuario_resolucion AS ve_ne_usuario_resolucion" if has_dn_user_res else "'' AS ve_ne_usuario_resolucion",
        "dn.ve_ne_metodo_pago AS ve_ne_metodo_pago" if has_dn_metodo else "'' AS ve_ne_metodo_pago",
        "dn.ve_ne_referencia_pago AS ve_ne_referencia_pago" if has_dn_ref else "'' AS ve_ne_referencia_pago",
        "dn.ve_ne_banco_pago AS ve_ne_banco_pago" if has_dn_banco else "'' AS ve_ne_banco_pago",
        "dn.ve_ne_comprobante_url AS ve_ne_comprobante_url" if has_dn_comprobante else "'' AS ve_ne_comprobante_url",
        "dn.ve_ne_factura AS ve_ne_factura" if has_dn_factura else "'' AS ve_ne_factura",
        "dn.ve_ne_monto_total AS ve_ne_monto_total" if has_dn_monto_total else "0 AS ve_ne_monto_total",
        "dn.ve_ne_monto_pagado AS ve_ne_monto_pagado" if has_dn_monto_pagado else "0 AS ve_ne_monto_pagado",
        "dn.ve_ne_saldo_pendiente AS ve_ne_saldo_pendiente" if has_dn_saldo_pend else "0 AS ve_ne_saldo_pendiente",
        "dn.ve_ne_historial_pagos AS ve_ne_historial_pagos" if has_dn_historial else "'' AS ve_ne_historial_pagos",
        "dn.ve_ne_monto_pagado_bs AS ve_ne_monto_pagado_bs" if has_dn_monto_pagado_bs else "0 AS ve_ne_monto_pagado_bs",
        "dn.ve_ne_tasa_cambio AS ve_ne_tasa_cambio" if has_dn_tasa_cambio else "0 AS ve_ne_tasa_cambio",
    ]

    dn_rows = frappe.db.sql(
        f"""
        SELECT {", ".join(dn_select)}
        FROM `tabDelivery Note` dn
        WHERE {" AND ".join(dn_conditions)}
        ORDER BY dn.posting_date DESC, dn.creation DESC
        """,
        dn_params,
        as_dict=True,
    )

    si_meta = frappe.get_meta("Sales Invoice")
    has_si_vendedor_user = si_meta.has_field("ve_vendedor_usuario")
    has_si_vendedor_name = si_meta.has_field("ve_vendedor_nombre")
    has_si_canal = si_meta.has_field("canal_venta")
    has_si_igtf = si_meta.has_field("ve_igtf_amount")
    has_si_fiscal_status = si_meta.has_field("ve_fiscal_status")
    has_si_control = si_meta.has_field("ve_numero_control")
    has_si_cashea_id = si_meta.has_field("cashea_order_id")
    has_si_cashea_status = si_meta.has_field("cashea_status")

    # Hidratar metadatos fiscales y de Cashea de las facturas vinculadas (ve_ne_factura)
    linked_si_names = sorted({r.get("ve_ne_factura") for r in dn_rows if r.get("ve_ne_factura")})
    si_extra_map: dict[str, dict] = {}
    if linked_si_names:
        si_fields = ["name", "total_taxes_and_charges"]
        if has_si_igtf:
            si_fields.append("ve_igtf_amount")
        if has_si_fiscal_status:
            si_fields.append("ve_fiscal_status")
        if has_si_control:
            si_fields.append("ve_numero_control")
        if has_si_cashea_id:
            si_fields.append("cashea_order_id")
        if has_si_cashea_status:
            si_fields.append("cashea_status")
        for srow in frappe.get_all(
            "Sales Invoice",
            filters={"name": ["in", linked_si_names], "docstatus": 1},
            fields=si_fields,
            limit_page_length=2000,
        ):
            si_extra_map[srow["name"]] = srow

    notes: list[dict] = []
    emitted_dn_names: list[str] = []
    for r in dn_rows:
        r["_source_doctype"] = "Delivery Note"
        si_info = si_extra_map.get(r.get("ve_ne_factura") or "")
        if si_info:
            r["ve_igtf_amount"] = si_info.get("ve_igtf_amount") or 0
            r["ve_fiscal_status"] = si_info.get("ve_fiscal_status") or ""
            r["ve_numero_control"] = si_info.get("ve_numero_control") or ""
            r["cashea_order_id"] = si_info.get("cashea_order_id") or ""
            r["cashea_status"] = si_info.get("cashea_status") or ""
            if not float(r.get("total_taxes_and_charges") or 0):
                r["total_taxes_and_charges"] = si_info.get("total_taxes_and_charges") or 0
        notes.append(r)
        if _in_date_bounds(str(r.get("posting_date") or "")[:10], clean_from, clean_to):
            emitted_dn_names.append(r["name"])

    # Incluir también Sales Invoices independientes (sin Delivery Note vinculada) si existieran, sin duplicar jamás
    include_ret_flag = bool(int(include_returns)) if isinstance(include_returns, (int, str)) else bool(include_returns)
    si_conditions = ["si.docstatus = 1"]
    si_params: dict = {}
    if not include_ret_flag:
        si_conditions.append("si.is_return = 0")
    if has_dn_factura:
        si_conditions.append(
            "NOT EXISTS (SELECT 1 FROM `tabDelivery Note` dn_ref WHERE dn_ref.ve_ne_factura = si.name AND dn_ref.docstatus = 1)"
        )
    if clean_from:
        si_conditions.append("si.posting_date >= %(from_date)s")
        si_params["from_date"] = clean_from
    if clean_to:
        si_conditions.append("si.posting_date <= %(to_date)s")
        si_params["to_date"] = clean_to
    if clean_company:
        si_conditions.append("si.company = %(company)s")
        si_params["company"] = clean_company
    if clean_channel and has_si_canal:
        si_conditions.append("si.canal_venta = %(sales_channel)s")
        si_params["sales_channel"] = clean_channel
    if clean_user:
        if has_si_vendedor_user:
            si_conditions.append("COALESCE(NULLIF(si.ve_vendedor_usuario, ''), si.owner) = %(user)s")
        else:
            si_conditions.append("si.owner = %(user)s")
        si_params["user"] = clean_user

    si_select = [
        "si.name",
        "si.docstatus",
        "si.posting_date",
        "si.owner",
        "si.customer",
        "si.customer_name",
        "si.currency",
        "si.grand_total",
        "si.net_total",
        "si.total_taxes_and_charges",
        "si.paid_amount",
        "si.outstanding_amount",
        "si.total_qty",
        "COALESCE(NULLIF(si.ve_vendedor_usuario, ''), si.owner) AS seller_user" if has_si_vendedor_user else "si.owner AS seller_user",
        "si.ve_vendedor_nombre AS seller_name" if has_si_vendedor_name else "'' AS seller_name",
        "si.canal_venta AS canal_venta" if has_si_canal else "'' AS canal_venta",
        "si.ve_igtf_amount AS ve_igtf_amount" if has_si_igtf else "0 AS ve_igtf_amount",
        "si.ve_fiscal_status AS ve_fiscal_status" if has_si_fiscal_status else "'' AS ve_fiscal_status",
        "si.ve_numero_control AS ve_numero_control" if has_si_control else "'' AS ve_numero_control",
        "si.cashea_order_id AS cashea_order_id" if has_si_cashea_id else "'' AS cashea_order_id",
        "si.cashea_status AS cashea_status" if has_si_cashea_status else "'' AS cashea_status",
    ]
    standalone_sis = frappe.db.sql(
        f"""
        SELECT {", ".join(si_select)}
        FROM `tabSales Invoice` si
        WHERE {" AND ".join(si_conditions)}
        ORDER BY si.posting_date DESC, si.creation DESC
        """,
        si_params,
        as_dict=True,
    )
    standalone_si_names: list[str] = []
    for srow in standalone_sis:
        srow["_source_doctype"] = "Sales Invoice"
        srow["ve_ne_factura"] = srow["name"]
        notes.append(srow)
        standalone_si_names.append(srow["name"])

    # Resolver nombres completos de vendedores y co-vendedores
    user_ids = set()
    for row in notes:
        if row.get("seller_user"):
            user_ids.add(row["seller_user"])
        if row.get("co_seller_user"):
            user_ids.add(row["co_seller_user"])
    fullname_map: dict[str, str] = {}
    if user_ids:
        for u in frappe.get_all(
            "User",
            filters={"name": ["in", list(user_ids)]},
            fields=["name", "full_name"],
        ):
            fullname_map[u["name"]] = u.get("full_name") or u["name"]

    for row in notes:
        su = row.get("seller_user") or row.get("owner") or ""
        if not row.get("seller_name"):
            row["seller_name"] = fullname_map.get(su, su)
        cu = row.get("co_seller_user") or ""
        if cu and not row.get("co_seller_name"):
            row["co_seller_name"] = fullname_map.get(cu, cu)

    # Ítems estrictamente de las ventas emitidas en el período
    note_items: list[dict] = []
    if emitted_dn_names:
        note_items.extend(
            frappe.get_all(
                "Delivery Note Item",
                filters={"parent": ["in", emitted_dn_names]},
                fields=["parent", "item_code", "item_name", "qty", "amount"],
                limit_page_length=5000,
            )
        )
    if standalone_si_names:
        note_items.extend(
            frappe.get_all(
                "Sales Invoice Item",
                filters={"parent": ["in", standalone_si_names]},
                fields=["parent", "item_code", "item_name", "qty", "amount"],
                limit_page_length=5000,
            )
        )

    companies = frappe.get_all(
        "Company",
        fields=["name", "default_currency"],
        order_by="creation asc",
        limit_page_length=20,
    )
    default_currency = companies[0]["default_currency"] if companies and companies[0].get("default_currency") else "USD"

    metrics = compute_separated_sales_and_collections_metrics(
        notes=notes,
        note_items=note_items,
        from_date=clean_from,
        to_date=clean_to,
        filter_user=clean_user,
        default_currency=default_currency,
    )

    # Opciones de filtro (todos los vendedores activos en Delivery Notes y Sales Invoices)
    all_user_ids: set[str] = {frappe.session.user}
    dn_seller_sql = (
        "SELECT DISTINCT COALESCE(NULLIF(ve_vendedor_usuario, ''), owner) AS user_id FROM `tabDelivery Note` WHERE docstatus = 1"
        if has_dn_vendedor_user
        else "SELECT DISTINCT owner AS user_id FROM `tabDelivery Note` WHERE docstatus = 1"
    )
    for r in frappe.db.sql(dn_seller_sql, as_dict=True):
        if r.get("user_id"):
            all_user_ids.add(r["user_id"])
    if has_dn_co_user:
        for r in frappe.db.sql(
            "SELECT DISTINCT ve_co_vendedor_usuario AS user_id FROM `tabDelivery Note` WHERE docstatus = 1 AND COALESCE(ve_co_vendedor_usuario, '') != ''",
            as_dict=True,
        ):
            if r.get("user_id"):
                all_user_ids.add(r["user_id"])

    seller_options = []
    if all_user_ids:
        u_docs = frappe.get_all(
            "User",
            filters={"name": ["in", sorted(all_user_ids)]},
            fields=["name", "full_name"],
            order_by="full_name asc",
        )
        seller_options = [
            {"user": u["name"], "fullname": u.get("full_name") or u["name"]}
            for u in u_docs
        ]

    channels: list[str] = []
    if has_dn_canal:
        raw_opts = dn_meta.get_field("canal_venta").options or ""
        channels = [opt.strip() for opt in raw_opts.splitlines() if opt.strip()]
    if not channels and has_si_canal:
        raw_opts = si_meta.get_field("canal_venta").options or ""
        channels = [opt.strip() for opt in raw_opts.splitlines() if opt.strip()]

    metrics["filter_options"] = {
        "users": seller_options,
        "channels": channels,
        "companies": [c["name"] for c in companies],
        "current_user": frappe.session.user,
    }
    return metrics
