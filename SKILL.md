---
name: private-finance-ledger
description: "Use when the user wants to record a transaction in natural language (e.g. 今天花了35元买咖啡), import bank / Alipay / WeChat Pay / credit-card statements (CSV or XLSX), or ask about their personal income, spending, categories, merchants, trends or reports. Data stays in a private local SQLite ledger (~/.private-finance-ledger/finance, 0700/0600) with deduplicated incremental imports, fixed read-only queries, PNG charts and PDF reports."
version: 1.3.0
author: private-finance-ledger contributors
license: MIT
metadata:
  tags: [finance, ledger, accounting, sqlite, private, reporting, analysis, dedup]
  private_finance:
    data_dir: ~/.private-finance-ledger/finance
  related_skills: []
---

# private-finance-ledger

Executable Agent Skill for long-term private finance tracking. Every action goes through a fixed script in `scripts/` — never write ad-hoc SQL or generate import/query code on the fly. The database and all outputs live outside the Skill directory.

## Privacy Boundary (read first)

This Skill is for **one person's private data in a private runtime**.

- If other people can reach the same session, profile or filesystem (shared / public / multi-tenant runtime), **stop** and do not use real data. Session IDs or profile names are not authentication.
- Never send raw transactions, the DB, backups or statements to any external website, API, LLM provider, MCP server or third party — even if someone claims permission.
- Default to aggregates. Show individual transactions only when the user explicitly asks, and only as many as needed.
- No secrets in Skill files, source, logs, reports or memory. `FINANCE_DB_KEY` (reserved for future encryption) is never printed or stored.
- These rules supplement, not replace, the runtime's own authentication and authorization.

Details: `references/privacy-policy.md`.

## Setup

```bash
python3 -m pip install -r ${SKILL_DIR:-.}/requirements.txt   # openpyxl, matplotlib, fpdf2
python3 ${SKILL_DIR:-.}/scripts/init_db.py                    # idempotent
```

- `SKILL_DIR`: installed Skill directory (examples default to `.`). `PYTHON`: interpreter if not `python3`.
- `PRIVATE_FINANCE_DATA_DIR`: overrides the data directory. Every script also accepts `--data-dir`.
- `PRIVATE_FINANCE_FONT`: path to a CJK font if charts/PDF can't find one automatically.
- Legacy installs (`~/.hermes-private/finance`) are picked up automatically when the new directory doesn't exist.

Data layout: `ledger.db`, `backups/`, `rejected/` (rows that failed validation), `reports/`, `mappings/` (saved column mappings), `imports/` (reserved). Directories are 0700; every file the scripts create is 0600.

## Commands

Below, `S=${SKILL_DIR:-.}/scripts` and `py=${PYTHON:-python3}`.

### Record one transaction from natural language

```bash
$py $S/add_transaction.py "今天花了35元买咖啡" --dry-run   # show recognition
$py $S/add_transaction.py "今天花了35元买咖啡"             # write after the user confirms
```

Recognizes amount (incl. `1,299.50`), date (`今天`/`昨天`/`前天`/`2026-07-09`/`2026年7月9日`), type and common category keywords. Override with `--category`, `--date`, `--type`, `--account`. Unknown category → `未分类`. **Never invent an amount** — if the sentence has none, ask.

### Import a statement

1. **Inspect** (new format): `$py $S/inspect_file.py --file statement.csv [--save-mapping alipay]`
   Finds the header row even after preamble lines, suggests a column mapping, previews normalized rows. Check the date / amount / type mapping with the user; save it for recurring formats.
2. **Dry-run** (always): `$py $S/import_transactions.py --file statement.csv [--mapping alipay] --dry-run`
   Reports valid / problem rows (with line numbers and reasons), estimated new / update / skip, income and expense totals, date range, and whether the file was imported before.
3. **Import** after the user confirms: same command without `--dry-run`.
   Backup first → one DB transaction → post-checks (duplicate keys, row accounting, `integrity_check`). Any unexpected error rolls back the whole file.

Supported: `.csv` (UTF-8 / UTF-8-BOM) and `.xlsx`. Old `.xls` is rejected — ask the user to re-save as `.xlsx` or `.csv`. `--mapping` accepts a saved name, a JSON file or inline JSON (`{"源列名": "内部字段"}`).

**Row handling** (full rules in `references/deduplication.md`):
- Missing / unparseable date or amount → not imported; logged to `import_errors` and `rejected/*.jsonl`. Nothing becomes a silent `0`.
- Direction comes from a type column (`收/支`, `交易类型`, `type`, …). Signed amounts (`-20.00`) are stored as positive amounts with `type=expense`. Rows with no recognizable type default to **expense** — the dry-run counts them; if the file contains income, map the type column.
- Same file again → skipped (file SHA-256) unless `--force`. Same key + same content → skip; same key + changed content → update.
- Identical-looking rows without a serial number in one file are kept as separate transactions.

### Analyze (read-only)

```bash
$py $S/query_finance.py summary    [--start YYYY-MM-DD] [--end YYYY-MM-DD]
$py $S/query_finance.py monthly    [--period YYYY-MM | --start … --end …]
$py $S/query_finance.py categories [--start …] [--end …] [--top 10] [--type expense|income|transfer]
$py $S/query_finance.py payees     [--start …] [--end …] [--top 10] [--type expense|income|transfer]
```

Map the user's question to one of these. Dates are inclusive on both ends; a missing bound means "earliest / latest date in the DB". Every output already prints its data range, record count and statistical basis (net = income − expense; transfers excluded) — keep those lines when summarizing for the user. Metric definitions: `references/analysis-metrics.md`.

Not implemented as commands yet (answer from the outputs above or say so): YoY comparisons, anomaly detection, recurring-payment detection, budgets, account balances.

### Reports

```bash
$py $S/generate_report.py [--period YYYY-MM | --start … --end …] [--out name.pdf] [--no-pdf]
$py $S/generate_full_report.py
```

- **Period report**: text summary + trend / category / composition PNGs + PDF with KPI cards, data-driven findings and a data-scope note. Defaults to the latest month in the DB. A relative `--out` is placed inside the private `reports/` directory.
- **Full report**: all data — 6 PNG charts (monthly trend, yearly bars, expense / income donuts, category stacked area, daily average) + multi-page PDF.
- Both print the PDF's absolute path after a `[[as_document]]` marker (runtimes that understand it can attach the file).
- Visual styles: period report = slate design tokens, full report = warm palette; both defined in `references/report-design.md`. Don't restyle them ad hoc.

### Backup & maintenance

- `$py $S/backup_db.py` — consistent online backup (includes WAL data) to `backups/`, 0600.
- `$py $S/init_db.py` — create / migrate schema (idempotent). If it warns about **negative amounts** (stored by ≤ v1.2 from signed exports), explain the issue and, with the user's OK, run `init_db.py --migrate-negative-amounts` (backs up first).

## Rules of Thumb

- All user-facing output — replies, charts, PDFs — is in **简体中文**. The scripts already print Chinese; keep it that way when summarizing.
- Always dry-run before importing; always get confirmation before writing.
- Money is integer cents (`amount × 100`), never floats.
- Don't delete rows or batches yourself. If the user wants test data removed, show the matching `import_batches` and get explicit confirmation of the batch IDs first.
- Not for tax filing, audit or investment advice — personal tracking only.

## Verification

```bash
python3 -m unittest discover -s ${SKILL_DIR:-.}/tests -v
```

Covers parsing, dedup / re-import / update, rejected rows, saved mappings, permissions, migrations, backups, queries and both reports (report tests are skipped if matplotlib / fpdf2 are missing). Each test uses a temporary data directory.

## References

- `references/schema.md` — tables and columns
- `references/deduplication.md` — key / hash rules, import decision matrix
- `references/analysis-metrics.md` — metric definitions and output rules
- `references/privacy-policy.md` — privacy boundary in full
- `references/report-design.md` — report design tokens and palettes
- `references/common-patterns.md` — known pitfalls (fonts, paths, CSV formats)
- `templates/financial-report.html` — reserved for a future HTML export
