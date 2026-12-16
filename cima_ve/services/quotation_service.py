from __future__ import annotations

from datetime import date, datetime
import html
import json


META_MARKER = "[CIMA_QTN_META:"
PREVENTA_ALLOWED_METHODS = ("Efectivo USD", "Zelle", "Binance Pay / USDT", "Divisas USD")


def is_preventa_price_list(price_list: str | None) -> bool:
    return "preventa" in str(price_list or "").strip().lower()


def _parse_iso_date(value: str | date | datetime | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()[:10]
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def evaluate_vip_eligibility(
    *,
    last_purchase_date: str | date | datetime | None,
    open_notes_count: int = 0,
    open_balance_usd: float = 0.0,
    reference_date: str | date | datetime | None = None,
    max_days: int = 30,
) -> dict:
    """Evalúa requisitos sugeridos de Preventa VIP (filtro informativo, nunca bloqueante)."""
    ref = _parse_iso_date(reference_date) or date.today()
    last_dt = _parse_iso_date(last_purchase_date)
    limit_days = max(int(max_days or 30), 1)
    open_count = max(int(open_notes_count or 0), 0)
    open_bal = round(max(float(open_balance_usd or 0.0), 0.0), 2)

    warnings: list[str] = []
    days_since: int | None = None
    last_str = last_dt.isoformat() if last_dt else ""

    if last_dt is None:
        warnings.append(
            f"Sin compras registradas en CIMA (requisito sugerido: compra en los últimos {limit_days} días)."
        )
    else:
        days_since = (ref - last_dt).days
        if days_since > limit_days:
            warnings.append(
                f"Última compra hace {days_since} días ({last_str}; sugerido: máximo {limit_days} días)."
            )

    if open_count > 0 or open_bal > 0.01:
        warnings.append(
            f"Tiene {open_count} documento(s) abierto(s) por ${open_bal:,.2f} USD pendiente(s) (sugerido: sin facturas abiertas ni mora)."
        )

    return {
        "eligible": len(warnings) == 0,
        "advisory_only": True,
        "warnings": warnings,
        "last_purchase_date": last_str,
        "days_since_last_purchase": days_since,
        "max_days": limit_days,
        "open_notes_count": open_count,
        "open_balance_usd": open_bal,
    }


def compute_preventa_payment_split(
    grand_total_usd: float,
    deposit_pct: float = 40.0,
    deposit_paid_usd: float = 0.0,
) -> dict:
    """Calcula el desglose 40% anticipo / 60% contra llegada y el estado del cupo VIP."""
    total = round(max(float(grand_total_usd or 0.0), 0.0), 2)
    pct = float(deposit_pct or 40.0)
    if pct <= 0 or pct > 100:
        pct = 40.0
    pct = round(pct, 2)
    deposit_req = round(total * (pct / 100.0), 2)
    balance_arrival = round(max(total - deposit_req, 0.0), 2)
    paid = round(max(float(deposit_paid_usd or 0.0), 0.0), 2)
    deposit_rem = round(max(deposit_req - paid, 0.0), 2)
    total_rem = round(max(total - paid, 0.0), 2)

    is_confirmed = bool(total > 0 and paid >= deposit_req - 0.01)
    if total > 0 and paid >= total - 0.01:
        status = "Pagado Total"
    elif is_confirmed:
        status = f"Cupo Confirmado ({pct:g}% Pagado)"
    elif paid > 0.005:
        status = "Abono Parcial"
    else:
        status = f"Pendiente {pct:g}%"

    return {
        "grand_total_usd": total,
        "deposit_pct": pct,
        "deposit_required_usd": deposit_req,
        "balance_on_arrival_usd": balance_arrival,
        "deposit_paid_usd": paid,
        "deposit_remaining_usd": deposit_rem,
        "total_remaining_usd": total_rem,
        "deposit_status": status,
        "is_confirmed": is_confirmed,
    }


def summarize_preventa_quotas(quotations: list[dict]) -> dict:
    """Agrega los cupos reservados en Preventa VIP por producto (confirmados vs pendientes de 40%)."""
    by_item: dict[str, dict] = {}
    total_reservations = 0
    confirmed_reservations = 0
    pending_reservations = 0
    total_reserved_usd = 0.0
    total_deposits_paid_usd = 0.0
    total_units = 0.0
    confirmed_units = 0.0
    pending_units = 0.0

    for q in quotations or []:
        total_reservations += 1
        split = compute_preventa_payment_split(
            grand_total_usd=float(q.get("grand_total") or q.get("grand_total_usd") or 0.0),
            deposit_pct=float(q.get("deposit_pct") or 40.0),
            deposit_paid_usd=float(q.get("deposit_paid_usd") or 0.0),
        )
        is_conf = split["is_confirmed"]
        if is_conf:
            confirmed_reservations += 1
        else:
            pending_reservations += 1
        total_reserved_usd = round(total_reserved_usd + split["grand_total_usd"], 2)
        total_deposits_paid_usd = round(total_deposits_paid_usd + split["deposit_paid_usd"], 2)

        seen_in_q: set[str] = set()
        for it in q.get("items") or []:
            code = str(it.get("item_code") or "").strip()
            if not code:
                continue
            qty = max(float(it.get("qty") or 0.0), 0.0)
            if qty <= 0:
                continue
            entry = by_item.setdefault(
                code,
                {
                    "item_code": code,
                    "item_name": str(it.get("item_name") or code),
                    "confirmed_qty": 0.0,
                    "pending_qty": 0.0,
                    "total_reserved_qty": 0.0,
                    "reservations_count": 0,
                },
            )
            if is_conf:
                entry["confirmed_qty"] = round(entry["confirmed_qty"] + qty, 3)
                confirmed_units = round(confirmed_units + qty, 3)
            else:
                entry["pending_qty"] = round(entry["pending_qty"] + qty, 3)
                pending_units = round(pending_units + qty, 3)
            entry["total_reserved_qty"] = round(entry["total_reserved_qty"] + qty, 3)
            total_units = round(total_units + qty, 3)
            if code not in seen_in_q:
                entry["reservations_count"] += 1
                seen_in_q.add(code)

    items_sorted = sorted(
        by_item.values(),
        key=lambda r: (-r["total_reserved_qty"], r["item_code"]),
    )
    return {
        "total_reservations": total_reservations,
        "confirmed_reservations": confirmed_reservations,
        "pending_reservations": pending_reservations,
        "total_reserved_units": total_units,
        "confirmed_units": confirmed_units,
        "pending_units": pending_units,
        "total_reserved_usd": total_reserved_usd,
        "total_deposits_paid_usd": total_deposits_paid_usd,
        "items": items_sorted,
    }


def encode_quotation_meta(meta: dict) -> str:
    payload = json.dumps(meta or {}, ensure_ascii=False, separators=(",", ":"))
    return f"{META_MARKER}{payload}]"


def decode_quotation_meta(text: str | None) -> tuple[str, dict]:
    raw = str(text or "")
    idx = raw.rfind(META_MARKER)
    if idx < 0:
        return raw.strip(), {}
    start = idx + len(META_MARKER)
    try:
        parsed, end_pos = json.JSONDecoder().raw_decode(raw, start)
        if end_pos < len(raw) and raw[end_pos] == "]":
            clean_text = (raw[:idx] + raw[end_pos + 1 :]).strip(" |\n")
            return clean_text, parsed if isinstance(parsed, dict) else {}
    except Exception:
        pass
    end = raw.rfind("]", start)
    if end < 0:
        return raw.strip(), {}
    json_part = raw[start:end]
    clean_text = (raw[:idx] + raw[end + 1 :]).strip(" |\n")
    try:
        parsed = json.loads(json_part)
        return clean_text, parsed if isinstance(parsed, dict) else {}
    except Exception:
        return clean_text, {}


def build_quotation_document_html(
    *,
    quotation_name: str,
    customer_info: dict,
    items: list[dict],
    transaction_date: str,
    valid_till: str,
    subtotal_usd: float,
    discount_amount_usd: float,
    discount_pct: float,
    grand_total_usd: float,
    bs_rate: float = 0.0,
    price_list: str = "",
    seller_name: str = "",
    notes: str = "",
    company_name: str = "CIMA ELECTRONIC VE",
    logo_url: str = "/assets/cima_ve/images/cima-logo-color.png",
    is_preventa_vip: bool = False,
    deposit_pct: float = 40.0,
    deposit_paid_usd: float = 0.0,
    deposit_payments: list[dict] | None = None,
    payment_info: dict | None = None,
    vip_exception_note: str = "",
) -> str:
    """Genera el documento HTML/PDF imprimible de una Cotización o Orden de Reserva Preventa VIP."""
    esc = html.escape
    cust_name = esc(str(customer_info.get("customer_name") or customer_info.get("customer") or "Cliente"))
    cust_rif = esc(str(customer_info.get("rif_cedula") or "N/A"))
    cust_email = esc(str(customer_info.get("email") or "N/A"))
    cust_phone = esc(str(customer_info.get("phone") or "N/A"))
    cust_addr = esc(str(customer_info.get("address") or ""))

    sub_val = round(float(subtotal_usd or 0.0), 2)
    disc_val = round(float(discount_amount_usd or 0.0), 2)
    disc_pct_val = round(float(discount_pct or 0.0), 2)
    tot_val = round(float(grand_total_usd or 0.0), 2)
    rate_val = float(bs_rate or 0.0)
    vip_mode = bool(is_preventa_vip)
    # Preventa VIP es EXCLUSIVA en Divisas (USD): nunca mostrar Bs ni tasa BCV
    tot_bs = 0.0 if vip_mode else (round(tot_val * rate_val, 2) if rate_val > 0 else 0.0)

    split = (
        compute_preventa_payment_split(
            grand_total_usd=tot_val,
            deposit_pct=deposit_pct,
            deposit_paid_usd=deposit_paid_usd,
        )
        if vip_mode
        else None
    )

    rows_html = []
    item_savings_total = 0.0
    for idx, it in enumerate(items or [], start=1):
        code = esc(str(it.get("item_code") or ""))
        name = esc(str(it.get("item_name") or code))
        qty = float(it.get("qty") or 0.0)
        rate = float(it.get("rate") or 0.0)
        list_rate = float(it.get("price_list_rate") or 0.0)
        disc_pct_item = float(it.get("discount_percentage") or 0.0)
        amt = float(it.get("amount") or (qty * rate))
        if list_rate > rate + 0.005:
            item_savings_total += round((list_rate - rate) * qty, 2)
            pct_val = disc_pct_item if disc_pct_item > 0 else round(((list_rate - rate) / list_rate) * 100.0, 1)
            rate_cell = (
                f"<del style='color:#94a3b8;font-size:11px;'>${list_rate:,.2f}</del><br>"
                f"<strong>${rate:,.2f}</strong> "
                f"<span style='background:#fef3c7;color:#92400e;font-size:10px;padding:1px 4px;border-radius:4px;font-weight:700;'>-{pct_val:g}%</span>"
            )
        else:
            rate_cell = f"${rate:,.2f}"
        rows_html.append(
            f"<tr>"
            f"<td style='text-align:center;'>{idx}</td>"
            f"<td><code>{code}</code></td>"
            f"<td>{name}</td>"
            f"<td style='text-align:right;'>{qty:g}</td>"
            f"<td style='text-align:right;'>{rate_cell}</td>"
            f"<td style='text-align:right;font-weight:700;'>${amt:,.2f}</td>"
            f"</tr>"
        )

    item_savings_row = (
        f"<div class='tot-row'><span>Ahorro promo en productos:</span>"
        f"<span style='color:#b45309;font-weight:700;'>-${item_savings_total:,.2f}</span></div>"
        if item_savings_total > 0.005
        else ""
    )
    disc_row = (
        item_savings_row
        + (
            f"<div class='tot-row'><span>Descuento adicional{f' ({disc_pct_val:g}%)' if disc_pct_val > 0 else ''}:</span>"
            f"<span style='color:#b45309;font-weight:700;'>-${disc_val:,.2f}</span></div>"
            if disc_val > 0.005
            else ""
        )
    )
    bs_row = (
        f"<div class='tot-row' style='color:#1d4ed8;'><span>Equivalente aprox. en Bs (Tasa {rate_val:,.2f}):</span>"
        f"<strong>Bs. {tot_bs:,.2f}</strong></div>"
        if (not vip_mode and tot_bs > 0)
        else ""
    )

    vip_split_rows = ""
    vip_deposit_box = ""
    vip_payment_box = ""
    vip_exception_box = ""

    if vip_mode and split is not None:
        dep_pct_lbl = f"{split['deposit_pct']:g}%"
        bal_pct_lbl = f"{max(100.0 - split['deposit_pct'], 0.0):g}%"
        vip_split_rows = (
            f"<div class='tot-row vip-deposit-row'>"
            f"<span>ANTICIPO {dep_pct_lbl} PARA BLOQUEAR CUPO HOY:</span>"
            f"<strong>${split['deposit_required_usd']:,.2f} USD</strong></div>"
            f"<div class='tot-row vip-balance-row'>"
            f"<span>SALDO {bal_pct_lbl} CONTRA LLEGADA (48–72h):</span>"
            f"<strong>${split['balance_on_arrival_usd']:,.2f} USD</strong></div>"
        )

        if split["deposit_paid_usd"] > 0.005:
            pay_lines = []
            for p in deposit_payments or []:
                p_date = esc(str(p.get("payment_date") or ""))
                p_method = esc(str(p.get("payment_method") or "Divisas USD"))
                p_ref = esc(str(p.get("reference") or ""))
                p_amt = float(p.get("amount_usd") or 0.0)
                ref_txt = f" · Ref: <code>{p_ref}</code>" if p_ref else ""
                pay_lines.append(
                    f"<li>{p_date} — <strong>{p_method}</strong>: <strong>${p_amt:,.2f} USD</strong>{ref_txt}</li>"
                )
            pay_ul = f"<ul style='margin:6px 0 0 18px;padding:0;font-size:12px;'>{''.join(pay_lines)}</ul>" if pay_lines else ""
            stamp_title = (
                "✅ CUPO CONFIRMADO — ANTICIPO REGISTRADO"
                if split["is_confirmed"]
                else "💵 ABONO PARCIAL REGISTRADO"
            )
            vip_deposit_box = (
                f"<div class='vip-paid-box'>"
                f"<div style='font-size:13.5px;font-weight:800;color:#065f46;'>{stamp_title}</div>"
                f"<div style='margin-top:4px;font-size:12.5px;'>"
                f"<strong>Anticipo recibido:</strong> ${split['deposit_paid_usd']:,.2f} USD · "
                f"<strong>Saldo restante total:</strong> ${split['total_remaining_usd']:,.2f} USD · "
                f"<strong>Estado:</strong> {esc(split['deposit_status'])}"
                f"</div>"
                f"{pay_ul}"
                f"</div>"
            )

        pinfo = payment_info or {}
        zelle_val = esc(str(pinfo.get("zelle_info") or "").strip() or "Solicitar correo Zelle vigente al asesor")
        binance_val = esc(str(pinfo.get("binance_pay_info") or "").strip() or "Solicitar correo Binance Pay vigente al asesor")
        wa_val = esc(str(pinfo.get("notify_whatsapp_number") or "").strip() or "+58 424-347-2198")
        vip_payment_box = (
            f"<div class='vip-pay-box'>"
            f"<div class='vip-pay-title'>DATOS DE PAGO EN DIVISAS (SOLO USD) — RESERVA PREVENTA VIP</div>"
            f"<div class='vip-pay-grid'>"
            f"<div><strong>Zelle:</strong> {zelle_val}</div>"
            f"<div><strong>Binance Pay / USDT:</strong> {binance_val}</div>"
            f"<div><strong>Efectivo USD:</strong> Sede CIMA Electronic — Maracay</div>"
            f"<div><strong>Enviar comprobante (WhatsApp):</strong> {wa_val} (Indicar N° {esc(quotation_name)})</div>"
            f"</div>"
            f"<div class='vip-pay-note'>Modalidad exclusiva en <strong>Divisas (USD)</strong>. No aplica pagos en Bolívares ni conversión a tasa BCV.</div>"
            f"</div>"
        )

        if (vip_exception_note or "").strip():
            vip_exception_box = (
                f"<div class='vip-exc-box'>"
                f"<strong>Compromiso comercial acordado (Preventa VIP):</strong> {esc(vip_exception_note.strip())}"
                f"</div>"
            )

    notes_box = (
        f"<div class='notes-box'><strong>Observaciones:</strong> {esc(notes)}</div>"
        if (notes or "").strip()
        else ""
    )

    page_title = (
        f"Orden de Reserva Preventa VIP {esc(quotation_name)} — {cust_name}"
        if vip_mode
        else f"Cotización {esc(quotation_name)} — {cust_name}"
    )
    doc_subtitle = "ORDEN DE RESERVA · PREVENTA VIP 2027" if vip_mode else "COTIZACIÓN / PRESUPUESTO"
    doc_subtitle_color = "#b45309" if vip_mode else "#0f766e"
    doc_badge = (
        "Exclusivo Divisas (USD) — No descuenta inventario hasta arribo"
        if vip_mode
        else "Presupuesto informativo — No descuenta inventario"
    )
    doc_number_label = "N° Reserva VIP:" if vip_mode else "N° Cotización:"
    grand_total_label = "TOTAL RESERVA (USD):" if vip_mode else "TOTAL ESTIMADO (USD):"
    hdr_border = "#d4a017" if vip_mode else "#06c686"
    totals_width = "390px" if vip_mode else "340px"
    disclaimer_html = (
        "<strong>Condiciones de Reserva Preventa VIP:</strong> "
        "1) Tarifa preferencial congelada exclusivamente en <strong>Divisas (USD)</strong>. "
        "2) El cupo y precio quedan bloqueados únicamente al confirmar el <strong>anticipo del "
        f"{split['deposit_pct']:g}% (${split['deposit_required_usd']:,.2f} USD)</strong>. "
        "3) El saldo restante se cancela en divisas contra arribo del lote (plazo de 48 a 72 horas). "
        "4) Este documento <strong>no descuenta inventario</strong> hasta la llegada de la mercancía y la emisión de la Nota de Entrega oficial."
        if (vip_mode and split is not None)
        else (
            "<strong>Importante:</strong> Este documento es una cotización estimada y "
            "<strong>no reserva ni descuenta inventario</strong> hasta que el cliente confirme el pedido y se emita la Nota de Entrega correspondiente. "
            "Precios sujetos a disponibilidad al momento de confirmar."
        )
    )

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>{page_title}</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ font-family: Arial, Helvetica, sans-serif; color: #1e293b; margin: 0; padding: 16px; background: #fff; }}
    .wrap {{ max-width: 820px; margin: 0 auto; }}
    .hdr {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; border-bottom: 3px solid {hdr_border}; padding-bottom: 12px; margin-bottom: 14px; flex-wrap: wrap; }}
    .hdr-brand {{ display: flex; align-items: center; gap: 12px; }}
    .hdr-logo {{ max-height: 48px; width: auto; }}
    .hdr h1 {{ margin: 0; font-size: 19px; color: #1c2532; }}
    .badge {{ display: inline-block; background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; padding: 3px 9px; border-radius: 999px; font-size: 11px; font-weight: 700; margin-top: 4px; }}
    .meta {{ text-align: right; font-size: 12px; color: #334155; }}
    .meta div {{ margin-bottom: 2px; }}
    .client-box {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 6px 14px; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px; font-size: 12.5px; margin-bottom: 14px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; margin-bottom: 14px; }}
    th, td {{ border: 1px solid #cbd5e1; padding: 7px 8px; text-align: left; }}
    th {{ background: #1c2532; color: #fff; font-size: 12px; }}
    .totals {{ max-width: {totals_width}; margin-left: auto; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px; font-size: 13px; }}
    .tot-row {{ display: flex; justify-content: space-between; gap: 10px; margin-bottom: 6px; }}
    .tot-grand {{ border-top: 2px solid {hdr_border}; padding-top: 8px; margin-top: 6px; font-size: 16px; font-weight: 800; color: #065f46; }}
    .vip-deposit-row {{ margin-top: 8px; padding: 7px 9px; background: #fef3c7; border: 1px solid #f59e0b; border-radius: 6px; color: #92400e; font-size: 13px; font-weight: 700; }}
    .vip-balance-row {{ padding: 4px 9px; color: #334155; font-size: 12.5px; }}
    .vip-paid-box {{ margin-top: 12px; padding: 10px 12px; background: #ecfdf5; border: 1.5px solid #10b981; border-radius: 8px; color: #065f46; }}
    .vip-pay-box {{ margin-top: 14px; padding: 12px 14px; background: #0f172a; color: #f8fafc; border-radius: 8px; border-left: 5px solid #d4a017; }}
    .vip-pay-title {{ font-size: 12.5px; font-weight: 800; letter-spacing: 0.4px; color: #fcd34d; margin-bottom: 8px; }}
    .vip-pay-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 6px 14px; font-size: 12.5px; }}
    .vip-pay-note {{ margin-top: 8px; padding-top: 7px; border-top: 1px dashed #334155; font-size: 11.5px; color: #cbd5e1; }}
    .vip-exc-box {{ margin-top: 10px; padding: 9px 12px; background: #fff7ed; border-left: 4px solid #ea580c; border-radius: 6px; font-size: 12px; color: #9a3412; }}
    .notes-box {{ margin-top: 12px; padding: 10px 12px; background: #f8fafc; border-left: 4px solid #0d9488; border-radius: 6px; font-size: 12.5px; }}
    .disclaimer {{ margin-top: 14px; padding: 10px 12px; background: #fffbeb; border: 1px solid #fde68a; color: #92400e; border-radius: 8px; font-size: 11.5px; }}
    @media print {{ body {{ padding: 0; }} }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="hdr">
      <div class="hdr-brand">
        <img src="{esc(logo_url)}" alt="{esc(company_name)}" class="hdr-logo" onerror="this.style.display='none'" />
        <div>
          <h1>{esc(company_name)}</h1>
          <div style="font-size:13px;font-weight:700;color:{doc_subtitle_color};">{doc_subtitle}</div>
          <span class="badge">{doc_badge}</span>
        </div>
      </div>
      <div class="meta">
        <div><strong>{doc_number_label}</strong> {esc(quotation_name)}</div>
        <div><strong>Fecha emisión:</strong> {esc(transaction_date)}</div>
        <div><strong>Válida hasta:</strong> {esc(valid_till)}</div>
        {f"<div><strong>Lista de precios:</strong> {esc(price_list)}</div>" if price_list else ""}
        {f"<div><strong>Asesor:</strong> {esc(seller_name)}</div>" if seller_name else ""}
      </div>
    </div>

    <div class="client-box">
      <div><strong>Cliente:</strong> {cust_name}</div>
      <div><strong>RIF / Cédula:</strong> {cust_rif}</div>
      <div><strong>Correo:</strong> {cust_email}</div>
      <div><strong>Teléfono:</strong> {cust_phone}</div>
      {f"<div style='grid-column:1 / -1;'><strong>Dirección:</strong> {cust_addr}</div>" if cust_addr else ""}
    </div>

    <table>
      <thead>
        <tr>
          <th style="width:36px;text-align:center;">#</th>
          <th style="width:120px;">Código</th>
          <th>Producto</th>
          <th style="width:70px;text-align:right;">Cant.</th>
          <th style="width:95px;text-align:right;">Precio Unit.</th>
          <th style="width:105px;text-align:right;">Subtotal</th>
        </tr>
      </thead>
      <tbody>{"".join(rows_html) or "<tr><td colspan='6' style='text-align:center;'>Sin productos</td></tr>"}</tbody>
    </table>

    <div class="totals">
      <div class="tot-row"><span>Subtotal:</span><strong>${sub_val:,.2f}</strong></div>
      {disc_row}
      <div class="tot-row tot-grand"><span>{grand_total_label}</span><span>${tot_val:,.2f}</span></div>
      {vip_split_rows}
      {bs_row}
    </div>

    {vip_deposit_box}
    {vip_payment_box}
    {vip_exception_box}
    {notes_box}

    <div class="disclaimer">
      {disclaimer_html}
    </div>
  </div>
</body>
</html>"""
