# URY Approval Control — Manual Test Guide

This guide covers the requirement-compliance checks on `uryv16.localhost`, company `URY IN`. Use the existing Branch `URY` for normal regression and the isolated `URY Audit Alpha` / `URY Audit Beta` records for multi-level and Branch-isolation tests. Never overwrite a real Branch merely to obtain a test result.

## 1. Required setup and safety

1. Confirm the application branch with `git status --short --branch`. The verified branch is `feature/approval-control-system-v16`.
2. Back up the Branch document, including payment, purchase, expense and backdated child tables.
3. Use separate sessions for a non-approver requester, `ury.manager@ury.local`, `finance.head@ury.local`, and a third-level test user when needed.
4. Do not use Administrator for normal approval decisions. Administrator is limited to configuration and isolated fixture setup.
5. Do not change approval status through SQL, force-submit, bypass native accounting validation, or edit an existing submitted transaction to make a test pass.
6. Restore every switch and Item Price setting after the test. Delete generated browser sessions and disable isolated test users after use.

The audit requester and third-level user were disabled after execution. To repeat, provision enabled isolated users with native document permissions but no unintended URY approval role. Employee Advance final submission requires the site's native `Expense Approver` permission.

## 2. General and security checks

Open **Branch → [Branch] → URY Approval & Control**.

Verify Master Approval Control, self-approval, individual feature switches, default Bank limit, Cash/Advance roles, and all child rows.

For each feature:

1. Create a safe document with the requester.
2. Confirm the rule creates a request with the expected Branch, level and role.
3. Attempt submission before approval. Expect the relevant `... approval is required` response.
4. Attempt approval as requester and an unrelated role. Expect HTTP 403.
5. Approve as the configured role through the source document button or existing `decide_approval` browser API.
6. Submit as requester and inspect final docstatus, GL/SLE where applicable, URY Approval Log and Notification Logs.

Self-approval exception to test explicitly:

- General Manager and Finance Head payment self-approval is denied.
- A within-budget Level 1 Employee Advance can currently be self-approved by URY Manager through the explicit exception. Record this as a business decision, not as generic self-approval support.

For feature independence, disable one feature at a time and verify another feature still creates its request. Restore all switches to `1`.

## 3. Purchase Price Hike

### Configuration

Open **Stock → Item → [Item] → Pricing → URY Purchase Price Control**.

Configure:

- Enable Price Control.
- Warning Price Limit and Warning Percentage Limit.
- One child row per authority level in **Approval Limits by Authority Level**, with approval amount and percentage.

Open **Branch → [Branch] → Purchase Approval** and configure the ordered approver roles. Price-hike levels come from Branch; amount/percentage limits come from Item. Item Group is not a fallback.

### Three-level fixture

Use fresh Items with no Last Purchase Rate history and an Alpha Item Price of 1000. The executed `URY-GAP2-*` Items preserve these values:

| Scenario | L1 amount/% | L2 amount/% | L3 amount/% | Actual rate | Expected |
|---|---|---|---|---:|---|
| Amount-only | 10 / 90% | 20 / 95% | 30 / 99% | 1015 | L2 |
| Percentage-only | 100 / 10% | 200 / 20% | 300 / 30% | 1110 | L2 |
| Amount L1 + percentage L2 | 10 / 99% | 20 / 1% | 30 / 2% | 1015 | L3 |
| Percentage L1 + amount L2 | 100 / 1% | 1 / 20% | 2 / 30% | 1015 | L3 |
| All levels | 10 / 10% | 20 / 20% | 30 / 30% | 1310 | L3 |
| Below L1 | 10 / 10% | 20 / 20% | 30 / 30% | 1005 | Warning, no approval |

The rate is the actual purchase rate, not the increase. For example, a 15 increase over 1000 requires rate 1015.

Steps:

1. Open **Buying → Purchase Order → New**.
2. Supplier `ABC`, Company `URY IN`, transaction date, transaction Branch, and the Branch buying Price List.
3. Add the fresh Item, quantity 1 and scenario rate.
4. Save and inspect the saved price snapshot and `purchase_price` request.
5. Attempt Submit before approval.
6. Open the PO as the configured current approver and click **Approve Purchase Price Hike**.
7. Review reference source/rate, purchase rate, increase, percentage, required authority and each level's trigger details.
8. Approve, return as requester and submit normally.

Executed clean evidence:

- Amount-only: `PUR-ORD-2026-00180` / `URY-APR-02736`.
- Percentage-only: `PUR-ORD-2026-00181` / `URY-APR-02738`.
- Amount L1 + percentage L2: `PUR-ORD-2026-00182` / `URY-APR-02740`.
- Percentage L1 + amount L2: `PUR-ORD-2026-00183` / `URY-APR-02742`.
- Final L3: `PUR-ORD-2026-00184` / `URY-APR-02744`.
- Warning only: `PUR-ORD-2026-00185`.

### Branch isolation

Use the same fresh Item with Alpha Price 1000 and Beta Price 2000:

- Alpha rate 1210, three levels → Level 3 URY Owner (`PUR-ORD-2026-00186`).
- Beta rate 2210, two levels → Level 2 Finance Head (`PUR-ORD-2026-00187`).

Create both drafts before submitting either when using the same Item, because Last Purchase Rate is global Item history. Fresh Items avoid cross-test history contamination; this is test-data management, not a claim that Last Purchase Rate is Branch-specific.

Also verify:

- LMN has disabled Item control and no Item Group fallback (`PUR-ORD-2026-00152`).
- Missing reference warns and fails open (`PUR-ORD-2026-00154`).
- USD and alternate-UOM conversions use the actual saved Item Price reference (`PUR-ORD-2026-00165/00166`).

## 4. Purchase Approval and Purchase Total Approval

Open **Branch → [Branch] → Purchase Approval**. Purchase Total uses company-currency `base_grand_total` on PO, PR and PI; it does not use Item price-hike limits.

On live URY, Level 1 ₹500 / URY Manager means exactly ₹500 needs no total request. Above ₹500 routes to final Level 2 Finance Head. Final zero means unlimited final authority. There is no current post-threshold Level 1 approval destination.

Verify normal, exact boundary, above boundary, several Items, both controls together, rejection, modification after approval, and independent PO→PR→PI approvals. Detailed examples are in `URY_BRANCH_APPROVAL_CONTROL_MANUAL_TEST_GUIDE.md`.

## 5. Payment Approval

Open **Branch → [Branch] → Payment Approval**.

For a normal Internal Transfer, use Paid From `11223344556677 - Federal Bank - U` and Paid To `Cash - U`. Supply Reference No/Date for Bank entries. Select the category/mode only when the scenario requires it.

### Live URY boundaries

| Amount / type | Expected |
|---|---|
| General Bank ₹400 / ₹500 | URY Manager |
| General Bank ₹750 / ₹1000 / ₹1500 | Finance Head |
| `URY Test Bank 20000` ₹10000 / ₹20000 | URY Manager |
| Special mode ₹20001 | Finance Head |
| Electricity/Internet ₹1000/₹10000/₹100000 | Finance Head |
| Cash small/large | Configured Cash default, Finance Head on URY |
| Employee/Supplier Advance | Configured Advance default, Finance Head on URY |

### Two-Branch boundaries

Alpha: ₹1000 Manager; ₹1001 Finance; ₹2000 Finance; ₹2001 URY Owner.  
Beta: ₹4000 Manager; ₹5000 Manager; ₹5001 Finance.

Alpha Cash uses Manager and Advance uses Finance; Beta Cash uses Finance and Advance uses Manager. The executed records are `ACC-PAY-2026-00150`–`00160`.

### Split payments and excess

1. Against a ₹30000 invoice, submit ₹15000 with Manager, then save another ₹15000. Expect Finance at cumulative ₹30000.
2. Verify separate invoices independently; two ₹16000 exposures do not become ₹32000.
3. Cancel only a newly created test payment and verify its allocation is excluded.
4. Verify concurrent submissions through the existing integration test and previous two-user browser evidence.
5. Attempt to allocate ₹12000 to a ₹10000 invoice. Native ERPNext must reject it before URY approval.
6. For a valid ₹12000 payment, allocate ₹10000 and leave ₹2000 unallocated. The classification becomes Supplier Advance and Finance Head approves before native submission.

Never implement or claim an approval exception for the invalid direct over-allocation itself.

## 6. Expense Approval

Create isolated Cost Centers linked to the intended Branch and a submitted yearly Budget against `Cost of Goods Sold - U`. Use action Ignore when testing URY routing rather than native Stop.

Executed isolated configuration:

| Branch | Cost Center | Budget | Levels |
|---|---|---:|---|
| Alpha | `URY Gap Expense Alpha - U` | 10000 | Manager / Finance / URY Owner |
| Beta | `URY Gap Expense Beta - U` | 10000 | Manager / Finance |
| URY primary audit | `URY Complete Audit Primary - U` | `BUDGET-00000042`: 10000 | Manager / Finance |
| URY secondary audit | `URY Complete Audit Secondary - U` | `BUDGET-00000043`: 20000 | Manager / Finance |

Open **HR → Employee Advance → New** and set Employee, Company, URY Branch, Advance Account, Expense Account, Cost Center and amount.

Verify:

1. Within budget uses Level 1 Manager.
2. Exactly at remaining budget remains Level 1.
3. Over budget uses the final configured level only; Level 1 is skipped.
4. Payment approval remains independent and uses the Branch advance default.
5. Different Cost Centers select their own Budget.
6. Two concurrent advances reduce availability serially; one cannot reuse the other's available amount.
7. Rejection blocks submission and releases the reservation.
8. Amount changes invalidate old approval and create a replacement.

Missing Budget currently shows a warning and creates no expense request. Payment approval still applies. Record this as PARTIAL until the client confirms fail-open versus fail-closed behavior.

## 7. Backdated Control

Open **Branch → [Branch] → Backdated Control** and configure lock day, P&L finalization requirement and entry approver.

Open **URY Period Lock** to inspect the finalized period. Finance Head uses the supported methods:

```javascript
frappe.call({
  method: "ury.ury.approval.periods.finalize_period",
  args: {branch: "URY", year: 2026, month: 11}
});
```

There is no custom finalize button on the Period Lock form. Only Finance Head can finalize/reopen under current code; this is a hard-coded administration role and is separately reported as a compliance gap.

For Journal Entry:

1. Open **Accounts → Journal Entry → New**.
2. Set native **Branch** to the target Branch. Do not use `custom_ury_branch`; it does not exist on Journal Entry.
3. Use balanced accounts and the intended posting date.
4. Save and inspect the backdated request, alert and Submit visibility.
5. Attempt submission before approval, approve/reject as configured, and verify the resulting native lifecycle.

Executed checks:

- November finalized: `URY-LOCK-02379`.
- 25 November on 3 December before day 5: `ACC-JV-2026-00040`, no request.
- Active October pending/approved: `ACC-JV-2026-00046` / `URY-APR-02612`.
- Active October rejected: `ACC-JV-2026-00047` / `URY-APR-02615`.
- Current period: `ACC-JV-2026-00043`, no request.
- Native closed period: 1 January 2020 remains blocked.
- Reopen/refinalize: `ACC-JV-2026-00044`; October final state and reopen history preserved.

The controlled integration test verifies 4, 5 and 6 December, 30 November and 1 December, and two Branches with lock days 5 and 6. Real-time 4/5/6 December browser rows remain PARTIAL because the audit ran on 3 December without changing the clock.

A finalized month also covers earlier months by design. Do not add a period-start filter that would break that rule. Native reporting-currency requirements remain in force; do not invent historical exchange rates.

## 8. Approval history and final verification

For every scenario record:

- Test ID, Branch, requester and native document.
- Configured amount/percentage/lock-day rule.
- Expected and actual approver.
- Approval Request, decision, remarks and actual actor.
- Final docstatus and relevant GL, stock or reservation effects.
- Browser screenshot or machine-readable browser result and backend evidence.

Open **URY Approval Log** for actor/action history. Query **Notification Log** separately as the requester and current approver because Frappe scopes notifications by recipient.

Final regression command:

```bash
bench --site g1v16.localhost run-tests --app ury --module ury.ury.approval.test_approval_controls
```

Current result: **109 tests ran, OK**. No commit or push is authorized by this task.
