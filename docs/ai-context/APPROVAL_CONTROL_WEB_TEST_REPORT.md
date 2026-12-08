# URY Approval & Control System — Real-Data Browser Test Report

Test identifier: `URY-APPROVAL-TEST-2026`

## 0. Current Defect Remediation Status

All four original payment failures now have browser-verified corrections, and the original overpayment PARTIAL case has a safe native accounting route. Current integration result: **95/95 tests passed** on `feature/approval-control-system-v16`.

- PAY-F01: Electricity and Internet use explicit, Branch-configurable categories and Finance Head approval; normal Bank routing is unchanged.
- PAY-F02: Supplier Advances use the configurable Advance approver; Employee Advance and normal Supplier payments retain their existing routes.
- PAY-F03: Direct over-allocation remains blocked. The valid route allocates up to outstanding and leaves the excess as an unallocated Supplier Advance requiring Finance Head approval.
- PAY-F04: Per-invoice cumulative exposure, cancellation, multiple invoices, company-currency conversion, stale-approval invalidation, and concurrent payment protection all passed.
- New defect and edge browser scenarios: **29 PASS, 0 FAIL, 0 PARTIAL, 1 NOT TESTED**. The remaining browser case is pre-lock-day behavior, which passed a controlled-clock integration test instead.
- Full Purchase Price Hike and Purchase Approval browser regressions also passed. See the final acceptance section for the complete regression totals and record references.

Root causes and implementation details are in `APPROVAL_CONTROL_DEFECT_INVESTIGATION.md`. Repetition steps are in `APPROVAL_CONTROL_MANUAL_TEST_GUIDE.md`.

## 1. Initial Executive Summary (Historical)

Five approval areas were inspected, configured where necessary, and exercised through Chrome on `uryv16.localhost` using existing local business records. Supporting SQL inspection was used only for verification; approvals were decided through the URY approval API/buttons, never by changing status through SQL.

| Result | Count | Meaning |
|---|---:|---|
| PASS | 51 | Complete expected browser flow verified |
| FAIL | 4 | Requirement not met: Electricity, Internet, Supplier Advance default, split-payment cumulative escalation |
| PARTIAL | 1 | Overpayment is blocked by native ERPNext, but no Finance Head escalation exists |
| NOT TESTED | 7 | No suitable real data, time-bound behavior, or absent cumulative logic |
| **Total listed** | **63** | |

Initial automated regression result: **85/85 integration tests passed**. Browser security checks for unauthorized approval and requester self-approval also passed.

Critical blockers for the implemented core flows: **none**. Remaining functional gaps are in payment classification and cumulative-payment routing.

## 2. Environment Details

| Setting | Verified value |
|---|---|
| Site | `uryv16.localhost` |
| Company / Branch | `URY IN` / `URY` |
| Currency | INR |
| Frappe | 16.60.2 |
| ERPNext | 16.54.0 |
| HRMS | 16.53.1 |
| URY | 3.0.0-beta.2 |
| Requested Git branch | `feature/approval-control-system-v16` (supersedes the initial `ury` request) |
| **Verified Git branch** | **`feature/approval-control-system-v16`** |
| Git commit | `8f6f68314 docs: record item price control verification` |
| Upstream tracking | `upstream/feature/approval-control-system-v16` at the same commit |
| Requester | `Administrator` |
| Level 1 approver | `ury.manager@ury.local` — URY Manager |
| Level 2 approver | `finance.head@ury.local` — Finance Head |
| Unauthorized persona | `res.test@ury.local` — URY Manager, not Finance Head |
| Supplier / Employee | `ABC` / `HR-EMP-00001` |
| Buying Price List | Document fallback: `Standard Buying`; Branch field is empty |

The browser audit began while the worktree was on `fix/shawaya-kot-print-job`. The worktree was subsequently switched to `feature/approval-control-system-v16` with the uncommitted approval work preserved. The final regression validation below was rerun on the corrected target branch.

## 3. Implementation Matrix

| Feature | Configuration Exists | Backend Logic Exists | UI Exists | Tested | Classification |
|---|---|---|---|---|---|
| Purchase Price Hike | Item + Branch levels | Complete | Pricing tab, warnings, labelled requests | Browser + integration | Complete |
| Purchase Approval | Existing ₹500 / unlimited levels | Complete | PO/PR/PI actions and status | Browser + integration | Complete |
| Payment Approval | Enabled; Bank type added during test | Core routing complete | Payment Entry and Advance actions | Browser + integration | Partially implemented: statutory, supplier-default and cumulative gaps |
| Expense Approval | Existing two levels | Complete | Employee Advance, Budget reservations | Browser + integration | Complete |
| Backdated Control | Enabled and one Finance level added | Complete | Period Lock, alert, approval, reopen | Browser + integration | Complete; two time/data-dependent cases not browser-tested |

## 4. Configuration Audit

### Existing configuration retained

| Area | Existing setting |
|---|---|
| Master Approval Control | Enabled |
| Purchase Approval | Enabled; L1 ₹500 / URY Manager; final L2 ₹0 / Finance Head |
| Payment Approval | Enabled; default bank fallback ₹100,000; Cash and Advance defaults Finance Head |
| Expense Approval | Enabled; L1 URY Manager, L2 Finance Head |
| Self-approval | Disabled |
| Backdated lock | Day 5; P&L finalization required |

### Changes made during testing

| DocType / Record | Field | Previous | New | Reason |
|---|---|---|---|---|
| Item: GB, GAR, GING, SFOIL, PZABASE | Enable Price Control | 0 | 1 | Task-1 local test configuration |
| Same five Items | Warning and level-wise limits | Empty/zero | Local test values below | Explicitly labelled test limits, not production thresholds |
| Item: Chicken Fried Rice | Price-control fields | Disabled/empty | Warning 1/5%; L1 5/10%; L2 10/20% | Missing-reference edge test only |
| Branch: URY / Payment Levels | Payment Type | Empty | `Bank` | Existing rows could not match Bank payments |
| Branch: URY / Backdated Control | Enable Backdated Control | 0 | 1 | Task-5 required control |
| Branch: URY / Backdated Levels | Approver rows | Empty | L1 Finance Head | Minimum exception-approver configuration |
| Stock Settings | `update_existing_price_list_rate` | 1 | Temporary 0, restored to 1 | Prevent test POs from rewriting real Item Prices |
| Cost Centers | New isolated records | — | URY Approval Annual / Annual Other | Branch-linked budget isolation |
| Budgets | New isolated records | — | BUDGET-00000005 ₹150,000 and BUDGET-00000006 ₹20,000 | No suitable existing URY IN Budget |
| Branch: URY / Payment Rules | Electricity and Internet approvers | Empty | L1 Finance Head for each category | Configurable statutory/utility routing |
| Mode of Payment | `URY Test Bank 20000` and mode-specific Branch rules | — | L1 ₹20,000 URY Manager, final L2 Finance Head | Cumulative tests without changing existing Bank thresholds |
| Payment Entry Custom Fields | Category and exposure snapshot | Empty | Installed through patch v3_54 | Classification and cumulative approval binding |
| Item Price `rflnbvn4fa` | Zero-reference test record | 0 → temporary 35 → 0 | Restored to 0 | Native auto-update isolation; Stock Settings restored to 1 |
| Item Price `dmk6os6pkr` | GB reference during regression setup | 116 | Restored to original 100 | Native auto-update changed the reference during browser setup |
| Accounting Period | `URY-APPROVAL-TEST-2026 NATIVE-2020-01-01 - U` | — | Closed only Journal Entry on 2020-01-01 | Isolated native closed-period browser test |

`BUDGET-00000001` through `BUDGET-00000004` were initial fixture attempts with monthly distribution and were not used for passing results. They remain in the test register for transparency.

## 5. Task-wise Test Results

# TASK-1 — Purchase Price Hike

### Reference and configuration

| Item | Item Name / Group | Reference | Last Purchase Rate | Warning amount / % | L1 amount / % | L2 amount / % |
|---|---|---:|---:|---:|---:|---:|
| GB | Grill Box / COMBOS | ₹100 | ₹100 | 5 / 3% | 15 / 20% | 30 / 30% |
| GAR | Garlic / VEGETABLES | ₹30 | ₹1.14 | 8 / 4% | 20 / 10% | 25 / 20% |
| GING | Ginger / VEGETABLES | ₹30 | ₹1.14 | 4 / 2% | 10 / 15% | 20 / 25% |
| SFOIL | Sunflower Oil / GROCERY | ₹77 | ₹2.92 | 6 / 3% | 18 / 9% | 30 / 15% |
| PZABASE | PIZZA-BASE / PROCESSED | ₹50 | ₹1.90 | 12 / 5% | 30 / 15% | 40 / 25% |

Reference selection uses buying `Item Price`, not `last_purchase_rate`. Comparison uses the item-row `rate`, with currency/UOM normalization and a server-captured snapshot. All five references remained unchanged after testing.

### Test ID: PH-GB-01

**Scenario:** GB below warning. **Objective:** Confirm no unnecessary warning or approval.

**Preconditions:** GB enabled with the above limits. **Test Data:** Reference ₹100; new rate ₹101; supplier ABC; requester Administrator.

**Steps Executed:**
1. Opened GB Pricing and saved configuration.
2. Reopened and verified persistence.
3. Created and saved a Purchase Order at ₹101.

**Expected Result:** No warning or request. **Actual Result:** No warning and no approval request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00048`.

**Screenshots/Evidence:** `PH-config-GB.png`. **Backend Verification:** Zero requests for this PO.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-GB-02

**Scenario:** GB warning only. **Objective:** Verify warning without unnecessary approval.

**Preconditions:** Same as PH-GB-01. **Test Data:** Rate ₹106; difference ₹6 / 6%.

**Steps Executed:** Created and saved the PO.

**Expected Result:** Orange warning, no approval. **Actual Result:** Warning displayed; no request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00049`.

**Screenshots/Evidence:** `PH-GB-warning.png`. **Backend Verification:** Zero `purchase_price` requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-GB-03

**Scenario:** GB amount-only approval crossing. **Objective:** Verify amount limit routes to Level 2.

**Preconditions:** L1 amount ₹15 and percentage 20%. **Test Data:** Rate ₹116; difference ₹16 / 16%.

**Steps Executed:**
1. Saved PO and reviewed request.
2. Finance Head approved.
3. Submitted through `frappe.client.submit` in the browser.

**Expected Result:** Level 2 request, blocked before approval, allowed after approval. **Actual Result:** Exactly as expected; PO submitted.

**Approval Request Reference:** `URY-APR-01354`. **Approver:** `finance.head@ury.local`. **Source Document Reference:** `PUR-ORD-2026-00050`.

**Screenshots/Evidence:** `PH-GB-submitted.png`, approval screenshot under `purchase_price-URY-APR-01354-*`. **Backend Verification:** One request, Approved Level 2; docstatus 1.

**Status:** PASS. **Issue or Observation:** No duplicate request. **Next Action:** None.

### Test ID: PH-GAR-01

**Scenario:** GAR below warning. **Objective:** No warning or request.

**Preconditions:** GAR configured. **Test Data:** Reference ₹30; rate ₹30.50.

**Steps Executed:** Configured, reopened, saved PO.

**Expected Result:** No action. **Actual Result:** No warning or request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00051`.

**Screenshots/Evidence:** `PH-config-GAR.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-GAR-02

**Scenario:** GAR warning only. **Objective:** Percentage warning without approval.

**Preconditions:** GAR configured. **Test Data:** Rate ₹32; difference ₹2 / 6.67%.

**Steps Executed:** Saved PO.

**Expected Result:** Warning only. **Actual Result:** Warning; no request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00052`.

**Screenshots/Evidence:** `PH-GAR-warning.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-GAR-03

**Scenario:** GAR amount and percentage approval. **Objective:** Finance Head approval and submit.

**Preconditions:** GAR configured. **Test Data:** Rate ₹51; difference ₹21 / 70%.

**Steps Executed:** Saved PO, approved as Finance Head, submitted as Administrator.

**Expected Result:** Level 2 approval required. **Actual Result:** Level 2 approved; PO submitted.

**Approval Request Reference:** `URY-APR-01357`. **Approver:** Finance Head. **Source Document Reference:** `PUR-ORD-2026-00053`.

**Screenshots/Evidence:** `PH-GAR-submitted.png`. **Backend Verification:** One approved request.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-GING-01

**Scenario:** GING below warning. **Objective:** No warning or request.

**Preconditions:** GING configured. **Test Data:** Reference ₹30; rate ₹30.50.

**Steps Executed:** Configured and saved PO.

**Expected Result:** No action. **Actual Result:** No warning/request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00054`.

**Screenshots/Evidence:** `PH-config-GING.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-GING-02

**Scenario:** GING warning only. **Objective:** Warning without approval.

**Preconditions:** GING configured. **Test Data:** Rate ₹31; difference ₹1 / 3.33%.

**Steps Executed:** Saved PO.

**Expected Result:** Warning only. **Actual Result:** Warning; no request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00055`.

**Screenshots/Evidence:** `PH-GING-warning.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-GING-03

**Scenario:** GING percentage-only approval. **Objective:** Crossing only percentage still routes higher.

**Preconditions:** L1 amount ₹10 and percentage 15%. **Test Data:** Rate ₹35; difference ₹5 / 16.67%.

**Steps Executed:** Saved PO, approved as Finance Head, submitted.

**Expected Result:** Level 2 request even though amount is below limit. **Actual Result:** Level 2 approved and submitted.

**Approval Request Reference:** `URY-APR-01360`. **Approver:** Finance Head. **Source Document Reference:** `PUR-ORD-2026-00056`.

**Screenshots/Evidence:** `PH-GING-submitted.png`. **Backend Verification:** One approved Level 2 request.

**Status:** PASS. **Issue or Observation:** OR rule confirmed. **Next Action:** None.

### Test ID: PH-SFOIL-01

**Scenario:** SFOIL below warning. **Objective:** No warning or request.

**Preconditions:** SFOIL configured. **Test Data:** Reference ₹77; rate ₹78.

**Steps Executed:** Configured and saved PO.

**Expected Result:** No action. **Actual Result:** No warning/request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00057`.

**Screenshots/Evidence:** `PH-config-SFOIL.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-SFOIL-02

**Scenario:** SFOIL warning only. **Objective:** Percentage warning without approval.

**Preconditions:** SFOIL configured. **Test Data:** Rate ₹80; difference ₹3 / 3.90%.

**Steps Executed:** Saved PO.

**Expected Result:** Warning only. **Actual Result:** Warning; no request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00058`.

**Screenshots/Evidence:** `PH-SFOIL-warning.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-SFOIL-03

**Scenario:** SFOIL amount and percentage approval. **Objective:** Finance Head approval and submit.

**Preconditions:** SFOIL configured. **Test Data:** Rate ₹96; difference ₹19 / 24.68%.

**Steps Executed:** Saved PO, approved, submitted.

**Expected Result:** Level 2 approval. **Actual Result:** Approved and submitted.

**Approval Request Reference:** `URY-APR-01363`. **Approver:** Finance Head. **Source Document Reference:** `PUR-ORD-2026-00059`.

**Screenshots/Evidence:** `PH-SFOIL-submitted.png`. **Backend Verification:** One approved request.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-PZABASE-01

**Scenario:** PZABASE below warning. **Objective:** No warning or request.

**Preconditions:** PZABASE configured. **Test Data:** Reference ₹50; rate ₹51.

**Steps Executed:** Configured and saved PO.

**Expected Result:** No action. **Actual Result:** No warning/request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00060`.

**Screenshots/Evidence:** `PH-config-PZABASE.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-PZABASE-02

**Scenario:** PZABASE warning only. **Objective:** Warning without approval.

**Preconditions:** PZABASE configured. **Test Data:** Rate ₹54; difference ₹4 / 8%.

**Steps Executed:** Saved PO.

**Expected Result:** Warning only. **Actual Result:** Warning; no request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00061`.

**Screenshots/Evidence:** `PH-PZABASE-warning.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-PZABASE-03

**Scenario:** PZABASE amount and percentage approval. **Objective:** Finance Head approval and submit.

**Preconditions:** PZABASE configured. **Test Data:** Rate ₹81; difference ₹31 / 62%.

**Steps Executed:** Saved PO, approved, submitted.

**Expected Result:** Level 2 approval. **Actual Result:** Approved and submitted.

**Approval Request Reference:** `URY-APR-01366`. **Approver:** Finance Head. **Source Document Reference:** `PUR-ORD-2026-00062`.

**Screenshots/Evidence:** `PH-PZABASE-submitted.png`. **Backend Verification:** One approved request.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PH-EXACT

**Scenario:** Exact approval boundary. **Objective:** Strictly-greater-than rule.

**Preconditions:** GB L1 amount ₹15 / percentage 20%. **Test Data:** Rate ₹115; difference exactly ₹15; percentage 15%.

**Steps Executed:** Saved PO.

**Expected Result:** Warning, but no approval. **Actual Result:** Warning; no request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00063`.

**Screenshots/Evidence:** Source PO. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** Exact equality does not cross. **Next Action:** None.

### Test ID: PH-GROUP-DISABLED

**Scenario:** Unconfigured Item in a controlled Item Group. **Objective:** No Item Group fallback.

**Preconditions:** GAR/GING configured in VEGETABLES; LMN remains unconfigured. **Test Data:** LMN rate ₹35.

**Steps Executed:** Saved PO.

**Expected Result:** No price-hike request. **Actual Result:** No request and no price-hike warning.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00064`.

**Screenshots/Evidence:** Source PO. **Backend Verification:** LMN price control remains disabled.

**Status:** PASS. **Issue or Observation:** Item Group is never consulted. **Next Action:** None.

### Test ID: PH-MISSING-REF

**Scenario:** Missing Standard Buying reference. **Objective:** Verify fail-open warning policy.

**Preconditions:** Chicken Fried Rice has no Standard Buying price; price control enabled. **Test Data:** Rate ₹15.

**Steps Executed:** Configured Item and saved PO.

**Expected Result:** Missing-price warning, no approval. **Actual Result:** Exact warning; no request; normal process may continue.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00065`.

**Screenshots/Evidence:** `PH-missing-reference-warning.png`. **Backend Verification:** Zero requests.

**Status:** PASS. **Issue or Observation:** Missing reference is fail-open. **Next Action:** Add a valid buying price if control is required.

### Test ID: PH-ZERO-CURRENCY-UOM

**Scenario:** Zero reference and alternate currency/UOM. **Objective:** Exercise additional conversions.

**Preconditions:** Requires real zero-rate or alternate-currency/UOM records.

**Steps Executed:** Data audit only; no artificial price was created.

**Expected Result:** Determined by implementation. **Actual Result:** No suitable real zero-rate or alternate conversion record was available.

**Approval Request Reference:** N/A. **Approver:** N/A. **Source Document Reference:** N/A.

**Screenshots/Evidence:** Data-selection audit. **Backend Verification:** All selected references are INR and use stock UOM.

**Status:** NOT TESTED. **Issue or Observation:** Zero-reference and alternate conversion paths remain unverified with real data. **Next Action:** Supply suitable records and repeat.

# TASK-2 — Purchase Approval

The Branch already had Master and Purchase Approval enabled. Level 1 is a ₹500 total threshold; Level 2 is the unlimited final approver. In this two-level setup, crossing a Level 1 item or total threshold routes to Level 2. A separate Level 1 approval decision is not applicable without changing the business configuration.

### Test ID: PUR-01

**Scenario:** Normal purchase at reference rate. **Objective:** Normal PO workflow without approval.

**Preconditions:** Branch configuration verified; GB price control enabled. **Test Data:** GB rate ₹100, supplier ABC.

**Steps Executed:** Created PO, confirmed no requests, submitted.

**Expected Result:** No approval and normal submit. **Actual Result:** No request; submitted.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00066`.

**Screenshots/Evidence:** `PUR-branch-purchase-configuration.png`. **Backend Verification:** Docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PUR-02

**Scenario:** Warning-only purchase. **Objective:** Warning does not trigger purchase approval.

**Preconditions:** Same as PUR-01. **Test Data:** GB rate ₹106.

**Steps Executed:** Saved and submitted PO.

**Expected Result:** Warning only; normal submit. **Actual Result:** Warning; no request; submitted.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00067`.

**Screenshots/Evidence:** Source PO. **Backend Verification:** Docstatus 1 and zero requests.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PUR-03

**Scenario:** Exact ₹500 purchase-total boundary. **Objective:** Total at Level 1 limit needs no approval.

**Preconditions:** Purchase total L1 ₹500. **Test Data:** GB ₹100 × 5 = ₹500.

**Steps Executed:** Confirmed no request and submitted.

**Expected Result:** No total approval. **Actual Result:** No request; submitted.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `PUR-ORD-2026-00068`.

**Screenshots/Evidence:** Source PO. **Backend Verification:** Docstatus 1.

**Status:** PASS. **Issue or Observation:** A direct Level 1 approval is not applicable in the current two-level routing. **Next Action:** None.

### Test ID: PUR-04

**Scenario:** Price hike and purchase total together. **Objective:** Both independent Level 2 approvals required.

**Preconditions:** GB reference ₹100; total threshold ₹500. **Test Data:** GB rate ₹501; two requests.

**Steps Executed:**
1. Saved PO and verified `purchase_total` and `purchase_price` requests.
2. Approved only Purchase Total and attempted submit; blocked.
3. Approved Price Hike and submitted again.

**Expected Result:** One approval cannot satisfy the other. **Actual Result:** Total-only submit blocked; both approved submitted.

**Approval Request Reference:** `URY-APR-01371` total; `URY-APR-01369` price. **Approver:** Finance Head for both. **Source Document Reference:** `PUR-ORD-2026-00069`.

**Screenshots/Evidence:** `PUR-04-both-approved-submitted.png`. **Backend Verification:** Both Approved Level 2; docstatus 1.

**Status:** PASS. **Issue or Observation:** No control conflict. **Next Action:** None.

### Test ID: PUR-05

**Scenario:** Approval rejection. **Objective:** Rejection blocks submission and records reason.

**Preconditions:** GB rate ₹116 created a Level 2 request. **Test Data:** Rejection reason `URY-APPROVAL-TEST-2026 rejected supplier justification`.

**Steps Executed:** Finance Head rejected with remarks; attempted submit.

**Expected Result:** Rejected status and blocked submit. **Actual Result:** Rejected and docstatus remains 0.

**Approval Request Reference:** `URY-APR-01375`. **Approver:** Finance Head. **Source Document Reference:** `PUR-ORD-2026-00070`.

**Screenshots/Evidence:** `PUR-05-rejection-blocks-submit.png`. **Backend Verification:** Rejected request and append-only rejection log.

**Status:** PASS. **Issue or Observation:** Rejected approval cannot authorize submission. **Next Action:** None.

### Test ID: PUR-06

**Scenario:** Rate changed after approval. **Objective:** Stale approval invalidated and reapproval required.

**Preconditions:** GB rate ₹116 approved. **Test Data:** Rate changed to ₹117.

**Steps Executed:** Approved original, changed rate and saved, inspected old/new requests, approved replacement, submitted.

**Expected Result:** Old approval invalidated and new request required. **Actual Result:** `URY-APR-01378` invalidated; `URY-APR-01382` approved; submitted.

**Approval Request Reference:** Old/new IDs above. **Approver:** Finance Head. **Source Document Reference:** `PUR-ORD-2026-00071`.

**Screenshots/Evidence:** Old and new approval screens. **Backend Verification:** Final docstatus 1.

**Status:** PASS. **Issue or Observation:** Version-hash protection works. **Next Action:** None.

### Test ID: PUR-07

**Scenario:** Multiple controlled Items. **Objective:** Every Item evaluated and highest authority selected.

**Preconditions:** GB and GING configured. **Test Data:** GB ₹116 and GING ₹35 in one PO, total ₹151.

**Steps Executed:** Saved multi-item PO, inspected details, approved, submitted.

**Expected Result:** One price-hike request at highest required level, no skipped Item. **Actual Result:** One Level 2 request with both violations; submitted.

**Approval Request Reference:** `URY-APR-01385`. **Approver:** Finance Head. **Source Document Reference:** `PUR-ORD-2026-00072`.

**Screenshots/Evidence:** Source PO and request details. **Backend Verification:** Approved request, docstatus 1.

**Status:** PASS. **Issue or Observation:** Both Item rows evaluated. **Next Action:** None.

### Test ID: PUR-08

**Scenario:** PO → PR → PI lifecycle. **Objective:** Each downstream document requires independent approval.

**Preconditions:** Non-stock GB avoids stock-balance side effects. **Test Data:** GB ₹116 in all three documents.

**Steps Executed:**
1. Approved and submitted `PUR-ORD-2026-00073`.
2. Created PR through native mapper, independently approved and submitted.
3. Created PI through native mapper, independently approved and submitted.

**Expected Result:** PO approval is not inherited; each request is separate. **Actual Result:** PO, PR and PI each had a distinct approved request and submitted.

**Approval Request Reference:** PO `URY-APR-01388`; PR `URY-APR-01391`; PI `URY-APR-01394`. **Approver:** Finance Head each time.

**Source Document Reference:** PR `MAT-PRE-2026-00063`; PI `ACC-PINV-2026-00009`.

**Screenshots/Evidence:** `PUR-08-pi-submitted.png`. **Backend Verification:** PO Completed, PR To Bill, PI Unpaid; native links retained.

**Status:** PASS. **Issue or Observation:** Two Desk lifecycle/hash defects were found and fixed; see DEF-02 and DEF-03. **Next Action:** None.

# TASK-3 — Payment Approval

Configuration added only `Payment Type = Bank` to the existing rows. Thresholds and roles were not changed.

### Test ID: PAY-01

**Scenario:** Bank payment below ₹500. **Objective:** URY Manager routing.

**Preconditions:** Bank rule configured; requester Administrator. **Test Data:** Internal Transfer ₹100.

**Steps Executed:** Saved Payment Entry, approved as URY Manager, submitted.

**Expected Result:** Level 1 approval then submit. **Actual Result:** Level 1 approved and submitted.

**Approval Request Reference:** `URY-APR-01397`. **Approver:** `ury.manager@ury.local`. **Source Document Reference:** `ACC-PAY-2026-00007`.

**Screenshots/Evidence:** Request and final Payment Entry. **Backend Verification:** Approved and docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PAY-02

**Scenario:** Bank payment exactly ₹500. **Objective:** Inclusive Level 1 threshold.

**Preconditions:** Same as PAY-01. **Test Data:** ₹500.

**Steps Executed:** Saved, approved as URY Manager, submitted.

**Expected Result:** Level 1 approval. **Actual Result:** Level 1 approved and submitted.

**Approval Request Reference:** `URY-APR-01400`. **Approver:** URY Manager. **Source Document Reference:** `ACC-PAY-2026-00008`.

**Screenshots/Evidence:** Request and final Payment Entry. **Backend Verification:** Approved and docstatus 1.

**Status:** PASS. **Issue or Observation:** Exactly at threshold remains Level 1. **Next Action:** None.

### Test ID: PAY-03

**Scenario:** Bank payment above ₹500. **Objective:** Finance Head routing.

**Preconditions:** Same as PAY-01. **Test Data:** ₹501.

**Steps Executed:** Saved, approved as Finance Head, submitted.

**Expected Result:** Level 2 approval. **Actual Result:** Level 2 approved and submitted.

**Approval Request Reference:** `URY-APR-01403`. **Approver:** Finance Head. **Source Document Reference:** `ACC-PAY-2026-00009`.

**Screenshots/Evidence:** Request and final Payment Entry. **Backend Verification:** Approved and docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PAY-03B

**Scenario:** Payment above the second threshold. **Objective:** Highest configured authority remains Level 2.

**Preconditions:** L2 ₹1,000 is final. **Test Data:** ₹1,001.

**Steps Executed:** Saved, approved as Finance Head, submitted.

**Expected Result:** Level 2 approval. **Actual Result:** Level 2 approved and submitted.

**Approval Request Reference:** `URY-APR-01406`. **Approver:** Finance Head. **Source Document Reference:** `ACC-PAY-2026-00010`.

**Screenshots/Evidence:** Request and final Payment Entry. **Backend Verification:** Approved and docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PAY-CASH-01

**Scenario:** Cash payment ₹5,000. **Objective:** Finance Head default.

**Preconditions:** Default Cash Approver Role is Finance Head. **Test Data:** Cash ₹5,000.

**Steps Executed:** Saved, approved as Finance Head, submitted.

**Expected Result:** Finance Head approval. **Actual Result:** Approved and submitted.

**Approval Request Reference:** `URY-APR-01409`. **Approver:** Finance Head. **Source Document Reference:** `ACC-PAY-2026-00011`.

**Screenshots/Evidence:** Request and final Payment Entry. **Backend Verification:** Approved and docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PAY-CASH-02

**Scenario:** Cash payment ₹50,000. **Objective:** Finance Head default regardless of amount.

**Preconditions:** Same as PAY-CASH-01. **Test Data:** Cash ₹50,000.

**Steps Executed:** Saved, approved as Finance Head, submitted.

**Expected Result:** Finance Head approval. **Actual Result:** Approved and submitted.

**Approval Request Reference:** `URY-APR-01412`. **Approver:** Finance Head. **Source Document Reference:** `ACC-PAY-2026-00012`.

**Screenshots/Evidence:** Request and final Payment Entry. **Backend Verification:** Approved and docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PAY-ELECTRICITY

**Scenario:** Electricity payment. **Objective:** Finance Head for any amount.

**Preconditions:** No special utility classification configured. **Test Data:** Internal Transfer ₹100 marked Electricity.

**Steps Executed:** Saved Payment Entry and inspected approval plan.

**Expected Result:** Finance Head. **Actual Result:** General Bank rule selected URY Manager.

**Approval Request Reference:** `URY-APR-01415`. **Approver:** URY Manager. **Source Document Reference:** `ACC-PAY-2026-00013`.

**Screenshots/Evidence:** Pending request. **Backend Verification:** `payment_type = Bank` is the only classification used.

**Status:** FAIL. **Issue or Observation:** No Electricity-specific rule exists. **Next Action:** Define classification and rule if this is a business requirement; not silently implemented.

### Test ID: PAY-INTERNET

**Scenario:** Internet payment. **Objective:** Finance Head for any amount.

**Preconditions:** Same as PAY-ELECTRICITY. **Test Data:** Internal Transfer ₹100 marked Internet.

**Steps Executed:** Saved and inspected request.

**Expected Result:** Finance Head. **Actual Result:** General Bank rule selected URY Manager.

**Approval Request Reference:** `URY-APR-01417`. **Approver:** URY Manager. **Source Document Reference:** `ACC-PAY-2026-00014`.

**Screenshots/Evidence:** Pending request. **Backend Verification:** No utility classification field/rule.

**Status:** FAIL. **Issue or Observation:** Same statutory/utility gap. **Next Action:** Business classification required.

### Test ID: PAY-EMPLOYEE-ADVANCE

**Scenario:** Employee Advance. **Objective:** Finance Head default and independent lifecycle.

**Preconditions:** Default Advance Approver Role is Finance Head. **Test Data:** Employee HR-EMP-00001, ₹100.

**Steps Executed:** Saved Employee Advance, approved as Finance Head, submitted.

**Expected Result:** Finance approval then Unpaid advance. **Actual Result:** Approved and submitted as Unpaid.

**Approval Request Reference:** `URY-APR-01419`. **Approver:** Finance Head. **Source Document Reference:** `HR-EAD-2026-00001`.

**Screenshots/Evidence:** Request and final Advance. **Backend Verification:** Approved and docstatus 1; no duplicate approval.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: PAY-SUPPLIER-ADVANCE

**Scenario:** Supplier Advance. **Objective:** Finance Head by default.

**Preconditions:** Supplier ABC; no dedicated supplier-advance rule. **Test Data:** Pay ₹100 unallocated.

**Steps Executed:** Saved Payment Entry, approved using actual route, submitted.

**Expected Result:** Finance Head. **Actual Result:** General Bank rule selected URY Manager; submitted after Manager approval.

**Approval Request Reference:** `URY-APR-01422`. **Approver:** URY Manager. **Source Document Reference:** `ACC-PAY-2026-00015`.

**Screenshots/Evidence:** Request and final Payment Entry. **Backend Verification:** Supplier advance currently uses general Bank routing.

**Status:** FAIL. **Issue or Observation:** Dedicated supplier-advance default does not exist. **Next Action:** Confirm whether a separate rule is required.

### Test ID: PAY-OVERPAYMENT

**Scenario:** Payment above invoice balance. **Objective:** Preserve native ERPNext validation and inspect Finance escalation.

**Preconditions:** `ACC-PINV-2026-00009` outstanding ₹116. **Test Data:** Attempted allocated payment ₹116.01.

**Steps Executed:** Entered Payment Entry and attempted Save.

**Expected Result:** Finance approval if permitted; native accounting rules preserved. **Actual Result:** Native validation blocked the over-allocation before any approval request.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `ACC-PINV-2026-00009`.

**Screenshots/Evidence:** Native over-allocation error; no Payment Entry created. **Backend Verification:** No approval request and no accounting duplication.

**Status:** PARTIAL. **Issue or Observation:** Native validation works, but Finance Head overpayment escalation is not implemented. **Next Action:** Keep native block unless a specific exception workflow is approved.

### Test ID: PAY-SPLIT

**Scenario:** Two ₹375 payments against a ₹750 invoice. **Objective:** Cumulative ₹750 should exceed ₹500 and route to Finance Head.

**Preconditions:** `ACC-PINV-2026-00010` submitted with ₹750 outstanding. **Test Data:** Two payments of ₹375 each.

**Steps Executed:** Approved and submitted first payment with URY Manager; repeated second payment and inspected role.

**Expected Result:** Finance Head on second payment if cumulative logic exists. **Actual Result:** Both payments independently selected URY Manager and submitted.

**Approval Request Reference:** First `URY-APR-01428`; second `URY-APR-01431`. **Approver:** URY Manager for both.

**Source Document Reference:** `ACC-PAY-2026-00016` and `ACC-PAY-2026-00017`.

**Screenshots/Evidence:** Both requests; invoice is Paid after second payment. **Backend Verification:** Implementation reads current `base_paid_amount`, not prior payments.

**Status:** FAIL. **Issue or Observation:** Cumulative payments are not calculated. Different-invoice, cancelled-payment and concurrent-cumulative cases were not executed because the base cumulative rule is absent. **Next Action:** Business approval and separate implementation required for cumulative logic.

# TASK-4 — Expense Approval

Primary Budget `BUDGET-00000005` uses `URY Approval Annual - U`, account `Cost of Goods Sold - U`, fiscal year 2026-2027 and a yearly ₹150,000 distribution. Actual JE `ACC-JV-2026-00003` is ₹75,000 and commitment PO `PUR-ORD-2026-00076` is ₹35,000. Initial available budget is therefore ₹40,000.

Secondary Budget `BUDGET-00000006` uses `URY Approval Annual Other - U` and ₹20,000.

### Test ID: EXP-01

**Scenario:** Expense within budget. **Objective:** Level 1 only.

**Preconditions:** Available ₹40,000. **Test Data:** Employee Advance ₹30,000.

**Steps Executed:** Saved Advance, verified available ₹40,000 in request details, approved expense as URY Manager and payment as Finance Head, submitted.

**Expected Result:** Level 1 expense approval; no Level 2 expense step. **Actual Result:** Level 1 approved and submitted with independent payment approval.

**Approval Request Reference:** Expense `URY-APR-01458`; payment `URY-APR-01455`. **Approver:** URY Manager / Finance Head. **Source Document Reference:** `HR-EAD-2026-00002`.

**Screenshots/Evidence:** `EXP-budget-configuration.png`, request details. **Backend Verification:** Reservation Consumed ₹30,000; docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: EXP-02

**Scenario:** Expense exactly at remaining budget. **Objective:** Exact remaining uses within-budget route.

**Preconditions:** ₹30,000 reservation consumed; remaining ₹10,000. **Test Data:** Advance ₹10,000.

**Steps Executed:** Saved, verified available ₹10,000, approved as URY Manager, submitted with payment approval.

**Expected Result:** Level 1 only. **Actual Result:** Level 1 approved and submitted.

**Approval Request Reference:** Expense `URY-APR-01465`; payment `URY-APR-01462`. **Approver:** URY Manager / Finance Head. **Source Document Reference:** `HR-EAD-2026-00003`.

**Screenshots/Evidence:** Request details. **Backend Verification:** Reservation Consumed ₹10,000.

**Status:** PASS. **Issue or Observation:** Exact boundary does not escalate. **Next Action:** None.

### Test ID: EXP-03

**Scenario:** Expense above budget. **Objective:** Both levels sequentially.

**Preconditions:** Available ₹0. **Test Data:** Advance ₹60,000.

**Steps Executed:** Saved, approved Level 1 as URY Manager, approved Level 2 as Finance Head, approved payment, submitted.

**Expected Result:** Two-level expense approval. **Actual Result:** Level 1 then Level 2 approved; submitted.

**Approval Request Reference:** Expense `URY-APR-01472`; payment `URY-APR-01469`. **Approver:** URY Manager then Finance Head. **Source Document Reference:** `HR-EAD-2026-00004`.

**Screenshots/Evidence:** Sequential request screenshots. **Backend Verification:** Reservation Consumed ₹60,000; docstatus 1.

**Status:** PASS. **Issue or Observation:** Over-budget amount does not skip Level 1. **Next Action:** None.

### Test ID: EXP-04

**Scenario:** Missing Budget. **Objective:** Verify actual fail-open policy.

**Preconditions:** `Main - U` has no applicable Budget. **Test Data:** Advance ₹500.

**Steps Executed:** Saved and inspected warning/requests, approved payment, submitted.

**Expected Result:** No silent assumption about policy. **Actual Result:** Warning displayed, no expense request, payment approval still required and submitted.

**Approval Request Reference:** Payment `URY-APR-01477`; no expense request. **Approver:** Finance Head. **Source Document Reference:** `HR-EAD-2026-00005`.

**Screenshots/Evidence:** Missing-budget warning. **Backend Verification:** No expense reservation or request.

**Status:** PASS. **Issue or Observation:** Missing Budget intentionally warns and fails open. **Next Action:** Add Budget if expense approval should be mandatory.

### Test ID: EXP-05

**Scenario:** Different Cost Center. **Objective:** Use secondary Budget, not primary.

**Preconditions:** Secondary Budget ₹20,000. **Test Data:** Advance ₹1,000.

**Steps Executed:** Saved, verified secondary Budget in details, approved and submitted.

**Expected Result:** Correct Budget selected. **Actual Result:** `BUDGET-00000006` selected with ₹20,000 available; submitted.

**Approval Request Reference:** Expense `URY-APR-01483`; payment `URY-APR-01480`. **Approver:** URY Manager / Finance Head. **Source Document Reference:** `HR-EAD-2026-00006`.

**Screenshots/Evidence:** Secondary Budget and request details. **Backend Verification:** Reservation Consumed ₹1,000 against secondary Budget.

**Status:** PASS. **Issue or Observation:** No cross-Cost-Center leakage. **Next Action:** None.

### Test ID: EXP-06

**Scenario:** Two concurrent ₹15,000 expenses with ₹19,000 available. **Objective:** Prevent both independently using the same available amount.

**Preconditions:** Secondary Budget remaining ₹19,000. **Test Data:** Two browser forms saved concurrently.

**Steps Executed:** Opened two Advance forms, saved them concurrently, inspected both request plans.

**Expected Result:** One within-budget and one over-budget route. **Actual Result:** First saw ₹19,000 and has one level; second saw ₹4,000 and has two levels.

**Approval Request Reference:** `URY-APR-01490` and `URY-APR-01495`. **Approver:** Pending Level 1 for both; second requires Level 2 next.

**Source Document Reference:** `HR-EAD-2026-00007` and `HR-EAD-2026-00008`.

**Screenshots/Evidence:** Request details and reservations. **Backend Verification:** Both reservations are Reserved ₹15,000; budget row locking prevents shared availability.

**Status:** PASS. **Issue or Observation:** Concurrency protection works. **Next Action:** Approve sequentially if proceeding.

### Test ID: EXP-07

**Scenario:** Rejection followed by modification. **Objective:** Rejected request cannot be reused.

**Preconditions:** New Advance ₹1,000 rejected by URY Manager. **Test Data:** Amount changed to ₹2,000.

**Steps Executed:** Rejected request, changed amount and saved, inspected old/new requests.

**Expected Result:** New evaluation and request. **Actual Result:** Old request Rejected; replacement `URY-APR-01503` Pending.

**Approval Request Reference:** Old `URY-APR-01500`; new `URY-APR-01503`. **Approver:** URY Manager. **Source Document Reference:** `HR-EAD-2026-00009`.

**Screenshots/Evidence:** Old and new request screens. **Backend Verification:** Separate request IDs and approval history retained.

**Status:** PASS. **Issue or Observation:** Modified expense cannot reuse rejection or stale approval. **Next Action:** Review replacement request.

# TASK-5 — Backdated Control

Configuration added: Backdated enabled and one Finance Head exception level. October 2026 was finalized through `ury.ury.approval.periods.finalize_period`, not by manually setting a Period Lock status.

### Test ID: BD-01

**Scenario:** Backdated JE before finalization. **Objective:** Unlocked period follows normal process.

**Preconditions:** No finalized October Period Lock. **Test Data:** JE dated 2026-10-15, ₹100.

**Steps Executed:** Saved JE, verified no backdated request, submitted.

**Expected Result:** No backdated approval. **Actual Result:** No request; submitted.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `ACC-JV-2026-00004`.

**Screenshots/Evidence:** Source JE. **Backend Verification:** Docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: BD-02

**Scenario:** Finalize October. **Objective:** Create recognized Period Lock through supported process.

**Preconditions:** Finance Head session. **Test Data:** October 2026.

**Steps Executed:** Called supported finalize API from browser and opened Period Lock.

**Expected Result:** Finalized lock with actor and timestamp. **Actual Result:** `URY-LOCK-01505` Finalized by `finance.head@ury.local`.

**Approval Request Reference:** N/A. **Approver:** Finance Head performs finalization. **Source Document Reference:** `URY-LOCK-01505`.

**Screenshots/Evidence:** `BD-02-period-finalized.png`. **Backend Verification:** October 1–31, Finalized.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: BD-03

**Scenario:** Before configured lock day. **Objective:** Verify activation boundary.

**Preconditions:** Requires a date before November 5, 2026.

**Steps Executed:** No system-time change was made.

**Expected Result:** Behavior before activation. **Actual Result:** Current date November 30 is already after activation.

**Approval Request Reference:** N/A. **Approver:** N/A. **Source Document Reference:** N/A.

**Screenshots/Evidence:** Date and lock-day configuration. **Backend Verification:** `_locked_period` compares current date with activation date.

**Status:** NOT TESTED. **Issue or Observation:** Time-bound scenario cannot be reproduced safely today. **Next Action:** Repeat on an appropriate date or use a controlled clock test.

### Test ID: BD-04

**Scenario:** Backdated JE after finalization and lock day. **Objective:** Pending exception blocks submit.

**Preconditions:** October finalized, activation day passed. **Test Data:** JE dated 2026-10-20.

**Steps Executed:** Saved JE, verified `backdated` request and alert, attempted submit before approval.

**Expected Result:** Warning and blocked submission. **Actual Result:** Request `URY-APR-01506`; docstatus remains 0 before approval.

**Approval Request Reference:** `URY-APR-01506`. **Approver:** Finance Head. **Source Document Reference:** `ACC-JV-2026-00005`.

**Screenshots/Evidence:** Backdated request and alert. **Backend Verification:** Locked period in request details.

**Status:** PASS. **Issue or Observation:** Alert text can disappear quickly; request and Notification Log provide durable evidence. **Next Action:** None.

### Test ID: BD-05

**Scenario:** Approve backdated exception. **Objective:** Authorized transaction proceeds.

**Preconditions:** Same as BD-04. **Test Data:** Same JE.

**Steps Executed:** Finance Head approved request; submitted JE.

**Expected Result:** Submission allowed if native rules also permit. **Actual Result:** Approved and docstatus 1.

**Approval Request Reference:** `URY-APR-01506`. **Approver:** Finance Head. **Source Document Reference:** `ACC-JV-2026-00005`.

**Screenshots/Evidence:** Approved request and final JE. **Backend Verification:** Approved log and submitted JE.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: BD-06

**Scenario:** Reject backdated exception. **Objective:** Rejection remains blocked.

**Preconditions:** Another October JE. **Test Data:** JE dated 2026-10-21.

**Steps Executed:** Finance Head rejected with remarks; attempted submit.

**Expected Result:** Rejected and blocked. **Actual Result:** `URY-APR-01509` Rejected; docstatus 0.

**Approval Request Reference:** `URY-APR-01509`. **Approver:** Finance Head. **Source Document Reference:** `ACC-JV-2026-00006`.

**Screenshots/Evidence:** Rejected request. **Backend Verification:** Rejection log and draft JE.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: BD-07

**Scenario:** Current-period JE. **Objective:** No unnecessary backdated approval.

**Preconditions:** Backdated Control enabled. **Test Data:** JE dated 2026-11-30.

**Steps Executed:** Saved, confirmed no request, submitted.

**Expected Result:** Normal submission. **Actual Result:** No request; submitted.

**Approval Request Reference:** None. **Approver:** N/A. **Source Document Reference:** `ACC-JV-2026-00007`.

**Screenshots/Evidence:** Source JE. **Backend Verification:** Docstatus 1.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

### Test ID: BD-08

**Scenario:** Native ERPNext restrictions. **Objective:** URY approval must not bypass native restrictions.

**Preconditions:** Requires an existing company frozen date or closed Accounting Period.

**Steps Executed:** Audited current configuration; did not create company-wide restrictions.

**Expected Result:** Native restrictions remain active. **Actual Result:** No existing restriction is configured for URY IN, so no browser case was created.

**Approval Request Reference:** N/A. **Approver:** N/A. **Source Document Reference:** N/A.

**Screenshots/Evidence:** Company and Accounting Period audit. **Backend Verification:** `test_native_accounting_period_still_blocks` and `test_native_budget_stop_still_blocks` passed in the 85-test suite.

**Status:** NOT TESTED in browser. **Issue or Observation:** Native behavior is integration-tested but not demonstrated against an existing local closed period. **Next Action:** Use an approved isolated closed period for a future browser test.

### Test ID: BD-09

**Scenario:** Controlled reopening. **Objective:** Finance-only reopen with scope, reason and history.

**Preconditions:** October finalized. **Test Data:** Reopen remarks `URY-APPROVAL-TEST-2026 controlled reopen`.

**Steps Executed:** Finance Head called supported reopen API, verified Reopened, created and submitted October 22 JE, then finalized October again.

**Expected Result:** Reopened period permits entry and retains history. **Actual Result:** Reopened JE `ACC-JV-2026-00008` submitted without exception; October is Finalized again with reopen metadata retained.

**Approval Request Reference:** None for reopened-period JE. **Approver:** Finance Head controls reopening. **Source Document Reference:** `URY-LOCK-01505`, `ACC-JV-2026-00008`.

**Screenshots/Evidence:** `BD-09-period-reopened.png`. **Backend Verification:** Reopened_by/at and remarks are stored.

**Status:** PASS. **Issue or Observation:** Controlled reopening exists and works. **Next Action:** None.

# Security and Permission Tests

### Test ID: SEC-UNAUTHORIZED

**Scenario:** URY Manager attempts to approve a Finance Head request. **Objective:** Role authorization enforced.

**Preconditions:** PO created both Level 2 requests; `res.test@ury.local` lacks Finance Head. **Test Data:** Purchase Total request `URY-APR-01514`.

**Steps Executed:** Opened request as unauthorized user, verified no decision button, called decision API.

**Expected Result:** Permission denied. **Actual Result:** `You are not the configured approver for this level`.

**Approval Request Reference:** `URY-APR-01514`. **Approver:** Rejected by server. **Source Document Reference:** `PUR-ORD-2026-00077`.

**Screenshots/Evidence:** Request without approval button. **Backend Verification:** PermissionError; request remains Pending.

**Status:** PASS. **Issue or Observation:** Client visibility and server authorization both work. **Next Action:** None.

### Test ID: SEC-SELF

**Scenario:** Requester attempts self-approval. **Objective:** Branch self-approval policy enforced.

**Preconditions:** Self-approval disabled; Administrator created ₹100 Payment Entry. **Test Data:** `URY-APR-01516`.

**Steps Executed:** Called decision API as requester, received block, then approved as URY Manager and submitted.

**Expected Result:** Requester cannot self-approve; proper approver can. **Actual Result:** `Requesters cannot approve their own requests`; Manager approval then submitted `ACC-PAY-2026-00018`.

**Approval Request Reference:** `URY-APR-01516`. **Approver:** URY Manager after blocked self-attempt. **Source Document Reference:** `ACC-PAY-2026-00018`.

**Screenshots/Evidence:** PermissionError and final Payment Entry. **Backend Verification:** Docstatus 1 only after valid approval.

**Status:** PASS. **Issue or Observation:** None. **Next Action:** None.

## 6. Defect Report

### DEF-01 — Desk metadata caused false approval-version changes

- **Feature / Test:** Purchase Price and Purchase Total; PUR-04 and downstream setup.
- **Problem:** Approved browser documents could be rejected as changed.
- **Root cause:** `__onload` was included in `document_hash` from Desk payloads but absent from server-created requests.
- **Relevant file/function:** `ury/ury/approval/service.py::document_hash`.
- **Expected:** Non-business metadata must not affect approval identity.
- **Actual before fix:** `Purchase Price/Total approval is required` despite an unchanged approved hash.
- **Reproduction:** Approve PO, submit through Desk with `__onload` in payload.
- **Fix implemented:** Added `__onload` to volatile metadata and regression coverage.
- **Regression result:** PASS in browser and 85-test suite.

### DEF-02 — PR amount-in-words values differed between Desk and server

- **Feature / Test:** PUR-08.
- **Problem:** Mapped PR form held empty `in_words` and `base_in_words`; stored PR had generated text.
- **Root cause:** Derived fields were compared literally, and initial exclusion would have changed old approval hashes.
- **Relevant file/function:** `document_hash`.
- **Expected:** Blank derived values must use stored generated values without invalidating existing approvals.
- **Actual before fix:** Repeated approval requests on PR submit.
- **Fix implemented:** Restore blank amount-in-words values from the stored document only when those fields exist on the DocType. The field-existence check also prevents errors on Payment Entry/Employee Advance.
- **Regression result:** PO/PR/PI browser flow and integration suite PASS.

### DEF-03 — Native PR submit changed `received_stock_qty`

- **Feature / Test:** PUR-08 and `test_approved_po_pr_pi_have_independent_approvals_and_cancellation`.
- **Problem:** Native ERPNext changes `received_stock_qty` from 0 to the received quantity during submission.
- **Root cause:** Lifecycle value was treated as a business edit. Excluding it or reading the changing DB value would also break existing hashes.
- **Relevant file/function:** `document_hash`.
- **Expected:** Native lifecycle update must not invalidate approval.
- **Fix implemented:** Normalize this derived field to draft value `0` during approval hashing. This preserves previous approved hashes and ignores the native update.
- **Regression result:** New PR regression and full 85-test suite PASS.

### DEF-04 — Approval status used the wrong HTTP method

- **Feature / Test:** Purchase-document approval panel.
- **Problem:** Read-only status API returned Not permitted in the browser.
- **Root cause:** Client used default POST while endpoint allows GET only.
- **Relevant file/function:** `ury/public/js/approval_documents.js::load_approval_status`.
- **Fix implemented:** Explicit `type: "GET"`.
- **Regression result:** Source-document status and actions render correctly.

### DEF-05 — Non-approver saw misleading permission message

- **Feature / Test:** Approval status display.
- **Problem:** A read-only permission probe emitted `You are not the configured approver` even when it merely hid actions.
- **Root cause:** `frappe.throw` message log survived a caught PermissionError.
- **Relevant file/function:** `service.py::get_document_approvals`.
- **Fix implemented:** Clear the probe message log for the caught read-only case; actual decisions still enforce permissions.
- **Regression result:** No misleading message for viewers; unauthorized decision test still fails correctly.

### DEF-06 — Payment rules did not match Bank payments

- **Feature / Test:** TASK-3 setup.
- **Problem:** `No Bank payment approval rule is configured for branch URY`.
- **Root cause:** Existing threshold rows had empty Payment Type.
- **Expected/Actual:** Bank routing could not run before configuration; adding `Bank` enabled the existing thresholds.
- **Fix implemented:** Configuration only: Payment Type `Bank` on both existing rows. Thresholds and roles unchanged.
- **Regression result:** PAY-01 through PAY-03B PASS.

### DEF-07 — Statutory and utility classification missing

- **Feature / Test:** PAY-ELECTRICITY and PAY-INTERNET.
- **Problem:** Expected Finance Head for any amount, actual URY Manager under general Bank rule.
- **Root cause:** Payment routing supports Cash/Bank/UPI/Employee Advance categories, not Electricity/Internet classification.
- **Relevant file/function:** `approval/config.py::get_payment_type` and `get_payment_levels`.
- **Fix implemented:** None; no business rule was invented.
- **Regression result:** FAIL, documented as an implementation gap.

### DEF-08 — Supplier Advance has no dedicated default

- **Feature / Test:** PAY-SUPPLIER-ADVANCE.
- **Problem:** Expected Finance Head; actual URY Manager.
- **Root cause:** Supplier Payment Entry uses general Bank routing; only Employee Advance has a dedicated fallback.
- **Relevant file/function:** `get_payment_type` / `get_payment_levels`.
- **Fix implemented:** None.
- **Regression result:** FAIL, documented.

### DEF-09 — Overpayment has no Finance exception path

- **Feature / Test:** PAY-OVERPAYMENT.
- **Problem:** No Finance Head escalation exists for over-invoice allocation.
- **Root cause:** Native ERPNext rejects over-allocation before URY approval logic; there is no exception control.
- **Relevant file/function:** Native Payment Entry allocation validation; `payments.py` has no overpayment rule.
- **Fix implemented:** None; native validation was preserved.
- **Regression result:** PARTIAL: native block PASS, Finance escalation absent.

### DEF-10 — Split payments do not use cumulative totals

- **Feature / Test:** PAY-SPLIT.
- **Problem:** ₹375 + ₹375 individually route to URY Manager even though cumulative ₹750 exceeds ₹500.
- **Root cause:** `get_payment_levels` evaluates only the current `base_paid_amount`; no invoice cumulative calculation or concurrency rule exists.
- **Relevant file/function:** `approval/config.py::get_payment_levels`, `_payment_amount`.
- **Expected:** Second payment should consider prior payments against the same invoice.
- **Actual:** Both independent payments approved and submitted at Level 1.
- **Fix implemented:** None; implementing cumulative accounting rules requires explicit approval.
- **Regression result:** FAIL. Different-invoice, cancelled-payment and concurrent-cumulative cases remain untested because the base rule is absent.

## 7. Final Implementation Gap Report

| Feature | Existing Status | Configuration Status | Browser Test Status | Backend Test Status | Remaining Gap |
|---|---|---|---|---|---|
| Price Hike | Complete | Five Items + missing-reference Item configured with test limits | PASS | PASS | Zero-reference and alternate conversion not tested with real data |
| Purchase Total | Complete | Existing levels retained | PASS, including PO/PR/PI | PASS | No Level 1 destination in current two-level design; this is expected, not a defect |
| Payment | Core routing complete | Bank type added | Bank/Cash/Employee Advance PASS; 4 FAIL, 1 PARTIAL | Integration suite PASS | Statutory, supplier default, overpayment exception, cumulative logic |
| Expense | Complete | Existing levels; two isolated Budgets added | PASS | PASS | Missing Budget intentionally fails open |
| Backdated | Complete | Enabled and Finance exception level added | PASS except two not-tested cases | PASS | Pre-lock-day and native closed-period browser demonstrations remain |

## 8. Test-Data Register

All created records were tagged `URY-APPROVAL-TEST-2026` or given isolated names. Existing submitted transactions were not edited or cancelled.

### Main records retained for manual verification

- **Task-1:** `PUR-ORD-2026-00048` through `PUR-ORD-2026-00065`; five Item configurations plus Chicken Fried Rice.
- **Task-2:** `PUR-ORD-2026-00066` through `PUR-ORD-2026-00073`; `MAT-PRE-2026-00063`; `ACC-PINV-2026-00009`.
- **Task-3:** `ACC-PAY-2026-00007` through `ACC-PAY-2026-00017`; `HR-EAD-2026-00001`; `ACC-PINV-2026-00010`.
- **Task-4:** `ACC-JV-2026-00003`; `PUR-ORD-2026-00076`; `BUDGET-00000005` and `BUDGET-00000006`; `HR-EAD-2026-00002` through `HR-EAD-2026-00009`.
- **Task-5:** `ACC-JV-2026-00004` through `ACC-JV-2026-00008`; `URY-LOCK-01505`.
- **Security:** `PUR-ORD-2026-00077`; `ACC-PAY-2026-00018`.

### Fixture attempts retained for audit transparency

- `BUDGET-00000001` through `BUDGET-00000004` were not used for passing results.
- `PUR-ORD-2026-00074` and `PUR-ORD-2026-00075` were initial commitment attempts and were not used for the final available-budget calculation.
- `ACC-JV-2026-00001` and `ACC-JV-2026-00002` were initial actual-expense attempts; the final calculation uses `ACC-JV-2026-00003`.

### Accounting and stock effects

- Test POs and the non-stock GB PR/PI were submitted to verify lifecycle behavior. Other stock Items were used only in POs, avoiding stock-ledger creation.
- Test JEs, Payment Entries, Employee Advances, Purchase Invoices and the actual-expense JE created local accounting records as required for verification. No existing transaction was cancelled or modified.
- Pending requests and drafts were deliberately retained where they demonstrate rejection, missing functionality, concurrency or security behavior.

## 9. Final Git and Workspace Report

### Current Git state

- Branch: `feature/approval-control-system-v16`, tracking `upstream/feature/approval-control-system-v16` at commit `8f6f68314`.
- The original printing-branch deviation was corrected; all uncommitted approval changes were preserved.
- Existing modified files: `ury/hooks.py`, `ury/patches.txt`, `ury/ury/approval/config.py`, `service.py`, `setup.py`, `test_approval_controls.py`, two approval DocType JSON files.
- Existing untracked implementation paths include purchase-total support, purchase approval-level DocType, patches v3_48–v3_53, `approval_documents.js`, `ury_approval_request.js`, and approval-control documentation.
- New report files in this task: `docs/ai-context/APPROVAL_CONTROL_WEB_TEST_REPORT.md` and `docs/ai-context/APPROVAL_CONTROL_MANUAL_TEST_GUIDE.md`.

### Code changes made during browser verification

- `ury/ury/approval/service.py`: Desk metadata and derived-field normalization; read-only status message cleanup.
- `ury/public/js/approval_documents.js`: explicit GET for approval status.
- `ury/ury/doctype/ury_approval_request/ury_approval_request.js`: visible control name and control-specific decision labels.
- `ury/ury/approval/setup.py` and `ury/patches/v3_53/`: Item Price Control placement under Pricing.
- `ury/ury/approval/test_approval_controls.py`: Pricing placement, Desk metadata, blank derived values, and PR lifecycle regression tests.

No commit or push was performed. No production site or production database connection was used.

### Final verification

- Chrome scenarios: 51 PASS, 4 FAIL, 1 PARTIAL, 7 NOT TESTED.
- JavaScript syntax checks passed for modified client files.
- Initial integration suite: 85 tests passed. Current follow-up integration suite: **95 tests passed** on `feature/approval-control-system-v16`.
- Stock Settings Item Price auto-update restored to `1`.
- Branch Purchase/Payment/Expense/Backdated controls are enabled; October 2026 is Finalized after the reopening test.


## 10. Follow-up Acceptance Evidence

### Purchase Price Hike regression

| Check | Result | Current evidence |
|---|---|---|
| Five controlled Items: below warning, warning, approval, submit | PASS | `PUR-ORD-2026-00083` through `PUR-ORD-2026-00097`; each Item has three new POs |
| Exact boundary and no Item Group fallback | PASS | Included in `real-task1-results.json` |
| Missing reference | PASS | `_Test AA Bypass Item`, `PUR-ORD-2026-00101` |
| Zero reference | PASS | `_Test Std Bypass Item`, `PUR-ORD-2026-00080` |
| Alternate currency | PASS | `_Test Item`, USD, `PUR-ORD-2026-00081` |
| Alternate UOM | PASS | `_Test Item`, factor 10, `PUR-ORD-2026-00082` |

Stock Settings `update_existing_price_list_rate` was restored to `1` after the isolated browser tests.

### Purchase Approval regression

| Check | Result | Current evidence |
|---|---|---|
| Normal and warning-only purchase | PASS | `PUR-ORD-2026-00107`, `PUR-ORD-2026-00108` |
| Exact ₹500 total | PASS | `PUR-ORD-2026-00109` |
| Independent price-hike and purchase-total approvals | PASS | `PUR-ORD-2026-00110`; total-only submit was blocked until price approval |
| Rejection | PASS | `PUR-ORD-2026-00111` remains blocked |
| Modification after approval | PASS | `PUR-ORD-2026-00112`; old `URY-APR-01971`, replacement `URY-APR-01975` |
| Multiple controlled Items | PASS | `PUR-ORD-2026-00113` |
| Independent PO → PR → PI approvals | PASS | `PUR-ORD-2026-00114`, `MAT-PRE-2026-00064`, `ACC-PINV-2026-00041` |

### Payment defect and edge acceptance

All 19 F01–F03 scenarios and all six F04 scenarios passed. Detailed values and record IDs are in `payment-fix-verification-results.json` and `payment-cumulative-verification-results.json`.

- Utilities: `ACC-PAY-2026-00069` through `ACC-PAY-2026-00073`.
- Supplier Advances and normal Supplier payment: `ACC-PAY-2026-00074` through `ACC-PAY-2026-00076`; Employee Advance `HR-EAD-2026-00012`.
- Invoice-excess valid route: rejected `ACC-PAY-2026-00079` and approved `ACC-PAY-2026-00080`, each with ₹2,000 unallocated Supplier Advance.
- Cumulative boundaries: invoices `ACC-PINV-2026-00034` through `ACC-PINV-2026-00040` and requests through `URY-APR-01933`.
- Modification after approval: `ACC-PAY-2026-00081`, old `URY-APR-01760`, replacement `URY-APR-01764`.


### Expense Approval regression

| Check | Result | Current evidence |
|---|---|---|
| Isolated Budgets and commitments | PASS | `BUDGET-00000039` ₹150,000, `BUDGET-00000040` ₹20,000, actual `ACC-JV-2026-00025`, commitment `PUR-ORD-2026-00130` |
| Within budget | PASS | `HR-EAD-2026-00041`, request `URY-APR-02267` |
| Exact remaining budget | PASS | `HR-EAD-2026-00042`, request `URY-APR-02274` |
| Over budget with sequential levels | PASS | `HR-EAD-2026-00043`, request `URY-APR-02281` |
| Missing Budget policy | PASS | `HR-EAD-2026-00044`: warning and no expense request; payment approval still required |
| Different Cost Center | PASS | `HR-EAD-2026-00045`, `BUDGET-00000040` |
| Concurrent expenses | PASS | `HR-EAD-2026-00046` has one level and `HR-EAD-2026-00047` has two; available values ₹19,000 and ₹4,000 |
| Rejection and modification | PASS | `HR-EAD-2026-00048`, old `URY-APR-02309`, replacement `URY-APR-02312` |

### Backdated and native-period regression

| Check | Result | Current evidence |
|---|---|---|
| Pending backdated submission blocked, then approved | PASS | `ACC-JV-2026-00029`, `URY-APR-02320` |
| Rejection blocks submission | PASS | `ACC-JV-2026-00030` |
| Current-period entry needs no exception | PASS | `ACC-JV-2026-00031` |
| Alerts generated | PASS | Notification Log entries for `URY-APR-02320` |
| Controlled reopen and refinalize | PASS | `ACC-JV-2026-00032`, `URY-LOCK-01505` |
| Pre-lock-day | NOT TESTED in browser; PASS in controlled-clock integration | `test_backdated_control_before_lock_day_does_not_require_exception` |
| Native closed-period validation | PASS | `URY-APPROVAL-TEST-2026 NATIVE-2020-01-01 - U`; `BD-08-native-closed-period-block.png` |

### Security regression

- **PASS:** `res.test@ury.local` cannot approve Finance Head request `URY-APR-02328` because it is not the configured approver.
- **PASS:** Administrator cannot self-approve `URY-APR-02330`. URY Manager approved it and `ACC-PAY-2026-00118` then submitted normally.

### Final test totals

| Scope | PASS | FAIL | PARTIAL | NOT TESTED |
|---|---:|---:|---:|---:|
| New defect and edge scenarios | 29 | 0 | 0 | 1 |
| Previously passing scenarios repeated | 41 | 0 | 0 | 0 |
| **Total follow-up and regression browser checks** | **70** | **0** | **0** | **1** |
| **Integration tests** | **95/95** | **0** | **0** | **0** |

All four original failures are corrected. The original overpayment PARTIAL case now passes through native invoice-plus-unallocated-advance accounting. Six of the original seven NOT TESTED entries are now verified; only the real-time pre-lock-day browser case remains unexecuted because the current date is already after activation. No system clock was changed.

### Final workspace report

- Git branch: `feature/approval-control-system-v16`.
- Production code changed: `ury/hooks.py`, `ury/patches.txt`, `ury/ury/approval/config.py`, `payments.py`, `service.py`, `setup.py`, `test_approval_controls.py`, and `ury_approval_level.json`.
- Migration added: `ury/patches/v3_54/add_payment_classification_and_exposure_fields.py`.
- Reports added/updated: this report, `APPROVAL_CONTROL_MANUAL_TEST_GUIDE.md`, and `APPROVAL_CONTROL_DEFECT_INVESTIGATION.md`.
- Machine-readable test register: `ongoing/item-group-purchase-price-approval/real-data-test-register.json`.
- Browser evidence and result JSON files are under `ongoing/item-group-purchase-price-approval/`.
- Existing uncommitted approval work was preserved. No commit or push was performed.
- No existing business transaction was modified or cancelled to make a test pass. Newly created test records remain for manual verification. Only new test payment `ACC-PAY-2026-00113` was cancelled for the cancelled-allocation test.


## 11. Price-Hike Review Dialog Enhancement

### Root cause and implementation

The source Purchase Order used a generic Yes/No confirmation. Although `URY Approval Request.details` already contained the price comparison, `get_document_approvals` did not return it to the Desk client, so the approver could not inspect the hike before deciding.

The enhancement reuses the existing request snapshot and permission-checked `decide_approval` API. It adds a shared review dialog for Purchase Order, Purchase Receipt, Purchase Invoice, and URY Approval Request. New snapshots include Item metadata, currency/UOM, warning limits, level limits, and amount/percentage trigger results. Older requests are enriched read-only from their source item rows; no migration or status rewrite is required.

Changed implementation paths:

- `ury/public/js/approval_review.js`: shared escaped HTML comparison and limits dialog.
- `ury/public/js/approval_documents.js`: review-first approval action on source purchase documents.
- `ury/ury/doctype/ury_approval_request/ury_approval_request.js`: Review Price Comparison action and review-first approval.
- `ury/ury/approval/purchases.py`: comparison metadata and configured-limit evaluation snapshot.
- `ury/ury/approval/service.py`: read-permission-checked comparison response and old-request enrichment.
- `ury/hooks.py`: shared Desk asset registration.
- `ury/ury/approval/test_approval_controls.py`: focused comparison/trigger regression.

### Browser verification

| Test ID | Scenario | Evidence | Status |
|---|---|---|---|
| PH-REVIEW-01 | Existing `PUR-ORD-2026-00131`, `URY-APR-02326`: ₹100 reference, ₹501 rate, ₹401 / 401% hike, Finance Head Level 2; left Pending | `PH-REVIEW-existing-request.png` | PASS |
| PH-REVIEW-02 | Full `PUR-ORD-2026-00132`, `URY-APR-02337`: ₹501 reference, ₹517 rate, ₹16 / 3.19%; Level 1 amount crossed and percentage within limit | `PH-REVIEW-full-comparison-and-limits.png` | PASS |
| PH-REVIEW-03 | Same comparison opened from URY Approval Request | `PH-REVIEW-approval-request.png` | PASS |
| PH-REVIEW-04 | Approve through dialog: `URY-APR-02337` became Approved; independent total `URY-APR-02335` stayed Pending and PO stayed Draft | `PH-REVIEW-price-approved-total-still-pending.png`, `price-hike-review-action-results.json` | PASS |

No Item Price or Branch approval configuration was changed for this UI enhancement. GB's current Standard Buying rate was ₹501 during the full-review test; the older PO correctly retained its own ₹100 saved reference.

### Verification results

- Focused integration test `test_purchase_price_review_details_include_comparison_and_triggers`: PASS.
- JavaScript syntax, Python compilation, asset build, and `git diff --check`: PASS.
- Full 96-test run after the enhancement: 94 PASS, 1 FAIL, 1 ERROR. The two failures are existing date-sensitive backdated tests (`test_locked_period_requires_approval_and_alert` and `test_real_backdated_payment_requires_exception_approval`) after the November-to-December rollover; the price-hike and purchase/payment regressions passed. No unrelated backdated production logic was changed for this UI task.
- Git branch remains `feature/approval-control-system-v16`. No commit or push was performed.


## 12. Last-Purchase-First Price-Hike Reference

### Business rule implemented

The earlier implementation always used the buying Price List. It now evaluates references in this order:

1. Call ERPNext's native `item_last_purchase_rate` for the Item, excluding the current document. This uses submitted PO/PR/PI history and returns the last net purchase rate in the transaction currency and row UOM.
2. If that value is positive, use it and do not query Item Price.
3. Only when no positive Last Purchase Rate exists, retrieve the applicable buying Item Price and apply the existing currency/UOM conversion.
4. If neither source has a positive rate, warn that no Last Purchase Rate or Price List price exists and do not create price-hike approval.

The snapshot stores `reference_source`, `last_purchase_rate`, `price_list_reference_rate`, and the selected `reference_rate`. The review dialog labels the source below Reference Rate. Snapshot identity includes policy version `last_purchase_then_price_list`; an older draft is recaptured under this policy when next saved. No existing request is rewritten automatically.

Once a higher-priced PO is submitted, an unchanged mapped PR/PI sees that submitted rate as the last purchase rate and does not raise the same hike again. A further rate increase is evaluated normally. Purchase Total approval remains independent.

### Browser evidence

| Test ID | Actual local data | Expected and actual result | Status |
|---|---|---|---|
| PH-LAST-01 | GB: Last Purchase Rate ₹116; Standard Buying ₹517; new PO rate ₹132 | `PUR-ORD-2026-00134`, `URY-APR-02342`: reference ₹116, increase ₹16 / 13.79%, Level 2; source label Last Purchase Rate; request left Pending | PASS |
| PH-FALLBACK-01 | `_Test AA Bypass Item`: Last Purchase Rate 0; Standard Buying ₹15; PO rate ₹21 | `PUR-ORD-2026-00135`, `URY-APR-02349`: reference ₹15, increase ₹6 / 40%, Level 2; source label Price List: Standard Buying; request left Pending | PASS |

Screenshots: `PH-REVIEW-last-purchase-reference.png` and `PH-REVIEW-price-list-fallback.png`. Machine-readable evidence: `price-hike-last-purchase-verification-results.json` and `price-hike-price-list-fallback-results.json`.

`PUR-ORD-2026-00133` and `PUR-ORD-2026-00136` are retained setup-attempt drafts, not passing evidence. Stock Settings Item Price auto-update was temporarily disabled for controlled browser setup and restored to `1`. A failed setup allowed native auto-update to move GB's Item Price from ₹517 to ₹132; it was restored to ₹517 before the passing test. The fallback Item Price remained ₹15. Neither passing test submitted its PO, so GB's Last Purchase Rate remained ₹116.

### Automated regression

- `test_price_hike_prefers_last_purchase_rate_without_price_list_lookup`: submitted history at ₹116 overrides a ₹100 Price List and `_price_list_price` is not called.
- `test_last_purchase_reference_delegates_currency_and_uom_conversion`: verifies delegation with document conversion rate and row conversion factor.
- Existing no-history comparison test confirms Price List fallback and stored source metadata.
- The PR lifecycle test now uses a standalone receipt with a genuine above-limit increase; ERPNext's native mapped-document same-rate validation is not bypassed.
- Final 98-test run: **96 PASS**, with only the two previously documented date-sensitive backdated tests failing after the November-to-December rollover. All purchase-price, purchase-total, payment, expense, security, and related lifecycle tests passed.

No Branch limits or Item approval thresholds were changed. No commit or push was performed.


## 13. Backdated Control — Current Verification

Verified on `uryv16.localhost`, company `URY IN`, Branch `URY`, on 1 December 2026. Existing configuration was retained: Master Control enabled, Backdated Control enabled, Previous Month Lock Day 5, P&L Finalization Required enabled, Level 1 Finance Head.

### Root causes found

1. **Date-sensitive test failures:** On 1 December, the previous month is November and its configured activation is 5 December. Two tests expected immediate locking on 1 December. They were corrected to freeze only URY's clock at the actual activation date. A new exact-boundary test proves no lock on day 4 and locking on day 5. Production lock-day logic was correct.
2. **Reopen audit defect:** `finalize_period` explicitly cleared `reopened_by` and `reopened_at`, losing audit information after refinalization. The smallest correction preserves those fields while updating finalization actor/time. Regression and browser verification confirm the history remains visible.

### Current browser results

| Test ID | Actual scenario and record | Result |
|---|---|---|
| BD-01 | `ACC-JV-2026-00033`, 15 November before finalization: no request; submitted | PASS |
| BD-02 | Finance Head finalized November: `URY-LOCK-02379`, 1–30 November | PASS |
| BD-03 | `ACC-JV-2026-00034`, finalized November entry on 1 December before 5 December activation: no request; submitted | PASS |
| BD-04 | `ACC-JV-2026-00035`, 20 October in active finalized period: `URY-APR-02380` Pending, Finance Head, Submit hidden | PASS |
| BD-05 | Finance Head approved through the source JE; `URY-APR-02380` Approved and JE submitted | PASS |
| BD-06 | `ACC-JV-2026-00036` / `URY-APR-02383` Rejected; JE remains Draft and Submit hidden | PASS |
| BD-07 | `ACC-JV-2026-00037`, 1 December current period: no request; submitted | PASS |
| BD-08 | Native closed Accounting Period blocked a 1 January 2020 JE before save; no bypass | PASS |
| BD-09 | October reopened; `ACC-JV-2026-00038` submitted without exception; October refinalized and reopen actor/time preserved | PASS |

Three Notification Log records were verified for `URY-APR-02380`: Pending to Administrator and Finance Head, then Approved to Administrator. The orange Desk warning is also shown when the locked-period draft is saved.

Evidence files: `BD-CURRENT-00-branch-configuration.png`, `BD-CURRENT-02-november-finalized.png`, `BD-CURRENT-04-submit-hidden-pending.png`, `BD-CURRENT-06-rejected-submit-hidden.png`, `BD-CURRENT-08-native-closed-period.png`, `BD-CURRENT-09-october-reopened.png`, and `BD-CURRENT-09-refinalized-history-preserved.png`. Results are consolidated in `backdated-current-verification-results.json`.

Final automated result: **103/103 integration tests passed**. No system clock, company frozen-date, native Accounting Period, Branch role, or approval threshold was changed. No approval status was manipulated directly. No commit or push was performed.
