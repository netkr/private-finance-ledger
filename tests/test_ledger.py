#!/usr/bin/env python3
"""
End-to-end and unit tests. Standard library only; report tests are skipped when
matplotlib / fpdf2 are not installed.

Run:  python3 -m unittest discover -s tests -v
Every test uses its own temporary data directory — never your real ledger.
"""

import contextlib
import importlib.util
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import common  # noqa: E402

HAS_REPORT_DEPS = all(importlib.util.find_spec(m) for m in ("matplotlib", "fpdf"))

SAMPLE_CSV = """日期,交易类型,一级分类,二级分类,账户,金额,备注
2026-06-01 12:30,支出,餐饮,正餐,支付宝,35.50,午餐
2026-06-02 09:00,收入,工资,,招行,"10,000.00",六月工资
2026-06-03 10:00,支出,交通,,支付宝,abc,坏金额
2026-06-04 10:00,支出,交通,,支付宝,-20.00,负数金额
,支出,交通,,支付宝,5,无日期
2026-06-05 08:00,支出,餐饮,,支付宝,18.00,咖啡
2026-06-05 08:00,支出,餐饮,,支付宝,18.00,咖啡
2026-06-06 10:00,转账,转账,,招行,500,还信用卡
"""


class LedgerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = os.path.join(self.tmp.name, "data")
        self.env = dict(os.environ, PRIVATE_FINANCE_DATA_DIR=self.data_dir, MPLBACKEND="Agg")
        self.env.pop("PRIVATE_FINANCE_FONT", None)

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, name, *args, ok=True):
        proc = subprocess.run([sys.executable, str(SCRIPTS / name), *args], env=self.env,
                              capture_output=True, text=True, timeout=180)
        if ok and proc.returncode != 0:
            self.fail(f"{name} {args} exited {proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        return proc

    def write(self, name, content):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def db(self):
        conn = sqlite3.connect(os.path.join(self.data_dir, "ledger.db"))
        conn.row_factory = sqlite3.Row
        return contextlib.closing(conn)

    @staticmethod
    def import_stats(out):
        report = out.split("=== 导入报告 ===")[1]
        return json.loads(report[report.index("{"):report.rindex("}") + 1])


class TestParsing(unittest.TestCase):
    def test_to_cents(self):
        self.assertEqual(common.to_cents("35.50"), 3550)
        self.assertEqual(common.to_cents("10,000.00"), 1000000)
        self.assertEqual(common.to_cents("¥1.005"), 101)  # half-up, no float error
        self.assertEqual(common.to_cents("12.50", "USD"), 1250)
        self.assertEqual(common.to_cents("(12.00)"), -1200)
        self.assertEqual(common.to_cents(0), 0)
        for bad in ("", None, "abc", "1.2.3"):
            with self.assertRaises(ValueError):
                common.to_cents(bad)

    def test_parse_date(self):
        self.assertEqual(common.parse_date("2026/6/1"), "2026-06-01")
        self.assertEqual(common.parse_date("20260601"), "2026-06-01")
        self.assertEqual(common.parse_date("2026年6月1日"), "2026-06-01")
        self.assertEqual(common.parse_date("2026-06-01 12:30:00"), "2026-06-01")
        self.assertIsNone(common.parse_date("2026-13-01"))
        self.assertIsNone(common.parse_date("garbage"))
        self.assertIsNone(common.parse_date(""))

    def test_normalize_type_and_sign(self):
        row = common.normalize_row({"日期": "2026-06-01", "金额": "-20.00"})
        self.assertEqual((row["type"], row["amount"]), ("expense", 2000))
        row = common.normalize_row({"日期": "2026-06-01", "金额": "20", "交易类型": "商户消费", "收/支": "收入"})
        self.assertEqual(row["type"], "income")
        row = common.normalize_row({"日期": "2026-06-01", "金额": "20", "收/支": "不计收支"})
        self.assertEqual(row["type"], "transfer")
        # A mapped Chinese type value is normalized, not stored raw
        row = common.normalize_row({"d": "2026-06-01", "a": "1", "dir": "支出"},
                                   {"d": "transaction_date", "a": "amount", "dir": "type"})
        self.assertEqual(row["type"], "expense")

    def test_validate_row(self):
        row = common.normalize_row({"日期": "bad", "金额": "x"})
        self.assertEqual(len(common.validate_row(row)), 2)

    def test_detect_header_row_with_preamble(self):
        rows = [["支付宝交易明细"], ["账号: xxx"], [], ["交易时间", "交易对方", "金额", "收/支"], ["2026-06-01", "a", "1", "支出"]]
        self.assertEqual(common.detect_header_row(rows), 3)

    def test_suggest_mapping_prefers_type_over_category(self):
        from inspect_file import suggest_mapping
        m = suggest_mapping(["日期", "交易类型", "一级分类", "二级分类", "账户", "金额", "备注"])
        self.assertEqual(m["交易类型"], "type")
        self.assertEqual(m["一级分类"], "category1")
        self.assertEqual(m["二级分类"], "category2")
        m = suggest_mapping(["交易时间", "交易对方", "商品说明", "收/支", "金额", "交易单号"])
        self.assertEqual(m, {"交易时间": "transaction_date", "交易对方": "payee", "商品说明": "description",
                             "收/支": "type", "金额": "amount", "交易单号": "original_serial"})

    def test_natural_language_amounts(self):
        from add_transaction import extract_amount, infer_type, infer_category
        self.assertEqual(extract_amount("今天花了35元买咖啡"), 3500)
        self.assertEqual(extract_amount("买电脑花了1,299.50元"), 129950)
        self.assertEqual(extract_amount("工资到账8000元"), 800000)
        with self.assertRaises(ValueError):
            extract_amount("今天买了咖啡")
        self.assertEqual(infer_type("还信用卡2000元"), "transfer")
        self.assertEqual(infer_category("打车25元", "expense"), "交通")


class TestImport(LedgerTestCase):
    def test_dry_run_writes_nothing(self):
        csv_path = self.write("t.csv", SAMPLE_CSV)
        out = self.run_script("import_transactions.py", "-f", csv_path, "--dry-run").stdout
        self.assertIn("有效行: 6，问题行: 2", out)
        self.assertIn("问题行 4: 金额缺失或无法解析", out)
        self.assertIn("问题行 6: 日期缺失或无法识别", out)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 0)

    def test_import_dedup_and_reimport(self):
        csv_path = self.write("t.csv", SAMPLE_CSV)
        self.run_script("import_transactions.py", "-f", csv_path)
        with self.db() as conn:
            rows = conn.execute("SELECT type, amount, description FROM transactions ORDER BY id").fetchall()
            self.assertEqual(len(rows), 6)  # two identical coffees are both kept
            self.assertTrue(all(r["amount"] > 0 for r in rows))
            self.assertEqual(sum(1 for r in rows if r["description"] == "咖啡"), 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM import_errors").fetchone()[0], 2)
        rejected = os.listdir(os.path.join(self.data_dir, "rejected"))
        self.assertEqual(len(rejected), 1)

        out = self.run_script("import_transactions.py", "-f", csv_path).stdout
        self.assertIn("已跳过", out)

        out = self.run_script("import_transactions.py", "-f", csv_path, "--force").stdout
        stats = self.import_stats(out)
        self.assertEqual((stats["inserted"], stats["updated"], stats["skipped"]), (0, 0, 6))

        # Content change → UPDATE, not duplicate INSERT
        changed = self.write("t2.csv", SAMPLE_CSV.replace("餐饮,正餐,支付宝,35.50,午餐", "餐饮,快餐,支付宝,35.50,午餐"))
        out = self.run_script("import_transactions.py", "-f", changed).stdout
        stats = self.import_stats(out)
        self.assertEqual((stats["inserted"], stats["updated"]), (0, 1))

    def test_permissions(self):
        csv_path = self.write("t.csv", SAMPLE_CSV)
        self.run_script("import_transactions.py", "-f", csv_path)
        mode = lambda p: stat.S_IMODE(os.stat(p).st_mode)
        self.assertEqual(mode(self.data_dir), 0o700)
        self.assertEqual(mode(os.path.join(self.data_dir, "ledger.db")), 0o600)
        for b in os.listdir(os.path.join(self.data_dir, "backups")):
            self.assertEqual(mode(os.path.join(self.data_dir, "backups", b)), 0o600)

    def test_xls_rejected_with_guidance(self):
        path = self.write("old.xls", "not really xls")
        proc = self.run_script("import_transactions.py", "-f", path, ok=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(".xlsx", proc.stderr)

    def test_saved_mapping_roundtrip(self):
        alipay = "支付宝交易明细\n导出时间: 2026-07-01\n\n交易时间,交易对方,商品说明,收/支,金额,交易单号\n" \
                 "2026-06-01 10:00:00,瑞幸,咖啡,支出,18.00,A001\n2026-06-02 10:00:00,公司,报销,收入,200.00,A002\n"
        path = self.write("alipay.csv", alipay)
        self.run_script("inspect_file.py", "-f", path, "--save-mapping", "alipay")
        self.run_script("import_transactions.py", "-f", path, "--mapping", "alipay")
        with self.db() as conn:
            rows = conn.execute("SELECT type, amount, payee, original_serial FROM transactions ORDER BY id").fetchall()
        self.assertEqual([tuple(r) for r in rows],
                         [("expense", 1800, "瑞幸", "A001"), ("income", 20000, "公司", "A002")])


class TestMigrationAndBackup(LedgerTestCase):
    def test_negative_amount_migration(self):
        self.run_script("init_db.py", "--quiet")
        row = {"transaction_date": "2026-06-04", "transaction_time": "10:00", "account_name": "支付宝",
               "payee": "", "amount": -2000, "currency": "CNY", "category1": "交通", "category2": "",
               "description": "旧数据", "original_serial": "", "type": "expense", "account_type": "personal"}
        with self.db() as conn, conn:
            conn.execute(
                f"INSERT INTO transactions (transaction_key, content_hash, {', '.join(row)}) "
                f"VALUES (?, ?, {', '.join('?' * len(row))})",
                (common.compute_transaction_key(row), common.compute_content_hash(row), *row.values()))
        proc = self.run_script("init_db.py", "--quiet")
        self.assertIn("负数金额", proc.stderr)
        self.run_script("init_db.py", "--quiet", "--migrate-negative-amounts")
        with self.db() as conn:
            amount, key = conn.execute("SELECT amount, transaction_key FROM transactions").fetchone()
        self.assertEqual(amount, 2000)
        self.assertEqual(key, common.compute_transaction_key(dict(row, amount=2000)))

    def test_backup_includes_wal_data(self):
        self.run_script("add_transaction.py", "今天花了35元买咖啡")
        path = self.run_script("backup_db.py").stdout.split("备份已创建: ")[1].split("（")[0]
        with contextlib.closing(sqlite3.connect(path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1)


class TestQueries(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.run_script("import_transactions.py", "-f", self.write("t.csv", SAMPLE_CSV))

    def test_monthly(self):
        out = self.run_script("query_finance.py", "monthly", "--period", "2026-06").stdout
        self.assertNotIn("\\n", out)
        self.assertIn("2026-06 | 10000.00 | 91.50 | 9908.50 | 500.00 | 6", out)
        self.assertIn("2026-06-01 至 2026-06-30", out)

    def test_categories_expense_only(self):
        out = self.run_script("query_finance.py", "categories").stdout
        self.assertIn("餐饮 | 71.50", out)
        self.assertNotIn("工资", out)

    def test_bad_period(self):
        proc = self.run_script("query_finance.py", "monthly", "--period", "2026-13", ok=False)
        self.assertNotEqual(proc.returncode, 0)

    def test_empty_db(self):
        env_dir = os.path.join(self.tmp.name, "empty")
        self.env["PRIVATE_FINANCE_DATA_DIR"] = env_dir
        self.run_script("init_db.py", "--quiet")
        out = self.run_script("query_finance.py", "summary").stdout
        self.assertIn("没有记录", out)


@unittest.skipUnless(HAS_REPORT_DEPS, "matplotlib / fpdf2 not installed")
class TestReports(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.run_script("import_transactions.py", "-f", self.write("t.csv", SAMPLE_CSV))

    def test_period_report(self):
        out = self.run_script("generate_report.py", "--period", "2026-06", "--out", "../escape.pdf").stdout
        self.assertIn("最大支出分类为“餐饮”", out)
        pdf = out.split("[[as_document]] ")[1].strip()
        self.assertEqual(os.path.dirname(pdf), os.path.join(self.data_dir, "reports"))
        self.assertTrue(pdf.endswith("escape.pdf"))
        self.assertEqual(stat.S_IMODE(os.stat(pdf).st_mode), 0o600)

    def test_period_report_defaults_to_latest_month(self):
        out = self.run_script("generate_report.py", "--no-pdf").stdout
        self.assertIn("财务分析报告 — 2026-06", out)

    def test_full_report(self):
        out = self.run_script("generate_full_report.py").stdout
        pdf = out.split("[[as_document]] ")[1].strip()
        self.assertTrue(os.path.getsize(pdf) > 0)

    def test_reports_on_empty_db(self):
        self.env["PRIVATE_FINANCE_DATA_DIR"] = os.path.join(self.tmp.name, "empty")
        self.run_script("init_db.py", "--quiet")
        for script in ("generate_report.py", "generate_full_report.py"):
            proc = self.run_script(script, ok=False)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("没有交易记录", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
