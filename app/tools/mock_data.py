"""模拟业务数据库：静态订单/物流数据 + 运行时写操作状态（模拟数据，非真实企业系统）。"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.errors import NotFoundError, ValidationError
from app.core.ids import new_id

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "mock_database"
STATE_PATH = Path(os.environ.get("MOCK_STATE_PATH", str(DATA_DIR / "mock_state.json")))
LOCK = threading.RLock()


class MockBusinessDB:
    def __init__(self, data_dir: Path = DATA_DIR, state_path: Path = STATE_PATH):
        self.data_dir = data_dir
        self.state_path = state_path
        self.orders = {o["order_id"]: o for o in json.loads((data_dir / "orders.json").read_text(encoding="utf-8"))["orders"]}
        self.logistics = {l["order_id"]: l for l in json.loads((data_dir / "logistics.json").read_text(encoding="utf-8"))["logistics"]}
        self._state = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        if self.state_path.is_file():
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        return {"_note": "模拟业务写操作状态，非真实企业系统", "refunds": [], "tickets": [], "address_updates": []}

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8")

    def get_order(self, order_id: str, user_id: str) -> dict[str, Any]:
        """资源归属检查：只返回属于当前用户的订单。"""
        order = self.orders.get(order_id)
        if order is None or order["user_id"] != user_id:
            raise NotFoundError(f"订单 {order_id} 不存在或不属于当前用户")
        return dict(order)

    def get_logistics(self, order_id: str, user_id: str) -> dict[str, Any]:
        self.get_order(order_id, user_id)
        log = self.logistics.get(order_id)
        if log is None:
            raise NotFoundError(f"订单 {order_id} 无物流信息")
        return dict(log)

    def create_refund(self, order_id: str, user_id: str, amount: float, reason: str) -> dict[str, Any]:
        with LOCK:
            order = self.get_order(order_id, user_id)
            if order["status"] != "已签收":
                raise ValidationError(f"订单 {order_id} 状态为 {order['status']}，当前不可申请退款")
            if amount <= 0 or amount > order["amount"]:
                raise ValidationError("退款金额必须大于 0 且不超过订单实付金额")
            delivered = datetime.fromisoformat(order["delivered_at"].replace("Z", "+00:00"))
            days_since = (datetime.now(timezone.utc) - delivered).days
            if days_since > 15:
                raise ValidationError(f"订单签收已 {days_since} 天，超过模拟退款政策时限")
            existing = next((r for r in self._state["refunds"] if r["order_id"] == order_id and r["user_id"] == user_id and r["status"] != "已驳回"), None)
            if existing:
                raise ValidationError(f"订单 {order_id} 已存在有效退款申请 {existing['refund_id']}")
            refund = {
                "mock_data": True,
                "refund_id": new_id("RF"),
                "order_id": order_id,
                "user_id": user_id,
                "amount": amount,
                "reason": reason,
                "status": "待审核",
                "requires_supervisor_approval": amount > 2000,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._state["refunds"].append(refund)
            self._save_state()
            return dict(refund)

    def create_ticket(self, user_id: str, issue: str, priority: str = "normal", order_id: str | None = None) -> dict[str, Any]:
        with LOCK:
            if order_id:
                self.get_order(order_id, user_id)
            ticket = {
                "mock_data": True,
                "ticket_id": new_id("TK"),
                "user_id": user_id,
                "order_id": order_id,
                "issue": issue,
                "priority": priority,
                "status": "待受理",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._state["tickets"].append(ticket)
            self._save_state()
            return dict(ticket)

    def update_address(self, order_id: str, user_id: str, new_address: str) -> dict[str, Any]:
        with LOCK:
            order = self.get_order(order_id, user_id)
            if order["shipping_status"] != "待揽收":
                raise ValidationError(f"订单 {order_id} 已发货/揽收，不能修改收货地址")
            if not new_address or len(new_address) < 4:
                raise ValidationError("新地址长度不能少于 4 个字符")
            record = {
                "mock_data": True,
                "order_id": order_id,
                "user_id": user_id,
                "old_address": order["address"],
                "new_address": new_address,
                "status": "已更新",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            order["address"] = new_address
            self._state["address_updates"].append(record)
            self._save_state()
            return dict(record)


_MOCK_DB: MockBusinessDB | None = None


def get_mock_db() -> MockBusinessDB:
    global _MOCK_DB
    if _MOCK_DB is None:
        _MOCK_DB = MockBusinessDB()
    return _MOCK_DB
