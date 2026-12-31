# Purchase Total Approval Implementation

## Scope and confirmed business rules

Purchase Total Approval is an independent approval control for:

- Purchase Order
- Purchase Invoice
- Purchase Receipt

The confirmed rules are:

1. Compare the transaction's company-currency `base_grand_total` with the configured Payment Limits.
2. Escalate only when the amount is strictly greater than a limit. An amount exactly equal to a limit remains within that level's authority.
3. Amounts less than or equal to the Level 1 limit do not require total-based approval.
4. Above Level 1, route directly to the applicable approval level. Lower levels are not added to the approval plan.
5. Intermediate levels require increasing positive limits. The final approver has no upper ceiling and its limit is saved as zero.
6. Material Request and other purchasing-related DocTypes are not included because they were not part of the confirmed coverage.

## Existing implementation findings and root cause

The existing Purchase Approval configuration reused `URY Approval Level`, whose `threshold` field is labelled and implemented as **Payment Threshold**. Purchase Price Hike Approval used the level, approver role, and approver user from those rows, but did not read the threshold.

The existing purchase validator in `ury/ury/approval/purchases.py` evaluates controlled item rates against Item Price and Item-owned price-hike limits. It uses the document grand total only as the approval request's displayed amount after a price-hike violation has been found. It does not implement a transaction-total rule.

Consequently, `PUR-ORD-2026-00046` could be submitted for ₹590.50 without a total-based request even though the Purchase Approval table displayed ₹500 and ₹1,000 payment-threshold values. The item-price workflow also did not apply because the items were not price-controlled and their rates matched their reference prices.

Budget Validation was a separate execution path. Its missing-budget warning and fail-open behavior were intentional and are unchanged by this feature.

## Configuration and schema

### Branch custom field

`Branch.custom_ury_enable_purchase_approval`

- Label: **Enable Purchase Approval**.
- Controls Purchase Total Approval and requires **Master Approval Control**.
- Defaults to disabled on existing branches until explicitly configured.
- Does not gate Purchase Price Hike Approval. Price-hike checks require **Master Approval Control** and are enabled independently on each Item through **Enable Price Control**.

The former `custom_ury_enable_purchase_total_approval` field is hidden and no longer read. Patch `v3_50` copies its enabled value into the single purchase switch before hiding it, preserving total approval on Branches that had already enabled it. This removes the duplicate Branch checkbox without adding a second price-hike control.

### Approval Level child tables

`Branch.custom_ury_purchase_approval_levels` uses the dedicated `URY Purchase Approval Level` child DocType. It contains exactly three fields:

- `level` — purchase authority order.
- `payment_limit` — company-currency total-authority limit, labelled **Payment Limit**.
- `approver_role` — role allowed to approve the level.

Payment Type, Mode of Payment, Approver User, and payment-specific threshold fields are not present in this purchase child table.

The existing shared `URY Approval Level` remains in use by payment, expense, and backdated configuration. Its `threshold` field, labelled **Payment Limit**, is used only by payment routing. Purchase and payment limits are therefore separated by both DocType and fieldname; changing one cannot affect the other.

For Purchase Total Approval:

- Level 1 requires a non-negative limit; amounts at or below it need no total approval.
- With two or more levels, Level 1 and every intermediate level require a positive, strictly increasing Payment Limit.
- A higher level cannot be added while the preceding level has a zero or blank limit.
- The final approver has no ceiling, and validation automatically saves its Payment Limit as `0`.
- Existing single-level behavior is preserved: its configured limit remains in place, and amounts above it route to that same sole approver.

`approver_user` was removed from the child-table configuration. Every level now requires `approver_role`. New approval plans therefore use roles only. The approval service still understands user-based plans persisted on older requests so those requests can complete safely.

Purchase Price Hike Approval and Purchase Total Approval share the Branch level numbers and approver roles, but their limits and routing inputs remain independent. There is no Branch price-hike enable switch.

### URY Approval Request

The `control_type` options now include `purchase_total`. Existing request, approval log, notification, workflow-state, and authorization records are reused without modification to their processing logic.

### Migration

`ury.patches.v3_49.add_purchase_total_approval_custom_fields` creates the limit configuration through the existing approval setup function. The DocType JSON migration adds the child field and control-type option. `ury.patches.v3_50.consolidate_purchase_approval_switch` preserves the enabled total-approval setting on the single Branch purchase switch and hides the superseded duplicate checkbox. `ury.patches.v3_51.configure_purchase_payment_limits` sets the final purchase approver's Payment Limit to zero on multi-level configurations and refreshes the context-specific labels and descriptions. `ury.patches.v3_52.separate_purchase_approval_levels` copies each existing purchase row's level, limit, approver role, order, and standard ownership fields into `URY Purchase Approval Level`, verifies every copied row, removes the old purchase rows, and updates the Branch table option.

Payment-specific `threshold` values are not copied into purchase limits or rewritten by these migrations. Administrators must populate the purchase **Payment Limit** values explicitly and enable **Enable Purchase Approval**.

## Active-site deployment

`uryv16.localhost` was migrated successfully after the test-site verification. Branch `URY` was then configured as follows:

- Master Approval Control: enabled, unchanged
- Enable Purchase Approval: enabled; this is the single Purchase Total Approval switch
- Item Enable Price Control: configured independently per Item for price-hike checks
- Enable Expense Approval: enabled, unchanged
- Level 1 Payment Limit: ₹500, approver `URY Manager`
- Final Level 2 Payment Limit: ₹0 (unlimited), approver `Finance Head`
- Existing payment-only `threshold` values: ₹500 and ₹1,000, unchanged
- Purchase Approval Levels use `URY Purchase Approval Level` with only Level, Payment Limit, and Approver Role
- Approver User is not present; all levels use Approver Role

`PUR-ORD-2026-00046` was already submitted before this implementation and remains unchanged. The new control applies to subsequent validation and submission activity.

## Amount calculation

The comparison field is `base_grand_total`, in the company's default currency.

- Native ERPNext calculates this field from the transaction grand total and conversion rate.
- Item discounts, document discounts, taxes, and additional charges are included according to the transaction's native grand-total calculation.
- Multi-currency transactions are therefore compared against one consistent company-currency Payment Limit.
- The request's `requested_amount` is the same `base_grand_total` value.
- Request details record the amount field, company currency, transaction currency, transaction grand total, conversion rate, selected level, and selected Payment Limit.

Examples with Level 1 = ₹500 / URY Manager and final Level 2 = ₹0 (unlimited) / Finance Head:

| Company-currency grand total | Total approval result |
|---|---|
| ₹499.99 | No total approval |
| ₹500.00 | No total approval |
| ₹500.01 | Level 2 Finance Head only |
| ₹590.50 | Level 2 Finance Head only |
| ₹1,000.00 | Level 2 Finance Head only |
| ₹1,000.01 | Highest configured level, Finance Head only |

For a USD transaction with a transaction grand total of USD 10 and conversion rate 80, the comparison uses the native `base_grand_total` of ₹800, not USD 10.

## Backend flow

`ury/ury/approval/purchase_totals.py` implements the independent control:

1. Resolve the transaction's URY Branch using the existing branch resolver.
2. Return without total processing when the Branch is unresolved, mixed, master-disabled, or total-approval-disabled.
3. Read existing purchase approver roles and Payment Limits.
4. Compare `base_grand_total` using the confirmed boundary, intermediate-limit, and unlimited-final-approver rules.
5. Invalidate an obsolete total request when the total no longer requires approval.
6. Otherwise create or update a `purchase_total` request through the existing `request_approval` service.
7. On submit, call the existing `assert_approved` service when total approval is required.
8. On cancellation, invalidate the total request through the existing service.

The existing document-version hash covers business fields and item rows. Changing an amount after approval invalidates the approved request and creates or updates a pending request as appropriate. Repeated saves reuse an open request. Rejected, cancelled, invalidated, or hash-mismatched requests cannot authorize submission.

Server-side `validate`, `before_submit`, and `on_cancel` hooks are registered for all three confirmed DocTypes. No client-only restriction is relied upon.

### Desk user interface

`ury/public/js/approval_documents.js` is registered through `doctype_js` for Purchase Order, Purchase Receipt, and Purchase Invoice. On each saved document it calls `ury.ury.approval.service.get_document_approvals` and displays the latest request for each independent control, including status, current level, approver, and requested amount.

The status API first verifies the user's native read permission on the referenced document. It calculates `can_decide` on the server using the existing approver-role/user checks, enabled-user validation, self-approval setting, request status, and draft document state. It returns only the fields needed by Desk and does not expose the document-version hash.

For an open request where `can_decide` is true, Desk provides:

- A direct primary **Approve [Control]** button with confirmation.
- **Reject [Control]** and **Request Changes: [Control]** under the **Approval** menu.
- Mandatory remarks in the rejection/change-request dialog.
- Automatic document and status refresh after the decision.

Requesters and unauthorized users see approval status without decision buttons. Decided requests do not show actions. When the form has unsaved changes, actions remain hidden and Desk asks the user to save first so the approval request is re-evaluated before a decision. These controls supplement rather than replace the existing server-side decision and submission authorization.

### Time and lifecycle hash reliability

Before hashing, fields declared as `Time` in DocType metadata are normalized with `get_time(value).isoformat()`, including child-table Time fields. Strings, `datetime.time`, and `datetime.timedelta` therefore produce the same hash for the same value, including midnight, single-digit hours, and microseconds. Only the hash payload is normalized; document and database values are unchanged.

When ERPNext's **Edit Posting Date and Time** is disabled, its automatically refreshed `posting_date` and `posting_time` are excluded from the hash. This prevents an unchanged approved PR/PI from becoming invalid during native save, submit, or a midnight rollover. Explicit posting date/time values remain covered and genuine changes still require reapproval.

The active-site audit found no approved purchase-price/total requests requiring a hash backfill. Existing pending requests are recalculated on their next validation/save. Other sites with older approved requests require a compatibility audit rather than an automatic approval reset.

### Downstream PO, PR, and PI behavior

Native PO → PR, PO → PI, and PR → PI mapping preserves `custom_ury_branch` and native source links. Approval requests and the price snapshot are not copied. Each downstream document independently evaluates its own `base_grand_total`, price hike, budget, and other controls. PO approval is never inherited automatically by PR or PI.

Creating a downstream document does not invalidate the source approval. Repeated saves reuse an open request. Partial receipts/invoices are evaluated per document; their amounts are not accumulated into a new split-document rule. Cancellation invalidates only the cancelled document's requests, subject to native ERPNext linked-document restrictions.

Post-approval quantity, rate, tax, discount, charge, conversion-rate, branch, or source-link changes are re-evaluated through the normal validation and hash flow. If approval remains necessary, the old approval is invalidated and a new pending request blocks submission. If total approval is no longer necessary, the obsolete total request is invalidated and submission can proceed only when no other independent control blocks it.

ERPNext's native linked-rate rule remains authoritative: with the current Buying Settings, changing a PO-linked PR/PI rate is rejected before URY revalidation. Standalone PI price-hike changes independently invalidate and recreate `purchase_price` requests without creating a total request while the total remains below Level 1. Purchase Invoice `remarks` remains excluded by the existing lifecycle-hash rule.

## Independence from Purchase Price Hike Approval

Purchase Price Hike Approval remains in `purchases.py` and retains its existing calculation and routing. Its Branch-specific enable gate was removed: **Master Approval Control** remains required, and each Item's **Enable Price Control** switch now determines whether that Item is evaluated. The single Branch **Enable Purchase Approval** switch controls only Purchase Total Approval.

The Item-driven workflow retains:

- Item Enable Price Control switch
- Item Price reference and snapshot behavior
- Warning amount and percentage limits
- Item-specific approval amount and percentage limits
- Purchase-price request type and submission guard

The new feature does not import or call the price-hike evaluator. A price hike below the total threshold creates only a `purchase_price` request. A total violation without a price hike creates only a `purchase_total` request. When both apply, both requests must be approved independently.

Current multi-Branch price-hike behavior was verified with two Branches sharing one Item:

- The Branch Buying Price List determines the branch-specific reference Item Price.
- The Branch Purchase Approval Levels determine the approver role for the selected level.
- Item Enable Price Control, warning amount/percentage, and approval amount/percentage limits are shared globally across all Branches.
- Consequently, different reference prices and approvers are supported, but different warning or approval limits for the same Item in different Branches are not currently supported. A separate Item branch-configuration design is required for that capability.

### Recommended branch-specific price-hike design (not implemented)

1. Add an Item child table **URY Item Branch Price Control** with Branch, Enable Price Control, Warning Price Limit, Warning Percentage Limit, and optional Buying Price List.
2. Add Branch to Item price approval-limit rows with a unique Branch + Level constraint and the existing non-negative amount/percentage validation.
3. Resolve only the transaction Branch's Item row. A missing or disabled row skips price-hike evaluation for that Item in that Branch; never reuse another Branch's limits.
4. Continue using Branch Purchase Approval Levels only for level numbers and approver roles. Do not add a Branch price-hike enable switch.
5. Prefer the Item branch row's Buying Price List, then the transaction Buying Price List. Review compatibility before deprecating the Branch-level price-list default.
6. Preserve the current transaction-currency comparison and boundary calculations unless a separate currency rule is explicitly approved.
7. Migrate existing global Item settings only through an explicit Branch mapping. The active site currently has no enabled price-control Items to migrate.
8. Add two-Branch tests for different warnings, approval limits, reference prices, approvers, missing rows, mixed branches, branch changes, API submission, and cache isolation.

## Independence from Budget Validation

No budget source file or budget configuration was changed.

The following remain unchanged:

- Budget matching and availability calculations
- Actual expense and commitment calculations
- Expense approval routing
- Missing-budget warnings and fail-open behavior
- Budget reservations and consumption
- Cost Center and Branch configuration
- Native ERPNext Budget Stop/Warn/Ignore behavior

A budget request and a total request can coexist on the same transaction. Approving one does not approve the other. Budget availability is never read by Purchase Total Approval.

## Automated verification

Test site: `g1v16.localhost`

Migration command:

```bash
bench --site g1v16.localhost migrate
```

Final focused regression command:

```bash
bench --site g1v16.localhost run-tests --app ury --module ury.ury.approval.test_approval_controls
```

Final executed result: **83 integration tests passed**, covering Purchase Total Approval, the Desk status API, and all existing approval-control regressions. The approval/block/approve/submit lifecycle test uses the original ₹590.50 total with Level 1 = ₹500 and an unlimited final approver. Additional executed coverage includes native PO/PR/PI mapping, independent downstream approvals, post-approval changes, cancellation, partial documents, Time/lifecycle hash edge cases, document-read permission, approver-only Desk actions, self-approval, and multiple independent requests.

The real HTTP Desk-equivalent flow was also executed against `g1v16.localhost` with a temporary Finance Head + Purchase User login. Login returned HTTP 200, the pending-status GET returned HTTP 200 with `can_decide: true`, the approval POST returned HTTP 200 with status `Approved`, and the refreshed GET returned `can_decide: false` while the Purchase Order remained draft. The temporary user and temporary test server were removed/stopped after verification. The active `PUR-ORD-2026-00047` request was not approved during deployment verification.

New executed coverage:

| Scenario | Executed result |
|---|---|
| Below and exactly at Level 1 Payment Limit | No total request; native submission allowed |
| Above Level 1 Payment Limit | Applicable higher-level request; unapproved submission blocked; approved submission allowed |
| Intermediate and final levels | Increasing intermediate limits enforced; final limit saved as zero |
| Level 3 added while Level 2 is zero/blank | Branch validation rejected configuration |
| Company-currency amount | `base_grand_total` used; transaction amount and conversion details recorded |
| PO, PI, and PR | Correct request linkage and server-side submit guard |
| PO → PR, PO → PI, and PR → PI | Native links and branch retained; independent downstream requests; source approval unchanged |
| Partial PR/PI | Each document evaluated independently; below-limit documents need no total request |
| PI/PR changes after approval | Approval invalidated and re-evaluated; direct submission blocked until re-approved |
| PI remarks and native linked-rate rule | Remarks retained approval; native PO-linked rate mismatch remained blocked |
| Time representations | Equivalent strings, `datetime.time`, and `timedelta` values produced identical hashes |
| Automatic versus explicit posting date/time | Automatic changes ignored; explicit changes invalidated approval |
| Cancellation | Only the cancelled document's request invalidated |
| Price hike below total threshold | Price-hike request only |
| Branch total switch off with Item Price Control on | Price-hike request created and submission blocked |
| Branch configuration | Only one purchase approval checkbox is defined |
| Total violation without price hike | Total request only |
| Price hike and total violation together | Both independently enforced |
| Budget and total approval together | Both independently enforced; existing reservation consumed after final submission |
| Amount changed after approval | Old approval invalidated; new pending request; submission blocked |
| Direct client/API-style submit | Pending approval blocked; persisted docstatus remained Draft |
| Unauthorized approver | Decision rejected |
| Requester self-approval while disabled | Decision rejected |
| Repeated save | Same open request reused; no duplicate |
| Rejected request | Could not authorize submission; resubmission remained blocked with a pending request |
| Missing/non-increasing intermediate Payment Limits | Branch validation rejected configuration |
| Payment-only internal field changed | Total routing continued to use only the purchase Payment Limit |
| Role-only child schema | Approver User absent; payment-only fields hidden outside Payment Approval Rules |
| Two-Branch price-hike behavior | Branch reference prices and roles used; Item limits remained shared |

Existing executed regression coverage included price-hike approval and invalidation, missing Item Price behavior, budget routing and reservations, native Budget Stop, payment limits, approval permissions, notifications, and mixed-branch restrictions.

Static checks passed for the feature modules, schema JSON, and whitespace. The full pre-existing `hooks.py` Ruff run still reports the unrelated duplicate fixture entry `POS Profile-custom_wastage_time`; it was not changed.

## Manual testing guide

### 1. Configure the Branch

Open **Branch → URY → URY Approval & Control → Purchase Approval**.

1. Enable **Master Approval Control**.
2. Enable the single **Enable Purchase Approval** checkbox for transaction-total approval.
3. In **Purchase Approval Levels**, retain the existing approver roles and set:
   - Level 1: Payment Limit `500`, Approver Role `URY Manager`
   - Final Level 2: Payment Limit `0`, Approver Role `Finance Head`
4. Confirm Approver User and payment-only fields are not present in the purchase child table.
5. Configure price-hike checking separately on each Item through **Enable Price Control**, its warning limits, and its approval limits. There is no second Branch purchase checkbox.
6. Ensure the Finance Head approver is enabled and is not the requester unless self-approval is deliberately enabled.

### 2. Verify below and exact boundaries

Create Purchase Orders with company-currency grand totals of ₹499.99 and ₹500.00.

Expected:

- No `purchase_total` URY Approval Request
- Submission proceeds unless another independent control requires approval

### 3. Verify the original ₹590.50 scenario

Create a Purchase Order with a company-currency grand total of ₹590.50 and no item price increase.

Expected:

- A `purchase_total` request is created
- Requested Amount is ₹590.50
- Current Level is 2
- Approval Plan contains only Finance Head
- Direct submission while pending is rejected with `Purchase Total approval is required`
- While logged in as Finance Head, the document shows **Approve Purchase Total**; rejection and change-request actions are under **Approval**
- Finance Head approval writes an approval log and marks the request Approved; Desk refreshes and hides the decision buttons
- The requester can then submit the PO

Repeat the equivalent total-based scenario for Purchase Invoice and Purchase Receipt.

### 4. Verify higher-level routing

With only Level 1 = ₹500 and final Level 2 = ₹0, test ₹1,000.00 and ₹1,000.01. Both must route directly to Level 2 Finance Head only; Level 1 is not added.

To test Level 3, first set Level 2 Payment Limit to ₹1,000, then add Level 3 with Payment Limit ₹0 and its approver role. Saving Level 3 while Level 2 is zero or blank must be rejected.

Expected with three levels:

- ₹500.00: no total approval
- ₹500.01 through ₹1,000.00: Level 2 only
- Above ₹1,000.00: Level 3 only
- Removing Level 3 makes Level 2 final again and automatically resets its limit to zero

### 5. Verify independent price-hike behavior

1. Temporarily disable the Branch **Enable Purchase Approval** switch. On an Item, enable **Enable Price Control**, configure both warning fields and the level-wise approval amount/percentage limits, and ensure a reference Item Price exists.
2. Create a price-hike violation with total below ₹500. Confirm a `purchase_price` request exists, no `purchase_total` request exists, and submission is blocked. This proves that price-hike approval does not depend on the Branch purchase-total switch.
3. Re-enable **Enable Purchase Approval**. Create a transaction with no price increase and total above ₹500.
4. Confirm only a `purchase_total` request exists.
5. Create a transaction where both conditions apply.
6. Confirm both requests exist and approving only one does not permit submission.
7. Disable **Enable Price Control** on another Item and confirm that its rates do not create a `purchase_price` request. Total approval still applies if its transaction total exceeds the configured threshold.

### 6. Verify independent budget behavior

With an applicable Budget configured, create a transaction that requires both expense and total approval.

Expected:

- Separate `expense` and `purchase_total` requests
- Existing budget availability and reservation behavior
- Submission remains blocked until both are approved

Without a Budget, confirm the existing missing-budget warning and fail-open behavior remain unchanged. Purchase Total Approval still applies independently.

### 7. Verify security and changes

- Submit through a direct API/client call while pending: must be rejected.
- Approve as an unauthorized user: must be rejected.
- Approve as the requester while self-approval is disabled: must be rejected.
- Save the same draft repeatedly: only one open total request should exist.
- Change the total after approval: prior approval must be invalidated and submission must remain blocked until re-approved.
- Reject or cancel a request: it must not authorize submission.

### 8. Verify downstream documents and edits

1. Approve and submit a PO above ₹500, then create PR through the native mapper. Confirm PO links and Branch are retained, PR has its own pending total request, and PO approval remains Approved.
2. Approve and submit PR, then create PI. Repeat the equivalent direct PO → PI scenario and verify all native PO/PR item links.
3. Create partial PR/PI documents whose individual totals are at or below ₹500. Confirm no total requests are created for those documents; cumulative amounts are not used.
4. Change an approved PI/PR quantity while keeping the total above ₹500. Confirm the old approval is invalidated, a new pending request appears, and direct API submission is blocked.
5. Lower the quantity so the total falls to or below ₹500. Confirm the obsolete total request is invalidated and submission proceeds when no other control applies.
6. Change a standalone price-controlled PI rate. Confirm only `purchase_price` is re-evaluated while its total remains below Level 1. Confirm native ERPNext rejects a PO-linked rate mismatch under the current Buying Settings.
7. Cancel PI, PR, and PO in native dependency order. Confirm only each cancelled document's request is invalidated.

## Files changed for this feature

- `ury/hooks.py`
- `ury/patches.txt`
- `ury/patches/v3_49/add_purchase_total_approval_custom_fields.py`
- `ury/patches/v3_50/consolidate_purchase_approval_switch.py`
- `ury/patches/v3_51/configure_purchase_payment_limits.py`
- `ury/patches/v3_52/separate_purchase_approval_levels.py`
- `ury/ury/approval/config.py`
- `ury/ury/approval/purchase_totals.py`
- `ury/ury/approval/service.py`
- `ury/ury/approval/setup.py`
- `ury/ury/approval/test_approval_controls.py`
- `ury/public/js/approval_documents.js`
- `ury/ury/doctype/ury_approval_level/ury_approval_level.json`
- `ury/ury/doctype/ury_purchase_approval_level/__init__.py`
- `ury/ury/doctype/ury_purchase_approval_level/ury_purchase_approval_level.json`
- `ury/ury/doctype/ury_purchase_approval_level/ury_purchase_approval_level.py`
- `ury/ury/doctype/ury_approval_request/ury_approval_request.json`
- `docs/approval_control_system/PURCHASE_TOTAL_APPROVAL_IMPLEMENTATION.md`

## Known limitations

- Existing submitted documents are not retroactively reopened or approved.
- The feature is Branch-opt-in. The active `URY` Branch is configured; other Branches require their own switch and thresholds.
- Payment-only internal `threshold` values are not copied into purchase limits. Multi-level purchase migration resets only the final purchase approver's limit to zero.
- Payment Limits apply per document; cumulative purchasing, partial-document accumulation, or split-document detection is not included.
- The final approver has no upper ceiling; no additional blocking rule is applied above the last intermediate limit.
- Adding, removing, or reordering levels changes future request routing; existing requests retain their persisted approval plans.
- Item warning and price-hike approval limits remain global across Branches until the separate branch-specific design is implemented.
- Full app-wide tests outside the approval-control module were not run for this focused change; the complete 83-test approval module passed. Desk rendering was verified through script registration, JavaScript syntax checks, the production asset build, and real HTTP API calls; a browser click-through was not performed.
