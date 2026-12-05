# Common Pitfalls & Patterns (private-finance-ledger)

## Shell Path Expansion
`~` does NOT expand inside quotes in bash/zsh. Use `$HOME` in shell; Python scripts use `os.path.expanduser()`.
```bash
# BAD — ~ stays literal inside quotes
DATA_DIR="~/.private-finance-ledger/finance"
ls "$DATA_DIR"  # No such file or directory

# GOOD
DATA_DIR="${PRIVATE_FINANCE_DATA_DIR:-$HOME/.private-finance-ledger/finance}"
ls "$DATA_DIR"
```

## Known Pitfalls & Workarounds (Session-Discovered)

### Test Data Cleanup
Deduplication only prevents re-importing the same file. Test data imported before real data **remains in the database** alongside real data. After verifying the import pipeline with test data, clean up before importing real data:
```python
conn.execute("DELETE FROM transactions WHERE source_batch_id IN (1,2)")  # test batches
conn.execute("DELETE FROM import_batches WHERE id IN (1,2)")
conn.commit()
```
Check `import_batches` table to identify test batch IDs first: `SELECT id, file_name, rows_inserted FROM import_batches`. This deletes data: show the batches to the user and get explicit confirmation of the IDs, and run `backup_db.py` first. Better: point `PRIVATE_FINANCE_DATA_DIR` at a throwaway directory for tests so real and test data never mix.

## CJK Fonts (handled by `scripts/fonts.py`)
Both report scripts call `fonts.setup_matplotlib_cjk()` / `fonts.register_pdf_cjk()`. Lookup order: `PRIVATE_FINANCE_FONT` → Arial Unicode / PingFang (incl. the AssetsV2 location, found by glob) / Hiragino on macOS → Noto CJK / WenQuanYi on Linux → Microsoft YaHei / SimHei on Windows. If nothing is found a warning is printed; the PDF step is skipped (period report) or fails with a clear message (full report) instead of producing boxes or garbled text.

Lessons that led to this module:
- matplotlib only sees a font file after `fontManager.addfont(path)`; then put its family name first in `rcParams["font.sans-serif"]`.
- fpdf2 needs a Unicode font via `add_font(family, "", path)`. `uni=True` was removed in fpdf2 2.9 (TypeError). Register one style and simulate emphasis with size, or `set_font(family, "B")` fails with "Undefined font".
- fpdf2 `set_fill_color` / `set_text_color` take 0–255 integers. Passing 0–1 floats silently renders everything near-black.
- `cell(ln=True)` is deprecated; use `new_x="LMARGIN", new_y="NEXT"`.

## YAML Frontmatter Quoting
If the `description` field contains colons, hyphens, or YAML-special chars, wrap in double quotes:
```yaml
description: "Use when X: does Y via Z."
```
Unquoted `description: Use when X: Y - Z` causes `mapping values are not allowed here` parse errors.

## CSV Type Column
Without a recognizable type column (`type`, `收/支`, `收支`, `交易类型`, `方向`, `类型`) rows default to `expense` (negative amounts are always expense). The dry-run prints how many rows were defaulted — if the file contains income, map its type column with `--mapping`.

## Common CSV Formats (已适配)
**格式A — 支付宝/微信标准导出:** `日期,交易类型,一级分类,二级分类,账户,金额,备注`
- `日期` 含时间: `"2024-01-15 12:30"` → 自动拆分为 `transaction_date` + `transaction_time`
- `交易类型`: `支出`→expense, `收入`→income
- `一级分类`→category1, `二级分类`→category2
- `账户`→account_name, `金额`→amount (to cents), `备注`→description
- `normalize_row()` in `common.py` handles these mappings automatically without explicit `--mapping`.

**格式B — 支付宝/银行导出（带说明行）:** `交易时间,交易对方,商品说明,收/支,金额,交易单号,...`
- 表头前的说明行会被自动跳过（在前 30 行内找表头）。
- 用 `inspect_file.py --file x.csv --save-mapping alipay` 生成并保存映射，导入时 `--mapping alipay`。
- `收/支` 为“不计收支”的行记为 `transfer`。

## SQLite Integer Money
Always store as integer cents. `35.50 CNY` → `3550` in the `amount` column. Convert on import, convert back on display (`amount / 100.0`). This avoids floating-point rounding errors in aggregates.
