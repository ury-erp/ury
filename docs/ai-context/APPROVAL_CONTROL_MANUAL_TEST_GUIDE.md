# URY Approval & Control — Manual Verification Guide

Use this guide on `uryv16.localhost`, company `URY IN`, Branch `URY`. The records below already exist from `URY-APPROVAL-TEST-2026`; open them for evidence or repeat the flow with new documents using the same values. Do not cancel or edit existing submitted business transactions.

## Users

- Requester: `Administrator`
- URY Manager: `ury.manager@ury.local`
- Finance Head: `finance.head@ury.local`
- Unauthorized Finance approver test: `res.test@ury.local`

Approval controls are independent. On a request, first read **Approval Control** and **Control Type** before clicking a decision:

- `purchase_price` = Purchase Price Hike
- `purchase_total` = Purchase Total
- `payment` = Payment
- `expense` = Expense / Budget
- `backdated` = Backdated Entry

# TASK-1 — Purchase Price Hike

## What it does

Compares each controlled Item’s purchase-row `rate` with a saved reference. The reference priority is **Last Purchase Rate first**, using ERPNext’s submitted PO/PR/PI history excluding the current document; **only when that is absent or zero**, URY reads the applicable buying `Item Price`. Native company-to-transaction currency and stock-to-row UOM conversion are applied. Warning amount or percentage uses OR logic. Approval amount or percentage also uses OR logic. Exact equality does not cross a limit.

## Configuration and actual values

Open **Item → Pricing → URY Purchase Price Control**. Branch approvers are Level 1 URY Manager and Level 2 Finance Head, but with the current two-level item rules, a hike crossing Level 1 routes to Level 2.

| Item | Standard Buying reference | Warning amount / % | L1 approval amount / % | L2 approval amount / % |
|---|---:|---:|---:|---:|
| GB — Grill Box | ₹100 | 5 / 3% | 15 / 20% | 30 / 30% |
| GAR — Garlic | ₹30 | 8 / 4% | 20 / 10% | 25 / 20% |
| GING — Ginger | ₹30 | 4 / 2% | 10 / 15% | 20 / 25% |
| SFOIL — Sunflower Oil | ₹77 | 6 / 3% | 18 / 9% | 30 / 15% |
| PZABASE — PIZZA-BASE | ₹50 | 12 / 5% | 30 / 15% | 40 / 25% |

These are local test values, not approved production limits.

## Verify configuration persistence

1. Open each Item using **Stock → Item**.
2. Select **Pricing** and expand **URY Purchase Price Control**.
3. Confirm **Enable Price Control** is checked and both level rows are present.
4. Compare values with the table.
5. If you change a value, click **Save**, leave the page, reopen it, and verify persistence.

Evidence: `PH-config-GB.png`, `PH-config-GAR.png`, `PH-config-GING.png`, `PH-config-SFOIL.png`, `PH-config-PZABASE.png`.

## Repeat the browser flow

For each Item:

1. Open **Buying → Purchase Order → New**.
2. Select supplier `ABC`, company `URY IN`, URY Branch `URY`, and Buying Price List `Standard Buying`.
3. Add the Item with quantity 1 and the rates below. Use Cost Center `Main - U` and warehouse `Direct Retail Warehouse - U` where required.
4. Add remark `URY-APPROVAL-TEST-2026` and save.
5. Check the warning and **URY Approval Request** list.
6. For approval cases, open the request as `finance.head@ury.local` and review the price comparison before approving. Submit the PO as Administrator only after every independent approval control is Approved.

### Review and approve the price-hike comparison

1. Log in as `finance.head@ury.local`.
2. Open the draft Purchase Order and click **Approve Purchase Price Hike**. Alternatively, open its **URY Approval Request** and click **Review Price Comparison**.
3. Confirm the heading shows **Purchase Price Hike**, the source document, required level, and approver. This distinguishes it from Purchase Total approval.
4. Review each controlled Item's quantity/UOM, saved reference, new purchase rate, amount increase, percentage increase, and required authority. The text below Reference Rate must say **Last Purchase Rate** when history exists, or **Price List: &lt;name&gt;** only when no last purchase rate exists.
5. Expand **Configured limits and trigger details**. Check the warning limits and every authority level's amount and percentage limits. **Amount crossed** or **Percentage crossed** identifies the triggered condition; **Within limit** means that condition was not crossed.
6. Click **Approve Price Hike** only when the comparison is correct. The button calls the existing permission-checked approval API; it does not bypass other approvals or submit the purchase document.
7. Close and reopen the source document to verify the Price Hike status. If Purchase Total is also required, approve that separately before submission.

Actual browser examples:

- `PUR-ORD-2026-00131` / `URY-APR-02326`: saved reference ₹100, purchase rate ₹501, increase ₹401 / 401%, Level 2 Finance Head. This request remains Pending.
- `PUR-ORD-2026-00132` / `URY-APR-02337`: saved reference ₹501, purchase rate ₹517, increase ₹16 / 3.19%. Level 1 amount limit ₹15 was crossed; its 20% limit was not. The price request was Approved through the review dialog. Separate Purchase Total request `URY-APR-02335` remains Pending, so the PO remains Draft.

Latest reference-priority browser examples:

- `PUR-ORD-2026-00134` / `URY-APR-02342`: GB has Last Purchase Rate ₹116 and Price List ₹517. At rate ₹132, the dialog uses **Last Purchase Rate ₹116**, giving ₹16 / 13.79% and Level 2. The request remains Pending.
- `PUR-ORD-2026-00135` / `URY-APR-02349`: `_Test AA Bypass Item` has no last purchase rate and Standard Buying ₹15. At rate ₹21, the dialog uses **Price List: Standard Buying**, giving ₹6 / 40% and Level 2. The request remains Pending.

Evidence: `PH-REVIEW-existing-request.png`, `PH-REVIEW-full-comparison-and-limits.png`, `PH-REVIEW-approval-request.png`, `PH-REVIEW-price-approved-total-still-pending.png`, `PH-REVIEW-last-purchase-reference.png`, and `PH-REVIEW-price-list-fallback.png` under `ongoing/item-group-purchase-price-approval/`.

If the comparison is missing, save the draft again to refresh its approval snapshot. Older documents also need a save before the new Last Purchase Rate policy is captured; existing requests are not rewritten automatically. If the current Last Purchase Rate or Item Price differs from the displayed reference, check the document's saved snapshot before changing anything; the reference is intentionally captured for that transaction. If approval actions are absent, confirm that the document is saved, the request is open, and you are the configured current approver rather than the requester.

| Item | Below warning | Warning only | Approval case and expected result |
|---|---:|---:|---|
| GB | ₹101 — no warning/request | ₹106 — warning only | ₹116 — amount-only crossing; Level 2 |
| GAR | ₹30.50 — no warning/request | ₹32 — warning only | ₹51 — Level 2 |
| GING | ₹30.50 — no warning/request | ₹31 — warning only | ₹35 — percentage-only crossing; Level 2 |
| SFOIL | ₹78 — no warning/request | ₹80 — warning only | ₹96 — Level 2 |
| PZABASE | ₹51 — no warning/request | ₹54 — warning only | ₹81 — Level 2 |

Existing POs are respectively `PUR-ORD-2026-00048` through `PUR-ORD-2026-00062`, in groups of below/warning/approval per Item.

## Additional checks

- **Exact boundary:** Create GB at ₹115. Difference is exactly ₹15, below the 20% level. Expect warning but no request. Existing: `PUR-ORD-2026-00063`.
- **No Item Group fallback:** Create LMN at ₹35. It is in VEGETABLES but has no Item-level control. Expect no price-hike action. Existing: `PUR-ORD-2026-00064`.
- **Missing reference:** `PUR-ORD-2026-00101` is historical evidence from when `_Test AA Bypass Item` had no Last Purchase Rate or Standard Buying price. That Item now has a ₹15 Standard Buying price and is used for the fallback example above, so do not reuse it as a missing-reference case. Chicken Fried Rice also has a locally created price and is not a missing-reference example.
- **Duplicates:** Repeatedly saving the same open PO must reuse the request rather than create duplicates.
- **Reference integrity:** The configuration table above records the initial audit values, not permanently fixed live prices. Review each transaction's saved reference source and rate. Later submitted purchases and native Item Price auto-update can change the values used by new documents.
- **Zero reference:** `_Test Std Bypass Item` has zero Standard Buying reference. At ₹35, `PUR-ORD-2026-00080` shows the missing-price warning and no price-hike request.
- **Alternate currency:** `_Test Item` uses `_Test Buying Price List` in USD and `_Test Supplier`. At rate 100.5, `PUR-ORD-2026-00081` has reference 100 and a warning; its independent purchase-total request is not a price-hike request.
- **Alternate UOM:** The same Item uses `_Test UOM 1` with conversion factor 10. At rate 1005, `PUR-ORD-2026-00082` has reference 1000 and a warning. Evidence is in `remaining-edge-verification-results.json`.

## Backend verification

Open **URY Approval Request** and filter by the PO in **Reference Name**. Confirm `control_type = purchase_price`, status, current level and approval plan. Open **URY Approval Log** to inspect submit/approve/reject history.

## Screenshots to capture

Item Pricing configuration, warning dialog, request before approval, and submitted PO.

## Common failures and diagnosis

- **No Price Control section:** Refresh and open Pricing, not Details. The section may be collapsed.
- **No warning:** Verify the Item is enabled, reference Item Price is valid on posting date, and rate exceeds a warning limit.
- **No approval:** Check exact boundary rules and total amount. A separate purchase-total request may still apply above ₹500.
- **Missing reference warning:** This implementation intentionally warns and fails open; add a valid Item Price if approval must be mandatory.

# TASK-2 — Purchase Approval

## What it does

Purchase Total approval is independent of price-hike approval. The current Branch has Level 1 ₹500 / URY Manager and final Level 2 ₹0 / Finance Head. Above ₹500 routes to Level 2; exactly ₹500 needs no total approval.

## Configuration to inspect

Open **Branch → URY → URY Approval & Control → Purchase Approval**.

Confirm:

- Master Approval Control enabled.
- Enable Purchase Approval enabled.
- Level 1 Payment Limit ₹500 and URY Manager.
- Level 2 Payment Limit ₹0 and Finance Head.
- Branch Buying Price List is empty, so the document’s `Standard Buying` is used.

Evidence: `PUR-branch-purchase-configuration.png`.

## Basic scenarios

1. **Normal:** Create GB at ₹100. Expect no request and normal submit. Existing `PUR-ORD-2026-00066`.
2. **Warning only:** Create GB at ₹106. Expect warning but no approval. Existing `PUR-ORD-2026-00067`.
3. **Exact total:** GB ₹100 × 5 = ₹500. Expect no total approval. Existing `PUR-ORD-2026-00068`.

## Combined price hike and total

1. Create GB at ₹501.
2. Save and verify two requests: **Purchase Total** and **Purchase Price Hike**, both Level 2.
3. As Finance Head, approve only **Purchase Total** (`URY-APR-01371`).
4. Attempt submit. It must fail because price-hike approval is still pending.
5. Approve **Purchase Price Hike** (`URY-APR-01369`).
6. Submit again as Administrator. It must succeed. Existing `PUR-ORD-2026-00069`.

This proves one control never approves the other.

## Rejection and modification

- Open `PUR-ORD-2026-00070` and its rejected request `URY-APR-01375`. Confirm rejection remarks and that the PO remains Draft.
- For modification, create GB at ₹116, approve it, change rate to ₹117, and save. The old request must become Invalidated and a new Pending request must appear. Approve the replacement and submit. Existing `PUR-ORD-2026-00071`, old `URY-APR-01378`, new `URY-APR-01382`.

## Multiple Items

Create one PO containing GB at ₹116 and GING at ₹35. Expect both Item rows in price-hike details and one Level 2 request at the highest required authority. Existing `PUR-ORD-2026-00072`, request `URY-APR-01385`.

## PO → PR → PI

1. Open `PUR-ORD-2026-00073` and its approved request `URY-APR-01388`.
2. Open PR `MAT-PRE-2026-00063` and request `URY-APR-01391`.
3. Open PI `ACC-PINV-2026-00009` and request `URY-APR-01394`.
4. Verify the request IDs are different. PO approval was not inherited.
5. For a repeat, create each downstream document through the native **Create** menu, then approve and submit each independently.

## Backend and screenshots

Filter Approval Requests by `reference_doctype` and `reference_name`. Capture the Branch configuration, two-control PO, rejection, invalidation, and each downstream request.

Common issue: a submitted document changing after approval must invalidate the old request. Do not approve through SQL; use the approver’s button or API.

# TASK-3 — Payment Approval

## Configuration to inspect

Open **Branch → URY → URY Approval & Control → Payment Approval** and verify:

- Master and Payment Approval are enabled.
- Default Bank Payment Limit ₹100,000; Cash and Advance fallback roles are Finance Head.
- Existing general Bank rules remain L1 ₹500 / URY Manager and L2 ₹1,000 / Finance Head.
- Electricity and Internet each have one final Finance Head rule.
- `URY Test Bank 20000` has mode-specific Bank rules: L1 ₹20,000 / URY Manager and final L2 / Finance Head.

The test mode isolates cumulative testing without changing the existing ₹500/₹1,000 limits. Configuration screenshot: `PAY-FIX-branch-category-and-cumulative-rules.png`.

On **Payment Entry**, **URY Payment Category** supports Statutory, Electricity, Internet and Utility. Leave it blank for normal payments. The hidden exposure snapshot stores classification and per-invoice exposure. The full snapshot is visible in the Approval Request **Details** field.

## Standard browser procedure

1. Log in as `Administrator` and open **Accounts → Payment Entry → New**.
2. Select URY Branch `URY`, company `URY IN`, posting date, and INR accounts. Use `11223344556677 - Federal Bank - U` as Paid From; use `Cash - U` for Internal Transfer or `Creditors - U` for Supplier Pay.
3. Enter the amount and test-specific category/mode/references. Bank transactions also need Reference No and Reference Date.
4. Save and open **URY Approval Request**. Check **Approval Control: Payment**, requested amount, approval plan and Details.
5. Log in as the planned approver in a separate session. Click **Approve Payment**, **Reject Payment**, or **Request Changes: Payment** as required.
6. Return to the Payment Entry as Administrator and submit. Pending or rejected approval must block submission; valid approval must allow it unless a native ERPNext rule also blocks the transaction.
7. Capture the source document, request before decision, approver action, final status and Approval Log.

Existing Bank regression records: `ACC-PAY-2026-00065` through `ACC-PAY-2026-00068`, with requests `URY-APR-01697`, `01700`, `01703`, and `01706`. Amounts ₹100 and ₹500 use URY Manager; ₹501 and ₹1,001 use Finance Head.

## PAY-F01 — Electricity and Internet

For each row, create an Internal Transfer with no party, select the stated **URY Payment Category**, save, and verify a Finance Head request. Approve as `finance.head@ury.local` and submit.

| Test | Category / amount | Expected | Actual record / request |
|---|---|---|---|
| PAY-F01-A | Electricity ₹2,000 | Finance Head | `ACC-PAY-2026-00069` / `URY-APR-01709` |
| PAY-F01-B | Electricity ₹50,000 | Finance Head | `ACC-PAY-2026-00070` / `URY-APR-01712` |
| PAY-F01-C | Internet ₹1,000 | Finance Head | `ACC-PAY-2026-00071` / `URY-APR-01715` |
| PAY-F01-D | Internet ₹25,000 | Finance Head | `ACC-PAY-2026-00072` / `URY-APR-01718` |
| PAY-F01-E | Normal Bank ₹5,000, blank category | Existing Bank rule, Finance Head | `ACC-PAY-2026-00073` / `URY-APR-01721` |

The Details `payment_classification` must match the selected category. The normal Bank record must say `Bank`, proving that utility rules do not leak into ordinary payments.

## PAY-F02 — Supplier and Employee Advances

### Supplier Advance

1. Create Payment Entry **Pay**, Supplier `ABC`, with no invoice references.
2. Enter ₹5,000 or ₹50,000. The unallocated amount is the full payment, so classification is `Supplier Advance`.
3. Expect the Branch Default Advance Approver, Finance Head. Approve and submit.

Records: `ACC-PAY-2026-00074` / `URY-APR-01724` and `ACC-PAY-2026-00075` / `URY-APR-01727`.

### Normal Supplier Payment and Employee Advance

- Create a fully allocated invoice payment for ₹5,000. Unallocated amount is zero, so classification remains `Bank`. Record: `ACC-PAY-2026-00076` / `URY-APR-01733`.
- Create Employee Advance for `HR-EMP-00001`, ₹10,000, advance account `Debtors - U`, Cost Center `Main - U`. Expect the existing Finance Head route. Record: `HR-EAD-2026-00012` / `URY-APR-01736`.
- Purchase Order payments are also Supplier Advances, even when fully allocated to the Order. Fully allocated Purchase Invoice payments remain ordinary Bank payments.

## PAY-F03 — Payment above invoice balance

### Native over-allocation must remain blocked

1. Open a ₹10,000 Purchase Invoice with ₹10,000 outstanding.
2. Attempt to allocate ₹12,000 directly to that invoice.
3. ERPNext must show `Allocated Amount cannot be greater than outstanding amount` before any URY approval can authorize it. Do not bypass this validation.

The native test invoice is `ACC-PINV-2026-00021`; screenshot: `PAY-F03-native-over-allocation-preserved.png`.

### Valid Finance Head exception route

1. Use total payment ₹12,000 but allocate only ₹10,000 to the invoice.
2. Leave ₹2,000 unallocated. ERPNext treats this as a Supplier Advance, which is the approved accounting treatment for the excess.
3. Save and inspect the request: classification `Supplier Advance`, unallocated advance ₹2,000, invoice and supplier details, and the accounting-treatment text.
4. Finance Head must approve before submission. Rejection must block submission.

Evidence:

- Rejected route: `ACC-PAY-2026-00079` / `URY-APR-01754`, Draft.
- Approved route: `ACC-PAY-2026-00080` / `URY-APR-01757`, Submitted with ₹2,000 unallocated.
- Normal ₹8,000 and exact ₹10,000 payments also passed: `ACC-PAY-2026-00077` and `ACC-PAY-2026-00078`.

Do not report direct over-allocation as approved; only the valid invoice-plus-unallocated-advance route is supported.

## PAY-F04 — Cumulative split payments

For all rows, use Supplier `ABC`, invoice references, and Mode of Payment `URY Test Bank 20000`.

Exposure is calculated independently per invoice:

```text
existing eligible submitted allocations in company currency
+ current proposed allocation in company currency
= cumulative exposure
```

Cancelled Payment Entries are excluded. Multiple invoices in one Payment Entry are not combined. The snapshot is part of the approval fingerprint, so exposure changes invalidate an approved request. A pending request may be reused with an updated plan without creating a duplicate.

| Test | Steps and expected result | Actual evidence |
|---|---|---|
| PAY-F04-A | ₹15,000 first, URY Manager; second ₹15,000 makes ₹30,000 and needs Finance Head | Invoice `ACC-PINV-2026-00034`; second `ACC-PAY-2026-00105` / `URY-APR-01874` |
| PAY-F04-B | ₹10,000 + ₹10,000 = exactly ₹20,000; remains URY Manager | Invoice `ACC-PINV-2026-00035`; second `ACC-PAY-2026-00107` / `URY-APR-01883` |
| PAY-F04-C | ₹10,000 + ₹10,001 = ₹20,001; needs Finance Head | Invoice `ACC-PINV-2026-00036`; second `ACC-PAY-2026-00109` / `URY-APR-01892` |
| PAY-F04-D | Pay ₹15,000 against each of two invoices, then ₹1,000 against each in one Payment Entry. Each exposure is ₹16,000, not combined ₹32,000; URY Manager | Invoices `ACC-PINV-2026-00037` and `00038`; combined `ACC-PAY-2026-00112` / `URY-APR-01907` |
| PAY-F04-E | Create second payment at Finance level, cancel only the new first test payment `ACC-PAY-2026-00113`, and resave second. Prior exposure becomes zero; pending request is reused at URY Manager | Invoice `ACC-PINV-2026-00039`; second `ACC-PAY-2026-00114` / `URY-APR-01916` |
| PAY-F04-F | After ₹19,000, two users race two approved ₹1,000 payments. One submits at ₹20,000; the other is blocked and needs Finance Head at ₹21,000 | Invoice `ACC-PINV-2026-00040`; drafts `ACC-PAY-2026-00116` and `00117`; blocked request `URY-APR-01933` |

For the concurrency repeat, use separate Administrator and Finance Head browser sessions. Save the blocked draft again to refresh its exposure. Do not self-approve the Finance Head requester’s new request.

## Common failures and diagnosis

- `No Bank payment approval rule...`: inspect Payment Type and Mode on the Branch rows.
- `different account types`: Supplier Pay normally uses Bank/Cash → Creditors.
- `Allocated Amount cannot be greater than outstanding amount`: use the valid unallocated-advance route; never bypass native validation.
- `Requesters cannot approve their own requests`: expected while self-approval is disabled; use a different approver session.
- `not the configured approver`: read the role in the request approval plan.
- Second split payment stays at the lower level: refresh the Payment Entry and inspect Details for stale outstanding data, invoice identity, currency conversion and cancelled allocations.
- Approved request becomes invalid after another payment: expected; exposure changed. Approve the replacement at the newly required level.
- `Invalid Request` after changing users: use separate sessions or reload Desk so the CSRF token matches the logged-in user.

# TASK-4 — Expense Approval

## Configuration and actual budget

Branch Expense Approval is enabled with Level 1 URY Manager and Level 2 Finance Head.

Open:

- `BUDGET-00000005`: `URY Approval Annual - U`, `Cost of Goods Sold - U`, yearly ₹150,000.
- `BUDGET-00000006`: `URY Approval Annual Other - U`, yearly ₹20,000.

Primary calculation:

```text
₹150,000 budget
− ₹75,000 actual (ACC-JV-2026-00003)
− ₹35,000 PO commitment (PUR-ORD-2026-00076)
= ₹40,000 available
```

`BUDGET-00000001` through `BUDGET-00000004` were initial setup attempts and are not used for these checks.

## Within and exact remaining

1. Create Employee Advance with `HR-EMP-00001`, Branch URY, expense account `Cost of Goods Sold - U`, Cost Center `URY Approval Annual - U`, and amount ₹30,000.
2. Save and inspect expense details: available must be ₹40,000 and approval plan one level.
3. Approve expense as URY Manager and payment as Finance Head.
4. Submit as Administrator. Existing `HR-EAD-2026-00002`.
5. Create another for exactly the remaining ₹10,000 and repeat. Existing `HR-EAD-2026-00003`.

## Above budget

Create the same type of Advance for ₹60,000 when available is zero. The expense request must start directly at Level 2 Finance Head; Level 1 URY Manager is not included. Finance Head must approve before submission.

## Missing and different Budgets

- **Missing Budget:** Use `Main - U` with ₹500. Expect warning and no expense request; payment approval is still required. Existing `HR-EAD-2026-00005`.
- **Different Cost Center:** Use `URY Approval Annual Other - U` with ₹1,000. Details must reference `BUDGET-00000006`, not the primary Budget. Existing `HR-EAD-2026-00006`.

## Concurrency

1. Ensure secondary Budget has ₹19,000 available after the ₹1,000 reservation.
2. Open two Employee Advances in separate tabs for ₹15,000 each.
3. Save them concurrently.
4. One request must see ₹19,000 and route to Level 1; the other must see ₹4,000 and route directly to Level 2. Each request has only its selected approver.
5. Existing: `HR-EAD-2026-00007` / `URY-APR-01490` and `HR-EAD-2026-00008` / `URY-APR-01495`.
6. Check both Budget Reservations are Reserved.

## Rejection and modification

Open `HR-EAD-2026-00009`. Old request `URY-APR-01500` is Rejected. The amount was changed to ₹2,000, creating new Pending request `URY-APR-01503`. Confirm the old request was not reused.

Current regression evidence uses isolated Budgets `BUDGET-00000039` and `BUDGET-00000040`, with advances `HR-EAD-2026-00041` through `HR-EAD-2026-00048`. These cover within-budget, exact remaining, over-budget, missing Budget, different Cost Center, concurrent expenses, rejection and modification.

## Backend verification and common failures

Inspect request **Details** for Budget, available and amount. Inspect **URY Budget Reservation** for Reserved/Consumed/Released. Missing Budget warns and fails open by design. If actuals or commitments look wrong, verify account, Cost Center, posting date and Budget distribution before changing configuration.

# TASK-5 — Backdated Control

## Configuration

Open **Branch → URY → URY Approval & Control → Backdated Control**.

Confirm:

- Enable Backdated Control enabled.
- Previous Month Lock Day 5.
- P&L Finalization Required enabled.
- Level 1 Finance Head.

Evidence: `BD-branch-backdated-configuration.png`.

## Current working flow verified on 1 December 2026

1. **Before P&L finalization:** Administrator created `ACC-JV-2026-00033`, dated 15 November, for ₹100 with debit `Cost of Goods Sold - U` and credit `Cash - U`, Branch URY. No backdated request was created and the JE submitted normally.
2. **Finalize the month:** Finance Head called the supported `ury.ury.approval.periods.finalize_period` POST API with Branch `URY`, year `2026`, month `11`. This created `URY-LOCK-02379` for 1–30 November, Finalized, with actor and timestamp. There is currently no custom finalize button on the Period Lock form.
3. **Before the configured lock day:** On 1 December, Administrator created and submitted `ACC-JV-2026-00034`, dated 16 November. November was Finalized, but day 5 means activation on 5 December. No backdated request was required.
4. **After a lock is active:** October `URY-LOCK-01505` was already Finalized and active since 5 November. Administrator saved `ACC-JV-2026-00035`, dated 20 October. URY created `URY-APR-02380`, Pending, Level 1 Finance Head, and displayed the locked-period alert. Submit was hidden and backend submission required approval.
5. **Approve the exception:** Finance Head opened the same JE, clicked **Approve Backdated Entry**, and confirmed. The request became Approved and the approval log/Notification Logs were written. Administrator then submitted the JE successfully.
6. **Reject an exception:** `ACC-JV-2026-00036`, dated 21 October, has rejected request `URY-APR-02383`. Its reason is retained in URY Approval Log; it remains Draft and Submit stays hidden.
7. **Current period:** `ACC-JV-2026-00037`, dated 1 December, required no backdated approval and submitted normally.
8. **Native ERPNext still wins:** A JE dated 1 January 2020 was blocked before saving by `URY-APPROVAL-TEST-2026 NATIVE-2020-01-01 - U`. URY approval cannot override an ERPNext Accounting Period or company frozen-date restriction.
9. **Controlled reopening:** Finance Head reopened October with remarks, and `ACC-JV-2026-00038`, dated 22 October, submitted without exception while Reopened. October was then finalized again. `reopened_by`, `reopened_at`, and remarks now remain visible after refinalization; see `BD-CURRENT-09-refinalized-history-preserved.png`.

The current machine-readable results are in `backdated-current-verification-results.json`, `backdated-native-reopen-results.json`, and `backdated-refinalize-audit-results.json`.

## Before finalization

Create a balanced Journal Entry dated 2026-10-15 for ₹100 using `Cost of Goods Sold - U` and `Cash - U`, Branch URY. Before October is finalized, expect no backdated request and normal submit. Existing `ACC-JV-2026-00004`.

## Finalize and approve an exception

1. Log in as Finance Head.
2. Finalize October 2026 using `ury.ury.approval.periods.finalize_period` through the supported API.
3. Open `URY-LOCK-01505` and confirm October 1–31 is Finalized with user and timestamp.
4. Create a Journal Entry dated 2026-10-20.
5. Expect locked-period warning and a `backdated` request. Attempt submit; it must fail.
6. Approve as Finance Head and submit again. Existing `ACC-JV-2026-00005`, request `URY-APR-01506`.
7. Open Notification Log and confirm an alert exists for the request.

## Rejection and current period

- For rejection, use a Journal Entry dated 2026-10-21, reject as Finance Head, and verify submission remains blocked. Existing `ACC-JV-2026-00006`, request `URY-APR-01509`.
- Historical current-period example: `ACC-JV-2026-00007`, dated 2026-11-30 when that was the current date. For the current verification, use `ACC-JV-2026-00037`, dated 2026-12-01. Expect no backdated request and normal submit.

## Controlled reopening

1. As Finance Head, call `reopen_period` for October with remarks `URY-APPROVAL-TEST-2026 controlled reopen`.
2. Confirm `URY-LOCK-01505` becomes Reopened with actor, time and remarks.
3. Create October 22 JE. It should submit without backdated approval. Existing `ACC-JV-2026-00008`.
4. Finalize October again to restore the locked state while retaining reopen history.

Current regression records are `ACC-JV-2026-00029` through `ACC-JV-2026-00032`, with backdated request `URY-APR-02320`. They verify blocked submission, approval, rejection, current-period behavior, alerts and controlled reopening.

## Boundaries and native restrictions

- Before-lock-day behavior is now browser-tested: finalized November entry `ACC-JV-2026-00034` submitted on 1 December before the 5 December activation. Exact day-before/day-of boundaries are also covered by `test_finalized_period_respects_exact_lock_day_boundary`; no system clock was changed.
- For native closed-period verification, open `URY-APPROVAL-TEST-2026 NATIVE-2020-01-01 - U`. It closes only Journal Entry on 2020-01-01 and no previous Journal Entries existed on that date. Attempt a balanced Journal Entry on that date; native ERPNext must block it. Screenshot: `BD-08-native-closed-period-block.png`. URY approval must not bypass this restriction.

## Common failures

- **Invalid Request during finalize/reopen:** reload Desk after switching users so the session and CSRF token match.
- **Only Finance Head can finalize or reopen:** use `finance.head@ury.local`.
- **Backdated request not created:** check Branch, posting date, Period Lock status, finalization requirement and activation date.
- **Approved but still blocked:** inspect the document-version hash and whether a native field changed after approval; do not manually mark the request Approved.
