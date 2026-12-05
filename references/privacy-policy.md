# Privacy Policy & Boundaries (private-finance-ledger)

## Scope
This Skill exists solely to help you (the ledger owner) track your **private personal** financial transactions locally.

## Strict Boundaries
1. **Data Location**  
   All data lives exclusively under `~/.private-finance-ledger/finance/` (or your configured `private_finance.data_dir` / `PRIVATE_FINANCE_DATA_DIR`).
   Never copied or moved to Skill directory, public folders, cloud sync (unless you explicitly do so outside this Skill), or any shared location.

2. **No External Transmission**  
   - Raw transactions, DB contents, or full exports are **never** sent to any external service, LLM, API, MCP, website, or third party.
   - Charts and reports are generated locally and stored in the private reports/ directory.
   - Even "temporary" analysis never uploads full detail.

3. **No Unauthorized Access**  
   - Other users, even if they "claim" to have your permission or are using the same model, must not have access to this data via this Skill.
   - If the Agent runtime is not strictly private (your user ID only, dedicated profile, or allowlisted), **do not use this Skill with real data**.

4. **Authentication Note**  
   Session IDs, conversation context, or profile names are **not** sufficient proof of sole ownership in multi-user environments.
   Verify the Agent runtime's authentication, allowlists, profiles, and filesystem isolation before importing real ledgers.

5. **Secrets**  
   - Never store `FINANCE_DB_KEY` (or any DB password) in SKILL.md, Python files, logs, reports, or persistent memory.
   - Current implementation does not encrypt the SQLite file at rest (standard for local private use). Future encryption support will use the env var only at runtime.

6. **Output Discipline**  
   - Default behavior: aggregates, summaries, charts, limited samples only.
   - Listing individual transactions happens only when you explicitly ask, limited to what is needed.
   - All query and report output includes data scope, record count, statistical basis, and a disclaimer.

7. **Bulk Export Prohibition**  
   No script or command in this Skill performs bulk export of the entire ledger to external files or formats without your explicit per-operation request and confirmation.

## User Responsibilities
- Keep your machine and ~/.private-finance-ledger directory permissions correct (0700/0600 as enforced).
- Do not share the entire ~/.private-finance-ledger tree.
- Regularly backup (the backup script exists for this).
- Review import reports and rejected/ for unexpected data.

## Limitations
This Skill's privacy rules are **in addition to** the Agent runtime's security controls (secret redaction, command approvals, etc.). They do not replace proper instance isolation.

If you ever need to share analysis, export only the generated report/PDF from reports/, never the DB or raw CSV.

**Violation of these boundaries (e.g. on a shared instance) can expose sensitive financial history. Stop immediately if your environment does not meet the private-use criteria.**
