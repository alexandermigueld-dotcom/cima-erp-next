from __future__ import annotations

from cima_ve.api._compat import whitelist
from cima_ve.services.client_consumption_service import (
    build_customer_package_suggestions,
    compute_client_consumption,
    compute_client_profile,
)


def _get_customer_meetings(customer_name: str) -> dict:
    import frappe
    from frappe.utils import today

    if not frappe.has_permission("Event", "read"):
        return {"upcoming": [], "overdue_open": [], "available": False, "warning": "Sin permiso para consultar el calendario."}
    event_meta = frappe.get_meta("Event")
    if not event_meta.has_field("reference_doctype") or not event_meta.has_field("reference_docname"):
        return {"upcoming": [], "overdue_open": [], "available": False, "warning": "El Event instalado no tiene referencias nativas al cliente."}

    event_names = {
        row.name
        for row in frappe.get_list(
            "Event",
            filters={"reference_doctype": "Customer", "reference_docname": customer_name},
            fields=["name"],
            page_length=500,
        )
    }
    participant_field = event_meta.get_field("event_participants")
    participant_rows = []
    if participant_field and participant_field.options:
        participant_meta = frappe.get_meta(participant_field.options)
        if participant_meta.has_field("reference_doctype") and participant_meta.has_field("reference_docname"):
            participant_fields = ["parent", "reference_doctype", "reference_docname"]
            participant_fields.extend(field for field in ("email", "attending") if participant_meta.has_field(field))
            participant_rows = frappe.get_all(
                participant_field.options,
                filters={"reference_doctype": "Customer", "reference_docname": customer_name},
                fields=participant_fields,
                limit_page_length=1000,
            )
            event_names.update(row.parent for row in participant_rows if row.parent)
    if not event_names:
        return {"upcoming": [], "overdue_open": [], "available": True, "warning": ""}

    events = frappe.get_list(
        "Event",
        filters={"name": ["in", sorted(event_names)]},
        fields=["name", "subject", "starts_on", "ends_on", "status", "owner"],
        order_by="starts_on asc",
        page_length=500,
    )
    participants_by_event: dict[str, list[dict]] = {}
    for row in participant_rows:
        if str(row.get("attending") or "").lower() == "no":
            continue
        participants_by_event.setdefault(row.parent, []).append(
            {
                "doctype": row.reference_doctype,
                "name": row.reference_docname,
                "email": row.get("email") or "",
            }
        )
    user_names = {row.owner for row in events if row.owner}
    user_names.update(
        person["name"] for people in participants_by_event.values() for person in people if person["doctype"] == "User"
    )
    participant_emails = {
        person["email"] for people in participants_by_event.values() for person in people if person["email"]
    }
    users = []
    if user_names or participant_emails:
        filters = {"enabled": 1, "user_type": "System User"}
        user_ors = []
        if user_names:
            user_ors.append(["User", "name", "in", sorted(user_names)])
        if participant_emails:
            user_ors.append(["User", "email", "in", sorted(participant_emails)])
        users = frappe.get_all(
            "User", filters=filters, or_filters=user_ors,
            fields=["name", "full_name", "email"], limit_page_length=1000,
        )
    user_by_name = {row.name: row for row in users}
    user_by_email = {row.email: row for row in users if row.email}

    today_iso = str(today())[:10]
    upcoming = []
    overdue_open = []
    for event in events:
        status = str(event.status or "Open")
        if status.lower() in {"closed", "completed", "cancelled", "canceled"}:
            continue
        start = str(event.starts_on or "")[:10]
        end = str(event.ends_on or event.starts_on or "")[:10]
        people = []
        for participant in participants_by_event.get(event.name, []):
            person = user_by_name.get(participant["name"]) if participant["doctype"] == "User" else user_by_email.get(participant["email"])
            people.append(
                {
                    "user": person.name if person else participant["name"],
                    "full_name": (person.full_name or person.name) if person else participant["email"],
                    "email": participant["email"],
                }
            )
        owner = user_by_name.get(event.owner)
        record = {
            "name": event.name,
            "subject": event.subject,
            "starts_on": event.starts_on,
            "ends_on": event.ends_on,
            "status": status,
            "responsible_user": event.owner,
            "responsible_name": (owner.full_name or owner.name) if owner else event.owner,
            "participants": people,
        }
        if start >= today_iso:
            upcoming.append(record)
        elif end and end < today_iso and status.lower() == "open":
            overdue_open.append(record)
    return {"upcoming": upcoming, "overdue_open": overdue_open, "available": True, "warning": ""}


def _build_customer_packages(
    customer_name: str,
    from_iso: str,
    to_iso: str,
    delivery_notes: list[dict],
    invoices: list[dict],
    delivery_note_items: list[dict],
    invoice_items: list[dict],
) -> dict:
    import frappe
    from cima_ve.api.seller_pos import get_seller_bootstrap, preview_cart_pricing

    bootstrap = get_seller_bootstrap()
    price_list = str(bootstrap.get("default_price_list") or "")
    warehouse = str(bootstrap.get("default_warehouse") or "")
    price_lists = bootstrap.get("price_lists") or []
    price_list_row = next((row for row in price_lists if row.get("name") == price_list), {})
    price_currency = str(price_list_row.get("currency") or "USD")
    company = str(bootstrap.get("company") or "")
    company_currency = frappe.db.get_value("Company", company, "default_currency") if company else ""
    settings = frappe.get_single("Cima VE Settings")
    minimum_margin_pct = float(
        settings.package_min_margin_pct
        if settings.meta.has_field("package_min_margin_pct") and settings.package_min_margin_pct is not None
        else 15
    )
    auto_discount_enabled = bool(int(bootstrap.get("auto_discount_enabled", 1)))
    auto_discount_tiers = bootstrap.get("auto_discount_tiers") or []

    linked_invoice_names = {
        str(note.get("ve_ne_factura") or "").strip()
        for note in delivery_notes
        if note.get("ve_ne_factura")
    }
    linked_invoice_names.update(
        str(invoice.get("name") or "")
        for invoice in invoices
        if invoice.get("delivery_note")
    )
    linked_invoice_names.update(
        str(row.get("parent") or "")
        for row in invoice_items
        if row.get("delivery_note")
    )

    dn_items_by_parent: dict[str, list[dict]] = {}
    invoice_items_by_parent: dict[str, list[dict]] = {}
    for row in delivery_note_items:
        dn_items_by_parent.setdefault(str(row.get("parent") or ""), []).append(row)
    for row in invoice_items:
        invoice_items_by_parent.setdefault(str(row.get("parent") or ""), []).append(row)
    baskets = []
    for note in delivery_notes:
        posting = str(note.get("posting_date") or "")[:10]
        if bool(note.get("is_return")) or not from_iso <= posting <= to_iso:
            continue
        rows = dn_items_by_parent.get(str(note.get("name") or ""), [])
        if rows:
            baskets.append(
                {
                    "transaction_id": note.get("name"),
                    "currency": note.get("base_currency") or company_currency or price_currency,
                    "items": [{"item_code": row.get("item_code"), "qty": row.get("qty")} for row in rows],
                }
            )
    for invoice in invoices:
        invoice_name = str(invoice.get("name") or "")
        posting = str(invoice.get("posting_date") or "")[:10]
        if (
            bool(invoice.get("is_return"))
            or invoice_name in linked_invoice_names
            or not from_iso <= posting <= to_iso
        ):
            continue
        rows = invoice_items_by_parent.get(invoice_name, [])
        if rows:
            baskets.append(
                {
                    "transaction_id": invoice_name,
                    "currency": invoice.get("base_currency") or company_currency or price_currency,
                    "items": [{"item_code": row.get("item_code"), "qty": row.get("qty")} for row in rows],
                }
            )
    if not baskets:
        return {"packages": [], "price_list": price_list, "warehouse": warehouse, "minimum_margin_pct": minimum_margin_pct}

    item_codes = sorted({str(item.get("item_code") or "") for basket in baskets for item in basket["items"] if item.get("item_code")})
    items = frappe.get_list(
        "Item",
        filters={"item_code": ["in", item_codes], "disabled": 0},
        fields=["item_code", "item_name", "valuation_rate"],
        page_length=2000,
    ) if item_codes else []
    item_by_code = {item.item_code: item for item in items}
    bin_rows = frappe.get_list(
        "Bin",
        filters={"item_code": ["in", item_codes], "warehouse": warehouse},
        fields=["item_code", "actual_qty", "valuation_rate"],
        page_length=2000,
    ) if item_codes and warehouse else []
    bin_by_code = {row.item_code: row for row in bin_rows}

    settings_rate = 0.0
    if settings.meta.has_field("fx_adjusted_rate"):
        settings_rate = float(settings.fx_adjusted_rate or 0)
    if settings_rate <= 0 and settings.meta.has_field("fx_bcv_rate"):
        settings_rate = float(settings.fx_bcv_rate or 0)

    def cost_in_price_currency(base_cost: float) -> float | None:
        if base_cost <= 0 or not company_currency or not price_currency:
            return None
        if company_currency == price_currency:
            return base_cost
        if company_currency in {"VES", "VEF"} and price_currency == "USD" and settings_rate > 0:
            return base_cost / settings_rate
        if company_currency == "USD" and price_currency in {"VES", "VEF"} and settings_rate > 0:
            return base_cost * settings_rate
        return None

    inventory = []
    for code in item_codes:
        item = item_by_code.get(code)
        bin_row = bin_by_code.get(code)
        base_cost = float((bin_row or {}).get("valuation_rate") or 0) or float((item or {}).get("valuation_rate") or 0)
        converted_cost = cost_in_price_currency(base_cost)
        inventory.append(
            {
                "item_code": code,
                "item_name": (item or {}).get("item_name") or code,
                "stock_qty": float((bin_row or {}).get("actual_qty") or 0),
                "price": 1,
                "currency": price_currency,
                "unit_cost_price_currency": converted_cost,
                "cost_reliable": converted_cost is not None,
            }
        )
    settings_tiers = auto_discount_tiers
    provisional = build_customer_package_suggestions(
        baskets,
        inventory,
        auto_discount_tiers=settings_tiers,
        auto_discount_enabled=auto_discount_enabled,
        minimum_margin_pct=minimum_margin_pct,
    )

    package_results = []
    for package in provisional:
        try:
            preview = preview_cart_pricing(
                items=[{"item_code": row["item_code"], "qty": row["qty"]} for row in package["items"]],
                customer=customer_name,
                price_list=price_list,
                warehouse=warehouse,
            )
        except Exception:
            preview = None
        preview_items = {row.get("item_code"): row for row in (preview or {}).get("items", [])}
        package_inventory = []
        for item in inventory:
            priced = preview_items.get(item["item_code"])
            if not any(row["item_code"] == item["item_code"] for row in package["items"]):
                continue
            package_inventory.append(
                {
                    **item,
                    "price": float((priced or {}).get("rate") or 0),
                    "currency": str((preview or {}).get("currency") or item["currency"]),
                    "pricing_rules": str((priced or {}).get("pricing_rules") or ""),
                    "price_list_rate": float((priced or {}).get("price_list_rate") or 0),
                }
            )
        package_basket = {
            "transaction_id": package["package_id"],
            "currency": str((preview or {}).get("currency") or price_currency),
            "items": [{"item_code": row["item_code"], "qty": row["qty"]} for row in package["items"]],
        }
        repriced = build_customer_package_suggestions(
            [package_basket],
            package_inventory,
            auto_discount_tiers=settings_tiers,
            auto_discount_enabled=auto_discount_enabled,
            minimum_margin_pct=minimum_margin_pct,
            min_recurrences=1,
        )
        result = next((row for row in repriced if row["package_id"].startswith("recurrent-")), None)
        if not result:
            result = dict(package)
            result["discount_eligible"] = False
            result["suggested_discount_pct"] = 0
            result["suggested_discount_amount"] = 0
            result["warnings"] = list(result.get("warnings", [])) + ["No fue posible recalcular los precios vigentes en el POS."]
        else:
            result.update(
                {
                    "package_id": package["package_id"],
                    "name": package["name"],
                    "source": package["source"],
                    "recurrence_count": package["recurrence_count"],
                    "pricing_rules_applied": any(bool(row.get("pricing_rules")) for row in preview_items.values()),
                }
            )
            for line in result["items"]:
                priced = preview_items.get(line["item_code"]) or {}
                line["price_list_rate"] = float(priced.get("price_list_rate") or 0)
                line["pricing_rules"] = str(priced.get("pricing_rules") or "")
        result["price_list"] = price_list
        result["warehouse"] = warehouse
        result["minimum_margin_pct"] = minimum_margin_pct
        package_results.append(result)

    return {
        "packages": package_results,
        "price_list": price_list,
        "warehouse": warehouse,
        "currency": price_currency,
        "minimum_margin_pct": minimum_margin_pct,
        "note": "Propuestas editables. No generan documentos ni reservan stock; los precios y la disponibilidad se revalidan al emitir en Venta Rápida.",
    }


@whitelist()
def get_client_consumption(
    from_date: str = "",
    to_date: str = "",
    seller: str = "",
    search: str = "",
    page: int = 1,
    page_size: int = 25,
) -> dict:
    """Devuelve el consumo por cliente y cuánto ha comprado cada cliente a cada vendedor."""
    import frappe

    frappe.only_for("System Manager")
    from frappe.utils import add_days, getdate, today
    if not from_date and not to_date:
        to_date = today()
        from_date = add_days(to_date, -89)
    elif not from_date or not to_date:
        frappe.throw("Selecciona ambas fechas para filtrar el período.")
    try:
        start = getdate(from_date)
        end = getdate(to_date)
    except Exception:
        frappe.throw("El período de consumo no contiene fechas válidas.")
    if start > end:
        frappe.throw("La fecha inicial no puede ser posterior a la fecha final.")
    if (end - start).days > 730:
        frappe.throw("El período máximo permitido para la lista es de 730 días.")
    from_date, to_date = start.isoformat(), end.isoformat()

    si_meta = frappe.get_meta("Sales Invoice")
    has_si_user = si_meta.has_field("ve_vendedor_usuario")
    has_si_name = si_meta.has_field("ve_vendedor_nombre")
    company = frappe.defaults.get_user_default("Company") or frappe.db.get_value(
        "Company", {}, "name", order_by="creation asc"
    )
    default_currency = frappe.db.get_value("Company", company, "default_currency") if company else "USD"
    invoice_conversion_expr = (
        "COALESCE(NULLIF(si.conversion_rate, 0), 1)" if si_meta.has_field("conversion_rate") else "1"
    )
    invoice_base_total_expr = (
        "si.base_grand_total" if si_meta.has_field("base_grand_total")
        else f"(si.grand_total * {invoice_conversion_expr})"
    )
    invoice_base_paid_expr = (
        "si.base_paid_amount" if si_meta.has_field("base_paid_amount")
        else f"(si.paid_amount * {invoice_conversion_expr})"
    )
    invoice_base_outstanding_expr = (
        "si.base_outstanding_amount" if si_meta.has_field("base_outstanding_amount")
        else f"(si.outstanding_amount * {invoice_conversion_expr})"
    )

    si_conditions = ["si.docstatus = 1", "si.is_return = 0", "si.company = %(company)s"]
    params: dict = {"company": company, "currency": default_currency}

    if from_date:
        si_conditions.append("si.posting_date >= %(from_date)s")
        params["from_date"] = from_date
    if to_date:
        si_conditions.append("si.posting_date <= %(to_date)s")
        params["to_date"] = to_date
    if seller:
        if has_si_user:
            si_conditions.append("COALESCE(NULLIF(si.ve_vendedor_usuario, ''), si.owner) = %(seller)s")
        else:
            si_conditions.append("si.owner = %(seller)s")
        params["seller"] = seller
    if search:
        si_conditions.append("(si.customer LIKE %(q)s OR si.customer_name LIKE %(q)s)")
        params["q"] = f"%{search.strip()}%"

    invoices = frappe.db.sql(
        f"""
        SELECT
            si.name, si.posting_date, si.owner, si.customer, si.customer_name,
            %(currency)s AS currency, {invoice_base_total_expr} AS grand_total,
            {invoice_base_paid_expr} AS paid_amount, {invoice_base_outstanding_expr} AS outstanding_amount, si.total_qty,
            {"COALESCE(NULLIF(si.ve_vendedor_usuario, ''), si.owner)" if has_si_user else "si.owner"} AS seller_user,
            {"si.ve_vendedor_nombre" if has_si_name else "''"} AS seller_name
        FROM `tabSales Invoice` si
        INNER JOIN `tabCompany` company ON company.name = si.company
        WHERE {" AND ".join(si_conditions)}
        """,
        params,
        as_dict=True,
    )

    dn_meta = frappe.get_meta("Delivery Note")
    has_dn_user = dn_meta.has_field("ve_vendedor_usuario")
    has_dn_name = dn_meta.has_field("ve_vendedor_nombre")
    has_dn_estado = dn_meta.has_field("ve_ne_estado")

    dn_conversion_expr = (
        "COALESCE(NULLIF(dn.conversion_rate, 0), 1)" if dn_meta.has_field("conversion_rate") else "1"
    )
    dn_base_total_expr = (
        "dn.base_grand_total" if dn_meta.has_field("base_grand_total")
        else f"(dn.grand_total * {dn_conversion_expr})"
    )
    dn_base_net_expr = (
        "dn.base_net_total" if dn_meta.has_field("base_net_total")
        else f"(dn.net_total * {dn_conversion_expr})"
    )
    dn_conditions = ["dn.docstatus = 1", "dn.company = %(company)s"]
    if has_dn_estado:
        dn_conditions.append("COALESCE(NULLIF(dn.ve_ne_estado, ''), 'Pendiente') = 'Pendiente'")
    if from_date:
        dn_conditions.append("dn.posting_date >= %(from_date)s")
    if to_date:
        dn_conditions.append("dn.posting_date <= %(to_date)s")
    if seller:
        if has_dn_user:
            dn_conditions.append("COALESCE(NULLIF(dn.ve_vendedor_usuario, ''), dn.owner) = %(seller)s")
        else:
            dn_conditions.append("dn.owner = %(seller)s")
    if search:
        dn_conditions.append("(dn.customer LIKE %(q)s OR dn.customer_name LIKE %(q)s)")

    delivery_notes = frappe.db.sql(
        f"""
        SELECT
            dn.name, dn.posting_date, dn.owner, dn.customer, dn.customer_name,
            %(currency)s AS currency, {dn_base_net_expr} AS net_total, {dn_base_total_expr} AS grand_total,
            {"COALESCE(NULLIF(dn.ve_vendedor_usuario, ''), dn.owner)" if has_dn_user else "dn.owner"} AS seller_user,
            {"dn.ve_vendedor_nombre" if has_dn_name else "''"} AS seller_name
        FROM `tabDelivery Note` dn
        INNER JOIN `tabCompany` company ON company.name = dn.company
        WHERE {" AND ".join(dn_conditions)}
        """,
        params,
        as_dict=True,
    )

    all_user_ids = {
        row.get("seller_user")
        for row in (invoices + delivery_notes)
        if row.get("seller_user")
    }
    fullname_map: dict[str, str] = {}
    if all_user_ids:
        for u in frappe.get_all("User", filters={"name": ["in", list(all_user_ids)]}, fields=["name", "full_name"]):
            fullname_map[u["name"]] = u.get("full_name") or u["name"]

    for row in invoices + delivery_notes:
        if not row.get("seller_name") and row.get("seller_user"):
            row["seller_name"] = fullname_map.get(row["seller_user"], row["seller_user"])

    cust_ids = sorted({row.get("customer") for row in (invoices + delivery_notes) if row.get("customer")})
    customer_meta: dict[str, dict] = {}
    if cust_ids:
        cust_fields = ["name", "customer_name", "tax_id"]
        if frappe.get_meta("Customer").has_field("ve_rif_cedula"):
            cust_fields.append("ve_rif_cedula")
        for c in frappe.get_all("Customer", filters={"name": ["in", cust_ids]}, fields=cust_fields):
            customer_meta[c["name"]] = c

    result = compute_client_consumption(
        invoices=invoices,
        delivery_notes=delivery_notes,
        customer_meta=customer_meta,
        default_currency=default_currency,
        page=page,
        page_size=page_size,
    )
    result["filter_options"] = {
        "sellers": [
            {"user": uid, "fullname": fullname_map.get(uid, uid)}
            for uid in sorted(all_user_ids)
        ]
    }
    return result


@whitelist()
def get_client_profile(customer: str, from_date: str = "", to_date: str = "") -> dict:
    """Load a single customer profile and credit analysis on demand."""
    import frappe

    frappe.only_for("System Manager")
    from frappe.utils import add_days, getdate, today
    customer_name = str(customer or "").strip()
    if not customer_name:
        frappe.throw("Selecciona un cliente.")
    customer_doc = frappe.get_doc("Customer", customer_name)
    frappe.has_permission("Customer", "read", doc=customer_doc, throw=True)

    try:
        end = getdate(to_date) if to_date else getdate(today())
        start = getdate(from_date) if from_date else getdate(add_days(end, -89))
    except Exception:
        frappe.throw("El período de análisis no contiene fechas válidas.")
    if start > end:
        frappe.throw("La fecha inicial no puede ser posterior a la fecha final.")
    if (end - start).days > 730:
        frappe.throw("El período máximo permitido para la ficha es de 730 días.")
    from_iso, to_iso = start.isoformat(), end.isoformat()

    invoice_meta = frappe.get_meta("Sales Invoice")
    invoice_seller_expr = (
        "COALESCE(NULLIF(si.ve_vendedor_usuario, ''), si.owner)"
        if invoice_meta.has_field("ve_vendedor_usuario") else "si.owner"
    )
    invoice_seller_name_expr = "si.ve_vendedor_nombre" if invoice_meta.has_field("ve_vendedor_nombre") else "''"
    invoice_delivery_note_expr = "si.delivery_note" if invoice_meta.has_field("delivery_note") else "''"
    invoice_conversion_expr = (
        "COALESCE(NULLIF(si.conversion_rate, 0), 1)"
        if invoice_meta.has_field("conversion_rate") else "1"
    )
    invoice_base_total_expr = (
        "si.base_grand_total" if invoice_meta.has_field("base_grand_total")
        else f"(si.grand_total * {invoice_conversion_expr})"
    )
    invoice_base_outstanding_expr = (
        "si.base_outstanding_amount" if invoice_meta.has_field("base_outstanding_amount")
        else f"(si.outstanding_amount * {invoice_conversion_expr})"
    )
    invoices = frappe.db.sql(
        f"""
        SELECT si.name, si.docstatus, si.posting_date, si.due_date, si.owner, si.customer,
            si.customer_name, si.currency, si.grand_total, si.outstanding_amount,
            si.is_return, si.return_against, si.total_qty,
            {invoice_conversion_expr} AS conversion_rate,
            {invoice_base_total_expr} AS base_grand_total,
            {invoice_base_outstanding_expr} AS base_outstanding_amount,
            company.default_currency AS base_currency,
            {invoice_seller_expr} AS seller_user,
            {invoice_seller_name_expr} AS seller_name,
            {invoice_delivery_note_expr} AS delivery_note
        FROM `tabSales Invoice` si
        INNER JOIN `tabCompany` company ON company.name = si.company
        WHERE si.customer = %(customer)s AND si.docstatus = 1 AND si.posting_date <= %(to_date)s
        ORDER BY si.posting_date desc, si.name desc
        LIMIT 10000
        """,
        {"customer": customer_name, "to_date": to_iso},
        as_dict=True,
    )

    note_meta = frappe.get_meta("Delivery Note")
    note_seller_expr = (
        "COALESCE(NULLIF(dn.ve_vendedor_usuario, ''), dn.owner)"
        if note_meta.has_field("ve_vendedor_usuario") else "dn.owner"
    )
    note_seller_name_expr = "dn.ve_vendedor_nombre" if note_meta.has_field("ve_vendedor_nombre") else "''"
    note_invoice_expr = "dn.ve_ne_factura" if note_meta.has_field("ve_ne_factura") else "''"
    note_conversion_expr = (
        "COALESCE(NULLIF(dn.conversion_rate, 0), 1)"
        if note_meta.has_field("conversion_rate") else "1"
    )
    note_base_total_expr = (
        "dn.base_grand_total" if note_meta.has_field("base_grand_total")
        else f"(dn.grand_total * {note_conversion_expr})"
    )
    note_return_expr = "dn.is_return" if note_meta.has_field("is_return") else "0"
    delivery_notes = frappe.db.sql(
        f"""
        SELECT dn.name, dn.docstatus, dn.posting_date, dn.owner, dn.customer, dn.customer_name,
            dn.currency, dn.grand_total, {note_conversion_expr} AS conversion_rate,
            {note_base_total_expr} AS base_grand_total,
            company.default_currency AS base_currency,
            {note_return_expr} AS is_return,
            {note_invoice_expr} AS ve_ne_factura,
            {note_seller_expr} AS seller_user,
            {note_seller_name_expr} AS seller_name
        FROM `tabDelivery Note` dn
        INNER JOIN `tabCompany` company ON company.name = dn.company
        WHERE dn.customer = %(customer)s AND dn.docstatus = 1 AND dn.posting_date <= %(to_date)s
        ORDER BY dn.posting_date desc, dn.name desc
        LIMIT 10000
        """,
        {"customer": customer_name, "to_date": to_iso},
        as_dict=True,
    )

    period_invoice_names = [
        row.name for row in invoices
        if from_iso <= str(row.posting_date or "")[:10] <= to_iso
    ]
    period_note_names = [
        row.name for row in delivery_notes
        if from_iso <= str(row.posting_date or "")[:10] <= to_iso
    ]
    invoice_by_name = {row.name: row for row in invoices}
    note_by_name = {row.name: row for row in delivery_notes}
    invoice_item_meta = frappe.get_meta("Sales Invoice Item")
    invoice_item_delivery_note_expr = (
        "delivery_note" if invoice_item_meta.has_field("delivery_note") else ""
    )
    has_invoice_item_dn_detail = invoice_item_meta.has_field("dn_detail")
    invoice_item_amount_field = "base_net_amount" if invoice_item_meta.has_field("base_net_amount") else "base_amount"
    invoice_item_fields = ["parent", "item_code", "item_name", "qty", invoice_item_amount_field]
    if invoice_item_delivery_note_expr:
        invoice_item_fields.append(invoice_item_delivery_note_expr)
    if has_invoice_item_dn_detail:
        invoice_item_fields.append("dn_detail")
    invoice_items = frappe.get_all(
        "Sales Invoice Item",
        filters={"parent": ["in", period_invoice_names], "docstatus": 1},
        fields=invoice_item_fields,
        limit_page_length=10000,
    ) if period_invoice_names else []
    dn_detail_names = [row.get("dn_detail") for row in invoice_items if row.get("dn_detail")]
    note_by_dn_detail = {}
    if dn_detail_names:
        for detail in frappe.get_all(
            "Delivery Note Item",
            filters={"name": ["in", dn_detail_names]},
            fields=["name", "parent"],
            limit_page_length=10000,
        ):
            note_by_dn_detail[detail.name] = detail.parent
    for row in invoice_items:
        row["base_amount"] = row.get(invoice_item_amount_field) or 0
        row["delivery_note"] = row.get("delivery_note") or note_by_dn_detail.get(row.get("dn_detail")) or ""
        parent_invoice = invoice_by_name.get(row.parent)
        row["base_currency"] = (parent_invoice or {}).get("base_currency") or ""
    dn_item_meta = frappe.get_meta("Delivery Note Item")
    dn_item_amount_field = "base_net_amount" if dn_item_meta.has_field("base_net_amount") else "base_amount"
    delivery_note_items = frappe.get_all(
        "Delivery Note Item",
        filters={"parent": ["in", period_note_names], "docstatus": 1},
        fields=["parent", "item_code", "item_name", "qty", dn_item_amount_field],
        limit_page_length=10000,
    ) if period_note_names else []
    for row in delivery_note_items:
        row["base_amount"] = row.get(dn_item_amount_field) or 0
        parent_note = note_by_name.get(row.parent)
        row["base_currency"] = (parent_note or {}).get("base_currency") or ""
        row["is_return"] = bool((parent_note or {}).get("is_return"))

    payment_rows = []
    payment_entry_meta = frappe.get_meta("Payment Entry")
    payment_ref_meta = frappe.get_meta("Payment Entry Reference")
    if payment_entry_meta.has_field("payment_type") and payment_ref_meta.has_field("allocated_amount"):
        payment_rows = frappe.db.sql(
            f"""
            SELECT reference.reference_name AS invoice, payment.posting_date,
                SUM(reference.allocated_amount * {invoice_conversion_expr}) AS amount_base,
                company.default_currency AS base_currency
            FROM `tabPayment Entry Reference` reference
            INNER JOIN `tabPayment Entry` payment ON payment.name = reference.parent
            INNER JOIN `tabSales Invoice` si ON si.name = reference.reference_name
            INNER JOIN `tabCompany` company ON company.name = si.company
            WHERE reference.reference_doctype = 'Sales Invoice'
                AND si.customer = %(customer)s AND si.docstatus = 1
                AND payment.docstatus = 1 AND payment.payment_type = 'Receive'
                AND payment.posting_date <= %(to_date)s
            GROUP BY reference.reference_name, payment.posting_date, company.default_currency
            ORDER BY payment.posting_date asc, reference.reference_name asc
            """,
            {"customer": customer_name, "to_date": to_iso},
            as_dict=True,
        )

    collection_amount_expr = (
        "payment.base_paid_amount" if payment_entry_meta.has_field("base_paid_amount")
        else f"(payment.paid_amount * COALESCE(NULLIF(payment.source_exchange_rate, 0), 1))"
    )
    collection_rows = frappe.db.sql(
        f"""
        SELECT payment.posting_date, {collection_amount_expr} AS amount_base,
            company.default_currency AS base_currency
        FROM `tabPayment Entry` payment
        INNER JOIN `tabCompany` company ON company.name = payment.company
        WHERE payment.party_type = 'Customer' AND payment.party = %(customer)s
            AND payment.payment_type = 'Receive' AND payment.docstatus = 1
            AND payment.posting_date BETWEEN %(from_date)s AND %(to_date)s
        ORDER BY payment.posting_date asc, payment.name asc
        """,
        {"customer": customer_name, "from_date": from_iso, "to_date": to_iso},
        as_dict=True,
    )

    journal_adjustment_count = 0
    if frappe.db.table_exists("Journal Entry Account"):
        journal_adjustment_count = frappe.db.sql(
            """
            SELECT COUNT(*) AS count
            FROM `tabJournal Entry Account` entry
            INNER JOIN `tabJournal Entry` journal ON journal.name = entry.parent
            INNER JOIN `tabSales Invoice` invoice ON invoice.name = entry.reference_name
            WHERE entry.reference_type = 'Sales Invoice' AND invoice.customer = %s
                AND journal.docstatus = 1 AND journal.posting_date <= %s
            """,
            (customer_name, to_iso),
            as_dict=True,
        )[0].count

    companies = frappe.get_list("Company", fields=["default_currency"], order_by="creation asc", page_length=1)
    default_currency = companies[0].default_currency if companies and companies[0].default_currency else "USD"
    payment_schema_available = (
        payment_entry_meta.has_field("payment_type")
        and payment_ref_meta.has_field("allocated_amount")
        and payment_ref_meta.has_field("reference_doctype")
        and payment_ref_meta.has_field("reference_name")
    )
    balance_reliable = (
        len(invoices) < 10000
        and len(delivery_notes) < 10000
        and payment_schema_available
        and int(journal_adjustment_count or 0) == 0
        and all(not row.is_return or row.return_against for row in invoices)
    )
    try:
        result = compute_client_profile(
            delivery_notes=delivery_notes,
            invoices=invoices,
            payments=payment_rows,
            delivery_note_items=delivery_note_items,
            invoice_items=invoice_items,
            from_date=from_iso,
            to_date=to_iso,
            default_currency=default_currency,
            balance_reliable=balance_reliable,
            collections=collection_rows,
        )
    except ValueError as exc:
        frappe.throw(str(exc))
    if int(journal_adjustment_count or 0):
        result["quality"]["warnings"].append(
            "Hay asientos manuales aplicados a facturas; no se puntúa el crédito con un saldo reconstruido incompleto."
        )
    if any(row.is_return and not row.return_against for row in invoices):
        result["quality"]["warnings"].append(
            "Hay devoluciones sin factura original vinculada; el saldo al corte no se considera fiable."
        )
    if len(invoices) >= 10000 or len(delivery_notes) >= 10000:
        result["purchase_metrics"]["contact_recommended"] = False
        result["purchase_metrics"]["contact_reason"] = "El historial supera el máximo consultado; la cadencia no se usa para recomendar contacto."
        result["quality"]["enough_purchase_dates_for_cadence"] = False
        result["quality"]["warnings"].append(
            "El historial supera el máximo consultado; los saldos y el score se muestran como datos insuficientes."
        )
    result["customer"] = {
        "name": customer_doc.name,
        "customer_name": customer_doc.customer_name,
        "tax_id": customer_doc.get("ve_rif_cedula") or customer_doc.get("tax_id") or "",
    }
    result["meetings"] = _get_customer_meetings(customer_name)
    result["package_proposals"] = _build_customer_packages(
        customer_name,
        from_iso,
        to_iso,
        delivery_notes,
        invoices,
        delivery_note_items,
        invoice_items,
    )
    return result
