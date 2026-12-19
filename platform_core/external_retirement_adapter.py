"""Isolated CHANG_LIAN retirement adapter (RET-02).

The retirement driver (`version_retirement_service.execute_prepared_retirement`)
needs exactly two operations from a provider: send one irreversible delete, and
later prove by read-only queries what the provider now holds. This module supplies
those two operations for CHANG_LIAN without inventing provider behaviour:

* every identity the adapter touches is frozen at construction time - provider
  connection fingerprint, product ID, analysis ID, version ID and weight IDs;
* the adapter refuses to act when the live client no longer matches the frozen
  connection, so a credential or tenant switch cannot delete another tenant's
  version;
* absence is only reported after an explicitly bounded, complete page walk that
  also answers by product and by analysis; an incomplete walk reports
  ``present=None`` (unknown) and never "gone";
* Weight deletion is *not* assumed. The version-delete cascade is documented but
  unverified, so a residue blocks the operation until the weight contract is
  explicitly declared verified;
* the delete is a single request with no retry, and every exception propagates so
  the driver records an UNKNOWN outcome instead of guessing.

No production route constructs this adapter; it is injected by the isolated
worker/tests only. Calling a real provider is out of scope for this batch.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .errors import PlatformError

_VERSION_ID_FIELDS = ("algoVersionId", "algoVersionID", "algoVersionIds", "versionId", "id")
_WEIGHT_ID_FIELDS = ("weightId", "weightID", "algorithmWeightId", "id")
MAX_PAGES = 200


def _value_from(row: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in row and row[key] not in (None, ""):
            return row[key]
    return None


def _items(value: Any) -> list[dict[str, Any]]:
    from .external_algorithm_platform import extract_items

    return extract_items(value)


def _total(value: Any) -> int | None:
    """Declared total from a paged envelope, read before ``data`` is unwrapped."""
    candidates: list[Mapping[str, Any]] = []
    if isinstance(value, Mapping):
        candidates.append(value)
        for key in ("page", "pagination", "data", "result"):
            nested = value.get(key)
            if isinstance(nested, Mapping):
                candidates.append(nested)
    for container in candidates:
        for key in ("total", "totalCount", "totalElements", "count"):
            candidate = container.get(key)
            if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate >= 0:
                return candidate
    return None


def _connection_fingerprint(client: Any) -> str:
    """Same formula the sync cursor already uses, so the two cannot disagree."""
    from .external_algorithm_platform import _connection_fingerprint as fingerprint

    return fingerprint(client)


@dataclass(frozen=True)
class RetirementRemoteIdentity:
    """Everything the adapter is allowed to touch, frozen before the first send."""

    connection_fingerprint: str
    external_product_id: str
    external_version_id: str
    external_analysis_id: str = ""
    external_weight_ids: Sequence[str] = ()
    local_algorithm_id: str = ""
    local_version_id: str = ""
    provider: str = "CHANG_LIAN"

    def __post_init__(self) -> None:
        missing = [
            name for name in ("connection_fingerprint", "external_product_id", "external_version_id")
            if not str(getattr(self, name) or "").strip()
        ]
        if missing:
            raise ValueError(f"远端退役身份不完整：{','.join(missing)}")
        if str(self.provider).upper() != "CHANG_LIAN":
            raise ValueError("该适配器只处理 CHANG_LIAN 提供商")

    @property
    def weight_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(
            str(value).strip() for value in self.external_weight_ids if str(value or "").strip()
        ))


@dataclass(frozen=True)
class RemoteObservation:
    """Result of one read-only reconciliation."""

    operation_id: str
    external_version_id: str
    present: bool | None
    retired: bool = False
    weight_residue: Sequence[str] = field(default_factory=tuple)
    incomplete_reason: str = ""

    def as_receipt(self) -> dict[str, Any]:
        """The contract the retirement driver accepts for REMOTE_RETIRED."""
        receipt: dict[str, Any] = {
            "operation_id": self.operation_id,
            "external_version_id": self.external_version_id,
            "retired": self.retired,
            "present": self.present,
        }
        if self.weight_residue:
            receipt["weight_residue"] = list(self.weight_residue)
        if self.incomplete_reason:
            receipt["incomplete_reason"] = self.incomplete_reason
        return receipt


class ChangLianRetirementAdapter:
    """Frozen-identity provider retirement adapter (isolated use only)."""

    def __init__(
        self,
        client: Any,
        identity: RetirementRemoteIdentity,
        *,
        weight_removal_contract_verified: bool = False,
        page_size: int = 100,
    ):
        self.client = client
        self.identity = identity
        self.weight_removal_contract_verified = bool(weight_removal_contract_verified)
        self.page_size = max(1, min(500, int(page_size)))

    # -- identity ---------------------------------------------------------
    def assert_connection(self) -> None:
        live = _connection_fingerprint(self.client)
        if not live or live != self.identity.connection_fingerprint:
            raise PlatformError(
                "REMOTE_CONNECTION_CONFLICT",
                "当前连接身份与退役冻结身份不一致",
                live or "<empty>",
                "请恢复原连接配置后重新预检。",
                409,
            )

    # -- read -------------------------------------------------------------
    def _paged_version_ids(self, product_id: str) -> tuple[list[str], int | None, str]:
        """Walk the documented paged list; report the observed ids and completeness."""
        ids: list[str] = []
        total: int | None = None
        for page_number in range(1, MAX_PAGES + 1):
            body = self.client.version_page(
                page_num=page_number, page_size=self.page_size, productId=product_id,
            )
            rows = _items(body)
            page_total = _total(body)
            if page_total is not None:
                total = page_total
            if not rows:
                if total is not None and total > len(set(ids)):
                    return ids, total, f"分页提前结束：仅读到 {len(set(ids))} 条，声明总量 {total}"
                return ids, total, ""
            for row in rows:
                identity = _value_from(row, *_VERSION_ID_FIELDS)
                if identity not in (None, ""):
                    ids.append(str(identity))
            if len(rows) < self.page_size:
                if total is not None and total != len(set(ids)):
                    return ids, total, f"分页返回 {len(set(ids))} 条，与声明总量 {total} 不一致"
                return ids, total, ""
        return ids, total, "远端版本分页超过上限，无法证明查询完整"

    def _version_ids(self) -> tuple[list[str], str]:
        observed: list[str] = []
        for body in (
            self.client.version_list_by_product(self.identity.external_product_id),
            self.client.version_list_by_analysis(self.identity.external_analysis_id)
            if self.identity.external_analysis_id else None,
        ):
            if body is None:
                continue
            for row in _items(body):
                identity = _value_from(row, *_VERSION_ID_FIELDS)
                if identity not in (None, ""):
                    observed.append(str(identity))
        paged, total, reason = self._paged_version_ids(self.identity.external_product_id)
        if reason:
            return [], reason
        observed.extend(paged)
        unique = list(dict.fromkeys(observed))
        if total is not None and len(set(paged)) != total:
            # The paged walk is the completeness anchor; a mismatch is unknown.
            return unique, f"分页返回 {len(set(paged))} 条，与声明总量 {total} 不一致"
        return unique, ""

    def _weight_ids(self, external_version_id: str) -> tuple[list[str], str]:
        body = self.client.weight_list_by_version(external_version_id)
        rows = _items(body)
        ids = [
            str(value) for value in (
                _value_from(row, *_WEIGHT_ID_FIELDS) for row in rows
            ) if value not in (None, "")
        ]
        return ids, ""

    def read(self, operation_id: str, external_version_id: str) -> dict[str, Any]:
        self.assert_connection()
        if external_version_id != self.identity.external_version_id:
            raise PlatformError(
                "REMOTE_VERSION_IDENTITY_MISMATCH", "远端版本与冻结身份不一致",
                external_version_id, "", 409,
            )
        ids, reason = self._version_ids()
        if reason:
            return RemoteObservation(
                operation_id, external_version_id, present=None, incomplete_reason=reason,
            ).as_receipt()
        if external_version_id in ids:
            return RemoteObservation(
                operation_id, external_version_id, present=True,
            ).as_receipt()
        residue, weight_reason = self._weight_ids(external_version_id)
        if weight_reason:
            return RemoteObservation(
                operation_id, external_version_id, present=None, incomplete_reason=weight_reason,
            ).as_receipt()
        if residue:
            return RemoteObservation(
                operation_id, external_version_id, present=False, weight_residue=tuple(residue),
            ).as_receipt()
        return RemoteObservation(operation_id, external_version_id, present=False, retired=True).as_receipt()

    # -- send -------------------------------------------------------------
    def send(self, operation_id: str, external_version_id: str, assert_authorized) -> None:
        """One irreversible delete. Never retried here; the driver owns the outcome."""
        self.assert_connection()
        if external_version_id != self.identity.external_version_id:
            raise PlatformError(
                "REMOTE_VERSION_IDENTITY_MISMATCH", "远端版本与冻结身份不一致",
                external_version_id, "", 409,
            )
        # The last durable check sits immediately before the side effect: after a
        # takeover the old owner must not reach the provider call.
        assert_authorized()
        self.client.version_remove([external_version_id])
        if self.weight_removal_contract_verified:
            weights = self.identity.weight_ids
            if weights:
                self.client.weight_remove(list(weights))

    # -- provider-agnostic helpers ---------------------------------------
    def describe(self) -> dict[str, Any]:
        """Public, credential-free projection for diagnostics."""
        return {
            "provider": self.identity.provider,
            "connection_fingerprint": self.identity.connection_fingerprint,
            "external_product_id": self.identity.external_product_id,
            "external_analysis_id": self.identity.external_analysis_id,
            "external_version_id": self.identity.external_version_id,
            "external_weight_ids": list(self.identity.weight_ids),
            "weight_removal_contract_verified": self.weight_removal_contract_verified,
        }


def iter_remote_ids(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """Extract stable ids from a provider payload without trusting display names."""
    return [
        str(value) for value in (_value_from(row, *_VERSION_ID_FIELDS) for row in rows)
        if value not in (None, "")
    ]
