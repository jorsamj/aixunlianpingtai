"""Worker-side bounded resource resolution and low-frequency training telemetry.

The estimate is deliberately conservative, not a hardware benchmark. Unknown
telemetry is retained as null and never treated as evidence for GPU sharing.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sqlite3
import sys
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .annotations import atomic_write_json
from .gpu_resources import sample_gpus
from .training_resource_policy import (
    GIB,
    resource_shortage,
    model_memory_components,
    precision_policy,
    resource_profile_config,
)


# Facts that belong to exactly one execution attempt. A retried task reuses the
# same metrics store, so these may never be inherited by a different attempt:
# the previous identity is preserved as history and then cleared.
_ATTEMPT_SCOPED_SUMMARY_KEYS = (
    "best_epoch", "best_epoch_fitness", "best_epoch_phase",
    "best_checkpoint_epoch", "best_checkpoint_phase", "best_checkpoint_fitness",
    "last_checkpoint_epoch", "last_checkpoint_phase", "last_checkpoint_fitness",
    "last_checkpoint_history",
    "final_validation", "final_validations", "checkpoint_history",
)


def _summary_dict(value):
    try:
        summary = json.loads(value) if value else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return summary if isinstance(summary, dict) else {}


def host_resources():
    cores = os.cpu_count() or 1
    try:
        cores = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        pass
    available = None
    try:
        import psutil
        available = int(psutil.virtual_memory().available)
        affinity = psutil.Process().cpu_affinity()
        cores = min(cores, len(affinity))
    except (ImportError, AttributeError, OSError):
        pass
    return max(1, cores), available


def _read_positive_int(path):
    try:
        raw = Path(path).read_text(encoding="utf-8").strip()
        if not raw or raw == "max":
            return None
        value = int(raw)
        return value if value > 0 else None
    except (OSError, TypeError, ValueError):
        return None


def host_resource_snapshot():
    """Read execution-node CPU/RAM truth, respecting a tighter cgroup v2 limit.

    Swap is intentionally absent: it is recovery headroom, not usable training
    memory.  The resolver runs inside the selected Worker environment, so this
    sample belongs to the actual execution node instead of the controller.
    """
    cores, available = host_resources()
    host_total = None
    try:
        import psutil
        host_total = int(psutil.virtual_memory().total)
    except (ImportError, AttributeError, OSError):
        pass
    host_available = max(0, int(available or 0))
    effective = host_available
    cgroup_limit = cgroup_current = cgroup_headroom = None
    source = "host"
    if os.name != "nt":
        try:
            relative = ""
            for line in Path("/proc/self/cgroup").read_text(encoding="utf-8").splitlines():
                parts = line.split(":", 2)
                if len(parts) == 3 and parts[0] == "0":
                    relative = parts[2].lstrip("/")
                    break
            scope = Path("/sys/fs/cgroup") / relative
            cgroup_limit = _read_positive_int(scope / "memory.max")
            cgroup_current = _read_positive_int(scope / "memory.current")
            if cgroup_limit is not None and cgroup_current is not None:
                cgroup_headroom = max(0, cgroup_limit - cgroup_current)
                if available is None or cgroup_headroom < effective:
                    effective = cgroup_headroom
                    source = "cgroup_v2"
        except OSError:
            pass
    return {
        "cpu_cores": max(1, int(cores)),
        "host_available_bytes": host_available,
        "host_total_bytes": host_total,
        "cgroup_limit_bytes": cgroup_limit,
        "cgroup_current_bytes": cgroup_current,
        "cgroup_headroom_bytes": cgroup_headroom,
        "effective_available_bytes": (None if available is None and cgroup_headroom is None
                                      else max(0, int(effective or 0))),
        "memory_source": source,
        "sampled_at": datetime.now(timezone.utc).isoformat(),
    }


_HOST_MEMORY_FRACTIONS = {
    "stability": 0.56,
    "balanced": 0.64,
    "performance": 0.72,
}


def plan_host_training_resources(
    request, context, *, profile, batch, workers, cache, snapshot, concurrency=1,
    activation_precision_factor=None, prefer_loader_parallelism=False,
):
    """Jointly bound Batch/DataLoader memory without hard-coded 32/2 values."""
    available = max(0, int(snapshot.get("effective_available_bytes") or 0))
    concurrency = max(1, int(concurrency or 1))
    profile_fraction = _HOST_MEMORY_FRACTIONS[profile]
    budget = int((available / concurrency) * profile_fraction)
    train_images = max(1, int(context.get("train_image_count") or 1))
    decoded = context.get("decoded_dataset_bytes")
    decoded = max(0, int(decoded)) if decoded is not None else 0
    imgsz = max(128, int(request.get("imgsz") or 640))
    raw_sample_bytes = imgsz * imgsz * 3
    decoded_per_image = int(decoded / train_images) if decoded else 0
    # decoded_dataset_bytes may cover train/val/test while train_image_count is
    # train-only. Keep measured evidence useful without allowing that mismatch
    # to inflate one image into hundreds of MiB.
    sample_bytes = max(raw_sample_bytes, min(decoded_per_image, raw_sample_bytes * 4))
    prefetch = min(4, max(1, int(request.get("prefetch_factor") or 2)))
    precision = str(request.get("precision") or "auto").strip().lower()
    precision_factor = (
        max(1.0, float(activation_precision_factor))
        if activation_precision_factor is not None
        else (2.0 if precision == "fp32" or request.get("amp") is False else 1.0)
    )
    dataset_bytes = max(0, int(context.get("dataset_bytes") or 0))
    metadata = min(2 * GIB, int(dataset_bytes * 0.10))
    trainer_base = 4 * GIB + metadata
    cache_bytes = int(decoded * 1.15) if cache == "ram" else 0

    def estimate(candidate_batch, candidate_workers):
        # Main-process tensors plus augmented/pinned copies. DataLoader workers
        # may each retain `prefetch_factor` complete batches in shared memory.
        batch_workspace = int(sample_bytes * candidate_batch * 8 * precision_factor)
        per_worker = int(320 * 1024 ** 2 + sample_bytes * candidate_batch * prefetch * 6 * precision_factor)
        total = trainer_base + cache_bytes + batch_workspace + per_worker * candidate_workers
        return total, batch_workspace, per_worker

    totals = [int(value) for value in (snapshot.get("host_total_bytes"), snapshot.get("cgroup_limit_bytes"))
              if value is not None and int(value) > 0]
    capacity = int(min(totals) * profile_fraction) if totals else None
    manual = str(request.get("resource_strategy") or "auto") == "manual"
    selected_batch = max(1, int(batch))
    selected_workers = max(0, int(workers))
    estimated, batch_workspace, per_worker = estimate(selected_batch, selected_workers)
    requested_estimated = estimated
    if not manual and prefer_loader_parallelism and selected_workers > 0 and estimated > budget:
        # A VRAM-maximized batch can starve the input pipeline: the old host
        # planner discarded all workers before considering a smaller batch.
        # Preserve a modest, CPU-dependent loader lane when it fits the same
        # *unchanged* RAM ceiling. This is AUTO only; manual remains exact.
        target_workers = min(selected_workers, max(1, math.ceil(math.sqrt(selected_workers))))
        candidate_batch = selected_batch
        candidate_estimate, _, _ = estimate(candidate_batch, target_workers)
        while candidate_batch > 1 and candidate_estimate > budget:
            candidate_batch -= 1
            candidate_estimate, _, _ = estimate(candidate_batch, target_workers)
        if candidate_estimate <= budget:
            selected_batch, selected_workers = candidate_batch, target_workers
            while selected_workers < workers and estimate(selected_batch, selected_workers + 1)[0] <= budget:
                selected_workers += 1
            estimated, batch_workspace, per_worker = estimate(selected_batch, selected_workers)
    while not manual and selected_workers > 0 and estimated > budget:
        selected_workers -= 1
        estimated, batch_workspace, per_worker = estimate(selected_batch, selected_workers)
    while not manual and selected_batch > 1 and estimated > budget:
        selected_batch -= 1
        estimated, batch_workspace, per_worker = estimate(selected_batch, selected_workers)
    if estimated > budget:
        code = ("RESOURCE_HOST_MEMORY_UNKNOWN" if snapshot.get("effective_available_bytes") is None else
                "RESOURCE_MANUAL_INVALID" if manual else "RESOURCE_HOST_MEMORY_INSUFFICIENT")
        raise resource_shortage(
            code, "host RAM budget exceeded" if manual else "batch=1/workers=0 exceeds execution-node RAM budget",
            required=estimated, total=capacity,
            available=budget if snapshot.get("effective_available_bytes") is not None else None,
            error_type=ValueError if manual else RuntimeError,
        )
    return {
        "batch": selected_batch,
        "workers": selected_workers,
        "budget_bytes": budget,
        "estimated_bytes": estimated,
        "requested_estimated_bytes": requested_estimated,
        "remaining_required_bytes": max(0, estimated - trainer_base),
        "trainer_base_bytes": trainer_base,
        "batch_workspace_bytes": batch_workspace,
        "worker_bytes_each": per_worker,
        "cache_bytes": cache_bytes,
        "sample_bytes": sample_bytes,
        "prefetch_factor": prefetch,
        "profile_fraction": profile_fraction,
    }


def validate_frozen_resource_budget(resolved):
    """Second, read-only guard immediately before Trainer/DataLoader startup."""
    required = int(resolved.get("host_memory_remaining_required_bytes") or 0)
    if required <= 0:
        raise RuntimeError("RESOURCE_PREPARE_REQUIRED: frozen host-memory contract is missing")
    snapshot = host_resource_snapshot()
    available = int(snapshot.get("effective_available_bytes") or 0)
    if available < required:
        raise RuntimeError(
            "RESOURCE_HOST_MEMORY_CHANGED: execution-node RAM headroom fell below the frozen plan; "
            f"required={required}; available={available}"
        )
    return snapshot


def validate_frozen_gpu_budget(resolved, torch, *, runtime_index=0):
    """Fail before DataLoader creation if assigned GPU headroom has drifted."""
    device = str(resolved.get("assigned_device") or "").strip().lower()
    if not device.startswith("cuda:"):
        return None
    estimated = int(resolved.get("estimated_gpu_memory_bytes") or 0)
    if estimated <= 0:
        raise RuntimeError("RESOURCE_PREPARE_REQUIRED: frozen GPU memory estimate is missing")
    free, total = (int(value) for value in torch.cuda.mem_get_info(int(runtime_index)))
    reserve_floor = max(GIB, int(total * 0.05))
    required = estimated + reserve_floor
    if free < required:
        raise RuntimeError(
            "RESOURCE_GPU_MEMORY_CHANGED: assigned GPU headroom fell below the frozen plan; "
            f"required={required}; free={free}"
        )
    return {"free_bytes": free, "total_bytes": total, "required_bytes": required}


def normalize_cache(value):
    value = str(value).lower().strip()
    if value in {"false", "none", "0", ""}:
        return False
    if value in {"ram", "true", "1"}:
        return "ram"
    if value == "disk":
        return "disk"
    raise ValueError("RESOURCE_CACHE_INVALID: cache must be ram, disk, or false")


def effective_loader_resources(train_image_count, batch, workers):
    """Apply the small, stable DataLoader constraints that affect resource truth.

    Ultralytics caps the loader batch by dataset length and caps worker
    processes by the final number of loader batches, using zero workers for a
    single-batch loader. Platform CPU/profile limits are applied before this
    helper; keeping only these final constraints here avoids copying framework
    internals while ensuring the resource decision is executable.
    """
    try:
        train_images = int(train_image_count)
        candidate_batch = int(batch)
        candidate_workers = int(workers)
    except (TypeError, ValueError) as error:
        raise ValueError("RESOURCE_DATASET_INVALID: loader resources must be integers") from error
    if train_images < 1:
        raise ValueError("RESOURCE_DATASET_INVALID: train_image_count must be >= 1")
    if candidate_batch < 1:
        raise ValueError("RESOURCE_REQUEST_INVALID: effective batch must be >= 1")
    if candidate_workers < 0:
        raise ValueError("RESOURCE_REQUEST_INVALID: workers must be >= 0")

    effective_batch = min(candidate_batch, train_images)
    loader_batches = int(math.ceil(train_images / effective_batch))
    worker_batch_cap = 0 if loader_batches <= 1 else loader_batches
    effective_workers = min(candidate_workers, worker_batch_cap)
    return {
        "train_image_count": train_images,
        "candidate_batch": candidate_batch,
        "effective_batch": effective_batch,
        "candidate_workers": candidate_workers,
        "effective_workers": effective_workers,
        "loader_batches": loader_batches,
        "worker_batch_cap": worker_batch_cap,
    }


def runtime_loader_resources(trainer):
    """Read the effective runtime values from the constructed training loader."""
    loader = getattr(trainer, "train_loader", None)
    if loader is None:
        raise RuntimeError("RESOURCE_RUNTIME_MISMATCH: trainer has no train_loader")
    batch = getattr(loader, "batch_size", None)
    workers = getattr(loader, "num_workers", None)
    if batch is None or workers is None:
        raise RuntimeError("RESOURCE_RUNTIME_MISMATCH: train_loader resource truth is incomplete")
    args = getattr(trainer, "args", None)
    cache = normalize_cache(getattr(args, "cache", False))
    return {
        "runtime_batch": int(batch),
        "runtime_workers": int(workers),
        "runtime_cache": cache,
    }


def resolve_resources(request, context, model, torch):
    """Resolve bounded training resources before model.train.

    manual preserves the exact user values or fails explicitly.

    auto is platform-owned adaptive scheduling. The selected profile decides
    how aggressively the worker may use GPU memory, CPU loader workers and safe
    dataset cache. Resolution happens only before training starts; runtime
    telemetry may diagnose headroom but never changes batch size mid-run.
    """
    strategy = str(request.get("resource_strategy") or "auto").strip().lower()
    if strategy not in {"auto", "manual"}:
        raise ValueError("RESOURCE_STRATEGY_INVALID")
    profile = str(request.get("resource_profile") or "balanced").strip().lower()
    if profile not in {"balanced", "performance", "stability"}:
        raise ValueError("RESOURCE_PROFILE_INVALID")
    gpu_policy = str(request.get("gpu_policy") or "auto").strip().lower()
    if gpu_policy not in {"auto", "exclusive"}:
        raise ValueError("GPU_POLICY_UNSUPPORTED: shared GPU scheduling is not enabled")
    requested_device = str(request.get("device") or "").strip().lower()
    precision_truth = precision_policy(request, device=requested_device)
    precision = str(precision_truth["requested_precision"])
    resolved_precision = str(precision_truth["resolved_precision"])
    activation_precision_factor = float(precision_truth["activation_precision_factor"])

    requested_batch = int(request["batch"])
    requested_workers = int(request["workers"])
    requested_cache = normalize_cache(request["cache"])
    if strategy == "manual":
        if not 1 <= requested_batch <= 4096:
            raise ValueError("RESOURCE_MANUAL_INVALID: batch must be 1..4096")
        if requested_workers < 0:
            raise ValueError("RESOURCE_REQUEST_INVALID: workers must be >= 0")
    else:
        if requested_batch != -1 and not 1 <= requested_batch <= 4096:
            raise ValueError("RESOURCE_REQUEST_INVALID: auto batch must be -1 or 1..4096")
        if requested_workers < 0:
            raise ValueError("RESOURCE_REQUEST_INVALID: workers must be >= 0")

    profile_cfg = resource_profile_config(profile)

    host_snapshot = host_resource_snapshot()
    cores = int(host_snapshot["cpu_cores"])
    ram = int(host_snapshot["effective_available_bytes"] or 0)
    concurrency = max(1, int(context.get("concurrent_reservations") or 1))
    cpu_budget = max(1, cores // concurrency)
    dataset_bytes = max(0, int(context.get("dataset_bytes") or 0))
    try:
        train_image_count = int(context.get("train_image_count"))
    except (TypeError, ValueError) as error:
        raise ValueError("RESOURCE_DATASET_INVALID: train_image_count is required") from error
    if train_image_count < 1:
        raise ValueError("RESOURCE_DATASET_INVALID: train_image_count must be >= 1")
    decoded = context.get("decoded_dataset_bytes")
    decoded = max(0, int(decoded)) if decoded is not None else None
    disk = shutil.disk_usage(Path(request["data"]).parent).free
    ram_available = max(0, int(ram or 0))
    cache_budget = max(
        0,
        int(ram_available * float(profile_cfg["ram_fraction"]) / concurrency) - GIB,
    )
    disk_need = max(dataset_bytes * 8, (decoded or 0) * 2)
    local_ready = context.get("remote_cache_ready") is True
    reasons = []
    adjustments = []

    if strategy == "manual":
        batch, workers, cache = requested_batch, requested_workers, requested_cache
        if workers > cpu_budget:
            raise ValueError(f"RESOURCE_MANUAL_INVALID: workers must be 0..{cpu_budget}")
        if os.name == "nt" and workers > 4:
            raise ValueError("RESOURCE_MANUAL_INVALID: Windows supports at most 4 loader workers")
        if request.get("device") == "cpu" and workers != 0:
            raise ValueError("RESOURCE_MANUAL_INVALID: this Ultralytics CPU runtime requires workers=0")
        if cache == "ram" and (decoded is None or decoded <= 0 or decoded * 3 > cache_budget):
            if decoded is None or decoded <= 0:
                raise ValueError("RESOURCE_RAM_UNSAFE: decoded dataset size or available RAM does not support requested cache")
            totals = [int(value) for value in (host_snapshot.get("host_total_bytes"), host_snapshot.get("cgroup_limit_bytes"))
                      if value is not None and int(value) > 0]
            raise resource_shortage(
                "RESOURCE_RAM_UNSAFE", "decoded dataset size or available RAM does not support requested cache",
                required=int(decoded * 3), total=int(min(totals) * float(profile_cfg["ram_fraction"])) if totals else None,
                available=cache_budget if host_snapshot.get("effective_available_bytes") is not None else None,
                error_type=ValueError,
            )
        if cache == "disk" and (decoded is None or disk_need + 2 * GIB > disk):
            raise ValueError("RESOURCE_DISK_UNSAFE: insufficient known disk headroom for requested cache")
        reasons.append("Validated manual values; incompatible runtime changes fail explicitly")
    else:
        cap = int(profile_cfg["worker_cap"])
        if os.name == "nt":
            cap = min(cap, 4)
        cpu_loader_budget = max(0, cpu_budget - 1)
        # Divide host CPU by tasks actually reserved on this host, not by the
        # number of installed GPUs. An idle multi-GPU server should not throttle
        # a single training job before the other GPUs have work. The final
        # DataLoader batch-count cap is applied after GPU batch resolution.
        # Shared canonical resolver: reserve 4 GiB for the trainer and
        # at least 2 GiB of free host RAM for each DataLoader process.
        # Both local and Agent resource-resolution subprocesses apply this.
        ram_worker_budget = max(0, (ram_available - 4 * GIB) // (2 * GIB)) if ram_available else 0
        workers = min(cap, cpu_loader_budget, int(ram_worker_budget))
        if request.get("device") == "cpu":
            workers = 0
        reasons.append(
            f"Adaptive loader worker candidate profile={profile}; cores={cores}; "
            f"reservations={concurrency}; cap={cap}; candidate={workers}"
        )

        cache = False
        if local_ready and decoded is not None and decoded > 0 and decoded * 3 <= cache_budget:
            cache = "ram"
            reasons.append(
                f"Adaptive cache selected RAM; decoded={decoded}; safe_budget={cache_budget}"
            )
        elif local_ready and dataset_bytes > 0 and disk_need + 2 * GIB <= disk:
            cache = "disk"
            reasons.append(
                f"Adaptive cache selected disk; required={disk_need + 2 * GIB}; free={disk}; "
                f"decoded_estimate={'known' if decoded is not None else 'conservative-from-source-bytes'}"
            )
        else:
            reasons.append("Adaptive cache remains disabled because safe RAM/disk headroom is unavailable")
        if cache != requested_cache:
            adjustments.append(f"cache auto-resolved {requested_cache}->{cache}")
        batch = 1

    estimated = None
    free = total = None
    resolution_gpu_uuid = str(context.get("gpu_uuid") or "").strip() or None
    resolution_gpu_name = str(context.get("gpu_name") or "").strip() or None
    if str(request.get("device", "")).startswith("cuda:"):
        index = int(request["device"].split(":")[1])
        torch.cuda.set_device(index)
        free, total = (int(value) for value in torch.cuda.mem_get_info(index))
        properties_reader = getattr(torch.cuda, "get_device_properties", None)
        if callable(properties_reader):
            properties = properties_reader(index)
            raw_uuid = getattr(properties, "uuid", None)
            actual_uuid = str(raw_uuid).strip() if raw_uuid is not None else ""
            if (
                resolution_gpu_uuid
                and actual_uuid
                and resolution_gpu_uuid.lower().removeprefix("gpu-")
                != actual_uuid.lower().removeprefix("gpu-")
            ):
                raise RuntimeError(
                    "GPU_IDENTITY_MISMATCH: resource resolver GPU UUID differs from assignment"
                )
            if actual_uuid:
                resolution_gpu_uuid = actual_uuid
            actual_name = str(getattr(properties, "name", "") or "").strip()
            if actual_name:
                resolution_gpu_name = actual_name
        memory = model_memory_components(request, model, device=requested_device)
        fixed = int(memory["fixed_bytes"])
        per_image = int(memory["per_image_bytes"])
        other = max(0, int(context.get("other_reserved_bytes") or 0))
        reserve_floor = max(GIB, int(total * 0.05))
        available_after_other = max(0, free - other - reserve_floor)
        budget = max(0, int(available_after_other * float(profile_cfg["gpu_fraction"])))
        reserved = context.get("reserved_bytes")
        if reserved:
            budget = min(budget, int(reserved))
        if strategy == "auto":
            maximum = min(
                int(profile_cfg["batch_cap"]),
                (budget - fixed) // max(1, per_image),
            )
            if maximum < 1:
                raise resource_shortage(
                    "GPU_MEMORY_INSUFFICIENT", "batch=1 exceeds adaptive budget; no CPU fallback",
                    required=fixed + per_image,
                    total=int(max(0, total - reserve_floor) * float(profile_cfg["gpu_fraction"])),
                    available=budget,
                )
            batch = int(maximum)
            reasons.append(
                f"Adaptive batch capacity profile={profile}; gpu_fraction={profile_cfg['gpu_fraction']:.2f}; "
                f"candidate_batch={batch}"
            )
        else:
            if fixed + requested_batch * per_image > budget:
                raise resource_shortage(
                    "RESOURCE_MANUAL_INVALID", f"requested batch={requested_batch} exceeds current GPU budget",
                    required=fixed + requested_batch * per_image,
                    total=int(max(0, total - reserve_floor) * float(profile_cfg["gpu_fraction"])),
                    available=budget, error_type=ValueError,
                )
            batch = requested_batch
    elif strategy == "auto":
        batch = 1
        reasons.append("CPU assignment uses conservative batch candidate=1")
    else:
        batch = requested_batch

    # A small dataset should not become one giant optimizer update per
    # epoch merely because an exclusive GPU has spare VRAM.
    if strategy == "auto" and train_image_count < 512:
        small_set_cap = max(1, math.ceil(train_image_count / 4))
        if batch > small_set_cap:
            adjustments.append(
                f"small training set: batch capped {batch}->{small_set_cap} "
                f"to preserve >=4 loader batches per epoch when possible"
            )
            batch = small_set_cap
    host_plan = None
    if strategy == "auto":
        host_plan = plan_host_training_resources(
            request,
            context,
            profile=profile,
            batch=batch,
            workers=workers,
            cache=cache,
            snapshot=host_snapshot,
            concurrency=concurrency,
            activation_precision_factor=activation_precision_factor,
            prefer_loader_parallelism=True,
        )
        if host_plan["batch"] != batch:
            adjustments.append(
                f"batch capped {batch}->{host_plan['batch']} by execution-node host memory budget"
            )
        if host_plan["workers"] != workers:
            adjustments.append(
                f"workers capped {workers}->{host_plan['workers']} by batch-prefetch host memory budget"
            )
        batch = int(host_plan["batch"])
        workers = int(host_plan["workers"])
    candidate_batch = int(batch)
    candidate_workers = int(workers)
    loader = effective_loader_resources(train_image_count, candidate_batch, candidate_workers)
    batch = loader["effective_batch"]
    workers = loader["effective_workers"]

    if strategy == "manual":
        if batch != requested_batch:
            raise ValueError(
                f"RESOURCE_MANUAL_INVALID: requested batch={requested_batch} exceeds "
                f"train image count={train_image_count}; runtime batch would be {batch}"
            )
        if workers != requested_workers:
            raise ValueError(
                f"RESOURCE_MANUAL_INVALID: requested workers={requested_workers} exceeds "
                f"runtime loader cap={loader['worker_batch_cap']} for "
                f"{loader['loader_batches']} loader batches"
            )
        host_plan = plan_host_training_resources(
            request,
            context,
            profile=profile,
            batch=batch,
            workers=workers,
            cache=cache,
            snapshot=host_snapshot,
            concurrency=concurrency,
            activation_precision_factor=activation_precision_factor,
        )
        if host_plan["batch"] != batch or host_plan["workers"] != workers:
            raise ValueError(
                "RESOURCE_MANUAL_INVALID: host RAM budget exceeded; "
                f"requested batch={batch}, workers={workers}, "
                f"estimated={host_plan['requested_estimated_bytes']} bytes, "
                f"budget={host_plan['budget_bytes']} bytes, "
                f"suggested batch={host_plan['batch']}, workers={host_plan['workers']}; "
                f"source={host_snapshot['memory_source']}"
            )
    else:
        if candidate_batch != batch:
            adjustments.append(
                f"batch capped {candidate_batch}->{batch} by train image count {train_image_count}"
            )
        if candidate_workers != workers:
            adjustments.append(
                f"workers capped {candidate_workers}->{workers} by loader batch count "
                f"{loader['loader_batches']}"
            )
        if batch != requested_batch:
            adjustments.append(f"batch auto-resolved {requested_batch}->{batch}")
        if workers != requested_workers:
            adjustments.append(f"workers auto-resolved {requested_workers}->{workers}")
        reasons.append(
            f"DataLoader constraints train_images={train_image_count}; "
            f"effective_batch={batch}; loader_batches={loader['loader_batches']}; "
            f"worker_batch_cap={loader['worker_batch_cap']}; effective_workers={workers}"
        )
    reasons.append(
        "Execution-node host memory joint budget "
        f"source={host_snapshot['memory_source']}; available={ram}; "
        f"budget={host_plan['budget_bytes']}; estimate={host_plan['estimated_bytes']}; "
        f"batch={batch}; workers={workers}; prefetch={host_plan['prefetch_factor']}"
    )

    if str(request.get("device", "")).startswith("cuda:"):
        estimated = fixed + batch * per_image

    resolved = dict(
        resource_strategy=strategy,
        resource_profile=profile,
        gpu_policy=gpu_policy,
        precision=precision,
        requested_precision=precision,
        resolved_precision=resolved_precision,
        activation_precision_factor=activation_precision_factor,
        requested_batch=requested_batch,
        requested_workers=requested_workers,
        requested_cache=requested_cache,
        resolved_batch=batch,
        resolved_workers=workers,
        resolved_cache=cache,
        resource_candidate_batch=candidate_batch,
        resource_candidate_workers=candidate_workers,
        train_image_count=train_image_count,
        loader_batches=loader["loader_batches"],
        loader_worker_batch_cap=loader["worker_batch_cap"],
        adjustments=adjustments,
        reasons=reasons,
        estimated_gpu_memory_bytes=estimated,
        assigned_device=str(request.get("device") or "").strip() or None,
        gpu_uuid=resolution_gpu_uuid,
        gpu_name=resolution_gpu_name,
        gpu_free_bytes_at_resolution=free,
        gpu_total_bytes=total,
        target_gpu_memory_fraction=(float(profile_cfg["gpu_fraction"]) if strategy == "auto" else None),
        available_cpu_cores=cores,
        concurrent_reservations=concurrency,
        available_ram_bytes=ram,
        host_total_memory_bytes=host_snapshot.get("host_total_bytes"),
        host_memory_source=host_snapshot.get("memory_source"),
        cgroup_memory_limit_bytes=host_snapshot.get("cgroup_limit_bytes"),
        cgroup_memory_current_bytes=host_snapshot.get("cgroup_current_bytes"),
        cgroup_memory_headroom_bytes=host_snapshot.get("cgroup_headroom_bytes"),
        host_memory_budget_bytes=host_plan["budget_bytes"],
        estimated_host_memory_bytes=host_plan["estimated_bytes"],
        host_memory_remaining_required_bytes=host_plan["remaining_required_bytes"],
        host_memory_trainer_base_bytes=host_plan["trainer_base_bytes"],
        host_memory_batch_workspace_bytes=host_plan["batch_workspace_bytes"],
        host_memory_worker_bytes_each=host_plan["worker_bytes_each"],
        host_memory_cache_bytes=host_plan["cache_bytes"],
        host_memory_sample_bytes=host_plan["sample_bytes"],
        host_memory_prefetch_factor=host_plan["prefetch_factor"],
        host_memory_profile_fraction=host_plan["profile_fraction"],
        dataset_bytes=dataset_bytes,
        decoded_dataset_bytes=decoded,
        sampled_at=host_snapshot.get("sampled_at") or datetime.now(timezone.utc).isoformat(),
    )
    print(
        "[资源决议] "
        f"strategy={strategy}; profile={profile}; "
        f"requested(batch={requested_batch}, workers={requested_workers}, cache={requested_cache}); "
        f"effective(batch={batch}, workers={workers}, cache={cache}); "
        f"adjustments={adjustments or ['none']}",
        # Diagnostics never share stdout with a machine-readable command result.
        file=sys.stderr,
        flush=True,
    )
    return resolved


def diagnose_window(samples, oom=False):
    """Deterministic 30-second window; missing evidence never enables sharing."""
    if oom:
        return {"code": "memory_pressure_oom", "cpu_bottleneck": None, "io_bottleneck": None}
    if len(samples) < 6:
        return {"code": "insufficient_samples", "cpu_bottleneck": None, "io_bottleneck": None}
    def mean(key):
        values = [row[key] for row in samples if row.get(key) is not None]
        return sum(values) / len(values) if len(values) == len(samples) else None
    gpu, cpu, io, memory = (mean(key) for key in ("gpu_utilization", "cpu_percent", "io_wait_percent", "gpu_memory_percent"))
    cpu_busy = cpu >= 85 if cpu is not None else None
    io_busy = io >= 15 if io is not None else None
    if memory is not None and memory >= 90:
        code = "memory_pressure"
    elif gpu is None:
        code = "telemetry_unavailable"
    elif gpu < 50 and cpu_busy:
        code = "cpu_bottleneck"
    elif gpu < 50 and io_busy:
        code = "io_bottleneck"
    elif gpu >= 70:
        code = "healthy_utilization"
    elif gpu < 50 and cpu_busy is False and io_busy is False and memory is not None and memory < 65:
        code = "batch_headroom"
    else:
        code = "data_pipeline_or_unknown"
    return dict(code=code, cpu_bottleneck=cpu_busy, io_bottleneck=io_busy,
                gpu_utilization=gpu, gpu_memory_percent=memory, window_samples=len(samples))


def _latest_attempt_epochs(epochs, summary_attempt=None):
    """Keep only the newest recorded execution attempt of one task metrics store.

    A retried task reuses the same ``training-metrics.sqlite3``, so rows from the
    previous attempt would otherwise mix into the current curve. Rows written by
    older workers carry no ``attempt``; they stay readable and are never dropped
    merely because a newer attempt exists.
    """
    attempts = [row.get('attempt') for row in epochs
                if isinstance(row, dict) and type(row.get('attempt')) is int]
    if not attempts:
        return epochs
    newest = max(attempts)
    if type(summary_attempt) is int and summary_attempt > newest:
        newest = summary_attempt
    selected = [row for row in epochs
                if not (isinstance(row, dict) and type(row.get('attempt')) is int) or row['attempt'] == newest]
    return selected


def read_metrics(path, *, include_history=False):
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=1)) as db, db:
            row = db.execute("SELECT value FROM summary WHERE id=1").fetchone()
            result = json.loads(row[0]) if row else {}
            if include_history:
                tables = {item[0] for item in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if 'epochs' in tables:
                    epochs = [json.loads(item[0]) for item in reversed(list(
                        db.execute('SELECT value FROM epochs ORDER BY id DESC LIMIT 1000')))]
                    result['epochs'] = _latest_attempt_epochs(epochs, result.get('attempt'))
                    result['epoch_attempt'] = max(
                        (row['attempt'] for row in epochs
                         if isinstance(row, dict) and type(row.get('attempt')) is int), default=None)
                if 'samples' in tables:
                    result['samples'] = [json.loads(item[0]) for item in reversed(list(
                        db.execute('SELECT value FROM samples ORDER BY id DESC LIMIT 720')))]
        return result
    except (sqlite3.Error, ValueError, OSError):
        return {}


def _finite_float(value):
    try:
        if hasattr(value, "item"):
            value = value.item()
        number = float(value)
    except (TypeError, ValueError, RuntimeError):
        return None
    return number if math.isfinite(number) else None


def _numeric_mapping(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for key, raw in value.items():
        number = _finite_float(raw)
        if number is not None:
            result[str(key)] = round(number, 6)
    return result


def _loss_snapshot(trainer):
    names = [str(value) for value in (getattr(trainer, "loss_names", ()) or ())]
    raw = getattr(trainer, "tloss", None)
    if raw is None:
        return {}
    try:
        if hasattr(raw, "detach"):
            raw = raw.detach()
        if hasattr(raw, "cpu"):
            raw = raw.cpu()
        if hasattr(raw, "tolist"):
            raw = raw.tolist()
        values = list(raw) if isinstance(raw, (list, tuple)) else [raw]
    except (TypeError, RuntimeError):
        return {}
    result = {}
    for index, value in enumerate(values):
        number = _finite_float(value)
        if number is None:
            continue
        key = names[index] if index < len(names) else f"loss_{index}"
        result[key] = round(number, 6)
    return result


def _learning_rate_snapshot(trainer):
    current = _numeric_mapping(getattr(trainer, "lr", None))
    if current:
        return current
    optimizer = getattr(trainer, "optimizer", None)
    groups = getattr(optimizer, "param_groups", ()) if optimizer is not None else ()
    result = {}
    for index, group in enumerate(groups or ()):
        if not isinstance(group, dict):
            continue
        number = _finite_float(group.get("lr"))
        if number is not None:
            result[f"lr/pg{index}"] = round(number, 10)
    return result


def _trainer_total_epochs(trainer, completed, *, offset=0):
    """Return the cumulative planned epoch target for the bound segment.

    ``trainer.epochs`` only counts the epochs of the *current* segment. Once an
    ``epoch_offset`` places that segment after already-completed epochs, the
    cumulative target is ``offset + planned``; using the bare plan would make
    the reported total grow with the current epoch and understate the run.
    ``completed`` is already expressed in the cumulative coordinate system.
    """
    planned = getattr(trainer, "epochs", None)
    if planned is None:
        planned = getattr(getattr(trainer, "args", None), "epochs", None)
    try:
        planned_total = max(0, int(planned)) + max(0, int(offset or 0))
    except (TypeError, ValueError):
        return int(completed)
    return max(int(completed), planned_total)


def _finite_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _file_stamp(path):
    """Cheap identity of a checkpoint file, used to detect a real rewrite."""
    try:
        stat = Path(path).stat()
    except (OSError, TypeError):
        return None
    return (int(stat.st_size), int(stat.st_mtime_ns))


def _trainer_best_epoch(trainer):
    """Return the recorded best epoch, or None when no epoch is known yet.

    Ultralytics 8.x keeps the best epoch on EarlyStopping
    (``trainer.stopper.best_epoch``), already 1-based: ``BaseTrainer._do_train``
    calls ``self.stopper(epoch + 1, self.fitness)`` before ``on_fit_epoch_end``.
    ``best_epoch == 0`` means no improvement has been recorded, so it must stay
    unknown instead of being turned into epoch 1.
    """
    stopper = getattr(trainer, "stopper", None)
    recorded = getattr(stopper, "best_epoch", None)
    if type(recorded) is int and recorded > 0:
        return recorded
    # Compatibility for trainers that publish their own 0-based counter.
    legacy = getattr(trainer, "best_epoch", None)
    if type(legacy) is int and legacy >= 0:
        return legacy + 1
    return None


def checkpoint_binding(path, summary, *, allow_post_save_rewrite=False, role="best"):
    """Bind one archived weight file to the recorder's own save evidence.

    A file name or a fresh mtime is not proof of which epoch produced the
    weights. The recorder captures the path, size and nanosecond mtime of every
    real ``best.pt`` and ``last.pt`` save (and the checkpoint file each
    ``final_eval`` validated), so an archived file is bound only when it is
    still that exact version. The archived copy's own SHA256 is computed by the
    finalization owner; this function only answers *which* recorded save the
    bytes belong to.

    ``allow_post_save_rewrite`` is reserved for the hardened finalization path:
    the runtime stops the trainer as soon as Ultralytics logs
    ``Optimizer stripped from .../best.pt`` and validates that rewritten copy in
    a separate process. In that one documented case the last recorded save of the
    same path is the origin of the rewritten file, so the binding reports a
    ``post_save_rewrite`` identity with the recorded epoch instead of guessing.
    """
    role = "last" if str(role or "").lower() == "last" else "best"
    history_key = "last_checkpoint_history" if role == "last" else "checkpoint_history"
    history_evidence = "last_checkpoint_history" if role == "last" else "checkpoint_history"
    path_field = "last_path" if role == "last" else "best_path"
    binding = {
        "identity": "unrecorded",
        "phase": None,
        "checkpoint_epoch": None,
        "checkpoint_fitness": None,
        "recorded_at": None,
        "evidence": None,
        "derived_from_epoch": None,
        "rewritten_by_final_eval": False,
        "rewritten_after_save": False,
    }
    if not isinstance(summary, dict):
        return binding
    stamp = _file_stamp(path)
    try:
        target = str(Path(path).resolve())
    except (OSError, TypeError):
        target = None
    if target is None:
        return binding
    candidates = []
    for row in summary.get(history_key) or ():
        if isinstance(row, dict):
            candidates.append((history_evidence, row, "recorded_save",
                               row.get("recorded_at")))
    if role == "best":
        for row in summary.get("final_validations") or ():
            checkpoint = row.get("checkpoint") if isinstance(row, dict) else None
            if isinstance(checkpoint, dict):
                candidates.append(("final_validation", checkpoint, "final_validation_model",
                                   row.get("at")))
    path_matched = None
    for evidence, row, identity, recorded_at in candidates:
        recorded_path = row.get(path_field)
        if not recorded_path:
            continue
        try:
            recorded = str(Path(recorded_path).resolve())
        except (OSError, TypeError):
            continue
        if recorded != target:
            continue
        if (stamp is not None and row.get("size_bytes") == stamp[0]
                and row.get("mtime_ns") == stamp[1]):
            if evidence in {"checkpoint_history", "last_checkpoint_history"}:
                recorded_epoch = row.get("epoch")
                recorded_fitness = row.get("fitness")
                rewritten_by_final_eval = bool(row.get("rewritten_by_final_eval"))
                if rewritten_by_final_eval:
                    binding["derived_from_epoch"] = row.get("derived_from_epoch")
                    binding["rewritten_by_final_eval"] = True
                    binding["rewritten_after_save"] = True
            else:
                # final_eval validated a strip_optimizer rewrite of the save;
                # its epoch is the originating recorded save, never guessed.
                recorded_epoch = row.get("checkpoint_epoch")
                recorded_fitness = row.get("checkpoint_fitness")
                binding["derived_from_epoch"] = row.get("derived_from_epoch")
                binding["rewritten_by_final_eval"] = bool(
                    row.get("rewritten_by_final_eval"))
            binding.update(
                identity="post_save_rewrite" if (
                    evidence in {"checkpoint_history", "last_checkpoint_history"}
                    and bool(row.get("rewritten_by_final_eval"))) else identity,
                phase=row.get("phase"),
                checkpoint_epoch=recorded_epoch if type(recorded_epoch) is int else None,
                checkpoint_fitness=_finite_float(recorded_fitness),
                recorded_at=recorded_at,
                evidence=evidence,
            )
            return binding
        # Remember the latest recorded save for this path in case a documented
        # post-save rewrite is allowed below.
        path_matched = (evidence, row, recorded_at)
    if path_matched is not None:
        evidence, row, recorded_at = path_matched
        if allow_post_save_rewrite and evidence == history_evidence:
            binding.update(
                identity="post_save_rewrite",
                phase=row.get("phase"),
                checkpoint_epoch=row.get("epoch") if type(row.get("epoch")) is int else None,
                checkpoint_fitness=_finite_float(row.get("fitness")),
                recorded_at=recorded_at,
                evidence=history_evidence,
                derived_from_epoch=row.get("epoch"),
                rewritten_after_save=True,
            )
            return binding
        # The recorded checkpoint was rewritten after the save the recorder saw;
        # the bytes are not that evidence, so no epoch may be claimed.
        binding["identity"] = "stamp_mismatch"
        binding["evidence"] = evidence
        return binding
    # Historical stores wrote only the summary identity, with no per-save row.
    # A store that does have per-save history must not fall back: the file is
    # simply not one of the recorded saves.
    if role == "best":
        recorded_epoch = summary.get("best_checkpoint_epoch")
        if not candidates and type(recorded_epoch) is int:
            binding.update(
                identity="legacy_summary",
                phase=summary.get("best_checkpoint_phase"),
                checkpoint_epoch=recorded_epoch,
                checkpoint_fitness=_finite_float(summary.get("best_checkpoint_fitness")),
                evidence="summary",
            )
    return binding


class TrainingMetrics:
    def __init__(self, path, resolved, gpu_uuid=None, interval=5, task_id=None, attempt=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.resolved = dict(resolved)
        self.attempt = attempt if type(attempt) is int and attempt >= 0 else None
        if self.attempt is not None:
            # Bound to every summary/epoch row so a retried attempt is separable.
            self.resolved['attempt'] = self.attempt
        self.gpu_uuid = gpu_uuid
        self.task_id = str(task_id or resolved.get("task_id") or "") or None
        self.interval = max(5, float(interval))
        self.started = time.monotonic()
        self.epoch_started = self.started
        self.epoch_duration = self.images_per_second = None
        self.epoch_durations = []
        self.latest_epoch = None
        self.epoch_offset = 0
        self.phase = "training"
        self.final_eval_active = False
        self.final_validation = None
        self.best_checkpoint_epoch = None
        self.best_checkpoint_phase = None
        self.last_checkpoint_epoch = None
        self.last_checkpoint_phase = None
        self._trainer = None
        self.oom = False
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.psutil = None
        self.process_tree_peak_bytes = 0
        try:
            import psutil
            self.psutil = psutil
            psutil.cpu_percent()
        except ImportError:
            pass
        with closing(self.connect()) as db, db:
            db.executescript("CREATE TABLE IF NOT EXISTS samples (id INTEGER PRIMARY KEY, value TEXT NOT NULL);"
                             "CREATE TABLE IF NOT EXISTS summary (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL);"
                             "CREATE TABLE IF NOT EXISTS epochs (id INTEGER PRIMARY KEY, value TEXT NOT NULL);")
        self._isolate_attempt()
        self.thread = threading.Thread(target=self._run, name="training-metrics", daemon=True)

    def connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def _isolate_attempt(self):
        """Never let a retried attempt inherit the previous attempt's identity.

        A failed attempt's best epoch, checkpoint and final validation are its
        own evidence. When the same store is reused by another attempt they are
        moved into ``previous_attempts`` (history stays readable) and cleared, so
        the new attempt cannot publish the old attempt's facts as its own. A
        restart of the *same* attempt keeps them: it is the same execution.
        """
        if self.attempt is None:
            return
        with self.lock, closing(self.connect()) as db, db:
            row = db.execute("SELECT value FROM summary WHERE id=1").fetchone()
            summary = _summary_dict(row[0] if row else None)
            recorded = summary.get("attempt")
            if type(recorded) is int and recorded != self.attempt:
                previous = {
                    key: summary[key] for key in _ATTEMPT_SCOPED_SUMMARY_KEYS
                    if key in summary
                }
                if previous:
                    previous["attempt"] = recorded
                    history = [item for item in (summary.get("previous_attempts") or ())
                               if isinstance(item, dict)]
                    history.append(previous)
                    summary["previous_attempts"] = history[-10:]
                for key in _ATTEMPT_SCOPED_SUMMARY_KEYS:
                    summary.pop(key, None)
                summary["attempt_isolated_from"] = recorded
            summary["attempt"] = self.attempt
            summary.setdefault("attempt_started_at", datetime.now(timezone.utc).isoformat())
            db.execute("INSERT OR REPLACE INTO summary VALUES (1,?)", (json.dumps(summary),))

    def start(self):
        self.thread.start()

    def _run(self):
        while not self.stop_event.is_set():
            try:
                self.sample()
            except Exception:
                pass
            self.stop_event.wait(self.interval)

    def _process_tree_memory(self):
        """Prefer additive USS/PSS; never sum shared RSS across processes."""
        if self.psutil is None or not callable(getattr(self.psutil, "Process", None)):
            return {"bytes": None, "process_count": None, "measure": None}
        try:
            root = self.psutil.Process(os.getpid())
            processes = [root, *(root.children(recursive=True) or [])]
        except Exception:
            return {"bytes": None, "process_count": None, "measure": None}
        for field in ("uss", "pss"):
            values = []
            try:
                for process in processes:
                    value = getattr(process.memory_full_info(), field, None)
                    if value is None:
                        raise AttributeError(field)
                    values.append(max(0, int(value)))
            except Exception:
                values = []
            if values:
                return {"bytes": sum(values), "process_count": len(processes), "measure": field}
        try:
            # RSS contains shared pages. Root-only RSS is less complete but is
            # truthful; summing parent + DataLoader RSS would double count.
            return {
                "bytes": max(0, int(root.memory_info().rss)),
                "process_count": len(processes),
                "measure": "root_rss_only",
            }
        except Exception:
            return {"bytes": None, "process_count": len(processes), "measure": None}

    def sample(self):
        sample = dict(sampled_at=datetime.now(timezone.utc).isoformat(), gpu_utilization=None,
                      gpu_memory_percent=None, gpu_used_bytes=None, gpu_total_bytes=None,
                      cpu_percent=None, memory_percent=None, io_wait_percent=None,
                      host_available_bytes=None, host_total_bytes=None,
                      cgroup_memory_limit_bytes=None, cgroup_memory_current_bytes=None,
                      process_tree_memory_bytes=None, process_tree_peak_memory_bytes=None,
                      process_tree_count=None, process_tree_memory_measure=None,
                      task_id=self.task_id, node_id=self.resolved.get("node_id"))
        if self.psutil:
            sample["cpu_percent"] = self.psutil.cpu_percent()
            sample["memory_percent"] = self.psutil.virtual_memory().percent
            sample["io_wait_percent"] = getattr(self.psutil.cpu_times_percent(), "iowait", None)
            tree = self._process_tree_memory()
            if tree["bytes"] is not None:
                self.process_tree_peak_bytes = max(self.process_tree_peak_bytes, int(tree["bytes"]))
            sample.update(
                process_tree_memory_bytes=tree["bytes"],
                process_tree_peak_memory_bytes=(self.process_tree_peak_bytes or None),
                process_tree_count=tree["process_count"],
                process_tree_memory_measure=tree["measure"],
            )
        host = host_resource_snapshot()
        sample.update(
            host_available_bytes=host.get("effective_available_bytes"),
            host_total_bytes=host.get("host_total_bytes"),
            cgroup_memory_limit_bytes=host.get("cgroup_limit_bytes"),
            cgroup_memory_current_bytes=host.get("cgroup_current_bytes"),
            host_memory_source=host.get("memory_source"),
        )
        if self.gpu_uuid:
            gpu = next((row for row in sample_gpus() if row["uuid"] == self.gpu_uuid), None)
            if gpu and gpu.get("total_bytes") and gpu.get("free_bytes") is not None:
                sample.update(gpu_utilization=gpu["utilization"], gpu_total_bytes=gpu["total_bytes"],
                              gpu_used_bytes=gpu["total_bytes"] - gpu["free_bytes"],
                              gpu_memory_percent=100 * (1 - gpu["free_bytes"] / gpu["total_bytes"]))
        with self.lock, closing(self.connect()) as db, db:
            db.execute("INSERT INTO samples(value) VALUES (?)", (json.dumps(sample),))
            db.execute("DELETE FROM samples WHERE id NOT IN (SELECT id FROM samples ORDER BY id DESC LIMIT 720)")
            rows = [json.loads(row[0]) for row in db.execute("SELECT value FROM samples ORDER BY id DESC LIMIT 6")]
            # The sampler only owns runtime telemetry. Merge into the persisted
            # summary instead of replacing it: checkpoint, final-validation and
            # attempt evidence written by the callbacks must survive every sample
            # (including the one close() performs after training).
            row = db.execute("SELECT value FROM summary WHERE id=1").fetchone()
            summary = _summary_dict(row[0] if row else None)
            summary.update(self.resolved)
            summary.update(latest=sample, diagnostic=diagnose_window(rows, self.oom),
                           epoch_duration_seconds=self.epoch_duration, images_per_second=self.images_per_second,
                           latest_epoch=self.latest_epoch,
                           total_duration_seconds=round(time.monotonic() - self.started, 3),
                           sampled_at=sample["sampled_at"], interval_seconds=self.interval)
            db.execute("INSERT OR REPLACE INTO summary VALUES (1,?)", (json.dumps(summary),))

    def on_train_start(self, trainer):
        runtime = runtime_loader_resources(trainer)
        expected = {
            "runtime_batch": int(self.resolved["resolved_batch"]),
            "runtime_workers": int(self.resolved["resolved_workers"]),
            "runtime_cache": self.resolved["resolved_cache"],
        }
        if any(runtime[key] != expected[key] for key in expected):
            raise RuntimeError(
                f"RESOURCE_RUNTIME_MISMATCH: resolved={expected}; runtime={runtime}"
            )
        dataset = trainer.train_loader.dataset
        if runtime["runtime_cache"] == "ram" and hasattr(dataset, "ims") and any(image is None for image in dataset.ims):
            raise RuntimeError("RESOURCE_RUNTIME_MISMATCH: runtime declined requested RAM cache")
        optimizer = getattr(trainer, 'optimizer', None)
        observed = {}
        if optimizer is not None:
            observed['runtime_optimizer'] = type(optimizer).__name__
            initial = {}
            for index, group in enumerate(getattr(optimizer, 'param_groups', ()) or ()):
                if isinstance(group, dict):
                    value = _finite_float(group.get('initial_lr', group.get('lr')))
                    if value is not None:
                        initial[f'lr/pg{index}'] = value
            if initial:
                observed['runtime_initial_learning_rates'] = initial
        amp = getattr(trainer, 'amp', None)
        if hasattr(amp, 'item'):
            amp = amp.item()
        if type(amp) is bool:
            observed['amp_runtime_enabled'] = amp
        with self.lock, closing(self.connect()) as db, db:
            self.resolved.update(runtime)
            self.resolved.update(observed)
            row = db.execute('SELECT value FROM summary WHERE id=1').fetchone()
            summary = json.loads(row[0]) if row else {}
            summary.update(self.resolved)
            db.execute('INSERT OR REPLACE INTO summary VALUES (1,?)', (json.dumps(summary),))
        return dict(runtime)

    def on_epoch_start(self, trainer):
        self.epoch_started = time.monotonic()
        loader = getattr(trainer, "train_loader", None)
        actual = getattr(loader, "batch_size", None)
        if actual is None or int(actual) != self.resolved["resolved_batch"]:
            raise RuntimeError("RESOURCE_RUNTIME_MISMATCH: runtime changed batch; explicit worker retry required")

    def bind_trainer(self, trainer, *, epoch_offset=0, phase="training"):
        """Bind the recorder to the real trainer once per trainer instance.

        Two facts cannot be read from the finished PT: which epoch Ultralytics
        actually wrote to ``best.pt`` (it re-saves on a positive-fitness tie while
        EarlyStopping keeps the earlier epoch), and that ``final_eval`` re-enters
        ``on_fit_epoch_end`` with a temporarily incremented epoch. Both are
        captured here from the live trainer instead of being inferred later.
        """
        self._trainer = trainer
        self.epoch_offset = max(0, int(epoch_offset or 0))
        self.phase = str(phase or "training")
        if getattr(trainer, "_platform_metrics_bound", None) is self:
            return
        self._guard_final_eval(trainer)
        self._record_best_checkpoint(trainer)
        # The report may only claim final-validation / checkpoint provenance when
        # the wrappers were really installed on this trainer, never because a
        # callback was merely intended.
        self._merge_summary({"recorder_capabilities": {
            "final_eval_guard": bool(getattr(
                getattr(trainer, "final_eval", None), "_platform_metrics_guarded", False)),
            "checkpoint_recorder": bool(getattr(
                getattr(trainer, "save_model", None), "_platform_metrics_recording", False)),
        }})
        try:
            trainer._platform_metrics_bound = self
        except Exception:
            pass

    def _guard_final_eval(self, trainer):
        original = getattr(trainer, "final_eval", None)
        if not callable(original) or getattr(original, "_platform_metrics_guarded", False):
            return
        recorder = self

        def guarded_final_eval(*args, **kwargs):
            # Mirror Ultralytics: final_eval validates only when best.pt exists.
            best = getattr(trainer, "best", None)
            try:
                will_validate = bool(best) and Path(best).exists()
            except (OSError, TypeError):
                will_validate = False
            recorder.final_eval_active = True
            try:
                result = original(*args, **kwargs)
            finally:
                recorder.final_eval_active = False
            # The post-training validation of best.pt is recorded from the
            # completed call itself, not from whichever project callback happens
            # to be registered on this trainer. ``trainer.metrics`` now holds
            # the real validation result and the guarded epoch never became a
            # training epoch.
            if will_validate:
                recorder.record_final_validation(trainer)
            return result

        guarded_final_eval._platform_metrics_guarded = True
        try:
            trainer.final_eval = guarded_final_eval
        except Exception:
            pass

    def _record_best_checkpoint(self, trainer):
        original = getattr(trainer, "save_model", None)
        if not callable(original) or getattr(original, "_platform_metrics_recording", False):
            return
        recorder = self

        def recording_save_model(*args, **kwargs):
            best_path = getattr(trainer, "best", None)
            last_path = getattr(trainer, "last", None)
            before_best = _file_stamp(best_path)
            before_last = _file_stamp(last_path)
            result = original(*args, **kwargs)
            after_best = _file_stamp(best_path)
            if after_best is not None and after_best != before_best:
                recorder.record_best_checkpoint(int(getattr(trainer, "epoch", 0)) + 1)
            after_last = _file_stamp(last_path)
            if after_last is not None and after_last != before_last:
                recorder.record_last_checkpoint(int(getattr(trainer, "epoch", 0)) + 1)
            return result

        recording_save_model._platform_metrics_recording = True
        try:
            trainer.save_model = recording_save_model
        except Exception:
            pass

    def _merge_summary(self, values, *, only_higher_fitness_for=None, history=None):
        """Merge into the persisted summary; the best evidence keeps the higher fitness.

        ``history`` is ``(key, entry, identity_fields)``: the entry is always
        appended (one row per identity inside the same attempt) even when the
        higher-fitness guard refuses to replace the published best. Per-phase
        checkpoint identity therefore stays readable when a weaker later phase
        is correctly refused.
        """
        accepted = True
        with self.lock, closing(self.connect()) as db, db:
            row = db.execute("SELECT value FROM summary WHERE id=1").fetchone()
            summary = _summary_dict(row[0] if row else None)
            if only_higher_fitness_for is not None:
                recorded = _finite_float(summary.get(only_higher_fitness_for))
                incoming = _finite_float(values.get(only_higher_fitness_for))
                # Unknown fitness can never displace a proven better identity.
                if recorded is not None and (incoming is None or incoming < recorded):
                    accepted = False
            if accepted:
                summary.update(values)
            if history is not None:
                key, entry, identity_fields = history
                rows = [item for item in (summary.get(key) or ()) if isinstance(item, dict)]
                identity = tuple(entry.get(field) for field in identity_fields)
                rows = [item for item in rows
                        if tuple(item.get(field) for field in identity_fields) != identity]
                stored = dict(entry)
                stored["accepted_as_best"] = accepted
                rows.append(stored)
                summary[key] = rows[-20:]
            db.execute("INSERT OR REPLACE INTO summary VALUES (1,?)", (json.dumps(summary),))
        return summary

    def _checkpoint_identity(self, trainer):
        """The actual checkpoint file the trainer is holding right now."""
        path = getattr(trainer, "best", None) if trainer is not None else None
        stamp = _file_stamp(path) if path else None
        return {
            "best_path": str(Path(path)) if path else None,
            "size_bytes": stamp[0] if stamp else None,
            "mtime_ns": stamp[1] if stamp else None,
            "fitness": _finite_float(getattr(trainer, "fitness", None)),
            "phase": self.phase,
            "attempt": self.attempt,
        }

    def _read_summary(self):
        with self.lock, closing(self.connect()) as db:
            row = db.execute("SELECT value FROM summary WHERE id=1").fetchone()
        return _summary_dict(row[0] if row else None)

    def _latest_saved_checkpoint(self, best_path):
        """The recorded save of this phase that produced the current best file."""
        if not best_path:
            return None
        try:
            target = str(Path(best_path).resolve())
        except (OSError, TypeError):
            return None
        summary = self._read_summary()
        for row in reversed(summary.get("checkpoint_history") or ()):
            if not isinstance(row, dict):
                continue
            if row.get("phase") != self.phase or row.get("attempt") != self.attempt:
                continue
            recorded = row.get("best_path")
            if not recorded:
                continue
            try:
                if str(Path(recorded).resolve()) == target:
                    return row
            except (OSError, TypeError):
                continue
        return None

    def _latest_saved_last_checkpoint(self, last_path):
        """The recorded ``last.pt`` save of this phase/attempt for the same path."""
        if not last_path:
            return None
        try:
            target = str(Path(last_path).resolve())
        except (OSError, TypeError):
            return None
        summary = self._read_summary()
        for row in reversed(summary.get("last_checkpoint_history") or ()):
            if not isinstance(row, dict):
                continue
            if row.get("phase") != self.phase or row.get("attempt") != self.attempt:
                continue
            recorded = row.get("last_path")
            if not recorded:
                continue
            try:
                if str(Path(recorded).resolve()) == target:
                    return row
            except (OSError, TypeError):
                continue
        return None

    def record_best_checkpoint(self, local_epoch, *, fitness=None, best_path=None):
        """Record the epoch and fitness Ultralytics actually wrote to ``best.pt``.

        ``save_model`` runs when ``best_fitness == fitness`` (a positive tie
        re-saves the file), so the saved model's own ``fitness`` is preferred
        over ``stopper.best_fitness``, which keeps the earlier epoch.
        """
        trainer = self._trainer
        epoch = max(1, int(local_epoch) + self.epoch_offset)
        actual = _finite_float(fitness)
        if actual is None and trainer is not None:
            actual = _finite_float(getattr(trainer, "fitness", None))
        if actual is None and trainer is not None:
            stopper = getattr(trainer, "stopper", None)
            actual = _finite_float(getattr(stopper, "best_fitness", None))
        if best_path is None and trainer is not None:
            best_path = getattr(trainer, "best", None)
        stamp = _file_stamp(best_path) if best_path else None
        fact = {
            "epoch": epoch,
            "local_epoch": int(local_epoch),
            "phase": self.phase,
            "attempt": self.attempt,
            "fitness": actual,
            "best_path": str(Path(best_path)) if best_path else None,
            "size_bytes": stamp[0] if stamp else None,
            "mtime_ns": stamp[1] if stamp else None,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        summary = self._merge_summary(
            {
                "best_checkpoint_epoch": epoch,
                "best_checkpoint_phase": self.phase,
                "best_checkpoint_fitness": actual,
            },
            only_higher_fitness_for="best_checkpoint_fitness",
            history=("checkpoint_history", fact,
                     ("attempt", "phase", "epoch", "size_bytes", "mtime_ns")),
        )
        # In-memory identity mirrors what was actually persisted; a refused
        # weaker phase must not leave the object disagreeing with SQLite.
        recorded_epoch = summary.get("best_checkpoint_epoch")
        recorded_phase = summary.get("best_checkpoint_phase")
        self.best_checkpoint_epoch = recorded_epoch if type(recorded_epoch) is int else None
        self.best_checkpoint_phase = str(recorded_phase) if recorded_phase else None

    def record_last_checkpoint(self, local_epoch, *, fitness=None, last_path=None,
                               rewritten_by_final_eval=False, derived_from_epoch=None):
        """Record the epoch and fitness Ultralytics actually wrote to ``last.pt``.

        ``last.pt`` is rewritten every saved epoch even when ``best.pt`` does not
        change. Its own recorded save identity must never borrow the best
        checkpoint epoch (for example an earlier best in a continuation phase).
        """
        trainer = self._trainer
        epoch = max(1, int(local_epoch) + self.epoch_offset)
        actual = _finite_float(fitness)
        if actual is None and trainer is not None:
            actual = _finite_float(getattr(trainer, "fitness", None))
        if last_path is None and trainer is not None:
            last_path = getattr(trainer, "last", None)
        stamp = _file_stamp(last_path) if last_path else None
        fact = {
            "epoch": epoch,
            "local_epoch": int(local_epoch),
            "phase": self.phase,
            "attempt": self.attempt,
            "fitness": actual,
            "last_path": str(Path(last_path)) if last_path else None,
            "size_bytes": stamp[0] if stamp else None,
            "mtime_ns": stamp[1] if stamp else None,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "rewritten_by_final_eval": bool(rewritten_by_final_eval),
            "derived_from_epoch": derived_from_epoch,
        }
        summary = self._merge_summary(
            {
                "last_checkpoint_epoch": epoch,
                "last_checkpoint_phase": self.phase,
                "last_checkpoint_fitness": actual,
            },
            history=("last_checkpoint_history", fact,
                     ("attempt", "phase", "epoch", "size_bytes", "mtime_ns")),
        )
        recorded_epoch = summary.get("last_checkpoint_epoch")
        recorded_phase = summary.get("last_checkpoint_phase")
        self.last_checkpoint_epoch = recorded_epoch if type(recorded_epoch) is int else None
        self.last_checkpoint_phase = str(recorded_phase) if recorded_phase else None

    def record_final_validation(self, trainer):
        """Keep the post-training best-model validation as separate evidence.

        Each phase keeps its own entry, linked to the checkpoint file that was
        actually validated, so a continuation phase cannot overwrite the base
        phase's final validation (or vice versa).

        Ultralytics ``final_eval`` calls ``strip_optimizer`` on ``best.pt``
        before validating it, so the validated bytes are a rewritten copy of the
        recorded save. The entry therefore carries the originating save epoch and
        flags the rewrite instead of pretending the file is byte-identical.
        """
        checkpoint = self._checkpoint_identity(trainer)
        source = self._latest_saved_checkpoint(checkpoint.get("best_path"))
        if source is not None:
            checkpoint["checkpoint_epoch"] = source.get("epoch")
            checkpoint["checkpoint_fitness"] = _finite_float(source.get("fitness"))
            checkpoint["derived_from_epoch"] = source.get("epoch")
            if (source.get("size_bytes"), source.get("mtime_ns")) != (
                    checkpoint.get("size_bytes"), checkpoint.get("mtime_ns")):
                checkpoint["rewritten_by_final_eval"] = True
        validation = {
            "phase": self.phase,
            "attempt": self.attempt,
            "metrics": _numeric_mapping(getattr(trainer, "metrics", None)),
            "checkpoint": checkpoint,
            "at": datetime.now(timezone.utc).isoformat(),
        }
        self.final_validation = validation
        last_path = getattr(trainer, "last", None)
        last_stamp = _file_stamp(last_path) if last_path else None
        last_source = self._latest_saved_last_checkpoint(last_path)
        if (last_source is not None and last_stamp is not None and
                (last_source.get("size_bytes"), last_source.get("mtime_ns")) != last_stamp):
            # Ultralytics final_eval strips optimizer state from last.pt as well.
            # Record that documented rewrite with the originating save epoch; the
            # raw save row above remains intact for audit.
            self.record_last_checkpoint(
                int(last_source.get("local_epoch") or 0),
                fitness=_finite_float(last_source.get("fitness")),
                last_path=last_path,
                rewritten_by_final_eval=True,
                derived_from_epoch=last_source.get("epoch"),
            )
        self._merge_summary(
            {"final_validation": validation},
            history=("final_validations", validation, ("attempt", "phase")),
        )

    def on_epoch_end(self, trainer, *, epoch_offset=None, phase=None):
        now = time.monotonic()
        offset = self.epoch_offset if epoch_offset is None else max(0, int(epoch_offset or 0))
        phase_name = str(phase or self.phase)
        self._trainer = trainer
        duration = max(0.001, now - self.epoch_started)
        count = len(trainer.train_loader.dataset)
        completed = int(trainer.epoch) + 1 + offset
        total = _trainer_total_epochs(trainer, completed, offset=offset)
        sampled_at = datetime.now(timezone.utc).isoformat()
        with self.lock, closing(self.connect()) as db, db:
            summary_row = db.execute("SELECT value FROM summary WHERE id=1").fetchone()
            existing_summary = _summary_dict(summary_row[0] if summary_row else None)
            best_epoch = _trainer_best_epoch(trainer)
            if best_epoch is not None:
                stopper = getattr(trainer, "stopper", None)
                fitness = _finite_float(getattr(stopper, "best_fitness", None))
                # Compare against what is persisted for this attempt, not only
                # against what this process has seen, so a restarted worker
                # cannot replace a stronger recorded best.
                recorded = _finite_float(existing_summary.get("best_epoch_fitness"))
                # A later phase must not replace a better recorded best, and an
                # unknown fitness cannot displace a proven numeric one.
                if recorded is None or (fitness is not None and fitness >= recorded):
                    self.resolved['best_epoch'] = best_epoch + offset
                    self.resolved['best_epoch_fitness'] = fitness
                    self.resolved['best_epoch_phase'] = phase_name
            self.epoch_duration = round(duration, 3)
            self.images_per_second = round(count / duration, 3)
            self.epoch_durations.append(self.epoch_duration)
            self.epoch_durations = self.epoch_durations[-20:]
            window = self.epoch_durations[-5:]
            average_duration = round(sum(window) / len(window), 3)
            eta_seconds = round(average_duration * max(0, total - completed), 3)
            epoch = {
                "epoch": completed,
                "attempt": self.attempt,
                "phase": phase_name,
                "epoch_offset": offset,
                "total_epochs": total,
                "duration_seconds": self.epoch_duration,
                "average_epoch_duration_seconds": average_duration,
                "elapsed_seconds": round(now - self.started, 3),
                "eta_seconds": eta_seconds,
                "images_per_second": self.images_per_second,
                "images": count,
                "losses": _loss_snapshot(trainer),
                "metrics": _numeric_mapping(getattr(trainer, "metrics", None)),
                "learning_rates": _learning_rate_snapshot(trainer),
                "eta_basis": "rolling_last_5_epochs",
                "sampled_at": sampled_at,
            }
            self.latest_epoch = epoch
            db.execute("INSERT INTO epochs(value) VALUES (?)", (json.dumps(epoch),))
            db.execute("DELETE FROM epochs WHERE id NOT IN (SELECT id FROM epochs ORDER BY id DESC LIMIT 1000)")
            row = db.execute("SELECT value FROM summary WHERE id=1").fetchone()
            try:
                summary = json.loads(row[0]) if row else {}
            except (TypeError, ValueError, json.JSONDecodeError):
                summary = {}
            summary.update(self.resolved)
            summary.update({
                "epoch_duration_seconds": self.epoch_duration,
                "images_per_second": self.images_per_second,
                "latest_epoch": epoch,
                "total_duration_seconds": epoch["elapsed_seconds"],
                "sampled_at": sampled_at,
                "interval_seconds": self.interval,
            })
            db.execute("INSERT OR REPLACE INTO summary VALUES (1,?)", (json.dumps(summary),))

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=6)
        if not self.thread.is_alive():
            try:
                self.sample()
            except Exception:
                pass


def persist_resolution(path, resolved):
    atomic_write_json(Path(path), resolved)


def resource_resolution_cli(argv=None):
    """Resolve one frozen resource contract in the selected training Python environment."""
    import argparse

    parser = argparse.ArgumentParser(description="Resolve training resources before Trainer startup")
    parser.add_argument("--request", required=True)
    parser.add_argument("--context", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)

    request = json.loads(Path(args.request).read_text(encoding="utf-8"))
    context = json.loads(Path(args.context).read_text(encoding="utf-8"))
    if not isinstance(request, dict) or not isinstance(context, dict):
        raise ValueError("RESOURCE_PREPARE_REQUIRED: request/context must be JSON objects")

    import torch
    from ultralytics import YOLO

    model = YOLO(str(args.model))
    try:
        resolved = resolve_resources(request, context, model, torch)
    except (RuntimeError, ValueError) as error:
        admission = getattr(error, "resource_admission", None)
        if admission is not None:
            atomic_write_json(Path(args.output), {"resource_admission": admission})
        raise
    atomic_write_json(Path(args.output), resolved)
    return 0


if __name__ == "__main__":
    raise SystemExit(resource_resolution_cli())
