# Common Pitfalls & Patterns (private-finance-ledger)

## Shell Path Expansion
`~` does NOT expand inside double-quoted variables in bash. Use `$HOME` or explicit paths.
```bash
# BAD — ~ stays literal
DATA_DIR="${PRIVATE_FINANCE_DATA_DIR:-$HOME/.private-finance-ledger/finance}"
ls "$DATA_DIR"  # File not found!

# GOOD
DATA_DIR="${PRIVATE_FINANCE_DATA_DIR:-$HOME/.private-finance-ledger/finance}"
ls "$DATA_DIR"  # works
```
Python `os.path.expanduser("~")` handles it correctly.

## Known Pitfalls & Workarounds (Session-Discovered)

### Test Data Cleanup
Deduplication only prevents re-importing the same file. Test data imported before real data **remains in the database** alongside real data. After verifying the import pipeline with test data, clean up before importing real data:
```python
conn.execute("DELETE FROM transactions WHERE source_batch_id IN (1,2)")  # test batches
conn.execute("DELETE FROM import_batches WHERE id IN (1,2)")
conn.commit()
```
Check `import_batches` table to identify test batch IDs first: `SELECT id, file_name, rows_inserted FROM import_batches`.

### macOS Font Paths for matplotlib (Actual Locations)
PingFang.ttc is NOT at `/System/Library/Fonts/PingFang.ttc` on modern macOS. Actual paths:
- PingFang: `/System/Library/AssetsV2/com_apple_MobileAsset_Font8/86ba2c91f017a3749571a82f2c6d890ac7ffb2fb.asset/AssetData/PingFang.ttc`
- Arial Unicode: `/System/Library/Fonts/Supplemental/Arial Unicode.ttf`
- Hiragino Sans GB: `/System/Library/Fonts/Hiragino Sans GB.ttc`

Must call `fontManager.addfont(path)` before setting `rcParams["font.sans-serif"]`. Setting `rcParams["font.family"]` directly to a font name from `FontProperties(fname=...)` does NOT work — matplotlib falls back to DejaVu Sans silently.

### matplotlib `font.sans-serif` vs `font.family`
Use `rcParams["font.sans-serif"]` (list) NOT `rcParams["font.family"]` (single string) for CJK fonts. The family approach silently fails to render CJK glyphs.

## matplotlib CJK on macOS
Default `DejaVu Sans` lacks CJK glyphs. Charts render but Chinese labels show as empty boxes.
Fix at top of script before any plotting:
```python
import matplotlib
matplotlib.use("Agg")  # non-interactive
import matplotlib.pyplot as plt
from matplotlib.font_manager import fontManager

# Register CJK font (check actual path exists first!)
font_path = "/System/Library/AssetsV2/com_apple_MobileAsset_Font8/86ba2c91f017a3749571a82f2c6d890ac7ffb2fb.asset/AssetData/PingFang.ttc"
fontManager.addfont(font_path)

plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Arial Unicode MS', 'SimHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False  # prevents minus sign issues
```
This must run before `plt.figure()`. Once per process is enough. Do NOT use `rcParams["font.family"]` — it silently fails for CJK.

## fpdf2 Chinese Font Loading
Built-in Helvetica cannot render CJK. Must load a TTF font:
```python
from fpdf import FPDF
pdf = FPDF()
font_path = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"  # macOS
pdf.add_font("CN", "", font_path)  # uni=True deprecated, omit it
pdf.set_font("CN", "", 16)  # use instead of Helvetica
```
- TTC bundles (PingFang.ttc) may not work with fpdf2; prefer standalone TTF.
- Linux: install `fonts-noto-cjk` and use `NotoSansCJK-Regular.ttc`.
- Windows: `C:\Windows\Fonts\msyh.ttc` (Microsoft YaHei).
- If font file missing: fallback to Helvetica (English only) + warning.

## fpdf2 Deprecations (v2.8+)
```python
# OLD — generates DeprecationWarning
pdf.cell(0, 10, "text", ln=True)

# NEW
from fpdf.enums import XPos, YPos
pdf.cell(0, 10, "text", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
```

## fpdf2 API Differences
- `rounded_rect()` does NOT exist in fpdf22.8.7. Use `pdf.rect()` instead.
- `add_font("name", "B", path, uni=True)` — `uni=True` is deprecated since v2.5.1. Omit it; fpdf2 auto-detects Unicode TTF.
- TTC bundles may not work with fpdf2 `add_font()`. Prefer standalone TTF files.

## YAML Frontmatter Quoting
If the `description` field contains colons, hyphens, or YAML-special chars, wrap in double quotes:
```yaml
description: "Use when X: does Y via Z."
```
Unquoted `description: Use when X: Y - Z` causes `mapping values are not allowed here` parse errors.

## CSV Type Column
Import scripts default to `expense` when no `type`/`收支` column is found. Always include an explicit `type` column with values `income`, `expense`, or `transfer` in test CSVs and real imports.

## Common CSV Formats (已适配)
**格式A — 支付宝/微信标准导出:** `日期,交易类型,一级分类,二级分类,账户,金额,备注`
- `日期` 含时间: `"2024-01-15 12:30"` → 自动拆分为 `transaction_date` + `transaction_time`
- `交易类型`: `支出`→expense, `收入`→income
- `一级分类`→category1, `二级分类`→category2
- `账户`→account_name, `金额`→amount (to cents), `备注`→description
- `normalize_row()` in `common.py` handles these mappings automatically without explicit `--mapping`.

**格式B — 银行导出:** `交易时间,交易类型,收/支,金额(元),商品,交易对方,卡号,当前状态`
- 需要 `--mapping` 参数指定列映射。

## SQLite Integer Money
Always store as integer cents. `35.50 CNY` → `3550` in the `amount` column. Convert on import, convert back on display (`amount / 100.0`). This avoids floating-point rounding errors in aggregates.
