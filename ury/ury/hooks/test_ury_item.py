# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt
#
# Unit tests against mocked frappe calls (matching the test_ury_yield_variance.py
# convention) rather than a live bench -- no bench/Docker is available in this task's
# worktree. These were reviewed by hand (traced call-by-call against ury_item.py)
# rather than executed against a real site; see the task report for that walkthrough.
# Static validation performed: python3 -m py_compile and git diff --check.

import unittest
from unittest.mock import patch, MagicMock

import frappe
from frappe.tests.utils import FrappeTestCase

from types import SimpleNamespace

from ury.ury.hooks.ury_item import validate_yield_standard_permission, validate_yield_tracking


MODULE = "ury.ury.hooks.ury_item"


class TestValidateYieldTracking(FrappeTestCase):
	"""Test A1: validate_yield_tracking range checking."""

	def _create_item_doc(**kwargs):
		"""Helper to create an Item document with defaults."""
		defaults = {
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
			"item_name": "Test Item",
		}
		defaults.update(kwargs)
		doc = MagicMock()
		for key, value in defaults.items():
			doc.get = MagicMock(side_effect=lambda k, default=None: defaults.get(k, default))
		return doc

	def test_passes_when_yield_tracked_is_false(self):
		"""Validation passes when custom_yield_tracked=0, regardless of yield_percent."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": 0,
			"custom_yield_percent": -10,  # Invalid, but should not be checked
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		# Should not raise
		validate_yield_tracking(doc, "validate")

	def test_passes_when_yield_tracked_is_none(self):
		"""Validation passes when custom_yield_tracked is None/falsy."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": None,
			"custom_yield_percent": 50,
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		# Should not raise
		validate_yield_tracking(doc, "validate")

	@patch(f"{MODULE}.frappe.throw")
	def test_throws_when_yield_percent_is_zero(self, mock_throw):
		"""Validation fails when custom_yield_percent=0 and custom_yield_tracked=1."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": 1,
			"custom_yield_percent": 0,
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		validate_yield_tracking(doc, "validate")

		mock_throw.assert_called_once()
		call_args = mock_throw.call_args[0]
		self.assertIn("must be greater than 0 and at most 100", str(call_args[0]))

	@patch(f"{MODULE}.frappe.throw")
	def test_throws_when_yield_percent_is_negative(self, mock_throw):
		"""Validation fails when custom_yield_percent < 0 and custom_yield_tracked=1."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": 1,
			"custom_yield_percent": -10,
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		validate_yield_tracking(doc, "validate")

		mock_throw.assert_called_once()
		call_args = mock_throw.call_args[0]
		self.assertIn("must be greater than 0 and at most 100", str(call_args[0]))

	@patch(f"{MODULE}.frappe.throw")
	def test_throws_when_yield_percent_exceeds_100(self, mock_throw):
		"""Validation fails when custom_yield_percent > 100 and custom_yield_tracked=1."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": 1,
			"custom_yield_percent": 120,
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		validate_yield_tracking(doc, "validate")

		mock_throw.assert_called_once()
		call_args = mock_throw.call_args[0]
		self.assertIn("must be greater than 0 and at most 100", str(call_args[0]))

	def test_passes_when_yield_percent_is_valid_range_lower_bound(self):
		"""Validation passes when custom_yield_percent=0.1 (just above 0)."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": 1,
			"custom_yield_percent": 0.1,
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		# Should not raise
		validate_yield_tracking(doc, "validate")

	def test_passes_when_yield_percent_is_valid_range_mid(self):
		"""Validation passes when custom_yield_percent=85 (middle of range)."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": 1,
			"custom_yield_percent": 85,
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		# Should not raise
		validate_yield_tracking(doc, "validate")

	def test_passes_when_yield_percent_is_valid_range_upper_bound(self):
		"""Validation passes when custom_yield_percent=100 (upper bound)."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": 1,
			"custom_yield_percent": 100,
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		# Should not raise
		validate_yield_tracking(doc, "validate")

	@patch(f"{MODULE}.frappe.throw")
	def test_throws_when_yield_percent_is_none(self, mock_throw):
		"""Validation fails when custom_yield_percent is None and custom_yield_tracked=1."""
		doc = MagicMock()
		doc.get.side_effect = lambda k, default=None: {
			"custom_yield_tracked": 1,
			"custom_yield_percent": None,
			"name": "TEST-ITEM-001",
			"item_code": "TEST-ITEM-001",
		}.get(k, default)

		validate_yield_tracking(doc, "validate")

		mock_throw.assert_called_once()


class _FakeItem:
	"""Minimal stand-in for an Item document: values, pre-save snapshot and field defaults."""

	def __init__(self, values, before=None, defaults=None):
		self._values = values
		self._before = before
		self.meta = SimpleNamespace(
			get_field=lambda fn: SimpleNamespace(default=(defaults or {}).get(fn)),
			get_label=lambda fn: fn,
		)

	def get(self, key, default=None):
		return self._values.get(key, default)

	def get_doc_before_save(self):
		return self._before


YIELD_DEFAULTS = {
	"custom_yield_percent": None,
	"custom_yield_tracked": "0",
	"custom_yield_check_cadence": "None",
	"custom_yield_check_interval_days": None,
}


def _default_yield_values():
	"""Yield field values as they look on a new Item after Frappe applies the defaults."""
	return {
		"custom_yield_percent": 0,
		"custom_yield_tracked": 0,
		"custom_yield_check_cadence": "None",
		"custom_yield_check_interval_days": 0,
	}


class TestValidateYieldStandardPermission(FrappeTestCase):
	"""PF-1: a non-manager may insert an Item with default yield fields, but not set non-default ones."""

	def _run(self, doc, is_manager):
		with patch(f"{MODULE}._is_yield_standard_manager", return_value=is_manager):
			validate_yield_standard_permission(doc, "validate")

	def test_item_manager_insert_with_default_yield_fields_passes(self):
		doc = _FakeItem(_default_yield_values(), before=None, defaults=YIELD_DEFAULTS)
		self._run(doc, is_manager=False)

	def test_item_manager_insert_with_non_default_cadence_is_refused(self):
		values = _default_yield_values()
		values["custom_yield_check_cadence"] = "Interval"
		doc = _FakeItem(values, before=None, defaults=YIELD_DEFAULTS)
		with self.assertRaises(frappe.PermissionError):
			self._run(doc, is_manager=False)

	def test_item_manager_insert_with_non_default_percent_is_refused(self):
		values = _default_yield_values()
		values["custom_yield_percent"] = 85
		doc = _FakeItem(values, before=None, defaults=YIELD_DEFAULTS)
		with self.assertRaises(frappe.PermissionError):
			self._run(doc, is_manager=False)

	def test_manager_insert_with_non_default_cadence_passes(self):
		values = _default_yield_values()
		values["custom_yield_check_cadence"] = "Interval"
		doc = _FakeItem(values, before=None, defaults=YIELD_DEFAULTS)
		self._run(doc, is_manager=True)

	def test_update_without_yield_change_passes_for_non_manager(self):
		before = _FakeItem(_default_yield_values(), defaults=YIELD_DEFAULTS)
		doc = _FakeItem(_default_yield_values(), before=before, defaults=YIELD_DEFAULTS)
		self._run(doc, is_manager=False)

	def test_update_changing_cadence_is_refused_for_non_manager(self):
		before = _FakeItem(_default_yield_values(), defaults=YIELD_DEFAULTS)
		values = _default_yield_values()
		values["custom_yield_check_cadence"] = "Every Issue"
		doc = _FakeItem(values, before=before, defaults=YIELD_DEFAULTS)
		with self.assertRaises(frappe.PermissionError):
			self._run(doc, is_manager=False)


if __name__ == "__main__":
	unittest.main()
