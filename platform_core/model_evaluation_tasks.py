"""Durable executor for one independent evaluation run (EVAL-02).

One ``MODEL_EVALUATION`` Task performs exactly one version against one frozen plan:

* the plan is read by digest and re-verified, so a Task cannot evaluate a cohort
  that was not frozen;
* every image is materialized through the existing storage owner and its content
  digest must still equal the frozen digest - a changed source aborts the run
  instead of producing a plausible-looking score;
* ground truth is written from the frozen label text, never re-read from the live
  annotation store, so a later edit cannot silently change the answers;
* scoring reuses ``evaluate_blind_detection`` and ``build_evaluation_truth``; this
  module owns no metric maths and no second evaluation authority;
* the model is only read. No version, report, pointer or artifact is written.
"""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .errors import PlatformError
from .model_evaluation_service import read_plan
from .model_evaluation_store import ModelEvaluationStore
from .task_runtime import TaskKind, TaskStatus
from .task_runtime.models import utc_now
from .training_evaluation import build_evaluation_truth, evaluate_blind_detection

STORE_FILENAME = "model_evaluations.sqlite3"


def store_path(data_dir: str | Path) -> Path:
    return Path(data_dir).resolve() / STORE_FILENAME


def open_store(data_dir: str | Path) -> ModelEvaluationStore:
    return ModelEvaluationStore(store_path(data_dir), clock=utc_now)


class ModelEvaluationHandler:
    """Scheduler handler; registered only through the existing worker registry."""

    resource_key = "model.evaluation"

    def __init__(
        self,
        data_dir: str | Path,
        *,
        materialize: Callable[[Mapping[str, Any]], Any] | None = None,
        predictor: Callable[[str], Callable[[Path], Sequence[Mapping[str, Any]]]] | None = None,
        evaluator: Callable[..., Mapping[str, Any]] | None = None,
        repository: Callable[[str], Any] | None = None,
        usage=None,
    ):
        self.data_dir = Path(data_dir).resolve()
        self._materialize = materialize
        self._predictor = predictor
        self._evaluator = evaluator or evaluate_blind_detection
        self._repository = repository
        self._usage = usage

    def _usage_owner(self):
        if self._usage is not None:
            return self._usage
        from .training_material_usage import TrainingMaterialUsage

        return TrainingMaterialUsage(self.data_dir / "task_runtime" / "tasks.sqlite3")

    def _formal_independence_gate(self, plan: Mapping[str, Any], project_id: str) -> dict[str, Any]:
        """The late historical fence that must pass before publishing scores.

        This reuses the formal Test independence contract with the frozen pixel
        identities, the *frozen* recursive ancestry of the evaluated models, and the
        real usage-index health. It refuses to claim verified independence when any
        ancestor identity, parent task identity or index health is unknown.
        """
        from .training_material_usage import assert_formal_test_independence

        images = list(plan.get("images") or [])
        rows = [{"id": str(row["image_id"]), "content_sha256": str(row["content_sha256"])}
                for row in images]
        snapshot = {
            "snapshot_id": "evaluation_" + str(plan.get("plan_digest") or "")[:24],
            "test_image_ids": [str(row["image_id"]) for row in images],
            "images": [{"image_id": str(row["image_id"]), "role": "test",
                        "content_sha256": str(row["content_sha256"])} for row in images],
        }
        algorithm_id = str(plan.get("algorithm_id") or "")
        usage = self._usage_owner()
        frozen_ancestry = dict(plan.get("model_ancestry") or {})
        ancestry = [dict(row) for row in frozen_ancestry.get("ancestry") or []]
        unresolved = [str(value) for value in frozen_ancestry.get("unknown_parent_version_ids") or []]
        cycles = [str(value) for value in frozen_ancestry.get("cycle_evidence") or []]
        # A proven ancestor algorithm that trained on this material also exposes it.
        for ancestor_algorithm in sorted({str(row.get("algorithm_id") or "") for row in ancestry
                                          if row.get("algorithm_id") and str(row.get("algorithm_id")) != algorithm_id}):
            observed = usage.query_filter(project_id, ancestor_algorithm, rows, role="test")
            exposed = sorted(observed.get("excluded_image_ids") or [])
            if exposed:
                raise ValueError(
                    "TRAINING_TEST_HISTORY_EXPOSURE: 评测素材已被模型祖先算法训练使用: "
                    + ",".join(exposed[:5])
                )
        # The index health comes from the real query, never from an assumed value.
        probe = usage.query_filter(project_id, algorithm_id, rows, role="test")
        index_health = str(probe.get("index_health") or "unknown")
        # The real verified parent Tasks join the formal history contract, so their
        # Train/Val exposure is queried through the same owner, not only the target.
        parent_task_ids = tuple(sorted({
            str(row.get("task_id") or "") for row in ancestry
            if row.get("ancestry_proven") and str(row.get("task_id") or "")
        }))
        declared = str(plan.get("historical_independence") or "assumed_unseen")
        admission = {
            "revision": "evaluation",
            "schema_version": 2,
            "history_policy_version": "assumed_unseen_v1",
            "index_health": index_health,
            "historical_independence": declared,
            "parent_task_ids": list(parent_task_ids),
            "model_ancestry": ancestry,
            "unknown_parent_version_ids": unresolved,
        }
        gate = assert_formal_test_independence(
            usage, snapshot, project_id, algorithm_id,
            parent_task_ids=parent_task_ids, admission=admission,
        )
        # Verified independence requires a fully proven, acyclic ancestry with real
        # ancestor evidence *and* a verified plan; everything else stays unproven.
        # Complete evidence that a from-scratch model has *no* ancestors is proven
        # ancestry too; only unknown or cyclic evidence is unproven.
        ancestry_proven = (not unresolved and not cycles
                           and all(row.get("ancestry_proven") for row in ancestry))
        independence = (
            "verified_independent"
            if declared == "verified_independent"
            and gate.get("historical_independence") == "verified_independent"
            and ancestry_proven
            else "assumed_unseen"
        )
        return {**gate, "historical_independence": independence,
                "model_ancestry": ancestry, "unknown_parent_version_ids": unresolved,
                "ancestry_cycle_evidence": cycles, "index_health": index_health,
                "ancestry_complete": ancestry_proven}

    def _assert_still_qualified(self, plan: Mapping[str, Any], project_id: str) -> None:
        """Re-check history eligibility right before the real evaluation runs.

        A training run admitted after the evaluation was frozen may have exposed the
        same material to this algorithm *or to a proven ancestor algorithm*; scoring
        it anyway would publish an evaluation that the permanent anti-leakage rule
        forbids.
        """
        images = list(plan.get("images") or [])
        rows = [{"id": str(row["image_id"]), "content_sha256": str(row["content_sha256"])}
                for row in images]
        usage = self._usage_owner()
        algorithm_id = str(plan.get("algorithm_id") or "")
        current = usage.query_filter(project_id, algorithm_id, rows, role="test")
        by_id = current.get("by_image_id") or {}
        exposed = [str(row["image_id"]) for row in images
                   if (by_id.get(str(row["image_id"])) or {}).get("excluded")]
        if exposed:
            raise ValueError(
                "评测素材在冻结后已被该算法训练暴露，不能出具正式评测：" + ",".join(exposed[:5])
            )
        blind_ids = {str(row["image_id"]) for row in images} - set(
            str(row["image_id"]) for row in images if (by_id.get(str(row["image_id"])) or {}).get("excluded"))
        for ancestor_algorithm in sorted({str(row.get("algorithm_id") or "")
                                          for row in (plan.get("model_ancestry") or {}).get("ancestry") or []
                                          if row.get("algorithm_id") and str(row.get("algorithm_id")) != algorithm_id}):
            observed = usage.query_filter(project_id, ancestor_algorithm, rows, role="test")
            leaked = sorted(set(observed.get("excluded_image_ids") or []) & blind_ids)
            if leaked:
                raise ValueError(
                    "评测素材在冻结后已被模型祖先算法训练暴露，不能出具正式评测：" + ",".join(leaked[:5])
                )

    # -- collaborators ----------------------------------------------------
    @staticmethod
    def _can_write(context) -> bool:
        """A fenced or expired worker must not write business state."""
        try:
            context.assert_current_execution()
            return True
        except Exception:  # noqa: BLE001 - losing the lease is a normal stop
            return False

    def _materializer(self, project_id: str):
        if self._materialize is not None:
            return self._materialize
        from .secrets import SecretCredentialStore, KeyringSecretStore
        from .storage import StorageManager
        from .material_repository import open_material_repository

        repository = (self._repository(project_id) if self._repository is not None
                      else open_material_repository(self.data_dir / "projects" / project_id))
        storage = StorageManager(
            data_dir=self.data_dir, project_id=project_id, materials=repository,
            credentials=SecretCredentialStore(KeyringSecretStore()),
        )
        return storage.materialize

    def _predict_for(self, model_path: str, *, guard: Callable[[], None] | None = None):
        if self._predictor is not None:
            return self._predictor(model_path)

        from ultralytics import YOLO

        # CPU only: this stage has no admitted GPU reservation or isolation contract,
        # so no environment variable may put the evaluation on a production GPU.
        model = YOLO(model_path)

        def predict(image_path: Path) -> Sequence[Mapping[str, Any]]:
            if guard is not None:
                guard()
            results = model.predict(source=str(image_path), conf=0.001, iou=0.7,
                                    device="cpu", verbose=False)
            result = results[0] if results else None
            rows: list[dict[str, Any]] = []
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                return rows
            for box, class_id, confidence in zip(
                boxes.xyxy.detach().cpu().tolist(),
                boxes.cls.detach().cpu().tolist(),
                boxes.conf.detach().cpu().tolist(),
            ):
                rows.append({"class_id": int(class_id), "confidence": float(confidence),
                             "box": [float(value) for value in box]})
            return rows

        return predict

    # -- model identity ---------------------------------------------------
    def _verify_model(self, version: Mapping[str, Any], plan: Mapping[str, Any],
                      project_id: str, root: Path) -> Path:
        """Prove the weights are the frozen ones, then load only this private copy.

        The digest is streamed over the source bytes and then over an isolated copy
        that the model is loaded from, so replacing the artifact between the check
        and the load cannot change what was evaluated. Nothing here writes back to
        the version or the artifact store.
        """
        from .pt_model_inspection import verify_checkpoint_bytes

        expected = str(version.get("model_sha256") or "").strip().lower()
        if len(expected) != 64:
            raise ValueError("评测计划缺少可核验的模型权重摘要")
        source = Path(str(version.get("model_path") or ""))
        if not source.is_file() or source.suffix.lower() != ".pt":
            raise ValueError("待评测模型文件不存在或格式不受支持")
        size = source.stat().st_size
        if size <= 0:
            raise ValueError("待评测模型文件为空")
        # 1) the recorded digest must still describe the artifact.
        verdict = verify_checkpoint_bytes(source, expected_sha256=expected, expected_size_bytes=size)
        if not verdict.get("ok"):
            raise ValueError("待评测模型权重摘要与冻结身份不一致")
        # 2) load from a private copy whose bytes are verified again.
        model_dir = root / "model"
        model_dir.mkdir(parents=True, exist_ok=True)
        target = model_dir / f"{expected}.pt"
        if target.is_file():
            # A retried attempt may reuse its own verified copy; never silently
            # overwrite an unverified file, and never skip the digest proof.
            existing = verify_checkpoint_bytes(target, expected_sha256=expected,
                                               expected_size_bytes=target.stat().st_size)
            if existing.get("ok") and target.stat().st_size == size:
                target.chmod(0o444)
                self._assert_version_still_eligible(plan, project_id, version)
                return target
            target.unlink(missing_ok=True)
        shutil.copyfile(source, target)
        copied = verify_checkpoint_bytes(target, expected_sha256=expected,
                                         expected_size_bytes=target.stat().st_size)
        if not copied.get("ok") or target.stat().st_size != size:
            raise ValueError("评测用模型副本与冻结权重不一致")
        target.chmod(0o444)
        self._assert_version_still_eligible(plan, project_id, version)
        return target

    def _assert_version_still_eligible(self, plan: Mapping[str, Any], project_id: str,
                                       version: Mapping[str, Any]) -> None:
        """The version must still exist and must not be retiring or retired."""
        import sqlite3
        from contextlib import closing

        from .algorithm_sql_store import AlgorithmSqlStore
        from .version_retirement_store import read_tombstone

        algorithm_id = str(plan.get("algorithm_id") or "")
        version_id = str(version.get("version_id") or "")
        store = AlgorithmSqlStore(self.data_dir / "projects" / project_id / "algorithms.json")
        algorithm = store.read_one(algorithm_id)
        if not algorithm:
            raise ValueError("待评测算法已不存在")
        if version_id not in {str(row.get("id")) for row in algorithm.get("versions") or []}:
            raise ValueError("待评测模型版本已不存在（可能已退役）")
        with closing(sqlite3.connect(str(store.db_path))) as connection:
            connection.row_factory = sqlite3.Row
            tombstone = read_tombstone(
                connection, project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
            )
        if tombstone and str(tombstone.get("state") or "") in {"RETIRING", "REMOTE_RETIRED", "RETIRED"}:
            raise ValueError(f"待评测模型版本正在退役或已退役：{tombstone.get('state')}")

    def _materialize_cohort(self, plan: Mapping[str, Any], project_id: str, root: Path,
                            heartbeat: Callable[..., None],
                            class_identity: Mapping[str, Any]) -> tuple[Path, Path]:
        images_dir = root / "images"
        truth_dir = root / "evaluation" / "ground_truth"
        images_dir.mkdir(parents=True, exist_ok=True)
        truth_dir.mkdir(parents=True, exist_ok=True)
        materialize = self._materializer(project_id)
        code_to_id = {str(row["code"]): int(row["class_id"])
                      for row in class_identity.get("used") or []}
        rows: list[Mapping[str, Any]] = list(plan.get("images") or [])
        total = max(1, len(rows))
        for index, row in enumerate(rows, start=1):
            image_id = str(row["image_id"])
            expected = str(row["content_sha256"])
            resolved = materialize({"id": image_id})
            source = Path(getattr(resolved, "path", resolved))
            actual = str(getattr(resolved, "content_sha256", "") or "").strip().lower()
            if actual != expected:
                raise ValueError(f"评测素材内容在冻结后发生变化：{image_id}")
            target = images_dir / f"{image_id}{row.get('suffix') or '.jpg'}"
            shutil.copyfile(source, target)
            written = hashlib.sha256(target.read_bytes()).hexdigest()
            if written != expected:
                raise ValueError(f"评测素材写入校验失败：{image_id}")
            (truth_dir / f"{image_id}.txt").write_text(
                self._render_labels(row, code_to_id), encoding="utf-8",
            )
            if index == 1 or index == total or index % max(1, total // 100) == 0:
                heartbeat(progress=5 + 55 * index / total, stage="materializing",
                          current_item=f"校验评测素材 {index}/{total}")
        return images_dir, truth_dir

    @staticmethod
    def _render_labels(row: Mapping[str, Any], code_to_id: Mapping[str, int]) -> str:
        """Render the frozen code-space truth with this model's real class ids."""
        frozen = str(row.get("label_text") or "")
        if hashlib.sha256(frozen.encode("utf-8")).hexdigest() != str(row.get("annotation_hash") or ""):
            raise ValueError(f"冻结标注在计划内被篡改：{row.get('image_id')}")
        lines = []
        for line in frozen.splitlines():
            parts = line.split()
            if len(parts) != 5:
                raise ValueError(f"冻结标注格式无效：{row.get('image_id')}")
            code = parts[0]
            class_id = code_to_id.get(code)
            if class_id is None:
                raise ValueError(f"模型类别身份缺少标注类别：{code}")
            lines.append(" ".join([str(class_id), *parts[1:]]))
        return "\n".join(lines)

    def run(self, context):
        task = context.task
        if task.kind is not TaskKind.MODEL_EVALUATION or task.resource_key != self.resource_key:
            raise ValueError("模型评测任务身份无效")
        request = context.artifacts.read_payload_version(task.task_id, task.payload_ref).data
        if not isinstance(request, Mapping):
            raise ValueError("模型评测请求无效")
        plan = read_plan(self.data_dir, str(request.get("plan_digest") or ""))
        if str(plan.get("project_id")) != task.project_id:
            raise ValueError("评测计划与任务项目不一致")
        version = next(
            (row for row in plan.get("versions") or [] if str(row.get("version_id")) == str(request.get("version_id"))),
            None,
        )
        if version is None:
            raise ValueError("评测计划不包含该模型版本")
        store = open_store(self.data_dir)
        evaluation_id = str(request.get("evaluation_id") or "")
        record = store.get(task.project_id, evaluation_id)
        if record is None:
            raise ValueError("评测运行记录不存在")
        if not self._can_write(context):
            raise RuntimeError("evaluation lost its execution lease before start")
        if context.cancel_requested():
            # Do not materialize a cohort or load a model for work already cancelled.
            store.finish(evaluation_id, task_id=task.task_id, attempt=task.attempt,
                         status="CANCELLED", error="评测在开始前被取消")
            return TaskStatus.CANCELLED, None
        if not store.start(evaluation_id, task_id=task.task_id, attempt=task.attempt):
            # Another task/attempt owns this run, or it is already terminal.
            raise ValueError("评测执行资格已失效：该评测已由其他执行身份持有或已终结")
        try:
            root = context.artifacts.artifact_path(task.task_id, "work")
            class_identity = dict(version.get("class_identity") or {})
            if not class_identity.get("used") or not class_identity.get("labels"):
                raise ValueError("评测计划缺少模型类别身份")
            images_dir, truth_dir = self._materialize_cohort(
                plan, task.project_id, root,
                lambda **kwargs: context.heartbeat(**kwargs),
                class_identity,
            )
            if context.cancel_requested():
                raise InterruptedError("model evaluation cancelled")
            context.heartbeat(progress=65, stage="evaluating", current_item="核验模型权重身份")
            model_path = self._verify_model(version, plan, task.project_id, root)
            if context.cancel_requested():
                raise InterruptedError("model evaluation cancelled")
            # Eligibility is re-checked against the authority right before the real
            # inference; the exposure is then registered through the same owner, so it
            # survives cancellation, failure and task deletion. Inference is a `test`
            # role observation: `test_observed=True` is the only flag that writes Test
            # evidence (first_batch/completed_epoch only cover train/validation).
            self._assert_still_qualified(plan, task.project_id)
            from .training_material_usage import usage_owner
            # The Test observation is written with the executing identity: the usage
            # owner verifies task status, lease token, execution generation and lease
            # expiry *inside the same write transaction*, so a stale generation, a lost
            # lease, a cancelled task or a late worker cannot register exposure.
            self._usage_owner().record_execution(
                task.task_id, test_observed=True, generation=int(
                    getattr(context, "execution_generation", None) or task.attempt or 1),
                owner=usage_owner(context),
            )
            context.heartbeat(progress=70, stage="evaluating", current_item="加载模型并执行盲测")
            names = {int(row["class_id"]): str(row["code"]) for row in class_identity.get("labels") or []}
            predict = self._predict_for(
                str(model_path),
                # Per-image cancellation: a cancelled run must not publish a result.
                guard=lambda: (_ for _ in ()).throw(InterruptedError("model evaluation cancelled"))
                if context.cancel_requested() else None,
            )
            result = dict(self._evaluator(
                images_dir, truth_dir, predict, names=names,
                operating_conf=float((plan.get("protocol") or {}).get("operating_conf") or 0.25),
                iou_thresholds=tuple((plan.get("protocol") or {}).get("iou_thresholds") or (0.5,)),
            ))
            result.setdefault("protocol", {})
            result["protocol"] = {**dict(result.get("protocol") or {}), **dict(plan.get("protocol") or {})}
            if str(result.get("status")) != "succeeded":
                raise ValueError(f"评测未成功：{result.get('status')}")
            if context.cancel_requested():
                raise InterruptedError("model evaluation cancelled")
            # Late historical fence: a score may only be published when the frozen
            # identities are still independent of this algorithm's history.
            gate = self._formal_independence_gate(plan, task.project_id)
            truth = build_evaluation_truth(
                result,
                task_id=task.task_id,
                model_sha256=version.get("model_sha256"),
                finished_at=utc_now(),
                benchmark_scope=plan.get("benchmark_scope"),
                historical_independence=str(gate["historical_independence"]),
            )
            truth.update({
                "evaluation_id": evaluation_id,
                "version_id": str(version.get("version_id")),
                "algorithm_id": str(plan.get("algorithm_id")),
                "project_id": str(task.project_id),
                "evaluation_name": str(plan.get("evaluation_name") or ""),
                "plan_digest": str(plan.get("plan_digest")),
                "execution_generation": int(task.attempt or 1),
                # The Task authority at publication time. A report is only final when
                # the attempt that produced it owns the Task and reached SUCCEEDED.
                "task_authority": {"task_id": task.task_id, "attempt": int(task.attempt or 1),
                                   "status": "SUCCEEDED",
                                   "worker_id": str(getattr(task, "worker_id", "") or "")},
                "source": "independent_model_evaluation",
            })
            from .model_evaluation import report_content_digest
            truth["report_digest"] = report_content_digest(truth)
            ref = f"evaluation-attempt-{int(task.attempt or 1)}.json"
            context.artifacts.atomic_write_json(task.task_id, ref, truth)
            if not self._can_write(context):
                raise InterruptedError("model evaluation lost its execution lease before publishing")
            published = store.finish(
                evaluation_id, task_id=task.task_id, attempt=task.attempt, status="SUCCEEDED",
                metrics=truth.get("metrics") or {}, per_class=truth.get("per_class") or [],
                evaluation=truth, result_ref=ref,
                historical_independence=str(gate["historical_independence"]),
            )
            if not published:
                # Another attempt/owner already owns the terminal row: do not claim it.
                raise ValueError("评测结果发布被拒绝：该评测已由其他执行身份终结")
            context.heartbeat(progress=100, stage="completed", current_item="评测完成")
            return TaskStatus.SUCCEEDED, ref
        except InterruptedError:
            if self._can_write(context):
                store.finish(evaluation_id, task_id=task.task_id, attempt=task.attempt,
                             status="CANCELLED", error="评测已取消")
            return TaskStatus.CANCELLED, None
        except PlatformError as error:
            if self._can_write(context):
                store.finish(evaluation_id, task_id=task.task_id, attempt=task.attempt,
                             status="FAILED", error=f"{error.code}: {error.detail}")
            raise
        except Exception as error:  # noqa: BLE001 - recorded, then re-raised to the scheduler
            if self._can_write(context):
                store.finish(evaluation_id, task_id=task.task_id, attempt=task.attempt,
                             status="FAILED", error=f"{type(error).__name__}: {error}")
            raise

    def recover(self, context):
        """Resume from persisted evidence, not by blindly re-running the work.

        A published result is final, and a cancelled run is not silently revived; a
        failed or still-running run may be retried by a newer attempt, which the
        store's attempt guard keeps honest.
        """
        task = context.task
        request = context.artifacts.read_payload_version(task.task_id, task.payload_ref).data
        evaluation_id = str((request or {}).get("evaluation_id") or "")
        if not evaluation_id:
            raise ValueError("模型评测请求无效")
        record = open_store(self.data_dir).get(task.project_id, evaluation_id)
        if record is None:
            raise ValueError("评测运行记录不存在")
        if record["status"] == "SUCCEEDED":
            # A published result is only usable while its immutable evidence exists
            # *and* still describes this evaluation, plan, model and benchmark.
            ref = str(record.get("result_ref") or "")
            if not ref:
                raise ValueError("已成功评测的结果产物缺失，需要人工核对，不能重新出具")
            if not context.artifacts.artifact_path(task.task_id, ref).is_file():
                raise ValueError("已成功评测的结果产物缺失，需要人工核对，不能重新出具")
            try:
                published = context.artifacts.read_json(task.task_id, ref, default={}) or {}
            except (OSError, ValueError) as error:
                raise ValueError("已成功评测的结果产物无法读取，需要人工核对，不能重新出具") from error
            from .model_evaluation import report_content_digest
            checks = {
                "evaluation": str(published.get("evaluation_id") or "") == evaluation_id,
                "plan": str(published.get("plan_digest") or "") == str(record.get("plan_digest") or ""),
                "model": str(published.get("model_sha256") or "") == str(record.get("model_sha256") or ""),
                "benchmark": str((published.get("benchmark_scope") or {}).get("scope_id") or "")
                == str(record.get("benchmark_scope_id") or ""),
                "task": str(published.get("task_id") or "") == task.task_id,
                "project": str(published.get("project_id") or "") == str(task.project_id),
                "algorithm": str(published.get("algorithm_id") or "")
                == str(record.get("algorithm_id") or ""),
                "version": str(published.get("version_id") or "") == str(record.get("version_id") or ""),
                # The artifact must claim the execution generation that the record
                # says produced it; a valid report for another attempt is not this
                # Task's recovery evidence.
                "generation": int(published.get("execution_generation") or 0)
                == int(record.get("attempt") or 0),
                "report": bool(published.get("report_digest"))
                and str(published.get("report_digest")) == report_content_digest(published),
            }
            if not all(checks.values()):
                raise ValueError("已成功评测的结果证据与持久记录不一致，需要人工核对，不能重新出具")
            return TaskStatus.SUCCEEDED, ref
        if record["status"] == "CANCELLED":
            return TaskStatus.CANCELLED, None
        return self.run(context)


def worker_registration(data_dir: Path):
    return {
        "handlers": {TaskKind.MODEL_EVALUATION: ModelEvaluationHandler(data_dir)},
        "capabilities": {"evaluation.runtime"},
    }
