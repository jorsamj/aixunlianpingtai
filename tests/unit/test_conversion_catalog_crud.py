import json
import sqlite3
import uuid
import pytest
from platform_core.model_artifacts import ModelArtifactRepository
from platform_core.errors import PlatformError


def mutate(repo,entity,action,record=None,identity="",**extra):
    return repo.mutate_conversion_catalog({"operation_id":str(uuid.uuid4()),"expected_revision":repo.conversion_catalog()["revision"],
        "entity":entity,"action":action,"id":identity,"record":record or {},**extra})


def seed(repo):
    vendor=mutate(repo,"vendors","create",{"name":"算能","template_id":"tpu-mlir"})["item"]
    chip=mutate(repo,"chips","create",{"name":"BM1684X","vendor_id":vendor["id"]})["item"]
    return vendor,chip


def test_vendor_and_chip_crud_keep_stable_identity_and_persist(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    assert vendor["id"].startswith("vendor-") and chip["id"].startswith("chip-")
    assert chip["sdk_code"]=="bm1684x" and chip["constraint_id"]=="sophon-fp16-verified"
    changed=mutate(repo,"vendors","update",{"name":"新显示名"},vendor["id"])["item"]
    assert changed["id"]==vendor["id"] and changed["template_id"]=="tpu-mlir"
    mutate(repo,"chips","disable",identity=chip["id"])
    assert not ModelArtifactRepository(tmp_path).conversion_catalog()["chips"][0]["enabled"]
    mutate(repo,"chips","enable",identity=chip["id"])
    with pytest.raises(PlatformError) as error: mutate(repo,"chips","delete",identity=chip["id"])
    assert error.value.code=="CATALOG_DELETE_CONFIRMATION_REQUIRED"
    with pytest.raises(PlatformError) as error: mutate(repo,"vendors","delete",identity=vendor["id"],confirm_delete=True)
    assert error.value.code=="CATALOG_REFERENCED"
    mutate(repo,"chips","delete",identity=chip["id"],confirm_delete=True)
    mutate(repo,"vendors","delete",identity=vendor["id"],confirm_delete=True)
    assert repo.conversion_catalog()["vendors"]==repo.conversion_catalog()["chips"]==[]


def test_idempotency_revision_conflict_and_hidden_rows_are_atomic(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    body={"operation_id":"retry-op","expected_revision":2,"entity":"chips","action":"update","id":chip["id"],"record":{"name":"new name"}}
    first=repo.mutate_conversion_catalog(body);second=repo.mutate_conversion_catalog(body)
    assert second["replayed"] and second["revision"]==first["revision"]==3
    assert len(repo.conversion_catalog()["vendors"])==len(repo.conversion_catalog()["chips"])==1
    with pytest.raises(PlatformError) as error: repo.mutate_conversion_catalog({**body,"record":{"name":"changed request"}})
    assert error.value.code=="CATALOG_OPERATION_CONFLICT"
    with pytest.raises(PlatformError) as error: repo.mutate_conversion_catalog({**body,"operation_id":"stale-op"})
    assert error.value.code=="CATALOG_REVISION_CONFLICT"
    audit=repo.conversion_catalog_operation("retry-op")
    assert audit["before"]["name"]=="BM1684X" and audit["after"]["name"]=="new name"
    assert repo.conversion_catalog()["revision"]==3


@pytest.mark.parametrize("record",[{"name":"算能","template_id":"rknn"},{"name":" 算能 ","template_id":"tpu-mlir"}])
def test_duplicate_vendor_name_is_rejected_without_changing_catalog(tmp_path,record):
    repo=ModelArtifactRepository(tmp_path);seed(repo);before=repo.conversion_catalog()
    with pytest.raises(PlatformError) as error: mutate(repo,"vendors","create",record)
    assert error.value.code=="CATALOG_DUPLICATE_NAME" and repo.conversion_catalog()==before


@pytest.mark.parametrize("source",["job","durable_task","artifact","mapping","publication","version"])
def test_referenced_chip_cannot_be_physically_deleted_or_rebound(tmp_path,source):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    payload={"params":{"local_vendor_id":vendor["id"],"local_chip_id":chip["id"],"chip":"bm1684x"},"target":"sophon"}
    if source=="job":
        path=tmp_path/"projects"/"p"/"deployment"/"jobs"/"job-1"/"job.json";path.parent.mkdir(parents=True);path.write_text(json.dumps(payload))
    elif source=="durable_task":
        from platform_core.task_runtime.repository import TaskRepository
        from platform_core.task_runtime.models import TaskRecord,TaskKind
        from platform_core.task_runtime.artifacts import ArtifactStore
        tasks=TaskRepository(tmp_path/"task_runtime"/"tasks.sqlite3")
        store=ArtifactStore(tmp_path/"task_runtime"/"artifacts");store.atomic_write_json("t","request.json",payload)
        tasks.create(TaskRecord.new("t","p",TaskKind.MODEL_CONVERSION,"request.json","conversion"),artifacts=store)
    elif source=="artifact":
        from platform_core.algorithm_sql_store import AlgorithmSqlStore
        AlgorithmSqlStore(tmp_path/"projects"/"p"/"algorithms.json").ensure_ready()
        repo.upsert({"artifact_id":"artifact-1","project_id":"p","algorithm_id":"a","version_id":"v","target":"sophon","artifact_kind":"converted",
            "file_name":"x.bmodel","source_path":"/isolated/x.bmodel","sha256":"a"*64,"size_bytes":12,"metadata":payload["params"]})
    elif source=="mapping":
        path=tmp_path/"external_algorithm_publish"/"config.json";path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"target_mappings":{"sophon":{"chip_mappings":{"BM1684X":"external-id"}}}}))
    elif source=="publication":
        from platform_core.external_algorithm_publish import ExternalPublicationRepository
        publications=ExternalPublicationRepository(tmp_path)
        with sqlite3.connect(publications.db_path) as db:
            db.execute("INSERT INTO external_model_artifacts (artifact_id,publication_key,project_id,algorithm_id,version_id,target,file_name,source_path,source_sha256,size_bytes,chip_code,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("old","pub","p","a","v","sophon","x.bmodel","/isolated/x.bmodel","a"*64,12,"BM1684X","old","old"))
    else:
        path=tmp_path/"projects"/"p"/"algorithms.json";path.parent.mkdir(parents=True);path.write_text(json.dumps([{"versions":[{"conversion_params":payload["params"]}]}]))
    before=repo.conversion_catalog();refs=repo.conversion_catalog_references("chips",chip["id"])
    assert refs["references"] and not refs["can_delete"]
    for action,record in [("delete",{}),("update",{"sdk_code":"bm1688"})]:
        with pytest.raises(PlatformError) as error: mutate(repo,"chips",action,record,chip["id"],confirm_delete=True)
        assert error.value.code=="CATALOG_REFERENCED"
    assert repo.conversion_catalog()==before
    mutate(repo,"chips","disable",identity=chip["id"])


def test_corrupt_reference_evidence_fails_closed(tmp_path):
    repo=ModelArtifactRepository(tmp_path);_,chip=seed(repo)
    path=tmp_path/"projects"/"p"/"deploy"/"jobs"/"broken"/"job.json";path.parent.mkdir(parents=True);path.write_text("{broken")
    with pytest.raises(PlatformError) as error: mutate(repo,"chips","delete",identity=chip["id"],confirm_delete=True)
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"


def test_server_search_filters_pagination_and_counts_are_real(tmp_path):
    from platform_core.compute_platform_catalog import conversion_catalog_records
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    for i in range(12):mutate(repo,"vendors","create",{"name":f"Other {i:02}","template_id":"cambricon","enabled":i%2==0})
    page=conversion_catalog_records(repo.conversion_catalog(),entity="vendors",query="Other",page=2,page_size=5)
    assert page["total"]==12 and len(page["items"])==5 and page["page"]==2
    filtered=conversion_catalog_records(repo.conversion_catalog(),entity="vendors",template_id="cambricon",enabled="true")
    assert filtered["total"]==6
    chips=conversion_catalog_records(repo.conversion_catalog(),entity="chips",vendor_id=vendor["id"])
    assert chips["items"][0]["id"]==chip["id"]
    vendors=conversion_catalog_records(repo.conversion_catalog(),entity="vendors",query="算能")
    assert vendors["items"][0]["chip_count"]==vendors["items"][0]["enabled_chip_count"]==1


def test_external_binding_save_serializes_with_catalog_delete_without_membership_gate(tmp_path):
    from contextlib import contextmanager
    from filelock import FileLock,Timeout
    from platform_core.external_algorithm_publish import ExternalPublicationRepository,ExternalPublishConfigPayload
    repository=ExternalPublicationRepository(tmp_path)
    class CheckOriginalWriteLock:
        def __enter__(self):
            with pytest.raises(Timeout):FileLock(str(tmp_path/"model_artifacts"/".conversion-catalog.lock")).acquire(timeout=0)
        def __exit__(self,*args):return False
    repository.lock=CheckOriginalWriteLock()
    saved=repository.save_config(ExternalPublishConfigPayload(target_mappings={"sophon":{"compute_platform_id":"parent","chip_mappings":{"BM1684X":"child"}}}))
    assert saved["target_mappings"]["sophon"]["chip_mappings"]["BM1684X"]=="child"


def test_automatic_record_identities_and_trusted_aliases_belong_to_backend(tmp_path):
    repo=ModelArtifactRepository(tmp_path)
    vendor=mutate(repo,"vendors","create",{"name":"SDK vendor","template_id":"tpu-mlir"})["item"]
    ids=set()
    for name,expected in [("bm-1684x","bm1684x"),("BM1688","bm1688"),("定制BM1684X","")]:
        chip=mutate(repo,"chips","create",{"name":name,"vendor_id":vendor["id"]})["item"]
        uuid.UUID(chip["id"].removeprefix("chip-"));ids.add(chip["id"])
        assert chip["sdk_code"]==expected
    other=mutate(repo,"vendors","create",{"name":"other","template_id":"rknn"})["item"]
    unknown=mutate(repo,"chips","create",{"name":"BM1684X","vendor_id":other["id"]})["item"]
    assert unknown["sdk_code"]==unknown["constraint_id"]=="" and len(ids)==3


def test_duplicate_chip_code_name_and_invalid_association_preserve_original(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo);original=repo.conversion_catalog()
    for record in [{"name":"BM1684X","vendor_id":vendor["id"]},{"name":"Different","code":chip["code"],"vendor_id":vendor["id"]},
                   {"name":"Different","vendor_id":"missing"}]:
        with pytest.raises(PlatformError): mutate(repo,"chips","create",record)
        assert repo.conversion_catalog()==original
    with pytest.raises(PlatformError) as error: mutate(repo,"chips","update",{"id":"changed"},chip["id"])
    assert error.value.code=="CATALOG_ID_IMMUTABLE"
    changed=mutate(repo,"chips","update",{"sdk_code":"bm1688"},chip["id"])
    assert changed["item"]["id"]==chip["id"] and changed["item"]["sdk_code"]=="bm1688"


def test_reference_scan_includes_artifacts_beyond_default_list_limit(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    with sqlite3.connect(repo.db_path) as db:
        for index in range(501):
            db.execute("INSERT INTO model_artifacts (artifact_id,project_id,algorithm_id,version_id,target,artifact_kind,file_name,source_path,sha256,size_bytes,metadata_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(index),"p","a",str(index),"sophon","converted","x.bmodel","/isolated/x","a"*64,12,json.dumps({"local_chip_id":chip["id"]}) if index==500 else "{}","old","old"))
    refs=repo.conversion_catalog_references("chips",chip["id"])
    assert not refs["can_delete"] and refs["references"]==[{"type":"MODEL_ARTIFACT","id":"500"}]


def test_reference_scan_includes_late_durable_job_dir_payloads(tmp_path):
    from platform_core.task_runtime.repository import TaskRepository
    from platform_core.task_runtime.models import TaskRecord,TaskKind
    from platform_core.task_runtime.artifacts import ArtifactStore
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    tasks=TaskRepository(tmp_path/"task_runtime"/"tasks.sqlite3");store=ArtifactStore(tmp_path/"task_runtime"/"artifacts")
    job=tmp_path/"projects"/"p"/"deployment"/"jobs"/"late";job.mkdir(parents=True)
    (job/"job.json").write_text(json.dumps({"params":{"local_chip_id":chip["id"]}}))
    for index in range(101):
        identity=f"task-{index:03}";store.atomic_write_json(identity,"request.json",{"job_dir":str(job)} if index==100 else {"target":"rockchip","params":{"chip":"rk3568"}})
        tasks.create(TaskRecord.new(identity,"p",TaskKind.MODEL_CONVERSION,"request.json","conversion"),artifacts=store)
    assert any(r["id"]=="task-100" for r in repo.conversion_catalog_references("chips",chip["id"])["references"])
    (job/"job.json").unlink()
    with pytest.raises(PlatformError) as error: repo.conversion_catalog_references("chips",chip["id"])
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"

@pytest.mark.parametrize("invalid",[None,"broken",42])
def test_corrupt_algorithm_payload_never_proves_absence_of_references(tmp_path,invalid):
    repo=ModelArtifactRepository(tmp_path);_,chip=seed(repo)
    path=tmp_path/"projects"/"p"/"algorithms.json";path.parent.mkdir(parents=True);path.write_text(json.dumps(invalid))
    with pytest.raises(PlatformError) as error: repo.conversion_catalog_references("chips",chip["id"])
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"


def test_explicit_local_identity_does_not_bind_another_vendor_same_sdk(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    other=mutate(repo,"vendors","create",{"name":"Second","template_id":"tpu-mlir"})["item"]
    other_chip=mutate(repo,"chips","create",{"name":"BM1684X","vendor_id":other["id"]})["item"]
    job=tmp_path/"projects"/"p"/"deploy"/"jobs"/"explicit"/"job.json";job.parent.mkdir(parents=True)
    job.write_text(json.dumps({"target":"sophon","params":{"local_vendor_id":vendor["id"],"local_chip_id":chip["id"],"chip":"bm1684x"}}))
    assert repo.conversion_catalog_references("chips",other_chip["id"])["can_delete"]
    assert not repo.conversion_catalog_references("chips",chip["id"])["can_delete"]
    mutate(repo,"chips","delete",identity=other_chip["id"],confirm_delete=True)


def test_legacy_version_without_ids_is_not_hidden_by_a_sibling_with_local_ids(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    old=mutate(repo,"chips","create",{"name":"BM1688","vendor_id":vendor["id"]})["item"]
    path=tmp_path/"projects"/"p"/"algorithms.json";path.parent.mkdir(parents=True)
    path.write_text(json.dumps([{"versions":[{"target":"sophon","params":{"local_chip_id":chip["id"],"chip":"bm1684x"}},{"target":"sophon","params":{"chip":"bm1688"}}]}]))
    assert not repo.conversion_catalog_references("chips",old["id"])["can_delete"]


def missing_job_task(root, payload=None, task_id="missing-task"):
    from platform_core.task_runtime.repository import TaskRepository
    from platform_core.task_runtime.models import TaskRecord,TaskKind
    from platform_core.task_runtime.artifacts import ArtifactStore
    job=root/"projects"/"p"/"deployment"/"jobs"/"missing-job"
    store=ArtifactStore(root/"task_runtime"/"artifacts")
    store.atomic_write_json(task_id,"request.json",{"job_dir":str(job),**(payload or {})})
    TaskRepository(root/"task_runtime"/"tasks.sqlite3").create(TaskRecord.new(task_id,"p",TaskKind.MODEL_CONVERSION,"request.json","conversion"),artifacts=store)
    return job


def test_missing_job_details_diagnose_without_blocking_safe_edits_and_keep_dangerous_writes_closed(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo);job=missing_job_task(tmp_path)
    refs=repo.conversion_catalog_references("vendors",vendor["id"],diagnostic=True)
    assert refs["check_status"]=="UNVERIFIED" and refs["can_delete"] is False and refs["reference_count"] is None
    assert refs["diagnostic"]["code"]=="CATALOG_REFERENCE_CHECK_FAILED" and "missing-job" in refs["diagnostic"]["detail"]
    for entity,identity in [("vendors",vendor["id"]),("chips",chip["id"])]:
        mutate(repo,entity,"update",{"name":"Renamed "+entity},identity)
        assert mutate(repo,entity,"disable",identity=identity)["item"]["enabled"] is False
        assert mutate(repo,entity,"enable",identity=identity)["item"]["enabled"] is True
        before=repo.conversion_catalog()
        for action,record in [("delete",{}),("update",{"template_id":"rknn"} if entity=="vendors" else {"sdk_code":"bm1688"})]:
            with pytest.raises(PlatformError) as error:mutate(repo,entity,action,record,identity,confirm_delete=True)
            assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED" and repo.conversion_catalog()==before
    assert not (job/"job.json").exists()


@pytest.mark.parametrize("remote",[False,True])
def test_missing_job_uses_existing_complete_durable_contract_without_fabricating_file(tmp_path,remote):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    contract={"target":"sophon","params":{"local_vendor_id":vendor["id"],"local_chip_id":chip["id"],"chip":"bm1684x"}}
    payload={"remote_execution":{"version":1,"task_kind":"MODEL_CONVERSION","transport":"object-storage-v1","conversion":{"schema_version":1,**contract}}} if remote else contract
    job=missing_job_task(tmp_path,payload)
    refs=repo.conversion_catalog_references("chips",chip["id"])
    assert not refs["can_delete"] and any(r["id"]=="missing-task" for r in refs["references"])
    assert refs["check_status"]=="RECOVERED" and refs["diagnostics"][0]["code"]=="TASK_JOB_MISSING_CONTRACT_RECOVERED"
    other=mutate(repo,"chips","create",{"name":"BM1688","vendor_id":vendor["id"]})["item"]
    assert repo.conversion_catalog_references("chips",other["id"])["can_delete"]
    assert not (job/"job.json").exists()
    with pytest.raises(PlatformError) as error:mutate(repo,"chips","delete",identity=chip["id"],confirm_delete=True)
    assert error.value.code=="CATALOG_REFERENCED"


@pytest.mark.parametrize("move",["namespace","data_root"])
def test_durable_job_path_migration_requires_same_project_job_identity(tmp_path,move):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    original=missing_job_task(tmp_path)
    actual=tmp_path/"projects"/"p"/("deploy" if move=="namespace" else "deployment")/"jobs"/"missing-job"
    actual.mkdir(parents=True);(actual/"job.json").write_text(json.dumps({"id":"missing-job","project_id":"p","target":"sophon","params":{"local_chip_id":chip["id"],"chip":"bm1684x"}}))
    if move=="data_root":
        from platform_core.task_runtime.artifacts import ArtifactStore
        ArtifactStore(tmp_path/"task_runtime"/"artifacts").atomic_write_json("missing-task","request.json",{"job_dir":str(tmp_path.parent/"old-data"/"projects"/"p"/"deployment"/"jobs"/"missing-job")})
    refs=repo.conversion_catalog_references("chips",chip["id"])
    assert not refs["can_delete"] and refs["check_status"]=="RECOVERED"
    assert any(d["code"]=="TASK_JOB_PATH_MIGRATED" for d in refs["diagnostics"])
    (actual/"job.json").write_text(json.dumps({"id":"different-job","params":{"local_chip_id":chip["id"]}}))
    if move=="namespace":
        with pytest.raises(PlatformError):repo.conversion_catalog_references("chips",chip["id"])


@pytest.mark.parametrize("failure",["malformed","permission","incomplete","foreign_project"])
def test_durable_evidence_errors_do_not_become_safe_absence(tmp_path,monkeypatch,failure):
    import platform_core.conversion_catalog_references as reference
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    job=missing_job_task(tmp_path,{"target":"sophon","params":{"chip":"bm1684x"}} if failure!="incomplete" else {"target":"sophon","params":{}})
    if failure in {"malformed","permission"}:
        job.mkdir(parents=True);(job/"job.json").write_text("{broken" if failure=="malformed" else '{}')
        if failure=="permission":
            original=reference._object
            def denied(path):
                if path==job/"job.json":raise PermissionError("isolated storage denied")
                return original(path)
            monkeypatch.setattr(reference,"_object",denied)
    if failure=="foreign_project":
        from platform_core.task_runtime.artifacts import ArtifactStore
        ArtifactStore(tmp_path/"task_runtime"/"artifacts").atomic_write_json("missing-task","request.json",{"job_dir":str(tmp_path/"projects"/"other"/"deployment"/"jobs"/"missing-job")})
    with pytest.raises(PlatformError) as error:repo.conversion_catalog_references("chips",chip["id"])
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"


@pytest.mark.parametrize("conflict",["unknown_chip","wrong_chip_sdk","unknown_vendor","different_target","invalid_sdk_type","contradictory_sdk_fields"])
def test_missing_job_never_proves_absence_from_unknown_or_conflicting_payload_identity(tmp_path,conflict):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    params={"local_chip_id":chip["id"],"local_vendor_id":vendor["id"],"chip":"bm1684x"}
    target="sophon"
    if conflict=="unknown_chip":params["local_chip_id"]="no-such-chip"
    if conflict=="wrong_chip_sdk":params["chip"]="bm1688"
    if conflict=="unknown_vendor":params["local_vendor_id"]="no-such-vendor"
    if conflict=="different_target":target="rockchip"
    if conflict=="invalid_sdk_type":params["chip"]={"invalid":"bm1684x"}
    if conflict=="contradictory_sdk_fields":params["soc_version"]="bm1688"
    missing_job_task(tmp_path,{"target":target,"params":params})
    before=repo.conversion_catalog()
    for action,record in [("delete",{}),("update",{"sdk_code":"bm1688"})]:
        with pytest.raises(PlatformError) as error:mutate(repo,"chips",action,record,chip["id"],confirm_delete=True)
        assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"
    assert repo.conversion_catalog()==before
    detail=repo.conversion_catalog_references("chips",chip["id"],diagnostic=True)
    assert detail["can_delete"] is False and detail["check_status"]=="UNVERIFIED"


def test_missing_job_cannot_mix_vendor_and_chip_identities_across_task_snapshots(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    other=mutate(repo,"vendors","create",{"name":"Other Sophon","template_id":"tpu-mlir"})["item"]
    payload={"target":"sophon","params":{"local_vendor_id":other["id"]},"remote_execution":{"version":1,"task_kind":"MODEL_CONVERSION","transport":"object-storage-v1","conversion":{"schema_version":1,"target":"sophon","params":{"local_chip_id":chip["id"],"chip":"bm1684x"}}}}
    missing_job_task(tmp_path,payload)
    with pytest.raises(PlatformError) as error:repo.conversion_catalog_references("chips",chip["id"])
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"


@pytest.mark.parametrize("conflict",["root_identity","metadata_identity","nested_identity","split_sdk","split_target"])
def test_missing_job_recovery_checks_all_existing_task_identity_scopes(tmp_path,conflict):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    payload={"target":"sophon","params":{"chip":"bm1684x"}}
    if conflict=="root_identity":payload["local_chip_id"]="unknown-root"
    if conflict=="metadata_identity":payload["metadata"]={"local_chip_id":"unknown-metadata"}
    if conflict=="nested_identity":payload["remote_execution"]={"metadata":{"local_chip_id":"unknown-nested","chip":"bm1688"}}
    if conflict.startswith("split"):
        payload={"params":{"local_chip_id":chip["id"]},"remote_execution":{"conversion":{"target":"rockchip" if conflict=="split_target" else "sophon","params":{"chip":"bm1688" if conflict=="split_sdk" else "bm1684x"}}}}
    missing_job_task(tmp_path,payload)
    with pytest.raises(PlatformError) as error:repo.conversion_catalog_references("chips",chip["id"])
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"


def test_missing_job_separate_target_and_sdk_scopes_cannot_prove_absence(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo)
    missing_job_task(tmp_path,{"params":{"chip":"bm1684x"},"remote_execution":{"conversion":{"target":"sophon","params":{}}}})
    with pytest.raises(PlatformError) as error:repo.conversion_catalog_references("chips",chip["id"])
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"


def test_migrated_job_needs_consistent_reference_identity_not_just_matching_filename(tmp_path):
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo);missing_job_task(tmp_path)
    actual=tmp_path/"projects"/"p"/"deploy"/"jobs"/"missing-job";actual.mkdir(parents=True)
    (actual/"job.json").write_text(json.dumps({"id":"missing-job","target":"sophon","params":{"local_chip_id":"unknown-id","chip":"bm1684x"}}))
    with pytest.raises(PlatformError) as error:repo.conversion_catalog_references("chips",chip["id"])
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"


@pytest.mark.parametrize("payload",[{"target":"sophon","params":{}},{"target":"sophon","params":{"local_chip_id":"unknown-id","chip":"bm1684x"}}])
def test_durable_task_without_job_dir_still_requires_a_complete_trusted_identity(tmp_path,payload):
    from platform_core.task_runtime.artifacts import ArtifactStore
    repo=ModelArtifactRepository(tmp_path);vendor,chip=seed(repo);missing_job_task(tmp_path)
    ArtifactStore(tmp_path/"task_runtime"/"artifacts").atomic_write_json("missing-task","request.json",payload)
    with pytest.raises(PlatformError) as error:repo.conversion_catalog_references("chips",chip["id"])
    assert error.value.code=="CATALOG_REFERENCE_CHECK_FAILED"


def _numeric_parent(root, project="p", job_id="job-1", namespace="deployment", **overrides):
    job_dir = root / "projects" / project / namespace / "jobs" / job_id
    (job_dir / "source").mkdir(parents=True, exist_ok=True)
    (job_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    source = job_dir / "source" / "best.pt"
    onnx = job_dir / "artifacts" / "model.onnx"
    source.write_bytes(b"pt-bytes")
    onnx.write_bytes(b"onnx-bytes")
    job = {
        "id": job_id,
        "project_id": project,
        "status": "failed",
        "target": "sophon",
        "source_path": str(source),
        "source_trace": {"algorithm_id": "algo-1", "version_id": "ver-1", "sha256": "a" * 64},
        "params": {"precision": "fp16"},
        "outputs": [{"name": onnx.name, "path": str(onnx), "sha256": "b" * 64, "size_bytes": 10}],
    }
    job.update(overrides)
    (job_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    return job_dir, job, source, onnx


def _numeric_task(root, project="p", task_id="nv_" + "a" * 24, job_id="job-1", namespace="deployment",
                  payload=None, receipt=None):
    from platform_core.task_runtime.artifacts import ArtifactStore
    from platform_core.task_runtime.models import TaskKind, TaskRecord
    from platform_core.task_runtime.repository import TaskRepository
    verify_dir = root / "projects" / project / namespace / "numeric-validations" / task_id
    verify_dir.mkdir(parents=True, exist_ok=True)
    job_dir = root / "projects" / project / namespace / "jobs" / job_id
    receipt_value = {
        "id": task_id,
        "project_id": project,
        "conversion_job_id": job_id,
        "source_path": str(job_dir / "source" / "best.pt"),
        "onnx_path": str(job_dir / "artifacts" / "model.onnx"),
    }
    receipt_value.update(receipt or {})
    (verify_dir / "request.json").write_text(json.dumps(receipt_value), encoding="utf-8")
    payload_value = {
        "execution_mode": "numeric_verification",
        "conversion_job_id": job_id,
        "verification_dir": str(verify_dir),
        "worker_path": "conversion_numeric_verification_worker.py",
        "python_path": "python",
    }
    payload_value.update(payload or {})
    store = ArtifactStore(root / "task_runtime" / "artifacts")
    store.atomic_write_json(task_id, "request.json", payload_value)
    TaskRepository(root / "task_runtime" / "tasks.sqlite3").create(
        TaskRecord.new(task_id, project, TaskKind.MODEL_CONVERSION, "request.json", "conversion:numeric-verification"),
        artifacts=store,
    )
    return verify_dir, payload_value


def _normal_task(root, project="p", task_id="normal-task-1", job_dir=None):
    from platform_core.task_runtime.artifacts import ArtifactStore
    from platform_core.task_runtime.models import TaskKind, TaskRecord
    from platform_core.task_runtime.repository import TaskRepository
    store = ArtifactStore(root / "task_runtime" / "artifacts")
    store.atomic_write_json(task_id, "request.json", {"job_dir": str(job_dir), "target": "sophon"})
    TaskRepository(root / "task_runtime" / "tasks.sqlite3").create(
        TaskRecord.new(task_id, project, TaskKind.MODEL_CONVERSION, "request.json", "conversion"),
        artifacts=store,
    )


def test_numeric_verification_child_links_parent_job_and_isolates_unrelated_chips(tmp_path):
    from platform_core.task_runtime.repository import TaskRepository
    repo = ModelArtifactRepository(tmp_path)
    vendor, chip = seed(repo)
    job_dir, parent, source, onnx = _numeric_parent(tmp_path, job_id="jo-1")
    parent["params"].update({"local_vendor_id": vendor["id"], "local_chip_id": chip["id"], "chip": "bm1684x"})
    (job_dir / "job.json").write_text(json.dumps(parent), encoding="utf-8")
    _normal_task(tmp_path, job_dir=job_dir)
    task_id = "nv_" + "1" * 24
    verify_dir, payload = _numeric_task(tmp_path, task_id=task_id, job_id="jo-1", namespace="deployment")
    payload_file = tmp_path / "task_runtime" / "artifacts" / task_id / "request.json"
    payload_before = payload_file.read_bytes()
    cambricon_vendor = mutate(repo, "vendors", "create", {"name": "寒武纪", "template_id": "cambricon"})["item"]
    cambricon = mutate(repo, "chips", "create", {"name": "MLU370-S4", "vendor_id": cambricon_vendor["id"]})["item"]

    refs = repo.conversion_catalog_references("chips", chip["id"])
    assert refs["can_delete"] is False and refs["reference_count"] == len(refs["references"])
    assert any(row["type"] == "DURABLE_CONVERSION_TASK" and row["id"] == task_id for row in refs["references"])
    assert any(row["type"] == "DURABLE_CONVERSION_TASK" and row["id"] == "normal-task-1" for row in refs["references"])
    unrelated = repo.conversion_catalog_references("chips", cambricon["id"])
    assert unrelated["can_delete"] is True and unrelated["reference_count"] == 0
    mutate(repo, "chips", "delete", identity=cambricon["id"], confirm_delete=True)
    with pytest.raises(PlatformError) as error:
        mutate(repo, "chips", "delete", identity=chip["id"], confirm_delete=True)
    assert error.value.code == "CATALOG_REFERENCED"
    assert payload_file.read_bytes() == payload_before
    assert TaskRepository(tmp_path / "task_runtime" / "tasks.sqlite3").get(task_id).status.value == "QUEUED"
    assert (verify_dir / "request.json").is_file()


def test_numeric_verification_supports_historical_deploy_path_and_same_sdk_distinct_chip(tmp_path):
    repo = ModelArtifactRepository(tmp_path)
    vendor, chip = seed(repo)
    other_vendor = mutate(repo, "vendors", "create", {"name": "另一算能", "template_id": "tpu-mlir"})["item"]
    other_chip = mutate(repo, "chips", "create", {"name": "BM1684X", "vendor_id": other_vendor["id"]})["item"]
    assert other_chip["sdk_code"] == chip["sdk_code"] and other_chip["id"] != chip["id"]
    job_dir, parent, _source, _onnx = _numeric_parent(tmp_path, job_id="old-job", namespace="deploy")
    parent["params"].update({"local_vendor_id": vendor["id"], "local_chip_id": chip["id"], "chip": "bm1684x"})
    (job_dir / "job.json").write_text(json.dumps(parent), encoding="utf-8")
    task_id = "nv_" + "2" * 24
    _numeric_task(tmp_path, task_id=task_id, job_id="old-job", namespace="deploy", payload={})
    refs = repo.conversion_catalog_references("chips", chip["id"])
    assert not refs["can_delete"]
    assert any(row["id"] == task_id for row in refs["references"])
    assert repo.conversion_catalog_references("chips", other_chip["id"])["can_delete"] is True
    mutate(repo, "chips", "delete", identity=other_chip["id"], confirm_delete=True)


@pytest.mark.parametrize("case", ["missing_parent", "cross_project", "receipt_job", "algorithm_mismatch", "duplicate_parent_conflict", "traversal"])
def test_numeric_verification_unprovable_ownership_stays_fail_closed(tmp_path, case):
    repo = ModelArtifactRepository(tmp_path)
    vendor, chip = seed(repo)
    job_id = "missing-job" if case == "missing_parent" else "job-1"
    if case != "missing_parent":
        job_dir, parent, _source, _onnx = _numeric_parent(tmp_path, job_id="job-1")
        parent["params"].update({"local_vendor_id": vendor["id"], "local_chip_id": chip["id"], "chip": "bm1684x"})
        (job_dir / "job.json").write_text(json.dumps(parent), encoding="utf-8")
    task_id = "nv_" + "3" * 24
    payload = {}
    receipt = {}
    namespace = "deployment"
    if case == "cross_project":
        payload = {"verification_dir": str(tmp_path / "projects" / "other" / "deployment" / "numeric-validations" / task_id)}
    elif case == "receipt_job":
        receipt = {"conversion_job_id": "another-job"}
    elif case == "algorithm_mismatch":
        payload = {"algorithm_id": "algo-2"}
    elif case == "duplicate_parent_conflict":
        path = tmp_path / "projects" / "p" / "deploy" / "jobs" / "job-1" / "job.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        conflict = {"id": "job-1", "project_id": "p", "target": "sophon",
                    "params": {"local_vendor_id": vendor["id"], "local_chip_id": "another-chip", "chip": "bm1684x"}}
        path.write_text(json.dumps(conflict), encoding="utf-8")
    elif case == "traversal":
        payload = {"verification_dir": str(tmp_path / "projects" / "p" / "deployment" / "numeric-validations" / ".." / ".." / "unknown" / task_id)}
    _numeric_task(tmp_path, task_id=task_id, job_id=job_id, namespace=namespace, payload=payload, receipt=receipt)
    before = repo.conversion_catalog()
    for action, record in [("delete", {}), ("update", {"sdk_code": "bm1688"})]:
        with pytest.raises(PlatformError) as error:
            mutate(repo, "chips", action, record, chip["id"], confirm_delete=True)
        assert error.value.code == "CATALOG_REFERENCE_CHECK_FAILED"
    assert repo.conversion_catalog() == before
    detail = repo.conversion_catalog_references("chips", chip["id"], diagnostic=True)
    assert detail["can_delete"] is False and detail["check_status"] == "UNVERIFIED"
