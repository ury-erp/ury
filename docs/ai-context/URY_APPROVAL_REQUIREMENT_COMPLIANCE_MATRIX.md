# URY Approval & Control — Requirement Compliance Matrix

Audit date: 2026-12-03  
Site: `uryv16.localhost`  
Actual application branch: `feature/approval-control-system-v16`  
Final regression: **109/109 integration tests passed**.

Matrix totals: **72 PASS, 3 FAIL, 5 PARTIAL, 0 NOT TESTED, 0 BLOCKED — 80 requirements**.

PASS means the stated requirement was demonstrated by implementation tracing and the listed browser/integration evidence. It does not rely only on an enabled Branch field. PARTIAL and FAIL reasons are stated explicitly. This matrix does not declare blanket compliance while non-PASS acceptance items remain.

## 1. Purchase Price Hike

| Requirement | Implementation Location | Configuration Field | Browser Test | Result | Evidence |
|---|---|---|---|---|---|
| Warning amount is configurable | `purchases.py::_evaluate_row`, `_crosses` | Item `custom_ury_warning_price_limit` | PH below/warning cases on GB/GAR/GING/SFOIL/PZABASE | PASS | `PUR-ORD-2026-00137`–`00150`; warning-only saved snapshots |
| Warning percentage is configurable | `purchases.py::_evaluate_row`, `_crosses` | Item `custom_ury_warning_percentage_limit` | Same five-Item suite | PASS | Percentage-only warnings on GAR/GING/SFOIL/PZABASE |
| Approval amount is configurable | `purchases.py::_crosses_limit` | Item child `approval_price_limit` | PH-3L-AMOUNT-CLEAN | PASS | `PUR-ORD-2026-00180` / `URY-APR-02736`, Level 2 Finance Head |
| Approval percentage is configurable | `purchases.py::_crosses_limit` | Item child `approval_percentage_limit` | PH-3L-PERCENT-CLEAN | PASS | `PUR-ORD-2026-00181` / `URY-APR-02738`, Level 2 Finance Head |
| Each authority level has its own amount and percentage limits | `purchases.py::_evaluate_row` | `custom_ury_price_approval_limits` rows | Three-level clean suite | PASS | Each clean request contains all three rows and trigger results |
| Number of authority levels is configurable | `config.py::get_approval_levels`; `purchases.py::_evaluate_row` | Branch `custom_ury_purchase_approval_levels` | Alpha three levels; Beta two levels | PASS | `PUR-ORD-2026-00182`–`00184` use Level 3; `00187` uses Beta Level 2 |
| Approver at every level is configurable | `config.py::_level_dict`; `service.py::_validate_approver` | `URY Purchase Approval Level.approver_role` | URY Manager, Finance Head and URY Owner sessions | PASS | Level 3 decisions by `approval.level3@ury.local`; no role substitution |
| Higher amount or percentage authority wins | `purchases.py::_evaluate_row` | Level-wise Item limits | Mixed clean cases | PASS | `PUR-ORD-2026-00182` / `00183` both route to Level 3 |
| Amount-only escalation | `purchases.py::_evaluate_row` | L1 10/90%, L2 20/95%, L3 30/99% | ₹1015 against ₹1000 reference | PASS | `URY-APR-02736`; amount crossed only at L1, selected L2 |
| Percentage-only escalation | `purchases.py::_evaluate_row` | L1 100/10%, L2 200/20%, L3 300/30% | ₹1110 against ₹1000 reference | PASS | `URY-APR-02738`; percentage crossed only at L1, selected L2 |
| Amount at L1 and percentage at L2 | `purchases.py::_evaluate_row` | L1 10/99%, L2 20/1%, L3 30/2% | ₹1015 against ₹1000 | PASS | `URY-APR-02740`; selected Level 3 URY Owner |
| Percentage at L1 and amount at L2 | `purchases.py::_evaluate_row` | L1 100/1%, L2 1/20%, L3 2/30% | ₹1015 against ₹1000 | PASS | `URY-APR-02742`; selected Level 3 URY Owner |
| Item-level configuration takes precedence over Item Group | `purchases.py::validate` reads `frappe.get_cached_doc("Item", row.item_code)` | Item fields; no Item Group lookup | LMN in controlled VEGETABLES group | PASS | `PUR-ORD-2026-00152`; no Item Group fallback/request |
| Price configuration resolves from transaction Branch | `documents.py::approval_branch`; `purchases.py::_branch_price_list` | `custom_ury_branch`, Branch buying price list and levels | Same Item on Alpha/Beta | PASS | Alpha `PUR-ORD-2026-00186`: reference 1000/L3 Owner; Beta `00187`: reference 2000/L2 Finance |
| No purchase approval level/role/threshold is hard-coded | `config.py`, `purchases.py`, `purchase_totals.py` | Branch and Item rows | Three-level/two-Branch suite | PASS | Roles and limits vary by isolated configuration; first/final indexes are not fixed numeric levels |
| Reference currency and UOM conversion work | `purchases.py::_capture_price_snapshot`, `_price_list_price` | Item Price currency/UOM and document conversion | PH-CURRENCY/UOM | PASS | `PUR-ORD-2026-00165` reference USD100; `00166` reference USD1000 at factor 10 |
| Missing reference behavior is explicit | `purchases.py::_evaluate_row` | Last Purchase Rate/Item Price | PH-08 | PASS (documented fail-open) | `PUR-ORD-2026-00154`: warning, no price-hike request; business policy is fail-open |

## 2. Payments Above RM Limit and Payment Approval

| Requirement | Implementation Location | Configuration Field | Browser Test | Result | Evidence |
|---|---|---|---|---|---|
| Bank thresholds are independent per Branch | `config.py::get_payment_levels` | Branch payment child `threshold` | Alpha/Beta Bank boundary suite | PASS | Alpha ₹1000/₹2000; Beta ₹5000, with different results at equivalent amounts |
| ₹100,000 is only a configurable default | `config.py::get_payment_levels`; `setup.py` | `custom_ury_default_bank_threshold` | Existing default and ₹500/₹1000 live rules | PASS | Live Bank uses configured rows; default is used only for zero/missing Bank rule limit |
| Every authority level has configurable threshold | `config.py::get_payment_levels` | Payment child `threshold` | Alpha three-level Bank suite | PASS | `ACC-PAY-2026-00150`–`00153`: L1 exact, L2 lower/exact, L3 above |
| Every level has configurable approver | `config.py::_level_dict` | `approver_role` | Alpha/Beta sessions | PASS | URY Manager, Finance Head and URY Owner used as configured |
| Cash default approver is configurable | `config.py::get_payment_levels` | `custom_ury_cash_approver_role` | Alpha/Beta Cash ₹100 | PASS | Alpha `ACC-PAY-2026-00157` Manager; Beta `00158` Finance Head |
| Advance default approver is configurable | `config.py::get_payment_levels` | `custom_ury_advance_approver_role` | Alpha/Beta Supplier Advance ₹100 | PASS | Alpha `ACC-PAY-2026-00159` Finance; Beta `00160` Manager |
| Electricity uses its specific rule | `config.py::get_payment_type`, `get_payment_levels` | `custom_ury_payment_category`; Electricity row | ₹1000/₹10000/₹100000 | PASS | `ACC-PAY-2026-00127`, `00129`, `00131`; Finance Head each time |
| Internet uses its specific rule | Same | Internet row | ₹1000/₹10000/₹100000 | PASS | `ACC-PAY-2026-00128`, `00130`, `00132`; Finance Head each time |
| Supplier Advance does not use general Bank | `config.py::get_payment_type` | Advance fallback or Supplier Advance rule | Unallocated Supplier Pay | PASS | `ACC-PAY-2026-00135` / Alpha/Beta advance cases; classification Supplier Advance |
| Specific payment types match correctly | `config.py::get_payment_type` | Payment Type and optional category | Bank/Cash/Utility/Advance suite | PASS | Classification stored in `custom_ury_payment_exposure_snapshot` |
| Specific Mode of Payment rules apply | `config.py::get_payment_levels` | `mode_of_payment` | `URY Test Bank 20000` ₹10000/₹20000/₹20001 | PASS | `ACC-PAY-2026-00124`–`00126`; Manager/Manager/Finance |
| Specific rules do not fall through to general Bank | `config.py::get_payment_levels`: `specific_rows or candidate_rows` | Specific mode/category rows | Special-mode and utility suite | PASS | Specific candidates replace general candidates; no accidental general routing |
| Zero-threshold behavior is defined | `config.py::get_payment_levels` | `threshold`, default Bank limit | Utility zero and final Bank zero cases | PASS | Zero on non-final Bank uses Branch default; single/final rule remains final authority |
| Amount boundaries and escalation are correct | `config.py::get_payment_levels` | Branch rows | ₹400/500/750/1000/1500 and special-mode boundaries | PASS | `ACC-PAY-2026-00119`–`00126`; inclusive limits and final escalation verified |
| No payment threshold or approver role is hard-coded at runtime | `config.py` | Branch rules/defaults | Two-Branch payment suite | PASS | Different roles/limits/defaults used; setup defaults remain editable configuration |
| Same invoice split payments use cumulative exposure | `config.py::_invoice_exposures` | Per-invoice submitted allocation + current allocation | ₹15000 + ₹15000 against ₹30000 invoice | PASS | `ACC-PAY-2026-00137` Manager then `00138` Finance at ₹30000 |
| Different invoices remain independent | `config.py::_invoice_exposures` | Exposure grouped by reference DocType/name | Two ₹16000 exposures in one Payment Entry | PASS | `ACC-PAY-2026-00141`; not combined into ₹32000 |
| Cancelled payments are excluded | `config.py::_submitted_invoice_payments` | `docstatus = 1` | Cancel new first payment, then replacement | PASS | Cancelled `ACC-PAY-2026-00142`; replacement `00143` sees zero previous exposure |
| Partially allocated payments use current allocated amount | `config.py::_invoice_exposures` | Reference `allocated_amount` | Split and multi-invoice cases | PASS | Current allocation—not unrelated unallocated amount—is accumulated per invoice |
| Concurrent submissions cannot bypass exposure threshold | `payments.py::before_validate`; `config.py::lock_payment_invoices`, independent committed reader | Submitted Payment Entry Reference rows | Existing two-user race and integration regression | PASS | `test_concurrent_second_payments_cannot_bypass_cumulative_threshold`; previous PAY-F04-F |
| Cumulative source is submitted allocated payments | `config.py::_submitted_invoice_payments` | `docstatus = 1`; cancelled excluded | Split/cancel/concurrent cases | PASS | Browser snapshots show existing/current/cumulative amounts; committed reader avoids stale snapshots |
| Native over-allocation is preserved | ERPNext `validate_allocated_amount_with_latest_data` | Native invoice outstanding | ₹12000 allocated to ₹10000 invoice | PASS | `ACC-PINV-2026-00043`: native block before URY approval |
| Excess payment has valid accounting treatment | `config.py::get_payment_type`, `_set_payment_exposure_snapshot` | Unallocated Supplier Advance | ₹10000 allocated + ₹2000 unallocated | PASS | `ACC-PAY-2026-00136`; Finance Head approval and native submit |
| Direct Finance exception for invalid over-allocation is not claimed | Native ERPNext validation | No custom exception | Native block test | PASS (design boundary) | Invalid allocation is not an approvable transaction; use valid invoice-plus-advance route |

## 3. Expense Approval

| Requirement | Implementation Location | Configuration Field | Browser Test | Result | Evidence |
|---|---|---|---|---|---|
| Within-budget expense routes to RM | `budget.py::validate`: `levels[:1]` | Expense Level 1 URY Manager | EXP-01/02/05 | PASS | `HR-EAD-2026-00052`, `00053`, `00056`; exact remaining stays Level 1 |
| Over-budget expense routes to configured higher authority | `budget.py::validate`: `levels[-1:]` | Final Expense level | EXP-03 and Alpha/Beta over-budget | PASS | `HR-EAD-2026-00054` Finance; Alpha `00065` Owner; Beta `00066` Finance |
| Number of expense levels is configurable | `config.py::get_approval_levels` | `custom_ury_expense_approval_levels` | Alpha three levels/Beta two | PASS | Alpha over-budget selects Level 3; Beta selects Level 2 |
| Expense approver roles are configurable | `config.py::_level_dict`; `service.py::_validate_approver` | `URY Expense Approval Level.approver_role` | Actual role decisions | PASS | Manager, Finance and Owner decisions accepted only at their configured level |
| Each Branch uses its own expense levels | `documents.py::approval_branch`; `budget.py::validate` | Branch expense child table | Alpha/Beta within/over | PASS | Same account and budget amount, different final authorities |
| Correct Budget and Cost Centre are selected | `budget.py::_find_budget` | Account, Cost Center, posting date, Branch | Primary/secondary and Alpha/Beta | PASS | `BUDGET-00000042/43`; Alpha/Beta isolated Budgets and request details |
| Actuals and outstanding commitments are considered | `budget.py::available_budget` | Budget distribution, GL, PO/MR commitments, reservations | Integration and live budget cases | PASS | `test_consumed_reservations_do_not_double_count_actuals_or_po_commitments`; EXP-01–05 |
| Concurrent expenses cannot share available budget | `budget.py::_lock_budget`, `_other_reservations` | Reserved/Consumed reservations | Two concurrent ₹15000 advances | PASS | `HR-EAD-2026-00060/00061`: available ₹18900 then ₹3900, routes Manager/Finance |
| Missing Budget does not silently bypass approval | `budget.py::validate` | Applicable Budget | EXP-04 | PARTIAL | `HR-EAD-2026-00055`: visible warning and no expense request; Finance payment still required. Expense control is fail-open, so client must confirm whether warning is sufficient or submission should be blocked |
| No expense threshold/role is hard-coded | `budget.py`, `service.py` | Branch expense levels | Branch role tests plus source search | FAIL | Normal levels/roles are configurable, but `_is_within_budget_manager_self_approval` hard-codes `URY Manager` and Level 1 for the explicit exception |
| Sequential versus highest-only sequence is determined | `budget.py::validate` | First/final level selection | EXP-03, Alpha/Beta | PASS (design decision) | Current behavior is final-level-only, not sequential RM→Finance. This is the settled existing rule; a sequential requirement would be a behavior change |

## 4. Backdated Entries

| Requirement | Implementation Location | Configuration Field | Browser Test | Result | Evidence |
|---|---|---|---|---|---|
| P&L finalization is honored where configured | `periods.py::_locked_period` | `custom_ury_pnl_finalization_required` | November finalization and October active lock | PASS | `URY-LOCK-02379`; `ACC-JV-2026-00046` |
| Lock day is configurable per Branch | `periods.py::_locked_period` | `custom_ury_backdated_lock_day` | Controlled Alpha/Beta-style day 5/6 regression | PASS | `test_backdated_lock_day_uses_each_branch_configuration` |
| Correct month end is used | `periods.py::finalize_period`, `_locked_period` | Period start/end | November 1–30 inspection | PASS | November Period Lock and month-end integration assertion |
| On configured following-month day, finalized entries are blocked | `periods.py::_locked_period`, `before_submit` | Lock day 5 | Active October pending/rejection and controlled exact boundary | PASS | `ACC-JV-2026-00046/00047`; exact day-4/day-5 integration test |
| Blocked entries require configured approval | `periods.py::validate`; `service.py::assert_approved` | `custom_ury_backdated_approval_levels` | Finance Head approval/rejection | PASS | `URY-APR-02612` Approved; `URY-APR-02615` Rejected |
| Alert/notification is generated | `periods.py::validate`; `service.py::_notify_status_change` | Current approver/requester | Backdated and expense history | PASS | Pending/Approved Notification Logs verified per recipient; locked-period alert captured |
| Rejection keeps transaction blocked | `periods.py::before_submit` | Request status/hash | BD-07 | PASS | `ACC-JV-2026-00047` remains Draft; Submit denied/hidden |
| Current-period entries are not unnecessarily blocked | `periods.py::_locked_period` | Current-month check | BD-08 and integration December 1 boundary | PASS | `ACC-JV-2026-00043`; no backdated request |
| Native ERPNext restrictions are preserved | Native Accounting Period/GL validation | Native closed period/reporting currency | BD-09 and native reporting-currency reproduction | PASS | Closed 2020 period blocked; missing INR→AED rate remained blocked |
| No lock-day or approver role is hard-coded | `periods.py::_locked_period`, `_require_finance_head` | Branch lock day/backdated levels | Source audit plus Finance role tests | FAIL | Entry approver and lock day are configurable, but `_require_finance_head` unconditionally hard-codes Finance Head for finalize/reopen; no Branch-level administrator field exists |
| 4 December before lock day 5 | `periods.py::_locked_period` | Lock day 5 | Controlled integration only | PARTIAL | Day-4 integration assertion passed; real-time browser not run on 3 December and system clock was not changed |
| 5 December on lock day | Same | Lock day 5 | Controlled integration only | PARTIAL | Exact activation integration assertion passed; real-time browser evidence unavailable on 3 December |
| 6 December after lock day | Same | Lock day 5 | Controlled integration only | PARTIAL | Day-6 integration assertion added and passed; real-time browser evidence unavailable |
| Entry dated 30 November | Same | Finalized November period end | Controlled month-end integration and existing live backdated flows | PASS | `test_finalized_period_respects_exact_lock_day_boundary` includes 30 November |
| Entry dated 1 December | Same | Current-month boundary | Existing current-period browser evidence and integration | PASS | `ACC-JV-2026-00037`; current-month integration assertion passed |

## 5. General Branch-wise Configuration and Common Engine

| Requirement | Implementation Location | Configuration Field | Browser Test | Result | Evidence |
|---|---|---|---|---|---|
| Master switch enables configured controls | `config.py::control_enabled` | `custom_ury_master_approval_control` | GEN-01 | PASS | All enabled controls produced requests; disabled feature tests remained independent |
| Individual feature switches are independent | `config.py::ENABLE_FIELDS` and transaction hooks | Purchase/Payment/Expense/Backdated switches | GEN-04-PAYMENT/PURCHASE/EXPENSE/BACKDATED-OFF | PASS | One feature disabled at a time; all restored to 1 |
| Transaction Branch resolution is reliable | `documents.py::document_branches`, `approval_branch` | Parent/child native or URY Branch, Cost Center, Warehouse | Alpha/Beta runtime and native-JE tests | PASS | No cross-Branch rule use; mixed-Branch submissions rejected by `validate_mixed_branch` |
| Two Branches use different runtime rules | `config.py::get_approval_levels`, `get_payment_levels`; `budget.py` | Alpha/Beta configuration | Three-level purchase, Bank, Cash, Advance and Expense tests | PASS | `URY Audit Alpha` and `URY Audit Beta` isolated records; URY was not overwritten |
| Approval request creation and duplicate prevention | `service.py::request_approval`, `_update_open_request` | Document hash/control/plan | Repeated saves and modification tests | PASS | Open request reused; changed approval invalidates old and creates replacement |
| Approval authorization is server-enforced | `service.py::_validate_approver`, `decide_approval` | Current plan role/user and enabled User | GEN-03 and role-specific decisions | PASS | HTTP 403 for non-approver; no decision button; configured approver succeeds |
| Self-approval prevention follows policy | `service.py::_validate_approver`, `_is_within_budget_manager_self_approval` | `custom_ury_allow_self_approval` plus explicit exception | Manager/Finance payment and Manager within-budget advance | PARTIAL | General self-approval blocked; within-budget Manager exception is allowed and hard-coded, requiring a business decision |
| Approval invalidation tracks business changes | `service.py::document_hash`, `invalidate_requests` | Document version hash | PO/PE/Advance amount/rate changes | PASS | `PUR-ORD-2026-00160`, `ACC-PAY-2026-00145`, `HR-EAD-2026-00058`; native derived rate refresh fixed |
| Approval history and notifications are retained | `service.py::_append_log`, `_notify_status_change` | Approval Log/Notification Log | HIST-01 and backdated requests | PASS | Actors/actions/recipients verified; recipient-scoped list permissions preserved |
| No hard-coded usernames or real Branch names in approval logic | Source search of `ury/ury/approval/*.py` | Runtime Branch document | Two-Branch tests | PASS | No production user email or URY Branch constant is used for approver selection; isolated fixtures use test IDs only |
| No approval roles are hard-coded anywhere in policy | Source search; `periods.py::_require_finance_head`; `service.py::_is_within_budget_manager_self_approval` | No fields for these two policy exceptions | Source audit and actual role sessions | FAIL | Finance Head period administration and URY Manager within-budget exception are unconditional role names |
| Desk actions appear only for the current authorized approver | `service.py::get_document_approvals`; `approval_documents.js`; `ury_approval_request.js` | Source read permission and current role | PO/PE/Advance/JE Desk checks | PASS | Approve/Reject/Request Changes and Submit visibility follow request state and role |
| Final accounting/stock lifecycle remains native | Transaction hooks plus ERPNext submit | Native GL/SLE and budget records | PO/PR/PI, Payment, Advance and JE submissions | PASS | 90 retained audit documents in prior register; all GL-bearing records balanced; PR stock entry verified |

## 6. Final acceptance statement

Three-level purchase routing and two-Branch isolation are now browser-proven. The four historical payment defects remain corrected, and 109 integration tests pass. Blanket compliance is **not** declared because:

1. Two policy paths contain unconditional role names: Finance Head for period finalize/reopen and URY Manager for the within-budget self-approval exception.
2. Missing Budget is visibly warned but fails open for expense approval; the client must confirm whether that is acceptable or must block.
3. Exact 4/5/6 December behavior has controlled integration evidence, not real-time browser evidence on those dates.
4. Expense over-budget routing is final-level-only, not sequential. This is documented actual behavior; changing it requires explicit client confirmation.

Detailed analysis: `URY_APPROVAL_CONTROL_GAP_AUDIT.md`. Repetition steps: `URY_APPROVAL_CONTROL_MANUAL_TEST_GUIDE.md`. Defects and resolutions: `URY_APPROVAL_CONTROL_DEFECT_REPORT.md`.


## 7. Post-enhancement acceptance statement (2026-12-04)

The approved URY v16 Approval Control enhancement has been implemented and verified:

- Obsolete Purchase Approval settings (`Allow Requester Self-Approval`, `Branch Buying Price List`, `Allow Within-Budget Self-Approval`) were removed from Branch configuration and backend logic.
- Purchase Approval limits are now validated as positive and strictly increasing; the highest applicable level only is required.
- Payment Approval Rules share the same threshold logic, make Payment Type optional, treat blank Payment Type as the default rule, and allow the native workflow to continue when no configured level applies.
- Expense Approval Levels were replaced with two configurable roles (`Expense Up to Budget Approval`, `Expense Above Budget Approval`); routing uses actual ERPNext Budget availability.
- Self-approval is unconditionally denied.
- Price-hike reference fallback is Last Purchase Rate → document `buying_price_list` → `Standard Buying`; a creation-date guard prevents ERPNext's auto-created Item Prices from bypassing approval.
- Budget Period Closing and backdated-entry approval logic are preserved.

Automated verification:

- `ury.ury.approval.test_approval_controls`: 107 tests — **PASS**
- `ury.ury.approval.test_approval_screenshot_matrix`: 21 tests — **PASS**
- `ury.ury.approval.test_approval_notifications`: 5 tests — **PASS**

Known residual gap: `periods.py::_require_finance_head` still hard-codes `Finance Head` for period finalize/reopen administration. This is unrelated to entry approval and remains a documented policy exception.

The prior FAIL items for hard-coded `URY Manager` within-budget self-approval and multi-level expense routing are now resolved by the new two-role expense design and the removal of self-approval settings.
