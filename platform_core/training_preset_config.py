"""Editable platform training-strategy templates (CLOSE-03).

One owner for the quick/full/complex policy: the stored document under
``DATA_DIR/config/training_presets.json``. Defaults come from
``platform_core.training_presets``; a stored document may override any supported
field, and reads merge the stored values onto the defaults so a partial or
legacy document can never make a field disappear.

Only parameters the training request already supports are configurable. Batch,
cache and device allocation stay with the Worker and are deliberately not
template fields.
"""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping

from filelock import FileLock

from .training_presets import TRAINING_PRESETS, TRAINING_PRESETS_SCHEMA_VERSION

CONFIG_RELATIVE_PATH = Path('config') / 'training_presets.json'
CONFIG_SCHEMA_VERSION = 2
MODES = ('quick', 'full', 'complex')
STAGES = ('first', 'iteration')
OPTIMIZERS = ('auto', 'SGD', 'Adam', 'AdamW', 'Adamax', 'NAdam', 'RAdam', 'RMSProp')
PRECISIONS = ('auto', 'fp16', 'bf16', 'fp32')
RESOURCE_STRATEGIES = ('auto', 'manual')
RESOURCE_PROFILES = ('balanced', 'performance', 'stability')


def _base_modes() -> dict[str, dict[str, dict[str, Any]]]:
    """The agreed initial policy, with every supported field explicit."""
    modes = deepcopy(TRAINING_PRESETS)
    for mode, stages in modes.items():
        for stage, values in stages.items():
            values.setdefault('workers', 12)
            values.setdefault('precision', 'auto')
            values.setdefault('amp', True)
            values.setdefault('patience', 40)
            values.setdefault('early_stopping_enabled', False)
            values.setdefault('time', None)
            values.setdefault('optimizer', 'auto')
            values.setdefault('lr0', 0.01)
            values.setdefault('weight_decay', 0.0005)
            values.setdefault('mosaic', 1.0)
            values.setdefault('fliplr', 0.5)
            values.setdefault('hsv_s', 0.7)
            values.setdefault('degrees', 0.0)
        modes[mode]['resource'] = {'strategy': 'auto', 'profile': 'performance'}
    return modes


DEFAULT_MODES: dict[str, dict[str, Any]] = _base_modes()


def _error(message: str) -> ValueError:
    return ValueError(message)


def _int(value: Any, *, low: int, high: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _error(f'{field} 必须是整数')
    if not low <= value <= high:
        raise _error(f'{field} 必须在 {low} 到 {high} 之间')
    return value


def _float(value: Any, *, low: float, high: float, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _error(f'{field} 必须是数字')
    number = float(value)
    if not low <= number <= high:
        raise _error(f'{field} 必须在 {low} 到 {high} 之间')
    return number


def _bool(value: Any, *, field: str) -> bool:
    if not isinstance(value, bool):
        raise _error(f'{field} 必须是布尔值')
    return value


def _choice(value: Any, *, options: tuple[str, ...], field: str) -> str:
    text = str(value or '').strip()
    if text not in options:
        raise _error(f'{field} 只能是 {"、".join(options)}')
    return text


def _normalize_stage(values: Mapping[str, Any], *, mode: str, stage: str) -> dict[str, Any]:
    if not isinstance(values, Mapping):
        raise _error(f'{mode}.{stage} 必须是对象')
    unknown = sorted(set(values) - {
        'epochs', 'imgsz', 'workers', 'precision', 'amp', 'patience',
        'early_stopping_enabled', 'time', 'optimizer', 'lr0', 'weight_decay',
        'mosaic', 'fliplr', 'hsv_s', 'degrees',
    })
    if unknown:
        raise _error(f'{mode}.{stage} 包含不支持的参数: {", ".join(unknown)}')
    result: dict[str, Any] = {}
    if 'epochs' in values:
        result['epochs'] = _int(values['epochs'], low=1, high=2000, field=f'{mode}.{stage}.epochs')
    if 'imgsz' in values:
        size = _int(values['imgsz'], low=32, high=4096, field=f'{mode}.{stage}.imgsz')
        if size % 32:
            raise _error(f'{mode}.{stage}.imgsz 必须是 32 的倍数')
        result['imgsz'] = size
    if 'workers' in values:
        result['workers'] = _int(values['workers'], low=0, high=64, field=f'{mode}.{stage}.workers')
    if 'precision' in values:
        result['precision'] = _choice(values['precision'], options=PRECISIONS,
                                      field=f'{mode}.{stage}.precision')
    if 'amp' in values:
        result['amp'] = _bool(values['amp'], field=f'{mode}.{stage}.amp')
    if 'patience' in values:
        result['patience'] = _int(values['patience'], low=1, high=500, field=f'{mode}.{stage}.patience')
    if 'early_stopping_enabled' in values:
        result['early_stopping_enabled'] = _bool(
            values['early_stopping_enabled'], field=f'{mode}.{stage}.early_stopping_enabled')
    if 'time' in values:
        raw = values['time']
        if raw is None:
            result['time'] = None
        else:
            result['time'] = _float(raw, low=0, high=100000, field=f'{mode}.{stage}.time')
    if 'optimizer' in values:
        result['optimizer'] = _choice(values['optimizer'], options=OPTIMIZERS,
                                      field=f'{mode}.{stage}.optimizer')
    if 'lr0' in values:
        result['lr0'] = _float(values['lr0'], low=0, high=1, field=f'{mode}.{stage}.lr0')
    if 'weight_decay' in values:
        result['weight_decay'] = _float(values['weight_decay'], low=0, high=1,
                                        field=f'{mode}.{stage}.weight_decay')
    if 'mosaic' in values:
        result['mosaic'] = _float(values['mosaic'], low=0, high=1, field=f'{mode}.{stage}.mosaic')
    if 'fliplr' in values:
        result['fliplr'] = _float(values['fliplr'], low=0, high=1, field=f'{mode}.{stage}.fliplr')
    if 'hsv_s' in values:
        result['hsv_s'] = _float(values['hsv_s'], low=0, high=1, field=f'{mode}.{stage}.hsv_s')
    if 'degrees' in values:
        result['degrees'] = _float(values['degrees'], low=0, high=180, field=f'{mode}.{stage}.degrees')
    precision = str(result.get('precision') or '').strip()
    if precision in {'fp32'} and result.get('amp') is True:
        raise _error(f'{mode}.{stage} 在 fp32 精度下不能启用 AMP')
    return result


def _normalize_resource(values: Any, *, mode: str) -> dict[str, str]:
    if not isinstance(values, Mapping):
        raise _error(f'{mode}.resource 必须是对象')
    unknown = sorted(set(values) - {'strategy', 'profile'})
    if unknown:
        raise _error(f'{mode}.resource 包含不支持的参数: {", ".join(unknown)}')
    return {
        'strategy': _choice(values.get('strategy', 'auto'), options=RESOURCE_STRATEGIES,
                            field=f'{mode}.resource.strategy'),
        'profile': _choice(values.get('profile', 'performance'), options=RESOURCE_PROFILES,
                           field=f'{mode}.resource.profile'),
    }


def normalize_modes(values: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Validate a complete policy document and merge it onto the defaults.

    Any mode/stage may be omitted; the omission keeps the default. Unknown
    modes, stages or fields are refused so a typo cannot silently do nothing.
    """
    if values is None:
        return deepcopy(DEFAULT_MODES)
    if not isinstance(values, Mapping):
        raise _error('训练策略必须是对象')
    unknown_modes = sorted(set(values) - set(MODES))
    if unknown_modes:
        raise _error(f'不支持的训练模式: {", ".join(unknown_modes)}')
    merged = deepcopy(DEFAULT_MODES)
    for mode in MODES:
        if mode not in values:
            continue
        raw = values[mode]
        if not isinstance(raw, Mapping):
            raise _error(f'{mode} 必须是对象')
        unknown = sorted(set(raw) - {'first', 'iteration', 'resource'})
        if unknown:
            raise _error(f'{mode} 包含不支持的字段: {", ".join(unknown)}')
        for stage in STAGES:
            if stage in raw:
                merged[mode][stage].update(_normalize_stage(raw[stage], mode=mode, stage=stage))
        if 'resource' in raw:
            merged[mode]['resource'] = _normalize_resource(raw['resource'], mode=mode)
    return merged


def config_path(data_dir: Path) -> Path:
    return Path(data_dir) / CONFIG_RELATIVE_PATH


def _read_document(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise _error('训练策略配置无法读取，请检查配置文件') from error
    return value if isinstance(value, dict) else {}


def load_config(data_dir: Path) -> dict[str, Any]:
    """Return the effective policy plus the stored revision metadata."""
    document = _read_document(config_path(data_dir))
    modes = normalize_modes(document.get('modes'))
    try:
        revision = int(document.get('revision') or 0)
    except (TypeError, ValueError):
        revision = 0
    return {
        'schema_version': CONFIG_SCHEMA_VERSION,
        'revision': max(0, revision),
        'updated_at': str(document.get('updated_at') or ''),
        'updated_by': str(document.get('updated_by') or ''),
        'modes': modes,
    }


def effective_payload(data_dir: Path) -> dict[str, Any]:
    """The payload the creation page consumes (revision stays a string)."""
    config = load_config(data_dir)
    return {
        'schema_version': CONFIG_SCHEMA_VERSION,
        'revision': str(config['revision']),
        'updated_at': config['updated_at'],
        'modes': deepcopy(config['modes']),
    }


def defaults_payload() -> dict[str, Any]:
    return {
        'schema_version': CONFIG_SCHEMA_VERSION,
        'revision': 0,
        'updated_at': '',
        'updated_by': '',
        'modes': deepcopy(DEFAULT_MODES),
    }


def save_config(data_dir: Path, modes: Mapping[str, Any], *, expected_revision: int,
                actor: str) -> dict[str, Any]:
    """Persist a validated policy with a revision compare-and-swap.

    ``expected_revision`` must equal the stored revision; a concurrent change is
    reported as a conflict instead of overwriting another administrator.
    """
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
        raise _error('expected_revision 必须是非负整数')
    path = config_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = normalize_modes(modes)
    lock = FileLock(str(path) + '.lock', timeout=30)
    with lock:
        current = load_config(data_dir)
        if int(current['revision']) != int(expected_revision):
            raise _error('训练策略已被其他管理员修改，请刷新后重试')
        revision = int(current['revision']) + 1
        document = {
            'schema_version': CONFIG_SCHEMA_VERSION,
            'revision': revision,
            'updated_at': _now_iso(),
            'updated_by': str(actor or ''),
            'modes': normalized,
        }
        staging = path.with_suffix('.tmp')
        staging.write_text(json.dumps(document, ensure_ascii=False, sort_keys=True, indent=1),
                           encoding='utf-8')
        os.replace(staging, path)
        return load_config(data_dir)


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def preset_revision_label(data_dir: Path) -> str:
    """Stable label for a created task: the policy revision it consumed."""
    config = load_config(data_dir)
    return str(config['revision'])
