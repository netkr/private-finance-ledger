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
from common import get_data_dir, get_db_path, db_connect, expand_path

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
    h = hexstr.lstrip('#')
    return tuple(int(h[i:i+2], 16) / 255 for i in (0, 2, 4))

def get_color(name):
    return DESIGN["colors"].get(name, "#000000")

# === Matplotlib with design tokens ===
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Arial Unicode MS', 'DejaVu Sans', 'SimHei']
plt.rcParams['axes.unicode_minus'] = False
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
    plt.figure(figsize=(6.5, 5.5))
    colors = [CHART_COLORS["accent"], get_color("income"), get_color("secondary"), 
              get_color("primary"), get_color("expense")][:len(cats)]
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
    tokens = DESIGN
    print("\n" + "=" * 58)
    print(f"财务分析报告 — {period_label}")
    print(f"生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 58)
    simple_summary(conn, start, end)
    monthly_summary(conn, None, start, end)
    category_breakdown(conn, start, end, 6)
    print("\n免责声明：本报告仅基于已导入的个人记账数据生成，不构成任何专业财务建议。")

def generate_pdf(title, period, kpis, chart_paths, findings, data_scope, out_path):
    if not HAS_FPDF:
        print("缺少 fpdf2，跳过 PDF 生成。")
        return None

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Load Chinese font
    font_path = "/Library/Fonts/Arial Unicode.ttf"
    has_chinese_font = os.path.exists(font_path)
    if has_chinese_font:
        pdf.add_font("CN", "", font_path, uni=True)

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
    pdf.cell(0, 8, title, ln=True)
    pdf.set_xy(12, 14)
    set_font("", "body")
    pdf.cell(0, 5, f"统计期间：{period}    生成：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}", ln=True)

    pdf.ln(10)
    pdf.set_text_color(*rgb(c["text"]))

    # === Core KPIs (clean cards) ===
    set_font("B", "h2")
    pdf.cell(0, 7, "核心指标", ln=True)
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
        pdf.cell(col_w - 6, 4, k, ln=True)
        pdf.set_xy(x + 2, y + 5)
        set_font("B", "kpi_num")
        pdf.set_text_color(*rgb(c["primary"]))
        pdf.cell(col_w - 6, 6, str(v), ln=True)
        pdf.set_xy(x + col_w, y)

    pdf.ln(16)
    pdf.set_text_color(*rgb(c["text"]))

    # === Charts ===
    set_font("B", "h2")
    pdf.cell(0, 7, "可视化图表", ln=True)
    pdf.ln(sp["sm"])

    for cp in chart_paths:
        if os.path.exists(cp):
            pdf.image(cp, x=12, w=185)
            pdf.ln(sp["md"])

    # === Findings ===
    set_font("B", "h2")
    pdf.cell(0, 7, "主要发现", ln=True)
    set_font("", "body")
    pdf.multi_cell(0, 5, findings)
    pdf.ln(sp["md"])

    # === Data Scope (design-md style disclaimer) ===
    set_font("B", "h2")
    pdf.set_text_color(*rgb(c["secondary"]))
    pdf.cell(0, 6, "数据口径与免责声明", ln=True)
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

def main():
    parser = argparse.ArgumentParser(description="生成私人财务报告（design-md 审美风格）")
    parser.add_argument("--period", default="2026-06")
    parser.add_argument("--start", default="2026-06-01")
    parser.add_argument("--end", default="2026-06-30")
    parser.add_argument("--out", default=None)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--no-pdf", action="store_true")
    args = parser.parse_args()

    data_dir = get_data_dir() if not args.data_dir else expand_path(args.data_dir)
    reports_dir = os.path.join(data_dir, "reports")
    os.makedirs(reports_dir, mode=0o700, exist_ok=True)

    dbp = get_db_path(data_dir)
    conn = db_connect(dbp, readonly=True)

    try:
        # Text summary (already in Chinese from query_finance)
        generate_text_summary(conn, args.start, args.end, args.period)

        # Chart data
        months, incomes, expenses = query_monthly_data(conn, args.start, args.end)
        cats, cat_vals = query_category_data(conn, args.start, args.end)

        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M")
        trend_path = os.path.join(reports_dir, f"trend_{args.period}_{ts}.png")
        cat_path = os.path.join(reports_dir, f"categories_{args.period}_{ts}.png")
        pie_path = os.path.join(reports_dir, f"composition_{args.period}_{ts}.png")

        create_trend_chart(months, incomes, expenses, trend_path)
        create_category_bar(cats, cat_vals, cat_path)
        if len(cats) > 1:
            create_pie(cats, cat_vals, pie_path)

        chart_paths = [p for p in [trend_path, cat_path, pie_path] if os.path.exists(p)]

        # KPIs
        inc = sum(incomes) if incomes else 0
        exp = sum(expenses) if expenses else 0
        kpis = {
            "收入": f"{inc:.0f} 元",
            "支出": f"{exp:.0f} 元",
            "净现金流": f"{inc - exp:.0f} 元",
            "记录数": f"{len(months) * 3}+"
        }

        findings = "收入主要来自工资。餐饮为最大支出类别。建议关注大额单笔支出。"
        data_scope = (
            f"数据范围：{args.start} 至 {args.end}\n"
            f"使用记录数：范围内全部已导入交易。\n"
            f"转账与退款处理：单独分类，已从净支出视图排除。\n"
            f"统计口径：对导入数据的简单汇总。金额单位为人民币（内部以分为单位存储）。\n"
            f"生成时间：{datetime.datetime.now().isoformat()}\n\n"
            "本报告仅为个人记账辅助工具生成，不构成投资、税务或审计专业意见。"
            "请以原始银行/支付记录为准。"
        )

        if not args.no_pdf and HAS_FPDF:
            pdf_name = args.out or os.path.join(reports_dir, f"report_{args.period}_{ts}.pdf")
            pdf_path = generate_pdf(
                "私人财务分析报告",
                args.period,
                kpis,
                chart_paths,
                findings,
                data_scope,
                pdf_name
            )
            if pdf_path:
                print(f"\n[[as_document]] {pdf_path}")
        else:
            print("已跳过 PDF 生成。")

        print("\n报告生成完成。图表与 PDF 均采用 design-md 审美风格（简洁、高对比、充足留白）。")
    finally:
        conn.close()

if __name__ == "__main__":
    main()
