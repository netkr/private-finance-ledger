# private-finance-ledger

私有记账数据管理工具 — 面向通用 Agent 的本地 Skill。

所有财务数据完全本地化存储，不经过任何外部服务。支持自然语言记账、CSV/XLSX 导入、去重、多维度分析、可视化报告生成。

## 作为通用 Agent Skill 使用

将本目录安装到你所使用的 Agent runtime 的 Skill 目录即可。Agent 可将一句自然语言记账请求映射到固定脚本，或调用固定查询脚本进行统计。若 runtime 提供 `SKILL_DIR` 环境变量，可用它指定本目录；数据目录可通过 `PRIVATE_FINANCE_DATA_DIR` 覆盖。Skill 本身不依赖特定 Agent 平台。

## 快速开始

### 依赖

```bash
python3 -m pip install -r requirements.txt   # openpyxl / matplotlib / fpdf2
```

已在 Python 3.15、openpyxl 3.1.5、matplotlib 3.11.2、fpdf2 2.9.0 上验证。

### 初始化数据库

```bash
python3 scripts/init_db.py
```

默认数据目录为 `~/.private-finance-ledger/finance/`。如需指定其他本地目录：

```bash
export PRIVATE_FINANCE_DATA_DIR="$HOME/my-private-ledger"
```

### 自然语言记账

```bash
# 先预览关键词识别结果，不写入数据库
python3 scripts/add_transaction.py "今天花了35元买咖啡" --dry-run

# 确认后写入本地数据库
python3 scripts/add_transaction.py "今天花了35元买咖啡"
```

脚本会识别金额、日期、收支方向和常见分类关键词：

| 识别项 | 示例 |
|---|---|
| 日期 | 今天、昨天、前天、`2026-07-09`、`2026年7月9日` |
| 收支 | 工资 / 报销 / 退款 → 收入；转账 / 还款 → 转账；其余默认支出 |
| 分类 | 咖啡 / 外卖 → 餐饮；打车 / 地铁 → 交通；房租 / 水电 → 居住；医院 / 药店 → 医疗 |

不确定的分类会记为“未分类”，不会猜测金额。可手动覆盖识别结果：

```bash
python3 scripts/add_transaction.py "昨天买了礼物68元" \
  --category 人情往来 --date 2026-07-10 --type expense
```

### 导入数据

```bash
# 新格式先检查表头与列映射；固定格式可保存映射以便复用
python3 scripts/inspect_file.py --file your_data.csv --save-mapping mybank

# 先 dry-run：会列出问题行（行号 + 原因）、预计新增/更新/跳过、收支合计
python3 scripts/import_transactions.py --file your_data.csv --mapping mybank --dry-run

# 确认无误后导入（自动备份，单事务，失败整体回滚）
python3 scripts/import_transactions.py --file your_data.csv --mapping mybank
```

- 支持 `.csv`（UTF-8 / UTF-8 BOM）和 `.xlsx`；旧版 `.xls` 请先另存为 `.xlsx` 或 `.csv`。
- 日期或金额无法识别的行不会入库，会写入 `import_errors` 表和 `rejected/` 目录，不会被静默记成 0。
- 带符号金额（如支付宝的 `-20.00`）按绝对值存储并记为支出；没有收支类型列的行默认按支出处理，dry-run 会提示行数。

### 查询数据

```bash
python3 scripts/query_finance.py summary --start 2026-01-01 --end 2026-06-30
python3 scripts/query_finance.py monthly --period 2026-06
python3 scripts/query_finance.py categories --start 2026-01-01 --end 2026-06-30 --top 10
```

### 生成报告

```bash
# 期间报告（默认取数据库中最新月份）
python3 scripts/generate_report.py --period 2026-06

# 全量报告（全部数据，6 张图 + 多页 PDF）
python3 scripts/generate_full_report.py
```

报告默认输出到 `~/.private-finance-ledger/finance/reports/`（文件权限 0600）。图表与 PDF 会自动查找系统中文字体；找不到时可设置 `PRIVATE_FINANCE_FONT=/path/to/font.ttf`。

### 运行测试

```bash
python3 -m unittest discover -s tests -v
```

测试只使用临时目录，不会触碰你的真实账本。

## 功能

- **自然语言记账**：从一句话识别金额、日期、收支类型和分类关键词，再写入本地账本
- **数据导入**：支持 CSV/XLSX，自动识别表头位置，自动去重（transaction_key + content_hash + file hash），问题行可追溯
- **数据查询**：综合概览、月度汇总、分类排行、收付款方排行，均为只读固定查询，输出附带数据口径
- **报告生成**：月度/年度收支趋势、分类占比、日均支出等；“主要发现”全部由数据计算得出
- **隐私保护**：数据默认存储于 `~/.private-finance-ledger/finance/`，目录权限 0700，数据库文件 0600

已有旧版本数据时，程序会兼容读取旧目录；也可以通过 `PRIVATE_FINANCE_DATA_DIR` 指定任意本地目录。自然语言原句仅存储在本地交易备注中，不会发送到外部服务。

## CSV 格式支持

脚本自动识别以下中文列名：

| 列名 | 说明 | 示例 |
|------|------|------|
| 日期 | 交易日期（可含时间） | 2024-01-15 12:30 |
| 交易类型 | 收支类型 | 支出 / 收入 |
| 一级分类 | 主分类 | 餐饮食品 |
| 二级分类 | 子分类 | 正餐 |
| 账户 | 账户名 | 本地账户 |
| 金额 | 交易金额 | 50.00 |
| 备注 | 描述信息 | 午餐：牛肉面 |

其他格式（如支付宝导出：`交易时间,交易对方,商品说明,收/支,金额,交易单号`，前面带若干说明行）可用 `inspect_file.py` 自动识别表头并生成映射。

## 数据目录结构

```
~/.private-finance-ledger/finance/
├── ledger.db          # SQLite 数据库
├── imports/           # 预留
├── backups/           # 自动备份（导入前自动创建）
├── rejected/          # 未通过校验的行（JSONL）
├── reports/           # 生成的报告
└── mappings/          # 列映射配置
```

## 报告样式

期间报告（`generate_report.py`）使用深石板色设计 token，详见 `references/report-design.md`。

全量报告（`generate_full_report.py`）采用暖色调设计，配色方案：

| 名称 | 色值 | 用途 |
|------|------|------|
| 主背景 | #EFEAE0 | 页面背景 |
| 浅卡片 | #E5DFD2 | 卡片/表格底色 |
| 强调黑 | #1A1A1A | 主文字 |
| 标志橙 | #CD6F47 | 强调/支出 |
| 鼠尾草 | #BDCEC0 | 辅助色 |
| 深鼠尾草 | #6B8A6F | 收入/正向 |

## 从 1.2 升级

- 旧版本会把带符号的金额（如 `-20.00`）原样存成负数，导致支出合计偏小、报告无法生成。运行 `python3 scripts/init_db.py` 会检测并提示；确认后执行 `python3 scripts/init_db.py --migrate-negative-amounts`（会先自动备份）修正。
- 合法数据行的去重键与旧版本保持一致，可以继续增量导入。
- `query_finance.py categories` 现在默认只统计支出（可用 `--type income` 查看收入），不再把收入混在“支出明细”里。

## License

MIT
