# URY Approval Control — Defect Report

Audit date: 2026-12-03  
Site: `uryv16.localhost`  
Actual application branch: `feature/approval-control-system-v16`  
Final regression: **109/109 integration tests passed**.

## 1. Executive summary

The four failures in the historical browser report are corrected and have current browser evidence. The focused gap audit closed the previous three-level purchase and two-Branch proof gaps. No new production implementation defect was confirmed during this final gap audit, so no new production fix was made.

Open compliance issues are policy/configuration gaps rather than unverified guesses:

- Two hard-coded policy role names fail a literal no-hard-coded-roles acceptance statement.
- Missing Budget fails open with a visible warning and no expense request; this needs a client policy decision.
- Exact 4/5/6 December browser evidence is unavailable without changing the clock; controlled integration tests pass.
- The within-budget URY Manager self-approval exception remains an explicit business-rule conflict.

No commit or push was performed.

## 2. Historical payment defects — resolved

### PAY-F01 — Electricity and Internet used general Bank rules

- **Original actual result:** Utility payments selected the general Bank rule instead of Finance Head.
- **Root cause:** Payment Entry had no statutory/utility transaction classification; `get_payment_type` only understood native mode types and Employee Advance.
- **Exact implementation:** `ury/ury/approval/config.py::get_payment_type`, `get_payment_levels`; `ury/ury/approval/setup.py`; Payment Entry field `custom_ury_payment_category`.
- **Fix:** Added explicit optional category and matched it to the existing Branch payment rule engine. Normal Bank behavior remains unchanged.
- **Regression:** `test_statutory_and_utility_categories_use_configured_rules`.
- **Current browser evidence:** Electricity `ACC-PAY-2026-00127`, `00129`, `00131`; Internet `00128`, `00130`, `00132`; all Finance Head, approved and submitted.
- **Status:** PASS.

### PAY-F02 — Supplier Advance used general Bank routing

- **Root cause:** Only Employee Advance had a dedicated fallback. Supplier Pay with unallocated amount or Purchase Order reference fell through to Bank.
- **Exact implementation:** `config.py::get_payment_type`, `get_payment_levels`.
- **Fix:** Classify Supplier Pay with unallocated amount or Purchase Order reference as Supplier Advance and use the configurable Advance approver. Fully allocated Purchase Invoice payments remain Bank.
- **Regression:** `test_supplier_advance_uses_default_finance_head_without_changing_normal_supplier_payments`, `test_purchase_order_payment_is_a_supplier_advance`.
- **Browser evidence:** `ACC-PAY-2026-00135`; Alpha/Beta defaults `00159`/`00160` prove configurable routing.
- **Status:** PASS.

### PAY-F03 — Overpayment had no Finance exception path

- **Root cause:** Native ERPNext rejects allocation above invoice outstanding before URY hooks can authorize it. There was no valid accounting design for an exception.
- **Required accounting treatment:** Preserve the native block. Allocate only up to outstanding and leave the excess unallocated as Supplier Advance. Finance Head approves that valid transaction.
- **Exact implementation:** Native Payment Entry allocation validation; `config.py::get_payment_type`, `_set_payment_exposure_snapshot`.
- **Regression:** `test_invoice_excess_uses_unallocated_supplier_advance_and_finance_head`.
- **Browser evidence:** `ACC-PINV-2026-00043` rejects ₹12,000 direct allocation against ₹10,000; `ACC-PAY-2026-00136` submits ₹10,000 allocated plus ₹2,000 unallocated after Finance approval.
- **Status:** PASS for native protection and the valid accounting workflow. No exception is claimed for invalid direct over-allocation.

### PAY-F04 — Split payments ignored prior allocations

- **Root cause:** Only current `base_paid_amount` was evaluated. Prior submitted invoice allocations were absent from routing and from the approval fingerprint.
- **Exact implementation:** `config.py::get_payment_levels`, `_invoice_exposures`, `_submitted_invoice_payments`; `payments.py::before_validate`; `service.py::document_hash`.
- **Fix:** Compute per-invoice company-currency exposure from submitted allocations plus current allocation; exclude cancelled entries; use invoice locking and an independent committed reader; include exposure in the approval fingerprint.
- **Regression:** Six cumulative/concurrency tests plus currency conversion and stale-approval tests in the current 109-test suite.
- **Browser evidence:** `ACC-PAY-2026-00137`/`00138` for second-payment escalation, `00141` for separate invoices, cancelled `00142` and replacement `00143` for cancellation.
- **Status:** PASS.

## 3. Additional resolved defects from the complete audit

### DEF-PH-01 — Native Last Purchase Rate refresh invalidated approved POs

- **Reproduction:** Approve a controlled PO, submit another PO for the same Item, then submit the unchanged approved draft.
- **Actual before fix:** `Purchase Price approval is required` despite unchanged rate and amount.
- **Root cause:** ERPNext refreshed the read-only child `last_purchase_rate` during native validation. URY included it in the document hash, treating a native derived update as a user edit.
- **Exact file/function:** `ury/ury/approval/service.py::document_hash`.
- **Fix:** `_restore_native_purchase_rates` uses the stored value of that native derived field for existing PO/PR/PI hashes. Real business edits remain hashed.
- **Regression:** `test_native_last_purchase_rate_refresh_preserves_price_approval` failed before and passed after the fix.
- **Browser evidence:** `PUR-ORD-2026-00139`, `00142`, `00145`, `00148`, `00151` submitted with their original approvals.
- **Status:** PASS.

### DEF-DOC-01 — Expense descriptions described obsolete sequential routing

- **Root cause:** Branch/DocType help text still said over-budget expenses use every level after routing had settled on final-level-only.
- **Exact files:** `ury/ury/approval/setup.py`, `ury_approval_level.json`, `ury_expense_approval_level.json`.
- **Fix:** Description-only update and live migration. No behavior changed.
- **Regression:** `test_approval_level_description_explains_authority_and_routing` asserts final-level-only wording.
- **Browser evidence:** `HR-EAD-2026-00054` routes directly to Finance Head at zero available.
- **Status:** PASS.

## 4. Open defects and policy gaps

### OPEN-ROLE-01 — Finance Head is hard-coded for period administration

- **Feature:** Backdated Control.
- **Reproduction:** A user with the Branch-configured backdated entry approver role but without Finance Head can approve an entry yet cannot call finalize/reopen.
- **Expected under literal acceptance:** No approver role is hard-coded.
- **Actual:** Entry approval is Branch-configured, but period administration always requires Finance Head.
- **Exact file/function:** `ury/ury/approval/periods.py::_require_finance_head`.
- **Root cause:** The administration permission was implemented as a fixed role check, and no Branch-level period-administrator configuration exists.
- **Why not changed:** The requirement does not define which role should administer periods or whether it should be global/Branch-specific. Adding configuration would be a new business rule, not a minimal defect correction.
- **Required decision:** Confirm a global administration role or propose a Branch-level field and its fallback behavior.
- **Status:** FAIL against literal no-hard-coded-roles acceptance.

### OPEN-ROLE-02 — URY Manager is hard-coded in the within-budget self-approval exception

- **Feature:** Expense/security.
- **Reproduction:** With self-approval disabled, URY Manager creates a within-budget Level 1 Employee Advance and approves its expense request.
- **Expected in the new requirement:** Blanket self-approval prevention and no hard-coded approver role.
- **Actual:** The explicit exception permits it and checks the literal role name URY Manager and Level 1.
- **Exact file/function:** `ury/ury/approval/service.py::_is_within_budget_manager_self_approval`.
- **Root cause:** This is an intentional earlier business exception, not an accidental selection fallback.
- **Browser evidence:** `HR-EAD-2026-00059` / `URY-APR-02591`; payment self-approval remains blocked for Manager and Finance Head.
- **Required decision:** Retain the exception or explicitly remove it and update tests/documentation. A configurable role cannot be invented without a business rule.
- **Status:** FAIL against the literal no-hard-coded-roles requirement; PARTIAL for self-approval policy.

### OPEN-BUDGET-01 — Missing Budget fails open

- **Feature:** Expense Approval.
- **Reproduction:** Create an Employee Advance with `Main - U` when no applicable Budget exists.
- **Expected under the strictest reading:** Missing Budget should not allow expense-approval bypass.
- **Actual:** A visible warning is issued, no expense request is created, and independent payment approval still allows submission.
- **Exact file/function:** `ury/ury/approval/budget.py::validate`.
- **Root cause:** This is the documented existing fail-open policy, not a hidden code path.
- **Browser evidence:** `HR-EAD-2026-00055` and payment request `URY-APR-02561`.
- **Required decision:** Confirm visible fail-open behavior or require fail-closed submission. Do not change it silently.
- **Status:** PARTIAL.

### OPEN-DATE-01 — Exact date browser evidence is time-bound

- **Feature:** Backdated Control.
- **Actual:** Integration tests prove 4 December is before activation, 5 December activates, 6 December remains active, 30 November is covered, and 1 December is current-period. Two Branches use lock days 5 and 6 correctly.
- **Limitation:** The audit ran on 3 December. Real-time 4/5/6 December browser tests would require changing the system clock or executing on those dates.
- **Exact test:** `test_finalized_period_respects_exact_lock_day_boundary`, `test_backdated_lock_day_uses_each_branch_configuration`.
- **Status:** PARTIAL for browser acceptance; PASS for controlled integration behavior.

## 5. Findings that are not defects

- **Final-only expense routing:** `budget.py` deliberately uses the final configured level over budget. Sequential RM→Finance would be a new requirement, not a bug fix.
- **Zero thresholds:** A non-final zero Bank rule uses the Branch default; a single/final rule remains final authority. This does not silently disable the configured approver.
- **Final purchase Level 2 zero:** Means unlimited final authority, not disabled.
- **Earlier-month backdated coverage:** A finalized month also covers earlier months. Adding a `period_start` filter would break that existing rule and was not retained.
- **Journal Entry Branch:** Native `branch` must be used. A transient non-existent `custom_ury_branch` in a test payload is not an application bypass.
- **Notification visibility:** Notification Log lists are scoped to the recipient. Query as requester and approver separately.
- **Last Purchase Rate history:** Native history is global Item history. Fresh Items are used for isolated multi-level fixtures; this is not presented as Branch-specific history.

## 6. Regression and modified files

Final command:

```bash
bench --site g1v16.localhost run-tests --app ury --module ury.ury.approval.test_approval_controls
```

Result: **109 tests ran, OK**. The new gap-audit additions cover three-level mixed escalation and Branch-specific lock days. No production behavior was changed by those test additions.

Previously modified implementation remains uncommitted:

- `ury/ury/approval/service.py`
- `ury/ury/approval/setup.py`
- `ury/ury/doctype/ury_approval_level/ury_approval_level.json`
- `ury/ury/doctype/ury_expense_approval_level/ury_expense_approval_level.json`
- `ury/ury/approval/test_approval_controls.py`
- `docs/regression_report.md`

New compliance reports:

- `docs/ai-context/URY_APPROVAL_REQUIREMENT_COMPLIANCE_MATRIX.md`
- `docs/ai-context/URY_APPROVAL_CONTROL_GAP_AUDIT.md`
- `docs/ai-context/URY_APPROVAL_CONTROL_MANUAL_TEST_GUIDE.md`
- `docs/ai-context/URY_APPROVAL_CONTROL_DEFECT_REPORT.md`

The unrelated pre-existing KOT/POS changes were not touched. Generated browser sessions were deleted, isolated test users disabled, Stock Settings restored to `1`, and real URY Branch rules left unchanged.
