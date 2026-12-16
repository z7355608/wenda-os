"""Source-only release. The original app tree is tested in the full checkout."""
import pytest

LEGACY_TREE_TESTS = {
    "test_legacy_paths_are_still_present",
    "test_legacy_paths_still_exist_after_skill_foundry_phase4",
    "test_legacy_paths_still_exist_after_phase5",
    "test_legacy_paths_are_preserved_for_open_source_migration",
    "test_legacy_paths_still_exist_after_phase8",
    "test_phase10_legacy_paths_remain_untouched",
    "test_phase11_legacy_paths_remain_untouched",
}


def pytest_collection_modifyitems(items):
    for item in items:
        if item.name in LEGACY_TREE_TESTS:
            item.add_marker(pytest.mark.skip(reason="requires the original Wenda tree in the full checkout"))
