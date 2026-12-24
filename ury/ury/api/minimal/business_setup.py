import frappe
from frappe import _

from ury.ury.controllers.setup_redirect import is_ury_setup_complete, repair_interrupted_setup
from ury.ury.utils.branch_access import get_permitted_branches

@frappe.whitelist()
def get_business_setup():
    if frappe.session.user == "Guest":
        frappe.throw("Not permitted")

    company = frappe.get_all("Company", limit=1)
    if not company:
        frappe.throw(_("No Company found."))
    company_name = company[0].name

    # Fetch all branches instead of just the default one
    branches = frappe.get_all("Branch", fields=["*"])

    return {
        "status": "success",
        "data": {
            "branches": branches,
            "company": company_name
        }
    }

@frappe.whitelist()
def get_branches(company=None):
    if frappe.session.user == "Guest":
        frappe.throw("Not permitted")

    comp = company or frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
    tax_id = frappe.db.get_value("Company", comp, "tax_id") if comp else None

    filters = {"company": company} if company else {}
    permitted = get_permitted_branches()
    if permitted is not None:
        filters["name"] = ["in", permitted or [""]]
    branches = frappe.get_all(
        "Branch",
        filters=filters,
        fields=["name", "branch", "company", "custom_invoice_series_prefix", "custom_aggregator_series_prefix"],
    )

    return [
        {
            "id": b.name,
            "name": b.branch,
            "tax_id": tax_id,
            "company": b.company,
            "invoice_series_prefix": b.custom_invoice_series_prefix,
            "aggregator_series_prefix": b.custom_aggregator_series_prefix,
        }
        for b in branches
    ]

# Roles a non-System-Manager caller is allowed to hand out via
# create_setup_user(). Anything not in this set (System Manager,
# Administrator, etc.) requires the caller to already be a System Manager.
_SELF_SERVICE_SETUP_ROLES = {"URY Cashier", "URY Captain", "URY Manager"}


def _is_bootstrap_setup():
    """True only while this site has no real System Manager user yet and
    setup has not been completed -- the one-time window a fresh install is
    meant to be configured through before any authentication exists."""
    from frappe.utils import cint

    if cint(frappe.db.get_single_value("System Settings", "setup_complete")):
        return False

    existing_managers = frappe.get_all(
        "Has Role",
        filters={"role": "System Manager", "parenttype": "User"},
        fields=["parent"],
    )
    real_managers = {r.parent for r in existing_managers if r.parent not in ("Administrator", "Guest")}
    return not real_managers


@frappe.whitelist()
def create_setup_user(email, name, password=None, role="URY Cashier"):
    caller = frappe.session.user
    is_system_manager = caller == "Administrator" or "System Manager" in frappe.get_roles(caller)

    if not is_system_manager and not _is_bootstrap_setup():
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    if not is_system_manager and role not in _SELF_SERVICE_SETUP_ROLES:
        # A caller who isn't already a System Manager (including the
        # one-time bootstrap window, where nobody is authenticated yet)
        # cannot mint a user with an elevated/arbitrary role.
        frappe.throw(_("Not permitted to assign role {0}").format(role), frappe.PermissionError)

    if frappe.db.exists("User", email):
        return {"status": "exists", "email": email}

    user = frappe.get_doc({
        "doctype": "User",
        "email": email,
        "first_name": name,
        "enabled": 1,
        "send_welcome_email": 0,
        "user_type": "System User",
        "roles": [{"role": role}]
    })
    # Permission check above already gates who may reach this point and
    # which role they may assign; ignore_permissions is only needed because
    # a Guest-tier bootstrap caller has no User-doctype create permission at
    # all yet, which is expected during the one-time setup window.
    user.insert(ignore_permissions=True)
    if password:
        from frappe.utils.password import update_password
        update_password(user=email, pwd=password)
    return {"status": "created", "email": email}

@frappe.whitelist()
def submit_configure_data(data):
    if frappe.session.user == "Guest":
        frappe.throw("Not permitted")

    # Step 1 (Frappe's setup_complete) already sets System Settings.setup_complete,
    # so that flag cannot guard Step 2. Use the URY-level check instead.
    if is_ury_setup_complete():
        frappe.throw("Setup already completed")

    if isinstance(data, str):
        data = frappe.parse_json(data)

    results = {}
    user = frappe.session.user

    try:
        outcome = _run_configure_data(data, results, user)
        # Step 1 may have died before Frappe's "Wrapping up" stage, leaving the
        # Desk home page on the wizard. The site is configured now, so settle
        # that here rather than leaving Desk to loop on it.
        repair_interrupted_setup()
        return outcome
    except frappe.PermissionError:
        frappe.db.rollback()
        raise
    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(
            title="Business Setup Configure Error",
            message=frappe.get_traceback(),
        )
        raise


def _prepare_and_insert_item(item_data):
    """Safely insert an Item, handling india_compliance/GST HSN code requirements if present."""
    meta = frappe.get_meta("Item")
    hsn_code = item_data.get("gst_hsn_code") or "999512"

    if meta.has_field("gst_hsn_code") or frappe.db.has_column("Item", "gst_hsn_code"):
        item_data["gst_hsn_code"] = hsn_code
        if frappe.db.exists("DocType", "GST HSN Code") and not frappe.db.exists("GST HSN Code", hsn_code):
            try:
                frappe.get_doc({
                    "doctype": "GST HSN Code",
                    "hsn_code": hsn_code,
                    "description": "Services"
                }).insert(ignore_permissions=True)
            except Exception:
                pass

    doc = frappe.get_doc(item_data)
    try:
        doc.insert(ignore_permissions=True)
    except frappe.ValidationError as e:
        err_msg = str(e)
        if "HSN" in err_msg or "SAC" in err_msg:
            if meta.has_field("gst_hsn_code"):
                doc.gst_hsn_code = hsn_code
                if frappe.db.exists("DocType", "GST HSN Code") and not frappe.db.exists("GST HSN Code", hsn_code):
                    try:
                        frappe.get_doc({
                            "doctype": "GST HSN Code",
                            "hsn_code": hsn_code,
                            "description": "Services"
                        }).insert(ignore_permissions=True)
                    except Exception:
                        pass
            doc.flags.ignore_mandatory = True
            doc.insert(ignore_permissions=True)
        else:
            raise
    return doc


def _get_or_create_production_department(branch_name, company, warehouse):
    """Return the URY Production Department for a branch, creating "Kitchen - <branch>" if none exists."""
    department = frappe.db.get_value(
        "URY Production Department",
        {"branch": branch_name, "company": company, "enabled": 1},
        "name",
        order_by="creation asc",
    )
    if department:
        return department

    department_name = f"Kitchen - {branch_name}"
    if frappe.db.exists("URY Production Department", department_name):
        return department_name

    cost_center = frappe.db.get_value("Company", company, "cost_center") or frappe.db.get_value(
        "Cost Center", {"company": company, "is_group": 0}, "name"
    )
    if not cost_center:
        frappe.throw(_("No Cost Center found for Company {0}").format(company))

    return frappe.get_doc({
        "doctype": "URY Production Department",
        "department_name": department_name,
        "enabled": 1,
        "company": company,
        "branch": branch_name,
        "department_warehouse": warehouse,
        "cost_center": cost_center,
    }).insert(ignore_permissions=True).name


def _get_mode_of_payment_type(mode_of_payment):
    """Cash for the cash mode, Bank for card/UPI/other electronic modes."""
    return "Cash" if (mode_of_payment or "").strip().lower() == "cash" else "Bank"


def _get_default_payment_account(company, mode_type):
    """Default ledger for a Mode of Payment Account row.

    Prefers the Company default matching the mode type (cash for Cash, bank otherwise), then the
    other default, then the first enabled ledger of the matching account type.
    """
    defaults = frappe.db.get_value(
        "Company", company, ["default_cash_account", "default_bank_account"], as_dict=True
    ) or frappe._dict()
    account_types = ("Cash", "Bank") if mode_type == "Cash" else ("Bank", "Cash")
    field_for = {"Cash": "default_cash_account", "Bank": "default_bank_account"}

    for account_type in account_types:
        if defaults.get(field_for[account_type]):
            return defaults.get(field_for[account_type])

    for account_type in account_types:
        account = frappe.db.get_value(
            "Account",
            {"company": company, "account_type": account_type, "is_group": 0, "disabled": 0},
            "name",
        )
        if account:
            return account
    return None


def _ensure_mode_of_payment(mode_of_payment, company):
    """Create the Mode of Payment if missing and make sure it has an account for `company`.

    POS Profile validation requires a Mode of Payment Account row for the profile's company on
    every payment method, so a mode without one blocks POS Profile creation.
    """
    if frappe.db.exists("Mode of Payment", mode_of_payment):
        mop_doc = frappe.get_doc("Mode of Payment", mode_of_payment)
    else:
        mop_doc = frappe.get_doc({
            "doctype": "Mode of Payment",
            "mode_of_payment": mode_of_payment,
            "type": _get_mode_of_payment_type(mode_of_payment),
        })

    account_added = False
    if not any(row.company == company and row.default_account for row in mop_doc.accounts):
        account = _get_default_payment_account(company, mop_doc.type)
        if account:
            # Replace a blank row for this company instead of adding a duplicate company row.
            mop_doc.accounts = [row for row in mop_doc.accounts if row.company != company]
            mop_doc.append("accounts", {"company": company, "default_account": account})
            account_added = True

    if mop_doc.is_new():
        mop_doc.insert(ignore_permissions=True)
    elif account_added:
        mop_doc.save(ignore_permissions=True)
    return mop_doc.name


def _run_configure_data(data, results, user):
    # Step 0: Preparing setup
    frappe.publish_realtime("ury_configure_progress", {"step": 0, "status": "loading"}, user=user)

    # Derive default company from site defaults or latest created company
    default_company = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
    if not default_company:
        default_company = "Main Company"
        if not frappe.db.exists("Company", default_company):
            comp_doc = frappe.get_doc({
                "doctype": "Company",
                "company_name": default_company,
                "default_currency": frappe.defaults.get_global_default("currency") or "INR"
            })
            comp_doc.insert(ignore_permissions=True)
            
    # Step 0 complete, Step 1 loading: Creating restaurant configuration
    frappe.publish_realtime("ury_configure_progress", {"step": 0, "status": "completed"}, user=user)
    frappe.publish_realtime("ury_configure_progress", {"step": 1, "status": "loading"}, user=user)
    
    # 1. Branch
    branch_name = default_company
    if data.get("branch"):
        b = data["branch"]
        branch_name = b.get("branchName") or default_company
        tax_id = b.get("taxId")
        if tax_id and not frappe.db.get_value("Company", default_company, "tax_id"):
            frappe.db.set_value("Company", default_company, "tax_id", tax_id)

        if not frappe.db.exists("Branch", branch_name):
            branch_doc = frappe.get_doc({
                "doctype": "Branch",
                "branch": branch_name,
                "company": default_company,
                "custom_invoice_series_prefix": b.get("invoicePrefix", "INV-"),
                "custom_aggregator_series_prefix": b.get("aggregatorPrefix", "AGG-"),
                "user": [{"user": frappe.session.user}]
            })
            branch_doc.insert(ignore_permissions=True)
            results["branch"] = branch_doc.name
        else:
            if not frappe.db.get_value("Branch", branch_name, "company"):
                frappe.db.set_value("Branch", branch_name, "company", default_company)
            results["branch"] = branch_name

    # 2. URY Rooms
    results["rooms"] = []
    first_room_name = None
    for r in data.get("rooms", []):
        r_name = r.get("name")
        if not r_name:
            continue
        if not first_room_name:
            first_room_name = r_name
            
        if not frappe.db.exists("URY Room", r_name):
            room_doc = frappe.get_doc({
                "doctype": "URY Room",
                "name": r_name,
                "branch": branch_name,
                "room_type": r.get("type", "AC")
            })
            room_doc.insert(ignore_permissions=True)
            results["rooms"].append(room_doc.name)
        else:
            results["rooms"].append(r_name)

    if not first_room_name:
        first_room_name = "Main Dining"
        if not frappe.db.exists("URY Room", first_room_name):
            room_doc = frappe.get_doc({
                "doctype": "URY Room",
                "name": first_room_name,
                "branch": branch_name,
                "room_type": "AC"
            })
            room_doc.insert(ignore_permissions=True)
            results["rooms"].append(room_doc.name)

    # 3. Branch defaults (room exists now)
    frappe.db.set_value("Branch", branch_name, "custom_default_room", first_room_name)

    # 4. URY Tables (linked to Branch & Room)
    results["tables"] = []
    results["tables_created"] = []
    results["tables_reused"] = []
    # Shape mapping: UI 'Round' -> DB 'Circle'
    shape_map = {"Round": "Circle", "Square": "Square", "Rectangle": "Rectangle"}
    for t in data.get("tables", []):
        t_name = t.get("name")
        if not t_name:
            continue
        room_link = t.get("room") or first_room_name
        raw_shape = t.get("shape", "Square")
        mapped_shape = shape_map.get(raw_shape, "Square")

        if not frappe.db.exists("URY Table", t_name):
            table_doc = frappe.get_doc({
                "doctype": "URY Table",
                "name": t_name,
                "restaurant_room": room_link,
                "branch": branch_name,
                "no_of_seats": int(t.get("seats", 4)),
                "table_shape": mapped_shape
            })
            table_doc.insert(ignore_permissions=True)
            results["tables"].append(table_doc.name)
            results["tables_created"].append(table_doc.name)
        else:
            results["tables"].append(t_name)
            actual_room = frappe.db.get_value("URY Table", t_name, "restaurant_room")
            if actual_room != room_link:
                results["tables_reused"].append({
                    "name": t_name,
                    "expected_room": room_link,
                    "actual_room": actual_room
                })
            else:
                results["tables_reused"].append(t_name)

    # 5. URY Menu Courses, ERPNext Item Creation (Pass 1) & URY Menu (Pass 2)
    frappe.publish_realtime("ury_configure_progress", {"step": 1, "status": "completed"}, user=user)
    frappe.publish_realtime("ury_configure_progress", {"step": 2, "status": "loading"}, user=user)

    menu_items_table = []
    item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
    
    if not frappe.db.exists("UOM", "Unit"):
        frappe.get_doc({"doctype": "UOM", "uom_name": "Unit", "must_be_whole_number": 0}).insert(ignore_permissions=True)
    uom = "Unit"

    results["created_items"] = []
    existing_courses = set(frappe.get_all("URY Menu Course", pluck="name"))
    
    for m in data.get("menuItems", []):
        item_title = m.get("name")
        course_title = m.get("course", "Main Course")
        item_price = float(m.get("price", 0))

        if not item_title:
            continue

        # 5a. Ensure URY Menu Course exists
        if course_title not in existing_courses:
            c_doc = frappe.get_doc({"doctype": "URY Menu Course", "course": course_title})
            c_doc.insert(ignore_permissions=True)
            existing_courses.add(course_title)

        # 5b. PASS 1: Create ERPNext Item DocType record with Maintain Stock (is_stock_item) = 0!
        if not frappe.db.exists("Item", item_title):
            item_doc = _prepare_and_insert_item({
                "doctype": "Item",
                "item_code": item_title,
                "item_name": item_title,
                "item_group": item_group,
                "stock_uom": uom,
                "standard_rate": item_price,
                "is_stock_item": 0,  # Maintain Stock == 0
                "is_sales_item": 1
            })
            results["created_items"].append(item_doc.name)

        # Build child table row referencing the created ERPNext Item
        menu_items_table.append({
            "item": item_title,
            "item_name": item_title,
            "rate": item_price,
            "course": course_title
        })

    # 5c. PASS 2: Create URY Menu DocType record with the items
    menu_name = "Default Menu"
    if menu_items_table and not frappe.db.exists("URY Menu", menu_name):
        menu_doc = frappe.get_doc({
            "doctype": "URY Menu",
            "name": menu_name,
            "branch": branch_name,
            "enabled": 1,
            "items": menu_items_table
        })
        menu_doc.insert(ignore_permissions=True)
        results["menu"] = menu_doc.name
        
        # Link menu to branch
        frappe.db.set_value("Branch", branch_name, "custom_active_menu", menu_name)
    elif frappe.db.exists("URY Menu", menu_name):
        results["menu"] = menu_name
        # Re-run or shared site: link the existing menu when the branch has none,
        # otherwise POS fails with "Please set a Default Menu on Branch".
        if not frappe.db.get_value("Branch", branch_name, "custom_active_menu"):
            frappe.db.set_value("Branch", branch_name, "custom_active_menu", menu_name)

    # 6. Mode of Payment
    results["payment_methods"] = []
    for p in data.get("paymentMethods", []):
        p_name = p.get("name")
        if not p_name:
            continue
        results["payment_methods"].append(_ensure_mode_of_payment(p_name, default_company))

    # 7. System Users
    results["users"] = []
    for u in data.get("users", []):
        if not u.get("email"):
            continue
        res = create_setup_user(
            email=u.get("email"),
            name=u.get("name", "Cashier"),
            password=u.get("passwordPlaceholder"),
            role=u.get("role", "URY Cashier")
        )
        results["users"].append(res)
        
        try:
            b_doc = frappe.get_doc("Branch", branch_name)
            if not any(row.user == u.get("email") for row in b_doc.user):
                b_doc.append("user", {"user": u.get("email")})
                b_doc.save(ignore_permissions=True)
        except Exception:
            pass

    # 8. POS Profile & Warehouse
    frappe.publish_realtime("ury_configure_progress", {"step": 2, "status": "completed"}, user=user)
    frappe.publish_realtime("ury_configure_progress", {"step": 3, "status": "loading"}, user=user)

    try:
        warehouse_name = f"Finished Goods - {frappe.db.get_value('Company', default_company, 'abbr')}"
        if not frappe.db.exists("Warehouse", warehouse_name):
            w_doc = frappe.get_doc({
                "doctype": "Warehouse",
                "warehouse_name": "Finished Goods",
                "company": default_company,
                "is_group": 0
            })
            w_doc.insert(ignore_permissions=True)
        
        pos_profile_name = branch_name
        if not frappe.db.exists("POS Profile", pos_profile_name):
            company_doc = frappe.get_doc("Company", default_company)
            
            # Create Sales Taxes and Charges Template if tax rate > 0
            tax_config = data.get("taxConfig", {})
            tax_rate = float(tax_config.get("taxPercentage", 0))
            tax_type = tax_config.get("taxType", "Exclusive")
            tax_template_name = None
            
            if tax_rate > 0:
                template_title = f"{branch_name} Tax Template"
                existing_template = frappe.db.get_value("Sales Taxes and Charges Template", {"title": template_title, "company": default_company}, "name")
                if not existing_template:
                    tax_account = frappe.db.get_value("Account", {"company": default_company, "account_type": "Tax", "is_group": 0}, "name")
                    if not tax_account:
                        tax_account = company_doc.default_income_account or frappe.db.get_value("Account", {"company": default_company, "account_type": "Income Account", "is_group": 0}, "name")
                    
                    stc_doc = frappe.get_doc({
                        "doctype": "Sales Taxes and Charges Template",
                        "title": template_title,
                        "company": default_company,
                        "taxes": [{
                            "charge_type": "On Net Total",
                            "account_head": tax_account,
                            "description": f"Tax @ {tax_rate}%",
                            "rate": tax_rate,
                            "included_in_print_rate": 1 if tax_type == "Inclusive" else 0
                        }]
                    })
                    stc_doc.insert(ignore_permissions=True)
                    tax_template_name = stc_doc.name
                else:
                    tax_template_name = existing_template
            
            income_account = company_doc.default_income_account or frappe.db.get_value("Account", {"company": default_company, "account_type": "Income Account", "is_group": 0}, "name")
            expense_account = company_doc.default_expense_account or frappe.db.get_value("Account", {"company": default_company, "account_type": "Expense Account", "is_group": 0}, "name")
            cost_center = company_doc.cost_center or frappe.db.get_value("Cost Center", {"company": default_company, "is_group": 0}, "name")
            
            write_off_account = getattr(company_doc, "write_off_account", None) or frappe.db.get_value("Account", {"company": default_company, "account_type": "Write Off", "is_group": 0}, "name") or expense_account
            write_off_cost_center = getattr(company_doc, "cost_center", None) or cost_center
            
            menu_price_list = None
            if results.get("menu"):
                menu_price_list = frappe.db.get_value("URY Menu", results["menu"], "price_list") or results["menu"]
            elif frappe.db.exists("URY Menu", "Default Menu"):
                menu_price_list = frappe.db.get_value("URY Menu", "Default Menu", "price_list") or "Default Menu"

            selling_price_list = menu_price_list or frappe.db.get_value("Price List", {"selling": 1}, "name") or "Standard Selling"
            
            customer = frappe.db.get_value("Customer", {}, "name")
            
            # Fetch cashier users for applicable_for_users
            cashier_users = frappe.get_all("Has Role", filters={"role": "URY Cashier", "parenttype": "User"}, fields=["parent"])
            cashier_emails = {u.parent for u in cashier_users if u.parent not in ("Administrator", "Guest")}
            for res_u in results.get("users", []):
                if isinstance(res_u, dict) and res_u.get("email"):
                    cashier_emails.add(res_u["email"])

            meta = frappe.get_meta("POS Profile")
            table_fields = {df.fieldname: df for df in meta.get_table_fields()}
            
            raw_pos_dict = {
                "doctype": "POS Profile",
                "name": pos_profile_name,
                "pos_profile_name": pos_profile_name,
                "company": default_company,
                "warehouse": warehouse_name,
                "currency": company_doc.default_currency,
                "income_account": income_account,
                "expense_account": expense_account,
                "cost_center": cost_center,
                "write_off_account": write_off_account,
                "write_off_cost_center": write_off_cost_center,
                "selling_price_list": selling_price_list,
                "customer": customer,
                "update_stock": 1,
                "taxes_and_charges": tax_template_name,
                "custom_kot_naming_series": "KOT-URY-",
                "kot_naming_series": "KOT-URY-",
                "custom_kot_warning_time": 15,
                "table_attention_time": 30,
                "role_allowed_for_billing": "URY Cashier",
                "transfer_role_permissions": "URY Manager",
                "role_allowed_for_table_transfer": "URY Manager",
                "branch": branch_name,
                "payments": [{"mode_of_payment": pm, "default": 1 if i == 0 else 0} for i, pm in enumerate(results.get("payment_methods", []))],
                "applicable_for_users": [{"user": email, "default": 1} for email in cashier_emails]
            }

            pos_dict = {}
            for k, v in raw_pos_dict.items():
                if not meta.has_field(k) and k not in ("doctype", "name", "pos_profile_name"):
                    continue
                if k in table_fields:
                    df = table_fields[k]
                    child_meta = frappe.get_meta(df.options)
                    c_field = "role" if child_meta.has_field("role") else (child_meta.fields[0].fieldname if child_meta.fields else "name")
                    
                    if isinstance(v, str):
                        pos_dict[k] = [{c_field: v}]
                    elif isinstance(v, list):
                        cleaned_list = []
                        for item in v:
                            if isinstance(item, dict):
                                cleaned_list.append(item)
                            elif isinstance(item, str):
                                cleaned_list.append({c_field: item})
                        pos_dict[k] = cleaned_list
                    else:
                        pos_dict[k] = v
                else:
                    pos_dict[k] = v

            pos_doc = frappe.get_doc(pos_dict)
            
            if tax_template_name:
                frappe.db.set_value("Branch", branch_name, "custom_default_tax_template", tax_template_name)
                
            pos_doc.insert(ignore_permissions=True)
            results["pos_profile"] = pos_doc.name
        else:
            p_doc = frappe.get_doc("POS Profile", pos_profile_name)
            meta = frappe.get_meta("POS Profile")
            table_fields = {df.fieldname: df for df in meta.get_table_fields()}
            update_fields = {
                "custom_kot_naming_series": "KOT-URY-",
                "kot_naming_series": "KOT-URY-",
                "custom_kot_warning_time": 15,
                "table_attention_time": 30,
                "role_allowed_for_billing": "URY Cashier",
                "transfer_role_permissions": "URY Manager",
                "role_allowed_for_table_transfer": "URY Manager",
                "branch": branch_name,
            }
            for k, v in update_fields.items():
                if not meta.has_field(k):
                    continue
                if k in table_fields:
                    df = table_fields[k]
                    child_meta = frappe.get_meta(df.options)
                    c_field = "role" if child_meta.has_field("role") else (child_meta.fields[0].fieldname if child_meta.fields else "name")
                    val = [{c_field: v}] if isinstance(v, str) else v
                    setattr(p_doc, k, val)
                else:
                    setattr(p_doc, k, v)
            p_doc.save(ignore_permissions=True)
            results["pos_profile"] = pos_profile_name

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Failed to create POS Profile")
        results["pos_profile_error"] = str(e)

    # 9. URY Production Unit (requires a URY Production Department)
    try:
        production_unit_name = f"Kitchen - {branch_name}"
        if not frappe.db.exists("URY Production Unit", production_unit_name):
            warehouse_name = f"Finished Goods - {frappe.db.get_value('Company', default_company, 'abbr')}"
            department = _get_or_create_production_department(branch_name, default_company, warehouse_name)
            prod_doc = frappe.get_doc({
                "doctype": "URY Production Unit",
                "production": production_unit_name,
                "pos_profile": branch_name if frappe.db.exists("POS Profile", branch_name) else None,
                "branch": branch_name,
                "warehouse": warehouse_name,
                "department": department,
                "item_groups": [{"item_group": item_group}]
            })
            prod_doc.insert(ignore_permissions=True)
            results["production_unit"] = prod_doc.name
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Failed to create URY Production Unit")
        results["production_unit_error"] = str(e)

    frappe.db.set_single_value("System Settings", "setup_complete", 1)

    frappe.publish_realtime("ury_configure_progress", {"step": 3, "status": "completed"}, user=user)

    frappe.db.commit()
    return {"status": "success", "results": results}