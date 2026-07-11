#!/usr/bin/env python3
"""Add one ledger transaction from a short natural-language description."""

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import (
    compute_content_hash,
    compute_transaction_key,
    db_connect,
    expand_path,
    get_data_dir,
    get_db_path,
    parse_date,
    set_file_permissions,
    to_cents,
)


CATEGORY_RULES = [
    ("转账", ("转账", "转给", "转入", "转出", "还款", "还信用卡")),
    ("工资收入", ("工资", "薪资", "薪水", "奖金")),
    ("报销退款", ("报销", "退款", "返现")),
    ("餐饮", ("咖啡", "餐", "外卖", "奶茶", "饮品", "早餐", "午餐", "晚餐", "饭", "星巴克", "瑞幸", "肯德基", "麦当劳")),
    ("交通", ("地铁", "公交", "打车", "滴滴", "加油", "停车", "火车", "机票", "出行")),
    ("居住", ("房租", "水费", "电费", "燃气", "物业", "宽带", "话费")),
    ("医疗", ("医院", "药店", "买药", "医疗", "体检")),
    ("娱乐", ("电影", "游戏", "旅游", "娱乐", "演出", "会员")),
    ("学习", ("书", "课程", "培训", "学费")),
    ("保险", ("保险",)),
    ("宠物", ("宠物", "猫粮", "狗粮")),
    ("服饰", ("衣服", "鞋", "服饰")),
    ("购物", ("超市", "买菜", "水果", "日用", "淘宝", "京东", "拼多多")),
]

MERCHANTS = ("星巴克", "瑞幸", "肯德基", "麦当劳", "滴滴", "淘宝", "京东", "拼多多")
INCOME_KEYWORDS = ("收入", "收到", "工资", "薪资", "薪水", "奖金", "报销", "退款", "返现", "赚了", "赚到")
TRANSFER_KEYWORDS = ("转账", "转给", "转入", "转出", "还款", "还信用卡")


def extract_date(text: str, default_date: str = None) -> str:
    """Return an explicit date, relative date, or today's date."""
    if default_date:
        value = parse_date(default_date)
        try:
            return datetime.date.fromisoformat(value).isoformat()
        except ValueError as exc:
            raise ValueError("日期格式应为 YYYY-MM-DD") from exc

    today = datetime.date.today()
    match = re.search(r"(\d{4}[/-]\d{1,2}[/-]\d{1,2}|\d{4}年\d{1,2}月\d{1,2}日)", text)
    if match:
        value = parse_date(match.group(1))
        try:
            return datetime.date.fromisoformat(value).isoformat()
        except ValueError as exc:
            raise ValueError("无法识别日期") from exc
    if "前天" in text:
        return (today - datetime.timedelta(days=2)).isoformat()
    if "昨天" in text or "昨日" in text:
        return (today - datetime.timedelta(days=1)).isoformat()
    return today.isoformat()


def extract_amount(text: str) -> int:
    """Extract one positive CNY amount from natural language."""
    unit_pattern = re.compile(r"(?<![\d.])[¥￥]?\s*(\d+(?:\.\d{1,2})?)\s*(?:元|块钱|块|人民币|RMB|CNY)", re.IGNORECASE)
    action_pattern = re.compile(r"(?:花了|花|消费|支出|买了|买|付了|付款|支付|用了|充值|缴费|转账|收到|收入|赚了|赚到)\s*(?:金额)?\s*[¥￥]?\s*(\d+(?:\.\d{1,2})?)")
    match = unit_pattern.search(text) or action_pattern.search(text)
    if not match:
        raise ValueError("未识别到金额。请包含金额，例如“今天花了35元买咖啡”。")
    cents = to_cents(match.group(1), "CNY")
    if cents <= 0:
        raise ValueError("金额必须大于 0。")
    return cents


def infer_type(text: str, override: str = None) -> str:
    if override:
        return override
    lowered = text.lower()
    if any(keyword in lowered for keyword in TRANSFER_KEYWORDS):
        return "transfer"
    if any(keyword in lowered for keyword in INCOME_KEYWORDS):
        return "income"
    return "expense"


def infer_category(text: str, transaction_type: str, override: str = None) -> str:
    if override:
        return override
    if transaction_type == "transfer":
        return "转账"
    for category, keywords in CATEGORY_RULES:
        if any(keyword in text for keyword in keywords):
            return category
    return "未分类"


def infer_payee(text: str) -> str:
    for merchant in MERCHANTS:
        if merchant in text:
            return merchant
    return ""


def parse_transaction(text: str, args) -> dict:
    transaction_type = infer_type(text, args.type)
    return {
        "transaction_date": extract_date(text, args.date),
        "transaction_time": args.time or datetime.datetime.now().strftime("%H:%M:%S"),
        "account_name": args.account,
        "account_type": "personal",
        "type": transaction_type,
        "category1": infer_category(text, transaction_type, args.category),
        "category2": "",
        "payee": infer_payee(text),
        "description": text.strip(),
        "amount": extract_amount(text),
        "currency": "CNY",
        "original_serial": "",
    }


def save_transaction(data_dir: str, row: dict) -> dict:
    db_path = get_db_path(data_dir)
    if not os.path.exists(db_path):
        from init_db import init_db
        init_db(data_dir, verbose=False)

    conn = db_connect(db_path)
    try:
        key = compute_transaction_key(row)
        content_hash = compute_content_hash(row)
        conn.execute("BEGIN IMMEDIATE")
        batch = conn.execute(
            """
            INSERT INTO import_batches
                (file_name, file_path, rows_total, notes, date_start, date_end, income_cents, expense_cents)
            VALUES (?, ?, 1, ?, ?, ?, ?, ?)
            """,
            (
                "natural_language",
                None,
                "single transaction entered from natural language",
                row["transaction_date"],
                row["transaction_date"],
                row["amount"] if row["type"] == "income" else 0,
                row["amount"] if row["type"] == "expense" else 0,
            ),
        )
        batch_id = batch.lastrowid
        existing = conn.execute(
            "SELECT id, content_hash FROM transactions WHERE transaction_key = ?", (key,)
        ).fetchone()

        if existing and existing["content_hash"] == content_hash:
            conn.execute(
                "UPDATE import_batches SET rows_skipped = 1 WHERE id = ?", (batch_id,)
            )
            conn.commit()
            return {"status": "skipped", "batch_id": batch_id, "transaction_id": existing["id"]}
        if existing:
            conn.execute(
                """
                UPDATE transactions SET
                    content_hash = ?, transaction_date = ?, transaction_time = ?, account_name = ?,
                    account_type = ?, type = ?, category1 = ?, category2 = ?, payee = ?,
                    description = ?, amount = ?, currency = ?, updated_at = datetime('now'),
                    source_batch_id = ?, source_sheet = ?, source_row = ?
                WHERE transaction_key = ?
                """,
                (
                    content_hash, row["transaction_date"], row["transaction_time"], row["account_name"],
                    row["account_type"], row["type"], row["category1"], row["category2"], row["payee"],
                    row["description"], row["amount"], row["currency"], batch_id,
                    "natural_language", 1, key,
                ),
            )
            conn.execute("UPDATE import_batches SET rows_updated = 1 WHERE id = ?", (batch_id,))
            status = "updated"
            transaction_id = existing["id"]
        else:
            cursor = conn.execute(
                """
                INSERT INTO transactions
                    (transaction_key, content_hash, transaction_date, transaction_time, account_name,
                     account_type, type, category1, category2, payee, description, amount, currency,
                     original_serial, source_batch_id, source_sheet, source_row)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key, content_hash, row["transaction_date"], row["transaction_time"], row["account_name"],
                    row["account_type"], row["type"], row["category1"], row["category2"], row["payee"],
                    row["description"], row["amount"], row["currency"], row["original_serial"],
                    batch_id, "natural_language", 1,
                ),
            )
            conn.execute("UPDATE import_batches SET rows_inserted = 1 WHERE id = ?", (batch_id,))
            status = "inserted"
            transaction_id = cursor.lastrowid

        conn.commit()
        set_file_permissions(db_path, 0o600)
        return {"status": status, "batch_id": batch_id, "transaction_id": transaction_id}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="从自然语言添加一笔私人财务记录")
    parser.add_argument("text", help='例如："今天花了35元买咖啡"')
    parser.add_argument("--date", help="覆盖识别日期，格式 YYYY-MM-DD")
    parser.add_argument("--time", help="覆盖记录时间，格式 HH:MM[:SS]")
    parser.add_argument("--type", choices=("income", "expense", "transfer"), help="覆盖收支类型")
    parser.add_argument("--category", help="覆盖关键词分类")
    parser.add_argument("--account", default="手工记账", help="账户名称")
    parser.add_argument("--data-dir", help="数据目录")
    parser.add_argument("--dry-run", action="store_true", help="只显示识别结果，不写入数据库")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出识别和写入结果")
    args = parser.parse_args()

    try:
        row = parse_transaction(args.text, args)
    except ValueError as exc:
        parser.error(str(exc))

    result = {"recognized": row}
    if not args.dry_run:
        data_dir = get_data_dir() if not args.data_dir else expand_path(args.data_dir)
        result["result"] = save_transaction(data_dir, row)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    print("=== 自然语言记账 ===")
    print(f"日期：{row['transaction_date']} {row['transaction_time']}")
    print(f"类型：{row['type']}  分类：{row['category1']}")
    print(f"金额：{row['amount'] / 100:.2f} {row['currency']}")
    print(f"内容：{row['description']}")
    if args.dry_run:
        print("未写入数据库（dry-run）。")
    else:
        print(f"写入结果：{result['result']['status']}，记录 ID：{result['result']['transaction_id']}")


if __name__ == "__main__":
    main()
