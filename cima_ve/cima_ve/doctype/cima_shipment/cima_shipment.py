from decimal import Decimal, ROUND_HALF_UP

from frappe.model.document import Document

from cima_ve.services.purchasing_service import (
	shipment_event_needs_notification,
	validate_shipment_allocations,
)


class CimaShipment(Document):
	def after_insert(self):
		self._send_internal_shipment_notifications()

	def on_update(self):
		self._send_internal_shipment_notifications()

	def validate(self):
		import frappe

		if self.status == "En tránsito" and not self.tracking_number and not self.tracking_unavailable_reason:
			frappe.throw("Para pasar a En tránsito indica el tracking o explica por qué el transportista no lo proporciona.")
		if not self.items:
			frappe.throw("El embarque debe incluir al menos una línea de orden.")
		if self.allocation_basis not in {"volume", "value", "quantity"}:
			frappe.throw("La base de reparto del flete no es válida.")
		purchase_order_items = [line.purchase_order_item for line in self.items]
		if len(purchase_order_items) != len(set(purchase_order_items)):
			frappe.throw("Una línea de orden solo puede aparecer una vez por embarque.")

		order_names = set()
		for line in self.items:
			order_name = frappe.db.get_value("Purchase Order Item", line.purchase_order_item, "parent")
			if not order_name:
				frappe.throw(f"La línea de orden {line.purchase_order_item} no existe.")
			order_names.add(order_name)
		for order_name in sorted(order_names):
			frappe.db.sql("SELECT name FROM `tabPurchase Order` WHERE name = %s FOR UPDATE", (order_name,))

		shipment_line_ids = [line.name for line in self.items]
		line_placeholders = ", ".join(["%s"] * len(shipment_line_ids))
		received_rows = frappe.db.sql(
			f"""
			SELECT receipt_item.cima_shipment_line, SUM(receipt_item.qty) AS received_qty
			FROM `tabPurchase Receipt Item` receipt_item
			INNER JOIN `tabPurchase Receipt` receipt ON receipt.name = receipt_item.parent
			WHERE receipt_item.cima_shipment_line IN ({line_placeholders})
				AND receipt.docstatus = 1 AND receipt.is_return = 0
			GROUP BY receipt_item.cima_shipment_line
			""",
			tuple(shipment_line_ids),
			as_dict=True,
		)
		received_by_line = {row.cima_shipment_line: float(row.received_qty or 0) for row in received_rows}

		requested_lines = []
		purchase_items = {}
		orders = {}
		for line in self.items:
			row = frappe.db.get_value(
				"Purchase Order Item",
				line.purchase_order_item,
				["parent", "item_code", "qty", "received_qty", "warehouse"],
				as_dict=True,
			)
			if not row:
				frappe.throw(f"La línea de orden {line.purchase_order_item} no existe.")
			if row.item_code != line.item_code or row.parent != line.purchase_order or row.warehouse != line.warehouse:
				frappe.throw(f"La línea {line.purchase_order_item} no coincide con la orden, el producto o el almacén.")
			if row.parent not in orders:
				order = frappe.get_doc("Purchase Order", row.parent)
				frappe.has_permission("Purchase Order", "read", doc=order, throw=True)
				if order.docstatus != 1 or order.status in {"Closed", "Cancelled", "Completed"}:
					frappe.throw(f"La orden {row.parent} no está abierta para embarque.")
				orders[row.parent] = order
			purchase_items[line.purchase_order_item] = {
				"purchase_order": row.parent,
				"item_code": row.item_code,
				"qty": row.qty,
				"received_qty": max(float(row.received_qty or 0) - received_by_line.get(line.name, 0), 0),
				"warehouse": row.warehouse,
			}
			requested_lines.append(
				{
					"purchase_order": line.purchase_order,
					"purchase_order_item": line.purchase_order_item,
					"item_code": line.item_code,
					"qty": line.qty,
					"warehouse": line.warehouse,
				}
			)

		companies = {order.company for order in orders.values()}
		if len(companies) != 1 or self.company not in companies:
			frappe.throw("Las órdenes del embarque deben pertenecer a la misma empresa del envío.")

		row_ids = list(purchase_items)
		placeholders = ", ".join(["%s"] * len(row_ids))
		values = row_ids[:]
		exclude_current = ""
		if self.name:
			exclude_current = "AND shipment.name != %s"
			values.append(self.name)
		rows = frappe.db.sql(
			f"""
			SELECT line.purchase_order_item, line.qty,
				COALESCE(received.received_qty, 0) AS received_qty
			FROM `tabCima Shipment Line` line
			INNER JOIN `tabCima Shipment` shipment ON shipment.name = line.parent
			LEFT JOIN (
				SELECT receipt_item.cima_shipment_line, SUM(receipt_item.qty) AS received_qty
				FROM `tabPurchase Receipt Item` receipt_item
				INNER JOIN `tabPurchase Receipt` receipt ON receipt.name = receipt_item.parent
				WHERE receipt.docstatus = 1 AND receipt.is_return = 0
				GROUP BY receipt_item.cima_shipment_line
			) received ON received.cima_shipment_line = line.name
			WHERE line.purchase_order_item IN ({placeholders})
				AND shipment.status != 'Cancelado'
				{exclude_current}
			""",
			tuple(values),
			as_dict=True,
		)
		allocations = {}
		for row in rows:
			allocations.setdefault(row.purchase_order_item, []).append(
				{"qty": row.qty, "received_qty": row.received_qty}
			)
		try:
			validate_shipment_allocations(requested_lines, purchase_items, allocations)
		except ValueError as exc:
			frappe.throw(str(exc))

		received_values = [received_by_line.get(line.name, 0) for line in self.items]
		if received_values and all(float(line.qty or 0) - received_by_line.get(line.name, 0) <= 0.0001 for line in self.items):
			self.receipt_status = "Recibido total"
		elif any(value > 0 for value in received_values):
			self.receipt_status = "Recibido parcial"
		else:
			self.receipt_status = "Pendiente"

		for charge in self.charges:
			amount = float(charge.amount or 0)
			exchange_rate = float(charge.exchange_rate or 0)
			if amount < 0 or exchange_rate <= 0:
				frappe.throw("Cada cargo debe tener un monto no negativo y una tasa de cambio mayor a 0.")
			charge.base_amount = float(
				(Decimal(str(amount)) * Decimal(str(exchange_rate))).quantize(
					Decimal("0.01"), rounding=ROUND_HALF_UP
				)
			)
			if charge.expense_account:
				account = frappe.db.get_value(
					"Account", charge.expense_account, ["company", "is_group", "root_type"], as_dict=True
				)
				if not account or account.company != self.company or account.is_group or account.root_type != "Expense":
					frappe.throw(f"La cuenta {charge.expense_account} debe ser de gasto, imputable y de la empresa del embarque.")

		self._record_manual_history()

	def _send_internal_shipment_notifications(self):
		import frappe

		pending_events = [
			event for event in self.events
			if shipment_event_needs_notification(event.event_type, event.notification_sent)
		]
		if not pending_events:
			return

		role_rows = frappe.get_all(
			"Has Role",
			filters={"role": ["in", ["System Manager", "Purchase Manager", "Purchase User"]]},
			fields=["parent"],
			limit_page_length=5000,
		)
		user_names = sorted({row.parent for row in role_rows if row.parent})
		if not user_names:
			return
		recipients = frappe.get_all(
			"User",
			filters={"name": ["in", user_names], "enabled": 1, "user_type": "System User"},
			pluck="name",
			limit_page_length=5000,
		)
		if not recipients:
			return

		for event in pending_events:
			event_suffix = str(event.name or "")[-12:]
			subject = f"CIMA {self.name} · {event.event_type} · {event_suffix}"
			try:
				message = (
					f"<p>Embarque: <strong>{frappe.utils.escape_html(self.name)}</strong></p>"
					f"<p>Transporte: {frappe.utils.escape_html(self.status or '')}; "
					f"recepción en almacén: {frappe.utils.escape_html(self.receipt_status or 'Pendiente')}.</p>"
					f"<p>ETA estimada: {frappe.utils.escape_html(str(self.eta or 'Sin ETA'))}. "
					"La disponibilidad solo se confirma al registrar la recepción en almacén.</p>"
					f"<p>{frappe.utils.escape_html(event.details or event.event_type)}</p>"
				)
				for user in recipients:
					if frappe.db.exists("Notification Log", {"for_user": user, "subject": subject}):
						continue
					frappe.get_doc(
						{
							"doctype": "Notification Log",
							"subject": subject,
							"email_content": message,
							"for_user": user,
							"type": "Alert",
							"document_type": "Cima Shipment",
							"document_name": self.name,
							"from_user": self.owner,
						}
					).insert(ignore_permissions=True)
				frappe.db.set_value(
					"Cima Shipment Event", event.name, "notification_sent", 1, update_modified=False
				)
				event.notification_sent = 1
			except Exception:
				frappe.log_error(title=f"CIMA shipment notification failed: {self.name}")

	def _record_manual_history(self):
		from frappe.utils import now_datetime

		previous = self.get_doc_before_save()
		if not previous:
			if not self.events:
				self.append(
					"events",
					{
						"event_type": "Embarque creado",
						"event_time": now_datetime(),
						"source": "Manual",
						"details": f"Estado inicial: {self.status}.",
					},
				)
			return

		fields = (
			("status", "Estado"),
			("receipt_status", "Recepción en almacén"),
			("allocation_basis", "Base de reparto"),
			("carrier", "Transportista"),
			("tracking_number", "Tracking"),
			("tracking_unavailable_reason", "Motivo sin tracking"),
			("eta", "ETA"),
		)
		changes = [
			f"{label}: {getattr(previous, fieldname, '') or '—'} → {getattr(self, fieldname, '') or '—'}"
			for fieldname, label in fields
			if str(getattr(previous, fieldname, '') or '') != str(getattr(self, fieldname, '') or '')
		]
		previous_charges = [
			(charge.charge_type, charge.description, charge.amount, charge.currency, charge.exchange_rate, charge.expense_account)
			for charge in previous.charges
		]
		current_charges = [
			(charge.charge_type, charge.description, charge.amount, charge.currency, charge.exchange_rate, charge.expense_account)
			for charge in self.charges
		]
		if previous_charges != current_charges:
			changes.append(f"Cargos del embarque: {len(previous_charges)} → {len(current_charges)}.")
		if changes and len(self.events or []) <= len(previous.events or []):
			self.append(
				"events",
				{
					"event_type": "Seguimiento actualizado",
					"event_time": now_datetime(),
					"source": "Manual",
					"details": "; ".join(changes),
				},
			)