# URY Branch Approval & Backdated Control — Manual Test Guide

Use this guide on `uryv16.localhost`, company `URY IN`, Branch `URY`, application branch `feature/approval-control-system-v16`. The executed audit tag is `URY-COMPLETE-AUDIT-20261203`. Full results are in `URY_BRANCH_APPROVAL_CONTROL_COMPLETE_AUDIT.md`; defects and root causes are in `URY_BRANCH_APPROVAL_CONTROL_DEFECT_REPORT.md`.

## 1. Safety and test personas

Before changing anything:

1. Open **Branch → URY → URY Approval & Control** and export or save every field and child row.
2. Run `git status --short --branch` in `apps/ury` and record existing changes.
3. Do not change approval statuses through SQL, force-submit documents, bypass native accounting rules, or edit existing submitted transactions to make a test pass.
4. Restore every temporary switch and Item Price setting after testing.

Executed personas:

| Persona | User | Purpose |
|---|---|---|
| Requester | `approval.requester@ury.local` | Purchase User, Accounts User, HR Manager, Expense Approver; no URY approval role |
| Level 1 | `ury.manager@ury.local` | URY Manager approvals |
| Final authority | `finance.head@ury.local` | Finance Head approvals and period finalization/reopening |
| Configuration only | `Administrator` | Branch inspection, isolated Budget/Cost Center setup and migration |

The isolated requester was disabled and removed from Branch users after the audit. To repeat it, provision a non-approver with equivalent document permissions and Branch access. Native Employee Advance submission requires `Expense Approver` in this site; that role does not make the user a URY approver.

Use separate browser sessions and reload Desk after changing users so the CSRF token matches. Do not use Administrator for normal approvals.

## 2. General Approval Settings

Navigate to **Branch → URY → URY Approval & Control → General Settings**.

Verify:

- Master Approval Control: enabled.
- Allow Requester Self Approval: disabled.
- Purchase, Payment, Expense and Backdated individual switches: enabled.
- Legacy `custom_ury_enable_purchase_total_approval` may remain stored, but the current consolidated switch is `custom_ury_enable_purchase_approval`.

Security checks:

1. As URY Manager, create a ₹400 general Bank Payment Entry and attempt to approve it as the same user. Expect `Requesters cannot approve their own requests`.
2. As Finance Head, repeat with ₹750 and attempt self-approval. Expect the same rejection.
3. As the non-approver requester, create ₹400 and attempt approval. Expect `You are not the configured approver for this level`; direct submission must also fail.
4. Verify the current within-budget Manager exception separately: a Level 1 Employee Advance within available budget can currently be self-approved by URY Manager. This conflicts with a blanket no-self-approval requirement and needs a business decision.

Feature independence:

1. Disable only one individual switch through Administrator.
2. Create the relevant safe draft and verify that control stops.
3. Verify another control still creates its request. Example: with Payment disabled, a Payment Entry submits without payment approval while a ₹600 PO still requires Finance Head.
4. Restore the switch immediately and confirm its value is `1`.

## 3. Purchase Price Hike

### Configuration

Open **Stock → Item → [Item] → Pricing → URY Purchase Price Control**.

Verify **Enable Price Control**, Warning Price Limit, Warning Percentage Limit, and **Approval Limits by Authority Level**. Branch approvers are Level 1 URY Manager and final Level 2 Finance Head, but current item thresholds route any crossed Level 1 condition to final Level 2.

| Item | Warning amount / % | Level 1 approval amount / % | Level 2 approval amount / % |
|---|---:|---:|---:|
| GB | 5 / 3% | 15 / 20% | 30 / 30% |
| GAR | 8 / 4% | 20 / 10% | 25 / 20% |
| GING | 4 / 2% | 10 / 15% | 20 / 25% |
| SFOIL | 6 / 3% | 18 / 9% | 30 / 15% |
| PZABASE | 12 / 5% | 30 / 15% | 40 / 25% |

Reference priority is **Last Purchase Rate**, then the applicable buying Item Price. Currency and UOM conversion are applied. Warning and approval comparisons use OR logic and strict `>`; equality does not cross a limit.

### Executed rates and expected results

These values used the saved references at audit time. Submitted history changes future Last Purchase Rates, so recalculate future tests from the new transaction snapshot rather than blindly reusing them.

| Item | Saved reference | Below warning | Warning only | Approval case |
|---|---:|---:|---:|---:|
| GB | 116 | 117.74: no warning/request | 119.49: warning only | 131.01: amount crossed, Finance Head |
| GAR | 51 | 52.02: no warning/request | 53.05: warning only | 56.11: percentage crossed, Finance Head |
| GING | 35 | 35.35: no warning/request | 35.71: warning only | 40.26: percentage crossed, Finance Head |
| SFOIL | 96 | 97.44: no warning/request | 98.89: warning only | 104.64: percentage crossed, Finance Head |
| PZABASE | 81 | 83.03: no warning/request | 85.06: warning only | 93.16: percentage crossed, Finance Head |

Steps for each case:

1. Open **Buying → Purchase Order → New**.
2. Select Supplier `ABC`, Company `URY IN`, Date `2026-12-03`, URY Branch `URY`, Buying Price List `Standard Buying`.
3. Add the Item, quantity 1, calculated rate, Cost Center `Main - U`, and expense account `Cost of Goods Sold - U`.
4. Save and inspect the orange warning and **URY Approval Request** entries.
5. For approval, attempt Submit first. Expect `Purchase Price approval is required`.
6. As Finance Head, open the draft PO and click **Approve Purchase Price Hike**.
7. In **Review Purchase Price Hike**, verify Item, quantity/UOM, reference source/rate, purchase rate, increase, percentage and required authority. Expand **Configured limits and trigger details**.
8. Click **Approve Price Hike**. Return as requester and submit through the normal lifecycle.

Examples: `PUR-ORD-2026-00139` through `PUR-ORD-2026-00151` cover below/warning/approval for all five Items. Their original approvals remained valid after other POs changed native `last_purchase_rate`; see DEF-PH-01.

Additional checks:

- **Item Group independence:** LMN in VEGETABLES has Item control disabled. At ₹35, expect no Item Group fallback and no request (`PUR-ORD-2026-00152`).
- **Disabled Item control with total approval:** LMN ₹100 × 6 produces only Purchase Total approval (`PUR-ORD-2026-00153`).
- **Missing reference:** `_Test Std Bypass Item` at ₹35 warns that no Last Purchase Rate or Price List price exists and creates no price-hike request (`PUR-ORD-2026-00154`).
- **Alternate currency:** `_Test Item`, Supplier `_Test Supplier`, `_Test Buying Price List`, USD conversion rate 65.1, `_Test UOM`, rate 101. Saved reference USD 100; warning only; independent Finance total approval (`PUR-ORD-2026-00165`).
- **Alternate UOM:** the same Item with `_Test UOM 1`, factor 10, rate 1010. Saved reference USD 1000; price-hike and total approvals are both required (`PUR-ORD-2026-00166`).

Do not replace reference prices. If temporarily disabling native Item Price auto-update for controlled tests, restore **Stock Settings → Update Existing Price List Rate** to `1` immediately afterward.

## 4. Purchase Approval

Purchase Approval uses the shared Branch approver hierarchy for item-level price-hike decisions. It is not the same control as Purchase Total Approval: Item warning/approval amount and percentage limits determine price-hike routing, while total approval has its own Payment Limit logic. Approving one control never approves the other.

Open **Branch → URY → URY Approval & Control → Purchase Approval**.

Current rules:

- Level 1 Payment Limit ₹500, URY Manager.
- Level 2 Payment Limit ₹0, Finance Head.

## 5. Purchase Total Approval

The calculation is company-currency `base_grand_total`, including taxes/discounts/charges as represented by ERPNext. Exactly ₹500 needs no total approval. Above ₹500 goes directly to final Level 2 Finance Head; zero at final Level 2 means unlimited final authority. Current configuration cannot produce PUR-02's post-threshold URY Manager approval without changing business configuration.

Tests:

1. **Normal:** LMN ₹100 × 1. Expect no request and native submit (`PUR-ORD-2026-00155`).
2. **Exact boundary:** use ₹100 × 5. Expect no total approval.
3. **Above boundary:** LMN ₹100 × 6 = ₹600. Expect Finance Head. URY Manager approval must be denied. Pending submission must fail; Finance approval then allows submit (`PUR-ORD-2026-00156` / `URY-APR-02399`).
4. **Several Items:** two LMN rows of ₹300 each. Expect one total request using ₹600 (`PUR-ORD-2026-00157`).
5. **Both controls:** use a controlled Item whose rate exceeds its Item limit and whose total exceeds ₹500. Approve only Purchase Total and verify price-hike still blocks; then approve price-hike and submit (`PUR-ORD-2026-00158`).
6. **Rejection:** reject the total request as Finance Head with remarks. Expect Draft and blocked submit (`PUR-ORD-2026-00159`).
7. **Change after approval:** approve ₹600, change quantity so the total becomes ₹700, and save. Old request must be Invalidated and a new Pending request created. Approve the replacement (`PUR-ORD-2026-00160`, old `URY-APR-02409`, new `URY-APR-02423`).
8. **PO → PR → PI:** approve and submit each document independently through native **Create** mapping. PO approval is not inherited. Evidence: `PUR-ORD-2026-00161`, `MAT-PRE-2026-00065`, `ACC-PINV-2026-00042`, with three distinct total requests.

## 6. Payment Approval

Open **Branch → URY → URY Approval & Control → Payment Approval**. Preserve all existing rules.

For an Internal Transfer test:

1. Open **Accounts → Payment Entry → New**.
2. Select Payment Type `Internal Transfer`, Company `URY IN`, URY Branch `URY`, posting date, Paid From `11223344556677 - Federal Bank - U`, Paid To `Cash - U`.
3. Enter paid/received amounts and Reference No/Date for Bank transactions. Leave Mode blank for general Bank, choose `URY Test Bank 20000` for special-mode tests, or `Cash` for Cash tests.
4. Set **URY Payment Category** only for Electricity/Internet tests. Leave it blank for normal payments.
5. Save, inspect the Payment approval plan, attempt Submit before approval, then approve as the assigned role and submit as requester.

| Test | Amount / configuration | Expected approver |
|---|---|---|
| PAY-01 / PAY-02 | General Bank ₹400 / ₹500 | URY Manager |
| PAY-03 / PAY-04 / PAY-05 | General Bank ₹750 / ₹1,000 / ₹1,500 | Finance Head |
| PAY-06 / PAY-07 | Special mode ₹10,000 / ₹20,000 | URY Manager |
| PAY-08 | Special mode ₹20,001 | Finance Head |
| Electricity / Internet | ₹1,000, ₹10,000, ₹100,000 each | Finance Head regardless of amount |
| Cash | ₹1,000 and ₹100,000 | Finance Head |
| Employee Advance | Any test amount; no explicit advance rule | Default Finance Head |
| Supplier Advance | Unallocated Supplier Pay, no invoice | Default Finance Head, not general Bank |

Evidence ranges: `ACC-PAY-2026-00119` through `ACC-PAY-2026-00135`; Employee Advance `HR-EAD-2026-00051`.

### Payment above invoice balance

1. Create a ₹10,000 Purchase Invoice through the normal approved lifecycle.
2. Attempt to allocate ₹12,000 directly. Native ERPNext must show `Allocated Amount cannot be greater than outstanding amount` before URY approval (`ACC-PINV-2026-00043`).
3. For valid accounting treatment, allocate only ₹10,000 and leave ₹2,000 unallocated. The classification becomes Supplier Advance and Finance Head must approve. Evidence: `ACC-PAY-2026-00136`, submitted with ₹2,000 unallocated.

Never bypass native over-allocation validation.

### Cumulative split payments

Use Mode `URY Test Bank 20000`:

1. Against a ₹30,000 invoice, pay ₹15,000. Expect URY Manager.
2. Pay another ₹15,000 against the same invoice. Existing ₹15,000 + current ₹15,000 = ₹30,000, so expect Finance Head. Evidence: `ACC-PAY-2026-00137` and `ACC-PAY-2026-00138`.
3. For separate invoices, evaluate exposure independently. Two invoices at ₹16,000 each remain URY Manager, not a combined ₹32,000 (`ACC-PAY-2026-00141`).
4. Cancel only a newly created test payment. Its allocation must be excluded; the replacement at ₹15,000 returns to URY Manager (`ACC-PAY-2026-00142` cancelled, `ACC-PAY-2026-00143` replacement).
5. Changing an approved ₹400 payment to ₹750 must invalidate Manager approval and route the replacement to Finance Head (`ACC-PAY-2026-00145`).

## 7. Expense Approval

### Budget configuration

Open **Accounting → Cost Center** and verify the isolated test Cost Centers are linked to Branch `URY`:

- `URY Complete Audit Primary - U`
- `URY Complete Audit Secondary - U`

Open **Accounting → Budget** and inspect:

| Budget | Cost Center | Account | Fiscal year/distribution | Amount |
|---|---|---|---|---:|
| `BUDGET-00000042` | Primary | `Cost of Goods Sold - U` | 2026-2027, yearly | ₹10,000 |
| `BUDGET-00000043` | Secondary | `Cost of Goods Sold - U` | 2026-2027, yearly | ₹20,000 |

Budget action is Ignore so URY routing, rather than native Stop, is tested. URY calculates distribution amount minus actual expenses, PO/Material Request commitments and other active reservations.

### Employee Advance procedure

Open **HR → Employee Advance → New**:

1. Employee `HR-EMP-00001`, Company `URY IN`, posting date, Advance Account `Debtors - U`.
2. URY Branch `URY`, Expense Account `Cost of Goods Sold - U`, and the test Cost Center.
3. Enter the amount and save.
4. Inspect Expense and Payment requests independently. Payment approval never satisfies Expense approval.
5. Attempt Submit before approvals, approve Payment as Finance Head, attempt Submit again to prove Expense remains blocked, then approve Expense as the assigned role.

Executed sequence:

| Test | Amount / available | Expected route and result |
|---|---|---|
| EXP-01 | ₹1,000 / ₹10,000 primary | URY Manager; `HR-EAD-2026-00052` |
| EXP-02 | ₹9,000 / ₹9,000 remaining | Exact boundary stays URY Manager; `HR-EAD-2026-00053` |
| EXP-03 | ₹1 / ₹0 remaining | Direct final Finance Head, no Level 1; `HR-EAD-2026-00054` |
| EXP-04 | ₹100 / no Budget at `Main - U` | Warning, no expense request; Finance payment still required; `HR-EAD-2026-00055` |
| EXP-05 | ₹1,000 / ₹20,000 secondary | Correct secondary Budget; URY Manager; `HR-EAD-2026-00056` |
| EXP-06 | Reject over-budget advance | Submission blocked; reservation Released; `HR-EAD-2026-00057` |
| EXP-07 | Change approved ₹100 to ₹200 | Old request Invalidated; replacement required; `HR-EAD-2026-00058` |
| EXP-08 | Two concurrent ₹15,000 advances | One Level 1, one direct Finance; availability ₹18,900 then ₹3,900; `HR-EAD-2026-00060/00061` |

The within-budget Manager self-approval example `HR-EAD-2026-00059` is intentionally reported as a requirements conflict. Missing Budget currently warns and fails open; do not describe it as fail-closed.

## 8. Backdated Control

Open **Branch → URY → URY Approval & Control → Backdated Control**:

- Enabled; Previous Month Lock Day 5; P&L Finalization Required enabled; Level 1 Finance Head.

Open **URY Period Lock** and inspect October `URY-LOCK-01505` and November `URY-LOCK-02379`, both Finalized. Finance Head finalizes/reopens through the supported API; there is no custom finalize button on the Period Lock form.

Example Finance Head browser call:

```javascript
frappe.call({
  method: "ury.ury.approval.periods.finalize_period",
  args: {branch: "URY", year: 2026, month: 11}
});
```

For Journal Entry tests, open **Accounts → Journal Entry → New**. Set **Branch = URY** in the native `branch` field. Do not use `custom_ury_branch`: Journal Entry does not have that field, and a non-persisted client-side value would disappear on reload.

Use balanced rows: debit `Cost of Goods Sold - U`, credit `Cash - U`, amount ₹100, appropriate Cost Center and posting date.

| Test | Steps | Expected |
|---|---|---|
| BD-01 | Historical entry only when no finalized current or later period covers it | No URY request. True before-first-finalization is integration-tested on an isolated Branch; live URY is already covered by October finalization |
| BD-02 | Open November Period Lock | Finalized by Finance Head with timestamp |
| BD-03 | Create 25 November JE on 3 December | Before day-5 activation: no request; `ACC-JV-2026-00040` submitted |
| BD-04 | Exact day 4/day 5 boundary | Controlled integration test passed; real-time browser NOT TESTED without clock change |
| BD-05 | Create 20 October JE with native Branch URY | Pending Finance request and blocked submit; `ACC-JV-2026-00046` |
| BD-06 | Finance Head clicks **Approve Backdated Entry** on source JE | Approval then requester submit succeeds; same JE/request |
| BD-07 | Reject 21 October JE as Finance Head | Rejected and blocked; `ACC-JV-2026-00047` |
| BD-08 | Current-period JE | No backdated request; `ACC-JV-2026-00043` submitted |
| BD-09 | Attempt 1 January 2020 JE | Native closed Accounting Period blocks before URY approval |
| BD-10 | Finance reopens October, creates 22 October JE, refinalizes | Reopened entry `ACC-JV-2026-00044` submits without exception; final status restored and reopen history preserved |

A finalized month also covers earlier months by design. Do not add a `period_start` filter that would disable this established behavior.

Native reporting-currency validation remains independent. The September test lacked INR→AED data, so no historical rate should be invented merely to force submission.

## 9. Approval history and notifications

For each accepted request, record:

- Source DocType/name and requester.
- URY Approval Request ID, control type, approval plan, current level and status.
- Assigned role and actual approver.
- Decision, remarks, timestamp and final document docstatus.
- URY Approval Log submit/approve/reject entries.
- Notification Log entries for requester and current approver.

Query notifications as each recipient. Finance Head cannot see other users' Notification Logs through normal permission-scoped list queries; this is expected Frappe behavior, not missing notifications.

## 10. Restoration checklist

- Master/Purchase/Payment/Expense/Backdated switches: `1`.
- Allow Requester Self Approval: `0`.
- Lock day: `5`; P&L Finalization Required: `1`.
- Stock Settings Update Existing Price List Rate: `1`.
- October and November Period Locks: Finalized.
- Original Item Prices unchanged.
- Temporary requester disabled and removed from Branch users; generated browser sessions deleted.
- No code commit or push unless separately authorized.
