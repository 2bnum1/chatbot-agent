"""扩展模拟订单/物流数据以支撑 200+ 条离线评测（明确标注为模拟数据）。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "mock_database"


def main() -> None:
    orders = json.loads((DATA_DIR / "orders.json").read_text(encoding="utf-8"))
    logistics = json.loads((DATA_DIR / "logistics.json").read_text(encoding="utf-8"))
    existing_ids = {o["order_id"] for o in orders["orders"]}
    now = datetime.now(timezone.utc)

    # 30 个「近 7 天已签收」订单，供退款评测（每个订单只用一次）
    for i in range(1, 31):
        uid = "u_alice" if i % 2 else "u_demo"
        oid = f"ORD-E{i:04d}"
        if oid in existing_ids:
            continue
        delivered = now - timedelta(days=1 + (i % 5))
        created = delivered - timedelta(days=2)
        orders["orders"].append({
            "order_id": oid,
            "user_id": uid,
            "item_name": f"模拟评测商品-{i}",
            "amount": float(50 + i * 13),
            "status": "已签收",
            "created_at": created.isoformat(),
            "delivered_at": delivered.isoformat(),
            "shipping_status": "已发货",
            "address": "模拟市 A 区 1 号",
        })
        logistics["logistics"].append({
            "order_id": oid,
            "tracking_no": f"MOCK-EV-{i:04d}",
            "carrier": "模拟顺丰快递",
            "status": "已签收",
            "latest_event": f"{delivered.strftime('%Y-%m-%d %H:%M')} 本人签收",
            "timeline": [f"{created.strftime('%Y-%m-%d %H:%M')} 模拟仓库已揽收", f"{delivered.strftime('%Y-%m-%d %H:%M')} 本人签收"],
        })

    # 20 个「待揽收」订单，供修改地址评测（每个订单只用一次）
    for i in range(1, 21):
        uid = ["u_alice", "u_demo", "u_bob"][i % 3]
        oid = f"ORD-A{i:04d}"
        if oid in existing_ids:
            continue
        orders["orders"].append({
            "order_id": oid,
            "user_id": uid,
            "item_name": f"模拟待发货商品-{i}",
            "amount": float(80 + i * 7),
            "status": "待发货",
            "created_at": (now - timedelta(hours=i)).isoformat(),
            "delivered_at": None,
            "shipping_status": "待揽收",
            "address": "模拟市 B 区 2 号",
        })
        logistics["logistics"].append({
            "order_id": oid,
            "tracking_no": "",
            "carrier": "模拟快递",
            "status": "待揽收",
            "latest_event": "包裹尚未揽收，可申请修改收货地址",
            "timeline": [],
        })

    (DATA_DIR / "orders.json").write_text(json.dumps(orders, ensure_ascii=False, indent=2), encoding="utf-8")
    (DATA_DIR / "logistics.json").write_text(json.dumps(logistics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"模拟订单数: {len(orders['orders'])}, 物流记录数: {len(logistics['logistics'])}")


if __name__ == "__main__":
    main()
