from __future__ import annotations

from datetime import date


def _to_float(val) -> float:
    try:
        return float(val or 0.0)
    except (TypeError, ValueError):
        return 0.0


def compute_client_consumption(
    invoices: list[dict],
    delivery_notes: list[dict] | None = None,
    customer_meta: dict[str, dict] | None = None,
    default_currency: str = "USD",
    page: int = 1,
    page_size: int = 25,
) -> dict:
    """Agrupa el consumo total por cliente y el desglose de cuánto ha comprado por cada vendedor."""
    meta_map = customer_meta or {}
    clients_map: dict[str, dict] = {}
    currency = default_currency or "USD"

    def _ensure_client(cust_id: str, cust_name: str) -> dict:
        if cust_id not in clients_map:
            m = meta_map.get(cust_id, {})
            clients_map[cust_id] = {
                "customer": cust_id,
                "customer_name": cust_name or m.get("customer_name") or cust_id,
                "rif_cedula": m.get("ve_rif_cedula") or m.get("tax_id") or "",
                "invoice_count": 0,
                "total_consumed": 0.0,
                "paid_amount": 0.0,
                "outstanding_amount": 0.0,
                "total_qty": 0.0,
                "pending_dn_count": 0,
                "pending_dn_amount": 0.0,
                "last_purchase_date": "",
                "sellers": {},
            }
        return clients_map[cust_id]

    for idx, inv in enumerate(invoices or []):
        if idx == 0 and inv.get("currency"):
            currency = str(inv["currency"])
        cust_id = str(inv.get("customer") or "").strip()
        if not cust_id:
            continue
        cust_name = str(inv.get("customer_name") or cust_id).strip()
        c = _ensure_client(cust_id, cust_name)

        grand = _to_float(inv.get("grand_total"))
        outstanding = _to_float(inv.get("outstanding_amount"))
        paid = _to_float(inv.get("paid_amount"))
        if paid == 0.0 and grand > 0.0 and outstanding < grand:
            paid = round(max(grand - outstanding, 0.0), 2)
        qty = _to_float(inv.get("total_qty"))
        posting_date = str(inv.get("posting_date") or "")[:10]

        seller_user = str(inv.get("seller_user") or inv.get("ve_vendedor_usuario") or inv.get("owner") or "Sin usuario").strip()
        seller_name = str(inv.get("seller_name") or inv.get("ve_vendedor_nombre") or seller_user).strip()

        c["invoice_count"] += 1
        c["total_consumed"] += grand
        c["paid_amount"] += paid
        c["outstanding_amount"] += outstanding
        c["total_qty"] += qty
        if posting_date and (not c["last_purchase_date"] or posting_date > c["last_purchase_date"]):
            c["last_purchase_date"] = posting_date

        if seller_user not in c["sellers"]:
            c["sellers"][seller_user] = {
                "seller_user": seller_user,
                "seller_name": seller_name,
                "invoice_count": 0,
                "total_amount": 0.0,
                "pending_dn_count": 0,
                "pending_dn_amount": 0.0,
            }
        sb = c["sellers"][seller_user]
        if seller_name and sb["seller_name"] == sb["seller_user"] and seller_name != seller_user:
            sb["seller_name"] = seller_name
        sb["invoice_count"] += 1
        sb["total_amount"] += grand

    for dn in delivery_notes or []:
        cust_id = str(dn.get("customer") or "").strip()
        if not cust_id:
            continue
        cust_name = str(dn.get("customer_name") or cust_id).strip()
        c = _ensure_client(cust_id, cust_name)
        amount = _to_float(dn.get("grand_total") or dn.get("net_total"))
        posting_date = str(dn.get("posting_date") or "")[:10]
        seller_user = str(dn.get("seller_user") or dn.get("ve_vendedor_usuario") or dn.get("owner") or "Sin usuario").strip()
        seller_name = str(dn.get("seller_name") or dn.get("ve_vendedor_nombre") or seller_user).strip()

        c["pending_dn_count"] += 1
        c["pending_dn_amount"] += amount
        if posting_date and (not c["last_purchase_date"] or posting_date > c["last_purchase_date"]):
            c["last_purchase_date"] = posting_date

        if seller_user not in c["sellers"]:
            c["sellers"][seller_user] = {
                "seller_user": seller_user,
                "seller_name": seller_name,
                "invoice_count": 0,
                "total_amount": 0.0,
                "pending_dn_count": 0,
                "pending_dn_amount": 0.0,
            }
        sb = c["sellers"][seller_user]
        sb["pending_dn_count"] += 1
        sb["pending_dn_amount"] += amount

    clients_list: list[dict] = []
    total_consumed_all = 0.0
    total_pending_dn_all = 0.0

    for c in clients_map.values():
        total_c = round(c["total_consumed"], 2)
        pending_c = round(c["pending_dn_amount"], 2)
        total_consumed_all += total_c
        total_pending_dn_all += pending_c

        by_seller = []
        for sb in c["sellers"].values():
            amt = round(sb["total_amount"], 2)
            share = round((amt / total_c) * 100.0, 1) if total_c > 0 else 0.0
            by_seller.append(
                {
                    "seller_user": sb["seller_user"],
                    "seller_name": sb["seller_name"],
                    "invoice_count": sb["invoice_count"],
                    "total_amount": amt,
                    "pending_dn_count": sb["pending_dn_count"],
                    "pending_dn_amount": round(sb["pending_dn_amount"], 2),
                    "share_pct": share,
                }
            )
        by_seller.sort(key=lambda r: (-r["total_amount"], -r["pending_dn_amount"], r["seller_name"]))

        clients_list.append(
            {
                "customer": c["customer"],
                "customer_name": c["customer_name"],
                "rif_cedula": c["rif_cedula"],
                "invoice_count": c["invoice_count"],
                "total_consumed": total_c,
                "paid_amount": round(c["paid_amount"], 2),
                "outstanding_amount": round(c["outstanding_amount"], 2),
                "total_qty": round(c["total_qty"], 2),
                "pending_dn_count": c["pending_dn_count"],
                "pending_dn_amount": pending_c,
                "last_purchase_date": c["last_purchase_date"],
                "by_seller": by_seller,
            }
        )

    clients_list.sort(key=lambda r: (-r["total_consumed"], -r["pending_dn_amount"], r["customer_name"]))
    total_customers = len(clients_list)
    page_size = min(max(int(page_size or 25), 1), 100)
    total_pages = max(1, (total_customers + page_size - 1) // page_size)
    page = min(max(int(page or 1), 1), total_pages)
    page_start = (page - 1) * page_size
    top_customer = clients_list[0]["customer_name"] if clients_list else "-"

    return {
        "summary": {
            "currency": currency,
            "total_customers": total_customers,
            "total_consumed": round(total_consumed_all, 2),
            "total_pending_dn": round(total_pending_dn_all, 2),
            "avg_per_customer": round(total_consumed_all / total_customers, 2) if total_customers else 0.0,
            "top_customer": top_customer,
        },
        "clients": clients_list[page_start : page_start + page_size],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_count": total_customers,
            "total_pages": total_pages,
        },
    }


def _period_date(value) -> date | None:
    raw = str(value or "")[:10]
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def _amount(row: dict, base_field: str = "base_amount", fallback_field: str = "amount") -> float:
    return _to_float(row.get(base_field) if row.get(base_field) is not None else row.get(fallback_field))


def _sum_by_currency(rows: list[dict], amount_field: str = "amount_base") -> list[dict]:
    totals: dict[str, float] = {}
    for row in rows:
        currency = str(row.get("base_currency") or row.get("currency") or "Sin moneda")
        totals[currency] = totals.get(currency, 0.0) + _to_float(row.get(amount_field))
    return [{"currency": currency, "amount": round(amount, 2)} for currency, amount in sorted(totals.items())]


def compute_client_profile(
    delivery_notes: list[dict],
    invoices: list[dict],
    payments: list[dict],
    delivery_note_items: list[dict],
    invoice_items: list[dict],
    from_date: str,
    to_date: str,
    default_currency: str = "USD",
    balance_reliable: bool = True,
    collections: list[dict] | None = None,
) -> dict:
    """Build an on-demand customer profile from submitted, dated ERP records."""
    start = _period_date(from_date)
    cutoff = _period_date(to_date)
    if not start or not cutoff or start > cutoff:
        raise ValueError("El período de análisis no es válido.")

    submitted_notes = [row for row in delivery_notes or [] if int(row.get("docstatus") or 0) == 1]
    submitted_invoices = [row for row in invoices or [] if int(row.get("docstatus") or 0) == 1]
    note_by_name = {str(row.get("name")): row for row in submitted_notes if row.get("name")}
    invoice_map = {str(row.get("name")): row for row in submitted_invoices if row.get("name")}

    invoice_to_notes: dict[str, set[str]] = {}
    for note in submitted_notes:
        invoice_name = str(note.get("ve_ne_factura") or "").strip()
        if invoice_name:
            invoice_to_notes.setdefault(invoice_name, set()).add(str(note.get("name")))
    for invoice in submitted_invoices:
        invoice_name = str(invoice.get("name") or "")
        note_name = str(invoice.get("delivery_note") or "").strip()
        if invoice_name and note_name:
            invoice_to_notes.setdefault(invoice_name, set()).add(note_name)
    for row in invoice_items or []:
        invoice_name = str(row.get("parent") or "")
        note_name = str(row.get("delivery_note") or "").strip()
        if invoice_name and note_name:
            invoice_to_notes.setdefault(invoice_name, set()).add(note_name)

    linked_invoice_names = set(invoice_to_notes)
    events = []
    seller_totals: dict[str, dict] = {}
    for note in submitted_notes:
        if bool(note.get("is_return")):
            continue
        posting = _period_date(note.get("posting_date"))
        if not posting or not start <= posting <= cutoff:
            continue
        seller_user = str(note.get("seller_user") or note.get("owner") or "Sin usuario").strip()
        seller_name = str(note.get("seller_name") or seller_user).strip()
        currency = str(note.get("base_currency") or note.get("currency") or default_currency)
        amount = _amount(note, "base_grand_total", "grand_total")
        event = {
            "source": "Delivery Note",
            "name": str(note.get("name") or ""),
            "date": posting.isoformat(),
            "amount": amount,
            "currency": currency,
            "seller_user": seller_user,
            "seller_name": seller_name,
        }
        events.append(event)
        seller = seller_totals.setdefault(
            seller_user,
            {"seller_user": seller_user, "seller_name": seller_name, "purchase_count": 0, "amount_by_currency": {}},
        )
        seller["purchase_count"] += 1
        seller["amount_by_currency"][currency] = seller["amount_by_currency"].get(currency, 0.0) + amount

    for invoice in submitted_invoices:
        invoice_name = str(invoice.get("name") or "")
        if invoice_name in linked_invoice_names or bool(invoice.get("is_return")):
            continue
        posting = _period_date(invoice.get("posting_date"))
        if not posting or not start <= posting <= cutoff:
            continue
        seller_user = str(invoice.get("seller_user") or invoice.get("owner") or "Sin usuario").strip()
        seller_name = str(invoice.get("seller_name") or seller_user).strip()
        currency = str(invoice.get("base_currency") or invoice.get("currency") or default_currency)
        amount = _amount(invoice, "base_grand_total", "grand_total")
        events.append(
            {
                "source": "Sales Invoice",
                "name": invoice_name,
                "date": posting.isoformat(),
                "amount": amount,
                "currency": currency,
                "seller_user": seller_user,
                "seller_name": seller_name,
            }
        )
        seller = seller_totals.setdefault(
            seller_user,
            {"seller_user": seller_user, "seller_name": seller_name, "purchase_count": 0, "amount_by_currency": {}},
        )
        seller["purchase_count"] += 1
        seller["amount_by_currency"][currency] = seller["amount_by_currency"].get(currency, 0.0) + amount

    events.sort(key=lambda row: (row["date"], row["source"], row["name"]))
    distinct_dates = sorted({row["date"] for row in events})
    gaps = [
        (_period_date(later) - _period_date(earlier)).days
        for earlier, later in zip(distinct_dates, distinct_dates[1:])
    ]
    average_gap = round(sum(gaps) / len(gaps), 1) if len(distinct_dates) >= 3 and gaps else None
    last_purchase_date = distinct_dates[-1] if distinct_dates else ""
    days_since_last_purchase = (cutoff - _period_date(last_purchase_date)).days if last_purchase_date else None
    contact_recommended = bool(
        len(distinct_dates) >= 3
        and average_gap is not None
        and days_since_last_purchase is not None
        and days_since_last_purchase > average_gap
    )
    seller_rank = sorted(
        seller_totals.values(),
        key=lambda row: (
            -row["purchase_count"],
            -row["amount_by_currency"].get(default_currency or "USD", 0.0),
            row["seller_name"],
        ),
    )
    seller_breakdown = [
        {
            "seller_user": row["seller_user"],
            "seller_name": row["seller_name"],
            "purchase_count": row["purchase_count"],
            "amount_by_currency": [
                {"currency": currency, "amount": round(amount, 2)}
                for currency, amount in sorted(row["amount_by_currency"].items())
            ],
        }
        for row in seller_rank
    ]

    product_totals: dict[tuple[str, str], dict] = {}
    for row in delivery_note_items or []:
        note = note_by_name.get(str(row.get("parent") or ""))
        posting = _period_date((note or {}).get("posting_date"))
        if not note or not posting or not start <= posting <= cutoff:
            continue
        item_code = str(row.get("item_code") or "").strip()
        if not item_code:
            continue
        currency = str(row.get("base_currency") or row.get("currency") or default_currency)
        key = (item_code, currency)
        product = product_totals.setdefault(
            key,
            {"item_code": item_code, "item_name": row.get("item_name") or item_code, "qty": 0.0, "amount": 0.0, "currency": currency},
        )
        qty = _to_float(row.get("qty"))
        amount = _amount(row, "base_amount", "amount")
        if bool(row.get("is_return")) or bool(note.get("is_return")):
            qty, amount = -abs(qty), -abs(amount)
        product["qty"] += qty
        product["amount"] += amount

    for row in invoice_items or []:
        invoice = invoice_map.get(str(row.get("parent") or ""))
        if not invoice:
            continue
        posting = _period_date(invoice.get("posting_date"))
        invoice_name = str(invoice.get("name") or "")
        if not posting or not start <= posting <= cutoff or invoice_name in linked_invoice_names:
            continue
        item_code = str(row.get("item_code") or "").strip()
        if not item_code:
            continue
        currency = str(row.get("base_currency") or invoice.get("base_currency") or invoice.get("currency") or default_currency)
        key = (item_code, currency)
        product = product_totals.setdefault(
            key,
            {"item_code": item_code, "item_name": row.get("item_name") or item_code, "qty": 0.0, "amount": 0.0, "currency": currency},
        )
        qty = _to_float(row.get("qty"))
        amount = _amount(row, "base_amount", "amount")
        if bool(invoice.get("is_return")):
            qty, amount = -abs(qty), -abs(amount)
        product["qty"] += qty
        product["amount"] += amount

    products = [
        {**row, "qty": round(row["qty"], 2), "amount": round(row["amount"], 2)}
        for row in product_totals.values()
    ]
    products.sort(key=lambda row: (-abs(row["qty"]), row["item_name"], row["currency"]))

    payments_by_invoice: dict[str, list[dict]] = {}
    collections_by_currency: dict[str, float] = {}
    billed_by_currency: dict[str, float] = {}
    for invoice in submitted_invoices:
        posting = _period_date(invoice.get("posting_date"))
        if not posting or not start <= posting <= cutoff:
            continue
        currency = str(invoice.get("base_currency") or invoice.get("currency") or default_currency)
        amount = _amount(invoice, "base_grand_total", "grand_total")
        if bool(invoice.get("is_return")):
            amount = -abs(amount)
        billed_by_currency[currency] = billed_by_currency.get(currency, 0.0) + amount

    for payment in payments or []:
        invoice_name = str(payment.get("invoice") or payment.get("reference_name") or "")
        invoice = invoice_map.get(invoice_name)
        payment_date = _period_date(payment.get("posting_date"))
        if not payment_date or payment_date > cutoff:
            continue
        amount = _amount(payment, "amount_base", "allocated_amount")
        if invoice:
            payments_by_invoice.setdefault(invoice_name, []).append(
                {"date": payment_date, "amount": amount}
            )
        if collections is None and start <= payment_date <= cutoff:
            currency = str(
                (invoice or {}).get("base_currency")
                or payment.get("base_currency")
                or (invoice or {}).get("currency")
                or default_currency
            )
            collections_by_currency[currency] = collections_by_currency.get(currency, 0.0) + amount

    if collections is not None:
        for collection in collections:
            collection_date = _period_date(collection.get("posting_date"))
            if not collection_date or not start <= collection_date <= cutoff:
                continue
            currency = str(collection.get("base_currency") or default_currency)
            amount = _amount(collection, "amount_base", "amount")
            collections_by_currency[currency] = collections_by_currency.get(currency, 0.0) + amount

    returns_by_invoice: dict[str, list[dict]] = {}
    for invoice in submitted_invoices:
        if not bool(invoice.get("is_return")):
            continue
        invoice_date = _period_date(invoice.get("posting_date"))
        original = str(invoice.get("return_against") or "")
        if original and invoice_date:
            returns_by_invoice.setdefault(original, []).append(
                {"date": invoice_date, "amount": abs(_amount(invoice, "base_grand_total", "grand_total"))}
            )

    balance_by_currency: dict[str, float] = {}
    score_obligations = []
    for invoice in submitted_invoices:
        if bool(invoice.get("is_return")):
            continue
        invoice_name = str(invoice.get("name") or "")
        posting = _period_date(invoice.get("posting_date"))
        if not invoice_name or not posting or posting > cutoff:
            continue
        due_date = _period_date(invoice.get("due_date"))
        currency = str(invoice.get("base_currency") or invoice.get("currency") or default_currency)
        original_amount = max(0.0, _amount(invoice, "base_grand_total", "grand_total"))
        paid_to_cutoff = sum(
            payment["amount"]
            for payment in payments_by_invoice.get(invoice_name, [])
            if payment["date"] <= cutoff
        )
        credits_to_cutoff = sum(
            adjustment["amount"]
            for adjustment in returns_by_invoice.get(invoice_name, [])
            if adjustment["date"] <= cutoff
        )
        balance = max(0.0, original_amount - paid_to_cutoff - credits_to_cutoff)
        balance_by_currency[currency] = balance_by_currency.get(currency, 0.0) + balance
        if due_date and start <= due_date <= cutoff and original_amount > 0:
            paid_by_due = sum(
                payment["amount"]
                for payment in payments_by_invoice.get(invoice_name, [])
                if payment["date"] <= due_date
            )
            credits_by_due = sum(
                adjustment["amount"]
                for adjustment in returns_by_invoice.get(invoice_name, [])
                if adjustment["date"] <= due_date
            )
            amount_due = max(0.0, original_amount - credits_by_due)
            score_obligations.append(
                {
                    "invoice": invoice_name,
                    "due_date": due_date.isoformat(),
                    "amount": amount_due,
                    "paid_by_due": min(max(paid_by_due, 0), amount_due),
                    "balance_at_cutoff": balance,
                    "currency": currency,
                }
            )

    score_currencies = {row["currency"] for row in score_obligations if row["amount"] > 0}
    score_sample = [row for row in score_obligations if row["amount"] > 0]
    score_available = balance_reliable and len(score_sample) >= 3 and len(score_currencies) == 1
    if score_available:
        total_obligations = sum(row["amount"] for row in score_sample)
        timely_factor = sum(row["paid_by_due"] for row in score_sample) / total_obligations
        no_overdue_factor = sum(
            row["amount"] for row in score_sample if row["balance_at_cutoff"] <= 0.01
        ) / total_obligations
        combined = 0.7 * timely_factor + 0.3 * no_overdue_factor
        score = max(1, min(10, int(round(1 + 9 * combined))))
        credit_score = {
            "value": score,
            "label": str(score),
            "timely_payment_pct": round(timely_factor * 100, 1),
            "no_overdue_balance_pct": round(no_overdue_factor * 100, 1),
            "timely_weight_pct": 70,
            "no_overdue_weight_pct": 30,
            "obligations_count": len(score_sample),
            "sample_minimum": 3,
            "due_dates": [row["due_date"] for row in score_sample],
            "obligations": [
                {
                    "invoice": row["invoice"],
                    "due_date": row["due_date"],
                    "amount": round(row["amount"], 2),
                    "paid_by_due": round(row["paid_by_due"], 2),
                    "balance_at_cutoff": round(row["balance_at_cutoff"], 2),
                    "currency": row["currency"],
                }
                for row in score_sample
            ],
            "currency": next(iter(score_currencies)),
            "cutoff_date": cutoff.isoformat(),
        }
    else:
        credit_score = {
            "value": None,
            "label": "Sin datos suficientes",
            "timely_payment_pct": None,
            "no_overdue_balance_pct": None,
            "timely_weight_pct": 70,
            "no_overdue_weight_pct": 30,
            "obligations_count": len(score_sample),
            "sample_minimum": 3,
            "due_dates": [row["due_date"] for row in score_sample],
            "obligations": [],
            "currency": next(iter(score_currencies)) if len(score_currencies) == 1 else "",
            "cutoff_date": cutoff.isoformat(),
        }

    purchase_amounts: dict[str, float] = {}
    purchase_counts_by_currency: dict[str, int] = {}
    for event in events:
        purchase_amounts[event["currency"]] = purchase_amounts.get(event["currency"], 0.0) + event["amount"]
        purchase_counts_by_currency[event["currency"]] = purchase_counts_by_currency.get(event["currency"], 0) + 1
    purchase_count = len(events)
    typical_ticket = [
        {"currency": currency, "amount": round(amount / purchase_counts_by_currency[currency], 2), "purchase_count": purchase_counts_by_currency[currency]}
        for currency, amount in sorted(purchase_amounts.items())
        if purchase_counts_by_currency.get(currency)
    ]
    return {
        "period": {"from_date": start.isoformat(), "to_date": cutoff.isoformat()},
        "purchase_metrics": {
            "purchase_count": purchase_count,
            "distinct_purchase_dates": len(distinct_dates),
            "average_days_between_purchases": average_gap,
            "last_purchase_date": last_purchase_date,
            "days_since_last_purchase": days_since_last_purchase,
            "typical_ticket_by_currency": typical_ticket,
            "contact_recommended": contact_recommended,
            "contact_reason": (
                f"Han pasado {days_since_last_purchase} días desde la última compra; "
                f"el promedio observado es {average_gap} días en {len(distinct_dates)} fechas."
                if contact_recommended else ""
            ),
            "suggested_seller": seller_breakdown[0] if seller_breakdown else None,
            "cadence_sample_dates": distinct_dates,
        },
        "seller_relationship": seller_breakdown,
        "products": products,
        "billing": {
            "by_currency": [
                {"currency": currency, "amount": round(amount, 2)}
                for currency, amount in sorted(billed_by_currency.items())
            ]
        },
        "collections": {
            "by_currency": [
                {"currency": currency, "amount": round(amount, 2)}
                for currency, amount in sorted(collections_by_currency.items())
            ]
        },
        "balance_at_cutoff": {
            "as_of": cutoff.isoformat(),
            "reliable": bool(balance_reliable),
            "by_currency": [
                {"currency": currency, "amount": round(amount, 2)}
                for currency, amount in sorted(balance_by_currency.items())
            ],
            "note": "Saldo reconstruido con facturas, referencias de pago y devoluciones confirmadas." if balance_reliable else "No fue posible reconstruir el saldo al corte de forma fiable.",
        },
        "credit_score": credit_score,
        "quality": {
            "enough_purchase_dates_for_cadence": len(distinct_dates) >= 3,
            "enough_obligations_for_score": len(score_sample) >= 3,
            "balance_reliable": bool(balance_reliable),
            "warnings": [] if balance_reliable else ["Algunos pagos o ajustes no pudieron reconstruirse al corte."],
        },
    }


def build_customer_package_suggestions(
    purchase_baskets: list[dict],
    inventory: list[dict],
    auto_discount_tiers: list[dict] | None = None,
    auto_discount_enabled: bool = True,
    minimum_margin_pct: float = 15.0,
    min_recurrences: int = 2,
    max_products_per_package: int = 5,
) -> list[dict]:
    """Suggest editable, stock-checked bundles and only margin-safe configured discounts."""
    from cima_ve.services.delivery_note_service import match_auto_discount_tier

    baskets_by_transaction: dict[str, dict[str, dict]] = {}
    for index, basket in enumerate(purchase_baskets or []):
        transaction_id = str(basket.get("transaction_id") or f"row-{index}")
        currency = str(basket.get("currency") or "USD")
        rows = baskets_by_transaction.setdefault(transaction_id, {})
        for item in basket.get("items") or []:
            item_code = str(item.get("item_code") or "").strip()
            qty = _to_float(item.get("qty"))
            if not item_code or qty <= 0:
                continue
            current = rows.setdefault(item_code, {"qty": 0.0, "currency": currency})
            current["qty"] += qty

    occurrences: dict[str, list[float]] = {}
    pair_occurrences: dict[tuple[str, str], list[dict[str, float]]] = {}
    for basket in baskets_by_transaction.values():
        codes = sorted(basket)
        for code in codes:
            occurrences.setdefault(code, []).append(float(basket[code]["qty"]))
        for left_index, left in enumerate(codes):
            for right in codes[left_index + 1 :]:
                pair_occurrences.setdefault((left, right), []).append(
                    {left: float(basket[left]["qty"]), right: float(basket[right]["qty"])}
                )

    def median(values: list[float]) -> float:
        ordered = sorted(values)
        middle = len(ordered) // 2
        return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2

    inventory_by_code = {str(item.get("item_code") or ""): item for item in inventory or []}
    minimum_margin = min(max(float(minimum_margin_pct or 0), 0.0), 99.0)
    candidates: list[dict] = []

    recurring_codes = [
        code for code, quantities in sorted(occurrences.items(), key=lambda row: (-len(row[1]), row[0]))
        if len(quantities) >= min_recurrences
    ][:max_products_per_package]
    if recurring_codes:
        candidates.append(
            {
                "package_id": "recurrent-" + "-".join(recurring_codes),
                "name": "Selección recurrente" if len(recurring_codes) > 1 else "Producto recurrente",
                "source": "Artículos comprados repetidamente" if len(recurring_codes) > 1 else "Producto comprado repetidamente",
                "recurrence_count": min(len(occurrences[code]) for code in recurring_codes),
                "items": [
                    {"item_code": code, "qty": median(occurrences[code])}
                    for code in recurring_codes
                ],
            }
        )

    common_pairs = sorted(
        ((pair, rows) for pair, rows in pair_occurrences.items() if len(rows) >= min_recurrences),
        key=lambda entry: (-len(entry[1]), entry[0]),
    )
    for index, (pair, baskets) in enumerate(common_pairs[:3], start=1):
        candidates.append(
            {
                "package_id": f"together-{index}-" + "-".join(pair),
                "name": "Comprados juntos",
                "source": "Combinación repetida en compras",
                "recurrence_count": len(baskets),
                "items": [
                    {"item_code": code, "qty": median([basket[code] for basket in baskets])}
                    for code in pair
                ],
            }
        )

    unique_candidates = []
    seen_package_items = set()
    for candidate in candidates:
        item_signature = tuple(sorted(item["item_code"] for item in candidate["items"]))
        if item_signature in seen_package_items:
            continue
        seen_package_items.add(item_signature)
        unique_candidates.append(candidate)

    packages = []
    for candidate in unique_candidates:
        package_lines = []
        currencies = set()
        subtotal = 0.0
        total_cost = 0.0
        discount_limits = []
        current_margins = []
        all_costs_reliable = True
        all_prices_valid = True
        all_stock_available = True
        for item in candidate["items"]:
            product = inventory_by_code.get(item["item_code"], {})
            qty = round(max(float(item["qty"] or 0), 0.01), 2)
            price = _to_float(product.get("price"))
            cost = product.get("unit_cost_price_currency")
            cost_reliable = bool(product.get("cost_reliable")) and cost is not None and _to_float(cost) > 0
            cost = _to_float(cost) if cost_reliable else 0.0
            currency = str(product.get("currency") or "USD")
            stock_qty = max(0.0, _to_float(product.get("stock_qty")))
            available = bool(product) and stock_qty + 0.0001 >= qty
            currencies.add(currency)
            all_stock_available = all_stock_available and available
            all_costs_reliable = all_costs_reliable and cost_reliable
            all_prices_valid = all_prices_valid and price > 0
            subtotal += price * qty
            total_cost += cost * qty
            if cost_reliable and price > 0:
                current_margins.append((price - cost) / price * 100)
                minimum_price = cost / (1 - minimum_margin / 100)
                discount_limits.append(max(0.0, (price - minimum_price) / price * 100))
            package_lines.append(
                {
                    "item_code": item["item_code"],
                    "item_name": str(product.get("item_name") or item["item_code"]),
                    "qty": qty,
                    "stock_qty": round(stock_qty, 2),
                    "available": available,
                    "rate": round(price, 2),
                    "price_list_rate": round(_to_float(product.get("price_list_rate")), 2),
                    "pricing_rules": str(product.get("pricing_rules") or ""),
                    "currency": currency,
                    "unit_cost_reliable": cost_reliable,
                }
            )

        currency_comparable = len(currencies) <= 1
        package_currency = next(iter(currencies)) if len(currencies) == 1 else ""
        rule = match_auto_discount_tier(subtotal, auto_discount_tiers or []) if auto_discount_enabled else None
        rule_discount_pct = float((rule or {}).get("discount_percentage") or 0)
        max_safe_discount_pct = min(discount_limits) if discount_limits else 0.0
        current_price_margin_safe = bool(
            all_costs_reliable
            and all_prices_valid
            and len(current_margins) == len(package_lines)
            and all(margin + 0.0001 >= minimum_margin for margin in current_margins)
        )
        discount_allowed = bool(
            rule_discount_pct > 0
            and all_costs_reliable
            and all_prices_valid
            and currency_comparable
            and all_stock_available
            and current_price_margin_safe
            and max_safe_discount_pct + 0.0001 >= rule_discount_pct
        )
        discount_pct = rule_discount_pct if discount_allowed else 0.0
        discount_amount = round(subtotal * discount_pct / 100, 2)
        final_total = round(subtotal - discount_amount, 2)
        margin_pct = round((final_total - total_cost) / final_total * 100, 2) if final_total > 0 and all_costs_reliable else None
        warnings = []
        if not all_stock_available:
            warnings.append("Stock insuficiente en el almacén seleccionado para cubrir las cantidades típicas.")
        if not all_costs_reliable:
            warnings.append("Falta costo confiable o comparable; no se sugiere descuento.")
        if not currency_comparable:
            warnings.append("Los artículos tienen monedas de venta distintas; no se calcula un descuento conjunto.")
        if rule_discount_pct > 0 and not discount_allowed and all_costs_reliable:
            warnings.append("La regla de descuento vigente reduciría el margen por debajo del mínimo configurado.")
        if not current_price_margin_safe and all_costs_reliable and all_prices_valid:
            warnings.append("El precio vigente, incluidas reglas de precio, ya queda por debajo del margen mínimo.")
        packages.append(
            {
                **candidate,
                "currency": package_currency,
                "items": package_lines,
                "subtotal": round(subtotal, 2),
                "suggested_discount_pct": round(discount_pct, 2),
                "suggested_discount_amount": discount_amount,
                "total_after_discount": final_total,
                "discount_rule_label": str((rule or {}).get("label") or "") if discount_allowed else "",
                "minimum_margin_pct": minimum_margin,
                "estimated_margin_pct": margin_pct,
                "current_price_margin_pct": round(min(current_margins), 2) if current_margins else None,
                "discount_eligible": discount_allowed,
                "available": all_stock_available,
                "editable": True,
                "warnings": warnings,
            }
        )
    return packages
