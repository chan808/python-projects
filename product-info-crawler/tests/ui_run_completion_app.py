from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from crawler_core.inventory_runner import InventoryRunSummary
from crawler_core.run_types import CategoryRunResult, CrawlRunSummary
from main import _finalize_crawl_ui, _finalize_inventory_ui


scenario = os.environ["MAIN_UI_TEST_SCENARIO"]
output_path = Path(os.environ["MAIN_UI_TEST_OUTPUT"])
progress = st.progress(1.0)
status = st.empty()

if scenario == "crawl_blocked":
    summary = CrawlRunSummary("brand", "Brand", str(output_path))
    summary.categories.append(
        CategoryRunResult("Bags", "blocked", message="blocked")
    )
    _finalize_crawl_ui(
        summary,
        progress,
        status,
        storage_target="excel",
        selected_brand_id="brand",
    )
elif scenario == "crawl_success":
    summary = CrawlRunSummary("brand", "Brand", str(output_path))
    summary.categories.append(
        CategoryRunResult("Bags", "success", saved_count=2)
    )
    _finalize_crawl_ui(
        summary,
        progress,
        status,
        storage_target="excel",
        selected_brand_id="brand",
    )
elif scenario == "inventory_failed":
    summary = InventoryRunSummary("brand", output_path)
    summary.total_count = 4
    summary.fatal_error = "provider unavailable"
    _finalize_inventory_ui(summary, progress, status, selected_id="brand")
elif scenario == "inventory_partial":
    summary = InventoryRunSummary("brand", output_path)
    summary.total_count = 10
    summary.persisted_count = 5
    summary.success_count = 5
    summary.fatal_error = "final save failed"
    _finalize_inventory_ui(summary, progress, status, selected_id="brand")
elif scenario == "inventory_all_failed":
    summary = InventoryRunSummary("brand", output_path)
    summary.total_count = 4
    summary.failure_count = 4
    summary.persisted_count = 4
    summary.sample_errors = ["stock provider unavailable"]
    _finalize_inventory_ui(summary, progress, status, selected_id="brand")
else:
    raise ValueError(f"unknown scenario: {scenario}")
