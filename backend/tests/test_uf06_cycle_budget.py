# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""UF-06: correcting a saved report without naming a budget used the green total as the new cycle and shrank it."""
import pytest

import ipc_worker

COUNTS = {"North": 8, "South": 20, "East": 3, "West": 12}


@pytest.fixture
def report(tmp_path, monkeypatch):
    monkeypatch.setattr(ipc_worker, "REPORT_DIR", tmp_path)
    return lambda **options: ipc_worker.handle_simulate({"junction_name": "J", "counts": COUNTS, **options})


@pytest.mark.parametrize("budget", [40, 120, 200])
@pytest.mark.parametrize("change", [
    lambda r: ipc_worker.handle_update_counts({"report_id": r["report_id"], "counts": r["counts"]}),
    lambda r: ipc_worker.handle_update_cycle({"report_id": r["report_id"]}),
])
def test_the_cycle_of_a_saved_report_does_not_shrink(report, budget, change):
    first = latest = report(green_budget=budget)
    for _ in range(5):
        latest = change(latest)
        assert latest["cycle"] == first["cycle"]
        assert latest["green_times"] == first["green_times"]
    assert first["cycle"]["estimated_full_cycle_seconds"] == budget
    assert sum(first["green_times"].values()) == first["cycle"]["total_green_seconds"] == budget - 12


def test_new_counts_share_the_same_cycle_and_a_given_budget_still_wins(report):
    first = report(green_budget=150)
    busy = ipc_worker.handle_update_counts({"report_id": first["report_id"], "counts": {**COUNTS, "North": 90}})
    assert busy["cycle"] == first["cycle"] and busy["green_times"]["North"] > first["green_times"]["North"]
    longer = ipc_worker.handle_update_cycle({"report_id": first["report_id"], "green_budget": 200})
    assert longer["cycle"]["estimated_full_cycle_seconds"] == 200
