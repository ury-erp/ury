"""Tests for ury_mto_work_order_service (N4).

Static-review note: no live bench/site/DB is available in this environment
-- these tests mock `frappe.db.exists`, `frappe.get_doc`, `frappe.get_meta`,
`frappe.db.get_value`, `frappe.db.set_value`, `frappe.db.savepoint`, and
`resolve_production_context` at the module boundary, following the same
mocking pattern as `test_ury_mto_fulfilment_service.py`.
"""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_mto_work_order_service import (
    _first_usable_plan_row,
    create_work_orders_for_kot,
)

MODULE = "ury.ury.api.ury_mto_work_order_service"


def _kot_item_row(name, item, quantity=2, work_order=None):
    row = frappe._dict(
        {
            "name": name,
            "item": item,
            "item_name": item,
            "quantity": quantity,
            "custom_ury_work_order": work_order,
        }
    )
    return row


def _make_kot_doc(branch="Branch A", rows=None):
    # frappe._dict is a dict subclass whose __setattr__ writes into the dict
    # itself, so a plain instance-attribute override of `.get` (as this
    # helper used to attempt) is silently shadowed by the real, inherited
    # `dict.get` at attribute-lookup time -- `kot.get("kot_items")` would
    # always miss and return `None`/default. Put `kot_items` directly in the
    # dict instead so the real `dict.get` finds it.
    return frappe._dict({"name": "KOT-1", "branch": branch, "kot_items": rows or []})


def _context(policy="MADE_TO_ORDER", company="Company A", warehouse="WH - C", bom=None):
    return frappe._dict(
        {
            "production_policy": policy,
            "company": company,
            "warehouse": warehouse,
            "bom": bom,
            "get": lambda key, default=None: {
                "production_policy": policy,
                "company": company,
                "warehouse": warehouse,
                "bom": bom,
            }.get(key, default),
        }
    )


def _new_doc_recorder():
    created = []

    def _get_doc(*args, **kwargs):
        arg = args[0] if args else None
        if isinstance(arg, dict):
            doc = frappe._dict(dict(arg))
            doc.name = f"WO-{len(created) + 1}"
            doc.flags = frappe._dict()
            doc.insert = MagicMock()
            doc.submit = MagicMock()
            doc.as_dict = lambda no_default_fields=False, _doc=doc: {
                key: value
                for key, value in _doc.items()
                if key not in ("name", "flags", "insert", "submit", "as_dict")
            }
            created.append(doc)
            return doc
        raise AssertionError("unexpected frappe.get_doc(name) call in this test")

    return _get_doc, created


class TestCreateWorkOrdersForKot(FrappeTestCase):
    def test_made_to_order_item_with_bom_creates_submitted_work_order(self):
        rows = [_kot_item_row("row-1", "ITEM-MTO")]
        kot = _make_kot_doc(rows=rows)
        get_doc_side_effect, created = _new_doc_recorder()

        def _get_doc(doctype_or_dict, name=None):
            if isinstance(doctype_or_dict, dict):
                return get_doc_side_effect(doctype_or_dict)
            assert doctype_or_dict == "URY KOT"
            return kot

        with patch(f"{MODULE}.frappe.db.exists", return_value=True), patch(
            f"{MODULE}.frappe.get_doc", side_effect=_get_doc
        ), patch(f"{MODULE}.frappe.get_meta") as mock_get_meta, patch(
            f"{MODULE}.resolve_production_context", return_value=_context()
        ), patch(
            f"{MODULE}.frappe.db.get_value", return_value="BOM-ITEM-MTO-001"
        ), patch(
            f"{MODULE}.frappe.db.set_value"
        ) as mock_set_value, patch(
            f"{MODULE}.frappe.db.savepoint"
        ):
            mock_get_meta.return_value.has_field.return_value = True
            result = create_work_orders_for_kot("KOT-1")

        self.assertEqual(len(result["created"]), 1)
        self.assertEqual(result["created"][0]["item_code"], "ITEM-MTO")
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["skipped"], [])
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["production_item"], "ITEM-MTO")
        self.assertEqual(created[0]["bom_no"], "BOM-ITEM-MTO-001")
        self.assertEqual(created[0]["qty"], 2)
        # System-generated document: created without requiring the caller's
        # roles to hold Work Order create/submit permission.
        created[0].insert.assert_called_once_with(ignore_permissions=True)
        created[0].submit.assert_called_once_with()
        mock_set_value.assert_called_once_with(
            "URY KOT Items", "row-1", "custom_ury_work_order", created[0].name
        )

    def test_line_on_a_unit_that_does_not_own_production_gets_no_work_order(self):
        """An item on two units' KOTs gets one Work Order, on the production
        owner's line; the other unit's line is skipped."""
        rows = [_kot_item_row("row-1", "ITEM-MTO")]
        kot = _make_kot_doc(rows=rows)
        get_doc_side_effect, created = _new_doc_recorder()

        def _get_doc(doctype_or_dict, name=None):
            if isinstance(doctype_or_dict, dict):
                return get_doc_side_effect(doctype_or_dict)
            return kot

        with patch(f"{MODULE}.frappe.db.exists", return_value=True), patch(
            f"{MODULE}.frappe.get_doc", side_effect=_get_doc
        ), patch(f"{MODULE}.frappe.get_meta") as mock_get_meta, patch(
            f"{MODULE}.resolve_production_context", return_value=_context()
        ), patch(f"{MODULE}.frappe.db.get_value", return_value="BOM-ITEM-MTO-001"), patch(
            f"{MODULE}.frappe.db.set_value"
        ) as mock_set_value, patch(f"{MODULE}.frappe.db.savepoint"), patch(
            f"{MODULE}.is_production_owner", return_value=False
        ):
            mock_get_meta.return_value.has_field.return_value = True
            result = create_work_orders_for_kot("KOT-1")

        self.assertEqual(result["created"], [])
        self.assertEqual(result["skipped"], [{"item_code": "ITEM-MTO", "reason": "NOT_PRODUCTION_OWNER"}])
        self.assertEqual(created, [])
        mock_set_value.assert_not_called()

    def test_work_order_larger_than_plan_row_is_created_without_the_plan_link(self):
        """A Work Order bigger than what is left on the day's Production Plan row
        (for example a Work Order sized to the order when the row has less left)
        is refused by ERPNext with OverProductionError. The link is visibility only, so the
        order must still get its Work Order, just unlinked."""
        from erpnext.manufacturing.doctype.work_order.work_order import OverProductionError

        rows = [_kot_item_row("row-1", "ITEM-MTO", quantity=3)]
        kot = _make_kot_doc(rows=rows)
        get_doc_side_effect, created = _new_doc_recorder()

        def _get_doc(doctype_or_dict, name=None):
            if isinstance(doctype_or_dict, dict):
                doc = get_doc_side_effect(doctype_or_dict)
                if doc.get("production_plan"):
                    doc.submit.side_effect = OverProductionError("exceeds the remaining allowed quantity")
                return doc
            return kot

        with patch(f"{MODULE}.frappe.db.exists", return_value=True), patch(
            f"{MODULE}.frappe.get_doc", side_effect=_get_doc
        ), patch(f"{MODULE}.frappe.get_meta") as mock_get_meta, patch(
            f"{MODULE}.resolve_production_context", return_value=_context()
        ), patch(
            f"{MODULE}.frappe.db.get_value", return_value="BOM-ITEM-MTO-001"
        ), patch(f"{MODULE}.frappe.db.set_value"), patch(f"{MODULE}.frappe.db.savepoint"), patch(
            f"{MODULE}.frappe.db.rollback"
        ) as mock_rollback, patch(f"{MODULE}.is_production_owner", return_value=True), patch(
            f"{MODULE}._resolve_production_plan_link", return_value=("PP-1", "PPI-1")
        ):
            mock_get_meta.return_value.has_field.return_value = True
            result = create_work_orders_for_kot("KOT-1")

        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["created"]), 1)
        self.assertEqual(len(created), 2)
        self.assertEqual(created[0]["production_plan"], "PP-1")
        self.assertIsNone(created[1]["production_plan"])
        self.assertIsNone(created[1]["production_plan_item"])
        self.assertEqual(created[1]["qty"], 3)
        self.assertTrue(created[1].flags.get("from_mto_kot"))
        mock_rollback.assert_called_once()

    def test_work_order_is_linked_to_production_plan_and_flagged_from_mto_kot(self):
        """The order-triggered Work Order must reference the day's Production
        Plan and its item's Production Plan Item row -- even when that row is
        a MADE_TO_ORDER row flagged custom_ury_no_work_order (batch guard) --
        and must carry flags.from_mto_kot so ury_work_order_hooks.validate
        allows the link (CBTEST / MFG-PP-2026-00031 issue)."""
        rows = [_kot_item_row("row-1", "ITEM-MTO")]
        kot = _make_kot_doc(rows=rows)
        get_doc_side_effect, created = _new_doc_recorder()

        def _get_doc(doctype_or_dict, name=None):
            if isinstance(doctype_or_dict, dict):
                return get_doc_side_effect(doctype_or_dict)
            assert doctype_or_dict == "URY KOT"
            return kot

        with patch(f"{MODULE}.frappe.db.exists", return_value=True), patch(
            f"{MODULE}.frappe.get_doc", side_effect=_get_doc
        ), patch(f"{MODULE}.frappe.get_meta") as mock_get_meta, patch(
            f"{MODULE}.resolve_production_context", return_value=_context()
        ), patch(
            f"{MODULE}.frappe.db.get_value", return_value="BOM-ITEM-MTO-001"
        ), patch(
            f"{MODULE}.frappe.db.set_value"
        ), patch(
            f"{MODULE}.frappe.db.savepoint"
        ), patch(
            f"{MODULE}._resolve_production_plan_link", return_value=("PP-1", "PPI-FLAGGED")
        ) as mock_resolve_link:
            mock_get_meta.return_value.has_field.return_value = True
            result = create_work_orders_for_kot("KOT-1")

        self.assertEqual(len(result["created"]), 1)
        self.assertEqual(result["errors"], [])
        # The MTO KOT path must ask the resolver to permit flagged rows...
        mock_resolve_link.assert_called_once_with(
            "ITEM-MTO", "Branch A", "Company A", allow_no_work_order_row=True, qty=2
        )
        # ...must link the Work Order to the plan and its item's row...
        self.assertEqual(created[0]["production_plan"], "PP-1")
        self.assertEqual(created[0]["production_plan_item"], "PPI-FLAGGED")
        # ...and must mark it as order-triggered before insert so the
        # validation hook's no_work_order refusal spares it.
        self.assertTrue(created[0].flags.get("from_mto_kot"))
        created[0].insert.assert_called_once_with(ignore_permissions=True)

    def test_pre_produced_and_direct_retail_items_are_skipped(self):
        rows = [
            _kot_item_row("row-1", "ITEM-PRE"),
            _kot_item_row("row-2", "ITEM-RETAIL"),
        ]
        kot = _make_kot_doc(rows=rows)
        get_doc_side_effect, created = _new_doc_recorder()

        contexts = {
            "ITEM-PRE": _context(policy="PRE_PRODUCED"),
            "ITEM-RETAIL": _context(policy="DIRECT_RETAIL"),
        }

        def _get_doc(doctype_or_dict, name=None):
            if isinstance(doctype_or_dict, dict):
                return get_doc_side_effect(doctype_or_dict)
            return kot

        with patch(f"{MODULE}.frappe.db.exists", return_value=True), patch(
            f"{MODULE}.frappe.get_doc", side_effect=_get_doc
        ), patch(f"{MODULE}.frappe.get_meta") as mock_get_meta, patch(
            f"{MODULE}.resolve_production_context",
            side_effect=lambda item, branch: contexts[item],
        ), patch(
            f"{MODULE}.frappe.db.savepoint"
        ):
            mock_get_meta.return_value.has_field.return_value = True
            result = create_work_orders_for_kot("KOT-1")

        self.assertEqual(result["created"], [])
        self.assertEqual(created, [])
        self.assertEqual(len(result["skipped"]), 2)
        reasons = {s["item_code"]: s["reason"] for s in result["skipped"]}
        self.assertEqual(reasons["ITEM-PRE"], "NOT_MADE_TO_ORDER")
        self.assertEqual(reasons["ITEM-RETAIL"], "NOT_MADE_TO_ORDER")

    def test_recall_for_same_kot_does_not_duplicate_work_orders(self):
        """A row that already has `custom_ury_work_order` set is skipped on
        a re-invocation -- idempotency."""
        rows = [_kot_item_row("row-1", "ITEM-MTO", work_order="WO-EXISTING")]
        kot = _make_kot_doc(rows=rows)
        get_doc_side_effect, created = _new_doc_recorder()

        def _get_doc(doctype_or_dict, name=None):
            if isinstance(doctype_or_dict, dict):
                return get_doc_side_effect(doctype_or_dict)
            return kot

        with patch(f"{MODULE}.frappe.db.exists", return_value=True), patch(
            f"{MODULE}.frappe.get_doc", side_effect=_get_doc
        ), patch(f"{MODULE}.frappe.get_meta") as mock_get_meta, patch(
            f"{MODULE}.resolve_production_context", return_value=_context()
        ), patch(
            f"{MODULE}.frappe.db.savepoint"
        ):
            mock_get_meta.return_value.has_field.return_value = True
            result = create_work_orders_for_kot("KOT-1")

        self.assertEqual(result["created"], [])
        self.assertEqual(created, [])
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual(result["skipped"][0]["reason"], "ALREADY_HAS_WORK_ORDER")
        self.assertEqual(result["skipped"][0]["work_order"], "WO-EXISTING")

    def test_item_with_no_resolvable_bom_is_recorded_under_errors_without_raising(self):
        rows = [_kot_item_row("row-1", "ITEM-NO-BOM")]
        kot = _make_kot_doc(rows=rows)
        get_doc_side_effect, created = _new_doc_recorder()

        def _get_doc(doctype_or_dict, name=None):
            if isinstance(doctype_or_dict, dict):
                return get_doc_side_effect(doctype_or_dict)
            return kot

        with patch(f"{MODULE}.frappe.db.exists", return_value=True), patch(
            f"{MODULE}.frappe.get_doc", side_effect=_get_doc
        ), patch(f"{MODULE}.frappe.get_meta") as mock_get_meta, patch(
            f"{MODULE}.resolve_production_context", return_value=_context()
        ), patch(
            f"{MODULE}.frappe.db.get_value", return_value=None
        ), patch(
            f"{MODULE}.frappe.db.savepoint"
        ), patch(
            f"{MODULE}.frappe.db.rollback"
        ), patch(
            f"{MODULE}.frappe.log_error"
        ) as mock_log_error:
            mock_get_meta.return_value.has_field.return_value = True
            result = create_work_orders_for_kot("KOT-1")

        self.assertEqual(result["created"], [])
        self.assertEqual(created, [])
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["item_code"], "ITEM-NO-BOM")
        mock_log_error.assert_called_once()

    def test_kot_row_is_locked_before_work_orders_are_read_or_created(self):
        """The post-commit job and a posting that finds a Work Order missing can
        both call this for one KOT. The KOT row lock serializes them, so the
        second sees the first's links and a line never gets two Work Orders
        (tracks/sa-defer-mto-work-orders)."""
        rows = [_kot_item_row("row-1", "ITEM-MTO")]
        kot = _make_kot_doc(rows=rows)
        order = []

        def _get_doc(doctype_or_dict, name=None):
            if isinstance(doctype_or_dict, dict):
                doc = frappe._dict(dict(doctype_or_dict))
                doc.name = "WO-1"
                doc.flags = frappe._dict()
                doc.insert = MagicMock()
                doc.submit = MagicMock()
                return doc
            order.append("get_doc(KOT)")
            return kot

        def _get_value(doctype, filters=None, fieldname=None, *args, **kwargs):
            if kwargs.get("for_update"):
                order.append(f"lock({doctype},{filters})")
            return "BOM-ITEM-MTO-001"

        with patch(f"{MODULE}.frappe.db.exists", return_value=True), patch(
            f"{MODULE}.frappe.get_doc", side_effect=_get_doc
        ), patch(f"{MODULE}.frappe.get_meta") as mock_get_meta, patch(
            f"{MODULE}.resolve_production_context", return_value=_context()
        ), patch(f"{MODULE}.frappe.db.get_value", side_effect=_get_value), patch(
            f"{MODULE}.frappe.db.set_value"
        ), patch(f"{MODULE}.frappe.db.savepoint"):
            mock_get_meta.return_value.has_field.return_value = True
            create_work_orders_for_kot("KOT-1")

        self.assertEqual(order[:2], ["lock(URY KOT,KOT-1)", "get_doc(KOT)"])

    def test_nonexistent_kot_returns_error_without_raising(self):
        with patch(f"{MODULE}.frappe.db.exists", return_value=False):
            result = create_work_orders_for_kot("KOT-DOES-NOT-EXIST")

        self.assertEqual(result["created"], [])
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["reason"], "KOT_NOT_FOUND")


class TestFirstUsablePlanRow(FrappeTestCase):
    """Selection rules for the Production Plan Item a Work Order may link to.

    Unflagged rows always win. Flagged rows (``custom_ury_no_work_order`` --
    a MADE_TO_ORDER row's own batch-guard) are returned ONLY when the caller
    passes ``allow_no_work_order_row=True`` -- the order-triggered MTO KOT
    path, whose Work Order carries ``flags.from_mto_kot`` and is therefore
    allowed by ``ury_work_order_hooks.validate`` to reference the guarded
    row. Any other caller (batch executor semantics, ERPNext-native flows)
    keeps the strict no-flagged-rows behavior: a flagged row alone yields
    None (CBTEST on MFG-PP-2026-00025: an un-marked Work Order linked to a
    flagged row is refused by the hook and the per-item try/except would
    swallow it, leaving the served order with no Work Order at all)."""

    def test_flagged_mto_row_alone_returns_none(self):
        rows = [frappe._dict({"pp_item_name": "PPI-FLAGGED", "pp_name": "PP-1", "no_work_order": 1})]
        self.assertIsNone(_first_usable_plan_row(rows))

    def test_flagged_row_does_not_shadow_usable_row(self):
        rows = [
            frappe._dict({"pp_item_name": "PPI-FLAGGED", "pp_name": "PP-1", "no_work_order": 1}),
            frappe._dict({"pp_item_name": "PPI-USABLE", "pp_name": "PP-1", "no_work_order": 0}),
        ]
        self.assertEqual(_first_usable_plan_row(rows)["pp_item_name"], "PPI-USABLE")

    def test_usable_row_is_returned(self):
        rows = [frappe._dict({"pp_item_name": "PPI-USABLE", "pp_name": "PP-1", "no_work_order": 0})]
        self.assertEqual(_first_usable_plan_row(rows)["pp_item_name"], "PPI-USABLE")

    def test_unset_flag_counts_as_usable(self):
        # Rows created outside the URY Sales Plan adapter have no flag at all
        # (NULL) -- they must remain linkable.
        rows = [frappe._dict({"pp_item_name": "PPI-PLAIN", "pp_name": "PP-1"})]
        self.assertEqual(_first_usable_plan_row(rows)["pp_item_name"], "PPI-PLAIN")

    def test_empty_and_all_flagged_return_none(self):
        self.assertIsNone(_first_usable_plan_row([]))
        self.assertIsNone(_first_usable_plan_row(None))
        self.assertIsNone(
            _first_usable_plan_row(
                [frappe._dict({"pp_item_name": "PPI-FLAGGED", "pp_name": "PP-1", "no_work_order": 1})]
            )
        )

    def test_allow_flagged_row_when_only_match(self):
        """MTO KOT path: an MTO item's own row IS flagged, and that flagged
        row is the correct link target for the order-triggered Work Order."""
        rows = [frappe._dict({"pp_item_name": "PPI-FLAGGED", "pp_name": "PP-1", "no_work_order": 1})]
        self.assertEqual(
            _first_usable_plan_row(rows, allow_no_work_order_row=True)["pp_item_name"],
            "PPI-FLAGGED",
        )

    def test_allow_still_prefers_unflagged_row(self):
        rows = [
            frappe._dict({"pp_item_name": "PPI-FLAGGED", "pp_name": "PP-1", "no_work_order": 1}),
            frappe._dict({"pp_item_name": "PPI-USABLE", "pp_name": "PP-1", "no_work_order": 0}),
        ]
        self.assertEqual(
            _first_usable_plan_row(rows, allow_no_work_order_row=True)["pp_item_name"],
            "PPI-USABLE",
        )

    def test_allow_empty_returns_none(self):
        self.assertIsNone(_first_usable_plan_row([], allow_no_work_order_row=True))
        self.assertIsNone(_first_usable_plan_row(None, allow_no_work_order_row=True))
