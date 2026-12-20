from __future__ import annotations

from collections import defaultdict
from datetime import date

from cima_ve.services.delivery_note_service import (
    allocate_amount_by_shares,
    get_note_seller_shares,
    parse_payment_history,
)


def _to_float(val) -> float:
    try:
        return float(val or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _iso_date_str(val) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return s[:10] if len(s) >= 10 else s


def _in_date_range(day_str: str, from_date: str = "", to_date: str = "") -> bool:
    if not from_date and not to_date:
        return True
    if not day_str:
        return False
    if from_date and day_str < from_date:
        return False
    if to_date and day_str > to_date:
        return False
    return True


def _days_between(start_str: str, end_str: str) -> int:
    try:
        if len(start_str) >= 10 and len(end_str) >= 10:
            d1 = date.fromisoformat(start_str[:10])
            d2 = date.fromisoformat(end_str[:10])
            return max((d2 - d1).days, 0)
    except Exception:
        pass
    return 0


def _normalize_note_amounts(note: dict) -> tuple[str, float, float, float]:
    """Normaliza estado, monto total de la venta, monto pagado acumulado y saldo pendiente."""
    estado = str(note.get("ve_ne_estado") or "").strip()
    base_amount = round(_to_float(note.get("grand_total")) or _to_float(note.get("net_total")), 2)
    monto_total = round(_to_float(note.get("ve_ne_monto_total")), 2) or base_amount
    paid_amount = round(_to_float(note.get("ve_ne_monto_pagado")), 2)

    # Soporte para facturas directas (standalone Sales Invoice sin Delivery Note)
    if note.get("_source_doctype") == "Sales Invoice":
        outstanding = round(max(_to_float(note.get("outstanding_amount")), 0.0), 2)
        paid = round(_to_float(note.get("paid_amount")), 2)
        if paid <= 0.0 and monto_total > 0.0 and outstanding < monto_total:
            paid = round(max(monto_total - outstanding, 0.0), 2)
        if outstanding <= 0.01 and monto_total > 0.0:
            return "Pagada", monto_total, paid or monto_total, 0.0
        if paid > 0.01:
            return "Pago Parcial", monto_total, paid, outstanding
        return "Pendiente", monto_total, 0.0, outstanding or monto_total

    if estado == "Pago Parcial":
        raw_rem = note.get("ve_ne_saldo_pendiente")
        remaining = round(
            _to_float(raw_rem) if raw_rem not in (None, "") else max(monto_total - paid_amount, 0.0),
            2,
        )
        if remaining <= 0.01 and paid_amount >= monto_total - 0.01 and monto_total > 0:
            return "Pagada", monto_total, paid_amount or monto_total, 0.0
        return "Pago Parcial", monto_total, paid_amount, max(remaining, 0.0)

    if estado == "Pagada" or (note.get("ve_ne_factura") and paid_amount <= 0.0):
        return "Pagada", monto_total, paid_amount or monto_total, 0.0

    if note.get("ve_ne_factura") and max(monto_total - paid_amount, 0.0) > 0.01:
        return "Pago Parcial", monto_total, paid_amount, round(max(monto_total - paid_amount, 0.0), 2)

    return "Pendiente", monto_total, 0.0, monto_total


def _extract_note_payment_events(note: dict, estado: str, paid_total: float) -> list[dict]:
    """Extrae los eventos individuales de pago (abonos/cobros reales) de una nota."""
    sale_date = _iso_date_str(note.get("posting_date"))
    fallback_date = _iso_date_str(note.get("ve_ne_fecha_resolucion")) or sale_date
    fallback_method = str(note.get("ve_ne_metodo_pago") or "").strip() or "Sin método"
    fallback_ref = str(note.get("ve_ne_referencia_pago") or "").strip()
    fallback_proof = str(note.get("ve_ne_comprobante_url") or "").strip()
    fallback_bank = str(note.get("ve_ne_banco_pago") or "").strip()

    history = parse_payment_history(note.get("ve_ne_historial_pagos"))
    events: list[dict] = []
    for h in history:
        amt = round(_to_float(h.get("amount_usd") if h.get("amount_usd") not in (None, "") else h.get("amount")), 2)
        if amt <= 0.0:
            continue
        paid_at_raw = str(h.get("paid_at") or "").strip()
        paid_date = _iso_date_str(paid_at_raw) or fallback_date
        proof_url = str(h.get("screenshot_url") or h.get("proof_url") or fallback_proof).strip()
        bank_name = str(h.get("bank") or h.get("destination_bank") or fallback_bank).strip()
        events.append(
            {
                "paid_at": paid_at_raw or paid_date,
                "paid_date": paid_date,
                "amount": amt,
                "amount_bs": round(_to_float(h.get("amount_bs")), 2),
                "exchange_rate": round(_to_float(h.get("exchange_rate")), 4),
                "method": str(h.get("method") or fallback_method).strip() or "Sin método",
                "reference": str(h.get("reference") or fallback_ref).strip(),
                "screenshot_url": proof_url,
                "bank": bank_name,
                "payment_entry": str(h.get("payment_entry") or "").strip(),
                "recorded_by": str(h.get("user") or note.get("ve_ne_usuario_resolucion") or "").strip(),
            }
        )

    if not events and estado in ("Pagada", "Pago Parcial") and paid_total > 0.0:
        events.append(
            {
                "paid_at": str(note.get("ve_ne_fecha_resolucion") or fallback_date).strip(),
                "paid_date": fallback_date,
                "amount": round(paid_total, 2),
                "amount_bs": round(_to_float(note.get("ve_ne_monto_pagado_bs")), 2),
                "exchange_rate": round(_to_float(note.get("ve_ne_tasa_cambio")), 4),
                "method": fallback_method,
                "reference": fallback_ref,
                "screenshot_url": fallback_proof,
                "bank": fallback_bank,
                "payment_entry": "",
                "recorded_by": str(note.get("ve_ne_usuario_resolucion") or "").strip(),
            }
        )
    return events


def _empty_user_bucket(user_id: str, fullname: str) -> dict:
    return {
        "user": user_id,
        "fullname": fullname or user_id,
        "invoice_count": 0,
        "return_count": 0,
        "total_sales": 0.0,
        "net_sales": 0.0,
        "tax_total": 0.0,
        "igtf_total": 0.0,
        "paid_amount": 0.0,
        "outstanding_amount": 0.0,
        "total_qty": 0.0,
        "fiscal_stamped_count": 0,
        "cashea_count": 0,
        "cashea_total": 0.0,
        "collected_total": 0.0,
        "collected_same_period": 0.0,
        "collected_prior_period": 0.0,
        "collection_count": 0,
        "customers": set(),
        "last_sale_date": "",
    }


def compute_separated_sales_and_collections_metrics(
    notes: list[dict],
    note_items: list[dict] | None = None,
    *,
    from_date: str = "",
    to_date: str = "",
    filter_user: str = "",
    default_currency: str = "USD",
) -> dict:
    """Separa limpiamente dos universos financieros sin duplicación:

    1) Ventas Emitidas en el período (Devengado / Fecha de emisión `posting_date`):
       Todas las Notas de Entrega activas (no canceladas) emitidas en [from_date, to_date],
       sin importar si están Pagadas, Pago Parcial o Pendientes.
    2) Dinero Ingresado en el período (Flujo de Caja / Fecha real de pago `paid_at`):
       Todos los pagos/abonos efectivamente recibidos en [from_date, to_date], distinguiendo:
       - Ingresos de ventas del mismo período (`posting_date` dentro de [from_date, to_date])
       - Cobranza de cartera anterior (`posting_date` anterior al período, ej. octubre/noviembre)
    """
    clean_from = _iso_date_str(from_date)
    clean_to = _iso_date_str(to_date)
    clean_filter_user = str(filter_user or "").strip().lower()

    currency = default_currency or "USD"
    currency_resolved = False

    # Universo 1: Ventas Emitidas en el período
    total_sales = 0.0
    net_sales = 0.0
    tax_total = 0.0
    igtf_total = 0.0
    sold_paid_amount = 0.0
    sold_outstanding_amount = 0.0
    total_qty = 0.0
    sales_count = 0
    paid_notes_count = 0
    partial_notes_count = 0
    pending_notes_count = 0
    return_count = 0
    fiscal_stamped_count = 0
    cashea_count = 0
    cashea_total = 0.0
    all_customers: set[str] = set()
    emitted_note_names: set[str] = set()

    # Universo 2: Ingresos / Cobranza Real en el período
    total_collected = 0.0
    total_collected_bs = 0.0
    collected_same_period = 0.0
    collected_prior_period = 0.0
    payment_count = 0
    same_period_payment_count = 0
    prior_period_payment_count = 0
    collected_note_names: set[str] = set()

    user_buckets: dict[str, dict] = {}
    channel_buckets: dict[str, dict] = defaultdict(
        lambda: {"channel": "", "invoice_count": 0, "total_sales": 0.0}
    )
    daily_buckets: dict[str, dict] = defaultdict(
        lambda: {
            "date": "",
            "invoice_count": 0,
            "total_sales": 0.0,
            "payment_count": 0,
            "total_collected": 0.0,
            "collected_same_period": 0.0,
            "collected_prior_period": 0.0,
        }
    )
    payment_method_buckets: dict[str, dict] = defaultdict(
        lambda: {
            "method": "",
            "payment_count": 0,
            "with_capture_count": 0,
            "total_collected": 0.0,
            "total_collected_bs": 0.0,
        }
    )
    customer_buckets: dict[str, dict] = {}
    sales_rows: list[dict] = []
    collection_rows: list[dict] = []

    def _get_or_create_user(uid: str, fname: str) -> dict:
        if uid not in user_buckets:
            user_buckets[uid] = _empty_user_bucket(uid, fname)
        ub = user_buckets[uid]
        if fname and ub["fullname"] == ub["user"] and fname != uid:
            ub["fullname"] = fname
        return ub

    for note in notes or []:
        if int(note.get("docstatus") or 1) == 2 or str(note.get("ve_ne_estado") or "").strip() == "Cancelada":
            continue

        note_name = str(note.get("name") or "").strip()
        source_doctype = str(note.get("_source_doctype") or "Delivery Note")
        posting_date = _iso_date_str(note.get("posting_date"))
        is_emitted_in_period = _in_date_range(posting_date, clean_from, clean_to)

        shares = get_note_seller_shares(note)
        # Si hay filtro por vendedor, quedarnos solo con la participación de ese vendedor
        if clean_filter_user:
            matched_shares = [s for s in shares if str(s.get("seller_user") or "").strip().lower() == clean_filter_user]
            if not matched_shares:
                continue
        else:
            matched_shares = shares

        if not currency_resolved and note.get("currency"):
            currency = str(note["currency"])
            currency_resolved = True

        estado, sale_total, paid_total, pending_total = _normalize_note_amounts(note)
        payment_events = _extract_note_payment_events(note, estado, paid_total)
        note_first_proof = str(note.get("ve_ne_comprobante_url") or "").strip() or next(
            (ev.get("screenshot_url") for ev in payment_events if ev.get("screenshot_url")),
            "",
        )
        net_val = round(_to_float(note.get("net_total")) or sale_total, 2)
        tax_val = round(_to_float(note.get("total_taxes_and_charges")), 2)
        igtf_val = round(_to_float(note.get("ve_igtf_amount")), 2)
        qty_val = _to_float(note.get("total_qty"))
        channel = str(note.get("canal_venta") or "Sin canal").strip() or "Sin canal"
        customer = str(note.get("customer") or "").strip()
        customer_name = str(note.get("customer_name") or customer or "Cliente").strip()
        invoice_name = str(note.get("ve_ne_factura") or (note_name if source_doctype == "Sales Invoice" else "")).strip()
        fiscal_status = str(note.get("ve_fiscal_status") or "").strip()
        numero_control = str(note.get("ve_numero_control") or "").strip()
        is_fiscal_stamped = bool(numero_control) or fiscal_status in ("Timbrada", "Simulada")
        cashea_order_id = str(note.get("cashea_order_id") or "").strip()
        cashea_status = str(note.get("cashea_status") or "").strip()
        is_cashea = bool(cashea_order_id) or bool(cashea_status) or "cashea" in str(note.get("ve_ne_metodo_pago") or "").lower()
        note_currency = str(note.get("currency") or currency)

        # Participación efectiva para el filtro activo (100% si no hay filtro, o % del vendedor filtrado)
        all_sale_parts = allocate_amount_by_shares(sale_total, shares)
        all_net_parts = allocate_amount_by_shares(net_val, shares)
        all_tax_parts = allocate_amount_by_shares(tax_val, shares)
        all_igtf_parts = allocate_amount_by_shares(igtf_val, shares)
        all_paid_parts = allocate_amount_by_shares(paid_total, shares)
        all_pending_parts = allocate_amount_by_shares(pending_total, shares)

        def _filtered_part_sum(parts: list[float]) -> float:
            if not clean_filter_user:
                return round(sum(parts), 2)
            return round(
                sum(
                    parts[i]
                    for i, s in enumerate(shares)
                    if str(s.get("seller_user") or "").strip().lower() == clean_filter_user
                ),
                2,
            )

        # ------------------------------------------------------------------
        # UNIVERSO 1: VENTAS EMITIDAS EN EL PERÍODO (posting_date en rango)
        # ------------------------------------------------------------------
        if is_emitted_in_period:
            emitted_note_names.add(note_name)
            eff_sale = _filtered_part_sum(all_sale_parts)
            eff_net = _filtered_part_sum(all_net_parts)
            eff_tax = _filtered_part_sum(all_tax_parts)
            eff_igtf = _filtered_part_sum(all_igtf_parts)
            eff_paid = _filtered_part_sum(all_paid_parts)
            eff_pending = _filtered_part_sum(all_pending_parts)

            total_sales += eff_sale
            net_sales += eff_net
            tax_total += eff_tax
            igtf_total += eff_igtf
            sold_paid_amount += eff_paid
            sold_outstanding_amount += eff_pending
            eff_qty = (
                round(qty_val * (sum(float(s["share_pct"]) for s in matched_shares) / 100.0), 2)
                if clean_filter_user
                else qty_val
            )
            total_qty += eff_qty
            sales_count += 1
            if estado == "Pagada":
                paid_notes_count += 1
            elif estado == "Pago Parcial":
                partial_notes_count += 1
            else:
                pending_notes_count += 1
            if is_fiscal_stamped:
                fiscal_stamped_count += 1
            if is_cashea:
                cashea_count += 1
                cashea_total += eff_sale
            if customer:
                all_customers.add(customer)

            # Distribuir venta entre vendedores (100% si es individual, o % compartido)
            for s_idx, sh in enumerate(shares):
                uid = sh["seller_user"]
                if clean_filter_user and uid.lower() != clean_filter_user:
                    continue
                ub = _get_or_create_user(uid, sh["seller_name"])
                ub["invoice_count"] += 1
                ub["total_sales"] += all_sale_parts[s_idx]
                ub["net_sales"] += all_net_parts[s_idx]
                ub["tax_total"] += all_tax_parts[s_idx]
                ub["igtf_total"] += all_igtf_parts[s_idx]
                ub["paid_amount"] += all_paid_parts[s_idx]
                ub["outstanding_amount"] += all_pending_parts[s_idx]
                ub["total_qty"] += round(qty_val * (float(sh["share_pct"]) / 100.0), 2)
                if is_fiscal_stamped:
                    ub["fiscal_stamped_count"] += 1
                if is_cashea:
                    ub["cashea_count"] += 1
                    ub["cashea_total"] += all_sale_parts[s_idx]
                if customer:
                    ub["customers"].add(customer)
                if posting_date and (not ub["last_sale_date"] or posting_date > ub["last_sale_date"]):
                    ub["last_sale_date"] = posting_date

            cb = channel_buckets[channel]
            cb["channel"] = channel
            cb["invoice_count"] += 1
            cb["total_sales"] += eff_sale

            if posting_date:
                db = daily_buckets[posting_date]
                db["date"] = posting_date
                db["invoice_count"] += 1
                db["total_sales"] += eff_sale

            if customer:
                if customer not in customer_buckets:
                    customer_buckets[customer] = {
                        "customer": customer,
                        "customer_name": customer_name,
                        "invoice_count": 0,
                        "total_sales": 0.0,
                    }
                customer_buckets[customer]["invoice_count"] += 1
                customer_buckets[customer]["total_sales"] += eff_sale

            primary_share = matched_shares[0]
            is_shared_note = len(shares) > 1
            seller_display = (
                " + ".join(f"{s['seller_name']} ({int(round(s['share_pct']))}%)" for s in shares)
                if is_shared_note
                else primary_share["seller_name"]
            )
            sales_rows.append(
                {
                    "name": note_name,
                    "source_doctype": source_doctype,
                    "invoice_name": invoice_name,
                    "posting_date": posting_date,
                    "seller_user": primary_share["seller_user"],
                    "seller_name": seller_display,
                    "is_shared": is_shared_note,
                    "share_pct": float(primary_share["share_pct"]) if clean_filter_user else 100.0,
                    "customer": customer,
                    "customer_name": customer_name,
                    "canal_venta": channel,
                    "ve_ne_estado": estado,
                    "ve_ne_metodo_pago": str(note.get("ve_ne_metodo_pago") or ""),
                    "screenshot_url": note_first_proof,
                    "grand_total": round(eff_sale, 2),
                    "full_note_total": round(sale_total, 2),
                    "paid_amount": round(eff_paid, 2),
                    "outstanding_amount": round(eff_pending, 2),
                    "ve_fiscal_status": fiscal_status or ("Timbrada" if is_fiscal_stamped else "Sin factura" if not invoice_name else "Pendiente"),
                    "ve_numero_control": numero_control,
                    "cashea_order_id": cashea_order_id,
                    "cashea_status": cashea_status,
                    "currency": note_currency,
                    "is_return": False,
                }
            )

        # ------------------------------------------------------------------
        # UNIVERSO 2: INGRESOS / COBROS REALES EN EL PERÍODO (paid_date en rango)
        # ------------------------------------------------------------------
        for ev in payment_events:
            pdate = ev["paid_date"]
            if not _in_date_range(pdate, clean_from, clean_to):
                continue

            ev_amt = ev["amount"]
            ev_bs = ev["amount_bs"]
            ev_parts = allocate_amount_by_shares(ev_amt, shares)
            ev_bs_parts = allocate_amount_by_shares(ev_bs, shares)
            eff_ev_amt = _filtered_part_sum(ev_parts)
            eff_ev_bs = _filtered_part_sum(ev_bs_parts)
            if eff_ev_amt <= 0.0:
                continue

            is_same_period = is_emitted_in_period
            origin_type = "same_period" if is_same_period else "prior_period"
            origin_label = "Venta del período" if is_same_period else "Cartera anterior"

            total_collected += eff_ev_amt
            total_collected_bs += eff_ev_bs
            payment_count += 1
            collected_note_names.add(note_name)
            if is_same_period:
                collected_same_period += eff_ev_amt
                same_period_payment_count += 1
            else:
                collected_prior_period += eff_ev_amt
                prior_period_payment_count += 1

            for s_idx, sh in enumerate(shares):
                uid = sh["seller_user"]
                if clean_filter_user and uid.lower() != clean_filter_user:
                    continue
                ub = _get_or_create_user(uid, sh["seller_name"])
                ub["collected_total"] += ev_parts[s_idx]
                ub["collection_count"] += 1
                if is_same_period:
                    ub["collected_same_period"] += ev_parts[s_idx]
                else:
                    ub["collected_prior_period"] += ev_parts[s_idx]

            pm = ev["method"] or "Sin método"
            pmb = payment_method_buckets[pm]
            pmb["method"] = pm
            pmb["payment_count"] += 1
            if ev.get("screenshot_url"):
                pmb["with_capture_count"] += 1
            pmb["total_collected"] += eff_ev_amt
            pmb["total_collected_bs"] += eff_ev_bs

            if pdate:
                db = daily_buckets[pdate]
                db["date"] = pdate
                db["payment_count"] += 1
                db["total_collected"] += eff_ev_amt
                if is_same_period:
                    db["collected_same_period"] += eff_ev_amt
                else:
                    db["collected_prior_period"] += eff_ev_amt

            primary_share = matched_shares[0]
            is_shared_note = len(shares) > 1
            seller_display = (
                " + ".join(f"{s['seller_name']} ({int(round(s['share_pct']))}%)" for s in shares)
                if is_shared_note
                else primary_share["seller_name"]
            )
            collection_rows.append(
                {
                    "paid_at": ev["paid_at"],
                    "paid_date": pdate,
                    "note_name": note_name,
                    "source_doctype": source_doctype,
                    "invoice_name": invoice_name,
                    "payment_entry": ev["payment_entry"],
                    "sale_date": posting_date,
                    "days_to_pay": _days_between(posting_date, pdate),
                    "is_same_period": is_same_period,
                    "origin_type": origin_type,
                    "origin_label": origin_label,
                    "customer": customer,
                    "customer_name": customer_name,
                    "seller_user": primary_share["seller_user"],
                    "seller_name": seller_display,
                    "is_shared": is_shared_note,
                    "share_pct": float(primary_share["share_pct"]) if clean_filter_user else 100.0,
                    "canal_venta": channel,
                    "method": pm,
                    "reference": ev["reference"],
                    "screenshot_url": ev.get("screenshot_url") or "",
                    "bank": ev.get("bank") or "",
                    "amount": round(eff_ev_amt, 2),
                    "full_payment_amount": round(ev_amt, 2),
                    "amount_bs": round(eff_ev_bs, 2),
                    "exchange_rate": ev["exchange_rate"],
                    "currency": note_currency,
                    "note_status": estado,
                }
            )

    # Construir ranking por vendedor (incluyendo vendedores con cobranza aunque tengan 0 ventas nuevas)
    by_user = []
    for ub in user_buckets.values():
        cnt = ub["invoice_count"] or 0
        share_pct = round((ub["total_sales"] / total_sales) * 100.0, 1) if total_sales > 0 else 0.0
        collected_share_pct = round((ub["collected_total"] / total_collected) * 100.0, 1) if total_collected > 0 else 0.0
        by_user.append(
            {
                "user": ub["user"],
                "fullname": ub["fullname"],
                "invoice_count": cnt,
                "return_count": ub["return_count"],
                "share_pct": share_pct,
                "collected_share_pct": collected_share_pct,
                "total_sales": round(ub["total_sales"], 2),
                "net_sales": round(ub["net_sales"], 2),
                "tax_total": round(ub["tax_total"], 2),
                "igtf_total": round(ub["igtf_total"], 2),
                "paid_amount": round(ub["paid_amount"], 2),
                "outstanding_amount": round(ub["outstanding_amount"], 2),
                "avg_ticket": round(ub["total_sales"] / cnt, 2) if cnt > 0 else 0.0,
                "total_qty": round(ub["total_qty"], 2),
                "unique_customers": len(ub["customers"]),
                "fiscal_stamped_count": ub["fiscal_stamped_count"],
                "cashea_count": ub["cashea_count"],
                "cashea_total": round(ub["cashea_total"], 2),
                "collected_total": round(ub["collected_total"], 2),
                "collected_same_period": round(ub["collected_same_period"], 2),
                "collected_prior_period": round(ub["collected_prior_period"], 2),
                "collection_count": ub["collection_count"],
                "last_sale_date": ub["last_sale_date"],
            }
        )
    by_user.sort(key=lambda r: (-r["total_sales"], -r["collected_total"], -r["invoice_count"], r["fullname"]))

    by_channel = []
    for cb in channel_buckets.values():
        share_pct = round((cb["total_sales"] / total_sales) * 100.0, 1) if total_sales > 0 else 0.0
        by_channel.append(
            {
                "channel": cb["channel"],
                "invoice_count": cb["invoice_count"],
                "total_sales": round(cb["total_sales"], 2),
                "share_pct": share_pct,
            }
        )
    by_channel.sort(key=lambda r: (-r["total_sales"], r["channel"]))

    by_payment_method = []
    for pmb in payment_method_buckets.values():
        share_pct = round((pmb["total_collected"] / total_collected) * 100.0, 1) if total_collected > 0 else 0.0
        by_payment_method.append(
            {
                "method": pmb["method"],
                "payment_count": pmb["payment_count"],
                "with_capture_count": pmb["with_capture_count"],
                "total_collected": round(pmb["total_collected"], 2),
                "total_collected_bs": round(pmb["total_collected_bs"], 2),
                "share_pct": share_pct,
            }
        )
    by_payment_method.sort(key=lambda r: (-r["total_collected"], -r["payment_count"], r["method"]))

    daily_trend = [
        {
            "date": db["date"],
            "invoice_count": db["invoice_count"],
            "total_sales": round(db["total_sales"], 2),
            "payment_count": db["payment_count"],
            "total_collected": round(db["total_collected"], 2),
            "collected_same_period": round(db["collected_same_period"], 2),
            "collected_prior_period": round(db["collected_prior_period"], 2),
        }
        for db in sorted(daily_buckets.values(), key=lambda x: x["date"])
    ]

    # Top productos estrictamente de las notas EMITIDAS en el período
    item_buckets: dict[str, dict] = {}
    for row in note_items or []:
        parent = str(row.get("parent") or "").strip()
        if parent and emitted_note_names and parent not in emitted_note_names:
            continue
        code = str(row.get("item_code") or "").strip()
        if not code:
            continue
        if code not in item_buckets:
            item_buckets[code] = {
                "item_code": code,
                "item_name": str(row.get("item_name") or code),
                "qty": 0.0,
                "amount": 0.0,
                "parents": set(),
            }
        ib = item_buckets[code]
        ib["qty"] += _to_float(row.get("qty"))
        ib["amount"] += _to_float(row.get("amount"))
        if parent:
            ib["parents"].add(parent)

    top_items = sorted(
        [
            {
                "item_code": ib["item_code"],
                "item_name": ib["item_name"],
                "qty": round(ib["qty"], 2),
                "amount": round(ib["amount"], 2),
                "invoice_count": len(ib["parents"]),
            }
            for ib in item_buckets.values()
        ],
        key=lambda r: (-r["amount"], -r["qty"]),
    )[:10]

    top_customers = sorted(
        [
            {
                "customer": cb["customer"],
                "customer_name": cb["customer_name"],
                "invoice_count": cb["invoice_count"],
                "total_sales": round(cb["total_sales"], 2),
            }
            for cb in customer_buckets.values()
        ],
        key=lambda r: (-r["total_sales"], -r["invoice_count"]),
    )[:10]

    sales_rows.sort(key=lambda r: (r["posting_date"], r["name"]), reverse=True)
    collection_rows.sort(key=lambda r: (r["paid_at"], r["note_name"]), reverse=True)

    active_sellers_with_sales = sum(1 for u in by_user if u["invoice_count"] > 0)

    summary = {
        "currency": currency,
        "total_sales": round(total_sales, 2),
        "net_sales": round(net_sales, 2),
        "tax_total": round(tax_total, 2),
        "igtf_total": round(igtf_total, 2),
        "paid_amount": round(sold_paid_amount, 2),
        "outstanding_amount": round(sold_outstanding_amount, 2),
        "invoice_count": sales_count,
        "paid_notes_count": paid_notes_count,
        "partial_notes_count": partial_notes_count,
        "pending_notes_count": pending_notes_count,
        "return_count": return_count,
        "avg_ticket": round(total_sales / sales_count, 2) if sales_count > 0 else 0.0,
        "total_qty": round(total_qty, 2),
        "unique_customers": len(all_customers),
        "unique_sellers": active_sellers_with_sales,
        "fiscal_stamped_count": fiscal_stamped_count,
        "cashea_count": cashea_count,
        "cashea_total": round(cashea_total, 2),
        # Campos espejo de cobranza en summary para acceso directo
        "total_collected": round(total_collected, 2),
        "collected_same_period": round(collected_same_period, 2),
        "collected_prior_period": round(collected_prior_period, 2),
        "payment_count": payment_count,
    }

    collections_summary = {
        "currency": currency,
        "total_collected": round(total_collected, 2),
        "total_collected_bs": round(total_collected_bs, 2),
        "payment_count": payment_count,
        "notes_collected_count": len(collected_note_names),
        "collected_same_period": round(collected_same_period, 2),
        "same_period_payment_count": same_period_payment_count,
        "collected_prior_period": round(collected_prior_period, 2),
        "prior_period_payment_count": prior_period_payment_count,
    }

    return {
        "period": {"from_date": clean_from, "to_date": clean_to},
        "summary": summary,
        "collections_summary": collections_summary,
        "by_user": by_user,
        "by_channel": by_channel,
        "by_payment_method": by_payment_method,
        "daily_trend": daily_trend,
        "top_items": top_items,
        "top_customers": top_customers,
        "invoices": sales_rows[:200],
        "collections": collection_rows[:200],
    }


def compute_sales_metrics(
    invoices: list[dict],
    invoice_items: list[dict] | None = None,
    default_currency: str = "USD",
) -> dict:
    """Calcula métricas globales y desglose por usuario vendedor a partir de facturas."""
    total_sales = 0.0
    net_sales = 0.0
    tax_total = 0.0
    igtf_total = 0.0
    paid_amount = 0.0
    outstanding_amount = 0.0
    total_qty = 0.0
    invoice_count = 0
    return_count = 0
    fiscal_stamped_count = 0
    cashea_count = 0
    cashea_total = 0.0
    all_customers: set[str] = set()
    currency = default_currency or "USD"
    currency_resolved = False

    user_buckets: dict[str, dict] = {}
    channel_buckets: dict[str, dict] = defaultdict(
        lambda: {"channel": "", "invoice_count": 0, "total_sales": 0.0}
    )
    daily_buckets: dict[str, dict] = defaultdict(
        lambda: {"date": "", "invoice_count": 0, "total_sales": 0.0}
    )
    customer_buckets: dict[str, dict] = {}
    recent_invoices: list[dict] = []

    for idx, inv in enumerate(invoices or []):
        if idx == 0 and inv.get("currency"):
            currency = str(inv["currency"])

        is_return = bool(inv.get("is_return"))
        grand = _to_float(inv.get("grand_total"))
        net = _to_float(inv.get("net_total"))
        tax = _to_float(inv.get("total_taxes_and_charges"))
        igtf = _to_float(inv.get("ve_igtf_amount"))
        outstanding = _to_float(inv.get("outstanding_amount"))
        paid = _to_float(inv.get("paid_amount"))
        if paid == 0.0 and grand > 0.0 and outstanding < grand:
            paid = round(max(grand - outstanding, 0.0), 2)
        qty = _to_float(inv.get("total_qty"))

        seller_user = str(inv.get("seller_user") or inv.get("ve_vendedor_usuario") or inv.get("owner") or "Sin usuario").strip()
        seller_name = str(inv.get("seller_name") or inv.get("ve_vendedor_nombre") or seller_user).strip()
        channel = str(inv.get("canal_venta") or "Sin canal").strip() or "Sin canal"
        customer = str(inv.get("customer") or "").strip()
        customer_name = str(inv.get("customer_name") or customer or "Cliente").strip()
        posting_date = str(inv.get("posting_date") or "")[:10]
        fiscal_status = str(inv.get("ve_fiscal_status") or "").strip()
        is_fiscal_stamped = bool(inv.get("ve_numero_control")) or fiscal_status in ("Timbrada", "Simulada")
        is_cashea = bool(inv.get("cashea_order_id")) or bool(inv.get("cashea_status"))

        total_sales += grand
        net_sales += net
        tax_total += tax
        igtf_total += igtf
        paid_amount += paid
        outstanding_amount += outstanding
        total_qty += qty
        if is_return:
            return_count += 1
        else:
            invoice_count += 1
        if is_fiscal_stamped:
            fiscal_stamped_count += 1
        if is_cashea:
            cashea_count += 1
            cashea_total += grand
        if customer:
            all_customers.add(customer)

        if seller_user not in user_buckets:
            user_buckets[seller_user] = {
                "user": seller_user,
                "fullname": seller_name,
                "invoice_count": 0,
                "return_count": 0,
                "total_sales": 0.0,
                "net_sales": 0.0,
                "tax_total": 0.0,
                "igtf_total": 0.0,
                "paid_amount": 0.0,
                "outstanding_amount": 0.0,
                "total_qty": 0.0,
                "fiscal_stamped_count": 0,
                "cashea_count": 0,
                "cashea_total": 0.0,
                "customers": set(),
                "last_sale_date": posting_date,
            }
        ub = user_buckets[seller_user]
        if seller_name and ub["fullname"] == ub["user"] and seller_name != seller_user:
            ub["fullname"] = seller_name
        if is_return:
            ub["return_count"] += 1
        else:
            ub["invoice_count"] += 1
        ub["total_sales"] += grand
        ub["net_sales"] += net
        ub["tax_total"] += tax
        ub["igtf_total"] += igtf
        ub["paid_amount"] += paid
        ub["outstanding_amount"] += outstanding
        ub["total_qty"] += qty
        if is_fiscal_stamped:
            ub["fiscal_stamped_count"] += 1
        if is_cashea:
            ub["cashea_count"] += 1
            ub["cashea_total"] += grand
        if customer:
            ub["customers"].add(customer)
        if posting_date and (not ub["last_sale_date"] or posting_date > ub["last_sale_date"]):
            ub["last_sale_date"] = posting_date

        cb = channel_buckets[channel]
        cb["channel"] = channel
        if not is_return:
            cb["invoice_count"] += 1
        cb["total_sales"] += grand

        if posting_date:
            db = daily_buckets[posting_date]
            db["date"] = posting_date
            if not is_return:
                db["invoice_count"] += 1
            db["total_sales"] += grand

        if customer:
            if customer not in customer_buckets:
                customer_buckets[customer] = {
                    "customer": customer,
                    "customer_name": customer_name,
                    "invoice_count": 0,
                    "total_sales": 0.0,
                }
            if not is_return:
                customer_buckets[customer]["invoice_count"] += 1
            customer_buckets[customer]["total_sales"] += grand

        recent_invoices.append(
            {
                "name": inv.get("name") or "",
                "posting_date": posting_date,
                "seller_user": seller_user,
                "seller_name": seller_name,
                "customer": customer,
                "customer_name": customer_name,
                "canal_venta": channel,
                "grand_total": round(grand, 2),
                "paid_amount": round(paid, 2),
                "outstanding_amount": round(outstanding, 2),
                "ve_fiscal_status": fiscal_status or ("Timbrada" if is_fiscal_stamped else "Pendiente"),
                "ve_numero_control": inv.get("ve_numero_control") or "",
                "cashea_order_id": inv.get("cashea_order_id") or "",
                "cashea_status": inv.get("cashea_status") or "",
                "currency": inv.get("currency") or currency,
                "is_return": is_return,
            }
        )

    by_user = []
    for ub in user_buckets.values():
        cnt = ub["invoice_count"] or ub["return_count"] or 1
        share_pct = round((ub["total_sales"] / total_sales) * 100.0, 1) if total_sales > 0 else 0.0
        by_user.append(
            {
                "user": ub["user"],
                "fullname": ub["fullname"],
                "invoice_count": ub["invoice_count"],
                "return_count": ub["return_count"],
                "share_pct": share_pct,
                "total_sales": round(ub["total_sales"], 2),
                "net_sales": round(ub["net_sales"], 2),
                "tax_total": round(ub["tax_total"], 2),
                "igtf_total": round(ub["igtf_total"], 2),
                "paid_amount": round(ub["paid_amount"], 2),
                "outstanding_amount": round(ub["outstanding_amount"], 2),
                "avg_ticket": round(ub["total_sales"] / cnt, 2) if ub["invoice_count"] > 0 else 0.0,
                "total_qty": round(ub["total_qty"], 2),
                "unique_customers": len(ub["customers"]),
                "fiscal_stamped_count": ub["fiscal_stamped_count"],
                "cashea_count": ub["cashea_count"],
                "cashea_total": round(ub["cashea_total"], 2),
                "last_sale_date": ub["last_sale_date"],
            }
        )
    by_user.sort(key=lambda r: (-r["total_sales"], -r["invoice_count"], r["fullname"]))

    by_channel = []
    for cb in channel_buckets.values():
        share_pct = round((cb["total_sales"] / total_sales) * 100.0, 1) if total_sales > 0 else 0.0
        by_channel.append(
            {
                "channel": cb["channel"],
                "invoice_count": cb["invoice_count"],
                "total_sales": round(cb["total_sales"], 2),
                "share_pct": share_pct,
            }
        )
    by_channel.sort(key=lambda r: (-r["total_sales"], r["channel"]))

    daily_trend = [
        {
            "date": db["date"],
            "invoice_count": db["invoice_count"],
            "total_sales": round(db["total_sales"], 2),
        }
        for db in sorted(daily_buckets.values(), key=lambda x: x["date"])
    ]

    item_buckets: dict[str, dict] = {}
    for row in invoice_items or []:
        code = str(row.get("item_code") or "").strip()
        if not code:
            continue
        if code not in item_buckets:
            item_buckets[code] = {
                "item_code": code,
                "item_name": str(row.get("item_name") or code),
                "qty": 0.0,
                "amount": 0.0,
                "parents": set(),
            }
        ib = item_buckets[code]
        ib["qty"] += _to_float(row.get("qty"))
        ib["amount"] += _to_float(row.get("amount"))
        if row.get("parent"):
            ib["parents"].add(str(row["parent"]))

    top_items = sorted(
        [
            {
                "item_code": ib["item_code"],
                "item_name": ib["item_name"],
                "qty": round(ib["qty"], 2),
                "amount": round(ib["amount"], 2),
                "invoice_count": len(ib["parents"]),
            }
            for ib in item_buckets.values()
        ],
        key=lambda r: (-r["amount"], -r["qty"]),
    )[:10]

    top_customers = sorted(
        [
            {
                "customer": cb["customer"],
                "customer_name": cb["customer_name"],
                "invoice_count": cb["invoice_count"],
                "total_sales": round(cb["total_sales"], 2),
            }
            for cb in customer_buckets.values()
        ],
        key=lambda r: (-r["total_sales"], -r["invoice_count"]),
    )[:10]

    recent_invoices.sort(key=lambda r: (r["posting_date"], r["name"]), reverse=True)

    summary = {
        "currency": currency,
        "total_sales": round(total_sales, 2),
        "net_sales": round(net_sales, 2),
        "tax_total": round(tax_total, 2),
        "igtf_total": round(igtf_total, 2),
        "paid_amount": round(paid_amount, 2),
        "outstanding_amount": round(outstanding_amount, 2),
        "invoice_count": invoice_count,
        "return_count": return_count,
        "avg_ticket": round(total_sales / invoice_count, 2) if invoice_count > 0 else 0.0,
        "total_qty": round(total_qty, 2),
        "unique_customers": len(all_customers),
        "unique_sellers": len(by_user),
        "fiscal_stamped_count": fiscal_stamped_count,
        "cashea_count": cashea_count,
        "cashea_total": round(cashea_total, 2),
    }

    return {
        "summary": summary,
        "by_user": by_user,
        "by_channel": by_channel,
        "daily_trend": daily_trend,
        "top_items": top_items,
        "top_customers": top_customers,
        "invoices": recent_invoices[:100],
    }
