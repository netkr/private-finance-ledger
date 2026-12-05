#!/usr/bin/env python3
"""
Safe read-only finance queries and analysis.
Fixed operations only. No arbitrary SQL.
Natural language requests are mapped by the agent to these commands.

Conventions (printed with every result):
- Date range is inclusive on both ends: start <= transaction_date <= end.
- Net cashflow = income - expense; transfers are never part of income, expense or net.
"""

import sys
import re
import argparse
import datetime
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).parent))
from common import get_data_dir, get_db_path, db_connect, parse_date

TYPE_LABELS = {"income": "收入", "expense": "支出", "transfer": "转账"}
DISCLAIMER = "仅基于已导入的个人记账数据，供个人参考，不构成财务、税务或审计建议。"


def month_bounds(period: str):
    """'2026-06' -> ('2026-06-01', '2026-06-30')"""
    if not re.fullmatch(r"\d{4}-\d{2}", period or ""):
        raise ValueError(f"--period 格式应为 YYYY-MM，收到: {period}")
    y, m = map(int, period.split("-"))
    if not 1 <= m <= 12:
        raise ValueError(f"月份无效: {period}")
    first = datetime.date(y, m, 1)
    nxt = datetime.date(y + (m == 12), m % 12 + 1, 1)
    return first.isoformat(), (nxt - datetime.timedelta(days=1)).isoformat()


def resolve_range(conn, start=None, end=None, period=None):
    """Return (start, end, db_total). Missing bounds fall back to the DB's min/max date."""
    if period:
        start, end = month_bounds(period)
    for name, v in (("--start", start), ("--end", end)):
        if v and parse_date(v) != v:
            raise ValueError(f"{name} 格式应为 YYYY-MM-DD，收到: {v}")
    min_d, max_d, total = conn.execute(
        "SELECT MIN(transaction_date), MAX(transaction_date), COUNT(*) FROM transactions"
    ).fetchone()
    return start or min_d or "1900-01-01", end or max_d or "2100-12-31", total


def scope_note(start, end, used, db_total, extra=""):
    print(f"数据口径: {start} 至 {end}（含首尾），使用 {used} 条记录（数据库共 {db_total} 条）。"
          f"净额 = 收入 − 支出，转账不计入。{extra}")
    print(DISCLAIMER)


def monthly_summary(conn, period=None, start=None, end=None):
    """Monthly income / expense / transfer / net."""
    start, end, db_total = resolve_range(conn, start, end, period)
    rows = conn.execute(
        """SELECT strftime('%Y-%m', transaction_date) AS month, type,
                  SUM(amount) AS total_cents, COUNT(*) AS cnt
           FROM transactions
           WHERE transaction_date BETWEEN ? AND ?
           GROUP BY month, type ORDER BY month""",
        (start, end),
    ).fetchall()
    data = defaultdict(lambda: {"income": 0, "expense": 0, "transfer": 0, "cnt": 0})
    for row in rows:
        t = row["type"] if row["type"] in TYPE_LABELS else "expense"
        data[row["month"]][t] += row["total_cents"] or 0
        data[row["month"]]["cnt"] += row["cnt"] or 0

    print(f"\n=== 月度汇总（{start} 至 {end}）===")
    if not data:
        print("该范围内没有记录。")
    else:
        print("月份 | 收入 | 支出 | 净额 | 转账 | 笔数")
        for m in sorted(data):
            d = data[m]
            print(f"{m} | {d['income'] / 100:.2f} | {d['expense'] / 100:.2f} | "
                  f"{(d['income'] - d['expense']) / 100:.2f} | {d['transfer'] / 100:.2f} | {d['cnt']}")
    scope_note(start, end, sum(d["cnt"] for d in data.values()), db_total)
    return dict(data)


def category_breakdown(conn, start=None, end=None, top=10, ttype="expense"):
    """Top categories for one transaction type, with share of that type's total."""
    start, end, db_total = resolve_range(conn, start, end)
    total_c, total_n = conn.execute(
        "SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM transactions "
        "WHERE transaction_date BETWEEN ? AND ? AND type = ?",
        (start, end, ttype),
    ).fetchone()
    rows = [dict(r) for r in conn.execute(
        """SELECT COALESCE(NULLIF(category1, ''), '未分类') AS category1,
                  SUM(amount) AS total_cents, COUNT(*) AS cnt
           FROM transactions
           WHERE transaction_date BETWEEN ? AND ? AND type = ?
           GROUP BY 1 ORDER BY total_cents DESC LIMIT ?""",
        (start, end, ttype, top),
    )]
    label = TYPE_LABELS.get(ttype, ttype)
    print(f"\n=== {label}分类排行（前 {top} 项，{start} 至 {end}）===")
    if not rows:
        print("该范围内没有记录。")
    else:
        print(f"分类 | 金额（元） | 占{label}比 | 笔数")
        for r in rows:
            pct = r["total_cents"] / total_c * 100 if total_c else 0
            print(f"{r['category1']} | {r['total_cents'] / 100:.2f} | {pct:.1f}% | {r['cnt']}")
    scope_note(start, end, total_n, db_total, f"仅统计类型为“{label}”的记录。")
    return rows


def simple_summary(conn, start=None, end=None):
    start, end, db_total = resolve_range(conn, start, end)
    row = dict(conn.execute(
        """SELECT COALESCE(SUM(CASE WHEN type='income' THEN amount END), 0) AS income_c,
                  COALESCE(SUM(CASE WHEN type='expense' THEN amount END), 0) AS expense_c,
                  COALESCE(SUM(CASE WHEN type='transfer' THEN amount END), 0) AS transfer_c,
                  COUNT(*) AS cnt, MIN(transaction_date) AS min_d, MAX(transaction_date) AS max_d
           FROM transactions WHERE transaction_date BETWEEN ? AND ?""",
        (start, end),
    ).fetchone())
    print("\n=== 综合概览 ===")
    if not row["cnt"]:
        print(f"{start} 至 {end} 没有记录。")
    else:
        print(f"实际数据日期: {row['min_d']} 至 {row['max_d']}")
        print(f"收入: {row['income_c'] / 100:.2f} 元")
        print(f"支出: {row['expense_c'] / 100:.2f} 元")
        print(f"净现金流: {(row['income_c'] - row['expense_c']) / 100:.2f} 元")
        print(f"转账（单列，不计入净额）: {row['transfer_c'] / 100:.2f} 元")
    scope_note(start, end, row["cnt"], db_total)
    return row


def top_payees(conn, start=None, end=None, top=10, ttype="expense"):
    start, end, db_total = resolve_range(conn, start, end)
    used = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE transaction_date BETWEEN ? AND ? AND type = ?",
        (start, end, ttype),
    ).fetchone()[0]
    rows = [dict(r) for r in conn.execute(
        """SELECT COALESCE(NULLIF(payee, ''), '未知') AS payee, SUM(amount) AS total_cents, COUNT(*) AS cnt
           FROM transactions
           WHERE transaction_date BETWEEN ? AND ? AND type = ?
           GROUP BY 1 ORDER BY total_cents DESC LIMIT ?""",
        (start, end, ttype, top),
    )]
    label = TYPE_LABELS.get(ttype, ttype)
    print(f"\n=== 收付款方排行（{label}，前 {top} 名，{start} 至 {end}）===")
    if not rows:
        print("该范围内没有记录。")
    for r in rows:
        print(f"{r['payee']}: {r['total_cents'] / 100:.2f} 元（{r['cnt']} 笔）")
    scope_note(start, end, used, db_total, f"仅统计类型为“{label}”的记录；未填写收付款方的记为“未知”。")
    return rows


def main():
    parser = argparse.ArgumentParser(description="安全的财务查询工具（只读）")
    parser.add_argument("command", choices=["summary", "monthly", "categories", "payees"],
                        default="summary", nargs="?")
    parser.add_argument("--period", help="月份 YYYY-MM（monthly 使用）")
    parser.add_argument("--start", help="起始日期 YYYY-MM-DD（含）")
    parser.add_argument("--end", help="结束日期 YYYY-MM-DD（含）")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--type", default="expense", choices=["income", "expense", "transfer"],
                        help="categories / payees 的交易类型")
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    try:
        conn = db_connect(get_db_path(get_data_dir(args.data_dir)), readonly=True)
    except FileNotFoundError as e:
        sys.exit(str(e))
    try:
        if args.command == "monthly":
            monthly_summary(conn, args.period, args.start, args.end)
        elif args.command == "categories":
            category_breakdown(conn, args.start, args.end, args.top, args.type)
        elif args.command == "payees":
            top_payees(conn, args.start, args.end, args.top, args.type)
        else:
            simple_summary(conn, args.start, args.end)
    except ValueError as e:
        parser.error(str(e))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
