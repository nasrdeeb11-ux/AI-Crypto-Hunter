# Paper ledger migration (staged; not enabled at runtime)

The bot continues using its existing SQLite ledger. This tool is a separate,
manual migration utility and is not imported by the bot or run at startup.

1. Obtain a consistent SQLite snapshot using `PaperEngine.backup_database()`.
   Never copy a live SQLite main file directly while WAL is active.
2. Store the snapshot in a controlled, access-restricted location. Do not commit
   it to GitHub, upload it to a public artifact, or paste database contents into chat.
3. Run `python paper_ledger_migration.py --snapshot /secure/path/paper.snapshot.db`
   for a read-only dry run. Review the SHA-256, integrity result and table counts.
4. Only after a separately verified backup and an approved migration window, set
   `DATABASE_URL` in the runtime environment and run with `--apply`.
5. The script creates isolated `paper_*` tables, refuses to overwrite any
   non-empty destination table, copies all five ledger tables in one PostgreSQL
   transaction, preserves row IDs, and verifies row counts. The original SQLite
   file is never modified or deleted.

**Important:** this does not switch the live trading engine to PostgreSQL.
Do not remove SQLite or change the runtime DB path until a separate adapter,
parity tests, restore tests, and explicit cutover are completed. Existing
liquidity-history tables are untouched.
