# URY Branch Approval & Backdated Control — Defect Report

Audit date: 2026-12-03  
Site: `uryv16.localhost`  
Branch: `URY`  
Application branch: `feature/approval-control-system-v16`

## 1. Status summary

Two implementation/documentation defects were corrected and browser-verified. Two test-fixture defects were also corrected. One business-rule conflict remains open. No production period-filter change was retained.

Final integration result: **107 tests ran, OK** on `g1v16.localhost`.

Browser acceptance: **78 PASS, 1 FAIL, 0 PARTIAL, 1 NOT TESTED, 2 BLOCKED — 82 scenarios**.

## 2. Fixed defects

### DEF-PH-01 — Native Last Purchase Rate refresh falsely invalidated price-hike approvals

- **Feature:** Purchase Price Hike / Purchase Order submission.
- **Reproduction:**
  1. Create and approve several controlled POs.
  2. Submit another PO for the same Item, changing ERPNext's current Last Purchase Rate.
  3. Submit the earlier approved draft without changing its purchase rate, quantity or total.
- **Expected:** The existing approval remains valid because the approved business values did not change.
- **Actual before fix:** `Purchase Price approval is required for Purchase Order ...`. `PUR-ORD-2026-00139`, `00142`, `00145`, `00148`, and `00151` were Approved but could not submit.
- **Root cause:** ERPNext refreshes the read-only `Purchase Order Item.last_purchase_rate` during native `validate`. URY included this derived value in `document_hash`, so it looked like a user edit. The approval was invalidated during `validate`, before `before_submit` checked it.
- **Evidence from rolled-back simulation:** GB changed from 116 to 119.49 and GAR from 51 to 53.05 while purchase `rate` stayed 131.01 and 56.11 respectively. Status changed natively from Draft to To Receive and Bill; the native rate refresh was the only approval-relevant derived change.
- **Exact file/function:** `ury/ury/approval/service.py::document_hash`.
- **Fix:** Added `_restore_native_purchase_rates`. For existing PO/PR/PI records, the hash uses the stored value of native child `last_purchase_rate`. Actual rates, quantities, totals, Branch, currencies and URY price snapshots remain hashed. No budget, payment or expense behavior was changed.
- **Regression test:** `test_native_last_purchase_rate_refresh_preserves_price_approval` failed before the fix and passed afterward.
- **Browser verification:** All five previously blocked POs submitted with their original Finance Head approvals. `PUR-ORD-2026-00156` passed Finance-only routing and Manager denial. `PUR-ORD-2026-00158` still required independent price-hike and total approvals before submission.
- **Status:** PASS.

### DEF-DOC-01 — Expense help text described obsolete sequential routing

- **Feature:** Expense Approval configuration.
- **Reproduction:** Open Branch/Expense Approval Level descriptions and compare them with an over-budget advance.
- **Expected:** Help text says within-budget uses Level 1 and over-budget uses final configured level only.
- **Actual before fix:** Text said over-budget expenses use every level/all levels in sequence, while code and settled business behavior route directly to final Level 2.
- **Root cause:** Descriptions were not updated when expense routing changed to final-level-only.
- **Exact files:** `ury/ury/approval/setup.py`, `ury/ury/doctype/ury_approval_level/ury_approval_level.json`, `ury/ury/doctype/ury_expense_approval_level/ury_expense_approval_level.json`.
- **Fix:** Updated descriptions only; no threshold, role, reservation or routing code changed. Applied live migration and `create_approval_custom_fields`.
- **Regression test:** `test_approval_level_description_explains_authority_and_routing` now asserts `final configured level only` in both descriptions.
- **Browser evidence:** `HR-EAD-2026-00054` had ₹0 remaining and routed directly to Finance Head; no URY Manager step was included.
- **Status:** PASS.

### TEST-BD-01 — Backdated tests used non-first-of-month fixture dates

- **Feature:** Backdated test reliability, not production behavior.
- **Reproduction:** Run the suite on 3 December. The old fixture used 3 November/3 October rather than the first day.
- **Actual before fix:** `test_finalized_period_respects_exact_lock_day_boundary` compared period start 1 November with fixture 3 November. The older-period fixture also fell outside its intended period after investigation.
- **Root cause:** `getdate(add_months(nowdate(), -1))` preserved the current day instead of using `get_first_day`.
- **Exact file:** `ury/ury/approval/test_approval_controls.py`.
- **Fix:** Use first-of-month dates for previous/older periods. Kept the production lock-day calculation unchanged.
- **Regression:** `test_finalized_period_respects_exact_lock_day_boundary`, `test_locked_period_requires_approval_and_alert`, and `test_rejected_backdated_journal_entry_cannot_submit` pass.
- **Status:** PASS.

### TEST-ITEM-01 — Reused Item fixtures could duplicate approval levels

- **Feature:** Purchase approval test fixtures.
- **Reproduction:** Run the full suite repeatedly on a long-lived test site.
- **Actual before fix:** One run failed with `Duplicate Item price approval level 1` because the factory returned an existing Item that already had two rows and the helper appended two more.
- **Root cause:** `_price_control_item` did not clear `custom_ury_price_approval_limits` before adding its fixture rows.
- **Exact file/function:** `ury/ury/approval/test_approval_controls.py::_price_control_item`.
- **Fix:** Clear the child table before appending the two intended levels.
- **Regression:** Full 107-test suite passed after the correction.
- **Status:** PASS.

## 3. Open business-rule conflict

### OPEN-SELF-01 — Within-budget URY Manager self-approval conflicts with blanket GEN-02

- **Feature:** Expense Approval / security.
- **Reproduction:**
  1. Keep Allow Requester Self Approval disabled.
  2. As `ury.manager@ury.local`, create an Employee Advance within available Budget at Level 1.
  3. Attempt to approve the expense request as the same URY Manager.
- **Expected in this task:** GEN-02 says URY Manager cannot self-approve when acting as requester.
- **Actual:** Existing explicit exception allows the within-budget Level 1 Employee Advance self-approval. Finance Head still independently approves Payment.
- **Root cause:** `ury/ury/approval/service.py::_is_within_budget_manager_self_approval` intentionally returns true for a single-level Employee Advance when every detail has `amount <= available` and the role is URY Manager.
- **Browser evidence:** `HR-EAD-2026-00059`, expense request `URY-APR-02591`, submitted after Manager expense self-approval and Finance payment approval.
- **Counter-evidence:** General Bank self-approval was correctly denied for URY Manager `ACC-PAY-2026-00146` and Finance Head `ACC-PAY-2026-00147`. Over-budget self-approval remains blocked by the same service logic.
- **Why no fix was applied:** The earlier business requirement and automated test `test_ury_manager_can_approve_own_advance_within_budget` explicitly expect this exception. Removing it would silently change a settled rule.
- **Required decision:** Retain the documented exception, or explicitly change the business rule and update service/tests/manual documentation. Do not mark GEN-02 fully passed until that decision is made.
- **Status:** FAIL against blanket GEN-02; unchanged pending decision.

## 4. Configuration/time limitations, not application defects

### PUR-02 — No current Level 1 purchase destination

Current Level 1 ₹500 handles totals up to ₹500 without an approval request. Above ₹500 routes directly to final Level 2 Finance Head. Item price-hike approval similarly routes crossed Level 1 conditions to final Level 2. Therefore the requested post-threshold URY Manager case cannot be produced without changing business configuration. **BLOCKED**, not a failed implementation.

### BD-01 — True never-finalized live period unavailable

URY intentionally treats a finalized month as locking earlier months too. September is therefore covered by finalized October and is not a true never-finalized test. The safe before-first-finalization rule is integration-tested on a new isolated Branch. September also lacks native INR→AED reporting-currency data, so final GL submission cannot be forced without inventing accounting data. **BLOCKED**.

### BD-04 — Exact real-time lock-day boundary

The current date cannot safely represent both day 4 and day 5 without changing the system clock or configured lock day. The controlled integration test `test_finalized_period_respects_exact_lock_day_boundary` passed. Real-time browser execution is **NOT TESTED**.

### Historical reporting currency

The September JE failed in native `GL Entry.set_amount_in_reporting_currency` because INR→AED had only an October 8 exchange record. This is native ERPNext accounting protection, not a URY approval bypass opportunity. Supply valid accounting data or use an approved isolated period; never invent a rate to pass the test.

## 5. Investigated and rejected hypotheses

These were not retained as URY defects:

- **Adding `period_start <= posting_date`:** initially appeared to fix an unexpected September request, but the full suite proved it would break intentional earlier-month locking. The change was reverted. Final production code preserves original earlier-month semantics.
- **Journal Entry submit bypass:** caused by the harness using non-existent `custom_ury_branch`. Journal Entry supports native `branch`; corrected native-Branch tests prove pending/rejected submissions are blocked.
- **Notification absence:** Finance Head's list query was permission-scoped to its own notifications. Requester and URY Manager separately verified their own Pending/Approved records.
- **Employee Advance permission failure:** the isolated requester lacked native `Expense Approver`, which the site's DocPerm requires. It was a test-user configuration issue, not an approval-rule failure.
- **Alternate Item Price assumption:** the transaction selected Item Price 100/1000 rather than a later 100.5 row. Saved snapshots and converted behavior were verified against the actual selected reference.
- **Initial browser automation errors:** dictionary attribute handling, HTTP error rendering and CDP button classes were harness issues. Superseded attempts are retained in the evidence directory but not counted as current application failures.

## 6. Regression and browser evidence

Automated command:

```bash
bench --site g1v16.localhost run-tests --app ury --module ury.ury.approval.test_approval_controls
```

Result: **107 tests ran, OK**. `git diff --check` and modified DocType JSON validation passed. Live migration and custom-field description refresh completed. No commit or push was performed.

Key browser evidence:

| Evidence | Record(s) | Result |
|---|---|---|
| Native-rate approval preservation | `PUR-ORD-2026-00139`, `00142`, `00145`, `00148`, `00151` | All submitted with original approvals |
| Finance-only purchase route | `PUR-ORD-2026-00156` / `URY-APR-02399` | Manager denied; Finance Desk approval and submit passed |
| Independent controls | `PUR-ORD-2026-00158` | Total-only approval did not satisfy price-hike; both required |
| Direct final expense route | `HR-EAD-2026-00054` | Finance Head only at ₹0 available |
| Rejected backdated JE | `ACC-JV-2026-00047` / `URY-APR-02615` | Rejected and blocked with native Branch |
| Approved backdated JE | `ACC-JV-2026-00046` / `URY-APR-02612` | Finance Desk approval and requester submit passed |
| Self-approval conflict | `HR-EAD-2026-00059` / `URY-APR-02591` | Existing Manager exception reproduced and left open |

Screenshots are under `ongoing/ury-approval-complete-audit-20261203/evidence/`. Machine-readable GL, stock, reservation, approval, log and notification evidence is in `final-accounting-verification.json` in the same audit directory.

## 7. Modified files

Production code and configuration metadata:

- `ury/ury/approval/service.py`
- `ury/ury/approval/setup.py`
- `ury/ury/doctype/ury_approval_level/ury_approval_level.json`
- `ury/ury/doctype/ury_expense_approval_level/ury_expense_approval_level.json`

Tests and existing regression documentation:

- `ury/ury/approval/test_approval_controls.py`
- `docs/regression_report.md`

New required reports:

- `docs/ai-context/URY_BRANCH_APPROVAL_CONTROL_COMPLETE_AUDIT.md`
- `docs/ai-context/URY_BRANCH_APPROVAL_CONTROL_MANUAL_TEST_GUIDE.md`
- `docs/ai-context/URY_BRANCH_APPROVAL_CONTROL_DEFECT_REPORT.md`

`ury/ury/approval/periods.py` has no retained change. The unrelated pre-existing changes in `ury_kot_order_number.py` and `pos_invoice_merge_log.py` were untouched.
