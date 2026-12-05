#!/usr/bin/env python3
"""
Inspect uploaded ledger file (CSV / XLSX).
Detect sheets, header, suggest mapping, show a short normalized preview (local only).
"""

import sys
import os
import csv
import json
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import expand_path, normalize_row, detect_header_row, get_data_dir, set_file_permissions

# Order matters: more specific fields first, so e.g. "交易类型" becomes `type`, not `category1`.
ALIASES = [
    ("original_serial", ["流水号", "交易单号", "交易号", "订单号", "商户单号", "serial", "order_id", "transaction_id"]),
    ("type", ["收/支", "收支", "交易类型", "方向", "type", "direction"]),
    ("category2", ["二级分类", "subcategory"]),
    ("category1", ["一级分类", "分类", "category"]),
    ("transaction_date", ["交易时间", "交易日期", "日期", "date", "datetime"]),
    ("transaction_time", ["时间", "time", "时分"]),
    ("amount", ["金额(元)", "金额（元）", "交易金额", "金额", "amount"]),
    ("currency", ["币种", "币别", "currency"]),
    ("payee", ["交易对方", "收付款方", "商户", "商家", "对方", "payee", "merchant"]),
    ("account_name", ["支付方式", "收/付款方式", "账户", "卡号", "account"]),
    ("description", ["商品说明", "商品", "备注", "说明", "描述", "desc", "description"]),
]


def suggest_mapping(headers):
    """Map source headers to internal fields: exact matches first, then substring matches."""
    mapping = {}
    cleaned = [(str(h).strip(), str(h).strip().lower()) for h in headers if h not in (None, "")]
    for exact in (True, False):
        for internal, candidates in ALIASES:
            if internal in mapping.values():
                continue
            for cand in candidates:
                c = cand.lower()
                hit = next((orig for orig, hl in cleaned if orig not in mapping and
                            (hl == c if exact else c in hl)), None)
                if hit:
                    mapping[hit] = internal
                    break
    return mapping


def save_mapping(name, mapping, data_dir=None):
    if not name.replace("-", "").replace("_", "").isalnum():
        sys.exit("--save-mapping 名称只能包含字母、数字、- 和 _")
    path = os.path.join(get_data_dir(data_dir), "mappings", f"{name}.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)
    set_file_permissions(path, 0o600)
    print(f"\n映射已保存: {path}\n导入时使用: --mapping {name}")


def read_csv_preview(path, max_lines=60):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return [row for _, row in zip(range(max_lines), csv.reader(f))]


def read_xlsx_preview(path, max_lines=60):
    try:
        from openpyxl import load_workbook
    except ImportError:
        sys.exit("读取 XLSX 需要 openpyxl：python3 -m pip install openpyxl")
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        sheets = wb.sheetnames
        all_data = {}
        for sheet in sheets[:3]:
            all_data[sheet] = [list(r) for _, r in zip(range(max_lines), wb[sheet].iter_rows(values_only=True))]
    finally:
        wb.close()
    return sheets, all_data


def report_table(label, rows, max_preview):
    header_idx = detect_header_row(rows)
    headers = [str(h).strip() if h is not None else "" for h in rows[header_idx]] if rows else []
    data_rows = [r for r in rows[header_idx + 1:] if any(v not in (None, "") for v in r)][:max_preview]
    print(f"\n=== {label} ===")
    print(f"表头所在行: 第 {header_idx + 1} 行")
    print("表头:", headers)
    mapping = suggest_mapping(headers)
    print("建议列映射（源列 -> 内部字段）:")
    print(json.dumps(mapping, ensure_ascii=False, indent=2))
    missing = [f for f in ("transaction_date", "amount") if f not in mapping.values()]
    if "type" not in mapping.values():
        missing.append("type（缺失时按金额符号/默认支出处理）")
    if missing:
        print("未识别的关键字段:", ", ".join(missing))
    print(f"标准化预览（前 {len(data_rows)} 行，仅本地显示）:")
    for r in data_rows:
        norm = normalize_row(dict(zip(headers, r)), mapping)
        amt = norm.get("amount")
        amt_s = f"{amt / 100:.2f}" if amt is not None else "无法解析"
        print(f"  {norm.get('transaction_date') or '日期无法识别'} {norm.get('type')} {amt_s} "
              f"{norm.get('category1')} {norm.get('payee')} {norm.get('description')[:20]}")
    return mapping


def main():
    parser = argparse.ArgumentParser(description="检查账单文件结构并建议列映射")
    parser.add_argument("--file", "-f", required=True, help="CSV 或 XLSX 路径")
    parser.add_argument("--max-preview", type=int, default=5)
    parser.add_argument("--save-mapping", metavar="NAME",
                        help="把（第一个工作表的）建议映射保存到 数据目录/mappings/NAME.json")
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    path = expand_path(args.file)
    if not os.path.isfile(path):
        sys.exit(f"文件不存在: {path}")
    ext = os.path.splitext(path)[1].lower()
    print(f"文件: {path}")

    if ext in (".csv", ".txt"):
        mapping = report_table("CSV", read_csv_preview(path), args.max_preview)
    elif ext == ".xlsx":
        sheets, all_data = read_xlsx_preview(path)
        print(f"工作表: {sheets}")
        mappings = [report_table(f"工作表 {name}", data, args.max_preview) for name, data in all_data.items()]
        mapping = mappings[0] if mappings else {}
    elif ext == ".xls":
        sys.exit("不支持旧版 .xls。请另存为 .xlsx 或 .csv 后再检查/导入。")
    else:
        sys.exit("不支持的扩展名。支持: .csv .xlsx")

    if args.save_mapping:
        save_mapping(args.save_mapping, mapping, args.data_dir)

    print("\n下一步:")
    print("1. 核对映射；固定格式可用 --save-mapping NAME 保存，导入时 --mapping NAME 复用。")
    print("2. 预演: python3 scripts/import_transactions.py --file ... [--mapping ...] --dry-run")
    print("3. 确认无误后去掉 --dry-run 正式导入。")


if __name__ == "__main__":
    main()
