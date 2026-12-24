from __future__ import annotations


def send_weekly_bi_stockout_alert() -> dict:
    """Tarea programada semanal: envía alertas de productos con stock menor al lead time de China."""
    import frappe
    from cima_ve.api.bi import compute_bi_snapshot
    from cima_ve.services.bi_service import build_weekly_stockout_email_html

    settings = frappe.get_single("Cima VE Settings")
    if not getattr(settings, "bi_weekly_alerts_enabled", 1):
        return {"sent": False, "reason": "disabled"}

    raw_emails = str(getattr(settings, "bi_alert_emails", "") or "").strip()
    recipients = [e.strip() for e in raw_emails.split(",") if e.strip()]
    if not recipients:
        return {"sent": False, "reason": "no_recipients"}

    analysis = compute_bi_snapshot()
    critical = analysis["critical_items"]
    if not critical:
        return {"sent": False, "reason": "no_critical_items"}

    html = build_weekly_stockout_email_html(analysis)
    frappe.sendmail(
        recipients=recipients,
        subject=f"[CIMA BI] Alerta Semanal: {len(critical)} productos críticos (China {analysis['config']['china_lead_time_days']}d)",
        message=html,
    )
    return {"sent": True, "critical_count": len(critical), "recipients": recipients}


def send_monday_overdue_delivery_notes_alert(force: bool = False) -> dict:
    """Tarea programada (Lunes): envía reporte por correo de Notas de Entrega vencidas sin pago completo."""
    import frappe
    from frappe.utils import today
    from cima_ve.services.delivery_note_service import (
        DEFAULT_NOTIFICATION_EMAILS,
        build_overdue_delivery_notes_email_html,
        filter_overdue_delivery_notes,
        parse_notification_emails,
    )

    settings = frappe.get_single("Cima VE Settings")
    if not force and settings.meta.has_field("overdue_dn_weekly_alerts_enabled"):
        if not int(getattr(settings, "overdue_dn_weekly_alerts_enabled", 1) or 0):
            return {"sent": False, "reason": "disabled"}

    raw_emails = ""
    if settings.meta.has_field("overdue_dn_alert_emails"):
        raw_emails = str(getattr(settings, "overdue_dn_alert_emails", "") or "").strip()
    if not raw_emails and settings.meta.has_field("notify_order_email"):
        raw_emails = str(getattr(settings, "notify_order_email", "") or "").strip()
    recipients = parse_notification_emails(raw_emails or ", ".join(DEFAULT_NOTIFICATION_EMAILS))

    dn_meta = frappe.get_meta("Delivery Note")
    if not dn_meta.has_field("ve_ne_fecha_vencimiento"):
        return {"sent": False, "reason": "missing_due_date_field"}

    ref_date = str(today())
    rows = frappe.db.sql(
        """
        SELECT
            dn.name,
            dn.docstatus,
            dn.posting_date,
            dn.customer,
            dn.customer_name,
            dn.grand_total,
            dn.net_total,
            dn.owner,
            COALESCE(NULLIF(dn.ve_vendedor_usuario, ''), dn.owner) AS seller_user,
            dn.ve_vendedor_nombre AS seller_name,
            dn.ve_ne_estado,
            dn.ve_ne_fecha_vencimiento,
            dn.ve_ne_factura,
            dn.ve_ne_monto_total,
            dn.ve_ne_monto_pagado,
            dn.ve_ne_saldo_pendiente,
            dn.ve_ne_historial_pagos
        FROM `tabDelivery Note` dn
        WHERE dn.docstatus = 1
          AND COALESCE(dn.ve_ne_estado, 'Pendiente') IN ('Pendiente', 'Pago Parcial')
          AND dn.ve_ne_fecha_vencimiento IS NOT NULL
          AND dn.ve_ne_fecha_vencimiento < %(ref_date)s
        ORDER BY dn.ve_ne_fecha_vencimiento ASC, dn.creation ASC
        """,
        {"ref_date": ref_date},
        as_dict=True,
    )

    for r in rows:
        if not r.get("seller_name") and r.get("seller_user"):
            r["seller_name"] = frappe.utils.get_fullname(r["seller_user"]) or r["seller_user"]

    overdue = filter_overdue_delivery_notes(rows, reference_date=ref_date)
    if not overdue:
        return {"sent": False, "reason": "no_overdue_notes"}

    total_pending = round(sum(float(n.get("remaining_amount") or 0.0) for n in overdue), 2)
    html_body = build_overdue_delivery_notes_email_html(overdue, reference_date=ref_date)
    frappe.sendmail(
        recipients=recipients,
        subject=f"[CIMA VE] Reporte Lunes: {len(overdue)} Notas de Entrega vencidas (${total_pending:,.2f} pendiente)",
        message=html_body,
        now=True,
    )
    return {
        "sent": True,
        "overdue_count": len(overdue),
        "total_pending": total_pending,
        "recipients": recipients,
    }


def _get_credit_reminder_settings(settings) -> dict:
    from cima_ve.services.credit_reminders_service import (
        DEFAULT_CREDIT_REMINDER_OFFSETS,
        parse_reminder_offsets,
    )

    enabled = (
        bool(int(getattr(settings, "credit_due_reminders_enabled", 1) or 0))
        if settings.meta.has_field("credit_due_reminders_enabled")
        else True
    )
    raw_days = (
        getattr(settings, "credit_due_reminder_days", "")
        if settings.meta.has_field("credit_due_reminder_days")
        else ""
    )
    offsets = parse_reminder_offsets(raw_days or list(DEFAULT_CREDIT_REMINDER_OFFSETS))
    send_wa = (
        bool(int(getattr(settings, "credit_due_reminder_send_whatsapp", 1) or 0))
        if settings.meta.has_field("credit_due_reminder_send_whatsapp")
        else True
    )
    send_email = (
        bool(int(getattr(settings, "credit_due_reminder_send_email", 1) or 0))
        if settings.meta.has_field("credit_due_reminder_send_email")
        else True
    )
    webhook_url = (
        str(getattr(settings, "whatsapp_webhook_url", "") or "").strip()
        if settings.meta.has_field("whatsapp_webhook_url")
        else ""
    )
    store_wa = (
        str(getattr(settings, "notify_whatsapp_number", "") or "").strip()
        if settings.meta.has_field("notify_whatsapp_number")
        else "+584243472198"
    ) or "+584243472198"
    payment_info = {
        "pago_movil_info": getattr(settings, "pago_movil_info", "") if settings.meta.has_field("pago_movil_info") else "",
        "binance_pay_info": getattr(settings, "binance_pay_info", "") if settings.meta.has_field("binance_pay_info") else "",
        "zelle_info": getattr(settings, "zelle_info", "") if settings.meta.has_field("zelle_info") else "",
        "bank_transfer_info": getattr(settings, "bank_transfer_info", "") if settings.meta.has_field("bank_transfer_info") else "",
    }
    token = ""
    if webhook_url:
        try:
            token = settings.get_password("whatsapp_api_token") or ""
        except Exception:
            token = ""

    return {
        "enabled": enabled,
        "offsets": offsets,
        "send_whatsapp": send_wa,
        "send_email": send_email,
        "webhook_url": webhook_url,
        "whatsapp_token": token,
        "store_whatsapp": store_wa,
        "payment_info": payment_info,
    }


def _get_staff_linked_customers() -> set[str]:
    import frappe

    if not frappe.db.table_exists("Cima Staff Account"):
        return set()
    rows = frappe.get_all(
        "Cima Staff Account",
        filters={"is_active": 1},
        pluck="linked_customer",
        limit_page_length=200,
    ) or []
    return {str(c or "").strip() for c in rows if str(c or "").strip()}


def _dispatch_credit_reminder_for_note(
    dn_doc,
    *,
    offset_days: int,
    cfg: dict,
    bs_rate: float,
    override_email: str = "",
    override_phone: str = "",
    send_email: bool = True,
    send_whatsapp: bool = True,
    record_milestone: bool = True,
    milestone_key_override: str = "",
) -> dict:
    import base64
    import frappe
    from frappe.utils import now_datetime
    from cima_ve.api.delivery_notes import (
        _generate_delivery_note_pdf_bytes_for_doc,
        _post_whatsapp_webhook,
        _resolve_customer_email,
        _resolve_customer_phone,
    )
    from cima_ve.services.credit_reminders_service import (
        build_credit_due_reminder_payload,
        compute_note_remaining_usd,
        normalize_whatsapp_phone,
        record_sent_reminder,
    )

    note_dict = {
        "grand_total": getattr(dn_doc, "grand_total", 0),
        "net_total": getattr(dn_doc, "net_total", 0),
        "ve_ne_monto_total": getattr(dn_doc, "ve_ne_monto_total", 0),
        "ve_ne_monto_pagado": getattr(dn_doc, "ve_ne_monto_pagado", 0),
        "ve_ne_saldo_pendiente": getattr(dn_doc, "ve_ne_saldo_pendiente", 0),
    }
    total_usd, paid_usd, remaining_usd = compute_note_remaining_usd(note_dict)

    client_email = (
        (override_email or "").strip()
        or str(getattr(dn_doc, "ve_ne_cliente_email", "") or "").strip()
        or _resolve_customer_email(dn_doc.customer)
        or ""
    ).strip()
    raw_phone = (
        (override_phone or "").strip()
        or str(getattr(dn_doc, "ve_ne_cliente_telefono", "") or "").strip()
        or _resolve_customer_phone(dn_doc.customer)
        or ""
    ).strip()
    client_phone = normalize_whatsapp_phone(raw_phone)

    payload = build_credit_due_reminder_payload(
        delivery_note=dn_doc.name,
        customer_name=getattr(dn_doc, "customer_name", None) or dn_doc.customer,
        posting_date=str(getattr(dn_doc, "posting_date", "") or ""),
        due_date=str(getattr(dn_doc, "ve_ne_fecha_vencimiento", "") or ""),
        total_usd=total_usd,
        paid_usd=paid_usd,
        remaining_usd=remaining_usd,
        offset_days=offset_days,
        bs_rate=bs_rate,
        customer_phone=client_phone,
        store_whatsapp=cfg["store_whatsapp"],
        payment_info=cfg["payment_info"],
    )

    pdf_bytes = _generate_delivery_note_pdf_bytes_for_doc(
        dn_doc,
        bs_rate=bs_rate,
        client_email=client_email,
        client_phone=client_phone,
    )
    pdf_filename = f"Nota_de_Entrega_{dn_doc.name}.pdf"
    pdf_attachments = [{"fname": pdf_filename, "fcontent": pdf_bytes}] if pdf_bytes else None
    pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii") if pdf_bytes else ""

    email_sent = False
    if send_email and client_email and "@" in client_email:
        try:
            frappe.sendmail(
                recipients=[client_email],
                subject=payload["subject"],
                message=payload["html"],
                attachments=pdf_attachments,
                now=True,
            )
            email_sent = True
        except Exception:
            frappe.log_error(frappe.get_traceback(), f"Cima VE Credit Reminder Email Error ({dn_doc.name})")

    whatsapp_sent = False
    if send_whatsapp and client_phone and cfg.get("webhook_url"):
        wa_payload = {
            "event": "credit_due_reminder",
            "recipient_type": "client",
            "chat_id": "",
            "to": client_phone,
            "message": payload["whatsapp_text"],
            "delivery_note": dn_doc.name,
            "customer_name": getattr(dn_doc, "customer_name", None) or dn_doc.customer,
            "due_date": str(getattr(dn_doc, "ve_ne_fecha_vencimiento", "") or "")[:10],
            "remaining_usd": remaining_usd,
            "offset_days": offset_days,
            "milestone": payload["milestone_key"],
            "milestone_label": payload["milestone_label"],
        }
        if pdf_b64:
            wa_payload["pdf_filename"] = pdf_filename
            wa_payload["pdf_base64"] = pdf_b64
            wa_payload["media_type"] = "application/pdf"
        try:
            whatsapp_sent = _post_whatsapp_webhook(cfg["webhook_url"], cfg.get("whatsapp_token") or "", wa_payload)
        except Exception:
            frappe.log_error(frappe.get_traceback(), f"Cima VE Credit Reminder WhatsApp Error ({dn_doc.name})")

    milestone_key = milestone_key_override or payload["milestone_key"]
    if record_milestone and (email_sent or whatsapp_sent):
        sent_at = str(now_datetime())
        if dn_doc.meta.has_field("ve_ne_recordatorios_enviados"):
            raw_log = getattr(dn_doc, "ve_ne_recordatorios_enviados", "") or ""
            _, new_log_json = record_sent_reminder(
                raw_log,
                milestone_key,
                sent_at=sent_at,
                email_sent=email_sent,
                whatsapp_sent=whatsapp_sent,
                recipient_email=client_email,
                recipient_phone=client_phone,
            )
            dn_doc.db_set("ve_ne_recordatorios_enviados", new_log_json, update_modified=False)
        channels_txt = " + ".join(
            ch for ch, ok in [("WhatsApp", whatsapp_sent), ("Correo", email_sent)] if ok
        )
        try:
            dn_doc.flags.ignore_permissions = True
            dn_doc.add_comment(
                "Comment",
                f"[CIMA-REMINDER:{milestone_key}] Recordatorio de vencimiento ({payload['milestone_label']}) enviado por {channels_txt} "
                f"(Saldo: ${remaining_usd:,.2f} | Tel: {client_phone or '-'} | Email: {client_email or '-'}).",
            )
        except Exception:
            pass

    return {
        "delivery_note": dn_doc.name,
        "customer_name": getattr(dn_doc, "customer_name", None) or dn_doc.customer,
        "due_date": str(getattr(dn_doc, "ve_ne_fecha_vencimiento", "") or "")[:10],
        "remaining_usd": remaining_usd,
        "milestone_key": payload["milestone_key"],
        "milestone_label": payload["milestone_label"],
        "email_sent": email_sent,
        "whatsapp_sent": whatsapp_sent,
        "client_email": client_email,
        "client_phone": client_phone,
        "whatsapp_url": payload["whatsapp_url"],
        "whatsapp_text": payload["whatsapp_text"],
        "subject": payload["subject"],
    }


def send_daily_credit_due_reminders(reference_date: str = "", dry_run: bool = False, force: bool = False) -> dict:
    """Tarea programada diaria (9:00 AM): envía recordatorios por WhatsApp y correo a clientes
    con facturas/Notas de Entrega a crédito en los hitos (-5, -2, -1, 0, +3, +5 días respecto al vencimiento)."""
    import frappe
    from frappe.utils import today
    from cima_ve.api.delivery_notes import _get_exchange_rate_snapshot
    from cima_ve.services.credit_reminders_service import select_notes_for_credit_reminders

    settings = frappe.get_single("Cima VE Settings")
    cfg = _get_credit_reminder_settings(settings)
    if not force and not dry_run and not cfg["enabled"]:
        return {"ok": True, "enabled": False, "sent_count": 0, "reason": "disabled"}

    dn_meta = frappe.get_meta("Delivery Note")
    if not dn_meta.has_field("ve_ne_fecha_vencimiento"):
        return {"ok": False, "sent_count": 0, "reason": "missing_due_date_field"}

    has_log_field = dn_meta.has_field("ve_ne_recordatorios_enviados")
    has_canal = dn_meta.has_field("canal_venta")
    has_origen = dn_meta.has_field("ve_ne_origen")
    has_email = dn_meta.has_field("ve_ne_cliente_email")
    has_phone = dn_meta.has_field("ve_ne_cliente_telefono")

    ref_date = (reference_date or str(today())).strip()[:10]
    rows = frappe.db.sql(
        f"""
        SELECT
            dn.name,
            dn.docstatus,
            dn.posting_date,
            dn.customer,
            dn.customer_name,
            dn.grand_total,
            dn.net_total,
            COALESCE(NULLIF(dn.ve_ne_estado, ''), 'Pendiente') AS ve_ne_estado,
            dn.ve_ne_fecha_vencimiento,
            dn.ve_ne_monto_total,
            dn.ve_ne_monto_pagado,
            dn.ve_ne_saldo_pendiente,
            {"dn.canal_venta" if has_canal else "'' AS canal_venta"},
            {"dn.ve_ne_origen" if has_origen else "'' AS ve_ne_origen"},
            {"dn.ve_ne_cliente_email" if has_email else "'' AS ve_ne_cliente_email"},
            {"dn.ve_ne_cliente_telefono" if has_phone else "'' AS ve_ne_cliente_telefono"},
            {"dn.ve_ne_recordatorios_enviados" if has_log_field else "'' AS ve_ne_recordatorios_enviados"}
        FROM `tabDelivery Note` dn
        WHERE dn.docstatus = 1
          AND COALESCE(NULLIF(dn.ve_ne_estado, ''), 'Pendiente') IN ('Pendiente', 'Pago Parcial')
          AND dn.ve_ne_fecha_vencimiento IS NOT NULL
        ORDER BY dn.ve_ne_fecha_vencimiento ASC, dn.name ASC
        """,
        as_dict=True,
    ) or []

    staff_customers = _get_staff_linked_customers()
    due_matches = select_notes_for_credit_reminders(
        rows,
        reference_date=ref_date,
        offsets=cfg["offsets"],
        staff_customers=staff_customers,
        ignore_already_sent=dry_run,
    )

    fx = _get_exchange_rate_snapshot()
    bs_rate = float(fx.get("adjusted_rate") or fx.get("bcv_rate") or 0.0)

    if dry_run:
        from cima_ve.api.delivery_notes import _resolve_customer_email, _resolve_customer_phone
        from cima_ve.services.credit_reminders_service import normalize_whatsapp_phone

        preview_rows = []
        for m in due_matches:
            n = m["note"]
            c_email = (str(n.get("ve_ne_cliente_email") or "").strip() or _resolve_customer_email(m["customer"]) or "")
            c_phone = normalize_whatsapp_phone(str(n.get("ve_ne_cliente_telefono") or "").strip() or _resolve_customer_phone(m["customer"]) or "")
            preview_rows.append(
                {
                    "delivery_note": m["delivery_note"],
                    "customer_name": m["customer_name"],
                    "due_date": m["due_date"],
                    "remaining_usd": m["remaining_usd"],
                    "milestone_key": m["milestone"]["milestone_key"],
                    "milestone_label": m["milestone"]["label"],
                    "already_sent": m["already_sent"],
                    "client_email": c_email,
                    "client_phone": c_phone,
                }
            )
        return {
            "ok": True,
            "dry_run": True,
            "reference_date": ref_date,
            "offsets": cfg["offsets"],
            "enabled": cfg["enabled"],
            "webhook_configured": bool(cfg["webhook_url"]),
            "matched_count": len(preview_rows),
            "matches": preview_rows,
        }

    results = []
    sent_email_count = 0
    sent_whatsapp_count = 0
    for m in due_matches:
        dn_doc = frappe.get_doc("Delivery Note", m["delivery_note"])
        res = _dispatch_credit_reminder_for_note(
            dn_doc,
            offset_days=m["milestone"]["offset_days"],
            cfg=cfg,
            bs_rate=bs_rate,
            send_email=cfg["send_email"],
            send_whatsapp=cfg["send_whatsapp"],
            record_milestone=True,
        )
        if res["email_sent"]:
            sent_email_count += 1
        if res["whatsapp_sent"]:
            sent_whatsapp_count += 1
        results.append(res)

    return {
        "ok": True,
        "reference_date": ref_date,
        "offsets": cfg["offsets"],
        "matched_count": len(due_matches),
        "sent_email_count": sent_email_count,
        "sent_whatsapp_count": sent_whatsapp_count,
        "results": results,
    }
