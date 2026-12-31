# URY Branch Approval & Backdated Control — Complete Audit

Audit date: 2026-12-03  
Site: `uryv16.localhost`  
Company / Branch: `URY IN` / `URY`  
Application branch: `feature/approval-control-system-v16` (the requested `ury` branch was not the checked-out branch)  
Test identifier: `URY-COMPLETE-AUDIT-20261203`

## 1. Executive result

The audit included live configuration inspection, implementation tracing, 107 integration tests, and real headless Brave sessions with separate requester, URY Manager, Finance Head, and configuration-only Administrator contexts. Approval decisions were made through the existing permission-checked Desk buttons or browser API. No approval status was changed through SQL, no transaction was force-submitted, and no existing transaction was edited or deleted to obtain a pass.

| Classification | Scenarios |
|---|---|
| PASS | 78 |
| FAIL | 1 |
| PARTIAL | 0 |
| NOT TESTED | 1 |
| BLOCKED | 2 |
| TOTAL | 82 |

The one FAIL is a requirements conflict, not an unconfirmed implementation defect: current code explicitly allows URY Manager self-approval for a within-budget Level 1 Employee Advance, while GEN-02 in this task asks for blanket self-approval prevention. The earlier business rule and its test still expect the exception. It has been retained pending a business decision.

PUR-02 is configuration-blocked because the current two-level purchase setup has no post-threshold Level 1 approval destination. BD-01 is blocked because a true never-finalized historical period cannot be created safely on URY after October finalization, and September lacks native INR→AED reporting-currency data. BD-04 was not browser-tested in real time; its exact controlled-clock boundary test passed.

## 2. Evidence and repository state

- Initial Branch backup: `ongoing/ury-approval-complete-audit-20261203/branch-URY-before.json`
- Initial Git record: `ongoing/ury-approval-complete-audit-20261203/git-status-before.txt`
- Final Branch snapshot: `ongoing/ury-approval-complete-audit-20261203/branch-URY-after-cleanup.json`
- Full result register and screenshots: `ongoing/ury-approval-complete-audit-20261203/`
- GL, stock, reservation, request, log and notification evidence: `ongoing/ury-approval-complete-audit-20261203/final-accounting-verification.json`
- Configuration changes: `ongoing/ury-approval-complete-audit-20261203/configuration-changes.json`
- Final integration command: `bench --site g1v16.localhost run-tests --app ury --module ury.ury.approval.test_approval_controls`
- Final integration result: **107 tests ran, OK**.
- `git diff --check` and DocType JSON validation passed.
- No commit or push was performed.

The worktree already contained unrelated modifications in `ury/ury/api/ury_kot_order_number.py` and `ury/ury/class_overrides/pos_invoice_merge_log.py`; those files were not touched.

## 3. User, role and permission verification

All three transaction personas were active during testing and used separate browser cookie jars and CSRF tokens. Administrator was used only for configuration inspection/migration and isolated Budget/Cost Center setup.

| User | Roles | Active | Branch access | Can approve |
|---|---|---|---|---|
| approval.requester@ury.local (isolated requester) | Purchase User, Accounts User, HR Manager, Expense Approver | Yes during test; disabled after cleanup | Yes during test; row removed after cleanup | No URY approval role; native document create/submit only |
| ury.manager@ury.local | URY Manager, Expense Approver | Active | URY | Configured Level 1 payment/expense approvals; within-budget advance exception |
| finance.head@ury.local | Finance Head, Accounts User, Purchase User, Expense Approver | Active | URY | Final purchase/payment/expense/backdated approvals; period finalize/reopen |

The isolated requester was necessary because no existing active non-approver had all required document permissions. `Expense Approver` was added only because native Employee Advance `DocPerm`/`Custom DocPerm` requires it for final submission; it is not a configured URY approval role. Its four audit sessions were deleted, its Branch row removed, and the account disabled after testing. URY Manager and Finance Head accounts were not changed.

Relevant permissions verified before testing:

| Persona | DocTypes | Native permissions | Approval/period permissions |
|---|---|---|---|
| URY Manager | PO/PR/PI, Payment Entry, Employee Advance, Expense Claim, Journal Entry | Read/create/write/submit as applicable | URY Approval Request read; URY Period Lock read |
| Finance Head | PO/PR/PI, Payment Entry, Employee Advance, Expense Claim, Journal Entry | Read/create/write/submit as applicable | URY Approval Request read; Period Lock create/write plus role-checked finalize/reopen API |
| Isolated requester after permission correction | PO/PR/PI, Payment Entry, Employee Advance, Journal Entry | Read/create/write/submit | No URY Manager or Finance Head role |

## 4. Configuration audit

Actual initial values were read from the backed-up Branch record. Current switches were rechecked after all independence tests.

| Field | Actual value | Expected/intended behavior | Verified | Issue |
|---|---|---|---|---|
| custom_ury_master_approval_control | 1 | Enabled features enforce controls | GEN-01 | None |
| custom_ury_allow_self_approval | 0 | Prevent self-approval except existing explicit within-budget Manager advance rule | GEN-02-MANAGER/FINANCE; GEN-02-MANAGER-BUDGET-EXCEPTION | Blanket GEN-02 conflicts with existing exception |
| custom_ury_enable_purchase_approval | 1 | Consolidated Purchase Total switch for PO/PR/PI | PUR-01–08; GEN-04-PURCHASE-OFF | Restored to 1 |
| custom_ury_enable_purchase_total_approval | 1 (stored legacy field) | Hidden legacy value; current code uses consolidated switch | config.py ENABLE_FIELDS; GEN-04-PURCHASE-OFF | Not an independent second control; left unchanged |
| custom_ury_enable_payment_approval | 1 | Payment and advance approval | PAY suite; GEN-04-PAYMENT-OFF | Restored to 1 |
| custom_ury_enable_expense_approval | 1 | Budget evaluation and expense approval | EXP suite; GEN-04-EXPENSE-OFF | Restored to 1 |
| custom_ury_enable_backdated_control | 1 | Locked-period exception approval | BD suite; GEN-04-BACKDATED-OFF | Restored to 1 |
| custom_ury_default_bank_threshold | 100000 | Fallback only when applicable Bank rule limit is zero/missing | config.py get_payment_levels | Does not cap final Level 2 |
| custom_ury_cash_approver_role | Finance Head | Fallback for Cash without explicit rule | PAY-CASH-01/02 | None |
| custom_ury_advance_approver_role | Finance Head | Fallback for Employee/Supplier Advance | PAY-EMPLOYEE-ADVANCE-RETEST; PAY-SUPPLIER-ADVANCE | None |
| custom_ury_backdated_lock_day | 5 | Activation on next month's day 5 | BD-03/04/05 | Real-time day-5 browser case not executed |
| custom_ury_pnl_finalization_required | 1 | Finalized period and earlier-month lock semantics | BD-02/03/05; integration | Earlier-month behavior preserved after full-suite review |

### Payment Approval Rules

| Level | Payment Type | Mode | Payment Limit | Approver Role | Verification |
|---|---|---|---|---|---|
| 1 | Bank | Empty | 500.0 | URY Manager | Verified against implementation and browser routing |
| 2 | Bank | Empty | 1000.0 | Finance Head | Verified against implementation and browser routing |
| 1 | Electricity | Empty | 0.0 | Finance Head | Verified against implementation and browser routing |
| 1 | Internet | Empty | 0.0 | Finance Head | Verified against implementation and browser routing |
| 1 | Bank | URY Test Bank 20000 | 20000.0 | URY Manager | Verified against implementation and browser routing |
| 2 | Bank | URY Test Bank 20000 | 0.0 | Finance Head | Verified against implementation and browser routing |

Rule semantics proved in `ury/ury/approval/config.py::get_payment_levels`:

- General Bank ₹400 and ₹500 use URY Manager. Any amount above ₹500—including ₹750, ₹1,000 and ₹1,500—uses final Level 2 Finance Head. Level 2's ₹1,000 value is not an upper cap.
- A zero/missing Bank limit on an applicable non-final row falls back to ₹100,000. A final/single rule still selects its final authority; zero does not remove that authority.
- Mode-specific `URY Test Bank 20000` rules replace general Bank candidates. ₹20,000 is inclusive for URY Manager; ₹20,001 uses Finance Head.
- Electricity, Internet, Cash, Employee Advance and Supplier Advance all route to Finance Head as configured. Supplier Advance does not fall through to general Bank.
- Invoice exposure is evaluated per invoice: prior submitted company-currency allocations plus current allocation. Cancelled entries are excluded and separate invoices are not added together.

### Purchase Approval Rules

| Level | Payment Limit | Approver Role | Verified meaning |
|---|---|---|---|
| 1 | 500.0 | URY Manager | Up to ₹500: no total request |
| 2 | 0.0 | Finance Head | Above ₹500: final unlimited approver |

Purchase Total uses company-currency `base_grand_total` on PO, PR and PI. Exactly ₹500 needs no total approval; above ₹500 routes directly to Finance Head. Item price-hike limits are independent and use Last Purchase Rate first, then buying Item Price fallback. Final Level 2 zero means unlimited final authority, not “disabled.”

### Expense Approval Rules

| Level | Approver Role | Verified routing |
|---|---|---|
| 1 | URY Manager | Within budget only |
| 2 | Finance Head | Over budget directly; Level 1 skipped |

Exactly at remaining budget is within budget. Over budget selects only the final configured level. Budget availability subtracts actuals, commitments and other active reservations; concurrent saves serialize availability.

### Backdated Control

Level 1 is Finance Head. A finalized month also covers earlier months by design. If finalization is required, an unfinalized historical period does not trigger URY approval unless a later finalized period covers it. Activation uses the following month's configured lock day. Native Accounting Period and reporting-currency validation still run after URY checks.

## 5. Browser test results

### 5.1 Purchase Price Hike, Purchase Total and conversion edges

| Test ID | Requester | Expected approver/rule | Actual approver | Source document | Approval request | Final/accounting effect | Result |
|---|---|---|---|---|---|---|---|
| PH-BELOW-GB | approval.requester@ury.local | No warning or price approval | No approval required | PUR-ORD-2026-00137 | — | PUR-ORD-2026-00137: docstatus 1 | PASS |
| PH-WARNING-GB | approval.requester@ury.local | Warning only | No approval required | PUR-ORD-2026-00138 | — | PUR-ORD-2026-00138: docstatus 1 | PASS |
| PH-APPROVAL-GB | approval.requester@ury.local | Finance Head price-hike approval | Finance Head | PUR-ORD-2026-00139 | URY-APR-02387 | PUR-ORD-2026-00139: docstatus 1 | PASS |
| PH-BELOW-GAR | approval.requester@ury.local | No warning or price approval | No approval required | PUR-ORD-2026-00140 | — | PUR-ORD-2026-00140: docstatus 1 | PASS |
| PH-WARNING-GAR | approval.requester@ury.local | Warning only | No approval required | PUR-ORD-2026-00141 | — | PUR-ORD-2026-00141: docstatus 1 | PASS |
| PH-APPROVAL-GAR | approval.requester@ury.local | Finance Head price-hike approval | Finance Head | PUR-ORD-2026-00142 | URY-APR-02389 | PUR-ORD-2026-00142: docstatus 1 | PASS |
| PH-BELOW-GING | approval.requester@ury.local | No warning or price approval | No approval required | PUR-ORD-2026-00143 | — | PUR-ORD-2026-00143: docstatus 1 | PASS |
| PH-WARNING-GING | approval.requester@ury.local | Warning only | No approval required | PUR-ORD-2026-00144 | — | PUR-ORD-2026-00144: docstatus 1 | PASS |
| PH-APPROVAL-GING | approval.requester@ury.local | Finance Head price-hike approval | Finance Head | PUR-ORD-2026-00145 | URY-APR-02391 | PUR-ORD-2026-00145: docstatus 1 | PASS |
| PH-BELOW-SFOIL | approval.requester@ury.local | No warning or price approval | No approval required | PUR-ORD-2026-00146 | — | PUR-ORD-2026-00146: docstatus 1 | PASS |
| PH-WARNING-SFOIL | approval.requester@ury.local | Warning only | No approval required | PUR-ORD-2026-00147 | — | PUR-ORD-2026-00147: docstatus 1 | PASS |
| PH-APPROVAL-SFOIL | approval.requester@ury.local | Finance Head price-hike approval | Finance Head | PUR-ORD-2026-00148 | URY-APR-02393 | PUR-ORD-2026-00148: docstatus 1 | PASS |
| PH-BELOW-PZABASE | approval.requester@ury.local | No warning or price approval | No approval required | PUR-ORD-2026-00149 | — | PUR-ORD-2026-00149: docstatus 1 | PASS |
| PH-WARNING-PZABASE | approval.requester@ury.local | Warning only | No approval required | PUR-ORD-2026-00150 | — | PUR-ORD-2026-00150: docstatus 1 | PASS |
| PH-APPROVAL-PZABASE | approval.requester@ury.local | Finance Head price-hike approval | Finance Head | PUR-ORD-2026-00151 | URY-APR-02395 | PUR-ORD-2026-00151: docstatus 1 | PASS |
| PH-06 | approval.requester@ury.local | No Item Group fallback | No approval required | PUR-ORD-2026-00152 | — | PUR-ORD-2026-00152: docstatus 1 | PASS |
| PH-07 | approval.requester@ury.local | Only independent total approval | Finance Head | PUR-ORD-2026-00153 | URY-APR-02397 | PUR-ORD-2026-00153: docstatus 1 | PASS |
| PH-08 | approval.requester@ury.local | Warn and fail open without price approval | No approval required | PUR-ORD-2026-00154 | — | PUR-ORD-2026-00154: docstatus 1 | PASS |
| PUR-01 | approval.requester@ury.local | No approval; native submission | No approval required | PUR-ORD-2026-00155 | — | PUR-ORD-2026-00155: docstatus 1 | PASS |
| PUR-02 | approval.requester@ury.local | URY Manager after threshold crossed | Not applicable | — | — | No transaction created | BLOCKED |
| PUR-04 | approval.requester@ury.local | One total approval using company-currency grand total | Finance Head | PUR-ORD-2026-00157 | URY-APR-02401 | PUR-ORD-2026-00157: docstatus 1 | PASS |
| PUR-06 | approval.requester@ury.local | Submission remains blocked | Finance Head | PUR-ORD-2026-00159 | URY-APR-02407 | PUR-ORD-2026-00159: docstatus 0, no final GL/SLE | PASS |
| PUR-07 | approval.requester@ury.local | Old approval invalidated and new approval required | Finance Head | PUR-ORD-2026-00160 | URY-APR-02409, URY-APR-02423 | PUR-ORD-2026-00160: docstatus 1 | PASS |
| PUR-08 | approval.requester@ury.local | Each document requires independent total approval | Finance Head independently for PO, PR and PI | PUR-ORD-2026-00161, MAT-PRE-2026-00065, ACC-PINV-2026-00042 | URY-APR-02411, URY-APR-02427, URY-APR-02430 | PUR-ORD-2026-00161: docstatus 1<br>MAT-PRE-2026-00065: docstatus 1, GL 2 balanced, SLE 1, qty 6<br>ACC-PINV-2026-00042: docstatus 1, GL 2 balanced | PASS |
| PUR-03 | approval.requester@ury.local | Finance Head only, then submit | Finance Head | PUR-ORD-2026-00156 | URY-APR-02399 | PUR-ORD-2026-00156: docstatus 1 | PASS |
| PUR-05 | approval.requester@ury.local | Price approval still required after total approval | Finance Head | PUR-ORD-2026-00158 | URY-APR-02403 | PUR-ORD-2026-00158: docstatus 1 | PASS |
| PH-CURRENCY | approval.requester@ury.local | Correct converted reference and independent controls | Finance Head | PUR-ORD-2026-00165 | URY-APR-02632 | PUR-ORD-2026-00165: docstatus 1 | PASS |
| PH-UOM | approval.requester@ury.local | Correct converted reference and independent controls | Finance Head | PUR-ORD-2026-00166 | URY-APR-02636, URY-APR-02634 | PUR-ORD-2026-00166: docstatus 1 | PASS |

### 5.2 Payment Approval

| Test ID | Requester | Expected approver/rule | Actual approver | Source document | Approval request | Final/accounting effect | Result |
|---|---|---|---|---|---|---|---|
| PAY-01 | approval.requester@ury.local | URY Manager approval then native submission | URY Manager | ACC-PAY-2026-00119 | URY-APR-02436 | ACC-PAY-2026-00119: docstatus 1, GL 2 balanced | PASS |
| PAY-02 | approval.requester@ury.local | URY Manager approval then native submission | URY Manager | ACC-PAY-2026-00120 | URY-APR-02439 | ACC-PAY-2026-00120: docstatus 1, GL 2 balanced | PASS |
| PAY-03 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00121 | URY-APR-02442 | ACC-PAY-2026-00121: docstatus 1, GL 2 balanced | PASS |
| PAY-04 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00122 | URY-APR-02445 | ACC-PAY-2026-00122: docstatus 1, GL 2 balanced | PASS |
| PAY-05 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00123 | URY-APR-02448 | ACC-PAY-2026-00123: docstatus 1, GL 2 balanced | PASS |
| PAY-06 | approval.requester@ury.local | URY Manager approval then native submission | URY Manager | ACC-PAY-2026-00124 | URY-APR-02451 | ACC-PAY-2026-00124: docstatus 1, GL 2 balanced | PASS |
| PAY-07 | approval.requester@ury.local | URY Manager approval then native submission | URY Manager | ACC-PAY-2026-00125 | URY-APR-02454 | ACC-PAY-2026-00125: docstatus 1, GL 2 balanced | PASS |
| PAY-08 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00126 | URY-APR-02457 | ACC-PAY-2026-00126: docstatus 1, GL 2 balanced | PASS |
| PAY-ELECTRICITY-1 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00127 | URY-APR-02460 | ACC-PAY-2026-00127: docstatus 1, GL 2 balanced | PASS |
| PAY-INTERNET-1 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00128 | URY-APR-02463 | ACC-PAY-2026-00128: docstatus 1, GL 2 balanced | PASS |
| PAY-ELECTRICITY-2 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00129 | URY-APR-02466 | ACC-PAY-2026-00129: docstatus 1, GL 2 balanced | PASS |
| PAY-INTERNET-2 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00130 | URY-APR-02469 | ACC-PAY-2026-00130: docstatus 1, GL 2 balanced | PASS |
| PAY-ELECTRICITY-3 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00131 | URY-APR-02472 | ACC-PAY-2026-00131: docstatus 1, GL 2 balanced | PASS |
| PAY-INTERNET-3 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00132 | URY-APR-02475 | ACC-PAY-2026-00132: docstatus 1, GL 2 balanced | PASS |
| PAY-CASH-01 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00133 | URY-APR-02478 | ACC-PAY-2026-00133: docstatus 1, GL 2 balanced | PASS |
| PAY-CASH-02 | approval.requester@ury.local | Finance Head approval then native submission | Finance Head | ACC-PAY-2026-00134 | URY-APR-02481 | ACC-PAY-2026-00134: docstatus 1, GL 2 balanced | PASS |
| PAY-SUPPLIER-ADVANCE | approval.requester@ury.local | Default Advance Approver Finance Head, not general Bank | Finance Head | ACC-PAY-2026-00135 | URY-APR-02484 | ACC-PAY-2026-00135: docstatus 1, GL 2 balanced | PASS |
| PAY-OVER-NATIVE | approval.requester@ury.local | Native ERPNext validation remains blocked | No URY approval; native validation blocked first | ACC-PINV-2026-00043 | — | ACC-PINV-2026-00043: docstatus 1, GL 2 balanced | PASS |
| PAY-OVER-VALID | approval.requester@ury.local | Valid Supplier Advance accounting with Finance approval | Finance Head | ACC-PAY-2026-00136 | URY-APR-02490 | ACC-PAY-2026-00136: docstatus 1, GL 3 balanced | PASS |
| PAY-SPLIT-FIRST | approval.requester@ury.local | URY Manager at cumulative ₹15,000 | URY Manager | ACC-PAY-2026-00137 | URY-APR-02496 | ACC-PAY-2026-00137: docstatus 1, GL 2 balanced | PASS |
| PAY-SPLIT-SECOND | approval.requester@ury.local | Finance Head at cumulative ₹30,000 | Finance Head | ACC-PAY-2026-00138 | URY-APR-02499 | ACC-PAY-2026-00138: docstatus 1, GL 2 balanced | PASS |
| PAY-SEPARATE | approval.requester@ury.local | Exposure evaluated per invoice, not summed | URY Manager | ACC-PAY-2026-00141 | URY-APR-02514 | ACC-PAY-2026-00141: docstatus 1, GL 3 balanced | PASS |
| PAY-CANCELLED | approval.requester@ury.local | Cancelled allocation excluded from exposure | URY Manager | ACC-PAY-2026-00143 | URY-APR-02524 | ACC-PAY-2026-00143: docstatus 1, GL 2 balanced | PASS |
| PAY-REJECT | approval.requester@ury.local | Submission blocked | Finance Head | ACC-PAY-2026-00144 | URY-APR-02527 | ACC-PAY-2026-00144: docstatus 0, no final GL/SLE | PASS |
| PAY-MODIFY | approval.requester@ury.local | Invalidate and re-route to Finance Head | Finance Head | ACC-PAY-2026-00145 | URY-APR-02534, URY-APR-02530 | ACC-PAY-2026-00145: docstatus 1, GL 2 balanced | PASS |
| PAY-EMPLOYEE-ADVANCE-RETEST | approval.requester@ury.local | Finance Head payment approval only | Finance Head | HR-EAD-2026-00051 | URY-APR-02537 | HR-EAD-2026-00051: docstatus 1 | PASS |

### 5.3 Expense Approval and history

| Test ID | Requester | Expected approver/rule | Actual approver | Source document | Approval request | Final/accounting effect | Result |
|---|---|---|---|---|---|---|---|
| EXP-01 | approval.requester@ury.local | URY Manager expense approval; Finance payment approval; submit | Finance Head payment; URY Manager | HR-EAD-2026-00052 | URY-APR-02540, URY-APR-02543 | HR-EAD-2026-00052: docstatus 1, Reservation Consumed | PASS |
| EXP-02 | approval.requester@ury.local | URY Manager expense approval; Finance payment approval; submit | Finance Head payment; URY Manager | HR-EAD-2026-00053 | URY-APR-02547, URY-APR-02550 | HR-EAD-2026-00053: docstatus 1, Reservation Consumed | PASS |
| EXP-03 | approval.requester@ury.local | Finance Head expense approval; Finance payment approval; submit | Finance Head payment; Finance Head | HR-EAD-2026-00054 | URY-APR-02554, URY-APR-02557 | HR-EAD-2026-00054: docstatus 1, Reservation Consumed | PASS |
| EXP-04 | approval.requester@ury.local | No expense approval; Finance payment approval; submit | Finance Head payment; no expense approval | HR-EAD-2026-00055 | URY-APR-02561 | HR-EAD-2026-00055: docstatus 1 | PASS |
| EXP-05 | approval.requester@ury.local | URY Manager expense approval; Finance payment approval; submit | Finance Head payment; URY Manager | HR-EAD-2026-00056 | URY-APR-02564, URY-APR-02567 | HR-EAD-2026-00056: docstatus 1, Reservation Consumed | PASS |
| EXP-06 | approval.requester@ury.local | Submission blocked and reservation released | Finance Head | HR-EAD-2026-00057 | URY-APR-02574 | HR-EAD-2026-00057: docstatus 0, Reservation Released | PASS |
| EXP-07 | approval.requester@ury.local | Old approval invalidated; new approval required | Finance Head payment; Finance Head | HR-EAD-2026-00058 | URY-APR-02577, URY-APR-02584, URY-APR-02580 | HR-EAD-2026-00058: docstatus 1, Reservation Consumed | PASS |
| EXP-08 | approval.requester@ury.local | No double consumption; one Level 1 and one final Level 2 | Finance Head / URY Manager (Pending) | HR-EAD-2026-00060, HR-EAD-2026-00061 | URY-APR-02598, URY-APR-02603 | HR-EAD-2026-00060: docstatus 0, Reservation Reserved<br>HR-EAD-2026-00061: docstatus 0, Reservation Reserved | PASS |
| HIST-01 | approval.requester@ury.local | Pending and Approved notifications delivered to requester and current approver | URY Manager (Approved) | HR-EAD-2026-00052 | URY-APR-02543 | HR-EAD-2026-00052: docstatus 1, Reservation Consumed | PASS |

### 5.4 Backdated Control

| Test ID | Requester | Expected approver/rule | Actual approver | Source document | Approval request | Final/accounting effect | Result |
|---|---|---|---|---|---|---|---|
| BD-02 | approval.requester@ury.local | Finalized November with actor and timestamp | finance.head@ury.local | URY-LOCK-02379 | — | URY-LOCK-02379: Finalized configuration record | PASS |
| BD-03 | approval.requester@ury.local | No backdated approval before activation | No approval required | ACC-JV-2026-00040 | — | ACC-JV-2026-00040: docstatus 1, GL 2 balanced | PASS |
| BD-04 | approval.requester@ury.local | No lock on day 4; lock on day 5 | Not applicable | — | — | No transaction created | NOT TESTED |
| BD-08 | approval.requester@ury.local | No unnecessary backdated approval | No approval required | ACC-JV-2026-00043 | — | ACC-JV-2026-00043: docstatus 1, GL 2 balanced | PASS |
| BD-09 | approval.requester@ury.local | Native restriction cannot be bypassed by URY | No URY approval; native validation blocked first | — | — | No transaction created | PASS |
| BD-10 | approval.requester@ury.local | Reopen permits entry; final state and audit history restored | Finance Head controlled reopen/refinalize | ACC-JV-2026-00044 | — | ACC-JV-2026-00044: docstatus 1, GL 2 balanced | PASS |
| BD-01 | approval.requester@ury.local | No backdated approval | Not applicable | — | — | No transaction created | BLOCKED |
| BD-05 | approval.requester@ury.local | Finance Head request and blocked submission | Pending Finance Head at this assertion; approved in BD-06 | ACC-JV-2026-00046 | URY-APR-02612 | ACC-JV-2026-00046: docstatus 1, GL 2 balanced | PASS |
| BD-06 | approval.requester@ury.local | Approval permits native submission | Finance Head | ACC-JV-2026-00046 | URY-APR-02612 | ACC-JV-2026-00046: docstatus 1, GL 2 balanced | PASS |
| BD-07 | approval.requester@ury.local | Rejected exception blocks submission | Finance Head | ACC-JV-2026-00047 | URY-APR-02615 | ACC-JV-2026-00047: docstatus 0, no final GL/SLE | PASS |

### 5.5 General, security and feature independence

| Test ID | Requester | Expected approver/rule | Actual approver | Source document | Approval request | Final/accounting effect | Result |
|---|---|---|---|---|---|---|---|
| GEN-02-MANAGER-BUDGET-EXCEPTION | ury.manager@ury.local | Blanket GEN-02 says self-approval must be rejected; existing rule has an exception | URY Manager self-approved expense; Finance Head approved payment | HR-EAD-2026-00059 | URY-APR-02591 | HR-EAD-2026-00059: docstatus 1, Reservation Consumed | FAIL |
| GEN-01 | approval.requester@ury.local | Each enabled feature enforces its own control | Verified across configured roles | — | — | No transaction created | PASS |
| GEN-02-MANAGER | ury.manager@ury.local | Self-approval rejected | Self-attempt denied | ACC-PAY-2026-00146 | URY-APR-02618 | ACC-PAY-2026-00146: docstatus 0, no final GL/SLE | PASS |
| GEN-02-FINANCE | finance.head@ury.local | Self-approval rejected | Self-attempt denied | ACC-PAY-2026-00147 | URY-APR-02620 | ACC-PAY-2026-00147: docstatus 0, no final GL/SLE | PASS |
| GEN-03 | approval.requester@ury.local | Unauthorized action and unapproved submit rejected | URY Manager | ACC-PAY-2026-00148 | URY-APR-02622 | ACC-PAY-2026-00148: docstatus 1, GL 2 balanced | PASS |
| GEN-04-PAYMENT-OFF | approval.requester@ury.local | Payment control off; purchase control remains independent | Finance Head (Pending) | ACC-PAY-2026-00149, PUR-ORD-2026-00162 | URY-APR-02625 | ACC-PAY-2026-00149: docstatus 1, GL 2 balanced<br>PUR-ORD-2026-00162: docstatus 0, no final GL/SLE | PASS |
| GEN-04-PURCHASE-OFF | approval.requester@ury.local | Total control off; Item price-hike control remains independent | Finance Head (Pending) | PUR-ORD-2026-00163, PUR-ORD-2026-00164 | URY-APR-02627 | PUR-ORD-2026-00163: docstatus 1<br>PUR-ORD-2026-00164: docstatus 0, no final GL/SLE | PASS |
| GEN-04-EXPENSE-OFF | approval.requester@ury.local | Expense control off; payment control remains independent | No approval required | HR-EAD-2026-00062 | — | HR-EAD-2026-00062: docstatus 1 | PASS |
| GEN-04-BACKDATED-OFF | approval.requester@ury.local | Backdated control off; native entry allowed | No approval required | ACC-JV-2026-00048 | — | ACC-JV-2026-00048: docstatus 1, GL 2 balanced | PASS |

## 6. Configuration modifications and restoration

Every modification is recorded in `configuration-changes.json`. Summary:

- Created one isolated requester and Branch user row; later added native `Expense Approver` only for Employee Advance submission. Removed the Branch row and disabled the account during cleanup.
- Created `URY Complete Audit Primary - U` with submitted `BUDGET-00000042` (₹10,000) and `URY Complete Audit Secondary - U` with `BUDGET-00000043` (₹20,000), both against `Cost of Goods Sold - U` for fiscal year 2026-2027. These isolated test records remain for traceability.
- Temporarily set Stock Settings `update_existing_price_list_rate = 0` during controlled purchase submissions and restored it to `1` after each run. Final value: **1**. GB/GAR/GING/SFOIL/PZABASE Standard Buying prices remained ₹517/₹30/₹30/₹77/₹50 respectively.
- Temporarily disabled Payment, Purchase, Expense and Backdated switches one at a time for GEN-04 and restored all to `1`.
- Reopened and refinalized October through the Finance Head API. October is Finalized and reopen actor/time is preserved. November remains Finalized.
- Applied description-only migration for final-level expense help text. No threshold, role or approval rule was changed.
- Deleted four generated browser sessions and removed browser profiles/session files. No credentials are included in reports.

## 7. Accounting, stock and audit-trail verification

The final register contains 90 audit-tagged documents, including retained invalid setup attempts and the two conversion POs. It links 84 approval requests, 84 GL entries, one stock ledger entry and nine budget reservations.

- Every GL-bearing document has equal debit and credit totals; no imbalance was found.
- `MAT-PRE-2026-00065` has one stock ledger entry for LMN quantity 6. Its PO and PI required separate approvals.
- Submitted advance reservations are Consumed, concurrent drafts remain Reserved, and the rejected expense reservation is Released.
- Approval Logs show the actual approver and action. Recipient-scoped Notification Logs show Pending for the approver and Pending plus Approved for the requester.
- Rejection, invalidation, duplicate prevention, native over-allocation blocking and direct unapproved submission blocking were verified through browser calls.

## 8. Final acceptance and remaining risks

| Classification | Count | Reason |
|---|---|---|
| PASS | 78 | Configuration through approval and final submission verified, or expected blocking behavior verified |
| FAIL | 1 | Within-budget URY Manager self-approval exception conflicts with blanket GEN-02 expectation |
| PARTIAL | 0 | No scenario left partially classified |
| NOT TESTED | 1 | Exact real-time day-5 browser boundary; controlled integration test passed |
| BLOCKED | 2 | PUR-02 has no current Level 1 destination; BD-01 lacks safe never-finalized live data and native reporting rate |

Remaining decisions/risks:

1. Decide whether the within-budget URY Manager Employee Advance self-approval exception remains valid. Removing it requires an explicit business-rule change and corresponding test updates.
2. If Level 1 purchase approval is required after a limit is crossed, a different approval-level business configuration is needed. Current rules intentionally skip Level 1 above ₹500.
3. Repeat exact day-5 browser verification on 5 December or an approved controlled-clock browser environment. Do not change the system clock merely to obtain a pass.
4. For historical GL testing, provide valid native reporting-currency data instead of inventing an exchange rate.
5. Missing reference price intentionally warns and fails open; missing Budget intentionally warns and creates no expense request. These are current business policies, not silent approvals by this audit.

## 9. Modified implementation files

- `ury/ury/approval/service.py` — preserve stored native `last_purchase_rate` values when hashing PO/PR/PI.
- `ury/ury/approval/test_approval_controls.py` — native-rate, before-first-finalization and rejected-JE regressions; date-safe and reusable fixtures; help-text assertions.
- `ury/ury/approval/setup.py` — correct over-budget help text.
- `ury/ury/doctype/ury_approval_level/ury_approval_level.json` — correct over-budget help text.
- `ury/ury/doctype/ury_expense_approval_level/ury_expense_approval_level.json` — correct over-budget help text.
- `docs/regression_report.md` — align final-level expense description.
- The three new audit documents in `docs/ai-context/` named in this task.

No production period-filter change was retained. No commit or push was performed.
