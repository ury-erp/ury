"""Idempotent demo-data seed for POS opening/closing checklists.

Ensures a demo ``Quality Goal`` is linked on the demo POS Profile's
``dependent_checklist`` child table for ``URY Cashier`` and creates a
submitted ``Quality Review`` for the current user.

Usage:

    bench execute ury.ury.dev_seed.v3_features.checklist_seed.seed
"""

import frappe
from frappe.utils import today


CHECKLIST_GOAL = "Cashier Opening Checklist"
CHECKLIST_OBJECTIVES = (
    "Count cash in drawer",
    "Verify printer paper",
    "Check table reservations",
)


def _get_branch_and_pos_profile():
    branch_name = frappe.db.get_value("Branch", {}, "name")
    pos_profile = None
    if branch_name:
        pos_profile = frappe.db.get_value(
            "POS Profile", {"branch": branch_name, "disabled": 0}, "name"
        )
    if not pos_profile:
        pos_profile = frappe.db.get_value("POS Profile", {}, "name")
    return branch_name, pos_profile


def _ensure_quality_goal():
    if not frappe.db.exists("Quality Goal", CHECKLIST_GOAL):
        goal = frappe.get_doc(
            {
                "doctype": "Quality Goal",
                "goal": CHECKLIST_GOAL,
                "frequency": "Daily",
                "objectives": [{"objective": text} for text in CHECKLIST_OBJECTIVES],
            }
        )
        goal.insert(ignore_permissions=True)
        print(f"  + Created Quality Goal: {goal.name}")
    return CHECKLIST_GOAL


def _ensure_dependent_row(pos_profile_name, goal):
    pos_doc = frappe.get_doc("POS Profile", pos_profile_name)
    existing = {
        (row.quality_checklist, row.role)
        for row in pos_doc.get("dependent_checklist", [])
    }
    if (goal, "URY Cashier") in existing:
        return False

    pos_doc.append(
        "dependent_checklist",
        {
            "doctype": "Dependent Checklist",
            "quality_checklist": goal,
            "select_2": "POS Opening Entry",
            "role": "URY Cashier",
        },
    )
    pos_doc.save(ignore_permissions=True)
    print(f"  + Added Dependent Checklist row to POS Profile {pos_profile_name}")
    return True


def _seed_goal_review(goal, branch_name):
    if frappe.db.exists(
        "Quality Review",
        {"goal": goal, "branch": branch_name, "date": today(), "owner": frappe.session.user},
    ):
        return None

    review = frappe.new_doc("Quality Review")
    review.goal = goal
    review.branch = branch_name
    review.date = today()
    review.employee = frappe.session.user
    for objective in frappe.get_doc("Quality Goal", goal).objectives:
        review.append(
            "reviews",
            {
                "objective": objective.objective,
                "target": objective.target,
                "uom": objective.uom,
                "status": "Passed",
            },
        )
    review.insert(ignore_permissions=True)
    print(f"  + Created Quality Review: {review.name}")
    return review.name


def seed():
    """Seed Dependent Checklist configuration and a submitted Quality Review."""
    branch_name, pos_profile = _get_branch_and_pos_profile()

    if not pos_profile:
        print("  No POS Profile found — skipping checklist seed.")
        return {"skipped": True}

    goal = _ensure_quality_goal()
    added_row = _ensure_dependent_row(pos_profile, goal)
    review = _seed_goal_review(goal, branch_name) if branch_name else None

    return {"goal": goal, "added_dependent_row": added_row, "review": review}
