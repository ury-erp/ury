"""Redis cache for recipe structure: BOM component vectors and Product Bundle children.

The order path reads what an item is made of on every line (availability check,
reservation, menu availability update). That structure changes rarely, so it is
cached in Redis and read with one cache get per BOM or bundle. Stock (Bin and
reservations) is never cached here. See tracks/sa-sync-order-performance (Plan v3).

Keys
----
- ``ury_recipe:bom:{bom}``: the BOM's per-unit component vector, as built by
  ``ury_bom_compiler`` (BOM Explosion Item, or manual recursion when the tree has a
  PRE_PRODUCED stop point). Only submitted, active BOMs are stored. A draft can
  still change under the same name, and an inactive or cancelled BOM must be
  rejected, so those are built on every read and never stored.
- ``ury_recipe:bundle:{product_bundle}``: the Product Bundle Item rows
  (``item_code``, ``qty``) in ``idx`` order.

Invalidation (hooks.py doc_events)
----------------------------------
A submitted BOM's quantities cannot be edited, so a BOM key only goes stale when:

- the BOM is cancelled, or marked inactive (``on_cancel``, ``on_update_after_submit``);
- ERPNext's Replace BOM tool rewrites ``bom_no`` and the explosion rows of submitted
  parent BOMs in place, without BOM doc events (``bom_updation_utils.replace_bom``).
  All BOM keys are cleared when a Replace BOM log completes;
- a production configuration starts or stops marking an item PRE_PRODUCED. That
  decides whether a sub-assembly is a stop point or is exploded, which is built
  into every cached vector, so all BOM keys are cleared.

A bundle key is cleared when the Product Bundle is saved or deleted.

Each clear runs immediately and again after commit, so a request that reads the
old rows before this transaction commits cannot leave them in the cache.

Tests
-----
Redis is not rolled back with the test transaction, so a BOM created and rolled
back by one test would leave its vector behind for the next test that reuses
the name. The cache is bypassed under ``frappe.flags.in_test`` unless a test sets
``frappe.flags.ury_recipe_cache_in_test``.
"""

import frappe

BOM_KEY_PREFIX = "ury_recipe:bom:"
BUNDLE_KEY_PREFIX = "ury_recipe:bundle:"

PRODUCTION_CONFIG_DOCTYPE = "URY Item Production Configuration"
POLICY_PRE_PRODUCED = "PRE_PRODUCED"


def _bom_key(bom_name):
	return BOM_KEY_PREFIX + bom_name


def _bundle_key(product_bundle):
	return BUNDLE_KEY_PREFIX + product_bundle


def _cache_enabled():
	return not frappe.flags.in_test or bool(frappe.flags.ury_recipe_cache_in_test)


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def get_bom_vectors(bom_names):
	"""{bom: entry} for every name in `bom_names`, from Redis or built in one batch.

	Entry keys: ``bom``, ``item``, ``company``, ``is_active``, ``docstatus``,
	``source`` and ``components`` (``[{component_item, qty_per_unit, stock_uom}]``,
	sorted by component, per one unit of the BOM's item). ``error`` is set instead
	of usable components when the BOM does not exist, has no components, or its
	tree cannot be exploded. BOM names that do not exist map to an entry with
	``error`` and ``docstatus`` None.
	"""
	bom_names = [name for name in dict.fromkeys(bom_names or []) if name]
	use_cache = _cache_enabled()
	entries = {}
	missing = []
	for bom_name in bom_names:
		entry = frappe.cache.get_value(_bom_key(bom_name)) if use_cache else None
		if entry:
			entries[bom_name] = entry
		else:
			missing.append(bom_name)

	if missing:
		from ury.ury.api.ury_bom_compiler import build_bom_entries

		for bom_name, entry in build_bom_entries(missing).items():
			entries[bom_name] = entry
			if use_cache and is_usable(entry):
				frappe.cache.set_value(_bom_key(bom_name), entry)
	return entries


def get_bom_vector(bom_name):
	return get_bom_vectors([bom_name]).get(bom_name)


def is_usable(entry):
	"""True for a submitted, active BOM with components."""
	return bool(
		entry and not entry.get("error") and entry.get("docstatus") == 1 and entry.get("is_active")
	)


def get_bundle_children(product_bundle):
	"""Product Bundle Item rows ``[{item_code, qty}]`` in idx order (empty if none)."""
	if not product_bundle:
		return []
	use_cache = _cache_enabled()
	key = _bundle_key(product_bundle)
	children = frappe.cache.get_value(key) if use_cache else None
	if children:
		return [frappe._dict(child) for child in children]

	children = [
		{"item_code": row["item_code"], "qty": row["qty"]}
		for row in frappe.get_all(
			"Product Bundle Item",
			filters={"parent": product_bundle, "parenttype": "Product Bundle"},
			fields=["item_code", "qty"],
			order_by="idx asc",
		)
	]
	# An empty result is not stored: the bundle may not exist yet.
	if use_cache and children:
		frappe.cache.set_value(key, children)
	return [frappe._dict(child) for child in children]


# ---------------------------------------------------------------------------
# Invalidation
# ---------------------------------------------------------------------------


def clear_bom(bom_name):
	_clear_now_and_after_commit(lambda: frappe.cache.delete_value(_bom_key(bom_name)))


def clear_all_boms():
	_clear_now_and_after_commit(lambda: frappe.cache.delete_keys(BOM_KEY_PREFIX))


def clear_bundle(product_bundle):
	_clear_now_and_after_commit(lambda: frappe.cache.delete_value(_bundle_key(product_bundle)))


def _clear_now_and_after_commit(clear):
	clear()
	try:
		frappe.db.after_commit.add(clear)
	except Exception:
		# No transaction hooks (e.g. outside a request); the immediate clear stands.
		pass


# doc_events handlers ---------------------------------------------------------


def on_bom_cancel(doc, method=None):
	clear_bom(doc.name)


def on_bom_update_after_submit(doc, method=None):
	if not doc.is_active:
		clear_bom(doc.name)


def on_bom_update_log_change(doc, method=None):
	if doc.get("update_type") == "Replace BOM" and doc.get("status") == "Completed":
		clear_all_boms()


def on_product_bundle_change(doc, method=None):
	clear_bundle(doc.name)


def on_production_config_change(doc, method=None):
	"""Clear BOM vectors when the set of PRE_PRODUCED stop points may have changed."""
	if _marks_pre_produced(doc) or _marks_pre_produced(doc.get_doc_before_save()):
		before = doc.get_doc_before_save()
		if method == "on_trash" or before is None or _stop_point_fields(doc) != _stop_point_fields(before):
			clear_all_boms()


def _marks_pre_produced(doc):
	return bool(doc and doc.get("production_policy") == POLICY_PRE_PRODUCED and doc.get("active"))


def _stop_point_fields(doc):
	return (doc.get("item"), doc.get("production_policy"), bool(doc.get("active")))
