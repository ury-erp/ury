# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
#
# Customer-safe ordering API (QR web / kiosk / table tablet).
#
# This module is the trust boundary between anonymous customers/devices and
# the existing staff-facing POS domain. Every whitelisted function here is
# `allow_guest=True` and must derive branch/table/profile/permission purely
# from a server-issued, verified token (`session` or a QR `token`) — never
# from client-supplied branch/table/profile values.
#
# Internally it reuses the Phase 1 domain extractions rather than
# reimplementing menu resolution, pricing, or invoice lookup:
#   - resolve_restaurant_menu()        (ury/ury_pos/api.py)
#   - price_items_for_invoice()        (ury/ury/doctype/ury_order/ury_order.py)
#   - _resolve_or_create_pos_invoice() (ury/ury/doctype/ury_order/ury_order.py)
#   - kot_execute()                    (ury/ury/api/ury_kot_generate.py)
#
# Privileged internal reads/writes (loading/saving a POS Invoice, creating a
# service request) run under a brief `frappe.set_user("Administrator")`
# elevation *after* the caller's session/table token has already been
# verified — the token check is the real authorization boundary, not the
# Frappe user session. Elevation is always narrow and wrapped in try/finally.

import base64
import hashlib
import hmac
import json

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, now_datetime

from ury.ury_pos.api import resolve_restaurant_menu
from ury.ury.doctype.ury_order.ury_order import (
    _resolve_or_create_pos_invoice,
    _ensure_invoice_reservation_ref,
    price_items_for_invoice,
)
from ury.ury.api.ury_availability import get_item_availability
from ury.ury.api.ury_kot_generate import kot_execute
from ury.ury.api.ury_order_reservation_service import reconcile_order_reservations
from ury.ury.api.ury_stock_policy import get_branch_stock_policy
from ury.ury.api.table_occupancy import publish_table_occupancy_update
from ury.ury.utils.menu_price import get_selling_rates

SESSION_TOKEN_BYTES_HASH_LEN = 64  # frappe.generate_hash(length=..)
MAX_ITEMS_PER_REQUEST = 50
MAX_COMMENT_LEN = 200
# Longer than the staff screens': a guest may take a while to try again.
SELF_ORDER_REPLAY_TTL = 60 * 60

# Guest calls that create or send something are rate limited. Guests share the
# restaurant's Wi-Fi address, so each counter also includes the QR token,
# session or device. Menu, availability and status reads stay unlimited: one
# menu load makes a call per dish.
WRONG_PIN_LIMIT = 10
WRONG_PIN_WINDOW = 5 * 60


# ---------------------------------------------------------------------------
# Elevation helper
# ---------------------------------------------------------------------------

class _elevated:
    """Context manager: run a narrow block as Administrator, then restore
    the caller's original (Guest) user. Never widen what happens inside."""

    def __enter__(self):
        self._previous_user = frappe.session.user
        frappe.set_user("Administrator")
        return self

    def __exit__(self, exc_type, exc, tb):
        frappe.set_user(self._previous_user)
        return False


def _ensure_admin_branch_mapping(branch):
    """`getBranch()` (ury/ury_pos/api.py) — used deep inside the shared KOT
    pipeline (`create_kot_doc`) that `kot_execute()` calls — resolves branch
    from a `URY User` child-table row on `Branch` matching
    `frappe.session.user`. Under `_elevated()` that user is "Administrator",
    which has no such row by default, so KOT creation for a self-ordered
    item fails with "User is not Associated with any Branch" even though
    the invoice itself saves fine (kot_execute's caller already tolerates
    KOT failure without surfacing it to the customer, which is exactly why
    this was silent instead of loud — caught only by an actual end-to-end
    order placement, not by the mocked unit tests).

    Idempotently register Administrator against `branch` so `getBranch()`
    resolves during elevation, without touching the shared KOT/getBranch
    code itself. Administrator is used (not a new technical user) because
    kot_execute()/create_kot_doc() also perform frappe.has_permission()
    checks that a fresh no-role user would fail.
    """
    if not branch:
        return
    already_mapped = frappe.db.exists("URY User", {"parent": branch, "parenttype": "Branch", "user": "Administrator"})
    if already_mapped:
        return
    branch_doc = frappe.get_doc("Branch", branch)
    branch_doc.append("user", {"user": "Administrator"})
    branch_doc.save(ignore_permissions=True)


# ---------------------------------------------------------------------------
# Stateless QR token (table / pickup) — signed, not stored per-table
# ---------------------------------------------------------------------------

def _get_profile_secret(profile_name):
    secret = frappe.db.get_value("URY Self Ordering Profile", profile_name, "qr_signing_secret")
    if not secret:
        frappe.throw(_("Self ordering is not configured for this restaurant"), frappe.ValidationError)
    return secret


def _sign(payload, secret):
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


@frappe.whitelist()
def generate_qr_token(profile, table=None):
    """Staff-only: mint an opaque QR token for a table (or a pickup token
    when table is None) belonging to `profile`. Called from the desk / a
    future QR-management UI — never called by customers."""

    if not frappe.has_permission("URY Self Ordering Profile", "write", frappe.get_doc("URY Self Ordering Profile", profile)):
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    if table:
        if not frappe.db.exists("URY Table", table):
            frappe.throw(_("Invalid table"), frappe.ValidationError)
        table_branch = frappe.db.get_value("URY Table", table, "branch")
        profile_branch = frappe.db.get_value("URY Self Ordering Profile", profile, "branch")
        if table_branch != profile_branch:
            frappe.throw(_("Table does not belong to this restaurant"), frappe.ValidationError)

    secret = _get_profile_secret(profile)
    payload = f"{profile}|{table or 'PICKUP'}"
    signature = _sign(payload, secret)
    raw = f"{payload}|{signature}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _verify_qr_token(token):
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
        profile, table, signature = raw.rsplit("|", 2)
    except Exception:
        frappe.throw(_("Invalid ordering link"), frappe.PermissionError)
    # The decoder ignores extra characters. Accept only the issued spelling, or
    # one link could be altered endlessly to get a fresh rate limit each time.
    if base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=") != token:
        frappe.throw(_("Invalid ordering link"), frappe.PermissionError)

    secret = _get_profile_secret(profile)
    expected = _sign(f"{profile}|{table}", secret)
    if not hmac.compare_digest(expected, signature):
        frappe.throw(_("Invalid ordering link"), frappe.PermissionError)

    profile_doc = frappe.get_doc("URY Self Ordering Profile", profile)
    if not profile_doc.enabled:
        frappe.throw(_("Ordering is currently unavailable for this restaurant"), frappe.ValidationError)

    if table == "PICKUP":
        if not profile_doc.enable_qr_pickup_ordering:
            frappe.throw(_("Pickup ordering is not enabled"), frappe.ValidationError)
        return profile_doc, None, "QR Pickup"

    if not profile_doc.enable_qr_table_ordering:
        frappe.throw(_("Table ordering is not enabled"), frappe.ValidationError)
    if not frappe.db.exists("URY Table", table):
        frappe.throw(_("Invalid table"), frappe.ValidationError)
    # Same branch-membership check the device (kiosk/tablet) path enforces
    # in assign_device_table() -- a QR token must not be honored for a table
    # that doesn't belong to the token's own ordering profile's branch.
    table_branch = frappe.db.get_value("URY Table", table, "branch")
    if table_branch != profile_doc.branch:
        frappe.throw(_("Invalid table"), frappe.ValidationError)
    return profile_doc, table, "QR Table"


# ---------------------------------------------------------------------------
# Device authentication (kiosk / table tablet)
# ---------------------------------------------------------------------------

def _hash_credential(raw_credential):
    return hashlib.sha256(raw_credential.encode()).hexdigest()


@frappe.whitelist()
def enroll_device(device):
    """Staff-only: (re)issue a device credential for a provisioned
    URY Ordering Device. The raw credential is shown once and must be
    stored securely on the device; only its hash is persisted."""

    doc = frappe.get_doc("URY Ordering Device", device)
    if not frappe.has_permission("URY Ordering Device", "write", doc):
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    raw_credential = frappe.generate_hash(length=40)
    with _elevated():
        frappe.db.set_value("URY Ordering Device", device, "credential_hash", _hash_credential(raw_credential))
    return {"device_id": doc.device_id, "credential": raw_credential}


def _resolve_device(device_id, credential):
    credential_hash = _hash_credential(credential)
    device_name = frappe.db.get_value(
        "URY Ordering Device",
        {"device_id": device_id, "credential_hash": credential_hash, "enabled": 1},
        "name",
    )
    if not device_name:
        frappe.throw(_("Device not recognized"), frappe.PermissionError)

    device = frappe.get_doc("URY Ordering Device", device_name)
    profile = frappe.get_doc("URY Self Ordering Profile", device.ordering_profile)
    if not profile.enabled or not profile.enable_kiosk_ordering:
        frappe.throw(_("Kiosk ordering is currently unavailable"), frappe.ValidationError)

    table = device.fixed_table if device.table_mode == "Fixed" else None
    source = "Table Tablet" if device.device_type == "Table Tablet" else "Kiosk"

    with _elevated():
        frappe.db.set_value("URY Ordering Device", device.name, "last_seen", now_datetime())

    return profile, table, source, device.name, device.layout


# ---------------------------------------------------------------------------
# Ordering session lifecycle
# ---------------------------------------------------------------------------

def _open_session(profile, source, table, device=None):
    raw_session_token = frappe.generate_hash(length=SESSION_TOKEN_BYTES_HASH_LEN)
    token_hash = hashlib.sha256(raw_session_token.encode()).hexdigest()
    timeout_minutes = profile.session_idle_timeout_minutes or 30

    with _elevated():
        session = frappe.get_doc({
            "doctype": "URY Ordering Session",
            "ordering_profile": profile.name,
            "source": source,
            "device": device,
            "table": table,
            "token_hash": token_hash,
            "status": "Active",
            "opened_at": now_datetime(),
            "expires_at": add_to_date(now_datetime(), minutes=timeout_minutes),
            "last_activity": now_datetime(),
        })
        session.insert(ignore_permissions=True)
        # Explicit commit rather than relying on Frappe's implicit
        # end-of-request commit. Found live: a client that immediately
        # uses the returned session token in its very next request (the
        # real customer flow -- bootstrap then menu fetch, back-to-back
        # with no human-scale delay) could get "session expired or
        # invalid" because that next request's own transaction didn't yet
        # see this insert. Manual sequential curl calls (with real-world
        # latency between them) never showed this; an atomic
        # bootstrap-then-fetch promise chain in the browser reproduced it
        # reliably. This session is the customer's ONLY handle on their
        # ordering context — every subsequent call depends on it existing
        # the instant it's returned, so it must be durably committed
        # before the response is, not just eventually consistent.
        frappe.db.commit()

    return raw_session_token, session


def _resolve_session(session_token, touch=True):
    if not session_token:
        frappe.throw(_("Missing ordering session"), frappe.PermissionError)

    token_hash = hashlib.sha256(session_token.encode()).hexdigest()
    session_name = frappe.db.get_value(
        "URY Ordering Session",
        {"token_hash": token_hash, "status": "Active"},
        "name",
    )
    if not session_name:
        frappe.throw(_("Ordering session expired or invalid. Please rescan the QR code."), frappe.PermissionError)

    with _elevated():
        session = frappe.get_doc("URY Ordering Session", session_name)
        if session.expires_at and session.expires_at < now_datetime():
            session.status = "Expired"
            session.save(ignore_permissions=True)
            frappe.throw(_("Ordering session expired. Please rescan the QR code."), frappe.PermissionError)

        if not touch:
            return session

        session.last_activity = now_datetime()
        session.expires_at = add_to_date(
            now_datetime(),
            minutes=frappe.db.get_value(
                "URY Self Ordering Profile", session.ordering_profile, "session_idle_timeout_minutes"
            ) or 30,
        )
        session.save(ignore_permissions=True)

    return session


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------

def _ordering_context_response(raw_session_token, source, profile, table, layout):
    """Shared response shape for every bootstrap-style entry point
    (get_ordering_context, assign_device_table) — never raw branch/table
    names the client didn't already have a right to see."""
    return {
        "session": raw_session_token,
        "source": source,
        "branch": profile.branch,
        # Deprecated alias of "branch" (URY Restaurant removed); kept for one release for old self-order clients.
        "restaurant": profile.branch,
        # Company for the V3-44 availability display check (get_item_availability
        # requires branch+company; see self-order's lib/availability.ts). Derived
        # from profile.branch the same way _resolve_or_create_pos_invoice() already
        # does (see this file's invoice.company fallback), never guessed client-side.
        "company": frappe.db.get_value("Branch", profile.branch, "company"),
        "table": table,
        # "Mobile" for QR sessions (no device involved); otherwise the
        # provisioned URY Ordering Device's configured layout (Tablet /
        # Landscape Kiosk / Portrait Kiosk) — the frontend layout shell
        # selector uses this, never a client-guessed value.
        "layout": layout,
        "capabilities": {
            "product_detail_enabled": bool(profile.enable_product_detail_page),
            "show_item_images": bool(profile.show_item_images),
            "show_item_descriptions": bool(profile.show_item_descriptions),
            "item_notes_enabled": bool(profile.enable_item_notes),
            "request_bill_enabled": bool(profile.enable_request_bill) and bool(table),
            "customer_payment_enabled": bool(profile.enable_customer_payment),
            "payment_link_enabled": bool(profile.enable_payment_link),
            "pay_at_counter_enabled": bool(profile.enable_pay_at_counter),
            "add_to_running_table_enabled": bool(profile.allow_add_to_running_table),
        },
        # Surfaced so the frontend's idle-reset timer (Phase 3) reads the
        # real per-profile value instead of hardcoding one — same field
        # _open_session()/_resolve_session() already use server-side to
        # expire the session itself, so the two can't drift.
        "session_idle_timeout_minutes": profile.session_idle_timeout_minutes or 30,
    }


@frappe.whitelist(allow_guest=True)
def get_ordering_context(token=None, device_id=None, device_credential=None):
    """Entry point for every customer-facing surface. Resolves a QR token
    or a device credential into a fresh ordering session and returns only
    customer-safe channel configuration — never raw branch/table names the
    client didn't already have a right to see."""

    if token:
        return _context_from_link(token)
    if device_id and device_credential:
        return _context_from_device(device_id, device_credential)
    frappe.throw(_("Missing ordering token or device credentials"), frappe.PermissionError)


# Counted apart: a device sends no token, so one shared counter would put every
# kiosk and tablet in the restaurant on the same limit.
@rate_limit(key="token", limit=30, seconds=60)
def _context_from_link(token):
    profile, table, source = _verify_qr_token(token)
    raw_session_token, session = _open_session(profile, source, table)
    return _ordering_context_response(raw_session_token, source, profile, table, "Mobile")


@rate_limit(key="device_id", limit=30, seconds=60)
def _context_from_device(device_id, device_credential):
    profile, table, source, device_name, layout = _resolve_device(device_id, device_credential)
    raw_session_token, session = _open_session(profile, source, table, device_name)
    return _ordering_context_response(raw_session_token, source, profile, table, layout)


def _count_pin_attempt(device_name):
    key = frappe.cache.make_key(f"ury_staff_pin_attempts:{device_name}")
    attempts = frappe.cache.incrby(key, 1)
    # also repairs a counter that lost its expiry, which would never unlock
    if frappe.cache.ttl(key) < 0:
        frappe.cache.expire(key, WRONG_PIN_WINDOW)
    if attempts > WRONG_PIN_LIMIT:
        frappe.throw(
            _("Too many wrong PIN attempts. Please wait a few minutes and try again."),
            frappe.RateLimitExceededError,
        )
    return key


@frappe.whitelist(allow_guest=True)
def assign_device_table(device_id, device_credential, staff_pin, table):
    """Bind a shared/portable tablet (`table_mode = "Selectable"`) to a
    table for the duration of a session. Used by `PortableTabletAssignment`
    when staff hand the tablet to a table — the tablet has no fixed table
    of its own, so a staff member authorizes the binding with a shared PIN
    rather than a full desk login on a customer-facing device.

    MVP note: `staff_pin` is one shared PIN per ordering profile (see
    `URY Self Ordering Profile.staff_pin`), not per-staff-member. A natural
    next iteration would link PINs to individual `Employee` records for
    per-staff attribution/audit — out of scope for this pass.
    """
    profile, existing_table, source, device_name, layout = _resolve_device(device_id, device_credential)

    table_mode = frappe.db.get_value("URY Ordering Device", device_name, "table_mode")
    if table_mode != "Selectable":
        frappe.throw(_("This device is not configured for table selection"), frappe.ValidationError)

    configured_pin = frappe.db.get_value("URY Self Ordering Profile", profile.name, "staff_pin")
    # Only wrong PINs count, so staff moving a tablet are never held up. The
    # attempt is counted first and given back on success, so that guesses sent
    # together cannot all slip under the limit.
    attempts_key = _count_pin_attempt(device_name)
    # Shared-secret equality check, not a password hash — acceptable for
    # this MVP (see class/module docstring conventions elsewhere in this
    # file for the same "don't over-engineer" bar). hmac.compare_digest
    # avoids trivial short-circuit timing leaks at negligible cost.
    if not configured_pin or not hmac.compare_digest(str(configured_pin), str(staff_pin or "")):
        frappe.throw(_("Incorrect staff PIN"), frappe.PermissionError)
    frappe.cache.decrby(attempts_key, 1)

    if not frappe.db.exists("URY Table", table):
        frappe.throw(_("Invalid table"), frappe.ValidationError)
    table_branch = frappe.db.get_value("URY Table", table, "branch")
    if table_branch != profile.branch:
        frappe.throw(_("Invalid table"), frappe.ValidationError)

    raw_session_token, session = _open_session(profile, source, table, device_name)

    return _ordering_context_response(raw_session_token, source, profile, table, layout)


# ---------------------------------------------------------------------------
# Menu / product (customer-safe DTOs)
# ---------------------------------------------------------------------------

def _resolve_session_menu(session, branch):
    """Menu that `_resolve_or_create_pos_invoice()` prices this session's order
    from: the table's room menu, or the Take Away menu for a pickup."""
    if session.table:
        room = frappe.db.get_value("URY Table", session.table, "restaurant_room")
        menu = resolve_restaurant_menu(branch=branch, room=room)
    else:
        menu = resolve_restaurant_menu(branch=branch, order_type="Take Away", cashier=True)

    # URY Menu Item rows don't carry Item.disabled, so drop those here (one
    # query). Returns a new dict; the menu returned above is not mutated.
    item_codes = [row["item"] for row in menu["items"]]
    disabled = set()
    if item_codes:
        disabled = set(frappe.get_all("Item", filters={"name": ["in", item_codes], "disabled": 1}, pluck="name"))
    return {**menu, "items": [row for row in menu["items"] if row["item"] not in disabled]}


@frappe.whitelist(allow_guest=True)
def get_customer_menu(session):
    session = _resolve_session(session)

    with _elevated():
        menu = _resolve_session_menu(
            session, frappe.db.get_value("URY Self Ordering Profile", session.ordering_profile, "branch")
        )

    # resolve_restaurant_menu() already returns a sanitized item list
    # (item/item_name/rate/course/image) — no raw Item doc fields leak here.
    return menu


@frappe.whitelist(allow_guest=True)
def get_customer_availability(session, item_code):
    """Whether a menu item can be ordered now, without internal stock details."""
    # touch=False: the menu checks every item at once and keeps polling, which
    # must neither write the session in parallel nor keep it alive.
    session = _resolve_session(session, touch=False)
    branch = frappe.db.get_value("URY Self Ordering Profile", session.ordering_profile, "branch")
    menus = frappe.get_all("URY Menu", filters={"branch": branch}, pluck="name")
    if not frappe.db.exists("URY Menu Item", {"parent": ["in", menus], "item": item_code}):
        frappe.throw(_("Item not found"), frappe.DoesNotExistError)
    # A disabled Item stays on the menu rows. Return not sellable rather than
    # throwing: the guest app soft-fails a thrown error (item shown as
    # available), and its submit check would show "Item not found".
    if frappe.db.get_value("Item", item_code, "disabled"):
        return {"sellable": False, "available_qty": 0, "reason_code": "FG_OUT_OF_STOCK"}

    company = frappe.db.get_value("Branch", branch, "company")
    with _elevated():
        availability = get_item_availability(item_code, branch, company)
    return {key: availability[key] for key in ("sellable", "available_qty", "reason_code")}


@frappe.whitelist(allow_guest=True)
def get_customer_product(session, item_code):
    session = _resolve_session(session)
    profile = frappe.get_doc("URY Self Ordering Profile", session.ordering_profile)

    with _elevated():
        # Resolve the same price list add_customer_items()/price_items_for_invoice()
        # would end up using for this session, so variant/add-on rates aren't
        # null: _resolve_session_menu() picks the menu the same way
        # get_customer_menu() does, then "Price List" is looked up the same
        # way ury_order.py resolves invoice.selling_price_list (a Price List
        # doc linked to that menu via restaurant_menu). No client input
        # involved — same server-side resolution path, just done ahead of an
        # invoice existing yet.
        branch = frappe.db.get_value("URY Self Ordering Profile", session.ordering_profile, "branch")
        menu = _resolve_session_menu(session, branch)

        # U12: a guest session must only be able to fetch metadata for an
        # Item that's actually on its active menu -- not any arbitrary Item
        # in the system.
        menu_item_codes = {row.get("item") for row in (menu.get("items") or [])}
        if item_code not in menu_item_codes:
            frappe.throw(_("Item not found"), frappe.DoesNotExistError)

        item = frappe.db.get_value(
            "Item", item_code,
            ["item_code", "item_name", "description", "image"],
            as_dict=True,
        )
        if not item:
            frappe.throw(_("Item not found"), frappe.DoesNotExistError)

        price_list = frappe.db.get_value(
            "Price List", {"restaurant_menu": menu["name"], "enabled": 1}, "name"
        )

        # Both `POS Item Variants` and `Item Add On` are child-table doctypes
        # whose only field is a Link to another Item (the variant/add-on is
        # itself a priced Item) — see ury/ury/doctype/{pos_item_variants,
        # item_add_on}/*.json. Resolve each linked item's own price rather
        # than trusting any client-supplied amount.
        variants = _linked_item_options("POS Item Variants", item_code, price_list, menu_item_codes)
        addons = _linked_item_options("Item Add On", item_code, price_list, menu_item_codes)

    return {
        "item_code": item.item_code,
        "item_name": item.item_name,
        "description": item.description if profile.show_item_descriptions else None,
        "image": item.image if profile.show_item_images else None,
        "variants": variants,
        "addons": addons,
    }


def _linked_item_options(child_doctype, parent_item_code, invoice_price_list, menu_item_codes):
    if not frappe.db.exists("DocType", child_doctype):
        return []

    rows = frappe.get_all(
        child_doctype,
        filters={
            "parenttype": "Item",
            "parent": parent_item_code,
            # add_customer_items() refuses an order with an item that is not on the menu.
            "item": ["in", list(menu_item_codes)],
        },
        fields=["item"],
    )
    rates = get_selling_rates([row.item for row in rows], invoice_price_list)

    options = []
    for row in rows:
        linked = frappe.db.get_value("Item", row.item, ["item_code", "item_name", "image"], as_dict=True)
        if not linked:
            continue
        options.append({
            "item_code": linked.item_code,
            "item_name": linked.item_name,
            "image": linked.image,
            "rate": rates.get(linked.item_code),
        })
    return options


# ---------------------------------------------------------------------------
# Current order / append-only mutation
# ---------------------------------------------------------------------------

def _sanitize_invoice_for_customer(invoice):
    return {
        "invoice": invoice.name,
        "table": invoice.restaurant_table,
        "order_type": invoice.order_type,
        # No table-specific bill to hand a pickup customer, so the invoice
        # name itself doubles as their pickup reference — reusing the
        # existing invoice identity rather than minting a new field/value.
        "pickup_code": invoice.name,
        "items": [
            {
                "item_code": row.item_code,
                "item_name": row.item_name,
                "qty": row.qty,
                "comment": row.comment,
                "rate": row.rate,
                "amount": row.amount,
            }
            for row in invoice.items
        ],
        "grand_total": invoice.grand_total,
        "billed": bool(invoice.invoice_printed),
    }


@frappe.whitelist(allow_guest=True)
def get_customer_order(session):
    session = _resolve_session(session)
    if not session.invoice:
        return {"invoice": None, "pickup_code": None, "items": [], "grand_total": 0, "billed": False}

    with _elevated():
        invoice = frappe.get_doc("POS Invoice", session.invoice)

    return _sanitize_invoice_for_customer(invoice)


def _guest_quantity(value, item_code):
    """Guests order whole plates. A smaller value is stored as 0 on the bill,
    which then can be neither paid nor cancelled."""
    try:
        qty = float(value)
    except (TypeError, ValueError):
        qty = 0
    # `is_integer` is also False for "nan" and "inf".
    if not qty.is_integer() or qty < 1:
        frappe.throw(
            _("Quantity for item {0} must be a whole number of 1 or more").format(item_code),
            frappe.ValidationError,
        )
    return qty


def _self_order_replay_key(session_name, request_id):
    return f"ury_self_order_request:{frappe.local.site}:{session_name}:{request_id}"


@frappe.whitelist(allow_guest=True)
@rate_limit(key="session", limit=10, seconds=60)
def add_customer_items(session, items, request_id=None):
    """Add the items once per request.

    A repeat of a `request_id` this session already sent, after a lost response,
    returns the saved order and adds nothing.
    """
    from ury.ury.doctype.ury_order.ury_order import (
        _recorded_invoice,
        _serialized_order_sync,
        _sync_order_lock_name,
    )

    if request_id is not None and (not isinstance(request_id, str) or len(request_id) > 64):
        frappe.throw(_("Invalid request id."), frappe.ValidationError)

    token = session
    # Read only: the session is written once the lock is held, so that two sends
    # of one session cannot collide on it.
    peek = _resolve_session(token, touch=False)

    # A table shares its lock with staff orders. Without one, lock the session.
    order_type = "Dine In" if peek.table else "Take Away"
    with _serialized_order_sync(_sync_order_lock_name(peek.table, peek.name, order_type)):
        session = _resolve_session(token)
        replay_key = _self_order_replay_key(session.name, request_id) if request_id else None
        if replay_key:
            with _elevated():
                earlier = _recorded_invoice(replay_key, open_only=False)
            if earlier:
                return _sanitize_invoice_for_customer(earlier)

        invoice = _add_customer_items(session, items)

        # Save the order before the lock is released so the next send sees it.
        if not frappe.flags.in_test:
            frappe.db.commit()
            # Ticket printing runs on commit; its messages are not for guests.
            frappe.clear_messages()
        if replay_key:
            frappe.cache.set_value(replay_key, invoice.name, expires_in_sec=SELF_ORDER_REPLAY_TTL)

    return _sanitize_invoice_for_customer(invoice)


def _add_customer_items(session, items):
    """Append-only customer order mutation. `items` is a list of
    {"item": <item_code>, "qty": <number>, "comment": <optional str>} —
    same shape sync_order()/price_items_for_invoice() already expect.

    Never trusts client-supplied price/tax/discount/warehouse/cost-center —
    price_items_for_invoice() re-derives price server-side from Item Price,
    exactly as it does for staff orders.
    """
    profile = frappe.get_doc("URY Self Ordering Profile", session.ordering_profile)

    if not profile.enabled:
        frappe.throw(_("Ordering is currently unavailable"), frappe.ValidationError)
    if session.invoice and not profile.allow_add_to_running_table:
        frappe.throw(_("Adding further items to this order is not allowed"), frappe.ValidationError)

    # session.invoice is only set after THIS session has placed an order —
    # it's None on a session's very first call even when the table already
    # has an open invoice from staff (POS/Captain) or an earlier customer
    # session. Without this check, allow_add_to_running_table=False could
    # be silently bypassed by a customer's first request attaching to (and
    # mutating pos_profile/order_source on) an order they didn't start.
    if session.table and not session.invoice and not profile.allow_add_to_running_table:
        from ury.ury.doctype.ury_order.ury_order import _invoices_holding_table

        with _elevated():
            existing_invoice = _invoices_holding_table(session.table, unprinted_only=True)
        if existing_invoice:
            frappe.throw(
                _("This table already has an order in progress. Please ask staff for assistance."),
                frappe.ValidationError,
            )

    if isinstance(items, str):
        items = json.loads(items)
    if not items or not isinstance(items, list):
        frappe.throw(_("No items provided"), frappe.ValidationError)
    if len(items) > MAX_ITEMS_PER_REQUEST:
        frappe.throw(_("Too many items in a single request"), frappe.ValidationError)

    with _elevated():
        menu = _resolve_session_menu(session, profile.branch)
        menu_names = {m.get("item"): m.get("item_name") for m in menu["items"]}

    clean_items = []
    for raw in items:
        item_code = raw.get("item")
        comment = (raw.get("comment") or "")[:MAX_COMMENT_LEN]

        if not item_code or item_code not in menu_names:
            frappe.throw(_("Item {0} is not available on this menu").format(item_code), frappe.ValidationError)
        qty = _guest_quantity(raw.get("qty"), item_code)
        clean_items.append({"item": item_code, "item_name": item_code, "qty": qty, "comment": comment})

    order_type = "Dine In" if session.table else "Take Away"

    with _elevated():
        _ensure_admin_branch_mapping(profile.branch)

        invoice, invoice_name = _resolve_or_create_pos_invoice(
            table=session.table, invoiceNo=session.invoice, order_type=order_type, is_payment=None,
            check_permission=False, override_branch=profile.branch,
        )

        # _resolve_or_create_pos_invoice() never sets restaurant_table on a
        # brand-new invoice — sync_order() does that itself after the call
        # (its own caller-side responsibility, same pattern here). Missing
        # this meant the SECOND add_customer_items() call for the same
        # table couldn't find the first call's invoice by name at all:
        # _resolve_or_create_pos_invoice's table-path query AND-combines an
        # exact `name` match with an OR-group requiring restaurant_table (or
        # custom_merged_tables) to equal the table — with restaurant_table
        # still null, that OR-group is false and the whole query returns
        # nothing, so a second invoice got created instead of the running
        # order being updated. Confirmed live: two separate invoices for
        # the same table/session instead of one.
        if session.table and not invoice.restaurant_table:
            invoice.restaurant_table = session.table

        # Same gap for order_type on the pickup (no-table) path:
        # _resolve_or_create_pos_invoice() only derives order_type from the
        # table's is_take_away flag in the table branch — the non-table
        # branch leaves it untouched, expecting the caller to set it
        # (sync_order() does `if order_type: invoice.order_type =
        # order_type` itself). Confirmed live: a pickup order's invoice had
        # an empty order_type instead of "Take Away" before this.
        if not session.table:
            invoice.order_type = order_type

        if not invoice.customer:
            if not profile.default_customer:
                frappe.throw(_("Self ordering profile has no default customer configured"), frappe.ValidationError)
            invoice.customer = profile.default_customer

        invoice.pos_profile = profile.pos_profile
        if not invoice_name:
            # A new invoice starts with the site's default company, and the
            # stock checks below run before save() corrects it.
            invoice.company = frappe.db.get_value("Branch", profile.branch, "company") or invoice.company
        invoice.custom_order_source = session.source
        invoice.custom_ordering_session = session.name
        if session.device:
            invoice.custom_ordering_device = session.device

        # Aggregated by item_code, same as current_items_for_kot below (built
        # after the append). This symmetry matters: add_customer_items()
        # always appends a NEW row rather than merging into an existing
        # same-item_code row (simpler, safer for concurrent requests), so a
        # table's invoice routinely ends up with multiple separate rows for
        # the same item_code after a few rounds of ordering. kot_execute's
        # compare_two_array() does an exact-match-then-delta comparison
        # assuming ONE row per item_code on each side — if `previous_items`
        # were left as raw per-row entries while `current_items` was
        # aggregated (as an earlier version of this function had it), a
        # repeat item_code's several qty=1 previous rows would never
        # exact-match the aggregated current total, and
        # compare_two_array's delta loop overwrites (not accumulates)
        # across multiple matching previous rows -- producing a bogus
        # cancellation KOT for an item nobody cancelled. Confirmed live via
        # a real second-order-on-a-multi-round-invoice test.
        past_qty_by_item = {}
        past_name_by_item = {}
        for row in invoice.items:
            past_qty_by_item[row.item_code] = past_qty_by_item.get(row.item_code, 0) + row.qty
            past_name_by_item[row.item_code] = row.item_name
        past_item = [
            {"item_code": code, "item_name": past_name_by_item[code], "qty": past_qty_by_item[code], "comments": ""}
            for code in past_qty_by_item
        ]

        # Mirror sync_order()'s reservation gate (ury_order.py ~L1644) so a
        # self-order cannot silently save/KOT an item whose production
        # config is PLAN_EXHAUSTED / FG_OUT_OF_STOCK / NOT_PRODUCED /
        # DEPARTMENT_DISABLED. `clean_items` already carries the same
        # {"item": ..., "qty": ...} shape sync_order() passes as
        # accepted_items, and `past_item` the same {"item_code": ...}
        # shape it passes as previous_items, so this call reuses the exact
        # same reconciliation/pre-flight path staff POS orders go through.
        # reconcile_order_reservations() raises a clean frappe.throw(...,
        # frappe.ValidationError) naming the item and reason on rejection
        # (see _check_line_availability / the rejections block in
        # ury_order_reservation_service.py) -- no raw traceback reaches the
        # customer, consistent with this module's other ValidationError
        # throws.
        _self_order_company = invoice.company or frappe.db.get_value("Branch", invoice.branch, "company")
        if get_branch_stock_policy(branch=invoice.branch, company=_self_order_company).reservation_control_enabled:
            reconcile_order_reservations(
                order_ref=_ensure_invoice_reservation_ref(invoice),
                previous_items=past_item,
                accepted_items=clean_items,
                branch=invoice.branch,
                company=_self_order_company,
                actor=frappe.session.user,
            )
        elif _self_order_company:
            # The guest app checks sellable before sending, but that check can
            # be bypassed or stale, so the server enforces it here as well.
            for item_code in {row["item"] for row in clean_items}:
                if not get_item_availability(item_code, invoice.branch, _self_order_company)["sellable"]:
                    frappe.throw(
                        _("{0} is not available right now").format(menu_names[item_code] or item_code),
                        frappe.ValidationError,
                    )

        priced_items = price_items_for_invoice(
            clean_items, invoice.selling_price_list, profile.pos_profile, invoice.branch, menu.get("name"),
        )
        for item_dict in priced_items:
            invoice.append("items", item_dict)

        if invoice.invoice_created == 0:
            posprofile = frappe.get_doc("POS Profile", profile.pos_profile)
            default_mode = posprofile.payments[0].mode_of_payment if posprofile.payments else None
            if not default_mode:
                frappe.throw(_("POS Profile has no mode of payment configured"), frappe.ValidationError)
            invoice.append("payments", dict(mode_of_payment=default_mode, amount=invoice.grand_total))
            invoice.invoice_created = 1

        try:
            invoice.save(ignore_permissions=True)
        except frappe.ValidationError as e:  # guests see this text, so leave database errors out
            frappe.clear_messages()  # the wrapped error is already queued once
            frappe.throw(_("Error while placing order: {0}").format(e))

        if not session.invoice:
            session.invoice = invoice.name
            session.save(ignore_permissions=True)

        if invoice.invoice_printed == 0 and invoice.restaurant_table:
            frappe.db.set_value(
                "URY Table", invoice.restaurant_table,
                {"occupied": 1, "latest_invoice_time": invoice.creation},
            )
            publish_table_occupancy_update(invoice.restaurant_table)

        try:
            # kot_execute()'s diff (compare_two_array) expects `current_items`
            # to be the COMPLETE desired per-item-code quantity state, one
            # row per item_code — not just the newly-added rows. Passing
            # clean_items alone here made every pre-existing item look
            # "removed" (present in previous_items, absent from current),
            # generating spurious cancellation KOTs for food nobody
            # cancelled. Aggregate invoice.items (which now includes both
            # the untouched old rows and the just-appended new ones) by
            # item_code to build the correct current-state view.
            qty_by_item = {}
            name_by_item = {}
            for row in invoice.items:
                qty_by_item[row.item_code] = qty_by_item.get(row.item_code, 0) + row.qty
                name_by_item[row.item_code] = row.item_name
            current_items_for_kot = [
                {"item_code": code, "item_name": name_by_item[code], "qty": qty_by_item[code], "comments": ""}
                for code in qty_by_item
            ]
            kot_execute(invoice.name, invoice.customer, invoice.restaurant_table, current_items_for_kot, past_item, None)
        except Exception as e:
            # Same class of bug as sa-post-373-review-fixes Blocker 2 in
            # sync_order(): swallowing this exception let a QR self-order be
            # fully accepted (invoice saved, customer sees confirmation)
            # while the kitchen silently never received one or more items.
            # Log for diagnostics, then re-raise so the whole confirm
            # request -- including the invoice.save() above -- rolls back.
            frappe.log_error(f"Self-order KOT creation failed: {e}", "KOT Error")
            frappe.clear_messages()
            # Guests see this text, so the cause stays in the log.
            frappe.throw(_("Your order could not be sent to the kitchen. Please try again or ask staff for help."))

    return invoice


# ---------------------------------------------------------------------------
# Request bill
# ---------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
@rate_limit(key="session", limit=10, seconds=60)
def request_bill(session):
    session = _resolve_session(session)
    profile = frappe.get_doc("URY Self Ordering Profile", session.ordering_profile)

    if not profile.enable_request_bill:
        frappe.throw(_("Requesting the bill is not enabled"), frappe.ValidationError)
    if not session.table or not session.invoice:
        frappe.throw(_("No active order for this table"), frappe.ValidationError)

    with _elevated():
        existing = frappe.db.exists(
            "URY Service Request",
            {"table": session.table, "invoice": session.invoice, "request_type": "Bill", "status": ["!=", "Resolved"]},
        )
        if existing:
            return {"status": "Already Requested", "request": existing}

        req = frappe.get_doc({
            "doctype": "URY Service Request",
            "request_type": "Bill",
            "table": session.table,
            "invoice": session.invoice,
            "session": session.name,
            "status": "Open",
            "requested_at": now_datetime(),
        })
        req.insert(ignore_permissions=True)

    return {"status": "Requested", "request": req.name}


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

@frappe.whitelist(allow_guest=True)
def get_order_status(session):
    session = _resolve_session(session)
    result = {"session_status": session.status, "invoice": session.invoice}

    if session.invoice:
        with _elevated():
            invoice_fields = frappe.db.get_value(
                "POS Invoice", session.invoice, ["docstatus", "invoice_printed"], as_dict=True,
            )
            open_requests = frappe.get_all(
                "URY Service Request",
                filters={"invoice": session.invoice, "status": ["!=", "Resolved"]},
                fields=["name", "request_type", "status"],
            )
        result["billed"] = bool(invoice_fields and invoice_fields.invoice_printed)
        result["submitted"] = bool(invoice_fields and invoice_fields.docstatus == 1)
        result["open_requests"] = open_requests

    return result


# ---------------------------------------------------------------------------
# Payment (Phase 6)
#
# Reuses ERPNext's own Payment Request doctype/flow rather than building a
# parallel payments implementation — "POS Invoice" is already in its
# ALLOWED_DOCTYPES_FOR_PAYMENT_REQUEST list. A gateway-redirect checkout and
# a shareable/QR "payment link" are the SAME Payment Request underneath;
# they only differ in how the frontend presents payment_url (auto-redirect
# vs. copyable/QR link) — no need for two backend code paths.
#
# Settlement-on-payment (webhook -> Payment Entry -> invoice submit) is
# ERPNext core's own responsibility once a real Payment Gateway Account is
# configured (PaymentRequest.set_as_paid() / its gateway callbacks) — this
# module does not reimplement or verify gateway webhooks itself. Without a
# configured gateway (true for this track's dev/test bench — no real
# Razorpay/Stripe credentials available), get_payment_url() has nothing to
# return; create_payment_request() still creates a real, correctly-priced
# Payment Request against the invoice, which is what's actually verifiable
# without live gateway credentials.
# ---------------------------------------------------------------------------

def _get_reusable_payment_request(invoice):
    """Return the bill's open Payment Request if a new one would only repeat it.

    Not reused for a "Phone" gateway, where a new request is what sends the
    guest another prompt, once the default gateway account has changed, or once
    the gateway has recorded a payment, so that ERPNext still refuses a second one.
    """
    from erpnext.accounts.doctype.payment_request.payment_request import (
        get_amount,
        get_gateway_details,
        get_irequest_status,
    )

    open_request = frappe.db.get_value(
        "Payment Request",
        {
            "reference_doctype": "POS Invoice",
            "reference_name": invoice.name,
            "docstatus": 1,
            "status": "Requested",
        },
        ["name", "grand_total", "payment_gateway_account", "payment_account", "payment_channel"],
        as_dict=True,
    )
    if not open_request or open_request.payment_channel == "Phone":
        return None
    gateway_account = get_gateway_details(frappe._dict(company=invoice.company))
    if not gateway_account or gateway_account.name != open_request.payment_gateway_account:
        return None
    if open_request.grand_total != get_amount(invoice, open_request.payment_account):
        return None
    if get_irequest_status([open_request.name]):
        return None

    return frappe.get_doc("Payment Request", open_request.name)


@frappe.whitelist(allow_guest=True)
@rate_limit(key="session", limit=5, seconds=5 * 60)
def create_payment_request(session):
    session = _resolve_session(session)
    profile = frappe.get_doc("URY Self Ordering Profile", session.ordering_profile)

    if not (profile.enable_customer_payment or profile.enable_payment_link):
        frappe.throw(_("Online payment is not enabled"), frappe.ValidationError)
    if not session.invoice:
        frappe.throw(_("No active order for this session"), frappe.ValidationError)

    with _elevated():
        from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

        invoice = frappe.get_doc("POS Invoice", session.invoice)
        if invoice.docstatus == 1:
            frappe.throw(_("This order is already settled"), frappe.ValidationError)

        # make_payment_request() derives its own amount from the reference
        # doc server-side (get_amount()) — the client never supplies one.
        #
        # ERPNext quirk (found via live testing, not documented anywhere
        # obvious): for dt="POS Invoice" specifically, get_amount() does
        # NOT fall back to outstanding_amount the way it does for Sales/
        # Purchase Invoice — it only sums payments rows with
        # type="Phone" matching the configured gateway account, and
        # throws "Payment Entry is already created" if none exist (reads
        # as if the invoice were already paid, even on a fresh unpaid
        # draft — a confusing message for what's really "no online
        # payment method configured"). This requires the branch's POS
        # Profile to have a Mode of Payment with Payment Type "Phone"
        # linked to a real Payment Gateway Account — neither exists on
        # this dev/test bench, so this is the actual, expected failure
        # mode here, not a bug in this function. Surface it as a clear,
        # honest "not configured yet" rather than ERPNext's confusing
        # raw message.
        try:
            pr = _get_reusable_payment_request(invoice) or make_payment_request(
                dt="POS Invoice",
                dn=invoice.name,
                submit_doc=1,
                mute_email=1,
                order_type="Shopping Cart",
                return_doc=1,
            )
        except Exception as e:
            frappe.log_error(f"create_payment_request failed: {e}", "Self-Order Payment")
            # ERPNext's make_payment_request() queues its own raw msgprint
            # (e.g. "Payment Entry is already created") via frappe.throw
            # before we ever get a chance to catch it — that message stays
            # queued in frappe.local.message_log even after we catch the
            # exception here, so it would still reach the client's
            # _server_messages alongside our clean one below. Clear it so
            # only the customer-appropriate message is ever queued.
            frappe.clear_messages()
            frappe.throw(
                _("Online payment isn't set up for this restaurant yet. Please pay at the counter."),
                frappe.ValidationError,
            )

        payment_url = None
        try:
            payment_url = pr.get_payment_url()
        except Exception as e:
            # A Payment Request was created but the configured gateway
            # rejected the URL request — the Payment Request itself is
            # still real and valid; only the redirect/link URL is
            # unavailable. Surface this plainly instead of fabricating a
            # fake link.
            frappe.log_error(f"Payment Request created but no payment URL available: {e}", "Self-Order Payment")

    return {
        "payment_request": pr.name,
        "amount": pr.grand_total,
        "currency": pr.currency,
        "payment_url": payment_url,
        "status": pr.status,
    }


@frappe.whitelist(allow_guest=True)
def get_payment_status(session):
    session = _resolve_session(session)
    if not session.invoice:
        return {"status": None}

    with _elevated():
        pr = frappe.db.get_value(
            "Payment Request",
            {"reference_doctype": "POS Invoice", "reference_name": session.invoice},
            ["name", "status", "grand_total"],
            as_dict=True,
            order_by="creation desc",
        )

    if not pr:
        return {"status": None}
    return {"payment_request": pr.name, "status": pr.status, "amount": pr.grand_total}


# ---------------------------------------------------------------------------
# Communication provider (Phase 6.5) — extensible, not hardcoded to any one
# channel. No messaging integration (WhatsApp/SMS/email) is installed in
# this app today, so the default provider only logs; a future installed
# app/plugin can register a real one instead of this module hardcoding it.
# ---------------------------------------------------------------------------

def _default_communication_provider(recipient, message):
    frappe.log_error(f"[self-ordering communication stub] to={recipient}: {message}", "Self-Order Notify")


_communication_provider = _default_communication_provider


def register_communication_provider(fn):
    """Install a real communication provider: fn(recipient: str, message: str) -> None.
    Call this from a future installed app's hooks.py (e.g. a WhatsApp
    integration) rather than editing this module directly."""
    global _communication_provider
    _communication_provider = fn


@frappe.whitelist(allow_guest=True)
@rate_limit(key="session", limit=5, seconds=5 * 60)
def share_payment_link(session, recipient):
    """Send the current Payment Request's link to `recipient` (whatever
    format the active communication provider expects — a phone number for
    an SMS/WhatsApp provider, an email address for an email provider) via
    the registered provider. The default provider only logs — this is a
    genuine extension point (register_communication_provider), not a
    real send, since no messaging integration is installed in this app.
    `recipient` is customer-supplied input, not derived from the session,
    so validate it's at least non-empty before handing it to the provider.
    """
    session = _resolve_session(session)
    profile = frappe.get_doc("URY Self Ordering Profile", session.ordering_profile)
    if not profile.enable_payment_link:
        frappe.throw(_("Payment links are not enabled"), frappe.ValidationError)
    if not recipient or not isinstance(recipient, str):
        frappe.throw(_("A valid recipient is required"), frappe.ValidationError)

    with _elevated():
        pr = frappe.db.get_value(
            "Payment Request",
            {"reference_doctype": "POS Invoice", "reference_name": session.invoice},
            ["name", "grand_total"],
            as_dict=True,
            order_by="creation desc",
        )
        if not pr:
            frappe.throw(_("No payment request found for this order — create one first"), frappe.ValidationError)

        pr_doc = frappe.get_doc("Payment Request", pr.name)
        try:
            payment_url = pr_doc.get_payment_url()
        except Exception:
            payment_url = None

    message = _(
        "Your order total is {0}. {1}"
    ).format(pr.grand_total, payment_url or _("A staff member will assist with payment shortly."))
    _communication_provider(recipient, message)

    return {"status": "Sent", "payment_request": pr.name}
