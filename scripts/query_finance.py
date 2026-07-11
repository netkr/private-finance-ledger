#!/usr/bin/env python3
"""
Safe read-only finance queries and analysis.
Fixed operations only. No arbitrary SQL.
Natural language requests are mapped by the agent to these commands.
"""

import sys
import os
import argparse
import datetime
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).parent))
from common import get_data_dir, get_db_path, db_connect, expand_path

def get_date_range(conn, start=None, end=None):
    """Return effective start/end or min/max in DB."""
    cur = conn.execute("SELECT MIN(transaction_date), MAX(transaction_date), COUNT(*) FROM transactions")
    min_d, max_d, total = cur.fetchone()
    start = start or min_d
    end = end or max_d
    return start, end, total

def monthly_summary(conn, period: str = None, start: str = None, end: str = None):
    """Monthly income/expense/net."""
    start, end, total_recs = get_date_range(conn, start, end)
    if period:
        # e.g. 2026-06
        start = f"{period}-01"
        # crude end of month
        y, m = map(int, period.split("-"))
        if m == 12:
            end = f"{y+1}-01-01"
        else:
            end = f"{y}-{m+1:02d}-01"
    sql = """
        SELECT strftime('%Y-%m', transaction_date) as month,
               type,
               SUM(amount) as total_cents,
               COUNT(*) as cnt
        FROM transactions
        WHERE transaction_date >= ? AND transaction_date < ?
          AND transaction_date IS NOT NULL
        GROUP BY month, type
        ORDER BY month
    """
    cur = conn.execute(sql, (start or "1900-01-01", end or "2100-01-01"))
    data = defaultdict(lambda: {"income": 0, "expense": 0, "transfer": 0, "cnt": 0})
    for row in cur:
        m = row["month"]
        t = row["type"] or "expense"
        data[m][t] += row["total_cents"] or 0
        data[m]["cnt"] += row["cnt"] or 0

    print(f"\\n=== 月度汇总 (数据: {start} 至 {end}，数据库共 {total_recs} 条记录) ===")
    print("月份 | 收入 | 支出 | 净额 | 交易笔数")
    for m in sorted(data.keys()):
        d = data[m]
        inc = d["income"] / 100.0
        exp = d["expense"] / 100.0
        net = (d["income"] - d["expense"]) / 100.0
        print(f"{m} | {inc:.2f} | {exp:.2f} | {net:.2f} | {d['cnt']}")
    print("注: 净额 = 收入 - 支出 (转账通常已排除或单独分类)。仅供个人参考。")
    return data

def category_breakdown(conn, start=None, end=None, top=10):
    start, end, total_recs = get_date_range(conn, start, end)
    sql = """
        SELECT category1, type, SUM(amount) as total_cents, COUNT(*) as cnt
        FROM transactions
        WHERE transaction_date >= ? AND transaction_date <= ?
        GROUP BY category1, type
        ORDER BY total_cents DESC
        LIMIT ?
    """
    cur = conn.execute(sql, (start or "1900-01-01", end or "2100-01-01", top))
    print(f"\\n=== 分类支出明细 (前 {top} 项，{start} 至 {end}) ===")
    print("分类 | 类型 | 金额 (元) | 笔数")
    for row in cur:
        print(f"{row['category1']} | {row['type']} | {row['total_cents']/100:.2f} | {row['cnt']}")
    print("免责声明: 如上数据范围。转账已从典型支出视图中排除。仅供个人记账参考。")
    return list(cur)

def simple_summary(conn, start=None, end=None):
    start, end, total_recs = get_date_range(conn, start, end)
    sql = """
        SELECT 
            SUM(CASE WHEN type='income' THEN amount ELSE 0 END) as income_c,
            SUM(CASE WHEN type='expense' THEN amount ELSE 0 END) as expense_c,
            SUM(CASE WHEN type='transfer' THEN amount ELSE 0 END) as transfer_c,
            COUNT(*) as cnt,
            MIN(transaction_date) as min_d,
            MAX(transaction_date) as max_d
        FROM transactions
        WHERE transaction_date >= ? AND transaction_date <= ?
    """
    cur = conn.execute(sql, (start or "1900-01-01", end or "2100-01-01"))
    row = cur.fetchone()
    print(f"\\n=== 综合概览 ===")
    print(f"期间: {row['min_d']} 至 {row['max_d']} (请求范围 {start}-{end})")
    print(f"使用记录数: {row['cnt']} (数据库共 {total_recs} 条)")
    print(f"收入: {row['income_c']/100:.2f} 元")
    print(f"支出: {row['expense_c']/100:.2f} 元")
    print(f"转账: {row['transfer_c']/100:.2f} 元")
    print(f"净现金流 (收入-支出): {(row['income_c'] - row['expense_c'])/100:.2f} 元")
    print("筛选条件: 范围内全部记录。转账已单独标注。仅供个人参考。")
    return dict(row)

def top_payees(conn, start=None, end=None, top=10, ttype="expense"):
    start, end, _ = get_date_range(conn, start, end)
    sql = """
        SELECT payee, SUM(amount) as total_cents, COUNT(*) as cnt
        FROM transactions
        WHERE transaction_date >= ? AND transaction_date <= ? AND type = ?
        GROUP BY payee
        ORDER BY total_cents DESC
        LIMIT ?
    """
    cur = conn.execute(sql, (start or "1900-01-01", end or "2100-01-01", ttype, top))
    print(f"\\n=== 收付款方排行 ({ttype}，前 {top} 名) ===")
    for row in cur:
        print(f"{row['payee'] or '未知'}: {row['total_cents']/100:.2f} 元 ({row['cnt']} 笔)")
    print("注: 个人记账数据，仅供参考。不构成专业建议。")

def main():
    parser = argparse.ArgumentParser(description="安全的财务查询工具 (只读)")
    parser.add_argument("command", choices=["summary", "monthly", "categories", "payees"], default="summary", nargs="?")
    parser.add_argument("--period", help="例如 2026-06 用于月度汇总")
    parser.add_argument("--start", help="YYYY-MM-DD")
    parser.add_argument("--end", help="YYYY-MM-DD")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--type", default="expense", help="交易类型: income/expense/transfer")
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    dbp = get_db_path(expand_path(args.data_dir) if args.data_dir else None)
    conn = db_connect(dbp, readonly=True)

    try:
        if args.command == "summary":
            simple_summary(conn, args.start, args.end)
        elif args.command == "monthly":
            monthly_summary(conn, args.period, args.start, args.end)
        elif args.command == "categories":
            category_breakdown(conn, args.start, args.end, args.top)
        elif args.command == "payees":
            top_payees(conn, args.start, args.end, args.top, args.type)
        else:
            simple_summary(conn, args.start, args.end)
    finally:
        conn.close()

if __name__ == "__main__":
    main()
