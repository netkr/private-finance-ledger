# Analysis Metrics & Procedures (private-finance-ledger)

## General Rules for All Outputs
Every analysis or report **must** include:
- Data time range (start – end date)
- Number of records considered
- Explicit handling of transfers and refunds (typically excluded from net cashflow and "spend" totals unless specified)
- Statistical basis / filters applied
- Disclaimer: "Personal tracking data only. Not professional financial, tax, or audit advice."

## Implementation Status
Implemented as fixed commands (`query_finance.py`, report scripts): income / expense / net / transfers per range and per month, category ranking with share, payee ranking, monthly & yearly trends, daily average, largest single expense and month-over-month change (period report findings).

Not implemented yet (definitions below are the intended semantics): YoY, statistical anomalies, recurring detection, per-account balances, budgets. Don't present these as computed results.

## Core Metrics

### Income / Expense / Net
- Sum of amount (cents) where type='income' vs 'expense'
- Net cashflow = income_cents - expense_cents (usually excludes transfers)
- Period: monthly (strftime %Y-%m), quarterly, annual

### Category Breakdown
- Group by category1 (primary), optionally category2
- Absolute and % of total spend (or of expense only)
- Top N categories by amount

### Merchant / Payee Ranking
- Group by payee, sum amount, count
- Top N for expense or income

### Trends
- Monthly series for income, expense, net
- MoM or YoY % change (requires at least two periods)

### Anomalies / Large Transactions
- Transactions where amount > (mean + 2*std) or above a fixed threshold (e.g. 10000 cents)
- Or top 5 largest in period

### Recurring / Frequent
- Payees or category with high transaction count in period (heuristic)

### Cashflow & Account
- If account data present: per-account net
- Simple running total if date-sorted

### Basic Budget
- If categories tagged as "fixed" (rent, salary, insurance) vs "variable"
- Heuristic or user-provided tags (future)

## Query Implementation Notes
- All via fixed functions in query_finance.py (no user SQL)
- Read-only connections preferred for analysis
- Use aggregates (SUM, COUNT, AVG) to minimize data movement
- Date filters are inclusive: `transaction_date BETWEEN start AND end`
- Exclude type='transfer' for most "spend" views (configurable)

## Example Disclaimers (auto-included)
"Analysis based on 142 records from 2026-06-01 to 2026-06-30.
Transfers and refunds excluded from net cashflow.
All figures in CNY (cents). Personal use only."

## What Is NOT Provided
- Tax calculations, official statements, reconciliation to bank, investment performance, or compliance reports.
- Any guarantee of completeness (depends on what you imported).

See query_finance.py for current implemented views and extend safely.
