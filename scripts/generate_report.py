#!/usr/bin/env python3
"""
Generate text analysis + PNG charts + PDF report.
Aesthetic: design-md style (architectural minimalism, clean tokens, high contrast, generous spacing).
"""

import sys
import os
import datetime
import argparse
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).parent))
from common import get_data_dir, get_db_path, db_connect
from fonts import setup_matplotlib_cjk, register_pdf_cjk
from query_finance import resolve_range

# === Design tokens (inspired by design-md / Google's DESIGN.md style) ===
# Primary deep slate, neutral backgrounds, subtle accent, semantic income/expense.
# Clean hierarchy, 4pt spacing scale, modest rounding.
DESIGN = {
    "colors": {
        "primary": "#0F172A",      # Deep ink for headers & key text
        "secondary": "#64748B",    # Supporting text, borders
        "accent": "#0EA5E9",       # Clean modern accent (used sparingly)
        "income": "#059669",       # Positive cashflow
        "expense": "#DC2626",      # Outflow (used very sparingly)
        "neutral": "#F8FAFC",      # Card / light section background
        "text": "#1E293B",
        "text_light": "#64748B",
        "white": "#FFFFFF",
    },
    "spacing_pt": {  # in PDF points
        "xs": 4, "sm": 8, "md": 12, "lg": 18, "xl": 28
    },
    "typography_pt": {
        "h1": 15, "h2": 11, "body": 9, "small": 7.5, "kpi_num": 13
    }
}

def rgb(hexstr):
    """'#RRGGBB' -> (r, g, b) in 0-255, as fpdf2's set_*_color expects."""
    h = hexstr.lstrip('#')
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def get_color(name):
    return DESIGN["colors"].get(name, "#000000")

# === Matplotlib with design tokens ===
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

setup_matplotlib_cjk()
plt.rcParams['axes.spines.top'] = False
plt.rcParams['axes.spines.right'] = False
plt.rcParams['axes.grid'] = True
plt.rcParams['grid.alpha'] = 0.1
plt.rcParams['figure.facecolor'] = 'white'
plt.rcParams['axes.facecolor'] = 'white'
plt.rcParams['axes.edgecolor'] = get_color("secondary")
plt.rcParams['xtick.color'] = get_color("text_light")
plt.rcParams['ytick.color'] = get_color("text_light")

# Chart color palette from tokens
CHART_COLORS = {
    "income": get_color("income"),
    "expense": get_color("expense"),
    "accent": get_color("accent"),
    "primary": get_color("primary"),
}

try:
    from fpdf import FPDF
    HAS_FPDF = True
except ImportError:
    HAS_FPDF = False

def query_monthly_data(conn, start=None, end=None):
    sql = """
        SELECT strftime('%Y-%m', transaction_date) as month,
               SUM(CASE WHEN type='income' THEN amount ELSE 0 END) as income_c,
               SUM(CASE WHEN type='expense' THEN amount ELSE 0 END) as expense_c
        FROM transactions
        WHERE transaction_date >= ? AND transaction_date <= ?
        GROUP BY month ORDER BY month
    """
    cur = conn.execute(sql, (start or "1900-01-01", end or "2100-01-01"))
    months, incomes, expenses = [], [], []
    for row in cur:
        months.append(row["month"])
        incomes.append(row["income_c"] / 100.0)
        expenses.append(row["expense_c"] / 100.0)
    return months, incomes, expenses

def query_category_data(conn, start=None, end=None, top=8):
    sql = """
        SELECT category1, SUM(amount) as total_c
        FROM transactions
        WHERE transaction_date >= ? AND transaction_date <= ? AND type = 'expense'
        GROUP BY category1 ORDER BY total_c DESC LIMIT ?
    """
    cur = conn.execute(sql, (start or "1900-01-01", end or "2100-01-01", top))
    cats, vals = [], []
    for row in cur:
        cats.append(row["category1"] or "未分类")
        vals.append(row["total_c"] / 100.0)
    return cats, vals

def create_trend_chart(months, incomes, expenses, out_path):
    plt.figure(figsize=(9.5, 4.2))
    x = range(len(months))
    plt.plot(x, incomes, marker="o", color=CHART_COLORS["income"], linewidth=2, markersize=5, label="收入")
    plt.plot(x, expenses, marker="s", color=CHART_COLORS["expense"], linewidth=2, markersize=5, label="支出")
    plt.xticks(x, months, rotation=30, fontsize=8)
    plt.yticks(fontsize=8)
    plt.title("月度收支趋势", fontsize=11, fontweight="bold", color=get_color("primary"), pad=10)
    plt.xlabel("月份", fontsize=8, color=get_color("text_light"))
    plt.ylabel("金额（元）", fontsize=8, color=get_color("text_light"))
    plt.legend(frameon=False, fontsize=8, loc="upper left")
    plt.tight_layout()
    plt.savefig(out_path, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"图表已保存: {out_path}")
    return out_path

def create_category_bar(cats, vals, out_path):
    plt.figure(figsize=(9.5, 4.0))
    y = range(len(cats))
    bars = plt.barh(y, vals, color=CHART_COLORS["accent"], height=0.65)
    plt.yticks(y, cats, fontsize=8)
    plt.xticks(fontsize=8)
    plt.title("主要支出分类", fontsize=11, fontweight="bold", color=get_color("primary"), pad=8)
    plt.xlabel("金额（元）", fontsize=8, color=get_color("text_light"))
    for bar, val in zip(bars, vals):
        plt.text(val + 2, bar.get_y() + bar.get_height()/2, f"{val:.0f}", 
                 va="center", fontsize=7, color=get_color("text"))
    plt.tight_layout()
    plt.savefig(out_path, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"图表已保存: {out_path}")
    return out_path

def create_pie(cats, vals, out_path):
    pairs = [(c, v) for c, v in zip(cats, vals) if v > 0]
    if len(pairs) < 2:
        return None
    cats, vals = [p[0] for p in pairs], [p[1] for p in pairs]
    plt.figure(figsize=(6.5, 5.5))
    base = [CHART_COLORS["accent"], get_color("income"), get_color("secondary"),
            get_color("primary"), get_color("expense")]
    colors = [base[i % len(base)] for i in range(len(cats))]
    plt.pie(vals, labels=cats, autopct="%1.1f%%", colors=colors, 
            startangle=90, textprops={"fontsize": 8})
    plt.title("支出构成占比", fontsize=11, fontweight="bold", color=get_color("primary"), pad=8)
    plt.tight_layout()
    plt.savefig(out_path, dpi=160, bbox_inches="tight", facecolor="white")
    plt.close()
    print(f"图表已保存: {out_path}")
    return out_path

def generate_text_summary(conn, start, end, period_label):
    from query_finance import simple_summary, monthly_summary, category_breakdown
    print("\n" + "=" * 58)
    print(f"财务分析报告 — {period_label}")
    print(f"生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 58)
    simple_summary(conn, start, end)
    monthly_summary(conn, None, start, end)
    category_breakdown(conn, start, end, 6)


def compute_findings(conn, start, end, months, incomes, expenses):
    """Data-driven findings only — never canned text."""
    q = lambda sql, *a: conn.execute(sql, (start, end) + a).fetchone()
    lines = []
    top_exp = q("""SELECT COALESCE(NULLIF(category1,''),'未分类') c, SUM(amount) s FROM transactions
                   WHERE transaction_date BETWEEN ? AND ? AND type='expense' GROUP BY 1 ORDER BY s DESC LIMIT 1""")
    total_exp = sum(expenses)
    if top_exp and total_exp > 0:
        lines.append(f"最大支出分类为“{top_exp['c']}”，{top_exp['s'] / 100:,.2f} 元，"
                     f"占支出 {top_exp['s'] / 100 / total_exp * 100:.1f}%。")
    top_inc = q("""SELECT COALESCE(NULLIF(category1,''),'未分类') c, SUM(amount) s FROM transactions
                   WHERE transaction_date BETWEEN ? AND ? AND type='income' GROUP BY 1 ORDER BY s DESC LIMIT 1""")
    if top_inc:
        lines.append(f"最大收入来源为“{top_inc['c']}”，{top_inc['s'] / 100:,.2f} 元。")
    big = q("""SELECT transaction_date d, amount a, COALESCE(NULLIF(payee,''), NULLIF(description,''), '未注明') p
               FROM transactions WHERE transaction_date BETWEEN ? AND ? AND type='expense'
               ORDER BY amount DESC LIMIT 1""")
    if big:
        lines.append(f"单笔最大支出：{big['d']} {big['p'][:20]}，{big['a'] / 100:,.2f} 元。")
    if len(months) >= 2 and expenses[-2] > 0:
        change = (expenses[-1] - expenses[-2]) / expenses[-2] * 100
        lines.append(f"{months[-1]} 支出较 {months[-2]} {'增加' if change >= 0 else '减少'} {abs(change):.1f}%。")
    uncategorized = q("""SELECT COUNT(*) n FROM transactions WHERE transaction_date BETWEEN ? AND ?
                         AND type='expense' AND COALESCE(NULLIF(category1,''),'未分类')='未分类'""")
    if uncategorized and uncategorized["n"]:
        lines.append(f"有 {uncategorized['n']} 笔支出未分类，分类占比可能失真。")
    return "\n".join(lines) or "该期间数据不足，暂无可归纳的发现。"


def generate_pdf(title, period, kpis, chart_paths, findings, data_scope, out_path):
    if not HAS_FPDF:
        print("缺少 fpdf2，跳过 PDF 生成。")
        return None

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    has_chinese_font = register_pdf_cjk(pdf, "CN")
    if not has_chinese_font:
        print("缺少中文字体，跳过 PDF 生成（图表与文字摘要已输出）。", file=sys.stderr)
        return None

    def set_font(style, size_name="body"):
        size = DESIGN["typography_pt"].get(size_name, 9)
        if has_chinese_font:
            # fpdf2 uni fonts only register one variant; always use "" for CN
            pdf.set_font("CN", "", size)
        else:
            pdf.set_font("Helvetica", style, size)

    c = DESIGN["colors"]
    sp = DESIGN["spacing_pt"]

    # === Header (design-md primary bar) ===
    pdf.set_fill_color(*rgb(c["primary"]))
    pdf.rect(0, 0, 210, 22, "F")
    pdf.set_xy(12, 6)
    set_font("B", "h1")
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_xy(12, 14)
    set_font("", "body")
    pdf.cell(0, 5, f"统计期间：{period}    生成：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(10)
    pdf.set_text_color(*rgb(c["text"]))

    # === Core KPIs (clean cards) ===
    set_font("B", "h2")
    pdf.cell(0, 7, "核心指标", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    # Simple KPI row using cells
    kpi_items = list(kpis.items())
    col_w = 45
    for i, (k, v) in enumerate(kpi_items):
        if i > 0 and i % 4 == 0:
            pdf.ln(14)
        pdf.set_fill_color(*rgb(c["neutral"]))
        pdf.set_draw_color(*rgb(c["secondary"]))
        x = pdf.get_x()
        y = pdf.get_y()
        pdf.rect(x, y, col_w - 3, 12, "DF")
        pdf.set_xy(x + 2, y + 1)
        set_font("", "small")
        pdf.set_text_color(*rgb(c["text_light"]))
        pdf.cell(col_w - 6, 4, k, new_x="LMARGIN", new_y="NEXT")
        pdf.set_xy(x + 2, y + 5)
        set_font("B", "kpi_num")
        pdf.set_text_color(*rgb(c["primary"]))
        pdf.cell(col_w - 6, 6, str(v), new_x="LMARGIN", new_y="NEXT")
        pdf.set_xy(x + col_w, y)

    pdf.ln(16)
    pdf.set_text_color(*rgb(c["text"]))

    # === Charts ===
    set_font("B", "h2")
    pdf.cell(0, 7, "可视化图表", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(sp["sm"])

    for cp in chart_paths:
        if os.path.exists(cp):
            pdf.image(cp, x=12, w=185)
            pdf.ln(sp["md"])

    # === Findings ===
    set_font("B", "h2")
    pdf.cell(0, 7, "主要发现", new_x="LMARGIN", new_y="NEXT")
    set_font("", "body")
    pdf.multi_cell(0, 5, findings)
    pdf.ln(sp["md"])

    # === Data Scope (design-md style disclaimer) ===
    set_font("B", "h2")
    pdf.set_text_color(*rgb(c["secondary"]))
    pdf.cell(0, 6, "数据口径与免责声明", new_x="LMARGIN", new_y="NEXT")
    set_font("", "small")
    pdf.set_text_color(*rgb(c["text_light"]))
    pdf.multi_cell(0, 4.5, data_scope)

    # Footer
    pdf.set_y(-15)
    set_font("", "small")
    pdf.set_text_color(*rgb(c["text_light"]))
    pdf.cell(0, 5, "private-finance-ledger · 个人财务数据 · 仅供参考", align="C")

    pdf.output(out_path)
    print(f"PDF 已保存: {out_path}")
    return out_path

def resolve_out_path(out, reports_dir, default_name):
    """Relative --out paths stay inside the private reports/ directory."""
    if not out:
        return os.path.join(reports_dir, default_name)
    out = os.path.expanduser(out)
    if not os.path.isabs(out):
        out = os.path.join(reports_dir, os.path.basename(out))
    return out


def main():
    parser = argparse.ArgumentParser(description="生成期间财务报告：文字摘要 + PNG 图表 + PDF")
    parser.add_argument("--period", help="月份 YYYY-MM；与 --start/--end 二选一，均不填则取数据库最新月份")
    parser.add_argument("--start", help="起始日期 YYYY-MM-DD（含）")
    parser.add_argument("--end", help="结束日期 YYYY-MM-DD（含）")
    parser.add_argument("--out", default=None, help="PDF 路径；相对路径会放进私有 reports/ 目录")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--no-pdf", action="store_true")
    args = parser.parse_args()

    data_dir = get_data_dir(args.data_dir)
    reports_dir = os.path.join(data_dir, "reports")
    try:
        conn = db_connect(get_db_path(data_dir), readonly=True)
    except FileNotFoundError as e:
        sys.exit(str(e))

    try:
        try:
            if not args.period and not args.start and not args.end:
                latest = conn.execute("SELECT MAX(transaction_date) FROM transactions").fetchone()[0]
                if not latest:
                    sys.exit("数据库中还没有交易记录，无法生成报告。")
                args.period = latest[:7]
            start, end, _ = resolve_range(conn, args.start, args.end, args.period)
        except ValueError as e:
            parser.error(str(e))
        label = args.period or f"{start} 至 {end}"
        used = conn.execute("SELECT COUNT(*) FROM transactions WHERE transaction_date BETWEEN ? AND ?",
                            (start, end)).fetchone()[0]
        if not used:
            sys.exit(f"{start} 至 {end} 没有交易记录，未生成报告。")

        generate_text_summary(conn, start, end, label)

        months, incomes, expenses = query_monthly_data(conn, start, end)
        cats, cat_vals = query_category_data(conn, start, end)

        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        tag = (args.period or f"{start}_{end}")
        trend_path = create_trend_chart(months, incomes, expenses, os.path.join(reports_dir, f"trend_{tag}_{ts}.png"))
        cat_path = create_category_bar(cats, cat_vals, os.path.join(reports_dir, f"categories_{tag}_{ts}.png")) if cats else None
        pie_path = create_pie(cats, cat_vals, os.path.join(reports_dir, f"composition_{tag}_{ts}.png"))
        chart_paths = [p for p in (trend_path, cat_path, pie_path) if p and os.path.exists(p)]

        inc, exp = sum(incomes), sum(expenses)
        kpis = {
            "收入": f"{inc:,.0f} 元",
            "支出": f"{exp:,.0f} 元",
            "净现金流": f"{inc - exp:,.0f} 元",
            "记录数": f"{used} 笔",
        }
        findings = compute_findings(conn, start, end, months, incomes, expenses)
        print("\n主要发现:\n" + findings)
        data_scope = (
            f"数据范围：{start} 至 {end}（含首尾）\n"
            f"使用记录数：{used} 笔（含转账；转账不计入收入、支出与净现金流）\n"
            f"统计口径：净现金流 = 收入 − 支出；金额单位为元（内部以分存储）。\n"
            f"生成时间：{datetime.datetime.now().isoformat(timespec='seconds')}\n\n"
            "本报告仅为个人记账辅助工具生成，不构成投资、税务或审计专业意见。请以原始银行/支付记录为准。"
        )

        if args.no_pdf:
            print("已按 --no-pdf 跳过 PDF。")
        elif not HAS_FPDF:
            print("缺少 fpdf2，跳过 PDF 生成（python3 -m pip install fpdf2）。", file=sys.stderr)
        else:
            pdf_path = generate_pdf("私人财务分析报告", label, kpis, chart_paths, findings, data_scope,
                                    resolve_out_path(args.out, reports_dir, f"report_{tag}_{ts}.pdf"))
            if pdf_path:
                print(f"\n[[as_document]] {pdf_path}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
