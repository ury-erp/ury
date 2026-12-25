# URY Approval Requirement Gap Audit — Current Behaviour Baseline

This baseline was documented before any code change in this task. It uses the live implementation and the completed browser/integration evidence from `URY_BRANCH_APPROVAL_CONTROL_COMPLETE_AUDIT.md`.

## Implementation map

| Responsibility | Exact implementation |
|---|---|
| Branch discovery and mixed-Branch rejection | `ury/ury/approval/documents.py::document_branches`, `approval_branch`, `validate_mixed_branch` |
| Feature switches and Branch child tables | `ury/ury/approval/config.py::CONTROL_FIELDS`, `ENABLE_FIELDS`, `control_enabled`, `validate_branch`; `ury/ury/approval/setup.py::get_approval_custom_fields` |
| Approval-level lookup | `config.py::get_approval_levels`, `_level_dict` |
| Payment classification and threshold selection | `config.py::get_payment_type`, `get_payment_levels`; per-invoice exposure in `_invoice_exposures`, `_submitted_invoice_payments` |
| Purchase price reference, warning and authority selection | `ury/ury/approval/purchases.py::_capture_price_snapshot`, `_evaluate_row`, `_crosses_limit`, `_crosses` |
| Purchase Total amount and final-level routing | `ury/ury/approval/purchase_totals.py::validate`, `_target_level`; amount field is company-currency `base_grand_total` |
| Budget selection and availability | `ury/ury/approval/budget.py::_find_budget`, `available_budget`, `_actual_expense`, `_purchase_order_commitments`, `_material_request_commitments`, `_other_reservations` |
| Expense routing | `budget.py::validate`: within budget uses `levels[:1]`; over budget uses `levels[-1:]` |
| Period selection and lock-day calculation | `ury/ury/approval/periods.py::_locked_period`; P&L finalization and controlled reopen use `finalize_period`/`reopen_period` |
| Request creation, reuse and invalidation | `ury/ury/approval/service.py::request_approval`, `_update_open_request`, `invalidate_requests` |
| Approval authorization and self-approval | `service.py::_validate_approver`, `_is_within_budget_manager_self_approval` |
| Submission enforcement | Transaction `before_submit` hooks in `purchases.py`, `purchase_totals.py`, `payments.py`, `budget.py`, and `periods.py`; common check is `service.py::assert_approved` |
| Approval history and notifications | `service.py::_append_log`, `_notify_status_change`; DocTypes `URY Approval Log` and `Notification Log` |
| Desk approval status/actions | `service.py::get_document_approvals`, `decide_approval`; `ury/public/js/approval_documents.js`, `approval_review.js`; `ury_approval_request.js` |
| Transaction hook registration | `ury/hooks.py::doc_events`, `doctype_js`, `app_include_js` |

## Current behaviour supported by existing evidence

- Purchase Price Hike supports configurable warning amount/percentage and level-wise approval amount/percentage. `_evaluate_row` iterates the complete ordered Branch level list and is not structurally limited to two levels. Three-level routing with different roles still needs explicit browser proof.
- The reference is Last Purchase Rate first, then the applicable buying Item Price. No Item Group fallback exists; Item configuration is used directly.
- Purchase Total covers PO, PR and PI using `base_grand_total`. Exactly at Level 1 limit needs no total approval; higher values select the applicable higher/final level only.
- General Bank limits are inclusive. Above the first limit, the next/final authority is selected. Mode-specific rows replace general candidates. Zero on a non-final Bank rule uses the Branch default; a single/final rule remains final authority.
- Electricity, Internet, Supplier Advance, Cash defaults, advance defaults, native over-allocation blocking, invoice-plus-unallocated-advance treatment, cumulative split payments, separate invoices, cancellation and concurrency have passing browser evidence from the completed audit.
- Expense approval uses first level within budget and final configured level over budget. Level 1 is skipped for over-budget requests. Actuals, commitments and reservations are included and concurrent reservations serialize availability.
- Missing reference warns and fails open. Missing Budget warns and creates no expense request; payment approval remains independent. Whether this satisfies the client's “does not silently bypass approval” wording is a policy question, not something to change without clarification.
- Backdated approval respects finalization and the following-month lock day. Exact day-4/day-5 behavior has controlled integration evidence. Real-time 4/5/6 December browser coverage is not available on 3 December without changing the clock.
- Approval authorization, rejection, invalidation, logs and recipient-scoped notifications have existing browser and integration evidence.

## Compliance concerns requiring this focused audit

1. Prove three configurable price-hike levels with different roles and mixed amount/percentage escalation.
2. Prove two-Branch runtime isolation with different rules rather than relying only on source inspection.
3. `periods.py::_require_finance_head` hard-codes `Finance Head` for finalize/reopen. Entry approval itself uses the Branch-configured backdated approver.
4. `service.py::_is_within_budget_manager_self_approval` hard-codes `URY Manager` for the explicit within-budget exception. This is a policy exception, but it conflicts with a literal “no approver role is hard-coded” acceptance statement.
5. Default role/limit values in setup must be distinguished from runtime hard-coding. A configurable default is not automatically a defect; an unconditional runtime role is.
6. Missing Budget and missing reference fail-open policies must be classified explicitly rather than described as silent success.
7. Exact 4/5/6 December browser evidence cannot be fabricated. Controlled integration evidence and any browser limitation must be reported separately.

## Evidence baseline

- Prior historical report: 51 PASS, 4 FAIL, 1 PARTIAL, 7 NOT TESTED; 85/85 integration tests. Those four failures were subsequently corrected.
- Latest completed audit before this task: 78 PASS, 1 FAIL, 0 PARTIAL, 1 NOT TESTED, 2 BLOCKED across 82 normalized scenarios; 107/107 integration tests passed.
- Existing source and machine-readable evidence remain under `ongoing/ury-approval-complete-audit-20261203/` and `ongoing/item-group-purchase-price-approval/`.
- No compliance conclusion will be drawn solely from a field being enabled or an old PASS row.

---

## Final focused audit outcome

### Three-level and two-Branch browser evidence

Two isolated Branches were created instead of modifying URY:

| Setting | URY Audit Alpha | URY Audit Beta |
|---|---|---|
| Purchase levels | L1 URY Manager; L2 Finance Head; L3 URY Owner | L1 URY Manager; L2 Finance Head |
| Bank limits | ₹1,000 / ₹2,000 / final | ₹5,000 / final |
| Cash default | URY Manager | Finance Head |
| Advance default | Finance Head | URY Manager |
| Expense levels | Three, final URY Owner | Two, final Finance Head |
| Backdated lock day | 5 | 6 |
| Buying reference | Alpha Buying, 1000 for clean Item | Beta Buying, 2000 for the same clean Item |

Clean PO evidence with no previous Last Purchase Rate history:

| Scenario | PO / request | Result |
|---|---|---|
| Amount-only L1 crossing | `PUR-ORD-2026-00180` / `URY-APR-02736` | Level 2 Finance Head; blocked, approved, submitted |
| Percentage-only L1 crossing | `PUR-ORD-2026-00181` / `URY-APR-02738` | Level 2 Finance Head; blocked, approved, submitted |
| Amount L1 + percentage L2 | `PUR-ORD-2026-00182` / `URY-APR-02740` | Level 3 URY Owner; blocked, approved, submitted |
| Percentage L1 + amount L2 | `PUR-ORD-2026-00183` / `URY-APR-02742` | Level 3 URY Owner; blocked, approved, submitted |
| All three levels crossed | `PUR-ORD-2026-00184` / `URY-APR-02744` | Final Level 3 URY Owner |
| Warning below L1 | `PUR-ORD-2026-00185` | Warning without approval; native submit |
| Alpha Branch isolation | `PUR-ORD-2026-00186` / `URY-APR-02746` | Reference 1000, Level 3 URY Owner |
| Beta Branch isolation | `PUR-ORD-2026-00187` / `URY-APR-02748` | Reference 2000, Level 2 Finance Head |

Payment evidence:

- Alpha: `ACC-PAY-2026-00150` ₹1,000 Manager; `00151` ₹1,001 Finance; `00152` ₹2,000 Finance; `00153` ₹2,001 URY Owner.
- Beta: `ACC-PAY-2026-00154` ₹4,000 Manager; `00155` ₹5,000 Manager; `00156` ₹5,001 Finance Head.
- Cash: `ACC-PAY-2026-00157` Alpha Manager and `00158` Beta Finance Head.
- Supplier Advance: `ACC-PAY-2026-00159` Alpha Finance Head and `00160` Beta URY Manager.

Expense evidence:

- Within budget: `HR-EAD-2026-00063` Alpha and `00064` Beta both use Level 1 URY Manager with independent configured payment defaults.
- Over budget: `HR-EAD-2026-00065` Alpha uses final Level 3 URY Owner; `00066` Beta uses final Level 2 Finance Head.

No document in one Branch used the other Branch's reference, threshold, level or approver. No real URY configuration was overwritten. Generated users were disabled and five browser sessions deleted after testing.

### Automated regression additions

Added to `ury/ury/approval/test_approval_controls.py`:

- `test_purchase_price_supports_three_levels_and_mixed_escalation`: six subcases for amount-only, percentage-only, both mixed directions, all levels and below-first-level.
- `test_backdated_lock_day_uses_each_branch_configuration`: day 5 versus day 6 on two isolated test Branches.
- Expanded `test_finalized_period_respects_exact_lock_day_boundary`: day 4, day 5, day 6, 30 November and 1 December.

Focused tests passed individually. Final full command:

```bash
bench --site g1v16.localhost run-tests --app ury --module ury.ury.approval.test_approval_controls
```

Result: **109 tests ran, OK**. No production implementation change was needed in this gap audit; only automated regression coverage and required reports changed.

### Historical four payment failures

The old report's four failures are not open defects now:

1. Electricity/Internet classification is explicit through `custom_ury_payment_category` and Branch-specific rows.
2. Supplier Advance uses the configurable advance fallback, not general Bank.
3. Invalid over-allocation remains blocked by ERPNext; valid excess is allocated up to outstanding with the remainder as unallocated Supplier Advance and Finance approval.
4. Split payments use per-invoice submitted cumulative allocations, including separate invoices, cancellation and concurrency protection.

These conclusions are supported by the current browser records listed in the compliance matrix, not by the historical 85/85 result alone.

### Final gaps and decisions

| Gap | Classification | Reason / required decision |
|---|---|---|
| Hard-coded Finance Head for finalize/reopen | FAIL against literal no-hard-coded-roles acceptance | `periods.py::_require_finance_head`; introduce a configurable administration policy only if the client requires it |
| Hard-coded URY Manager within-budget self-approval exception | FAIL against literal no-hard-coded-roles acceptance; PARTIAL for self-approval policy | `service.py::_is_within_budget_manager_self_approval`; retain or remove only by explicit business decision |
| Missing Budget | PARTIAL | Visible warning and no expense request; payment approval remains. Decide whether expense should fail closed |
| 4/5/6 December real-time browser runs | PARTIAL | Controlled integration tests pass; actual-date browser runs cannot be performed safely on 3 December without changing the clock |
| Over-budget sequential versus final-only | PASS as documented current design | Current behavior is final-only. Sequential RM→Finance would require a separate confirmed requirement |
| Invalid invoice over-allocation | PASS as native accounting boundary | No Finance exception is claimed for an invalid allocation; use the valid unallocated-advance workflow |

The system therefore has strong verified coverage but is not declared unconditionally compliant while the FAIL/PARTIAL acceptance items remain.

### Superseded test-attempt notes

Several harness/setup attempts were retained in the evidence directory and are not counted as product failures: dictionary/object handling, HTTP error serialization, native versus custom Journal Entry Branch, recipient-scoped notification queries, and incorrect test rates below their reference. Fresh no-history Items were used for the final clean purchase evidence. No invalid fixture was edited after submission and no approval record was changed through SQL.
