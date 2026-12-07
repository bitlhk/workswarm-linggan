"""Gate evaluation and read-only selection projection (T06)."""

from __future__ import annotations

from .contracts import CHECK_NAMES, ScoreResult, SelectionDecision

_ALGORITHM_REF = "flashrsi_task_patch_v1"


def choose_patch_candidate(
    *,
    baseline_ref: str,
    candidate_ref: str,
    baseline: ScoreResult,
    candidate: ScoreResult,
    checks: dict[str, bool | None],
) -> SelectionDecision:
    reasons: list[str] = []

    if not baseline.valid or baseline.total is None:
        reasons.append("INVALID_SCORE")
    if not candidate.valid or candidate.total is None:
        reasons.append("INVALID_SCORE")

    for name in CHECK_NAMES:
        if checks.get(name) is not True:
            reasons.append(f"CHECK_FAILED:{name}")
    for name in checks:
        if name not in CHECK_NAMES:
            reasons.append(f"UNKNOWN_CHECK:{name}")

    if candidate.major_error == "present":
        reasons.append("MAJOR_ERROR")
    elif candidate.major_error != "none":
        reasons.append("MAJOR_ERROR_UNKNOWN")

    if candidate.gate_status is not None and candidate.gate_status != "passed":
        reasons.append("BUSINESS_GATE_NOT_PASSED")

    if baseline.total is not None and candidate.total is not None:
        if not candidate.total > baseline.total:
            reasons.append("NO_IMPROVEMENT")

    accepted = not reasons
    return SelectionDecision(
        selected_ref=candidate_ref if accepted else baseline_ref,
        accepted=accepted,
        reason_codes=tuple(reasons),
        decision_owner=_ALGORITHM_REF,
        algorithm_ref=_ALGORITHM_REF,
    )


def project_selection(events: list[dict], final_record: dict | None) -> dict:
    if not final_record:
        return {
            "status": "missing",
            "selected_ref": None,
            "reason_codes": [],
            "source_refs": [],
            "local_loaded": None,
        }

    selected_ref = final_record.get("selected_ref")
    reason_codes = list(final_record.get("reason_codes") or [])
    decided = [
        event for event in events or [] if event.get("type") == "selection.decided"
    ]
    source_refs = [
        event.get("seq") for event in decided if event.get("seq") is not None
    ]
    local_loaded = final_record.get("local_loaded")

    if selected_ref is None:
        status = "conflict" if decided else "missing"
    elif decided:
        recorded = (decided[-1].get("payload") or {}).get("selected_ref")
        status = "recorded" if recorded == selected_ref else "conflict"
    else:
        status = "recorded"

    return {
        "status": status,
        "selected_ref": selected_ref,
        "reason_codes": reason_codes,
        "source_refs": source_refs,
        "local_loaded": local_loaded,
    }


_OPERATOR_RANK: dict[str, int] = {
    "baseline": 0,
    "gepa": 1,
    "opro": 2,
    "ace": 3,
    "evoprompt": 4,
    "skilladam": 5,
    "skillopt": 6,
}


def _eligibility_reason(version: dict, *, allow_pending_gate: bool = True) -> str | None:
    if version.get("valid") is not True or version.get("total") is None:
        return "INVALID_SCORE"
    major_error = version.get("major_error")
    if major_error == "present":
        return "MAJOR_ERROR"
    if major_error != "none":
        return "MAJOR_ERROR_UNKNOWN"
    for check in version.get("programmatic_checks") or ():
        if isinstance(check, dict) and check.get("passed") is False:
            return "PROGRAMMATIC_CHECK_FAILED"
    gate_status = version.get("gate_status")
    if gate_status == "failed":
        return "BUSINESS_GATE_NOT_PASSED"
    if allow_pending_gate:
        if gate_status not in (None, "passed", "pending", "not_defined"):
            return "BUSINESS_GATE_NOT_PASSED"
    else:
        if gate_status not in (None, "passed", "not_defined"):
            return "BUSINESS_GATE_NOT_PASSED"
    return None


def _rank_key(version: dict, *, is_parent: bool) -> tuple:
    gates = version.get("gates") or ()
    gates_passed = sum(
        1 for g in gates if isinstance(g, dict) and g.get("status") == "passed"
    )
    return (
        -float(version["total"]),
        -gates_passed,
        0 if is_parent else 1,
        int(version.get("round", 0)),
        _OPERATOR_RANK.get(str(version.get("operator", "")), 99),
        str(version.get("version_id", "")),
    )


def select_beam_round(
    round_num: int,
    parents: list[dict],
    candidates: list[dict],
    *,
    beam_width: int = 1,
    allow_pending_gate: bool = True,
) -> dict:
    """Select Top beam_width from (parents U candidates) with Elitism & deterministic tie-break."""
    parent_ids = {str(p["version_id"]) for p in parents}
    parent_totals = {
        str(p["version_id"]): p.get("total")
        for p in parents
        if p.get("total") is not None
    }

    eligible: list[dict] = []
    seen_ids: set[str] = set()
    rejected: list[dict[str, str]] = []

    for parent in parents:
        vid = str(parent["version_id"])
        if vid in seen_ids:
            continue
        if _eligibility_reason(parent, allow_pending_gate=allow_pending_gate) is None:
            eligible.append(parent)
            seen_ids.add(vid)

    eligible_candidates: list[dict] = []
    for cand in candidates:
        vid = str(cand["version_id"])
        if vid in seen_ids:
            continue
        existing_reason = cand.get("rejection_reason")
        if existing_reason:
            rejected.append({"version_id": vid, "reason": str(existing_reason)})
            continue
        reason = _eligibility_reason(cand, allow_pending_gate=allow_pending_gate)
        if reason is not None:
            rejected.append({"version_id": vid, "reason": reason})
            continue
        eligible.append(cand)
        eligible_candidates.append(cand)
        seen_ids.add(vid)

    ranked = sorted(
        eligible,
        key=lambda item: _rank_key(item, is_parent=str(item["version_id"]) in parent_ids),
    )
    next_beam = ranked[: max(1, int(beam_width))]
    next_beam_ids = {str(item["version_id"]) for item in next_beam}

    retained_parents = [
        {
            "version_id": str(item["version_id"]),
            "retained_from_round": int(item.get("round", 0)),
        }
        for item in next_beam
        if str(item["version_id"]) in parent_ids
    ]

    for cand in eligible_candidates:
        vid = str(cand["version_id"])
        if vid in next_beam_ids:
            continue
        p_total = parent_totals.get(str(cand.get("parent_version_id") or ""))
        if p_total is not None and float(cand["total"]) <= float(p_total):
            reason = "NO_IMPROVEMENT"
        else:
            reason = "PRUNED_BY_BEAM"
        rejected.append({"version_id": vid, "reason": reason})

    return {
        "round": round_num,
        "next_beam": next_beam,
        "accepted_version_ids": [str(item["version_id"]) for item in next_beam],
        "retained_parents": retained_parents,
        "rejected": rejected,
        "rule_summary": (
            f"Elitism top-{beam_width} over (parents U round-{round_num} candidates); "
            "tie-break: total DESC, gates_passed DESC, is_parent DESC, round ASC, operator_rank ASC, version_id ASC"
        ),
    }


def select_global_winner(
    baseline: dict,
    pool: list[dict],
    *,
    checks: dict[str, bool | None],
    allow_pending_gate: bool = True,
    algorithm_ref: str = "flashrsi_shared_beam_v1",
) -> SelectionDecision:
    """Authoritative global selection across all completed versions against baseline."""
    reasons: list[str] = []
    if baseline.get("valid") is not True or baseline.get("total") is None:
        reasons.append("INVALID_SCORE")

    for name in CHECK_NAMES:
        if checks.get(name) is not True:
            reasons.append(f"CHECK_FAILED:{name}")
    for name in checks:
        if name not in CHECK_NAMES:
            reasons.append(f"UNKNOWN_CHECK:{name}")

    baseline_id = str(baseline.get("version_id") or "b0")
    baseline_ref = str(baseline["version_ref"])
    if reasons:
        return SelectionDecision(
            selected_ref=baseline_ref,
            accepted=False,
            reason_codes=tuple(reasons),
            decision_owner=algorithm_ref,
            algorithm_ref=algorithm_ref,
        )

    baseline_total = float(baseline["total"])
    eligible_improvements = [
        item
        for item in pool
        if str(item.get("version_id")) != baseline_id
        and _eligibility_reason(item, allow_pending_gate=allow_pending_gate) is None
        and float(item["total"]) > baseline_total
    ]
    if not eligible_improvements:
        return SelectionDecision(
            selected_ref=baseline_ref,
            accepted=False,
            reason_codes=("NO_IMPROVEMENT",),
            decision_owner=algorithm_ref,
            algorithm_ref=algorithm_ref,
        )

    best = min(eligible_improvements, key=lambda item: _rank_key(item, is_parent=False))
    return SelectionDecision(
        selected_ref=str(best["version_ref"]),
        accepted=True,
        reason_codes=(),
        decision_owner=algorithm_ref,
        algorithm_ref=algorithm_ref,
    )
