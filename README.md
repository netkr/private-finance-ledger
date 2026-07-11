# private-finance-ledger

私有记账数据管理工具 — 基于 Hermes Agent Skill 架构。

所有财务数据完全本地化存储，不经过任何外部服务。支持 CSV/XLSX 导入、去重、多维度分析、可视化报告生成。

## 功能

- **数据导入**：支持 CSV/XLSX/XLS 格式，自动去重（transaction_key + content_hash + file hash）
- **数据查询**：按日期范围、分类、类型等条件查询交易记录
- **报告生成**：自动分析月度/年度收支趋势、分类占比、日均支出等
- **隐私保护**：数据存储于 `~/.hermes-private/finance/`，目录权限 0700，数据库文件 0600

## 快速开始

### 依赖

```bash
pip install fpdf2 matplotlib openpyxl
```

### 初始化数据库

```bash
python scripts/init_db.py
```

### 导入数据

```bash
# 先 dry-run 检查
python scripts/import_transactions.py --file your_data.csv --dry-run

# 确认无误后导入
python scripts/import_transactions.py --file your_data.csv
```

### 查询数据

```bash
python scripts/query_finance.py --period month
python scripts/query_finance.py --range 2026-01-01 2026-06-30
```

### 生成报告

```bash
python scripts/generate_full_report.py
```

报告默认输出到 `~/.hermes-private/finance/reports/`。

## CSV 格式支持

脚本自动识别以下中文列名：

| 列名 | 说明 | 示例 |
|------|------|------|
| 日期 | 交易日期时间 | 2024-01-15 12:30 |
| 交易类型 | 收支类型 | 支出 / 收入 |
| 一级分类 | 主分类 | 餐饮食品 |
| 二级分类 | 子分类 | 正餐早午晚餐 |
| 账户 | 账户名 | 本地账户 |
| 金额 | 交易金额 | 50.00 |
| 备注 | 描述信息 | 修马桶 |

## 数据目录结构

```
~/.hermes-private/finance/
├── ledger.db          # SQLite 数据库
├── imports/           # 已导入文件存档
├── backups/           # 自动备份
├── rejected/          # 导入失败记录
├── reports/           # 生成的报告
└── mappings/          # 列映射配置
```

## 报告样式

报告采用暖色调设计，配色方案：

| 名称 | 色值 | 用途 |
|------|------|------|
| 主背景 | #EFEAE0 | 页面背景 |
| 浅卡片 | #E5DFD2 | 卡片/表格底色 |
| 强调黑 | #1A1A1A | 主文字 |
| 标志橙 | #CD6F47 | 强调/支出 |
| 鼠尾草 | #BDCEC0 | 辅助色 |
| 深鼠尾草 | #6B8A6F | 收入/正向 |

## 作为 Hermes Skill 使用

将本目录复制到 `~/.hermes/skills/productivity/private-finance-ledger/` 即可作为 Hermes Agent 的 Skill 使用。Agent 会自动识别并加载。

## License

MIT
