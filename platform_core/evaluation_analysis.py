"""Read-only, bounded explanations of frozen evaluation evidence.

No image reads, GT writes, rescoring, synthetic quality score or task owner.
Missing historical evidence is deliberately not a passing check.
"""
from __future__ import annotations

from collections import defaultdict
import re
from typing import Any, Mapping

from .training_evaluation import build_evaluation_benchmark_scope, compare_evaluations


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def evaluation_samples(evaluation: Mapping, *, offset=0, limit=24, issue="", class_id=None, sort="severity"):
    """Paginate persisted formal outcomes; absent legacy samples stay unknown."""
    complete = isinstance(evaluation.get('sample_outcomes'), list)
    outcomes = evaluation.get('sample_outcomes') if complete else evaluation.get('error_samples', [])
    evidence = evaluation.get('sample_evidence') if complete else evaluation.get('error_samples', [])
    indexed = {(row.get('image_id'), row.get('image_content_sha256')): row for row in evidence or []}
    rows = []
    for outcome in outcomes:
        sample = dict(outcome)
        detail = indexed.get((sample.get('image_id'), sample.get('image_content_sha256')))
        if detail:
            sample.update(detail)
        sample['box_evidence_available'] = bool(detail and isinstance(detail.get('gt_boxes'), list)
                                                 and isinstance(detail.get('pred_boxes'), list))
        kinds = set(sample.get('diagnostic_tags') or [])
        for box in sample.get('pred_boxes', []):
            kinds.update(box.get('diagnostic_tags') or [])
            confidence = box.get('confidence')
            if isinstance(confidence, (int, float)) and not isinstance(confidence, bool) and 0 <= confidence < .5:
                kinds.add('low_confidence')
        kinds.update(key for key in ('fp', 'fn', 'tp') if sample.get(f'{key}_count', 0) > 0)
        if issue and issue not in kinds:
            continue
        if class_id is not None and not any(box.get('class_id') == class_id for box in
                list(sample.get('gt_boxes', [])) + list(sample.get('pred_boxes', []))):
            continue
        rows.append(sample)
    if sort == 'high_confidence_fp':
        rows.sort(key=lambda row: (-max((box.get('confidence', 0) for box in row.get('pred_boxes', [])
                                         if box.get('matched') is False), default=-1), row.get('image', '')))
    else:
        rows.sort(key=lambda row: (-row.get('fn_count', 0), -row.get('fp_count', 0), row.get('image', '')))
    box_filter = class_id is not None or issue in {'wrong_class', 'localization', 'low_confidence', 'duplicate'}
    return {'items': rows[offset:offset + limit], 'total': len(rows), 'offset': offset, 'limit': limit,
            'cohort_complete': complete and len(outcomes) == evaluation.get('image_count'),
            'image_count': evaluation.get('image_count'), 'evaluation_id': evaluation.get('evaluation_id'),
            'diagnostic_low_confidence_threshold': .5,
            'filter_scope': 'retained_box_evidence_only' if box_filter else 'persisted_sample_outcomes',
            'filter_evidence_complete': not box_filter or complete and all(row.get('evidence_complete') is True for row in outcomes)}


def compare_sample_outcomes(source: Mapping, current: Mapping, *, offset=0, limit=24, category=""):
    """Explain original comparison using persisted counts; never rematch boxes."""
    comparison = compare_evaluations(source, current)
    comparison.update(samples=[], sample_counts={}, sample_cohort_complete=False)
    if not comparison['comparable']:
        return comparison
    counts = {}
    for side, value in (('before', source), ('after', current)):
        classes = value.get('per_class') or []
        totals = {key: sum(row[key] for row in classes) for key in ('true_positive', 'false_positive', 'false_negative')
                  if classes and all(isinstance(row.get(key), int) and row[key] >= 0 for row in classes)}
        if len(totals) == 3:
            denominator = 2 * totals['true_positive'] + totals['false_positive'] + totals['false_negative']
            totals['micro_f1'] = 2 * totals['true_positive'] / denominator if denominator and totals['true_positive'] + totals['false_negative'] > 0 else None
        counts[side] = totals
    comparison['detection_counts'] = counts
    def index(value):
        rows = value.get('sample_outcomes')
        if not isinstance(rows, list):
            return {}, False
        result = {}
        for row in rows:
            key = row.get('image_id')
            if not key or key in result:
                return {}, False
            result[key] = row
        return result, len(rows) == value.get('image_count')
    before, before_complete = index(source)
    after, after_complete = index(current)
    counts = {key: 0 for key in ('improved', 'regressed', 'persistent_error', 'persistent_correct', 'unknown')}
    rows = []
    def details(value, row):
        detail = next((item for item in value.get('sample_evidence', []) if
                       item.get('image_id') == row.get('image_id') and
                       item.get('image_content_sha256') == row.get('image_content_sha256') and
                       item.get('ground_truth_digest') == row.get('ground_truth_digest')), None)
        return {**row, **(detail or {}), 'box_evidence_available': detail is not None}
    for key in sorted(set(before) | set(after)):
        a, b = before.get(key), after.get(key)
        kind, reason = 'unknown', 'sample_evidence_missing'
        if a and b:
            matching = all(a.get(field) == b.get(field) and a.get(field) is not None for field in (
                'image_content_sha256', 'ground_truth_digest', 'image_width', 'image_height'))
            valid_counts = all(isinstance(row.get(field), int) and not isinstance(row.get(field), bool)
                               and row[field] >= 0 for row in (a, b) for field in ('tp_count', 'fp_count', 'fn_count'))
            if matching and _digest(a.get('image_content_sha256')) and _digest(a.get('ground_truth_digest')) and valid_counts:
                old_error, new_error = a['fp_count'] + a['fn_count'] > 0, b['fp_count'] + b['fn_count'] > 0
                kind = ('persistent_error' if new_error else 'improved') if old_error else ('regressed' if new_error else 'persistent_correct')
                reason = 'same_frozen_ground_truth_formal_counts'
            else:
                reason = 'sample_identity_or_ground_truth_mismatch'
        counts[kind] += 1
        if not category or kind == category:
            rows.append({'image_id': key, 'category': kind, 'reason': reason,
                         'before': a, 'after': b})
    page = [{**row, 'before': details(source, row['before']) if row['before'] else None,
             'after': details(current, row['after']) if row['after'] else None} for row in rows[offset:offset + limit]]
    comparison.update(samples=page, total=len(rows), offset=offset, limit=limit,
                      sample_counts=counts, sample_cohort_complete=before_complete and after_complete and set(before) == set(after),
                      sample_scope='formal_counts_on_identical_frozen_images_and_ground_truth')
    return comparison


def analyze_evaluation_trust(evaluation: Mapping, snapshot: Mapping, version: Mapping,
                             *, verified_model: Mapping | None = None,
                             detail_offset: int = 0, detail_limit: int = 20) -> dict[str, Any]:
    """Check immutable records, never substitute present-day GT for frozen GT."""
    checks = []
    offset, limit = max(0, detail_offset), min(50, max(1, detail_limit))

    def add(code, title, status, details=(), explanation=""):
        checks.append(dict(code=code, title=title, status=status, count=len(details),
                           details=list(details[offset:offset + limit]),
                           explanation=explanation, offset=offset, limit=limit))

    records = [row for row in snapshot.get("images", []) if isinstance(row, Mapping)]
    declared = snapshot.get("ids") or {}
    memberships = defaultdict(set)
    for role, key in (("train", "train_image_ids"), ("validation", "val_image_ids"), ("test", "test_image_ids")):
        for image_id in declared.get(role, snapshot.get(key, [])):
            memberships[str(image_id)].add(role)
    for row in records:
        if row.get("role") in {"train", "validation", "test"}:
            memberships[str(row.get("image_id"))].add(row["role"])
    ids = [str(row.get("image_id") or "") for row in records]
    malformed = not records or len(set(ids)) != len(ids) or "" in ids
    incomplete = malformed or any(not memberships[image_id] for image_id in ids) or set(memberships) != set(ids)

    def public(row):
        return {"image_id": str(row.get("image_id") or ""),
                "roles": sorted(memberships[str(row.get("image_id"))]),
                "content_sha256": row.get("content_sha256", ""),
                "annotation_hash": row.get("annotation_hash", "")}

    identity_reasons = []
    try:
        scope = build_evaluation_benchmark_scope(snapshot)
    except (TypeError, ValueError, OverflowError):
        scope = {}
    frozen = evaluation.get("benchmark_scope") or {}
    if not scope or evaluation.get('image_count') != scope.get('test_image_count') or any(scope.get(key) != frozen.get(key) for key in (
            "content_digest", "ground_truth_digest", "label_schema_digest", "test_image_count")):
        identity_reasons.append({"reason": "benchmark_snapshot_identity_missing_or_mismatched"})
    if frozen.get("binding_level") != "bundle_verified" or any(not _digest(frozen.get(key)) for key in (
            "scope_id", "evaluation_input_digest", "content_digest", "ground_truth_digest", "label_schema_digest")):
        identity_reasons.append({"reason": "executed_input_binding_missing"})
    task_ids = {str(version.get(key)) for key in ("task_id", "job_id", "training_job_id") if version.get(key)}
    if len(task_ids) != 1 or evaluation.get("task_id") not in task_ids:
        identity_reasons.append({"reason": "training_task_binding_missing_or_mismatched"})
    if not verified_model or evaluation.get("model_sha256") != verified_model.get("model_sha256"):
        identity_reasons.append({"reason": "verified_model_binding_missing_or_mismatched"})
    snapshot_id = snapshot.get("snapshot_id")
    if not _digest(snapshot_id) or evaluation.get("snapshot_id") != snapshot_id:
        identity_reasons.append({"reason": "snapshot_binding_missing_or_mismatched"})
    if (not _digest(evaluation.get("evaluation_id")) or not _digest(evaluation.get("model_sha256"))
            or not _digest(evaluation.get("evaluation_protocol_id"))
            or not evaluation.get("finished_at") or not evaluation.get("protocol")
            or evaluation.get("status") != "succeeded"
            or not _digest(evaluation.get("dataset_revision_id"))
            or evaluation.get("dataset_revision_id") != snapshot.get("dataset_revision_id")):
        identity_reasons.append({"reason": "evaluation_evidence_incomplete"})
    if incomplete:
        identity_reasons.append({"reason": "snapshot_membership_incomplete"})
    add("identity", "评测与冻结身份", "insufficient_evidence" if identity_reasons else "passed", identity_reasons,
        "只核验持久证据关联，不代表生产原图、模型字节或GT当前版本已重新核验。")

    sha_groups = defaultdict(list)
    for row in records:
        if _digest(row.get("content_sha256")):
            sha_groups[row["content_sha256"]].append(row)
    sha_complete = not incomplete and all(_digest(row.get("content_sha256")) for row in records)
    cross, within, conflicts = [], [], []
    for sha, rows in sha_groups.items():
        roles = set().union(*(memberships[str(row.get("image_id"))] for row in rows))
        detail = {"content_sha256": sha, "members": [public(row) for row in rows[:50]],
                  "member_count": len(rows), "roles": sorted(roles)}
        if len(roles) > 1:
            cross.append(detail)
        if any(sum(role in memberships[str(row.get("image_id"))] for row in rows) > 1 for role in roles):
            within.append(detail)
        hashes = {row.get("annotation_hash") for row in rows if _digest(row.get("annotation_hash"))}
        if len(hashes) > 1:
            conflicts.append(detail)
    def status(details, complete=True):
        return "risk" if details else "passed" if complete else "insufficient_evidence"
    add("cross_split_sha256", "Train / Val / Test 同图泄漏", status(cross, sha_complete), cross)
    add("within_split_sha256", "划分内部重复", status(within, sha_complete), within)
    add("same_sha_different_gt", "同图不同 GT", status(conflicts, sha_complete and all(
        _digest(row.get("annotation_hash")) for row in records)), conflicts)

    source_groups = defaultdict(list)
    for row in records:
        for key in ("group_id", "source_ref"):
            if row.get(key):
                source_groups[(key, str(row[key]))].append(row)
    sources = [{"relation": key[0], "members": [public(row) for row in rows[:50]], "member_count": len(rows)}
               for key, rows in source_groups.items()
               if len(set().union(*(memberships[str(row.get("image_id"))] for row in rows))) > 1]
    add("source_isolation", "同来源或事件跨划分", "risk" if sources else "insufficient_evidence", sources,
        "已有group/source关系只作风险线索；未记录摄像头、事件和时间不等于独立。")
    # A frozen derivative relation is strong evidence, not a dHash guess.
    derived_groups = defaultdict(list)
    for row in records:
        parent = str(row.get("derived_from_image_id") or "")
        if parent:
            derived_groups[parent].append(row)
    derived_cross = []
    for parent, rows in derived_groups.items():
        roles = set().union(*(memberships[str(row.get("image_id"))] for row in rows))
        if len(roles) > 1:
            derived_cross.append({"derived_from_image_id": parent,
                                  "members": [public(row) for row in rows[:50]],
                                  "member_count": len(rows), "roles": sorted(roles)})
    add("derived_relation", "原图/衍生图跨划分", "risk" if derived_cross else "insufficient_evidence",
        derived_cross, "只使用 Snapshot 冻结的 derived_from_image_id；缺失时不能推断独立。")
    # Confirmed near-duplicate groups only. dHash candidates are intentionally
    # not re-run here: current hashes must not stand in for frozen evidence.
    near_groups = defaultdict(list)
    near_checked = 0
    for row in records:
        group = str(row.get("near_duplicate_group_id") or "")
        if group:
            near_checked += 1
            near_groups[group].append(row)
    near_cross = []
    for group, rows in near_groups.items():
        roles = set().union(*(memberships[str(row.get("image_id"))] for row in rows))
        if len(roles) > 1:
            near_cross.append({"near_duplicate_group_id": group,
                               "members": [public(row) for row in rows[:50]],
                               "member_count": len(rows), "roles": sorted(roles)})
    if near_cross:
        near_status = "risk"
    elif near_checked and near_checked == len(records):
        near_status = "passed"
    elif near_checked:
        near_status = "insufficient_evidence"
    else:
        near_status = "not_checked"
    add("near_duplicate", "不同 SHA 的视觉近重复", near_status, near_cross, (
        f"已读取冻结 near_duplicate_group_id：{near_checked}/{len(records)} 张有确认分组。"
        "清洗 dHash 候选未被自动提升为正式关系，本请求不重算当前哈希冒充历史证据。"))
    # Frozen video task identity groups consecutive frames; frame_time_seconds is
    # only a display aid and is not used to claim event independence.
    video_groups = defaultdict(list)
    video_rows = 0
    for row in records:
        video_id = str(row.get("video_task_id") or "")
        if video_id:
            video_rows += 1
            video_groups[video_id].append(row)
    video_cross = []
    for video_id, rows in video_groups.items():
        roles = set().union(*(memberships[str(row.get("image_id"))] for row in rows))
        if len(roles) > 1:
            video_cross.append({"video_task_id": video_id,
                                "members": [public(row) for row in rows[:50]],
                                "member_count": len(rows), "roles": sorted(roles)})
    if video_cross:
        video_status = "risk"
    elif video_rows and video_rows == len(records):
        video_status = "passed"
    else:
        video_status = "insufficient_evidence"
    add("video_time", "视频连续帧及时间窗口", video_status, video_cross, (
        f"已读取冻结 video_task_id：{video_rows}/{len(records)} 张有抽帧来源。"
        "帧时间未在历史 Snapshot 冻结时，不用于宣称独立场景。"))

    gt_issues = [public(row) | {"reason": "unreviewed_or_missing_ground_truth"} for row in records
                 if "test" in memberships[str(row.get("image_id"))]
                 and (row.get("annotation_state") not in {"annotated", "confirmed_empty"}
                      or not _digest(row.get("annotation_hash")))]
    tests = [row for row in records if "test" in memberships[str(row.get("image_id"))]]
    add("ground_truth", "冻结 Test 正式 GT", status(gt_issues, bool(tests) and not incomplete), gt_issues,
        "confirmed_empty仅接受冻结的显式状态；空标注不自动视为负样本。")
    add("review_version", "GT 版本与人工审核", "insufficient_evidence", explanation=
        "annotation_hash可校验冻结内容；历史Snapshot未保存逐图annotation_version和完整人工审核回执，不能补造。")
    coverage = []
    for label in snapshot.get("label_schema", []):
        if not isinstance(label, Mapping):
            continue
        code = str(label.get("code") or "")
        count = sum(code in (row.get("labels") or []) for row in tests)
        coverage.append({"class_id": label.get("class_id"), "label": code, "image_count": count,
                         "status": "covered" if count else "not_covered"})
    return {"schema_version": 1, "evaluation_id": evaluation.get("evaluation_id", ""),
            "snapshot_id": snapshot_id or "", "checks": checks, "coverage": coverage,
            "read_only": True, "production_verification": "NOT VERIFIED"}


def append_historical_test_independence(analysis: dict, snapshot: Mapping, usage_index,
                                        project_id: str, algorithm_id: str, *, offset=0, limit=20,
                                        parent_task_ids=()):
    """Annotate an existing report without changing its original metrics.

    A positive exposure is a risk; incomplete historical coverage is not a
    passing independent-Test certificate. Quick inference never calls this.
    """
    test_ids = set(str(value) for value in (snapshot.get('ids') or {}).get('test',
                   snapshot.get('test_image_ids') or []))
    rows = [dict(row, id=str(row.get('image_id') or '')) for row in snapshot.get('images') or []
            if isinstance(row, Mapping) and (row.get('role') == 'test' or str(row.get('image_id')) in test_ids)]
    facts = (usage_index.query_filter(project_id, algorithm_id, rows, parent_task_ids=parent_task_ids,
                                     role='test') if rows else {'coverage': 'unknown', 'by_image_id': {}})
    conflicts = [
        {'image_id': image_id, 'reason': 'historical_train_or_validation_exposure'}
        for image_id, value in facts['by_image_id'].items() if value.get('excluded')
    ]
    unresolved = [
        {'image_id': image_id, 'reason': 'historical_coverage_unknown'}
        for image_id, value in facts['by_image_id'].items() if value.get('state') == 'unknown'
    ]
    status = ('risk' if conflicts else 'insufficient_evidence' if
              not rows or unresolved or facts['coverage'] != 'complete' else 'passed')
    issues = conflicts + unresolved
    analysis['checks'].append({
        'code': 'historical_test_independence', 'title': '跨训练任务独立 Test 隔离',
        'status': status, 'count': len(issues), 'details': issues[max(0, offset):max(0, offset) + max(1, limit)],
        'offset': offset, 'limit': limit,
        'coverage': facts['coverage'],
        'reason_counts': {'historical_train_or_validation_exposure': len(conflicts),
                          'historical_coverage_unknown': len(unresolved)},
        'explanation': '按冻结图片身份和历史 Train/Val 证据检查；旧历史未完整核实不代表已通过。原始评测指标不改写。',
    })
    return analysis
