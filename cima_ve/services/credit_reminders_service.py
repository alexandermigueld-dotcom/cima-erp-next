from __future__ import annotations

import html
import json
import re
from datetime import date, datetime
from urllib.parse import quote

DEFAULT_CREDIT_REMINDER_OFFSETS: tuple[int, ...] = (-5, -2, -1, 0, 3, 5)


def _to_iso_date(val: str | date | datetime | None) -> str:
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()[:10]
    raw = str(val or "").strip()
    if not raw:
        return ""
    part = raw.split(" ")[0].split("T")[0].strip()
    if len(part) == 10 and part[4] == "-" and part[7] == "-":
        return part
    return ""


def _parse_date_obj(val: str | date | datetime | None) -> date | None:
    iso = _to_iso_date(val)
    if not iso:
        return None
    try:
        return date.fromisoformat(iso)
    except ValueError:
        return None


def normalize_whatsapp_phone(phone: str | None) -> str:
    """Normaliza teléfonos venezolanos o internacionales a formato +58... / +... sin espacios."""
    raw = str(phone or "").strip()
    if not raw:
        return ""
    digits = re.sub(r"\D+", "", raw)
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    # Teléfonos móviles/fijos venezolanos locales: 0414..., 0424..., 0412..., 0416..., 0426..., 0243...
    if len(digits) == 11 and digits.startswith("0"):
        digits = "58" + digits[1:]
    elif len(digits) == 10 and digits[0] in ("4", "2"):
        digits = "58" + digits
    return f"+{digits}"


def build_whatsapp_me_url(phone: str | None, text: str) -> str:
    norm = normalize_whatsapp_phone(phone)
    digits = re.sub(r"\D+", "", norm)
    if not digits:
        return ""
    return f"https://wa.me/{digits}?text={quote(text or '')}"


def parse_reminder_offsets(raw: str | list | tuple | None) -> list[int]:
    """Parsea la lista de días de recordatorio (ej. '-5, -2, -1, 0, 3, 5')."""
    if isinstance(raw, (list, tuple)):
        vals = []
        for x in raw:
            try:
                vals.append(int(str(x).strip()))
            except (TypeError, ValueError):
                continue
        return sorted(set(vals)) if vals else list(DEFAULT_CREDIT_REMINDER_OFFSETS)

    text = str(raw or "").strip()
    if not text:
        return list(DEFAULT_CREDIT_REMINDER_OFFSETS)
    vals = []
    for token in re.split(r"[,;\s]+", text):
        token = token.strip()
        if not token:
            continue
        try:
            vals.append(int(token))
        except ValueError:
            continue
    return sorted(set(vals)) if vals else list(DEFAULT_CREDIT_REMINDER_OFFSETS)


def format_milestone_key(offset_days: int) -> str:
    if offset_days > 0:
        return f"+{offset_days}"
    return str(offset_days)


def parse_sent_reminders_log(raw: str | list | dict | None) -> dict[str, dict]:
    """Lee el log JSON de recordatorios enviados para una Nota de Entrega (clave = milestone_key)."""
    if isinstance(raw, dict):
        return {str(k): dict(v) if isinstance(v, dict) else {"sent_at": str(v)} for k, v in raw.items()}
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        if isinstance(parsed, dict):
            return {str(k): dict(v) if isinstance(v, dict) else {"sent_at": str(v)} for k, v in parsed.items()}
    except Exception:
        pass
    return {}


def record_sent_reminder(
    raw_log: str | dict | None,
    milestone_key: str,
    *,
    sent_at: str,
    email_sent: bool = False,
    whatsapp_sent: bool = False,
    recipient_email: str = "",
    recipient_phone: str = "",
) -> tuple[dict[str, dict], str]:
    """Agrega un hito enviado al log JSON de la Nota de Entrega para evitar duplicados."""
    log = parse_sent_reminders_log(raw_log)
    log[str(milestone_key)] = {
        "sent_at": sent_at,
        "email_sent": bool(email_sent),
        "whatsapp_sent": bool(whatsapp_sent),
        "email": recipient_email,
        "phone": recipient_phone,
    }
    return log, json.dumps(log, ensure_ascii=False)


def classify_due_reminder_milestone(
    due_date: str | date | datetime | None,
    reference_date: str | date | datetime | None,
    offsets: list[int] | tuple[int, ...] = DEFAULT_CREDIT_REMINDER_OFFSETS,
) -> dict | None:
    """Evalúa si hoy (`reference_date`) coincide exactamente con un hito de recordatorio respecto a `due_date`.

    days_delta = (reference_date - due_date).days:
      -5 => faltan 5 días para vencer
      -2 => faltan 2 días para vencer
      -1 => vence mañana
       0 => vence hoy
      +3 => 3 días de vencida
      +5 => 5 días de vencida
    """
    due_obj = _parse_date_obj(due_date)
    ref_obj = _parse_date_obj(reference_date)
    if not due_obj or not ref_obj:
        return None

    delta = (ref_obj - due_obj).days
    valid_offsets = parse_reminder_offsets(offsets)
    if delta not in valid_offsets:
        return None
    return describe_due_offset(delta)


def describe_due_offset(delta: int) -> dict:
    """Devuelve etiqueta humana, clave y tono para un delta de días respecto al vencimiento."""
    key = format_milestone_key(delta)
    if delta < -1:
        days = abs(delta)
        return {
            "offset_days": delta,
            "milestone_key": key,
            "tone": "preventivo",
            "label": f"Faltan {days} días para el vencimiento",
            "short_tag": f"{days} días antes",
        }
    if delta == -1:
        return {
            "offset_days": -1,
            "milestone_key": "-1",
            "tone": "preventivo",
            "label": "Vence mañana",
            "short_tag": "1 día antes",
        }
    if delta == 0:
        return {
            "offset_days": 0,
            "milestone_key": "0",
            "tone": "hoy",
            "label": "Vence hoy",
            "short_tag": "Día de vencimiento",
        }
    if delta == 1:
        return {
            "offset_days": 1,
            "milestone_key": "+1",
            "tone": "vencido",
            "label": "1 día vencida",
            "short_tag": "1 día después",
        }
    return {
        "offset_days": delta,
        "milestone_key": key,
        "tone": "vencido",
        "label": f"{delta} días vencida",
        "short_tag": f"{delta} días después",
    }


def is_internal_consumption_note(note: dict, staff_customers: set[str] | None = None) -> bool:
    """True si la nota corresponde a consumo interno del equipo (no debe recibir cobranza automática)."""
    customer = str(note.get("customer") or "").strip()
    customer_name = str(note.get("customer_name") or "").strip().lower()
    canal = str(note.get("canal_venta") or "").strip().lower()
    origen = str(note.get("ve_ne_origen") or "").strip().lower()

    if "consumo interno" in customer_name or "consumo interno" in customer.lower():
        return True
    if "consumo interno" in canal or "consumo interno" in origen:
        return True
    if staff_customers and customer.lower() in {s.lower() for s in staff_customers if s}:
        return True
    return False


def compute_note_remaining_usd(note: dict) -> tuple[float, float, float]:
    """Devuelve (total_usd, paid_usd, remaining_usd) de una Nota de Entrega."""
    base_total = round(float(note.get("grand_total") or note.get("net_total") or 0.0), 2)
    total_usd = round(float(note.get("ve_ne_monto_total") or 0.0), 2) or base_total
    paid_usd = round(float(note.get("ve_ne_monto_pagado") or 0.0), 2)
    raw_rem = note.get("ve_ne_saldo_pendiente")
    if raw_rem not in (None, "") and float(raw_rem or 0.0) > 0.0:
        remaining_usd = round(float(raw_rem), 2)
    else:
        remaining_usd = round(max(total_usd - paid_usd, 0.0), 2)
    return total_usd, paid_usd, remaining_usd


def select_notes_for_credit_reminders(
    notes: list[dict],
    reference_date: str | date | datetime,
    *,
    offsets: list[int] | tuple[int, ...] = DEFAULT_CREDIT_REMINDER_OFFSETS,
    staff_customers: set[str] | None = None,
    ignore_already_sent: bool = False,
) -> list[dict]:
    """Selecciona las Notas de Entrega a crédito que deben disparar recordatorio hoy (sin duplicados)."""
    selected: list[dict] = []
    for n in notes or []:
        if int(n.get("docstatus") or 0) != 1:
            continue
        estado = str(n.get("ve_ne_estado") or "Pendiente").strip()
        if estado not in ("Pendiente", "Pago Parcial"):
            continue
        if is_internal_consumption_note(n, staff_customers=staff_customers):
            continue

        due_iso = _to_iso_date(n.get("ve_ne_fecha_vencimiento"))
        if not due_iso:
            continue

        total_usd, paid_usd, remaining_usd = compute_note_remaining_usd(n)
        if remaining_usd <= 0.01:
            continue

        milestone = classify_due_reminder_milestone(due_iso, reference_date, offsets=offsets)
        if not milestone:
            continue

        sent_log = parse_sent_reminders_log(n.get("ve_ne_recordatorios_enviados"))
        if not ignore_already_sent and milestone["milestone_key"] in sent_log:
            continue

        selected.append(
            {
                "note": n,
                "delivery_note": str(n.get("name") or ""),
                "customer": str(n.get("customer") or ""),
                "customer_name": str(n.get("customer_name") or n.get("customer") or "Cliente"),
                "posting_date": _to_iso_date(n.get("posting_date")),
                "due_date": due_iso,
                "estado": estado,
                "total_usd": total_usd,
                "paid_usd": paid_usd,
                "remaining_usd": remaining_usd,
                "milestone": milestone,
                "already_sent": milestone["milestone_key"] in sent_log,
            }
        )
    return selected


def _format_payment_methods_block(payment_info: dict | None) -> tuple[str, str]:
    """Devuelve (texto_whatsapp, html_correo) con los métodos de pago de CIMA."""
    info = payment_info or {}
    lines_txt: list[str] = []
    lines_html: list[str] = []

    mapping = [
        ("pago_movil_info", "Pago Móvil"),
        ("binance_pay_info", "Binance Pay / USDT"),
        ("zelle_info", "Zelle"),
        ("bank_transfer_info", "Transferencia Bancaria"),
    ]
    for key, title in mapping:
        val = str(info.get(key) or "").strip()
        if not val:
            continue
        compact = " · ".join(line.strip() for line in val.splitlines() if line.strip())
        lines_txt.append(f"• *{title}:* {compact}")
        lines_html.append(
            f"<li style='margin:4px 0;'><strong>{html.escape(title)}:</strong> {html.escape(compact)}</li>"
        )

    if not lines_txt:
        return "", ""

    wa_block = "\n\n*Datos para realizar tu pago:*\n" + "\n".join(lines_txt)
    html_block = (
        "<div style='margin-top:16px;padding:12px 14px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;'>"
        "<div style='font-weight:700;color:#1c2532;margin-bottom:6px;'>Datos para realizar tu pago</div>"
        f"<ul style='margin:0;padding-left:18px;color:#334155;font-size:13px;'>{''.join(lines_html)}</ul>"
        "</div>"
    )
    return wa_block, html_block


def build_credit_due_reminder_payload(
    *,
    delivery_note: str,
    customer_name: str,
    posting_date: str,
    due_date: str,
    total_usd: float,
    paid_usd: float,
    remaining_usd: float,
    offset_days: int,
    bs_rate: float = 0.0,
    customer_phone: str = "",
    store_whatsapp: str = "+584243472198",
    payment_info: dict | None = None,
) -> dict:
    """Construye el asunto, correo HTML y mensaje WhatsApp personalizados según los días respecto al vencimiento."""
    meta = describe_due_offset(offset_days)
    tone = meta["tone"]
    esc = html.escape
    cust = (customer_name or "Estimado cliente").strip()
    dn = (delivery_note or "").strip()
    due_clean = _to_iso_date(due_date) or str(due_date or "")
    post_clean = _to_iso_date(posting_date) or str(posting_date or "")
    rem = round(max(float(remaining_usd or 0.0), 0.0), 2)
    tot = round(max(float(total_usd or 0.0), 0.0), 2)
    paid = round(max(float(paid_usd or 0.0), 0.0), 2)
    rate = round(max(float(bs_rate or 0.0), 0.0), 4)
    bs_est = round(rem * rate, 2) if rate > 0 else 0.0
    bs_line_txt = f" (aprox. Bs. {bs_est:,.2f} a tasa {rate:,.2f})" if bs_est > 0 else ""
    bs_line_html = f"<div style='font-size:12px;color:#64748b;margin-top:2px;'>Ref. aprox. Bs. {bs_est:,.2f} (tasa {rate:,.2f})</div>" if bs_est > 0 else ""

    if offset_days < -1:
        days = abs(offset_days)
        subject = f"[CIMA Electronic] Recordatorio: tu factura {dn} vence en {days} días (${rem:,.2f})"
        banner_bg = "#0f766e"
        banner_title = f"Recordatorio preventivo — Vence en {days} días"
        intro_txt = (
            f"Hola *{cust}* 👋 Te escribimos de *CIMA Electronic VE* para recordarte amablemente que tu "
            f"Nota de Entrega *{dn}* vence en *{days} días* ({due_clean})."
        )
        intro_html = (
            f"Hola <strong>{esc(cust)}</strong>, te saludamos desde <strong>CIMA Electronic VE</strong>. "
            f"Te enviamos un recordatorio cordial de que tu Nota de Entrega <strong>{esc(dn)}</strong> "
            f"vence en <strong>{days} días</strong> (<strong>{esc(due_clean)}</strong>)."
        )
        closing_txt = "Cuando realices tu pago, por favor envíanos el capture por este WhatsApp para acreditarlo de inmediato. ¡Gracias por tu confianza!"
        closing_html = "Al realizar tu pago, compártenos el comprobante por WhatsApp o responde a este correo para registrarlo de inmediato. ¡Gracias por tu preferencia!"
    elif offset_days == -1:
        subject = f"[CIMA Electronic] Recordatorio: tu factura {dn} vence mañana (${rem:,.2f})"
        banner_bg = "#0284c7"
        banner_title = "Recordatorio — Vence mañana"
        intro_txt = (
            f"Hola *{cust}* 👋 Te recordamos de parte de *CIMA Electronic VE* que mañana *{due_clean}* "
            f"vence el pago pendiente de tu Nota de Entrega *{dn}*."
        )
        intro_html = (
            f"Hola <strong>{esc(cust)}</strong>, te recordamos cordialmente desde <strong>CIMA Electronic VE</strong> "
            f"que <strong>mañana ({esc(due_clean)})</strong> vence tu Nota de Entrega <strong>{esc(dn)}</strong>."
        )
        closing_txt = "Si ya realizaste el pago o deseas coordinarlo hoy, envíanos el capture por aquí. ¡Muchas gracias!"
        closing_html = "Si ya efectuaste el pago o deseas coordinarlo hoy, puedes enviarnos tu comprobante por WhatsApp o responder a este correo. ¡Muchas gracias!"
    elif offset_days == 0:
        subject = f"[CIMA Electronic] Hoy vence tu factura {dn} — Saldo pendiente ${rem:,.2f}"
        banner_bg = "#d97706"
        banner_title = "Aviso de vencimiento — Vence hoy"
        intro_txt = (
            f"Hola *{cust}* 👋 Te saludamos desde *CIMA Electronic VE*. "
            f"Hoy *{due_clean}* es la fecha de vencimiento de tu Nota de Entrega *{dn}*."
        )
        intro_html = (
            f"Hola <strong>{esc(cust)}</strong>, te recordamos desde <strong>CIMA Electronic VE</strong> que "
            f"<strong>hoy ({esc(due_clean)})</strong> es la fecha de vencimiento de tu Nota de Entrega <strong>{esc(dn)}</strong>."
        )
        closing_txt = "Agradecemos nos envíes tu comprobante de pago hoy para dejar tu cuenta al día. Si ya pagaste, por favor ignora este mensaje."
        closing_html = "Agradecemos nos compartas el comprobante de pago hoy para mantener tu cuenta al día. Si ya realizaste el pago, por favor haz caso omiso de este aviso."
    else:
        subject = f"[CIMA Electronic] Factura {dn} vencida hace {offset_days} días — Saldo ${rem:,.2f}"
        banner_bg = "#b91c1c"
        banner_title = f"Seguimiento de pago — {offset_days} días de vencida"
        intro_txt = (
            f"Hola *{cust}*, te saludamos desde *CIMA Electronic VE*. "
            f"Notamos que tu Nota de Entrega *{dn}* (vencida el {due_clean}) presenta *{offset_days} días* de vencimiento "
            f"con un saldo pendiente de *${rem:,.2f}*."
        )
        intro_html = (
            f"Hola <strong>{esc(cust)}</strong>, te escribimos desde <strong>CIMA Electronic VE</strong>. "
            f"Actualmente tu Nota de Entrega <strong>{esc(dn)}</strong> (con vencimiento el <strong>{esc(due_clean)}</strong>) "
            f"registra <strong>{offset_days} días de vencimiento</strong>."
        )
        closing_txt = (
            "Te agradecemos regularizar este saldo a la brevedad o escribirnos para coordinar tu pago y mantener activa tu línea de crédito. "
            "Si ya realizaste el pago, envíanos el capture por aquí para actualizar tu estado de cuenta."
        )
        closing_html = (
            "Te agradecemos regularizar este saldo a la brevedad o contactarnos para coordinar el pago y mantener activa tu línea de crédito. "
            "Si ya efectuaste el pago, por favor compártenos el capture para actualizar tu cuenta."
        )

    wa_pay_block, html_pay_block = _format_payment_methods_block(payment_info)
    store_wa_clean = (store_whatsapp or "+584243472198").strip()

    paid_line_txt = f"\n• Abonado: ${paid:,.2f}" if paid > 0 else ""
    whatsapp_text = (
        f"{intro_txt}\n\n"
        f"*Detalle de tu cuenta:*\n"
        f"• Nota: *{dn}*\n"
        f"• Fecha de emisión: {post_clean}\n"
        f"• Fecha de vencimiento: *{due_clean}*\n"
        f"• Monto total: ${tot:,.2f}{paid_line_txt}\n"
        f"• *Saldo pendiente: ${rem:,.2f}*{bs_line_txt}"
        f"{wa_pay_block}\n\n"
        f"{closing_txt}\n"
        f"📲 WhatsApp CIMA: {store_wa_clean}"
    )

    paid_row_html = (
        f"<tr><td style='padding:6px 0;color:#64748b;'>Abonado</td><td style='padding:6px 0;text-align:right;font-weight:600;color:#15803d;'>${paid:,.2f}</td></tr>"
        if paid > 0
        else ""
    )

    html_body = f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="utf-8"><title>{esc(subject)}</title></head>
<body style="font-family:Arial,Helvetica,sans-serif;background:#f1f5f9;margin:0;padding:18px;color:#1e293b;">
  <div style="max-width:600px;margin:0 auto;background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #e2e8f0;">
    <div style="background:{banner_bg};color:#ffffff;padding:18px 22px;">
      <div style="font-size:12px;letter-spacing:0.6px;text-transform:uppercase;opacity:0.9;">CIMA ELECTRONIC VE</div>
      <h2 style="margin:4px 0 0;font-size:19px;">{esc(banner_title)}</h2>
    </div>
    <div style="padding:22px;">
      <p style="margin:0 0 14px;font-size:14px;line-height:1.55;">{intro_html}</p>
      <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:14px 16px;">
        <table style="width:100%;border-collapse:collapse;font-size:13.5px;">
          <tr><td style="padding:6px 0;color:#64748b;">Nota de Entrega</td><td style="padding:6px 0;text-align:right;font-weight:700;">{esc(dn)}</td></tr>
          <tr><td style="padding:6px 0;color:#64748b;">Fecha de emisión</td><td style="padding:6px 0;text-align:right;">{esc(post_clean)}</td></tr>
          <tr><td style="padding:6px 0;color:#64748b;">Fecha de vencimiento</td><td style="padding:6px 0;text-align:right;font-weight:700;">{esc(due_clean)}</td></tr>
          <tr><td style="padding:6px 0;color:#64748b;">Total de la nota</td><td style="padding:6px 0;text-align:right;">${tot:,.2f}</td></tr>
          {paid_row_html}
          <tr style="border-top:2px solid #cbd5e1;">
            <td style="padding:10px 0 2px;font-weight:800;font-size:15px;color:#0f172a;">Saldo pendiente</td>
            <td style="padding:10px 0 2px;text-align:right;font-weight:800;font-size:17px;color:{banner_bg};">${rem:,.2f}{bs_line_html}</td>
          </tr>
        </table>
      </div>
      {html_pay_block}
      <p style="margin:16px 0 12px;font-size:13.5px;line-height:1.55;color:#334155;">{esc(closing_html)}</p>
      <p style="margin:0;font-size:12.5px;color:#64748b;">
        📲 <strong>WhatsApp de atención y envío de comprobantes:</strong> {esc(store_wa_clean)}
      </p>
    </div>
  </div>
</body>
</html>"""

    return {
        "milestone_key": meta["milestone_key"],
        "milestone_label": meta["label"],
        "tone": tone,
        "offset_days": offset_days,
        "subject": subject,
        "html": html_body,
        "whatsapp_text": whatsapp_text,
        "whatsapp_url": build_whatsapp_me_url(customer_phone, whatsapp_text),
    }
