"""Read-only reference evidence for the existing conversion catalog Owner."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .compute_platform_catalog import conversion_templates, local_chip_key
from .algorithm_history_evidence import (
    iter_history_payloads,
    open_history_repository,
    require_revision_token,
)
from .algorithm_repository import AlgorithmRepositoryError
from .errors import PlatformError
from .task_runtime.artifacts import ArtifactStore


_SDK_CHIP_FIELDS=("sdk_chip_code","chip_code","chip","sdk_code","remote_chip_code","chipCode","soc_version")

def _json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _object(path):
    try:value=_json(path)
    except json.JSONDecodeError as error:raise ValueError("引用JSON损坏："+str(path)+" "+str(error)) from error
    if not isinstance(value,dict): raise ValueError("引用对象格式非法："+str(path))
    return value


def _rows(path, query):
    if not path.exists(): return
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        db.row_factory=sqlite3.Row
        for row in db.execute(query): yield dict(row)


def _nodes(value):
    # Identity belongs to one record/contract scope, never the union of sibling versions.
    pending=[(value,"","","")]
    while pending:
        node,target,chip,vendor=pending.pop()
        if isinstance(node,list):
            pending.extend((item,target,chip,vendor) for item in node)
        elif isinstance(node,dict):
            target=str(node.get("target") or node.get("target_kind") or target)
            contracts=[node]+[node[k] for k in ("params","metadata","conversion_params","conversion_contract") if isinstance(node.get(k),dict)]
            chips={c.get("local_chip_id") for c in contracts if c.get("local_chip_id")}
            vendors={c.get("local_vendor_id") for c in contracts if c.get("local_vendor_id")}
            if len(chips)>1 or len(vendors)>1: raise ValueError("同一引用合同本地身份冲突")
            chip=next(iter(chips),chip);vendor=next(iter(vendors),vendor)
            yield node,target,chip,vendor
            pending.extend((item,target,chip,vendor) for item in node.values() if isinstance(item,(dict,list)))


def _durable_contract_complete(payload, catalog):
    """Verify one consistent identity across the existing Task contract snapshots."""
    adapters={t["id"]:t["adapter"] for t in conversion_templates()}
    targets={adapter for adapter in adapters.values() if adapter}
    vendors={v["id"]:v for v in catalog["vendors"]}
    chips={c["id"]:c for c in catalog["chips"]}
    identities={"local_chip_id":set(),"local_vendor_id":set(),"sdk":set(),"target":set()};complete_scope=False
    # Reuse the same inherited identity scopes as the reference matcher.
    for node,target,chip_id,vendor_id in _nodes(payload):
        complete_scope=complete_scope or bool(chip_id or (target in targets and any(node.get(k) for k in _SDK_CHIP_FIELDS)))
        for key,value in (("target",target),("local_chip_id",chip_id),("local_vendor_id",vendor_id)):
            if value:
                if not isinstance(value,str):raise ValueError("TASK_CONTRACT_INVALID: "+key)
                identities[key].add(value)
        for key in _SDK_CHIP_FIELDS:
            value=node.get(key)
            if value:
                if not isinstance(value,str):raise ValueError("TASK_CONTRACT_INVALID: "+key)
                identities["sdk"].add(local_chip_key(value))
    if any(len(values)>1 for values in identities.values()):raise ValueError("TASK_CONTRACT_IDENTITY_CONFLICT: snapshots")
    chip_id=next(iter(identities["local_chip_id"]),None);vendor_id=next(iter(identities["local_vendor_id"]),None)
    target=next(iter(identities["target"]),None);codes=identities["sdk"]
    chip=chips.get(chip_id);vendor=vendors.get(vendor_id or (chip or {}).get("vendor_id"))
    if (chip_id and chip is None) or (vendor_id and vendor is None):raise ValueError("TASK_CONTRACT_UNKNOWN_LOCAL_ID")
    if chip and vendor_id and chip["vendor_id"]!=vendor_id:raise ValueError("TASK_CONTRACT_IDENTITY_CONFLICT: vendor")
    if chip and codes and codes!={local_chip_key(chip.get("sdk_code"))}:raise ValueError("TASK_CONTRACT_IDENTITY_CONFLICT: SDK chip")
    if vendor and target and adapters.get(vendor.get("template_id"))!=target:raise ValueError("TASK_CONTRACT_IDENTITY_CONFLICT: adapter")
    return complete_scope and bool(target in targets and (chip_id or codes))


_JOB_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_NAMESPACES = ("deployment", "deploy")


def _contract_identity(value):
    values = {"target": set(), "local_chip_id": set(), "local_vendor_id": set(), "sdk": set()}
    for node, target, chip_id, vendor_id in _nodes(value):
        if target:
            values["target"].add(target)
        if chip_id:
            values["local_chip_id"].add(chip_id)
        if vendor_id:
            values["local_vendor_id"].add(vendor_id)
        for key in _SDK_CHIP_FIELDS:
            if node.get(key):
                values["sdk"].add(local_chip_key(node.get(key)))
    return values


def _path_belongs_to_job(raw, project, job_id):
    """Path containment that also survives a supported data-root relocation."""
    if not isinstance(raw, str) or not raw.strip():
        return False
    value = Path(raw)
    parts = value.parts
    if not parts or ".." in parts:
        return False
    for namespace in _NAMESPACES:
        marker = ("projects", project, namespace, "jobs", job_id)
        for index in range(0, len(parts) - len(marker)):
            if parts[index:index + len(marker)] == marker and index + len(marker) < len(parts):
                return True
    return False


def _job_relative(raw, project, job_id):
    if not _path_belongs_to_job(raw, project, job_id):
        return None
    parts = Path(raw).parts
    for namespace in _NAMESPACES:
        marker = ("projects", project, namespace, "jobs", job_id)
        for index in range(0, len(parts) - len(marker)):
            if parts[index:index + len(marker)] == marker:
                return tuple(parts[index + len(marker):])
    return None


def _job_algorithm_version(value):
    sources = []
    for key in ("source_trace", "source_meta"):
        node = value.get(key)
        if isinstance(node, dict):
            sources.append((node.get("algorithm_id"), node.get("version_id")))
    sources.append((value.get("algorithm_id"), value.get("version_id")))
    source_id = value.get("source_id")
    if isinstance(source_id, str):
        trace = value.get("source_trace")
        if isinstance(trace, dict) and trace.get("source_id"):
            source_id = trace.get("source_id")
        parts = source_id.split("::")
        if len(parts) == 3 and parts[0] == "version":
            sources.append((parts[1], parts[2]))
    found = {}
    for algorithm, version in sources:
        algorithm = str(algorithm or "").strip()
        version = str(version or "").strip()
        if algorithm:
            found.setdefault("algorithm_id", set()).add(algorithm)
        if version:
            found.setdefault("version_id", set()).add(version)
    for key, values in found.items():
        if len(values) > 1:
            raise ValueError("NUMERIC_PARENT_IDENTITY_CONFLICT: " + key)
    return {key: next(iter(values)) for key, values in found.items()}


def _numeric_verification_evidence(root, row, payload, catalog):
    """Resolve the immutable request evidence for one numeric-verification child task."""
    task_id = str(row["task_id"])
    project = str(row["project_id"])
    raw = payload.get("verification_dir")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("NUMERIC_VERIFICATION_PATH_INVALID: missing verification_dir " + task_id)
    parts = Path(raw).parts
    if (
        len(parts) < 5
        or parts[-5:-2] not in (("projects", project, "deployment"), ("projects", project, "deploy"))
        or parts[-2] != "numeric-validations"
        or parts[-1] != task_id
    ):
        raise ValueError("NUMERIC_VERIFICATION_PATH_INVALID: " + task_id + " " + raw)
    requested_namespace = parts[-3]
    projects = (root / "projects").resolve()
    project_root = (projects / project).resolve()
    if projects not in project_root.parents:
        raise ValueError("NUMERIC_VERIFICATION_PATH_INVALID: " + project_root.as_posix())
    candidates = []
    for namespace in dict.fromkeys((requested_namespace, *[n for n in _NAMESPACES if n != requested_namespace])):
        directory = root / "projects" / project / namespace / "numeric-validations" / task_id
        resolved = directory.resolve()
        if project_root not in resolved.parents:
            raise ValueError("NUMERIC_VERIFICATION_PATH_INVALID: " + str(directory))
        request_path = directory / "request.json"
        if request_path.is_file():
            candidates.append((directory, request_path, _object(request_path)))
    if not candidates:
        raise ValueError("NUMERIC_VERIFICATION_EVIDENCE_MISSING: " + task_id)
    if len(candidates) > 1 and any(item[2] != candidates[0][2] for item in candidates[1:]):
        raise ValueError("NUMERIC_VERIFICATION_EVIDENCE_CONFLICT: " + task_id)
    directory, request_path, receipt = candidates[0]
    if (
        str(receipt.get("id") or "") != task_id
        or str(receipt.get("project_id") or "") != project
        or str(receipt.get("conversion_job_id") or "") != str(payload.get("conversion_job_id") or "")
    ):
        raise ValueError("NUMERIC_VERIFICATION_EVIDENCE_IDENTITY_MISMATCH: " + task_id)
    return directory, receipt


def _numeric_verification_parent(root, row, payload, catalog):
    """Bind a numeric-verification child to its authoritative conversion job record."""
    task_id = str(row["task_id"])
    project = str(row["project_id"])
    job_id = payload.get("conversion_job_id")
    if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
        raise ValueError("NUMERIC_PARENT_JOB_ID_INVALID: " + task_id + " " + str(job_id or ""))
    projects = (root / "projects").resolve()
    project_root = (projects / project).resolve()
    if projects not in project_root.parents:
        raise ValueError("NUMERIC_PARENT_PATH_INVALID: " + project_root.as_posix())
    candidates = []
    for namespace in _NAMESPACES:
        directory = root / "projects" / project / namespace / "jobs" / job_id
        path = directory / "job.json"
        if not path.is_file():
            continue
        if project_root not in path.resolve().parents:
            raise ValueError("NUMERIC_PARENT_PATH_INVALID: " + str(path))
        value = _object(path)
        if str(value.get("id") or "") != job_id or str(value.get("project_id") or "") != project:
            raise ValueError("NUMERIC_PARENT_IDENTITY_MISMATCH: " + task_id + " " + str(path))
        if not _durable_contract_complete(value, catalog):
            raise ValueError("NUMERIC_PARENT_CONTRACT_INCOMPLETE: " + task_id + " " + str(path))
        candidates.append((directory, path, value))
    if not candidates:
        raise ValueError("NUMERIC_PARENT_MISSING: " + task_id + " " + job_id)
    if len(candidates) > 1 and any(item[2] != candidates[0][2] for item in candidates[1:]):
        raise ValueError("NUMERIC_PARENT_RECORD_CONFLICT: " + task_id + " " + job_id)
    parent_dir, parent_path, parent = candidates[0]
    directory, receipt = _numeric_verification_evidence(root, row, payload, catalog)
    # The child payload may carry algorithm/version from a version reservation;
    # historical payloads omitted them. Existing fields must match the parent.
    parent_identity = _job_algorithm_version(parent)
    child_identity = {
        key: str(payload.get(key) or "").strip()
        for key in ("algorithm_id", "version_id")
        if str(payload.get(key) or "").strip()
    }
    for key, value in child_identity.items():
        expected = parent_identity.get(key)
        if not expected or expected != value:
            raise ValueError("NUMERIC_PARENT_IDENTITY_CONFLICT: " + task_id + " " + key)
    for key, value in parent_identity.items():
        if key in child_identity and child_identity[key] != value:
            raise ValueError("NUMERIC_PARENT_IDENTITY_CONFLICT: " + task_id + " " + key)
    for key in ("algorithm_id", "version_id"):
        receipt_value = str(receipt.get(key) or "").strip()
        if receipt_value and parent_identity.get(key) != receipt_value:
            raise ValueError("NUMERIC_EVIDENCE_PARENT_CONFLICT: " + task_id + " " + key)
    # Immutable request evidence must belong to the same parent job/project,
    # and any paths it froze must remain inside that parent job directory.
    parent_source = parent.get("source_path")
    receipt_source = receipt.get("source_path")
    if parent_source and receipt_source:
        if _job_relative(receipt_source, project, job_id) != _job_relative(parent_source, project, job_id):
            raise ValueError("NUMERIC_EVIDENCE_PARENT_CONFLICT: " + task_id + " source_path")
    for field in ("source_path", "onnx_path", "bmodel_path"):
        raw = receipt.get(field)
        if raw and not _path_belongs_to_job(raw, project, job_id):
            raise ValueError("NUMERIC_EVIDENCE_PATH_INVALID: " + task_id + " " + field)
    parent_trace = parent.get("source_trace") if isinstance(parent.get("source_trace"), dict) else {}
    parent_source_sha = str(parent_trace.get("sha256") or "").strip().lower()
    receipt_source_sha = str(receipt.get("source_sha256") or "").strip().lower()
    if parent_source_sha and receipt_source_sha and parent_source_sha != receipt_source_sha:
        raise ValueError("NUMERIC_EVIDENCE_PARENT_CONFLICT: " + task_id + " source_sha256")
    outputs = parent.get("outputs") if isinstance(parent.get("outputs"), list) else []
    for suffix, path_field, sha_field in (
        (".onnx", "onnx_path", "onnx_sha256"),
        (".bmodel", "bmodel_path", "bmodel_sha256"),
    ):
        receipt_path = receipt.get(path_field)
        if receipt_path:
            receipt_rel = _job_relative(receipt_path, project, job_id)
            rows = [
                row for row in outputs
                if isinstance(row, dict)
                and (
                    str(row.get("name") or "").lower().endswith(suffix)
                    or str(row.get("path") or "").lower().endswith(suffix)
                )
            ]
            if rows:
                expected_rels = {
                    _job_relative(str(row.get("path") or ""), project, job_id)
                    for row in rows if row.get("path")
                }
                if expected_rels and receipt_rel not in expected_rels:
                    raise ValueError("NUMERIC_EVIDENCE_PARENT_CONFLICT: " + task_id + " " + path_field)
                expected_shas = {
                    str(row.get("sha256") or "").strip().lower()
                    for row in rows if str(row.get("sha256") or "").strip()
                }
                receipt_sha = str(receipt.get(sha_field) or "").strip().lower()
                if expected_shas and receipt_sha and receipt_sha not in expected_shas:
                    raise ValueError("NUMERIC_EVIDENCE_PARENT_CONFLICT: " + task_id + " " + sha_field)
    if receipt.get("project_id") != project or receipt.get("conversion_job_id") != job_id:
        raise ValueError("NUMERIC_EVIDENCE_IDENTITY_MISMATCH: " + task_id)
    # If a historical child carries chip identity fields, they must describe
    # the same parent contract instead of silently mixing two records.
    child_has_contract = any(
        node.get(key)
        for node, _target, _chip, _vendor in _nodes(payload)
        for key in ("target", "target_kind", "local_chip_id", "local_vendor_id", *_SDK_CHIP_FIELDS)
    )
    if child_has_contract:
        if not _durable_contract_complete(payload, catalog):
            raise ValueError("NUMERIC_CHILD_CONTRACT_INCOMPLETE: " + task_id)
        parent_values = _contract_identity(parent)
        child_values = _contract_identity(payload)
        for key, values in child_values.items():
            expected = parent_values.get(key) or set()
            if values and (not expected or not values.issubset(expected)):
                raise ValueError("NUMERIC_CHILD_PARENT_CONFLICT: " + task_id + " " + key)
    return parent, parent_path


def _durable_job(root, row, payload, catalog, diagnostics):
    raw=str(payload["job_dir"])
    parts=Path(raw).parts
    project=str(row["project_id"])
    if len(parts)<5 or parts[-5:-2] not in (("projects",project,"deployment"),("projects",project,"deploy")) or parts[-2]!="jobs" or parts[-1] in {".",".."}:
        raise ValueError("TASK_JOB_PATH_INVALID: "+row["task_id"]+" "+raw)
    job_id=parts[-1]
    namespace=parts[-3]
    primary=root/"projects"/project/namespace/"jobs"/job_id/"job.json"
    alternate=root/"projects"/project/("deploy" if namespace=="deployment" else "deployment")/"jobs"/job_id/"job.json"
    projects=(root/"projects").resolve();project_root=(projects/project).resolve()
    if projects not in project_root.parents:raise ValueError("TASK_JOB_PATH_INVALID: "+str(project_root))
    for path in (primary,alternate):
        if project_root not in path.resolve().parents:raise ValueError("TASK_JOB_PATH_INVALID: "+str(path))
        try:value=_object(path)
        except FileNotFoundError:
            continue
        relocated=path!=primary or Path(raw).resolve()!=primary.parent.resolve()
        if (value.get("project_id") and str(value["project_id"])!=project) or (value.get("id") and str(value["id"])!=job_id) or (relocated and str(value.get("id") or "")!=job_id):
            raise ValueError("TASK_JOB_IDENTITY_MISMATCH: "+row["task_id"]+" "+str(path))
        if relocated:
            if not _durable_contract_complete(value,catalog):raise ValueError("TASK_JOB_MIGRATION_CONTRACT_INCOMPLETE: "+str(path))
            if len(diagnostics)<50:diagnostics.append({"code":"TASK_JOB_PATH_MIGRATED","task_id":row["task_id"],"original_path":raw,"resolved_path":str(path)})
        return value
    if not _durable_contract_complete(payload,catalog):
        raise ValueError("TASK_JOB_MISSING_CONTRACT_INCOMPLETE: "+row["task_id"]+" "+str(primary))
    if len(diagnostics)<50:diagnostics.append({"code":"TASK_JOB_MISSING_CONTRACT_RECOVERED","task_id":row["task_id"],"original_path":raw,"source":"DURABLE_TASK_PAYLOAD"})
    return {}


def catalog_references(data_dir, catalog, entity, record):
    """All statuses and rows are checked; corruption never means no reference."""
    root=Path(data_dir)
    chips=[record] if entity=="chips" else [c for c in catalog["chips"] if c["vendor_id"]==record["id"]]
    vendors={v["id"]:v for v in catalog["vendors"]}
    adapters={t["id"]:t["adapter"] for t in conversion_templates()}
    sdk_identities={(adapters.get(vendors.get(c["vendor_id"],{}).get("template_id")),local_chip_key(c.get("sdk_code"))) for c in chips if c.get("sdk_code")}
    references=[];count=0;diagnostics=[]
    def add(kind,identity):
        nonlocal count
        count+=1
        if len(references)<50: references.append({"type":kind,"id":str(identity)})
    def matches(value):
        if not isinstance(value,(dict,list)): raise ValueError("引用JSON必须为对象或数组")
        for node,target,local_chip,local_vendor in _nodes(value):
            if entity=="vendors" and local_vendor:
                if local_vendor==record["id"]: return True
                continue
            if local_chip:
                if any(c["id"]==local_chip for c in chips): return True
                continue
            if local_vendor and entity=="chips" and record["vendor_id"]!=local_vendor: continue
            if entity=="chips" and local_vendor==record["vendor_id"] and record["id"] in (node.get("chip_mappings") or {}): return True
            code=next((node.get(k) for k in _SDK_CHIP_FIELDS if node.get(k)),None)
            if code and (target,local_chip_key(code)) in sdk_identities: return True
        return False
    try:
        if entity=="vendors":
            for chip in chips: add("CHILD_CHIP",chip["id"])
        for row in _rows(root/"model_artifacts"/"artifacts.sqlite3","SELECT artifact_id,target,chip_code,metadata_json FROM model_artifacts"):
            row["metadata"]=json.loads(row.pop("metadata_json") or "{}")
            if not isinstance(row["metadata"],dict): raise ValueError("模型资产Metadata格式损坏："+row["artifact_id"])
            if matches(row): add("MODEL_ARTIFACT",row["artifact_id"])
        for pattern in ("*/deployment/jobs/*/job.json","*/deploy/jobs/*/job.json"):
            for path in (root/"projects").glob(pattern):
                if matches(_object(path)): add("CONVERSION_JOB",str(path.relative_to(root)))
        tasks=root/"task_runtime"/"tasks.sqlite3"
        store=None
        for row in _rows(tasks,"SELECT task_id,project_id,payload_ref FROM tasks WHERE kind='MODEL_CONVERSION'"):
            if store is None: store=ArtifactStore(root/"task_runtime"/"artifacts")
            path=store.artifact_path(row["task_id"],row["payload_ref"])
            if not path.is_file(): raise ValueError("转换任务payload缺失："+row["task_id"])
            payload=_object(path)
            if str(payload.get("execution_mode") or "").strip().lower()=="numeric_verification":
                parent,_parent_path=_numeric_verification_parent(root,row,payload,catalog)
                if matches(parent): add("DURABLE_CONVERSION_TASK",row["task_id"])
                continue
            remote=payload.get("remote_execution") or {}
            if not isinstance(remote,dict): raise ValueError("转换任务remote_execution格式损坏："+row["task_id"])
            conversion=remote.get("conversion") or {}
            if not isinstance(conversion,dict): raise ValueError("转换任务conversion格式损坏："+row["task_id"])
            if not payload.get("job_dir") and not _durable_contract_complete(payload,catalog):
                raise ValueError("TASK_CONTRACT_INCOMPLETE: "+row["task_id"])
            referenced=matches(payload)
            if payload.get("job_dir"):
                referenced=matches(_durable_job(root,row,payload,catalog,diagnostics)) or referenced
            if referenced: add("DURABLE_CONVERSION_TASK",row["task_id"])
        for project in (root/"projects").iterdir() if (root/"projects").exists() else ():
            if not project.is_dir(): continue
            db=project/"algorithms.sqlite3"
            # The reference evidence comes from the authoritative provider. It
            # raises when another provider owns the project (or the catalog
            # cannot be read) instead of checking a stale SQLite file and then
            # reporting "no reference".
            repository=open_history_repository(db)
            if repository.provider_name!="sqlite" or db.exists():
                # A paged scan is only evidence if the authoritative history did
                # not change while it ran: otherwise a deleted reference could
                # disappear between pages and be reported as "no reference".
                # A missing revision cannot prove stability, so it is treated as
                # incomplete evidence instead of a None==None "match".
                before=require_revision_token(repository)
                for _kind,record_id,payload in iter_history_payloads(repository):
                    if matches(payload): add("ALGORITHM_VERSION",record_id)
                if require_revision_token(repository)!=before:
                    raise AlgorithmRepositoryError(
                        "ALGORITHM_HISTORY_CHANGED_DURING_SCAN",
                        "algorithm history changed while the reference scan ran",
                        detail="project="+project.name,
                    )
            legacy=project/"algorithms.json"
            if legacy.exists() and matches(_json(legacy)): add("LEGACY_ALGORITHM",str(legacy.relative_to(root)))
        publications=root/"external_algorithm_publish"/"publications.sqlite3"
        for row in _rows(publications,"SELECT artifact_id,target,chip_code FROM external_model_artifacts"):
            if matches(row): add("EXTERNAL_PUBLICATION",row["artifact_id"])
        # New publication mappings refer to the same ModelArtifact identities.
        for row in _rows(publications,"SELECT mapping_id,synced_payload_json,remote_chip_code FROM external_artifact_publications"):
            receipt=json.loads(row["synced_payload_json"] or "{}")
            code=local_chip_key(row.get("remote_chip_code") or receipt.get("chipCode"))
            if matches(receipt) or (code and any(sdk==code for _,sdk in sdk_identities)):
                add("EXTERNAL_WEIGHT_MAPPING",row["mapping_id"])
        config=root/"external_algorithm_publish"/"config.json"
        if config.exists():
            value=_object(config)
            if matches(value): add("BUSINESS_CONFIGURATION",str(config.relative_to(root)))
            for target,mapping in value.get("target_mappings",{}).items():
                codes=list((mapping.get("chip_mappings") or {}).keys())+[mapping.get("chip_code")]
                if any((target,local_chip_key(code)) in sdk_identities for code in codes if code): add("EXTERNAL_CHIP_BINDING",target)
    except (OSError,ValueError,TypeError,sqlite3.Error,AlgorithmRepositoryError) as error:
        detail=(f"{error.code}: {error}" if isinstance(error,AlgorithmRepositoryError) else str(error))
        raise PlatformError("CATALOG_REFERENCE_CHECK_FAILED","无法完整核验历史引用，禁止物理删除或改挂",detail,"请修复引用证据后重试；可以停用以保留历史。",409) from error
    return {"check_status":"RECOVERED" if diagnostics else "VERIFIED","diagnostics":diagnostics,"can_delete":count==0,"reference_count":count,"references":references,"references_truncated":count>len(references),
            "solution":"已有业务引用，只能停用；不会删除历史数据。" if count else "未发现业务引用，可确认物理删除。"}
