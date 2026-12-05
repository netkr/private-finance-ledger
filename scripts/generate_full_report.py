#!/usr/bin/env python3
"""
Full financial analysis report — all real data, color palette from reference image.
Palette:
  主背景 #EFEAE0  浅卡片 #E5DFD2
  强调黑 #1A1A1A  标志橙 #CD6F47
  鼠尾草 #BDCEC0  深鼠尾草 #6B8A6F
"""

import argparse
import os
import sys
import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import get_data_dir, get_db_path, db_connect
from fonts import setup_matplotlib_cjk, register_pdf_cjk

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from matplotlib import rcParams
from fpdf import FPDF

# ── Color palette ──────────────────────────────────────────────
BG       = "#EFEAE0"
CARD     = "#E5DFD2"
BLACK    = "#1A1A1A"
ORANGE   = "#CD6F47"
SAGE     = "#BDCEC0"
DEEP     = "#6B8A6F"
WHITE    = "#FFFFFF"
LIGHT_ORANGE = "#E8956A"
LIGHT_SAGE   = "#D4DDD7"

# Chart color cycle (ordered by data visual hierarchy)
CHART_COLORS = [ORANGE, DEEP, SAGE, BLACK, LIGHT_ORANGE, LIGHT_SAGE,
                "#A67C52", "#C4A882", "#8B9E82", "#D4A574"]

# ── Matplotlib setup ───────────────────────────────────────────
setup_matplotlib_cjk()

rcParams["figure.facecolor"] = BG
rcParams["axes.facecolor"] = CARD
rcParams["axes.edgecolor"] = BLACK
rcParams["axes.labelcolor"] = BLACK
rcParams["text.color"] = BLACK
rcParams["xtick.color"] = BLACK
rcParams["ytick.color"] = BLACK
rcParams["grid.color"] = SAGE
rcParams["grid.alpha"] = 0.5

# ── Output location (set in main) ──────────────────────────────
REPORT_DIR = None
FILE_PREFIX = ""

# ── Data queries ───────────────────────────────────────────────
def fetch_overview(conn):
    r = conn.execute("""
        SELECT count(*) as cnt, 
               sum(CASE WHEN type='income' THEN amount ELSE 0 END)/100.0 as income,
               sum(CASE WHEN type='expense' THEN amount ELSE 0 END)/100.0 as expense,
               min(transaction_date) as min_d, max(transaction_date) as max_d
        FROM transactions
    """).fetchone()
    return dict(r)

def fetch_monthly(conn):
    rows = conn.execute("""
        SELECT substr(transaction_date,1,7) as m,
               sum(CASE WHEN type='income' THEN amount ELSE 0 END)/100.0 as income,
               sum(CASE WHEN type='expense' THEN amount ELSE 0 END)/100.0 as expense,
               count(*) as cnt
        FROM transactions GROUP BY m ORDER BY m
    """).fetchall()
    return [dict(r) for r in rows]

def fetch_yearly(conn):
    rows = conn.execute("""
        SELECT substr(transaction_date,1,4) as y,
               sum(CASE WHEN type='income' THEN amount ELSE 0 END)/100.0 as income,
               sum(CASE WHEN type='expense' THEN amount ELSE 0 END)/100.0 as expense,
               count(*) as cnt
        FROM transactions GROUP BY y ORDER BY y
    """).fetchall()
    return [dict(r) for r in rows]

def fetch_expense_cats(conn, limit=15):
    rows = conn.execute("""
        SELECT COALESCE(NULLIF(category1,''),'未分类') as category1, count(*) as cnt, sum(amount)/100.0 as total
        FROM transactions WHERE type='expense'
        GROUP BY 1 ORDER BY total DESC LIMIT ?
    """, (limit,)).fetchall()
    return [dict(r) for r in rows]

def fetch_income_cats(conn):
    rows = conn.execute("""
        SELECT COALESCE(NULLIF(category1,''),'未分类') as category1, count(*) as cnt, sum(amount)/100.0 as total
        FROM transactions WHERE type='income'
        GROUP BY 1 ORDER BY total DESC
    """).fetchall()
    return [dict(r) for r in rows]

def fetch_category_monthly(conn, top_n=6):
    """Top N expense categories by month for stacked area."""
    # Get top categories
    cats = conn.execute("""
        SELECT COALESCE(NULLIF(category1,''),'未分类') FROM transactions WHERE type='expense'
        GROUP BY 1 ORDER BY sum(amount) DESC LIMIT ?
    """, (top_n,)).fetchall()
    cat_names = [c[0] for c in cats]
    # Monthly per category
    rows = conn.execute("""
        SELECT substr(transaction_date,1,7) as m, COALESCE(NULLIF(category1,''),'未分类') as category1,
               sum(amount)/100.0 as total
        FROM transactions WHERE type='expense'
        GROUP BY 1, 2 ORDER BY m
    """).fetchall()
    # Pivot
    months_set = sorted(set(r[0] for r in rows))
    data = {c: [] for c in cat_names}
    other = []
    for m in months_set:
        month_total_other = 0
        for c in cat_names:
            val = sum(r[2] for r in rows if r[0] == m and r[1] == c)
            data[c].append(val)
        # "其他" = total for month - sum of top cats
        month_total = sum(r[2] for r in rows if r[0] == m)
        month_top = sum(data[c][-1] for c in cat_names)
        other.append(month_total - month_top)
    data["其他"] = other
    return months_set, data

def fetch_avg_daily_by_year(conn):
    rows = conn.execute("""
        SELECT substr(transaction_date,1,4) as y,
               sum(amount)/100.0 as total,
               count(distinct transaction_date) as days
        FROM transactions WHERE type='expense'
        GROUP BY y ORDER BY y
    """).fetchall()
    return [{"year": r[0], "avg": r[1]/max(r[2],1)} for r in rows]

# ── Chart helpers ──────────────────────────────────────────────
def save_chart(fig, name):
    path = os.path.join(REPORT_DIR, f"{FILE_PREFIX}{name}")
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return path

def chart_monthly_trend(monthly):
    """Dual line: income vs expense by month."""
    months = [r["m"] for r in monthly]
    income = [r["income"] for r in monthly]
    expense = [r["expense"] for r in monthly]

    fig, ax = plt.subplots(figsize=(14, 5))
    ax.fill_between(range(len(months)), expense, alpha=0.3, color=ORANGE)
    ax.fill_between(range(len(months)), income, alpha=0.3, color=DEEP)
    ax.plot(range(len(months)), expense, color=ORANGE, linewidth=1.5, label="支出")
    ax.plot(range(len(months)), income, color=DEEP, linewidth=1.5, label="收入")

    # Show every 12th label
    step = max(1, len(months)//12)
    ax.set_xticks(range(0, len(months), step))
    ax.set_xticklabels([months[i] for i in range(0, len(months), step)], rotation=45, ha="right", fontsize=8)
    ax.set_ylabel("金额 (元)")
    ax.set_title("月度收支趋势", fontsize=16, fontweight="bold", pad=12)
    ax.legend(frameon=True, facecolor=CARD, edgecolor=SAGE)
    ax.grid(True, axis="y", linestyle="--")
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    fig.tight_layout()
    return save_chart(fig, "monthly_trend.png")

def chart_yearly_bar(yearly):
    """Grouped bar: income vs expense by year."""
    years = [r["y"] for r in yearly]
    income = [r["income"] for r in yearly]
    expense = [r["expense"] for r in yearly]

    fig, ax = plt.subplots(figsize=(12, 5))
    x = range(len(years))
    w = 0.35
    bars1 = ax.bar([i - w/2 for i in x], income, w, color=DEEP, label="收入")
    bars2 = ax.bar([i + w/2 for i in x], expense, w, color=ORANGE, label="支出")

    ax.set_xticks(list(x))
    ax.set_xticklabels(years, fontsize=10)
    ax.set_ylabel("金额 (元)")
    ax.set_title("年度收支对比", fontsize=16, fontweight="bold", pad=12)
    ax.legend(frameon=True, facecolor=CARD, edgecolor=SAGE)
    ax.grid(True, axis="y", linestyle="--")
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))

    # Value labels on top
    for bar in bars1:
        h = bar.get_height()
        if h > 0:
            ax.text(bar.get_x() + bar.get_width()/2, h, f"{h:,.0f}", ha="center", va="bottom", fontsize=7)
    for bar in bars2:
        h = bar.get_height()
        if h > 0:
            ax.text(bar.get_x() + bar.get_width()/2, h, f"{h:,.0f}", ha="center", va="bottom", fontsize=7)

    fig.tight_layout()
    return save_chart(fig, "yearly_bar.png")

def chart_expense_pie(cats):
    """Donut chart for expense categories (skipped when there is nothing positive to show)."""
    cats = [c for c in cats if c["total"] and c["total"] > 0]
    if not cats:
        return None
    labels = [c["category1"] for c in cats]
    values = [c["total"] for c in cats]

    fig, ax = plt.subplots(figsize=(8, 8))
    colors = CHART_COLORS[:len(labels)]
    wedges, texts, autotexts = ax.pie(
        values, labels=None, autopct=lambda p: f"{p:.1f}%" if p > 3 else "",
        colors=colors, startangle=90, pctdistance=0.75,
        wedgeprops=dict(width=0.45, edgecolor=BG, linewidth=2)
    )
    for t in autotexts:
        t.set_fontsize(9)
        t.set_color(BLACK)
    ax.set_title("支出分类占比", fontsize=16, fontweight="bold", pad=20)

    # Legend
    legend = ax.legend(wedges, [f"{l}  ¥{v:,.0f}" for l, v in zip(labels, values)],
                       loc="center left", bbox_to_anchor=(0.95, 0.5),
                       frameon=True, facecolor=CARD, edgecolor=SAGE, fontsize=9)
    fig.tight_layout()
    return save_chart(fig, "expense_pie.png")

def chart_income_pie(cats):
    """Donut chart for income categories (skipped when there is nothing positive to show)."""
    cats = [c for c in cats if c["total"] and c["total"] > 0]
    if not cats:
        return None
    labels = [c["category1"] for c in cats]
    values = [c["total"] for c in cats]

    fig, ax = plt.subplots(figsize=(7, 7))
    colors = [DEEP, ORANGE, SAGE, BLACK, LIGHT_ORANGE, LIGHT_SAGE, "#A67C52"][:len(labels)]
    wedges, texts, autotexts = ax.pie(
        values, labels=None, autopct=lambda p: f"{p:.1f}%" if p > 3 else "",
        colors=colors, startangle=90, pctdistance=0.75,
        wedgeprops=dict(width=0.45, edgecolor=BG, linewidth=2)
    )
    for t in autotexts:
        t.set_fontsize(9)
        t.set_color(BLACK)
    ax.set_title("收入来源占比", fontsize=16, fontweight="bold", pad=20)
    legend = ax.legend(wedges, [f"{l}  ¥{v:,.0f}" for l, v in zip(labels, values)],
                       loc="center left", bbox_to_anchor=(0.95, 0.5),
                       frameon=True, facecolor=CARD, edgecolor=SAGE, fontsize=9)
    fig.tight_layout()
    return save_chart(fig, "income_pie.png")

def chart_category_stacked(months, data):
    """Stacked area chart for top expense categories over time."""
    fig, ax = plt.subplots(figsize=(14, 6))
    x = range(len(months))
    cats = list(data.keys())
    colors = CHART_COLORS[:len(cats)]

    bottom = [0] * len(months)
    for i, cat in enumerate(cats):
        vals = data[cat]
        ax.fill_between(x, bottom, [b + v for b, v in zip(bottom, vals)],
                        alpha=0.7, color=colors[i], label=cat)
        bottom = [b + v for b, v in zip(bottom, vals)]

    step = max(1, len(months)//12)
    ax.set_xticks(range(0, len(months), step))
    ax.set_xticklabels([months[i] for i in range(0, len(months), step)], rotation=45, ha="right", fontsize=8)
    ax.set_ylabel("金额 (元)")
    ax.set_title("支出分类月度趋势", fontsize=16, fontweight="bold", pad=12)
    ax.legend(loc="upper left", frameon=True, facecolor=CARD, edgecolor=SAGE, fontsize=8, ncol=2)
    ax.grid(True, axis="y", linestyle="--")
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    fig.tight_layout()
    return save_chart(fig, "category_stacked.png")

def chart_avg_daily(avg_data):
    """Bar chart: average daily expense by year."""
    years = [r["year"] for r in avg_data]
    avgs = [r["avg"] for r in avg_data]

    fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.bar(years, avgs, color=ORANGE, edgecolor=BLACK, linewidth=0.5)
    ax.set_ylabel("日均支出 (元)")
    ax.set_title("各年日均支出", fontsize=16, fontweight="bold", pad=12)
    ax.grid(True, axis="y", linestyle="--")
    for bar in bars:
        h = bar.get_height()
        ax.text(bar.get_x() + bar.get_width()/2, h, f"{h:.0f}", ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    return save_chart(fig, "avg_daily.png")

# ── PDF builder ────────────────────────────────────────────────
class LedgerPDF(FPDF):
    def __init__(self):
        super().__init__(orientation="P", unit="mm", format="A4")
        # Chinese font is mandatory: every label in this report is Chinese
        if not (register_pdf_cjk(self, "CN") and register_pdf_cjk(self, "CNB")):
            raise RuntimeError("未找到中文字体，无法生成 PDF。可设置 PRIVATE_FINANCE_FONT=/path/to/font.ttf")
        self._cn_font = "CN"
        self._cnb_font = "CNB"
        self.set_auto_page_break(auto=True, margin=20)

    def header(self):
        self.set_fill_color(*hex_to_rgb(BG))
        self.rect(0, 0, 210, 297, "F")
        # Top accent bar
        self.set_fill_color(*hex_to_rgb(ORANGE))
        self.rect(0, 0, 210, 3, "F")

    def footer(self):
        self.set_y(-15)
        self.set_font(self._cn_font, "", 8)
        self.set_text_color(*hex_to_rgb("#999999"))
        self.cell(0, 10, f"第 {self.page_no()}/{{nb}} 页", align="C")

    def section_title(self, title):
        self.set_font(self._cnb_font, "", 18)
        self.set_text_color(*hex_to_rgb(BLACK))
        self.cell(0, 12, title, new_x="LMARGIN", new_y="NEXT")
        # Orange underline
        self.set_draw_color(*hex_to_rgb(ORANGE))
        self.set_line_width(0.8)
        self.line(self.l_margin, self.get_y(), self.l_margin + 40, self.get_y())
        self.ln(6)

    def kpi_card(self, label, value, x, y, w=42, h=24):
        self.set_fill_color(*hex_to_rgb(CARD))
        self.set_draw_color(*hex_to_rgb(SAGE))
        self.set_line_width(0.3)
        self.rect(x, y, w, h, "FD")
        # Label
        self.set_xy(x + 3, y + 3)
        self.set_font(self._cn_font, "", 8)
        self.set_text_color(*hex_to_rgb("#888888"))
        self.cell(w - 6, 5, label)
        # Value
        self.set_xy(x + 3, y + 10)
        self.set_font(self._cnb_font, "", 13)
        self.set_text_color(*hex_to_rgb(BLACK))
        self.cell(w - 6, 10, value)

    def add_chart(self, img_path, w=180):
        if img_path and os.path.exists(img_path):
            x = (210 - w) / 2
            self.image(img_path, x=x, w=w)
            self.ln(8)

    def table_header(self, cols, widths):
        self.set_font(self._cnb_font, "", 9)
        self.set_fill_color(*hex_to_rgb(BLACK))
        self.set_text_color(*hex_to_rgb(WHITE))
        for i, col in enumerate(cols):
            self.cell(widths[i], 8, col, border=0, fill=True, align="C")
        self.ln()

    def table_row(self, cells, widths, aligns, fill=False):
        self.set_font(self._cn_font, "", 9)
        self.set_text_color(*hex_to_rgb(BLACK))
        if fill:
            self.set_fill_color(*hex_to_rgb(CARD))
        for i, cell in enumerate(cells):
            self.cell(widths[i], 7, cell, border=0, fill=fill, align=aligns[i])
        self.ln()

def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def fmt_money(v):
    if v >= 10000:
        return f"¥{v:,.0f}"
    return f"¥{v:,.2f}"

def main():
    global REPORT_DIR, FILE_PREFIX
    parser = argparse.ArgumentParser(description="全量财务分析报告：6 张 PNG 图表 + 多页 PDF（暖色调配色）")
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    data_dir = get_data_dir(args.data_dir)
    REPORT_DIR = os.path.join(data_dir, "reports")
    FILE_PREFIX = f"full_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_"

    print("正在查询数据库...")
    try:
        conn = db_connect(get_db_path(data_dir), readonly=True)
    except FileNotFoundError as e:
        sys.exit(str(e))
    overview = fetch_overview(conn)
    if not overview["cnt"]:
        conn.close()
        sys.exit("数据库中还没有交易记录，无法生成报告。")
    monthly = fetch_monthly(conn)
    yearly = fetch_yearly(conn)
    exp_cats = fetch_expense_cats(conn)
    inc_cats = fetch_income_cats(conn)
    months_data, cat_data = fetch_category_monthly(conn, top_n=6)
    avg_daily = fetch_avg_daily_by_year(conn)
    conn.close()

    print("正在生成图表...")
    chart1 = chart_monthly_trend(monthly)
    chart2 = chart_yearly_bar(yearly)
    chart3 = chart_expense_pie(exp_cats)
    chart4 = chart_income_pie(inc_cats)
    chart5 = chart_category_stacked(months_data, cat_data)
    chart6 = chart_avg_daily(avg_daily)

    print("正在生成PDF...")
    try:
        pdf = LedgerPDF()
    except RuntimeError as e:
        sys.exit(f"{e}（PNG 图表已生成在 {REPORT_DIR}）")
    pdf.alias_nb_pages()

    # ── Page 1: Cover ──────────────────────────────────────────
    pdf.add_page()
    # Big title area
    pdf.ln(30)
    pdf.set_font(pdf._cnb_font, "", 32)
    pdf.set_text_color(*hex_to_rgb(BLACK))
    pdf.cell(0, 15, "个人财务分析报告", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font(pdf._cn_font, "", 14)
    pdf.set_text_color(*hex_to_rgb(ORANGE))
    pdf.cell(0, 10, "Personal Financial Analysis Report", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)

    # Divider
    pdf.set_draw_color(*hex_to_rgb(ORANGE))
    pdf.set_line_width(1)
    pdf.line(60, pdf.get_y(), 150, pdf.get_y())
    pdf.ln(10)

    # Date range
    pdf.set_font(pdf._cn_font, "", 11)
    pdf.set_text_color(*hex_to_rgb("#666666"))
    pdf.cell(0, 8, f"数据周期：{overview['min_d']} ~ {overview['max_d']}", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 8, f"报告生成：{datetime.date.today()}", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 8, f"交易记录：{overview['cnt']:,} 条", align="C", new_x="LMARGIN", new_y="NEXT")

    # ── Page 2: Overview KPIs + Monthly Trend ──────────────────
    pdf.add_page()
    pdf.section_title("一、收支总览")

    # KPI cards
    y0 = pdf.get_y() + 2
    net = overview["income"] - overview["expense"]
    pdf.kpi_card("总收入", fmt_money(overview["income"]), 14, y0, 44, 26)
    pdf.kpi_card("总支出", fmt_money(overview["expense"]), 62, y0, 44, 26)
    pdf.kpi_card("净结余", fmt_money(net), 110, y0, 44, 26)
    pdf.kpi_card("储蓄率", f"{net/overview['income']*100:.1f}%" if overview["income"] > 0 else "N/A", 158, y0, 44, 26)
    pdf.set_y(y0 + 32)

    pdf.section_title("月度收支趋势")
    pdf.add_chart(chart1, w=180)

    # ── Page 3: Yearly ────────────────────────────────────────
    pdf.add_page()
    pdf.section_title("二、年度对比")
    pdf.add_chart(chart2, w=175)

    # Yearly table
    pdf.ln(4)
    cols = ["年份", "收入", "支出", "净结余", "交易笔数"]
    widths = [25, 40, 40, 40, 30]
    aligns = ["C", "R", "R", "R", "C"]
    pdf.table_header(cols, widths)
    for i, r in enumerate(yearly):
        nr = r["income"] - r["expense"]
        pdf.table_row(
            [r["y"], fmt_money(r["income"]), fmt_money(r["expense"]),
             fmt_money(nr), str(r["cnt"])],
            widths, aligns, fill=(i % 2 == 0)
        )

    # ── Page 4: Expense analysis ──────────────────────────────
    pdf.add_page()
    pdf.section_title("三、支出分析")
    pdf.add_chart(chart3, w=155)

    # Expense table
    pdf.ln(2)
    cols = ["分类", "笔数", "金额", "占比", "笔均"]
    widths = [45, 25, 40, 30, 35]
    aligns = ["L", "C", "R", "C", "R"]
    pdf.table_header(cols, widths)
    total_exp = overview["expense"]
    for i, c in enumerate(exp_cats):
        pct = c["total"] / total_exp * 100 if total_exp > 0 else 0
        avg = c["total"] / c["cnt"] if c["cnt"] > 0 else 0
        pdf.table_row(
            [c["category1"], str(c["cnt"]), fmt_money(c["total"]),
             f"{pct:.1f}%", fmt_money(avg)],
            widths, aligns, fill=(i % 2 == 0)
        )

    # ── Page 5: Income ────────────────────────────────────────
    pdf.add_page()
    pdf.section_title("四、收入分析")
    pdf.add_chart(chart4, w=140)

    pdf.ln(2)
    cols = ["来源", "笔数", "金额", "占比", "笔均"]
    widths = [45, 25, 40, 30, 35]
    aligns = ["L", "C", "R", "C", "R"]
    pdf.table_header(cols, widths)
    total_inc = overview["income"]
    for i, c in enumerate(inc_cats):
        pct = c["total"] / total_inc * 100 if total_inc > 0 else 0
        avg = c["total"] / c["cnt"] if c["cnt"] > 0 else 0
        pdf.table_row(
            [c["category1"], str(c["cnt"]), fmt_money(c["total"]),
             f"{pct:.1f}%", fmt_money(avg)],
            widths, aligns, fill=(i % 2 == 0)
        )

    # ── Page 6: Category trends + daily avg ───────────────────
    pdf.add_page()
    pdf.section_title("五、分类趋势")
    pdf.add_chart(chart5, w=180)

    pdf.add_page()
    pdf.section_title("六、日均支出")
    pdf.add_chart(chart6, w=160)

    # ── Save ───────────────────────────────────────────────────
    out = os.path.join(REPORT_DIR, f"{FILE_PREFIX}finance_report.pdf")
    pdf.output(out)
    print(f"PDF 已保存: {out}（{os.path.getsize(out) / 1024:.0f} KB）")
    print(f"数据口径: {overview['min_d']} 至 {overview['max_d']}，共 {overview['cnt']} 笔；"
          "净结余 = 收入 − 支出，转账不计入。仅供个人参考。")
    print(f"\n[[as_document]] {out}")

if __name__ == "__main__":
    main()
