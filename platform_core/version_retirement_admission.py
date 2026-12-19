"""Formal, guarded admission for one version retirement (RET-04).

This is the only bridge between a *read-only* confirmed preflight and a durable
retirement Task. It deliberately owns no state machine: it drives the existing
``prepare_from_confirmed_preflight`` (PREPARED + gate + tombstone in one
transaction) and then the existing ``IsolatedVersionRetirementHandler.enqueue``
(immutable payload + TaskRepository row). Everything it adds is the join between
them and the refusals that protect it:

1. the request must name the exact preflight it confirms (revision + digest), and
   the server re-derives that preflight itself, so a stale confirmation cannot
   authorise a different plan;
2. the operation identity is a caller-supplied UUID4 reused as the idempotency key,
   so a double click, a retried HTTP call and a lost response converge on one
   operation and one Task;
3. admission is refused unless the executor is explicitly enabled; production
   wiring leaves it disabled and keeps the HTTP 409 protection;
4. a Task that could not be created after PREPARED is recoverable through the
   handler's existing ``recover_pending_admissions`` scan.

No remote call, no deletion and no storage access happens here.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .errors import PlatformError
from .version_retirement_preflight import preflight_digest
from .version_retirement_service import ACTIONS, prepare_from_confirmed_preflight


class AdmissionDisabled(PlatformError):
    """Raised while the formal retirement executor is not enabled."""

    def __init__(self, detail: str = ""):
        super().__init__(
            "EXTERNAL_VERSION_RETIREMENT_DISABLED",
            "新畅联远端算法版本删除与回退暂时停用：需先完成远端删除和本地事务失败的持久化恢复验收。",
            detail,
            "本阶段仅提供只读预检与诊断。",
            409,
        )


@dataclass(frozen=True)
class AdmissionRequest:
    """What the operator confirmed, in the operator's own words."""

    expected_current_version_id: str
    preflight_revision: int
    preflight_digest: str
    operation_id: str = ""
    target_version_id: str = ""
    retirement_version_id: str = ""
    confirmed: bool = False

    def validated(self) -> "AdmissionRequest":
        if self.confirmed is not True:
            raise PlatformError(
                "RETIREMENT_CONFIRMATION_REQUIRED", "必须明确确认本次退役操作", "", "请勾选确认后再提交。", 409,
            )
        if not str(self.expected_current_version_id or "").strip():
            raise PlatformError(
                "RETIREMENT_CONFIRMATION_INCOMPLETE", "确认凭据缺少当前版本身份", "", "请刷新后重试。", 409,
            )
        if type(self.preflight_revision) is not int or self.preflight_revision < 0:
            raise PlatformError(
                "RETIREMENT_CONFIRMATION_INCOMPLETE", "确认凭据缺少有效预检修订号", "", "请刷新后重试。", 409,
            )
        if len(str(self.preflight_digest or "")) != 64:
            raise PlatformError(
                "RETIREMENT_CONFIRMATION_INCOMPLETE", "确认凭据缺少预检摘要", "", "请刷新后重试。", 409,
            )
        if self.operation_id:
            try:
                identity = uuid.UUID(str(self.operation_id))
            except (TypeError, ValueError) as error:
                raise PlatformError(
                    "RETIREMENT_OPERATION_ID_INVALID", "退役操作身份必须为 UUID", str(self.operation_id), "", 409,
                ) from error
            if identity.version != 4:
                raise PlatformError(
                    "RETIREMENT_OPERATION_ID_INVALID", "退役操作身份必须为随机 UUID4", str(self.operation_id), "", 409,
                )
        return self


class RetirementAdmissionService:
    """Admit one retirement only when every gate above it already passed."""

    def __init__(
        self,
        *,
        store,
        handler,
        repository: Callable[[], Any],
        artifacts: Callable[[], Any],
        operator: str,
        project_id: str,
        preflight_loader: Callable[[], Mapping[str, Any]],
        execution_enabled: bool = False,
        now: Callable[[], str] | None = None,
    ):
        self.store = store
        self.handler = handler
        self._repository = repository
        self._artifacts = artifacts
        self.operator = str(operator or "")
        self.project_id = str(project_id or "")
        if not self.project_id:
            raise ValueError("退役受理必须绑定项目身份")
        self._preflight = preflight_loader
        self.execution_enabled = bool(execution_enabled)
        self._now = now

    def enabled(self) -> bool:
        return self.execution_enabled

    def admit(self, request: AdmissionRequest) -> dict[str, Any]:
        """Re-derive the confirmed preflight server-side, then admit.

        The browser never carries authoritative evidence: it carries the digest of
        the preflight it displayed. The server re-runs the read-only preflight and
        only admits when the freshly issued evidence has exactly that digest, so a
        stale or hand-edited confirmation cannot authorise a different plan.
        """
        if not self.execution_enabled:
            raise AdmissionDisabled("execution_enabled=false")
        request = request.validated()
        # A retry after a successful admission must converge on the same operation
        # even though the algorithm now carries a gate and a newer preflight would
        # be blocked. The operation identity is checked first for that reason.
        replay = self._replay(request)
        if replay is not None:
            return replay
        return self.admit_preflight(self._preflight(), request)

    def _read_operation(self, operation_id: str) -> dict[str, Any] | None:
        """The retirement journal belongs to the handler's store/scope."""
        store = getattr(self.handler, "store", None)
        scope = getattr(self.handler, "scope", None)
        if store is None or not isinstance(scope, Mapping):
            return None
        try:
            return store.get_operation(**scope, operation_id=operation_id)
        except PlatformError as error:
            if error.code == "RETIREMENT_NOT_FOUND":
                return None
            raise

    def _replay(self, request: AdmissionRequest) -> dict[str, Any] | None:
        if not request.operation_id:
            return None
        existing = self._read_operation(request.operation_id)
        if existing is None:
            return None
        if (str(existing.get("expected_current_version_id") or "") != request.expected_current_version_id
                or (request.target_version_id
                    and str(existing.get("target_version_id") or "") != request.target_version_id)
                or (request.retirement_version_id
                    and str(existing.get("retirement_version_id") or "") != request.retirement_version_id)):
            raise PlatformError(
                "RETIREMENT_IDEMPOTENCY_CONFLICT",
                "同一操作身份对应了不同的退役请求", request.operation_id,
                "请刷新后重新预检。", 409,
            )
        task = self.handler.enqueue(
            self._repository(), self._artifacts(), project_id=self.project_id,
            operation_id=request.operation_id,
        )
        return {
            "ok": True,
            "operation_id": request.operation_id,
            "task_id": task.task_id,
            "action": str(existing.get("action")),
            "stage": str(existing.get("stage")),
            "idempotent": True,
            "algorithm_revision": int(existing.get("expected_algorithm_revision") or 0),
            "retirement_version_id": str(existing.get("retirement_version_id") or ""),
            "target_version_id": str(existing.get("target_version_id") or ""),
            "execution_enabled": True,
        }

    def admit_preflight(self, preflight: Mapping[str, Any], request: AdmissionRequest) -> dict[str, Any]:
        if not self.execution_enabled:
            raise AdmissionDisabled("execution_enabled=false")
        request = request.validated()
        if not isinstance(preflight, Mapping) or preflight.get("ok") is not True:
            raise PlatformError(
                "RETIREMENT_PREFLIGHT_INVALID", "退役预检结果无效", "", "请重新预检。", 409,
            )
        if str(preflight.get("mode") or "") != "confirmed":
            raise PlatformError(
                "RETIREMENT_PREFLIGHT_NOT_CONFIRMED", "只有 Confirmed 预检可以建立退役", "", "", 409,
            )
        identity = dict(preflight.get("identity") or {})
        algorithm_id = str(identity.get("algorithm_id") or "")
        if str(identity.get("project_id") or "") != str(self.project_id):
            raise PlatformError(
                "RETIREMENT_PREFLIGHT_SCOPE_MISMATCH", "预检不属于当前项目", "", "", 409,
            )
        if not algorithm_id:
            raise PlatformError("RETIREMENT_PREFLIGHT_SCOPE_MISMATCH", "预检缺少算法身份", "", "", 409)
        action = str(preflight.get("action") or "")
        if action not in ACTIONS:
            raise PlatformError("RETIREMENT_ACTION_INVALID", "退役动作非法", action, "", 409)
        # A second, different submission while one operation is live is refused for
        # the real reason, not for a digest difference caused by that live gate.
        if any(str(row.get("code") or "") == "RETIREMENT_ALREADY_IN_PROGRESS"
               for row in preflight.get("blockers") or []):
            raise PlatformError(
                "RETIREMENT_ALREADY_IN_PROGRESS", "该算法已有未完成的退役操作",
                str(identity.get("algorithm_id") or ""), "请先完成或核对现有退役操作。", 409,
            )
        # The confirmation must name this exact preflight: a later Revision, a stale
        # panel or a hand-edited payload cannot authorise a different plan.
        if request.preflight_revision != preflight.get("algorithm_revision"):
            raise PlatformError(
                "ALGORITHM_REVISION_CONFLICT", "算法已发生变化",
                f"confirmed={request.preflight_revision}; preflight={preflight.get('algorithm_revision')}",
                "请重新预检。", 409,
            )
        if request.preflight_digest != preflight_digest(preflight):
            raise PlatformError(
                "RETIREMENT_PREFLIGHT_DIGEST_MISMATCH", "确认的预检内容与当前预检不一致", "",
                "请重新预检并确认。", 409,
            )
        if request.expected_current_version_id != str(preflight.get("persisted_current_version_id") or ""):
            raise PlatformError(
                "EXPECTED_CURRENT_MISMATCH", "确认的当前版本与预检不一致", "", "请刷新后重试。", 409,
            )
        if action == "rollback" and request.target_version_id and (
            request.target_version_id != str(preflight.get("authoritative_previous_version_id") or "")
        ):
            raise PlatformError(
                "CROSS_VERSION_ROLLBACK_FORBIDDEN", "只允许回退到上一相邻存续版本", request.target_version_id, "", 409,
            )

        operation_id = str(request.operation_id or "").strip() or str(uuid.uuid4())
        task_id = self.handler.task_id(str(self.project_id), operation_id)
        lease_owner = self.handler.lease_owner(task_id, 1)
        prepared = prepare_from_confirmed_preflight(
            self.store, preflight=preflight, operator=self.operator, lease_owner=lease_owner,
            operation_id=operation_id, expected_algorithm_revision=request.preflight_revision,
            **({"now": self._now()} if self._now is not None else {}),
        )
        task = self.handler.enqueue(
            self._repository(), self._artifacts(), project_id=str(self.project_id),
            operation_id=operation_id,
        )
        return {
            "ok": True,
            "operation_id": operation_id,
            "task_id": task.task_id,
            "action": action,
            "stage": str(prepared["operation"]["stage"]),
            "idempotent": bool(prepared.get("idempotent")),
            "algorithm_revision": int(prepared["plan"]["expected_algorithm_revision"]),
            "retirement_version_id": str(prepared["plan"]["retirement_version_id"]),
            "target_version_id": str(prepared["plan"]["target_version_id"]),
            "execution_enabled": True,
        }

    def recover(self, *, project_id: str, limit: int = 20) -> dict[str, Any]:
        """Restore Tasks whose admission committed but whose row did not."""
        if not self.execution_enabled:
            raise AdmissionDisabled("execution_enabled=false")
        if str(project_id) != self.project_id:
            raise PlatformError("RETIREMENT_PREFLIGHT_SCOPE_MISMATCH", "项目身份不一致", "", "", 409)
        task_ids = self.handler.recover_pending_admissions(
            self._repository(), self._artifacts(), project_id=project_id, limit=limit,
        )
        return {"ok": True, "recovered_task_ids": task_ids}
