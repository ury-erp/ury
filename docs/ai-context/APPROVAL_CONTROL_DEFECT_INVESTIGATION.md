# URY Approval & Control — Defect Investigation and Remediation

Test identifier: `URY-APPROVAL-TEST-2026`

Site: `uryv16.localhost`
Branch: `feature/approval-control-system-v16`
Company / URY Branch: `URY IN` / `URY`

## 1. Original and current results

Original browser audit: **51 PASS, 4 FAIL, 1 PARTIAL, 7 NOT TESTED** and **85/85 integration tests passed**.

The four failures were PAY-F01 (statutory/utility classification), PAY-F02 (Supplier Advance), PAY-F03 (invoice-excess handling), and PAY-F04 (cumulative split payments). The current integration result is **95/95 tests passed**. Final follow-up and regression browser result: **70 PASS, 0 FAIL, 0 PARTIAL, 1 NOT TESTED**. Only the real-time pre-lock-day scenario was not executed; its controlled-clock integration test passed. No approval status was changed through SQL and no native accounting validation was bypassed.

## 2. Defect summary

| Defect ID | Root Cause | File / Function | Fix | Automated Test | Browser Test | Status |
|---|---|---|---|---|---|---|
| PAY-F01 | `get_payment_type` understood only Employee Advance and Mode of Payment type. No statutory/utility transaction classification existed, so general Bank rules matched. | `ury/ury/approval/config.py::get_payment_type`, `get_payment_levels`; `setup.py` | Added optional `URY Payment Category` on Payment Entry and matched it through existing Branch Payment Approval Rules. Electricity and Internet rules use Finance Head; normal Bank rules are unchanged. | `test_statutory_and_utility_categories_use_configured_rules` | PAY-F01-A through PAY-F01-E all PASS | PASS |
| PAY-F02 | Only Employee Advance had a dedicated fallback. Supplier payments, including unallocated advances, fell through to Bank. | `config.py::get_payment_type`, `get_payment_levels` | Classify Supplier Pay with unallocated amount or Purchase Order references as `Supplier Advance`; reuse Default Advance Approver Role. Fully allocated invoice payments remain Bank. | `test_supplier_advance_uses_default_finance_head_without_changing_normal_supplier_payments`, `test_purchase_order_payment_is_a_supplier_advance` | PAY-F02-A through PAY-F02-D all PASS | PASS |
| PAY-F03 | ERPNext rejects allocation above outstanding before URY `validate` hooks. There was no approved accounting route for the excess. | Native `PaymentEntry.validate_allocated_amount_with_latest_data`; `config.py::get_payment_type`; `payments.py::validate` | Preserve the native block. The supported route allocates only up to outstanding and leaves the excess unallocated as a Supplier Advance, which requires Finance Head. The approval fingerprint includes invoice, supplier, amount and allocation. | `test_invoice_excess_uses_unallocated_supplier_advance_and_finance_head` | PAY-F03-A, B, native block, D rejection and E approval all PASS | PASS |
| PAY-F04 | `_payment_amount` used only current `base_paid_amount`; prior allocations were never evaluated and external payment changes did not affect the approval fingerprint. | `config.py::get_payment_levels`, `_invoice_exposures`, `_submitted_invoice_payments`; `payments.py::before_validate`; `service.py::document_hash` | Calculate per-invoice company-currency exposure from submitted allocations plus the current allocation. Exclude cancelled entries, lock invoices before native validation, read committed exposure independently without lock contention, and snapshot exposure into the approval fingerprint. | Six cumulative/concurrency tests plus USD conversion and stale-approval tests | PAY-F04-A through PAY-F04-F | PASS |
| DEF-11 | New category and exposure Custom Fields were not present after an ordinary migrate because field creation runs through patches. | `ury/patches/v3_54/add_payment_classification_and_exposure_fields.py` | Added a focused migration patch using the existing `create_approval_custom_fields` helper. | Full migration plus all 95 tests | Category and snapshot persist in Chrome | PASS |
| DEF-12 | Freshly loaded Payment Entries changed native remarks from `INR 1000` to `INR 1000.0` during submit, causing a false approval-version mismatch. | `service.py::document_hash` | Restore stored remarks only when the sole difference is equivalent whole-number formatting. Real remark edits still invalidate approval. | `test_payment_native_remark_formatting_preserves_approval_but_real_edits_do_not` | Bank and linked Payment Entry submissions PASS | PASS |
| DEF-13 | Concurrent exposure reads could use a stale repeatable-read snapshot; locking reads then conflicted with Frappe's own document locks. | `payments.py::before_validate`; `config.py::lock_payment_invoices`, `_submitted_invoice_payments` | Lock each linked invoice before native validation and use an independent lock-free read connection for latest committed exposure. This avoids both stale snapshots and next-key lock deadlocks. | `test_concurrent_second_payments_cannot_bypass_cumulative_threshold` | Two users race two ₹1,000 payments; one submits and the other requires Finance Head at ₹21,000 | PASS |

## 3. Detailed execution flow and root causes

### PAY-F01 — Electricity and Internet

**Original behaviour:** Remarks such as Electricity or Internet had no effect. A low-value payment selected URY Manager under the general Bank Level 1 rule. Larger amounts could coincidentally select Finance Head under the general Bank Level 2 rule, which was not proof of utility routing.

**Expected behaviour:** Explicit statutory/utility categories route to the configured authority regardless of amount, without changing normal Bank routing.

**Investigation:** Payment Entry had only `custom_ury_branch` and the standard `custom_remarks` custom fields. No category field, utility Mode of Payment, or category-specific child table existed. `get_payment_type` returned Cash for Cash mode, UPI for Phone mode, Employee Advance for the HR document, and Bank otherwise.

**Implementation:** `URY Payment Category` is an optional Select field with Statutory, Electricity, Internet and Utility choices. Its value becomes the existing rule engine's `payment_type`. Branch rules supply the approver; no role is hard-coded. Blank category preserves previous Cash/Bank/UPI behavior.

**Configuration on URY:** Level 1 Electricity → Finance Head; Level 1 Internet → Finance Head. Thresholds remain zero so the single final authority applies regardless of amount.

**Browser evidence:** Electricity ₹2,000 and ₹50,000; Internet ₹1,000 and ₹25,000 all created Finance Head requests and submitted after Finance approval. Normal Bank ₹5,000 still used the pre-existing Bank rule. Evidence file: `payment-fix-verification-results.json`.

### PAY-F02 — Supplier Advance

**Original behaviour:** An unallocated Supplier Pay Payment Entry used general Bank routing.

**Root cause:** `get_payment_type` had a dedicated Employee Advance branch but no Supplier Advance concept.

**Implementation:** Supplier Pay is `Supplier Advance` when `unallocated_amount > 0` or a reference points to Purchase Order. If no explicit rule exists, `custom_ury_advance_approver_role` supplies the same configurable fallback already used for Employee Advance. A fully allocated Purchase Invoice payment has zero unallocated amount and remains Bank.

**Browser evidence:** Supplier Advances ₹5,000 and ₹50,000 used Finance Head. Normal Supplier Payment ₹5,000 retained Bank routing. Employee Advance ₹10,000 retained the existing Finance Head route.

### PAY-F03 — Payment above invoice balance

**Original behaviour:** Native ERPNext rejected over-allocation before any URY approval request. This was a PARTIAL result because native accounting protection worked but no valid Finance exception path existed.

**Root cause:** Native `validate_allocated_amount` runs in the Payment Entry controller before Frappe doc-event hooks. URY cannot approve an invalid allocation without bypassing ERPNext, which is explicitly prohibited.

**Approved accounting treatment:** Allocate only the invoice outstanding amount. Record the remainder as an unallocated Supplier Advance. This is a native ERPNext accounting representation, not a validation override. Direct over-allocation remains blocked.

**Implementation:** The valid mixed allocation is recognized as Supplier Advance and routed to Finance Head. `custom_ury_payment_exposure_snapshot` records classification, party, invoice allocations, unallocated advance and the accounting treatment. The entire document and snapshot are hashed, binding approval to the exact transaction.

**Browser evidence:** ₹8,000 and ₹10,000 against ₹10,000 invoices followed normal payment routing. ₹12,000 allocated directly against a ₹10,000 invoice remained blocked. With ₹10,000 allocated and ₹2,000 unallocated, rejection blocked submission; separate Finance approval allowed native submission and left ₹2,000 as Supplier Advance.

### PAY-F04 — Cumulative split payments

**Original behaviour:** Two ₹375 allocations against a ₹750 invoice independently selected URY Manager. Prior payments were not considered.

**Root cause:** Only current `base_paid_amount` reached threshold comparison. There was no per-invoice exposure calculation or external-change fingerprint.

**Implementation details:**

1. Group current allocations by `(reference_doctype, reference_name)` for Purchase Invoice and Sales Invoice.
2. Convert each allocation to company currency with the Payment Entry source/target exchange rate, matching ERPNext's base-allocation convention.
3. Lock linked invoices in sorted order during `before_validate`, before native validation and document updates.
4. Read eligible committed reference rows with `docstatus = 1`, excluding the current Payment Entry. Cancelled documents are excluded naturally; amendments therefore count only their active version.
5. Read the committed rows through an independent connection. This avoids stale repeatable-read snapshots without adding row/gap-lock contention to the submitting transaction.
6. Evaluate each invoice independently. One Payment Entry with two invoices does not add their exposures together; the highest required authority across the invoices wins.
7. Store prior submitted amount, current allocation and cumulative exposure in the hidden snapshot and Approval Request details. Any external exposure change invalidates stale approval.
8. Prefer a matching mode-specific rule over a general rule of the same payment type. This permits an isolated ₹20,000 test mode without changing existing Bank thresholds of ₹500 and ₹1,000.

**Browser evidence:** PAY-F04-A through PAY-F04-F verify second-payment escalation, inclusive ₹20,000 boundary, ₹20,001 escalation, separate and multiple invoices, cancelled-payment exclusion, and concurrent two-user submission. Evidence file: `payment-cumulative-verification-results.json`.

## 4. Configuration changes

| DocType / Record | Change | Reason |
|---|---|---|
| Branch `URY` / Payment Approval Rules | Added Electricity L1 Finance Head and Internet L1 Finance Head | Configurable utility routing |
| Mode of Payment | Added `URY Test Bank 20000`, type Bank | Isolated cumulative-threshold testing |
| Branch `URY` / Payment Approval Rules | Added mode-specific Bank L1 ₹20,000 URY Manager and L2 final Finance Head | Cumulative tests without changing existing Bank limits |
| Payment Entry Custom Fields | Added `custom_ury_payment_category` and hidden `custom_ury_payment_exposure_snapshot` | Explicit classification and approval binding |
| Patch v3_54 | Creates the two new Custom Fields through the existing setup helper | Reliable installation and migration |

Existing Bank thresholds, default Advance approver, Purchase rules, Expense rules and Backdated roles were not changed.

## 5. Database and accounting impact

- No existing submitted business transaction was edited or cancelled to make a test pass.
- No approval request or log was manually approved, rejected, deleted or updated through SQL.
- New browser test Payment Entries, Purchase Invoices, Employee Advances and Approval Requests were created through Desk/API and retained for verification.
- Only a newly created test Payment Entry was cancelled in PAY-F04-E to verify exclusion of cancelled allocations.
- Native over-allocation, closed-period, budget and stock/accounting validations remain active.
- The independent exposure reader performs only SELECT queries and closes its connection in `finally`.

## 6. Automated regression coverage

Current result: **95/95 integration tests passed** on `g1v16.localhost`.

New coverage includes category amounts, normal Bank isolation, Supplier and Employee Advances, Purchase Order advances, valid invoice-excess approval, cumulative threshold and boundary, cancellation, separate and multiple invoices, stale approval invalidation, concurrent payments, company-currency conversion, mode-specific precedence, native remark formatting, and controlled pre-lock-day behavior. Existing Purchase Price, Purchase Total, Expense, Backdated, security and native ERPNext validation tests all remain in the same suite.

## 7. Previously PARTIAL and NOT TESTED scenarios

| Scenario | Result | Evidence |
|---|---|---|
| Zero reference price | PASS | `PUR-ORD-2026-00080`: reference zero, native warning, no price-hike request |
| Alternate currency | PASS | `PUR-ORD-2026-00081`: USD reference 100, rate 100.5, conversion rate 65.1; only independent purchase-total request |
| Alternate UOM | PASS | `PUR-ORD-2026-00082`: stock-UOM price 100 × factor 10 = reference 1000; warning at 1005 |
| Pre-lock-day | PASS in browser and exact-boundary integration | `ACC-JV-2026-00034`; finalized November entry submitted on 1 December before 5 December activation; no system clock change |
| Native closed Accounting Period | PASS | `URY-APPROVAL-TEST-2026 NATIVE-2020-01-01 - U`: Journal Entry blocked by native ERPNext |
| Different-invoice cumulative exposure | PASS | PAY-F04-D, two independent exposures of ₹16,000 |
| Cancelled-payment exclusion | PASS | PAY-F04-E, cancelled `ACC-PAY-2026-00113` excluded |
| Concurrent cumulative payments | PASS | PAY-F04-F, one payment blocked at ₹21,000 |

## 8. Remaining limitations

- Direct allocation above invoice outstanding is intentionally not an approvable transaction. Finance approval applies only to the valid invoice-plus-unallocated-advance route.
- Pre-lock-day behavior has now passed a real-time browser test using finalized November on 1 December before its 5 December activation. No system clock was changed.
- Generic Statutory and Utility categories are supported by the field, but only Electricity and Internet rules were configured and browser-tested on URY. Additional categories require their own Branch rules.


## 9. Backdated follow-up — BD-AUDIT-01

| Defect ID | Root Cause | File / Function | Fix | Automated Test | Browser Test | Status |
|---|---|---|---|---|---|---|
| BD-AUDIT-01 | `finalize_period` cleared reopen actor/time | `ury/ury/approval/periods.py` / `finalize_period` | Preserve `reopened_by`, `reopened_at`, and remarks when refinalizing | `test_locked_period_requires_approval_and_alert` checks retained actor/time | October `URY-LOCK-01505` reopened and refinalized with history visible | PASS |

The two earlier December failures were not production defects: their expectations ignored the configured day-5 activation. Tests now use the exact activation date and a new day-before/day-of boundary case. Current full-suite result is **103/103 passed**. Current browser evidence covers pre-finalization, finalization, pre-lock-day, active-lock blocking, approval, rejection, alerts, current period, native closed-period validation, reopening, and audit-preserving refinalization.
