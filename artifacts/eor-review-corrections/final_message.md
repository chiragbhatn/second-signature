The register check is fixed. The range `5.8.3.1-5.8.3.4` is now four separate rows, one for each sub-clause, and the PDF-cap row cites `12-3.5.1`, which FC 1-300-09N contains. I rebuilt `output/submission.zip` with its seven top-level files, and every clause number in the register now appears in its source text.

**Deliverables** (`/filesystem/dc_structural__eor_revision__blind/output/submission.zip`):
- `disposition_register.csv`: 34 rows, 14 columns each.
- `sheet_index.csv`: BP-2 has 8 sheets, BP-3 has 9, with added designators S-202, M-503, A-103 and M-502.
- `revision_log.csv`: an entry for each re-issued sheet.
- `issue_plan.csv`: one bundle per package.
- `continuation_sheet.md`: BP-2 Amendment 0003.
- `design_basis.md`: the JSON block parses.
- `constraint_register.xlsx`: 24 rows.

**Key decisions and numbers**
- **BP-2:** AMENDMENT, change `0003`. Production is 10 days; the 15-day backcheck deadline is 13 Sep 2026; extension is 0 USD. Ledger total **$43,782.50**.
- **BP-3:** PRE_ADVERTISEMENT_REISSUE, no change number. The 30-day backcheck start (ER 415-1-11 para 6g) rules out amending after advertisement. Production is 11 days; extension is 0 USD. Ledger total **$45,750.74**. The advertisement date is 9 Nov 2026, from the CO memo, not the schedule export.
- **Void markups:** EOR-2-017, EOR-2-021, EOR-2-027, EOR-3-012, EOR-3-022.
- **Non-concurrences:** ten preferential comments.

**Still open before hand-in**
- The revision-graphics layers are not resolved, so `revision_layers` is empty. The precedence clause in the two graphics standards is unread.
- The title-block sealing check is not done, so `title_block_defects` is empty and unverified.
- The overflow option is set to NONE. The Revision (Issue) block row capacity is unchecked.
- The one-bundle assumption depends on the 50 MB / 50-sheet cap.