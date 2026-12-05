#!/usr/bin/env python3
"""
Common utilities for private-finance-ledger Skill.
All paths expand ~ , enforce permissions, use parametrized queries.
"""

import os
import re
import sys
import json
import hashlib
import sqlite3
import datetime
from decimal import Decimal, InvalidOperation
from typing import Dict, Any, Optional, List

DEFAULT_DATA_DIR = "~/.private-finance-ledger/finance"
LEGACY_DATA_DIR = "~/.hermes-private/finance"
DATA_SUBDIRS = ("imports", "backups", "rejected", "reports", "mappings")
VALID_TYPES = ("income", "expense", "transfer")


def warn(msg: str) -> None:
    """Print a warning to stderr so failures stay observable without polluting stdout."""
    print(f"[警告] {msg}", file=sys.stderr)


def expand_path(p: str) -> str:
    """Expand ~ and return absolute path."""
    if not p:
        p = DEFAULT_DATA_DIR
    return os.path.abspath(os.path.expanduser(p))


def get_default_data_dir() -> str:
    """Return the generic default, preserving data from older installations."""
    if os.environ.get("PRIVATE_FINANCE_DATA_DIR"):
        return os.environ["PRIVATE_FINANCE_DATA_DIR"]
    if os.path.exists(expand_path(LEGACY_DATA_DIR)) and not os.path.exists(expand_path(DEFAULT_DATA_DIR)):
        return LEGACY_DATA_DIR
    return DEFAULT_DATA_DIR


def get_data_dir(data_dir: Optional[str] = None) -> str:
    """
    Resolve the data directory (arg > env > legacy > default), create it with 0700 perms.
    Also sets umask 077 for this process so every file the scripts create afterwards
    (charts, PDFs, rejected rows, SQLite WAL/SHM) is owner-only.
    """
    os.umask(0o077)
    d = expand_path(data_dir or get_default_data_dir())
    os.makedirs(d, mode=0o700, exist_ok=True)
    set_dir_permissions(d, 0o700)
    for sub in DATA_SUBDIRS:
        subp = os.path.join(d, sub)
        os.makedirs(subp, mode=0o700, exist_ok=True)
        set_dir_permissions(subp, 0o700)
    return d


def get_db_path(data_dir: Optional[str] = None) -> str:
    if not data_dir:
        data_dir = get_data_dir()
    return os.path.join(data_dir, "ledger.db")


def db_connect(db_path: Optional[str] = None, readonly: bool = False, timeout: int = 30) -> sqlite3.Connection:
    """Connect with foreign keys and busy timeout. Read-only mode never writes or changes journal mode."""
    if not db_path:
        db_path = get_db_path()
    if readonly:
        if not os.path.exists(db_path):
            raise FileNotFoundError(f"数据库不存在: {db_path}。请先运行 init_db.py 或导入数据。")
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", timeout=timeout, uri=True)
    else:
        conn = sqlite3.connect(db_path, timeout=timeout)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    if not readonly:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def compute_file_hash(filepath: str) -> str:
    """SHA-256 of entire file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_content_hash(row: Dict[str, Any]) -> str:
    """SHA-256 of normalized stable fields for change detection."""
    exclude = {"id", "created_at", "updated_at", "source_batch_id", "source_row"}
    norm: Dict[str, str] = {}
    for k, v in sorted(row.items()):
        if k in exclude:
            continue
        if v is None:
            norm[k] = ""
        else:
            norm[k] = str(v).strip().lower()
    s = json.dumps(norm, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def compute_transaction_key(row: Dict[str, Any]) -> str:
    """
    Stable unique key.
    Priority: original_serial + account.
    Fallback: composite hash of key stable fields (never just date+amount+payee alone for uniqueness).
    """
    account = (row.get("account_name") or row.get("account") or "").strip()
    serial = (row.get("original_serial") or row.get("serial") or row.get("order_id") or row.get("流水号") or "").strip()
    currency = (row.get("currency") or "CNY").strip().upper()
    if serial:
        return f"{account}|{serial}|{currency}"
    date = (row.get("transaction_date") or "").strip()
    time = (row.get("transaction_time") or "").strip()
    amount = str(row.get("amount") or 0)
    payee = (row.get("payee") or "").strip().lower()
    ref = (row.get("description") or "").strip().lower()[:20]
    raw = f"{account}|{date}|{time}|{amount}|{currency}|{payee}|{ref}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def has_serial(row: Dict[str, Any]) -> bool:
    return bool(str(row.get("original_serial") or "").strip())


_AMOUNT_STRIP = re.compile(r"[,\s¥￥$元]|RMB|CNY", re.IGNORECASE)


def to_cents(amount: Any, currency: str = "CNY") -> int:
    """
    Convert an amount to signed integer minor units (×100), using Decimal (no float rounding).
    Raises ValueError for empty or unparseable input — callers decide how to report it.
    `currency` is kept for API compatibility; all currencies are stored as amount×100.
    """
    if amount is None or isinstance(amount, bool):
        raise ValueError("金额为空")
    if isinstance(amount, (int, float, Decimal)):
        s = str(amount)
    else:
        s = _AMOUNT_STRIP.sub("", str(amount).strip())
        if s.startswith("(") and s.endswith(")"):  # accounting negative: (12.00)
            s = "-" + s[1:-1]
    if not s:
        raise ValueError("金额为空")
    try:
        val = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"无法解析金额: {amount!r}")
    if not val.is_finite():
        raise ValueError(f"无法解析金额: {amount!r}")
    return int((val * 100).quantize(Decimal("1"), rounding="ROUND_HALF_UP"))


_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%Y年%m月%d日", "%m/%d/%Y", "%d/%m/%Y")


def parse_date(d: Any) -> Optional[str]:
    """Normalize to YYYY-MM-DD. Returns None when the value is not a recognizable date."""
    if d is None or d == "":
        return None
    if isinstance(d, datetime.datetime):
        return d.date().isoformat()
    if isinstance(d, datetime.date):
        return d.isoformat()
    s = str(d).strip()
    if not s:
        return None
    # Drop a trailing time part: "2026-06-01 12:30", "2026-06-01T12:30:00"
    s = re.split(r"[ T]", s, maxsplit=1)[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _normalize_type(raw_type: Any) -> Optional[str]:
    """Map a source type/direction value to income/expense/transfer; None if unknown or empty."""
    t = str(raw_type or "").strip()
    tl = t.lower()
    if not t:
        return None
    if tl in VALID_TYPES:
        return tl
    if "不计收支" in t or "转" in t or "transfer" in tl:
        return "transfer"
    if "收入" in t or t == "收" or "income" in tl or tl == "in":
        return "income"
    if "支出" in t or t == "支" or "expense" in tl or tl == "out":
        return "expense"
    return None


def normalize_row(raw: Dict[str, Any], mapping: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """
    Apply mapping and standardize fields. Never raises for bad data:
    an unparseable date → transaction_date None, unparseable amount → amount None.
    Use validate_row() to decide whether the row can be imported.
    """
    if mapping is None:
        mapping = {}
    row: Dict[str, Any] = {}
    for src, dst in mapping.items():
        if src in raw:
            row[dst] = raw[src]
    for k in ["transaction_date", "transaction_time", "account_name", "payee", "amount", "currency",
              "category1", "category2", "description", "original_serial", "type"]:
        if k not in row and k in raw:
            row[k] = raw[k]

    # Date / time — a combined "YYYY-MM-DD HH:MM" value is split into date + time
    raw_dt = row.get("transaction_date") or row.get("date") or raw.get("日期") or raw.get("交易日期") or raw.get("交易时间") or ""
    if isinstance(raw_dt, datetime.datetime):
        row["transaction_date"] = raw_dt.date().isoformat()
        row["transaction_time"] = str(row.get("transaction_time") or raw_dt.strftime("%H:%M:%S"))[:8]
    elif raw_dt and " " in str(raw_dt).strip():
        parts = str(raw_dt).strip().split(" ", 1)
        row["transaction_date"] = parse_date(parts[0])
        row["transaction_time"] = parts[1].strip()[:8]
    else:
        row["transaction_date"] = parse_date(raw_dt)
        row["transaction_time"] = str(row.get("transaction_time") or row.get("time") or "")[:8]

    row["account_name"] = str(row.get("account_name") or raw.get("账户") or row.get("account") or "Unknown").strip()
    # NOTE: payee/serial only come from mapped or English columns. Changing this would change
    # transaction_key for rows already in existing ledgers and break incremental dedup.
    row["payee"] = str(row.get("payee") or row.get("merchant") or row.get("收付款方") or "").strip()
    curr = str(row.get("currency") or raw.get("币种") or "CNY").strip().upper()
    row["currency"] = curr
    row["category1"] = str(row.get("category1") or raw.get("一级分类") or raw.get("category") or raw.get("分类") or "未分类").strip()
    row["category2"] = str(row.get("category2") or raw.get("二级分类") or "").strip()
    row["description"] = str(row.get("description") or raw.get("备注") or row.get("desc") or "").strip()
    row["original_serial"] = str(row.get("original_serial") or row.get("serial") or row.get("流水号") or row.get("order_id") or "").strip()

    # Type: explicit column wins; otherwise a negative amount means expense; otherwise default expense
    ttype = _explicit_type(raw, row)

    amt_raw = row.get("amount")
    if amt_raw is None or amt_raw == "":
        amt_raw = raw.get("金额")
    try:
        cents = to_cents(amt_raw, curr)
    except ValueError:
        cents = None
    if cents is not None and cents < 0:
        # Signed exports (e.g. Alipay "-20.00"): store the magnitude, direction lives in `type`
        cents = -cents
        if ttype is None:
            ttype = "expense"
    row["amount"] = cents
    row["type"] = ttype or "expense"
    row["account_type"] = str(row.get("account_type") or "personal").strip()
    return row


TYPE_COLUMNS = ("type", "收/支", "收支", "交易类型", "方向", "类型")


def _explicit_type(raw: Dict[str, Any], row: Dict[str, Any]) -> Optional[str]:
    """First recognizable direction among the mapped type and the common type/direction columns."""
    for value in [row.get("type")] + [raw.get(k) for k in TYPE_COLUMNS]:
        t = _normalize_type(value)
        if t:
            return t
    return None


def type_was_defaulted(raw: Dict[str, Any], mapping: Optional[Dict[str, str]] = None) -> bool:
    """True if no type/direction column was recognizable (direction then came from sign or default)."""
    row = {dst: raw.get(src) for src, dst in (mapping or {}).items() if dst == "type"}
    return _explicit_type(raw, row) is None


def validate_row(row: Dict[str, Any]) -> List[str]:
    """Return a list of human-readable reasons why a normalized row cannot be imported."""
    errors = []
    if not row.get("transaction_date"):
        errors.append("日期缺失或无法识别")
    if row.get("amount") is None:
        errors.append("金额缺失或无法解析")
    if row.get("type") not in VALID_TYPES:
        errors.append(f"未知交易类型: {row.get('type')}")
    return errors


HEADER_KEYWORDS = ["日期", "date", "时间", "amount", "金额", "收付款方", "交易对方", "商户", "payee",
                   "流水号", "serial", "分类", "category", "收/支", "交易类型"]


def detect_header_row(rows: List[List[Any]], keywords: Optional[List[str]] = None) -> int:
    """Index of the first row (within the first 30) containing ≥2 header keywords; 0 if none."""
    keywords = keywords or HEADER_KEYWORDS
    for i, row in enumerate(rows[:30]):
        row_str = " ".join(str(x).lower() for x in row if x is not None)
        if sum(1 for k in keywords if k.lower() in row_str) >= 2:
            return i
    return 0


def set_file_permissions(path: str, mode: int = 0o600):
    """Set perms; warn (do not silently ignore) on failure."""
    try:
        os.chmod(expand_path(path), mode)
    except OSError as e:
        warn(f"无法设置权限 {oct(mode)}: {path} ({e})。请手动执行 chmod {oct(mode)[2:]} \"{path}\"")


def set_dir_permissions(path: str, mode: int = 0o700):
    set_file_permissions(path, mode)
