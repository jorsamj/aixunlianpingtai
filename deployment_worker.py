import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from platform_core.rknn_runtime import (
    RKNN_ONNX_DEPENDENCY_CODE,
    probe_rknn_toolkit,
)

from platform_core.sophon_runtime import (
    DIRECT_ONNX_CLASS_MAPPING_STATUS, DIRECT_ONNX_LABEL_EVIDENCE_SCHEMA,
    SOPHON_VALIDATION_EXECUTION_SCHEMA,
    direct_onnx_label_evidence_verified, find_sophon_tools, is_sophon_1302_compatible,
    require_sophon_toolchain, sophon_artifact_retention_verified,
    sophon_missing_tpu_reference_blocks_delivery,
    sophon_subprocess_env, tool_argv,
)

from platform_core.conversion import (
    ConversionError,
    build_manifest,
    build_source_manifest,
    file_record,
    finalize_conversion_manifest,
    sha256_file,
    validate_target,
    conversion_input_shape,
)


def now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default
    except Exception:
        return default


def write_json(path: Path, data: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def write_json_atomic(path: Path, data: Any):
    """Persist the immutable manifest as a whole; readers never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        if path.name == 'job.json' and isinstance(data, dict):
            from platform_core.cambricon_permissions import apply_job_record_permissions
            apply_job_record_permissions(temporary, data, target=path)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def append_log(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8', errors='ignore') as f:
        f.write(f'[{now()}] {text}\n')
        f.flush()


def update(job_file: Path, **kwargs):
    """Update the conversion record under the shared job.json contract.

    The numeric-evidence publisher uses ``<job.json>.lock`` plus whole-file
    atomic replacement; the worker uses the same lock identity and replacement
    so progress/finalization can never write a torn record or silently lose a
    concurrent numeric-evidence projection.
    """
    from filelock import FileLock
    with FileLock(str(job_file) + '.lock', timeout=60):
        job = read_json(job_file, {})
        job.update(kwargs)
        job['updated_at'] = now()
        write_json_atomic(job_file, job)
    return job


def which(candidates: List[str]) -> Optional[str]:
    for c in candidates:
        if not c:
            continue
        p = Path(c)
        if p.exists() and p.is_file():
            return str(p)
        found = shutil.which(c)
        if found:
            return found
    return None


_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_PROGRESS_RE = re.compile(r"(?:\b\d{1,3}%\||\d+(?:\.\d+)?\s*(?:it/s|s/it|B/s))", re.I)


def clean_conversion_log(text: str) -> str:
    """Filter ANSI/backspace/progress noise for display; raw log stays intact."""
    value = _ANSI_RE.sub("", str(text or ""))
    chars: list[str] = []
    for char in value:
        if char == "\b":
            if chars:
                chars.pop()
        elif char == "\r":
            chars.append("\n")
        else:
            chars.append(char)
    lines = []
    for line in "".join(chars).splitlines():
        line = line.rstrip()
        if not line.strip():
            continue
        if _PROGRESS_RE.search(line) and not re.search(r"(?i)traceback|error|exception|failed|compare", line):
            continue
        lines.append(line[:4000])
    return "\n".join(lines)


def conversion_failure_excerpt(text: str, limit: int = 10000) -> str:
    lines = clean_conversion_log(text).splitlines()
    if not lines:
        return ""
    priority = re.compile(
        r"(?i)traceback|modulenotfounderror|importerror|error|exception|failed|failure|"
        r"assertion|compare|mismatch|not pass|abort|segmentation|killed|out of memory|"
        r"permission denied|no such file|cannot|fatal"
    )
    selected: set[int] = set()
    for index, line in enumerate(lines):
        if not priority.search(line):
            continue
        selected.update(range(max(0, index - 2), min(len(lines), index + 4)))
    if not selected:
        selected.update(range(max(0, len(lines) - 80), len(lines)))
    excerpt = "\n".join(lines[index] for index in sorted(selected))
    return excerpt[-limit:]


class ConversionCommandTimeout(RuntimeError):
    """A conversion subprocess exceeded its execution deadline."""

    def __init__(self, message, *, scope_stopped=False):
        super().__init__(message)
        self.scope_stopped = scope_stopped


class ConversionCommandFailed(RuntimeError):
    def __init__(self, message, returncode, output):
        super().__init__(message)
        self.returncode = returncode
        self.output = output


def run_cmd(cmd: List[str], cwd: Path, log_file: Path, env: Optional[Dict[str, str]] = None, timeout: Optional[int] = None, stage: str = '子进程命令'):
    from platform_core.deployment.sophon_process import StageTimeout, run_stage

    pretty = subprocess.list2cmdline([str(x) for x in cmd]) if os.name == 'nt' else ' '.join([shlex_quote(str(x)) for x in cmd])
    command_values = [str(x) for x in cmd]
    if "-c" in command_values and len(command_values[command_values.index("-c") + 1]) > 200:
        index = command_values.index("-c")
        head = subprocess.list2cmdline(command_values[:index + 1]) if os.name == "nt" else " ".join(
            shlex_quote(value) for value in command_values[:index + 1]
        )
        tail = command_values[index + 1] if index + 1 < len(command_values) else ""
        pretty = f"{head} <script {len(tail)} chars>"
    elif len(pretty) > 2000:
        pretty = pretty[:2000] + " …"
    append_log(log_file, f'[{stage}] 执行命令：' + pretty)
    managed = sys.platform.startswith("linux") and stage.startswith("Sophon ")
    argv = [str(x) for x in cmd]
    try:
        if managed:
            cp = run_stage(argv, cwd=cwd, env=env, timeout=timeout,
                           on_line=lambda line: append_log(log_file, line))
        else:
            cp = subprocess.run(argv, cwd=str(cwd), env=env or os.environ.copy(), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='ignore',
                                timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raw = error.stdout or ""
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "ignore")
        append_log(log_file, f'命令超时（{timeout}s）')
        if raw and not managed:
            for line in str(raw).splitlines():
                append_log(log_file, line)
        raise ConversionCommandTimeout(
            f'命令执行超时（{timeout}s），阶段：{stage}\n{pretty}\n'
            f'{conversion_failure_excerpt(str(raw))}\n完整日志：{log_file}',
            scope_stopped=isinstance(error, StageTimeout),
        ) from error
    if cp.stdout and not managed:
        for line in cp.stdout.splitlines():
            append_log(log_file, line)
    if cp.returncode != 0:
        raw = cp.stdout or ''
        raise ConversionCommandFailed(
            f'命令执行失败，退出码 {cp.returncode}，阶段：{stage}\n{pretty}\n'
            f'{conversion_failure_excerpt(raw)}\n完整日志：{log_file}', cp.returncode, raw,
        )
    return cp.stdout or ''


def shlex_quote(s: str) -> str:
    if not s:
        return "''"
    if all(ch.isalnum() or ch in '._/-:[],' for ch in s):
        return s
    return "'" + s.replace("'", "'\\''") + "'"


def classify_sophon_deploy_failure(error: Exception, *, reference_available: bool) -> ConversionError:
    """Do not label every model_deploy failure a numerical disagreement.

    TPU-MLIR can fail before its comparison step (unsupported op, compiler error,
    timeout, etc.). The raw compiler output stays in convert.log; only an
    explicit comparison failure is reported as a numerical mismatch.
    """
    if isinstance(error, (subprocess.TimeoutExpired, ConversionCommandTimeout)):
        return ConversionError(
            "SOPHON_DEPLOY_TIMEOUT", "算能 BMODEL 编译或验证超时，未发布产物",
            solution="请查看转换日志确认超时阶段，检查模型复杂度和编译资源后再重试。",
        )
    detail = str(error).lower()
    numeric_failure = (
        "f32_blobs_compare" in detail
        or "comparison mismatch" in detail
        or "compare result is false" in detail
        or "compare failed" in detail
        or ("npz_tool" in detail and "compare" in detail
            and any(flag in detail for flag in ("not pass", "failed", "mismatch", "error")))
    )
    if reference_available and numeric_failure:
        return ConversionError(
            "SOPHON_OFFLINE_REFERENCE_FAILED", "算能官方数值对照未通过，已拒绝发布 BMODEL",
            solution="请查看 model_deploy 比较日志，定位不一致的输出及容差；不得直接跳过数值校验。",
        )
    return ConversionError(
        "SOPHON_DEPLOY_FAILED", "算能 BMODEL 编译或验证命令执行失败，尚不能判定为数值不一致",
        solution="请查看 model_deploy 原始日志的异常和退出码，检查算子、SDK 参数及运行资源。",
    )


def sophon_numeric_failure(error: Exception, *, stage: str, numeric_code: str,
                           numeric_message: str, solution: str) -> ConversionError:
    """Keep output ownership, structure, evidence and numeric tolerance distinct."""
    from platform_core.deployment import sophon_numeric as numeric

    def candidate_summary(candidates):
        rows = []
        for item in (candidates or [])[:12]:
            shape = item.get("shape")
            shape_text = "x".join(str(value) for value in shape) if shape is not None else "未知"
            rows.append(f"{item.get('name')}(shape={shape_text}, dtype={item.get('dtype') or '未知'})")
        if len(candidates or []) > 12:
            rows.append(f"...等 {len(candidates)} 项")
        return ", ".join(rows) if rows else "无"

    retry_hint = ("失败回执若包含身份匹配的 ONNX 检查点，可优先从正式续转入口复验；"
                  "仅有残留 BMODEL 或输出归档而无正式回执时不得直接续验。")
    if isinstance(error, numeric.FinalOutputBindingError):
        evidence = error.as_evidence()
        return ConversionError(
            "SOPHON_OUTPUT_BINDING_FAILED",
            f"{stage}最终输出归属失败：{error}；阶段={evidence['stage'] or stage}；"
            f"期望={evidence['expected'] or '未提供'}；实际候选={candidate_summary(evidence['candidates'])}；"
            f"原因={evidence['cause'] or '未记录'}；候选文件状态={evidence['file_state'] or '已读取'}。",
            solution=f"{solution}；{retry_hint}",
        )
    if isinstance(error, numeric.FinalOutputStructureError):
        evidence = error.as_evidence()
        return ConversionError(
            "SOPHON_OUTPUT_STRUCTURE_FAILED",
            f"{stage}最终输出结构校验失败：{error}；阶段={evidence['stage'] or stage}；"
            f"期望={evidence['expected'] or '未提供'}；期望 shape={evidence['expected_shape'] or '未提供'}，"
            f"dtype={evidence['expected_dtype'] or '未提供'}；实际候选={candidate_summary(evidence['candidates'])}；"
            f"原因={evidence['cause'] or '未记录'}；候选文件状态={evidence['file_state'] or '已读取'}。",
            solution=f"{solution}；{retry_hint}",
        )
    if isinstance(error, numeric.NumericEvidenceError):
        return ConversionError(
            "SOPHON_NUMERIC_EVIDENCE_FAILED",
            f"{stage}数值证据采集失败：{error}；阶段={error.stage or stage}；"
            f"原因={error.cause or '未记录'}；候选文件状态=归档或报告不可读/不完整。",
            solution=f"{solution}；{retry_hint}",
        )
    if isinstance(error, numeric.NumericToleranceError):
        return ConversionError(
            numeric_code,
            f"{numeric_message}：{error}；阶段={error.stage or stage}；"
            f"未通过输出={', '.join(error.failed_outputs) or '未记录'}；容差={error.tolerance or '未记录'}。",
            solution=f"{solution}；{retry_hint}",
        )
    return ConversionError(
        "SOPHON_NUMERIC_EVIDENCE_FAILED",
        f"{stage}数值验证执行失败：{error}；候选文件状态=无法确认或执行异常。",
        solution=f"{solution}；{retry_hint}",
    )


RKNN_FAILURE_STAGES = {
    "RKNN_CONFIG_FAILED": ("配置", "请核对目标芯片、输入通道顺序、Mean/Std 参数。"),
    "RKNN_LOAD_ONNX_FAILED": ("加载 ONNX", "请查看不支持的算子、ONNX opset 和模型输入形状。"),
    "RKNN_BUILD_FAILED": ("编译", "请查看 RKNN-Toolkit2 编译和量化日志，检查算子及校准数据。"),
    "RKNN_EXPORT_FAILED": ("导出", "请检查输出路径、权限及磁盘空间。"),
}


def classify_rknn_conversion_failure(error: Exception) -> ConversionError:
    """Translate the isolated RKNN interpreter's stable stage markers."""
    if isinstance(error, subprocess.TimeoutExpired):
        return ConversionError(
            "RKNN_CONVERSION_TIMEOUT", "瑞芯微 RKNN 编译超时，未生成可用产物",
            solution="请查看转换日志，核对模型复杂度、量化数据与转换节点资源。",
        )
    detail = str(error)
    if RKNN_ONNX_DEPENDENCY_CODE in detail:
        return ConversionError(
            RKNN_ONNX_DEPENDENCY_CODE, "RKNN 转换环境 ONNX 依赖不兼容",
            solution="请在配置的 RKNN Python 环境核对 ONNX 与 RKNN-Toolkit2 的官方兼容版本。",
        )
    for code, (stage, solution) in RKNN_FAILURE_STAGES.items():
        if f"__RKNN_STAGE_ERROR__={code}" in detail:
            return ConversionError(code, f"瑞芯微 RKNN {stage}阶段失败，尚不能判定为数值不一致", solution=solution)
    return ConversionError(
        "RKNN_CONVERSION_FAILED", "瑞芯微 RKNN 转换命令执行失败，尚不能判定为数值不一致",
        solution="请查看 RKNN-Toolkit2 原始日志及退出码，检查转换环境与目标模型兼容性。",
    )


def safe_name(s: str) -> str:
    out = ''.join(c if c.isalnum() or c in '._-' else '_' for c in s)
    return out.strip('._') or 'model'


def find_ultra_python(resource: Dict[str, Any]) -> str:
    for key in ['ultralytics_python', 'python_path']:
        p = str(resource.get(key) or '')
        if p and Path(p).exists():
            return p
    return sys.executable


def export_pt_to_onnx(source: Path, out_dir: Path, resource: Dict[str, Any], params: Dict[str, Any], log_file: Path) -> Path:
    if source.suffix.lower() == '.onnx':
        dst = out_dir / source.name
        if source.resolve() != dst.resolve():
            shutil.copy2(source, dst)
        append_log(log_file, f'源模型已经是 ONNX：{dst.name}')
        return dst
    if source.suffix.lower() not in {'.pt', '.pth'}:
        raise RuntimeError(f'当前源模型 {source.suffix} 不能直接导出 ONNX。请先生成 ONNX 或 Paddle Inference 模型。')
    py = find_ultra_python(resource)
    height, width = conversion_input_shape(params)
    imgsz = [height, width] if height != width else height
    opset = int(params.get('opset') or 12)
    dynamic = bool(params.get('dynamic', False))
    simplify = bool(params.get('simplify', False))
    batch = max(1, int(params.get('batch') or 1))
    half = params.get('kind') == 'onnx' and params.get('precision') == 'fp16'
    # A resumed attempt must not inherit class names from an older exporter.
    (out_dir / 'pt_export_class_names.json').unlink(missing_ok=True)
    detect_export_record = out_dir / 'pt_detect_export.json'
    detect_export_record.unlink(missing_ok=True)
    candidates_before = {
        candidate.resolve(): (candidate.stat().st_mtime_ns, candidate.stat().st_size)
        for candidate in source.parent.glob(source.stem + '*.onnx') if candidate.is_file()
    }
    script = "\n".join([
        "import sys, json, importlib",
        "from pathlib import Path",
        "from ultralytics import YOLO",
        "versions = {}",
        "for name in ('torch','ultralytics','onnx','onnxruntime','numpy','cv2','onnxsim'):",
        "    try:",
        "        versions[name] = getattr(importlib.import_module(name), '__version__', None)",
        "    except Exception as error:",
        "        versions[name] = {'error': type(error).__name__ + ': ' + str(error)[:200]}",
        "p = Path(sys.argv[1]).resolve(strict=True)",
        "m = YOLO(str(p))",
        "head = m.model.model[-1] if hasattr(m.model, 'model') else None",
        "is_detect = (m.task == 'detect' and type(head).__module__ == 'ultralytics.nn.modules.head'"
        " and type(head).__name__ == 'Detect' and not getattr(head, 'end2end', False)"
        " and not getattr(head, 'xyxy', False))",
        "print('__CONVERSION_RAW_DETECT__=yes' if is_detect else '__CONVERSION_RAW_DETECT__=no')",
        *([
            "model_layers = {type(layer).__name__ for layer in m.model.model}",
            "model_scale = (getattr(m.model, 'yaml', {}) or {}).get('scale')",
            "if not is_detect or model_scale not in {'n', 's', 'm', 'l', 'x'} or not {'C3k2', 'C2PSA'} <= model_layers:",
            "    raise ValueError('MLU370-S4 requires ordinary YOLO11 Detect n/s/m/l/x')",
        ] if params.get('kind') == 'cambricon' else []),
        "print('__CONVERSION_PT_NAMES__=' + json.dumps(m.names, ensure_ascii=False))",
        "print('__CONVERSION_TOOLCHAIN__=' + json.dumps(versions, ensure_ascii=False, sort_keys=True))",
        f"print('__CONVERSION_ONNX_PATH__=' + str(Path(m.export(format='onnx', imgsz={imgsz}, batch={batch}, opset={opset}, dynamic={dynamic}, simplify={simplify}, half={half}, nms=False)).resolve()))",
    ])
    stdout = run_cmd([py, '-c', script, str(source.resolve())], source.parent, log_file)
    toolchain_lines = [line.split('__CONVERSION_TOOLCHAIN__=', 1)[1].strip()
                       for line in (stdout or '').splitlines() if '__CONVERSION_TOOLCHAIN__=' in line]
    if toolchain_lines:
        try:
            versions = json.loads(toolchain_lines[-1])
            if not isinstance(versions, dict):
                raise ValueError('invalid toolchain payload')
            write_json(out_dir / 'pt_export_toolchain.json', versions)
        except (ValueError, TypeError) as error:
            write_json(out_dir / 'pt_export_toolchain.json', {
                'status': 'unavailable', 'reason': f'导出器依赖版本证据无法解析：{error}'})
    else:
        write_json(out_dir / 'pt_export_toolchain.json', {
            'status': 'unavailable', 'reason': '导出器未回报运行时依赖版本'})
    name_lines = [line.split('__CONVERSION_PT_NAMES__=', 1)[1].strip()
                  for line in (stdout or '').splitlines() if '__CONVERSION_PT_NAMES__=' in line]
    if name_lines:
        try:
            names = json.loads(name_lines[-1])
            if not isinstance(names, (dict, list)):
                raise ValueError('invalid class names')
            write_json(out_dir / 'pt_export_class_names.json', names)
        except (ValueError, TypeError) as error:
            raise RuntimeError('Ultralytics 导出器返回的类别身份无法解析') from error
    markers = [line.split('__CONVERSION_ONNX_PATH__=', 1)[1].strip()
               for line in (stdout or '').splitlines() if '__CONVERSION_ONNX_PATH__=' in line]
    if markers:
        exported = Path(markers[-1]).resolve()
        if (exported.suffix.lower() != '.onnx' or exported.parent != source.parent.resolve()
                or not exported.name.startswith(source.stem) or not exported.is_file()):
            raise RuntimeError('Ultralytics 返回的本次 ONNX 产物路径与冻结源模型不匹配')
        if (exported.stat().st_mtime_ns, exported.stat().st_size) == candidates_before.get(exported):
            raise RuntimeError('本次 ONNX 导出未更新已有同名产物，拒绝冒用旧文件')
    else:
        # Some isolated/mocked exporters cannot return a path. Their fallback
        # must still prove a fresh artifact; never silently reuse a stale file.
        changed = [path.resolve() for path in source.parent.glob(source.stem + '*.onnx')
                   if path.is_file() and (path.stat().st_mtime_ns, path.stat().st_size)
                   != candidates_before.get(path.resolve())]
        if len(changed) != 1:
            raise RuntimeError('无法唯一确认本次导出的 ONNX；拒绝复用旧产物')
        exported = changed[0]
    dst = out_dir / f'{safe_name(source.stem)}.onnx'
    shutil.copy2(exported, dst)
    if '__CONVERSION_RAW_DETECT__=yes' in (stdout or '').splitlines():
        write_json_atomic(detect_export_record, file_record(dst))
    append_log(log_file, f'ONNX 已生成：{dst}；SHA256={sha256_file(dst)}')
    return dst


def export_paddle_inference(source: Path, out_dir: Path, resource: Dict[str, Any], params: Dict[str, Any], log_file: Path) -> Path:
    if source.suffix.lower() in {'.pdmodel', '.pdiparams'}:
        model_dir = source.parent
        dst = out_dir / 'paddle_inference'
        if dst.exists(): shutil.rmtree(dst)
        shutil.copytree(model_dir, dst)
        return dst
    if source.suffix.lower() != '.pdparams':
        raise RuntimeError('Paddle Inference 导出只接受 .pdparams 训练权重或已有 .pdmodel/.pdiparams。')
    paddledet_raw = str(resource.get('paddledet_dir') or params.get('paddledet_dir') or '').strip()
    paddledet_dir = Path(paddledet_raw) if paddledet_raw else None
    python_path = str(resource.get('paddle_python') or params.get('paddle_python') or resource.get('python_path') or sys.executable)
    config_path = Path(str(params.get('config_path') or resource.get('config_path') or ''))
    export_py = (paddledet_dir / 'tools' / 'export_model.py') if paddledet_dir else None
    if not paddledet_dir or not paddledet_dir.exists() or not export_py or not export_py.exists():
        raise RuntimeError('未找到 PaddleDetection/tools/export_model.py，请在部署资源中配置 PaddleDetection 目录。')
    if not config_path.exists():
        raise RuntimeError('没有找到该 .pdparams 对应的训练 yml 配置，无法真实导出 Paddle Inference 模型。')
    out_root = out_dir / 'paddle_export'
    out_root.mkdir(parents=True, exist_ok=True)
    cmd = [python_path, str(export_py), '-c', str(config_path), '--output_dir', str(out_root), '-o', f'weights={source}']
    run_cmd(cmd, paddledet_dir, log_file)
    dirs = [p for p in out_root.rglob('*') if p.is_dir() and ((p/'model.pdmodel').exists() or (p/'model.json').exists() or (p/'model.pdiparams').exists())]
    if not dirs:
        # Paddle 3.x may export model.json instead of model.pdmodel
        dirs = [p.parent for p in out_root.rglob('*.pdiparams')]
    if not dirs:
        raise RuntimeError('PaddleDetection export_model.py 已执行，但没有找到推理模型输出。')
    model_dir = dirs[0]
    final_dir = out_dir / 'paddle_inference'
    if final_dir.exists(): shutil.rmtree(final_dir)
    shutil.copytree(model_dir, final_dir)
    append_log(log_file, f'Paddle Inference 模型已生成：{final_dir}')
    return final_dir


def paddle_inference_to_onnx(model_dir: Path, out_dir: Path, resource: Dict[str, Any], params: Dict[str, Any], log_file: Path) -> Path:
    paddle2onnx = which([str(resource.get('paddle2onnx_path') or ''), 'paddle2onnx'])
    if not paddle2onnx:
        raise RuntimeError('需要把飞桨模型转换到 ONNX，但当前部署资源没有检测到 paddle2onnx。请在飞桨环境安装 paddle2onnx 或配置命令路径。')
    model_file = None
    params_file = None
    for name in ['model.pdmodel', 'model.json']:
        p = model_dir / name
        if p.exists(): model_file = p; break
    p = model_dir / 'model.pdiparams'
    if p.exists(): params_file = p
    if not model_file or not params_file:
        raise RuntimeError('Paddle Inference 目录缺少 model.pdmodel/model.json 或 model.pdiparams。')
    out = out_dir / 'model_from_paddle.onnx'
    # paddle2onnx CLI supports model_dir and save_file on current releases.
    cmd = [paddle2onnx, '--model_dir', str(model_dir), '--model_filename', model_file.name, '--params_filename', params_file.name, '--save_file', str(out)]
    run_cmd(cmd, out_dir, log_file)
    if not out.exists():
        raise RuntimeError('paddle2onnx 已执行，但没有生成 ONNX。')
    return out


def prepare_onnx(source: Path, out_dir: Path, resource: Dict[str, Any], params: Dict[str, Any], log_file: Path) -> Path:
    from platform_core.color_adapter import adapt_onnx_color_input
    from platform_core.onnx_topology import repair_onnx_topology

    ext = source.suffix.lower()
    if ext in {'.pt', '.pth', '.onnx'}:
        original = export_pt_to_onnx(source, out_dir, resource, params, log_file)
    elif ext in {'.pdparams', '.pdmodel', '.pdiparams'}:
        inf = export_paddle_inference(source, out_dir, resource, params, log_file)
        original = paddle_inference_to_onnx(inf, out_dir, resource, params, log_file)
    else:
        raise RuntimeError(f'当前源模型格式 {ext} 暂不能转换为 ONNX。')
    checked, topology_evidence = repair_onnx_topology(original, out_dir)
    params['onnx_topology_evidence'] = topology_evidence
    if topology_evidence['applied']:
        append_log(log_file, f"ONNX 仅调整节点拓扑顺序：{topology_evidence['moved_nodes']} 个节点变更位置；原始导出文件保留。")
    converted, evidence = adapt_onnx_color_input(checked, out_dir, params)
    params['color_adapter_evidence'] = evidence
    if evidence.get('applied'):
        append_log(log_file, '颜色适配生效：' + evidence['source_color_order'].upper()
                   + ' → ' + evidence['input_color_order'].upper() + '；ONNX Runtime数值等价验证通过。')
    return converted


def preflight_vendor_tool(target: str, resource: Dict[str, Any], params: Dict[str, Any]):
    root_raw = str(resource.get('tool_root') or '').strip()
    if target == 'tensorrt':
        tool = which([str(resource.get('trtexec_path') or ''), str(Path(root_raw)/'bin'/'trtexec') if root_raw else '', 'trtexec'])
        if not tool:
            raise ConversionError('TENSORRT_NOT_FOUND', '未检测到 trtexec，无法生成 TensorRT Engine。', solution='请在 NVIDIA 部署服务器安装 TensorRT，并在部署资源中配置 trtexec 路径。')
    elif target == 'ascend':
        tool = which([str(resource.get('atc_path') or ''), str(Path(root_raw)/'bin'/'atc') if root_raw else '', 'atc'])
        if not tool:
            raise ConversionError('ATC_NOT_FOUND', '未检测到 CANN ATC，无法生成 Ascend OM。', solution='请在 Linux 转换服务器安装华为 CANN Toolkit，并配置 ATC 路径和环境脚本。')
    elif target == 'sophon':
        return require_sophon_toolchain(resource, chip=str(params.get('chip') or '').lower(), precision=str(params.get('precision') or 'fp16'))
    elif target == 'cambricon':
        from platform_core.cambricon_runtime import verify_probe
        try:
            return verify_probe(resource)
        except ValueError as error:
            raise ConversionError(
                'MAGICMIND_ENVIRONMENT_UNAVAILABLE', str(error),
                solution=getattr(error, 'solution', '') or
                '请管理员核对 MagicMind 1.14.2、受控容器入口、固定镜像摘要和运行身份后重新检测部署资源。',
            ) from error
    elif target == 'rockchip':
        py = str(resource.get('python_path') or params.get('rknn_python') or sys.executable)
        if not py or not Path(py).exists():
            raise ConversionError('RKNN_TOOLKIT_NOT_FOUND', '瑞芯微转换需要一个安装了 RKNN-Toolkit2 的 Python 环境。', solution='请在 Linux x86_64 转换环境安装官方 RKNN-Toolkit2，并配置该环境的 Python 路径。')
        probe = probe_rknn_toolkit(py,**({"target_chips":[params["chip"]]} if params.get("constraint_id")=="rknn-verified" else {}))
        if not probe["available"]:
            if probe.get("error_code") == RKNN_ONNX_DEPENDENCY_CODE:
                raise ConversionError(
                    RKNN_ONNX_DEPENDENCY_CODE,
                    str(probe["error"]),
                    solution=(
                        f"请在转换节点执行 {py} -m pip install --no-deps "
                        "--force-reinstall onnx==1.18.0；然后检查 "
                        "hasattr(onnx, 'mapping') 是否为 True。"
                    ),
                )
            raise ConversionError(
                'RKNN_TOOLKIT_NOT_FOUND',
                'RKNN 转换 Python 环境未就绪：' + str(probe.get('error') or 'RKNN-Toolkit2 不可用')[-500:],
                solution='请检查转换节点的 RKNN Python 路径及 Toolkit2 安装。',
            )
        return probe


def validate_onnx_runtime(onnx_path: Path, params: Dict[str, Any], log_file: Path, *, expected_precision: str | None = None) -> Dict[str, Any]:
    stage = 'dependencies'
    try:
        import numpy as np
        import onnx
        import onnxruntime as ort

        stage = 'read_onnx'
        model = onnx.load(str(onnx_path))
        stage = 'checker'
        onnx.checker.check_model(model)
        stage = 'contract'
        floating_types = {t.data_type for t in model.graph.initializer}
        floating_types.update(t.type.tensor_type.elem_type for t in model.graph.input)
        if expected_precision == 'fp16' and onnx.TensorProto.FLOAT16 not in floating_types:
            raise ValueError('ONNX requested precision FP16 was not applied by the exporter')
        if expected_precision == 'fp32' and floating_types.intersection({onnx.TensorProto.FLOAT16, onnx.TensorProto.BFLOAT16}):
            raise ValueError('ONNX requested precision FP32 differs from exported tensors')
        stage = 'runtime_load'
        session = ort.InferenceSession(str(onnx_path), providers=['CPUExecutionProvider'])
        feeds = {}
        height, width = conversion_input_shape(params)
        expected_shape = [int(params.get('batch') or 1), 3, height, width]
        actual_shapes = []
        dtype_map = {
            'tensor(float)': np.float32,
            'tensor(float16)': np.float16,
            'tensor(double)': np.float64,
            'tensor(int64)': np.int64,
            'tensor(int32)': np.int32,
        }
        if params.get('kind') == 'sophon' and len(session.get_inputs()) != 1:
            raise ValueError('Sophon首期只支持单一NCHW输入')
        for input_meta in session.get_inputs():
            if params.get('kind') == 'sophon' and list(input_meta.shape) != expected_shape:
                raise ValueError(f'ONNX input shape {input_meta.shape} 与编译尺寸 {expected_shape} 不一致')
            if params.get('kind') in {'rockchip','ascend','tensorrt'} and len(input_meta.shape)==4 and any(type(d) is int and d>0 and d!=expected_shape[i] for i,d in enumerate(input_meta.shape)):
                raise ValueError(f'ONNX input shape {input_meta.shape} differs from requested shape {expected_shape}')
            actual_shapes.append(list(input_meta.shape))
            dtype = dtype_map.get(input_meta.type)
            if dtype is None:
                raise ValueError(f'暂不支持 ONNX 输入类型：{input_meta.type}')
            shape = []
            for index, dimension in enumerate(input_meta.shape):
                if isinstance(dimension, int) and dimension > 0:
                    shape.append(dimension)
                elif len(input_meta.shape) == 4:
                    shape.append(expected_shape[index])
                else:
                    shape.append(1)
            feeds[input_meta.name] = np.zeros(shape, dtype=dtype)
        stage = 'runtime_inference'
        outputs = session.run(None, feeds)
        result = {
            'checker': 'passed',
            'runtime': 'onnxruntime',
            'runtime_version': ort.__version__,
            'input_names': [item.name for item in session.get_inputs()],
            'input_shapes': actual_shapes,
            'output_names': [item.name for item in session.get_outputs()],
            'output_count': len(outputs),
            # Declared graph metadata plus the shapes/dtypes actually observed by
            # the same ORT probe. This is evidence, not a synthetic re-inference.
            'output_shapes': [list(item.shape) for item in session.get_outputs()],
            'output_types': [item.type for item in session.get_outputs()],
            'output_inferred_shapes': [list(np.asarray(value).shape) for value in outputs],
            'output_dtypes': [str(np.asarray(value).dtype) for value in outputs],
            'input_types': [item.type for item in session.get_inputs()],
            'floating_tensor_types': sorted({onnx.TensorProto.DataType.Name(t.data_type) for t in model.graph.initializer if t.data_type in (onnx.TensorProto.FLOAT, onnx.TensorProto.FLOAT16, onnx.TensorProto.DOUBLE, onnx.TensorProto.BFLOAT16)}),
            'opset_imports': {item.domain: item.version for item in model.opset_import},
        }
        append_log(log_file, 'ONNX Checker 与 ONNX Runtime 空白输入推理验证通过。')
        return result
    except Exception as error:
        code = {
            'read_onnx': 'ONNX_GRAPH_TOPOLOGY_INVALID',
            'checker': 'ONNX_GRAPH_TOPOLOGY_INVALID',
            'runtime_load': 'ONNX_RUNTIME_LOAD_FAILED',
            'runtime_inference': 'ONNX_RUNTIME_INFERENCE_FAILED',
        }.get(stage, 'ONNX_VALIDATION_FAILED')
        raise ConversionError(
            code,
            f'ONNX {stage} 阶段验证失败：{error}',
            solution='检查原始导出图、FP16 精度、输入契约与 Runtime 算子支持；不得跳过验证。',
        ) from error


def build_tensorrt(onnx: Path, out_dir: Path, resource: Dict[str, Any], params: Dict[str, Any], log_file: Path) -> Path:
    root_raw = str(resource.get('tool_root') or '').strip()
    trtexec = which([str(resource.get('trtexec_path') or ''), str(Path(root_raw)/'bin'/'trtexec') if root_raw else '', 'trtexec'])
    if not trtexec:
        raise ConversionError(
            'TENSORRT_NOT_FOUND',
            '未检测到 trtexec，无法生成 TensorRT Engine。',
            solution='请在 NVIDIA 部署服务器安装 TensorRT，并在部署资源中配置 trtexec 路径。',
        )
    precision = str(params.get('precision') or 'fp16').lower()
    if precision == 'int8':
        raise RuntimeError('v39 当前 TensorRT INT8 不做伪转换：需要真实 Q/DQ ONNX 或校准器。请先使用 FP16，或后续配置 INT8 校准缓存。')
    engine = out_dir / f'{safe_name(onnx.stem)}_{precision}.engine'
    cmd = [trtexec, f'--onnx={onnx}', f'--saveEngine={engine}']
    if precision == 'fp16': cmd.append('--fp16')
    if precision == 'fp32': cmd.append('--noTF32')
    workspace = int(params.get('workspace_mb') or 2048)
    # TensorRT 10 使用 --memPoolSize；较老版本使用 --workspace。先读帮助信息，避免固定参数导致真实环境转换失败。
    try:
        hp = subprocess.run([trtexec, '--help'], capture_output=True, text=True, encoding='utf-8', errors='ignore', timeout=15)
        help_text = (hp.stdout or '') + '\n' + (hp.stderr or '')
    except Exception:
        help_text = ''
    if '--memPoolSize' in help_text:
        cmd.append(f'--memPoolSize=workspace:{workspace}M')
    elif '--workspace' in help_text:
        cmd.append(f'--workspace={workspace}')
    else:
        append_log(log_file, '未识别 trtexec workspace 参数版本，使用当前版本推荐的 --memPoolSize。')
        cmd.append(f'--memPoolSize=workspace:{workspace}M')
    run_cmd(cmd, out_dir, log_file)
    if not engine.exists(): raise RuntimeError('TensorRT 转换结束，但没有生成 .engine 文件。')
    return engine


def find_tpu_tools(resource: Dict[str, Any]):
    tools = find_sophon_tools(resource)
    return tools["model_transform"], tools["model_deploy"], tools["run_calibration"]


def _sophon_offline_reference_input(onnx: Path, out_dir: Path, height: int, width: int) -> Path:
    """Deterministic synthetic compiler probe, explicitly NOT a field-image test."""
    if height * width > 4_194_304:
        raise ConversionError("SOPHON_REFERENCE_INPUT_TOO_LARGE", "离线参照输入超过安全像素上限",
                              solution="请缩小输入尺寸或使用转换后真实图片数值验证。")
    import numpy as np
    import onnxruntime as ort
    session = ort.InferenceSession(str(onnx), providers=["CPUExecutionProvider"])
    inputs = session.get_inputs()
    if len(inputs) != 1 or list(inputs[0].shape) != [1, 3, height, width]:
        raise ConversionError("SOPHON_REFERENCE_INPUT_SHAPE", "官方数值对照需要唯一固定形状 NCHW 输入",
                              solution="请检查 ONNX 与转换输入尺寸、batch 是否一致。")
    if inputs[0].type not in {"tensor(float)", "tensor(float16)"}:
        raise ConversionError("SOPHON_REFERENCE_INPUT_DTYPE", "官方对照尚不支持该 ONNX 输入精度",
                              solution="请使用单输入 FP32/FP16 ONNX，或检查预处理合同。")
    x = np.linspace(0, 1, width, dtype=np.float32)[None, :]
    y = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    sample = np.stack((np.broadcast_to(x, (height, width)),
                       np.broadcast_to(y, (height, width)), (x + y) / 2), axis=0)[None]
    dtype = np.float16 if inputs[0].type == "tensor(float16)" else np.float32
    path = out_dir / "sophon_synthetic_input_v1.npz"
    np.savez(path, **{inputs[0].name: sample.astype(dtype)})
    return path


def verify_sophon_pt_class_identity(source_trace: dict, observed_names, *, is_pt: bool) -> str:
    """A frozen version's label claim is not yet proof of PT checkpoint order."""
    label_binding = source_trace.get('label_binding') or {}
    if not is_pt or label_binding.get('status') != 'verified':
        return 'unavailable'
    if isinstance(observed_names, dict):
        observed = [observed_names.get(str(i), observed_names.get(i)) for i in range(len(observed_names))]
    elif isinstance(observed_names, list):
        observed = observed_names
    else:
        return 'unavailable'
    codes = source_trace.get('label_codes') or []
    if not codes or [str(value) for value in observed] != codes:
        raise ConversionError('MODEL_CLASS_IDENTITY_MISMATCH', 'PT 类别名称/顺序与冻结版本映射不一致',
            solution='请检查版本 label_schema 与 PT 内 names，不能仅依赖类别数量或历史默认映射。')
    return 'matched'


SOPHON_DETECT_LAYOUTS = {'yolo', 'yolo_v8', 'yolo11', 'ultralytics_yolo'}


def collect_sophon_direct_onnx_label_evidence(source_trace: dict, *, source, computed_source_sha: str,
                                              source_sha_recheck: dict, onnx: Path,
                                              source_meta: dict | None = None) -> dict:
    """Authoritative label/order/output-contract evidence for directly imported ONNX.

    A directly imported ONNX never needs a PT export receipt, but a frozen version
    label claim alone is not enough.  The source SHA recheck, verified label
    binding, ordered labels, ONNX metadata names and declared Detect output
    layout must agree; category count is never inferred from output shape.
    """
    trace = source_trace if isinstance(source_trace, dict) else {}
    meta = source_meta if isinstance(source_meta, dict) else {}
    missing: list[str] = []
    algorithm_id = str(trace.get('algorithm_id') or meta.get('algorithm_id') or '').strip()
    version_id = str(trace.get('version_id') or meta.get('version_id') or '').strip()
    authority_verified = bool(algorithm_id and version_id)
    if not authority_verified:
        missing.append('缺少权威算法版本来源身份')
    recheck = source_sha_recheck if isinstance(source_sha_recheck, dict) else {}
    sha_matched = (recheck.get('status') == 'matched'
                   and str(recheck.get('computed_sha256') or '') == computed_source_sha)
    if not sha_matched:
        missing.append('源模型 SHA256 未与冻结摘要匹配')
    raw_codes = trace.get('label_codes')
    codes_valid = (isinstance(raw_codes, list) and bool(raw_codes)
                   and all(isinstance(code, str) and code.strip() for code in raw_codes)
                   and len(set(raw_codes)) == len(raw_codes))
    codes = list(raw_codes) if codes_valid else []
    if not codes_valid:
        missing.append('缺少有效且不重复的有序类别标签 label_codes')
    binding = trace.get('label_binding') if isinstance(trace.get('label_binding'), dict) else {}
    binding_verified = binding.get('status') == 'verified'
    if not binding_verified:
        missing.append('冻结 label_binding 未验证')
    else:
        labels_digest = hashlib.sha256(json.dumps(
            codes, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()
        binding_problems = []
        if not codes:
            binding_problems.append('label_binding 缺少对应类别标签')
        if str(binding.get('source_sha256') or '').lower() != computed_source_sha:
            binding_problems.append('label_binding.source_sha256 与当前源模型不一致')
        if binding.get('class_count') != len(codes):
            binding_problems.append('label_binding.class_count 与标签数量不一致')
        if binding.get('class_ids') != list(range(len(codes))):
            binding_problems.append('label_binding.class_ids 顺序无效')
        if str(binding.get('mapping_sha256') or '') != labels_digest:
            binding_problems.append('label_binding.mapping_sha256 与冻结标签顺序不一致')
        if binding.get('algorithm_id') and str(binding.get('algorithm_id')) != algorithm_id:
            binding_problems.append('label_binding.algorithm_id 与来源不一致')
        if binding.get('version_id') and str(binding.get('version_id')) != version_id:
            binding_problems.append('label_binding.version_id 与来源不一致')
        schema = trace.get('label_schema')
        if isinstance(schema, list) and schema:
            try:
                normalized = sorted(
                    [dict(row, class_id=int(row.get('class_id'))) for row in schema],
                    key=lambda row: int(row.get('class_id')))
                schema_digest = hashlib.sha256(json.dumps(
                    normalized, ensure_ascii=False, sort_keys=True, separators=(',', ':')
                ).encode('utf-8')).hexdigest()
            except (TypeError, ValueError):
                schema_digest = ''
            if not schema_digest or str(binding.get('schema_sha256') or '') != schema_digest:
                binding_problems.append('label_binding.schema_sha256 与冻结类别结构不一致')
        if binding_problems:
            binding_verified = False
            missing.extend(binding_problems)
    output_contract = trace.get('output_contract') if isinstance(trace.get('output_contract'), dict) else {}
    declared_layout = str(output_contract.get('layout') or '').strip().lower()
    contract_verified = declared_layout in SOPHON_DETECT_LAYOUTS
    if not contract_verified:
        missing.append('缺少经核验的 output_contract.layout 检测输出合同')
    metadata_names = None
    metadata_status = 'unreadable'
    try:
        import onnx as onnx_model
        from platform_core.detect_contract import metadata_props, parse_names
        props = metadata_props(onnx_model.load(str(onnx), load_external_data=False))
        if 'names' in props:
            metadata_names = parse_names(props.get('names'))
            metadata_status = ('matched' if codes and list(metadata_names) == codes else 'mismatch')
        else:
            missing.append('ONNX 元数据缺少 names 类别顺序')
            metadata_status = 'missing'
    except Exception as error:  # noqa: BLE001 - evidence must fail closed, never fall back to shape
        missing.append(f'ONNX 元数据 names 无法核验：{error}')
        metadata_status = 'unreadable'
    if metadata_names is not None and codes and list(metadata_names) != list(codes):
        missing.append('ONNX 元数据 names 与冻结标签顺序不一致')
    status = 'verified' if not missing else 'incomplete'
    return {
        'schema': DIRECT_ONNX_LABEL_EVIDENCE_SCHEMA,
        'source_kind': 'direct_onnx',
        'status': status,
        'missing': missing,
        'source_sha256': computed_source_sha,
        'recorded_source_sha256': str(recheck.get('recorded_sha256') or ''),
        'algorithm_id': algorithm_id,
        'version_id': version_id,
        'label_codes': list(codes),
        'label_schema': list(trace.get('label_schema') or []) if isinstance(trace.get('label_schema'), list) else [],
        'checks': {
            'source_sha256': {
                'status': 'matched' if sha_matched else 'unmatched',
                'matched': sha_matched,
                'recorded_sha256': str(recheck.get('recorded_sha256') or ''),
                'computed_sha256': computed_source_sha,
            },
            'authority': {
                'status': 'verified' if authority_verified else 'missing',
                'verified': authority_verified,
                'algorithm_id': algorithm_id,
                'version_id': version_id,
            },
            'label_order': {
                'status': 'verified' if codes_valid else 'missing',
                'verified': codes_valid,
                'codes': list(codes),
            },
            'label_binding': {
                'status': 'verified' if binding_verified else 'invalid',
                'verified': binding_verified,
                'declared_status': str(binding.get('status') or ''),
                'source_sha256': str(binding.get('source_sha256') or ''),
                'class_ids': binding.get('class_ids') if isinstance(binding.get('class_ids'), list) else [],
                'class_count': binding.get('class_count'),
                'mapping_sha256': str(binding.get('mapping_sha256') or ''),
                'schema_sha256': str(binding.get('schema_sha256') or ''),
            },
            'onnx_metadata_names': {
                'status': metadata_status,
                'names': list(metadata_names) if metadata_names is not None else [],
            },
            'output_contract': {
                'status': 'verified' if contract_verified else 'missing',
                'layout': declared_layout,
            },
        },
    }


def verify_sophon_direct_onnx_label_evidence(source_trace: dict, *, source, computed_source_sha: str,
                                             source_sha_recheck: dict, onnx: Path,
                                             source_meta: dict | None = None) -> tuple[list[str], list[str]]:
    evidence = collect_sophon_direct_onnx_label_evidence(
        source_trace, source=source, computed_source_sha=computed_source_sha,
        source_sha_recheck=source_sha_recheck, onnx=onnx, source_meta=source_meta)
    return (list(evidence['label_codes']) if evidence['status'] == 'verified' else []), list(evidence['missing'])


def inspect_sophon_model(model, *, python, tool, chip, cwd, log_file, env, timeout=None):
    import re

    del timeout  # conversion inspection has no execution deadline
    artifact = file_record(model)
    info = run_cmd(tool_argv(python, "model_tool", tool, "--info", str(model)),
                   cwd, log_file, env=env, timeout=None, stage="Sophon model_tool --info")
    observed_chips = set(re.findall(r"\b(?:bm|cv)\d+[a-z]*\b", info.lower()))
    if observed_chips != {chip}:
        raise ConversionError("SOPHON_MODEL_CHIP_MISMATCH", "BMODEL结构检查未确认唯一目标芯片",
                              solution="请检查model_tool与编译工具版本，拒绝把BMODEL登记为其他芯片。")
    return artifact, info[-8000:]


def verify_sophon_top_failure(error, *, onnx, onnx_identity, mlir, name, baseline, top_output, labels,
                              preprocessing, shape, environment, sdk_env, timeout=None, log_file):
    from platform_core.deployment import sophon_numeric as numeric
    import numpy as np

    del timeout  # TOP comparison has no execution deadline
    tools, py = environment["tools"], environment["python_path"]
    if (error.returncode != 1 or not labels or not is_sophon_1302_compatible(environment.get("version"))
            or not tools.get("model_runner") or not tools.get("npz_tool")):
        raise ValueError("缺少已验证 Detect 导出或已审计的 SDK 比较能力")
    failed_tensor, original_count = numeric.original_failed_tensor(error.output)
    cwd = mlir.parent
    reference = cwd / f"{name}_ref_outputs.npz"
    sdk_input = cwd / f"{name}_in_f32.npz"
    report = cwd / "sophon_top_official_replay.csv"
    report.unlink(missing_ok=True)
    bound_files = {"onnx": onnx, "original_input": baseline, "sdk_input": sdk_input,
                   "sdk_onnx_reference": reference, "top_output": top_output,
                   **{role: Path(tools[role]) for role in ("model_runner", "npz_tool", "model_transform", "model_deploy")}}
    records = {key: file_record(path) for key, path in bound_files.items()}
    mlir_identity = numeric.mlir_records(mlir)
    if records["onnx"] != onnx_identity:
        raise ValueError("源 ONNX 在官方验证期间发生变化")

    def sdk_command(role, *arguments, stage, timeout=None):
        return run_cmd(tool_argv(py, role, tools[role], *arguments), cwd, log_file,
                       env=sdk_env, timeout=timeout, stage=stage)

    help_text = sdk_command("model_runner", "--help", stage="Sophon TOP runner 预检", timeout=20)
    if not all(re.search(rf"(?<![\w-]){option}(?![\w-])", help_text) for option in ("--input", "--model", "--output")):
        raise ValueError("SDK 未声明 TOP runner 所需参数")
    session, contract = numeric.detector_contract(onnx, labels=labels, preprocessing=preprocessing, shape=shape)
    with np.load(reference, allow_pickle=False) as ref, np.load(top_output, allow_pickle=False) as top:
        common = set(ref.files) & set(top.files)
    # Replay all shared tensors with the unchanged SDK tolerance. The original
    # compare may sample its inputs, so the replay may compare more tensors.
    try:
        sdk_command("npz_tool", "compare", str(top_output), str(reference), "--tolerance", "0.99,0.99",
                    "--forall", "--save", str(report), stage="Sophon 官方数值全张量重放")
    except ConversionCommandFailed as replay_error:
        if replay_error.returncode not in {1, 255} or numeric.original_failed_tensor(
                replay_error.output, require_tolerance=False) != (
                failed_tensor, len(common)):
            raise ValueError("官方重放未确认相同的唯一失败张量") from replay_error
    else:
        raise ValueError("官方重放未复现原始失败")
    if (len(common) < original_count or numeric.read_official_comparison(report, common) != {failed_tensor}):
        raise ValueError("官方重放存在未知失败或遗漏张量")

    def run_top(sample_id, values):
        input_file = cwd / f"sophon_top_{sample_id}_input.npz"
        output_file = cwd / f"sophon_top_{sample_id}_output.npz"
        input_file.unlink(missing_ok=True)
        output_file.unlink(missing_ok=True)
        np.savez(input_file, **values)
        input_identity = file_record(input_file)
        sdk_command("model_runner", "--input", str(input_file), "--model", str(mlir),
                    "--output", str(output_file), stage=f"Sophon TOP 验证 {sample_id}")
        if file_record(input_file) != input_identity:
            raise ValueError("TOP 样本输入在推理期间发生变化")
        return input_file, output_file

    try:
        samples = numeric.verify_top_samples(session, contract, baseline_input=baseline, sdk_input=sdk_input,
                                            reference=reference, top_output=top_output, failed_tensor=failed_tensor,
                                            run_top=run_top)
    except numeric.NumericToleranceError as tolerance_error:
        tolerance_error.top_verification_context = {
            "policy": numeric.POLICY,
            "scope": "TOP_MLIR_SYNTHETIC_CANDIDATE_ONLY",
            "identity": {**records, **mlir_identity, "report": file_record(report)},
            "contract": contract,
            "failed_tensor": failed_tensor,
            "original_compared": original_count,
            "sdk_version": environment["version"],
            "official_exit_code": error.returncode,
        }
        raise
    if (mlir_identity != numeric.mlir_records(mlir)
            or any(records[key] != file_record(path) for key, path in bound_files.items())):
        raise ValueError("TOP 验证期间源文件或工具身份发生变化")
    return {"policy": numeric.POLICY, "scope": "TOP_MLIR_SYNTHETIC_CANDIDATE_ONLY",
            "official_transform_status": "FAILED", "official_exit_code": error.returncode,
            "official_tolerance": "0.99,0.99", "original_compared": original_count,
            "failed_count": 1, "failed_tensors": [failed_tensor],
            "sdk_version": environment["version"], "inputs_protocol": "sophon_top_synthetic_v1",
            "contract": contract, "identity": {**records, **mlir_identity, "report": file_record(report)},
            "samples": samples, "numeric_differences": numeric.comparison_differences(samples)}


def compare_sophon_simulation(simulator_output, tpu_output, *, command, required_outputs, onnx,
                              allow_additional_outputs=False, semantic_confirmed=False,
                              return_mapping=False, differences=None):
    from platform_core.deployment.sophon_numeric import compare_sophon_outputs

    # TPU-MLIR 1.30.2 model_deploy's default BModel correctness threshold,
    # independently reapplied after bounded simulation. This is not the
    # model_transform tolerance, which remains 0.99,0.99.
    return compare_sophon_outputs(
        onnx, simulator_output, tpu_output, command=command, required_outputs=required_outputs,
        tolerance="0.99,0.90", stage="Sophon BMODEL 官方数值比较",
        report_path=Path(simulator_output).with_suffix(".csv"),
        allow_additional_left=allow_additional_outputs,
        allow_additional_right=allow_additional_outputs,
        semantic_confirmed=semantic_confirmed, return_mapping=return_mapping,
        differences=differences,
    )


def verify_sophon_fp16_candidate(onnx, model, supplemental, *, run_sample):
    import numpy as np
    from platform_core.deployment import sophon_numeric as numeric

    samples = numeric.require_synthetic_sample_set(supplemental)
    top_contract = supplemental["contract"]
    session, contract = numeric.detector_contract(
        onnx, labels=top_contract["labels"], preprocessing=top_contract["input"],
        shape=top_contract["input_shape"],
    )
    if contract != top_contract or file_record(onnx) != supplemental["identity"]["onnx"]:
        raise ValueError("FP16 验证无法复核源 ONNX 或检测合同")
    artifact = file_record(model)
    output_name = contract["output_name"]
    input_name = contract["input_name"]
    rows = []
    for sample in samples:
        input_path = model.parent / sample["input"]["name"]
        if file_record(input_path) != sample["input"]:
            raise ValueError("FP16 验证输入摘要与 TOP 证据不一致")
        with np.load(input_path, allow_pickle=False) as input_data:
            value = input_data[input_name]
            if (input_data.files != [input_name] or list(value.shape) != contract["input_shape"]
                    or value.dtype != np.float32 or not np.isfinite(value).all()
                    or value.min() < 0 or value.max() > 1):
                raise ValueError("FP16 验证输入与源 RGB 张量合同不一致")
        reference = session.run([output_name], {input_name: value})[0]
        output_file = run_sample(sample["id"], input_path)
        output_record = file_record(output_file)
        with np.load(output_file, allow_pickle=False) as outputs:
            key = numeric.bind_final_outputs([output_name], outputs.files)[output_name]
            metrics = numeric.compare_detector_outputs(
                reference, outputs[key], class_count=len(contract["labels"]),
                input_extent=max(contract["input_shape"][-2:]), fp16=True,
                stage="FP16_SOURCE_ONNX_COMPARISON", sample_id=sample["id"], output_name=key,
            )
            for difference in metrics.get("differences") or []:
                difference["verification"] = "fp16_source_comparison"
                difference["input"] = sample["input"]
                difference["output"] = output_record
        if (file_record(input_path) != sample["input"] or file_record(model) != artifact
                or file_record(onnx) != supplemental["identity"]["onnx"]):
            raise ValueError("FP16 验证执行期间输入、BMODEL 或源 ONNX 发生变化")
        rows.append({"id": sample["id"], "input": sample["input"], "output": output_record,
                     "output_binding": {output_name: key}, "metrics": metrics})
    return {"policy": numeric.FP16_POLICY, "scope": "SYNTHETIC_ONLY", "artifact": artifact,
            "source_onnx": supplemental["identity"]["onnx"], "contract": contract, "samples": rows}


def verify_sophon_fp16_source(onnx, model, *, labels, preprocessing, shape, frozen_input,
                              frozen_input_record, run_sample):
    """Independent final-output comparison against the frozen input and source ONNX.

    This protocol never reads ``sophon_top_supplemental.json``: it binds the
    same attempt's source ONNX, frozen input, BMODEL and actual final output.
    """
    import numpy as np
    from platform_core.deployment import sophon_numeric as numeric

    if not labels:
        raise ValueError("独立源 ONNX 对照缺少经核验的有序类别标签")
    session, contract = numeric.detector_contract(
        onnx, labels=list(labels), preprocessing=preprocessing, shape=list(shape))
    onnx_record = file_record(onnx)
    artifact = file_record(model)
    input_path = Path(frozen_input)
    if file_record(input_path) != frozen_input_record:
        raise ValueError("独立源 ONNX 对照冻结输入摘要不一致")
    output_name = contract["output_name"]
    input_name = contract["input_name"]
    with np.load(input_path, allow_pickle=False) as input_data:
        value = input_data[input_name]
        if (input_data.files != [input_name] or list(value.shape) != contract["input_shape"]
                or value.dtype != np.float32 or not np.isfinite(value).all()
                or value.min() < 0 or value.max() > 1):
            raise ValueError("独立源 ONNX 对照冻结输入与源 RGB 张量合同不一致")
    reference = session.run([output_name], {input_name: value})[0]
    output_file = run_sample("rgb-gradient", input_path)
    output_record = file_record(output_file)
    with np.load(output_file, allow_pickle=False) as outputs:
        key = numeric.bind_final_outputs([output_name], outputs.files)[output_name]
        metrics = numeric.compare_detector_outputs(
            reference, outputs[key], class_count=len(contract["labels"]),
            input_extent=max(contract["input_shape"][-2:]), fp16=True,
            stage="FP16_SOURCE_ONNX_COMPARISON", sample_id="rgb-gradient", output_name=key,
        )
        for difference in metrics.get("differences") or []:
            difference["verification"] = "fp16_source_comparison"
            difference["input"] = dict(frozen_input_record)
            difference["output"] = dict(output_record)
    if (file_record(input_path) != frozen_input_record or file_record(model) != artifact
            or file_record(onnx) != onnx_record):
        raise ValueError("独立源 ONNX 对照执行期间冻结输入、BMODEL 或源 ONNX 发生变化")
    return {
        "policy": numeric.FP16_POLICY, "scope": "SYNTHETIC_ONLY",
        "protocol": numeric.FROZEN_SOURCE_PROTOCOL,
        "artifact": artifact, "source_onnx": onnx_record,
        "input": dict(frozen_input_record), "contract": contract,
        "samples": [{
            "id": "rgb-gradient", "input": dict(frozen_input_record),
            "output": output_record, "output_binding": {output_name: key},
            "metrics": metrics,
        }],
    }


def resume_sophon_bmodel(onnx, work, resource, params, log_file, *, toolchain, resume,
                        identity, job_id, attempt):
    import onnx as onnx_model
    from platform_core.deployment.sophon_checkpoint import BMODEL_CHECKPOINT, restore_bmodel_checkpoint

    try:
        candidate, supplemental = restore_bmodel_checkpoint(
            Path(resume["path"]).with_name(BMODEL_CHECKPOINT), work, digest=resume["bmodel"], onnx=onnx,
            job_id=resume["job_id"], attempt=resume["attempt"], identity=identity,
        )
        candidate_precision = candidate.get("precision") or (
            candidate.get("checkpoint_identity", {}).get("parameters", {}).get("precision"))
        if candidate_precision != params.get("precision"):
            raise ValueError("BMODEL 检查点精度与当前恢复请求不一致")
        if supplemental and candidate_precision != "fp16":
            raise ValueError("仅 FP16 候选具有现有补充验证协议；FP32 补充晋升不受支持，已阻断")
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise ConversionError("SOPHON_BMODEL_CHECKPOINT_REJECTED", str(error),
                              solution="该候选不能续验，请选择 ONNX 检查点。") from error
    tools, python = toolchain["tools"], toolchain["python_path"]
    sdk_env = toolchain.get("subprocess_env") or sophon_subprocess_env(resource, python_path=python)
    model = work / candidate["artifact"]["name"]
    reference = work / candidate["tpu_reference"]["name"]
    reference_record = candidate["tpu_reference"]
    top_reference = work / candidate["top_reference"]["name"]
    baseline = work / candidate["input"]["name"]
    artifact, info = inspect_sophon_model(model, python=python, tool=tools["model_tool"], chip=params["chip"],
                                         cwd=work, log_file=log_file, env=sdk_env, timeout=None)
    if artifact != candidate["artifact"]:
        raise ValueError("复制后的 BMODEL 与候选摘要不一致")

    def command(role, *args, stage):
        return run_cmd(tool_argv(python, role, tools[role], *args), work, log_file, env=sdk_env,
                       timeout=None, stage=stage)

    def simulate(sample_id, input_file):
        output = work / f"sophon_resumed_{sample_id}.npz"
        output.unlink(missing_ok=True)
        command("model_runner", "--input", str(input_file), "--model", str(model), "--output", str(output),
                stage=f"Sophon BMODEL 续验 {sample_id}")
        return output

    try:
        from platform_core.deployment import sophon_numeric as numeric

        try:
            contract = numeric.source_output_contract(onnx)
        except (OSError, ValueError, RuntimeError) as error:
            raise ConversionError(
                "SOPHON_OUTPUT_STRUCTURE_FAILED", f"续验源 ONNX 输出合同校验失败：{error}",
                solution="核对源 ONNX 输出声明；失败回执若包含身份匹配的 ONNX 检查点，可优先从正式续转入口复验。",
            ) from error
        try:
            top_report, top_mapping = numeric.compare_sophon_outputs(
                onnx, reference, top_reference, command=command, required_outputs=list(contract),
                tolerance="0.99,0.90" if params["precision"] == "fp16" else "0.99,0.99",
                stage="Sophon 续验 TPU IR 官方数值比较",
                report_path=top_reference.with_suffix(".csv"),
                allow_additional_left=bool(params.get("sophon_compare_all")),
                allow_additional_right=True,
                semantic_confirmed=bool(supplemental), return_mapping=True,
            )
        except (OSError, ValueError, RuntimeError) as error:
            raise sophon_numeric_failure(
                error, stage="续验 TPU IR ↔ TOP", numeric_code="SOPHON_TPU_IR_NUMERIC_FAILED",
                numeric_message="续验的 TPU IR 与 TOP 最终输出数值比较未通过",
                solution="请选择 ONNX 检查点重新转换；不得沿用未证明的参考输出",
            ) from error
        simulation = simulate("rgb-gradient", baseline)
        try:
            report, simulation_mapping = compare_sophon_simulation(
                simulation, reference, command=command, required_outputs=list(contract), onnx=onnx,
                allow_additional_outputs=bool(params.get("sophon_compare_all")),
                semantic_confirmed=bool(supplemental), return_mapping=True,
            )
        except (OSError, ValueError, RuntimeError) as error:
            raise sophon_numeric_failure(
                error, stage="续验 BMODEL 模拟输出", numeric_code="SOPHON_BMODEL_NUMERIC_FAILED",
                numeric_message="续验 BMODEL 模拟输出数值比较未通过",
                solution="检查续验 BMODEL 模拟结果及官方比较日志",
            ) from error
        if supplemental:
            comparison = verify_sophon_fp16_candidate(
                onnx, model, supplemental,
                run_sample=lambda sample_id, input_file: (
                    simulation if sample_id == "rgb-gradient" else simulate(sample_id, input_file)),
            )
            write_json_atomic(work / "sophon_fp16_source_comparison.json", comparison)
    except ConversionCommandTimeout as error:
        if (error.scope_stopped and file_record(model) == artifact
                and file_record(reference) == candidate["tpu_reference"]
                and file_record(baseline) == candidate["input"]
                and file_record(top_reference) == candidate["top_reference"]):
            write_json_atomic(work / BMODEL_CHECKPOINT, {
                **candidate, "attempt": attempt, "source_identity": {**candidate["source_identity"], "job_id": job_id},
            })
        raise ConversionError("SOPHON_BMODEL_SIMULATION_TIMEOUT", "BMODEL 续验超时",
                              solution="请核对模拟器日志。") from error
    if (file_record(model) != artifact or file_record(reference) != reference_record
            or file_record(baseline) != candidate["input"] or file_record(onnx) != candidate["onnx"]
            or file_record(top_reference) != candidate["top_reference"]):
        raise ValueError("BMODEL 续验输入、参考或产物在执行期间变化")
    promotion = None
    if supplemental:
        from platform_core.deployment.sophon_numeric import verify_candidate_images

        awaiting = {**candidate, "attempt": attempt, "compiler_numeric_status": "AWAITING_REAL_IMAGE_VALIDATION",
                    "source_identity": {**candidate["source_identity"], "job_id": job_id}}
        if not resume.get("diagnostic_images"):
            write_json_atomic(work / BMODEL_CHECKPOINT, awaiting)
            raise ConversionError("SOPHON_SUPPLEMENTAL_CANDIDATE", "候选已通过合成输入对照，仍需真实图片验证",
                                  solution="从转换日志提交独立诊断图片。")
        try:
            real_images = verify_candidate_images(
                onnx, model, supplemental, work.parent / "sophon-diagnostic", resume["diagnostic_images"],
                simulate=simulate,
            )
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            append_log(log_file, f"Sophon 候选诊断图片验证失败：{error}")
            stopped = error.scope_stopped if isinstance(error, ConversionCommandTimeout) else isinstance(
                error, (ValueError, KeyError, ConversionCommandFailed))
            if stopped and file_record(model) == artifact and file_record(onnx) == candidate["onnx"]:
                write_json_atomic(work / BMODEL_CHECKPOINT, awaiting)
            raise ConversionError("SOPHON_REAL_IMAGE_VALIDATION_FAILED", "Sophon 候选真实图片验证未通过",
                                  solution="查看数值日志，检查诊断样本覆盖与模型差异。") from error
        write_json_atomic(work / "sophon_real_image_evidence.json", real_images)
        promotion = {
            "original_official_transform": "FAILED", "original_official_tolerance": "0.99,0.99",
            "top_supplemental": candidate["supplemental"], "tpu_ir_official_status": "PASSED",
            "official_simulation_comparison": report,
            "synthetic_fp16_status": "PASSED", "synthetic_fp16": file_record(work / "sophon_fp16_source_comparison.json"),
            "real_image_status": "PASSED", "real_image_policy": real_images["policy"],
            "real_image_evidence": file_record(work / "sophon_real_image_evidence.json"),
            "source_onnx": candidate["onnx"], "artifact": artifact, "hardware_verified": False,
        }
        write_json_atomic(work / "sophon_promotion.json", promotion)
    write_json_atomic(work / "sophon_validation.json", {
        "structure": "passed", "chip": params["chip"], "precision": params["precision"],
        "hardware_verified": False, "model_validation_status": "incomplete",
        "toolchain": toolchain, "inspection": info, "artifact": artifact,
        "attempt": attempt, "source_identity": candidate.get("source_identity"),
        "compiler_numeric_status": "passed_with_top_supplemental" if promotion else "passed_synthetic_reference",
        "official_transform_status": "FAILED" if promotion else "PASSED", "tpu_ir_official_status": "PASSED",
        "promotion": promotion,
        "resumed_from": {"job_id": resume["job_id"], "attempt": resume["attempt"], "checkpoint_sha256": resume["bmodel"]},
        "split_simulation": {"tpu_reference": candidate["tpu_reference"], "input": candidate["input"],
                             "top_reference": candidate["top_reference"],
                             "tpu_ir_comparison_report": top_report,
                             "output_mappings": {"tpu_ir": top_mapping, "bmodel_simulation": simulation_mapping},
                             "simulation_output": file_record(simulation), "comparison_report": report},
    })
    return model


def _check_sophon_workspace(out_dir: Path, estimated_bytes: int) -> None:
    required = estimated_bytes + 64 * 1024 * 1024
    try:
        available = shutil.disk_usage(out_dir).free
    except OSError as error:
        raise ConversionError("SOPHON_WORKSPACE_UNAVAILABLE", "无法核验 Sophon 工作目录的可用空间。") from error
    if available < required:
        raise ConversionError(
            "SOPHON_WORKSPACE_SPACE_INSUFFICIENT",
            f"Sophon 工作目录可用空间不足（可用 {available} 字节，本阶段需预留 {required} 字节）。",
            solution="释放临时工作目录所在磁盘空间后重试。",
        )


def build_sophon(onnx: Path, out_dir: Path, resource: Dict[str, Any], params: Dict[str, Any], calibration_dir: Optional[Path], log_file: Path, *, verified_toolchain: Dict[str, Any] | None = None, verified_detect_labels=(), source_identity=None, stage_update=None, checkpoint_identity=None, attempt=None, quality_continuation=None, label_evidence_missing=()) -> Path:
    from platform_core.deployment import sophon_quality as quality
    if quality_continuation is not None:
        try:
            quality_continuation = quality.validate_continuation(quality_continuation)
        except ValueError as error:
            raise ConversionError("SOPHON_QUALITY_CONTINUATION_REJECTED", str(error),
                                  solution="请从原失败任务重新核对质量异常证据并确认，不能复用其他任务或检查点的人工确认。") from error
        if (not isinstance(checkpoint_identity, dict) or not checkpoint_identity
                or quality.digest(checkpoint_identity) != quality_continuation["checkpoint_identity_sha256"]):
            raise ConversionError("SOPHON_QUALITY_CONTINUATION_REJECTED",
                                  "人工确认续转与原检查点身份不一致",
                                  solution="请重新核对原失败任务、源摘要、参数和 SDK 身份后重新确认。")
    params = validate_target("sophon", params)
    environment = verified_toolchain if verified_toolchain is not None else require_sophon_toolchain(resource, chip=params["chip"], precision=params["precision"])
    tools, py = environment["tools"], environment["python_path"]
    sdk_env = environment.get("subprocess_env") or sophon_subprocess_env(resource, python_path=py)
    def stage_command(role, *arguments, stage, deadline=None):
        # ``deadline`` is only honored for an explicit SDK capability probe
        # (e.g. ``--help``). Conversion/compile/simulate/compare stages call
        # this without a deadline so they have no execution wall-clock limit.
        if stage_update is not None:
            stage_update(stage)
        return run_cmd(tool_argv(py, role, tools[role], *arguments), out_dir, log_file,
                       env=sdk_env, timeout=deadline, stage=stage)

    height, width = conversion_input_shape(params)
    # Caller supplies normalized NCHW in the selected input_color_order. Do not fuse
    # mean/scale/letterbox again. The exact caller contract travels in manifest.
    name = safe_name(str(params.get("model_name") or onnx.stem))
    mlir = out_dir / f"{name}.mlir"
    model = out_dir / f"{name}_{params['chip']}_{params['precision']}.bmodel"
    # A failed retry must not inherit an old compiled file from the work folder.
    mlir.unlink(missing_ok=True)
    model.unlink(missing_ok=True)
    (out_dir / "sophon_validation.json").unlink(missing_ok=True)
    candidate_evidence = out_dir / "sophon_candidate.json"
    candidate_evidence.unlink(missing_ok=True)
    supplemental_path = out_dir / "sophon_top_supplemental.json"
    supplemental_path.unlink(missing_ok=True)
    fp16_evidence_path = out_dir / "sophon_fp16_source_comparison.json"
    fp16_evidence_path.unlink(missing_ok=True)
    quality_warning_path = out_dir / "sophon_quality_warning.json"
    quality_warning_path.unlink(missing_ok=True)
    accepted_exception_path = out_dir / "sophon_quality_exception_accepted.json"
    accepted_exception_path.unlink(missing_ok=True)
    supplemental = None
    accepted_quality_exception = None
    quality_warning = None
    post_compile_differences = []
    unfinished_verifications = []
    reference_supported = environment.get("reference_supported") is True
    reference_available = environment.get("offline_reference_available") is True
    if reference_supported and not (reference_available and environment.get("numeric_compare_verified") is True):
        raise ConversionError(
            "SOPHON_NUMERIC_PROBE_FAILED",
            "该 SDK 声明支持官方数值对照，但预检未取得成功证据；拒绝跳过数值门槛继续编译",
            solution="检查 SDK 的 npz_tool、tqdm/numpy 依赖及最小 NPZ 对照；不得以跳过数值比较的方式发布 BMODEL。",
        )
    compare_all_requested = params.get("sophon_compare_all") is True
    if compare_all_requested and not (reference_available and environment.get("offline_compare_all_available") is True):
        raise ConversionError("SOPHON_COMPARE_ALL_UNAVAILABLE", "当前 SDK 不支持请求的全中间层数值诊断",
                              solution="请检查 TPU-MLIR 工具能力，常规转换使用官方最终输出数值对照。")
    split_simulation = (
        reference_available and not compare_all_requested and params["chip"] == "bm1688"
        and environment.get("separate_bmodel_simulation") is True
        and is_sophon_1302_compatible(environment.get("version"))
    )
    if split_simulation:
        sdk_help = stage_command("model_runner", "--help", deadline=20, stage="Sophon 模拟器能力预检")
        split_simulation = all(re.search(rf"(?<![\w-]){option}(?![\w-])", sdk_help)
                               for option in ("--input", "--model", "--output"))
        if not split_simulation:
            append_log(log_file, "Sophon 独立模拟器接口未确认，沿用 SDK 完整数值验证。")
    if split_simulation:
        if not sophon_artifact_retention_verified(environment):
            retention = environment.get("artifact_retention") or {}
            diagnostic = {key: retention[key] for key in ("entry_resolution", "source_mismatches") if key in retention}
            if diagnostic:
                append_log(log_file, "Sophon SDK 产物保留诊断：" + json.dumps(diagnostic, ensure_ascii=False))
            raise ConversionError(
                "SOPHON_TPU_REFERENCE_MISSING",
                "Sophon 预检未确认当前 SDK 会保留 TPU IR 参考输出，未开始编译。",
                solution="核对配置的 SDK 解释器、model_deploy 入口与安装源码，并重新检测转换资源。",
            )
    estimated_bytes = onnx.stat().st_size
    if reference_available:
        estimated_bytes += 2 * 3 * height * width * 4
    _check_sophon_workspace(out_dir, estimated_bytes)
    reference_input, reference_output = None, None
    transform_args = [
        "--model_name", name, "--model_def", str(onnx),
        "--input_shapes", f"[[1,3,{height},{width}]]", "--mlir", str(mlir)]
    if reference_available:
        reference_input = _sophon_offline_reference_input(onnx, out_dir, height, width)
        reference_output = out_dir / "sophon_mlir_reference_v1.npz"
        reference_output.unlink(missing_ok=True)
        transform_args.extend(["--test_input", str(reference_input), "--test_result", str(reference_output)])
        if verified_detect_labels:
            for suffix in ("_in_f32.npz", "_ref_outputs.npz"):
                (out_dir / f"{name}{suffix}").unlink(missing_ok=True)
    onnx_identity = file_record(onnx)
    reference_input_identity = file_record(reference_input) if reference_input is not None else None
    reference_output_identity = None
    source_contract = None
    top_mapping = None
    tpu_mapping = None
    tpu_compare_mapping = None
    bmodel_mapping = None
    try:
        stage_command("model_transform", *transform_args, stage="Sophon model_transform")
        file_record(mlir)
    except (subprocess.TimeoutExpired, ConversionCommandTimeout) as error:
        raise ConversionError("SOPHON_TRANSFORM_TIMEOUT", "算能 MLIR 转换或验证超时",
                              solution="请检查转换日志、模型复杂度和 SDK 资源。") from error
    except (RuntimeError, OSError, ValueError) as error:
        detail = error.output if isinstance(error, ConversionCommandFailed) else str(error)
        if not reference_available or "npz compare failed" not in detail.lower():
            raise ConversionError("SOPHON_TRANSFORM_FAILED", "算能 MLIR 转换失败或产物缺失",
                                  solution="请检查转换日志和 SDK 算子支持。") from error
        try:
            if not isinstance(error, ConversionCommandFailed) or not verified_detect_labels:
                raise ValueError("缺少已验证的源检测合同或官方进程回执")
            supplemental = verify_sophon_top_failure(
                error, onnx=onnx, onnx_identity=onnx_identity, mlir=mlir, name=name, baseline=reference_input,
                top_output=reference_output, labels=list(verified_detect_labels), preprocessing=params["preprocessing"],
                shape=[1, 3, height, width], environment=environment, sdk_env=sdk_env, timeout=None, log_file=log_file,
            )
            write_json_atomic(supplemental_path, supplemental)
        except Exception as verification_error:
            from platform_core.deployment import sophon_numeric as numeric
            if isinstance(verification_error, numeric.NumericToleranceError):
                context = getattr(verification_error, "top_verification_context", {}) or {}
                identity = dict(context.get("identity") or {})
                if verification_error.input_record:
                    identity["sample_input"] = verification_error.input_record
                if verification_error.output_record:
                    identity["sample_output"] = verification_error.output_record
                exception_record = quality.build_exception(
                    category="numeric_tolerance",
                    stage=verification_error.stage or "TOP_MLIR_SUPPLEMENTAL_SAMPLE",
                    sample_id=verification_error.sample_id,
                    output_name=verification_error.output_name,
                    metric=verification_error.metric,
                    details=verification_error.details,
                    original_error_code="SOPHON_TRANSFORM_NUMERIC_FAILED",
                    original_message=str(verification_error),
                    original_job_id=(source_identity or {}).get("job_id") or "",
                    attempt=int(attempt or 0),
                    checkpoint_identity=checkpoint_identity,
                    identity=identity,
                    sdk_version=context.get("sdk_version") or environment.get("version") or "",
                    contract=context.get("contract"),
                    failed_tensor=context.get("failed_tensor") or "",
                    official_transform_status="FAILED", official_tolerance="0.99,0.99",
                    input_record=verification_error.input_record,
                    output_record=verification_error.output_record,
                    evidence_root=out_dir,
                )
                if (quality_continuation is not None
                        and quality.continuation_matches(quality_continuation, exception_record, checkpoint_identity)):
                    accepted_quality_exception = exception_record
                    append_log(log_file, "人工确认质量异常匹配：保留原失败证据并继续编译候选")
                else:
                    append_log(log_file, f"TOP MLIR 补充验证未通过：{verification_error}")
                    raise ConversionError("SOPHON_TRANSFORM_NUMERIC_FAILED",
                                          f"算能 ONNX 与 MLIR 官方数值对照未通过：{verification_error}",
                                          solution="请检查完整比较日志和 TOP MLIR 补充验证记录。",
                                          evidence={"quality_exception": exception_record}) from error
            else:
                append_log(log_file, f"TOP MLIR 补充验证未通过：{verification_error}")
                raise ConversionError("SOPHON_TRANSFORM_NUMERIC_FAILED",
                                      f"算能 ONNX 与 MLIR 官方数值对照未通过：{verification_error}",
                                      solution="请检查完整比较日志和 TOP MLIR 补充验证记录。") from error
    if reference_available:
        from platform_core.deployment.sophon_numeric import NumericEvidenceError, source_output_contract, validate_final_output_archive

        try:
            source_contract = source_output_contract(onnx)
        except (OSError, ValueError, RuntimeError) as error:
            raise ConversionError(
                "SOPHON_OUTPUT_STRUCTURE_FAILED", f"TOP 阶段源 ONNX 输出合同结构校验失败：{error}",
                solution="核对源 ONNX 输出名称、静态 shape 与 dtype；失败回执若包含身份匹配的 ONNX 检查点可优先从正式续转入口复验。",
            ) from error
        try:
            top_mapping = validate_final_output_archive(
                reference_output, source_contract, allow_additional=True,
                semantic_confirmed=bool(verified_detect_labels), return_evidence=True,
                stage="TOP 参考输出归档")
            if (file_record(onnx) != onnx_identity
                    or file_record(reference_input) != reference_input_identity):
                raise NumericEvidenceError("源 ONNX 或本次确定性输入在 TOP 阶段期间发生变化",
                                           stage="TOP 参考输出归档", cause="top_stage_source_identity_changed")
            reference_output_identity = file_record(reference_output)
        except (OSError, ValueError, RuntimeError) as error:
            raise sophon_numeric_failure(
                error, stage="TOP 参考输出归档", numeric_code="SOPHON_TRANSFORM_NUMERIC_FAILED",
                numeric_message="TOP 阶段最终输出数值比较未通过",
                solution="核对源 ONNX 输出合同、本次输入摘要及完整数值比较日志",
            ) from error
        if split_simulation:
            # The observed TOP archive provides a work estimate for the TPU
            # and simulator archives. The actual compiler output can differ.
            _check_sophon_workspace(out_dir, estimated_bytes + 2 * reference_output_identity["size_bytes"])
    chip_option = environment.get("chip_option") or "--chip"
    if chip_option not in {"--chip", "--processor"}:
        raise ValueError("TPU-MLIR目标选项未经Adapter映射")
    sdk_precision = {"fp16":"F16", "fp32":"F32"}[params["precision"]]
    deploy_args = [
        "--mlir", str(mlir), "--quantize", sdk_precision, chip_option, params["chip"],
        "--num_core", "1", "--model", str(model)]
    if reference_available:
        deploy_args.extend(["--test_input", str(reference_input), "--test_reference", str(reference_output)])
        # Official output validation is the normal gate. Comparing all intermediate
        # tensors is a diagnostic opt-in, not an implicit extra publishing gate.
        if compare_all_requested:
            deploy_args.append("--compare_all")
    tpu_output = out_dir / f"{name}_{params['chip']}_{sdk_precision.lower()}_tpu_outputs.npz"
    if split_simulation:
        tpu_output.unlink(missing_ok=True)
        # The audited SDK keeps the archives with this flag; explicit input
        # suppresses input generation, and the separate simulator checks BMODEL.
        deploy_args.extend(["--skip_validation", "--gen_test_input"])
        append_log(log_file, "Sophon 官方源码已核对：使用原 test_input，仅保留本次 TPU/BMODEL 输出供独立复核。")

    inspection_args = dict(python=py, tool=tools["model_tool"], chip=params["chip"],
                           cwd=out_dir, log_file=log_file, env=sdk_env, timeout=None)
    split_evidence = None
    tpu_mapping = None
    bmodel_mapping = None
    tpu_mapping_unconfirmed = None
    tpu_reference_missing = False
    split_not_executed = []
    model_deploy_record = {}
    label_evidence_missing = [str(item) for item in (label_evidence_missing or ()) if str(item).strip()]

    def record_candidate(status, artifact, info, *, tpu_reference=None, official_deploy_status=None):
        if file_record(model) != artifact:
            raise ValueError("候选 BMODEL 在结构检查后发生变化")
        checkpoint = {}
        if status in {"SIMULATION_TIMEOUT", "PASSED_SYNTHETIC_SOURCE_COMPARISON"} and checkpoint_identity and attempt and tpu_reference:
            from platform_core.deployment.sophon_numeric import mlir_records
            checkpoint = {
                "attempt": attempt, "checkpoint_identity": checkpoint_identity,
                "mlir_weights": mlir_records(mlir)["weights"], "top_reference": file_record(reference_output),
                "official_transform_status": "FAILED" if supplemental else "PASSED",
                "tpu_ir_official_status": (
                    "PASSED" if tpu_mapping_unconfirmed is None else "NOT_EXECUTED"),
                "tpu_ir_mapping_unconfirmed": (
                    True if tpu_mapping_unconfirmed is not None else False),
            }
        record = {
            **checkpoint,
            "schema_version": 1, "status": "CANDIDATE", "compiler_numeric_status": status,
            "official_deploy_status": official_deploy_status, "hardware_verified": False,
            "chip": params["chip"], "precision": params["precision"], "sdk_version": environment.get("version"),
            "source_identity": source_identity, "artifact": artifact, "inspection": info,
            "onnx": file_record(onnx), "mlir": file_record(mlir), "tpu_reference": tpu_reference,
            "input": file_record(reference_input) if reference_input is not None else None,
            "preprocessing": params["preprocessing"], "input_shape": [1, 3, height, width],
            "supplemental": file_record(supplemental_path) if supplemental else None,
            "fp16_source_comparison": file_record(fp16_evidence_path) if fp16_evidence_path.exists() else None,
            "official_transform_status": "FAILED" if (supplemental or accepted_quality_exception) else "PASSED",
            "quality_exception": accepted_quality_exception,
            "quality_exception_accepted": file_record(accepted_exception_path) if accepted_exception_path.exists() else None,
            **({"sophon_quality_warning": quality_warning} if quality_warning else {}),
            "quality_continuation": ({key: quality_continuation.get(key) for key in (
                "decision_id", "original_job_id", "original_attempt", "failure_digest",
                "checkpoint_sha256", "checkpoint_identity_sha256")} if quality_continuation else None),
            "formal_activation_eligible": False,
            "output_mappings": {key: value for key, value in {
                "top_reference": top_mapping, "tpu_ir": tpu_mapping,
                "bmodel_comparison": bmodel_mapping,
            }.items() if value},
            **({"tpu_ir_mapping": tpu_mapping_unconfirmed}
               if tpu_mapping_unconfirmed is not None else {}),
            **({"not_executed": list(split_not_executed)}
               if tpu_mapping_unconfirmed is not None else {}),
        }
        if status == "NUMERIC_DIFFERENCES_RECORDED" and isinstance(quality_warning, dict):
            from platform_core.deployment import sophon_candidate
            from platform_core.deployment import sophon_warning
            record.update({
                "schema": sophon_candidate.CANDIDATE_RECEIPT_SCHEMA,
                "terminal_status": sophon_candidate.CANDIDATE_TERMINAL_STATUS,
                "attempt": int(attempt or 0),
                "checkpoint_identity": checkpoint_identity,
                "checkpoint_identity_sha256": (
                    sophon_warning.digest(checkpoint_identity)
                    if isinstance(checkpoint_identity, dict) and checkpoint_identity else ""
                ),
                "quality_warning": quality_warning,
                "unfinished_verifications": list(unfinished_verifications),
                **({"tpu_ir_official_status": "NOT_EXECUTED",
                    "tpu_ir_mapping_unconfirmed": True}
                   if tpu_mapping_unconfirmed is not None else {}),
            })
        write_json_atomic(candidate_evidence, record)

    try:
        deploy_stdout = stage_command(
            "model_deploy", *deploy_args,
            stage="Sophon BMODEL 编译及 TPU IR 验证" if split_simulation else "Sophon model_deploy")
        path_flags = {"--mlir", "--model", "--test_input", "--test_reference"}
        sanitized_args, skip_next = [], False
        for token in deploy_args:
            if skip_next:
                skip_next = False
                continue
            if token in path_flags:
                sanitized_args.extend([token, "<path>"])
                skip_next = True
            else:
                sanitized_args.append(str(token))
        model_deploy_record = {
            "argv": sanitized_args,
            "split_simulation": bool(split_simulation),
            "skip_validation": "--skip_validation" in deploy_args,
            "gen_test_input": "--gen_test_input" in deploy_args,
            "compare_all": bool(compare_all_requested),
            "exit_code": 0,
            "stdout_recorded": bool(deploy_stdout),
        }
        append_log(log_file, "model_deploy 实际参数与退出码：" + json.dumps(model_deploy_record, ensure_ascii=False))
    except Exception as error:
        failure = classify_sophon_deploy_failure(error, reference_available=reference_available)
        if split_simulation and failure.code == "SOPHON_OFFLINE_REFERENCE_FAILED":
            raise ConversionError("SOPHON_TPU_IR_NUMERIC_FAILED", "算能 TPU IR 官方数值对照失败",
                                  solution="请检查 model_deploy 比较日志。") from error
        if (failure.code == "SOPHON_DEPLOY_TIMEOUT" and isinstance(error, ConversionCommandTimeout)
                and error.scope_stopped and model.is_file()):
            try:
                artifact, info = inspect_sophon_model(model, **inspection_args)
                record_candidate("TIMEOUT", artifact, info)
            except Exception as inspection_error:
                append_log(log_file, f"候选 BMODEL 证据记录失败：{inspection_error}")
        raise failure from error
    if stage_update is not None:
        stage_update("Sophon BMODEL 结构验证")
    try:
        artifact, info = inspect_sophon_model(model, **inspection_args)
    except ConversionCommandTimeout as error:
        raise ConversionError("SOPHON_MODEL_INSPECTION_TIMEOUT", "BMODEL 结构检查超时",
                              solution="请确认 model_tool 可以读取本次 BMODEL。") from error
    except (ValueError, OSError, ConversionCommandFailed) as error:
        raise ConversionError("SOPHON_MODEL_INSPECTION_FAILED",
                              f"BMODEL 结构检查失败：{conversion_failure_excerpt(str(error), limit=1200)}",
                              solution="请查看 model_tool 日志与编译产物。") from error

    def _diagnostic(independent_status, *, differences_present=False):
        independent = ((split_evidence or {}).get("independent_source_comparison")
                       if isinstance(split_evidence, dict) else None)
        return {
            "schema": "sophon-failure-diagnostic-v1",
            "job_id": str((source_identity or {}).get("job_id") or ""),
            "attempt": int(attempt or 0),
            "sdk": {"version": str(environment.get("version") or ""),
                    "chip": str(params.get("chip") or ""),
                    "precision": str(params.get("precision") or "")},
            "compile": {"status": "completed", "model_deploy": model_deploy_record},
            "bmodel_structure": {"status": "passed"},
            "compiler_output_mapping": {
                "status": ("PROVIDED"
                           if (tpu_mapping_unconfirmed or {}).get("mapping_source") not in (None, "", "none")
                           else "MISSING"),
                "source": str((tpu_mapping_unconfirmed or {}).get("mapping_source") or ""),
                "evidence": str((tpu_mapping_unconfirmed or {}).get("mapping_evidence")
                                or "no_trusted_compiler_mapping_artifact"),
            },
            "tpu_ir_mapping": tpu_mapping_unconfirmed,
            "independent_source_comparison": {
                "status": independent_status,
                "evidence": (independent or {}).get("evidence"),
                "differences_recorded": bool(differences_present),
            },
            "not_executed": list(split_not_executed),
        }

    def _log_diagnostic(target_log, diagnostic):
        append_log(target_log, "算能输出归属诊断："
                   + json.dumps(diagnostic, ensure_ascii=False, separators=(",", ":")))

    if split_simulation:
        tpu_identity = None
        if tpu_output.is_symlink() or (tpu_output.exists() and not tpu_output.is_file()):
            try:
                record_candidate("TPU_REFERENCE_INVALID", artifact, info)
            except (OSError, ValueError) as evidence_error:
                append_log(log_file, f"候选 BMODEL 证据记录失败：{evidence_error}")
            raise ConversionError(
                "SOPHON_OUTPUT_STRUCTURE_FAILED",
                "BMODEL 编译及结构检查完成，但本次 TPU IR 参考输出路径异常（符号链接或非普通文件）；验证未完成，禁止发布。",
                solution="保留原 BMODEL 与日志，修复产物路径后使用已审计的 TPU-MLIR 1.30.2 重新转换；不得使用旧文件替代。",
            )
        if not tpu_output.exists():
            # A genuinely missing/cleaned TPU IR archive is distinct from a
            # corrupt archive or path anomaly.  It is recorded as not executed
            # and independent final source verification may still continue.
            tpu_reference_missing = True
        else:
            try:
                tpu_identity = file_record(tpu_output)
                if tpu_identity.get("size_bytes", 0) <= 0:
                    raise ValueError("TPU 参考输出文件为空")
            except (OSError, ValueError) as error:
                append_log(log_file, f"TPU 参考输出证据不可用：{error}")
                try:
                    record_candidate("TPU_REFERENCE_INVALID", artifact, info)
                except (OSError, ValueError) as evidence_error:
                    append_log(log_file, f"候选 BMODEL 证据记录失败：{evidence_error}")
                raise ConversionError(
                    "SOPHON_OUTPUT_STRUCTURE_FAILED",
                    "BMODEL 编译及结构检查完成，但本次 TPU IR 参考输出为空、损坏或不可读；验证未完成，禁止发布。",
                    solution="保留原 BMODEL 与日志，修复或重新生成可信 TPU 参考输出；不得用旧文件或其他任务输出替代。",
                ) from error
        # Source ONNX / frozen input / TOP reference identities are re-checked
        # before any TPU-IR mapping decision, so a mapping failure can never
        # skip the identity checks of a continued verification path.
        try:
            from platform_core.deployment.sophon_numeric import NumericEvidenceError

            if (file_record(onnx) != onnx_identity
                    or file_record(reference_input) != reference_input_identity
                    or file_record(reference_output) != reference_output_identity):
                raise NumericEvidenceError("TPU IR 编译期间的源 ONNX、输入或 TOP 参考身份发生变化",
                                           stage="TPU IR 输出归档", cause="tpu_stage_identity_changed")
        except (OSError, ValueError, RuntimeError) as error:
            raise sophon_numeric_failure(
                error, stage="TPU IR", numeric_code="SOPHON_TPU_IR_NUMERIC_FAILED",
                numeric_message="算能 TPU IR 阶段源 ONNX、输入或 TOP 参考身份校验失败",
                solution="检查 TPU IR 官方比较报告、源输出合同和本次输入身份",
            ) from error
        tpu_mapping_ready = False
        if tpu_reference_missing:
            split_not_executed = [
                {"stage": "TPU IR 输出归档", "check": "tpu_ir_reference",
                 "reason": "tpu_ir_reference_missing_or_cleaned", "executed": False},
                {"stage": "Sophon TPU IR 官方数值比较", "check": "compare_sophon_outputs",
                 "reason": "tpu_ir_reference_missing", "executed": False},
                {"stage": "Sophon BMODEL 官方数值比较",
                 "check": "compare_sophon_simulation_vs_tpu_npz",
                 "reason": "tpu_ir_reference_missing", "executed": False},
            ]
            independent_available = bool(supplemental) or (
                params["precision"] == "fp16" and bool(verified_detect_labels))
            if not independent_available:
                reasons = list(label_evidence_missing) or [
                    "本次 TPU IR 参考输出已缺失或清理，且缺少经核验的有序类别标签/检测输出合同，无法执行独立源 ONNX 最终核验"
                ]
                try:
                    record_candidate("TPU_REFERENCE_MISSING", artifact, info)
                except (OSError, ValueError) as evidence_error:
                    append_log(log_file, f"候选 BMODEL 证据记录失败：{evidence_error}")
                raise ConversionError(
                    "SOPHON_TPU_REFERENCE_MISSING",
                    "BMODEL 编译及结构检查完成，但本次 TPU IR 参考输出缺失或已被 SDK 清理，"
                    "独立源 ONNX 对照也无法建立；验证未完成，禁止发布：" + "；".join(reasons[:4]),
                    solution="保留原 BMODEL 与日志；补齐权威来源/摘要/标签顺序/输出合同证据后执行独立核验，或使用已审计且通过产物保留源码校验的 TPU-MLIR 1.30.2 重试。",
                )
            if params["precision"] == "fp16" and not supplemental:
                from platform_core.deployment import sophon_numeric as numeric_contract

                try:
                    numeric_contract.detector_contract(
                        onnx, labels=list(verified_detect_labels),
                        preprocessing=params["preprocessing"], shape=[1, 3, height, width])
                except Exception as error:  # noqa: BLE001 - unclear final contract must block
                    try:
                        record_candidate("TPU_REFERENCE_MISSING", artifact, info)
                    except (OSError, ValueError) as evidence_error:
                        append_log(log_file, f"候选 BMODEL 证据记录失败：{evidence_error}")
                    raise ConversionError(
                        "SOPHON_OUTPUT_STRUCTURE_FAILED",
                        f"BMODEL 已生成且结构检查完成，但独立源 ONNX 检测输出合同无法确认：{error}",
                        solution="核对源 ONNX 输出/标签语义与冻结预处理合同；不得按输出 shape 推断类别。",
                    ) from error
            append_log(
                log_file,
                "TPU IR 参考输出缺失或已清理：记录 TPU 依赖检查未执行，继续可执行的独立 BMODEL 模拟与源 ONNX 最终核验")
        else:
            try:
                from platform_core.deployment.sophon_numeric import (
                    FinalOutputBindingError, compare_sophon_outputs,
                    unconfirmed_output_binding, validate_final_output_archive,
                )

                try:
                    tpu_mapping = validate_final_output_archive(
                        tpu_output, source_contract, allow_additional=compare_all_requested,
                        semantic_confirmed=bool(verified_detect_labels), return_evidence=True,
                        stage="TPU IR 输出归档")
                    tpu_mapping_ready = True
                except FinalOutputBindingError as binding_error:
                    if binding_error.cause != "competing_sdk_alias_candidates":
                        raise
                    tpu_mapping_ready = False
                    split_not_executed = [
                        {"stage": "TPU IR 输出归档", "check": "final_output_mapping",
                         "reason": "competing_sdk_alias_candidates", "executed": False},
                        {"stage": "Sophon TPU IR 官方数值比较", "check": "compare_sophon_outputs",
                         "reason": "tpu_ir_output_binding_unconfirmed", "executed": False},
                        {"stage": "Sophon BMODEL 官方数值比较",
                         "check": "compare_sophon_simulation_vs_tpu_npz",
                         "reason": "depends_on_unconfirmed_tpu_ir_output_binding", "executed": False},
                    ]
                    evidence_identity = {
                        "onnx": onnx_identity, "input": reference_input_identity,
                        "top_reference": reference_output_identity, "tpu_ir_output": tpu_identity,
                        "chip": params["chip"], "precision": params["precision"],
                        "sdk_version": str(environment.get("version") or ""),
                        "model_deploy": model_deploy_record,
                    }
                    tpu_mapping_unconfirmed = unconfirmed_output_binding(
                        binding_error, stage="TPU IR 输出归档", evidence_identity=evidence_identity,
                        mapping_evidence="no_trusted_compiler_mapping_artifact",
                        not_executed=split_not_executed,
                    )
                    append_log(
                        log_file,
                        f"TPU IR 输出归属未确认：{binding_error}；禁止按形状/类型/数值接近或命名顺序选键，"
                        "记录依赖该映射的检查未执行，并继续可独立执行的 BMODEL 检查")
                if tpu_mapping_ready:
                    tpu_ir_report, tpu_compare_mapping = compare_sophon_outputs(
                        onnx, tpu_output, reference_output,
                        command=lambda *args, **kwargs: stage_command(
                            *args, **kwargs),
                        required_outputs=list(source_contract),
                        tolerance="0.99,0.90" if sdk_precision == "F16" else "0.99,0.99",
                        stage="Sophon TPU IR 官方数值比较",
                        report_path=reference_output.with_suffix(".csv"),
                        allow_additional_left=compare_all_requested,
                        allow_additional_right=True,
                        semantic_confirmed=bool(verified_detect_labels), return_mapping=True,
                        differences=post_compile_differences,
                    )
            except (OSError, ValueError, RuntimeError) as error:
                raise sophon_numeric_failure(
                    error, stage="TPU IR", numeric_code="SOPHON_TPU_IR_NUMERIC_FAILED",
                    numeric_message="算能 TPU IR 阶段最终输出数值比较未通过",
                    solution="检查 TPU IR 官方比较报告、源输出合同和本次输入身份",
                ) from error
        simulation_input = file_record(reference_input)
        model_output = out_dir / "sophon_bmodel_simulated.npz"
        model_output.unlink(missing_ok=True)
        try:
            stage_command("model_runner", "--input", str(reference_input), "--model", str(model),
                          "--output", str(model_output), stage="Sophon BMODEL 模拟推理")
        except ConversionCommandTimeout as error:
            if error.scope_stopped:
                try:
                    if ((tpu_identity is not None and file_record(tpu_output) != tpu_identity)
                            or file_record(reference_input) != simulation_input):
                        raise ValueError("模拟超时后输入或 TPU IR 参考摘要发生变化")
                    record_candidate("SIMULATION_TIMEOUT", artifact, info, tpu_reference=tpu_identity)
                except (ValueError, OSError) as evidence_error:
                    append_log(log_file, f"候选 BMODEL 证据记录失败：{evidence_error}")
            raise ConversionError("SOPHON_BMODEL_SIMULATION_TIMEOUT", "BMODEL 模拟推理超时",
                                  solution="核对模拟器日志；已冻结的候选证据可用于后续隔离验证。") from error
        except (RuntimeError, OSError) as error:
            raise ConversionError("SOPHON_BMODEL_SIMULATION_FAILED", "BMODEL 模拟推理阶段失败",
                                  solution="请检查 SDK 模拟器日志。") from error
        try:
            from platform_core.deployment.sophon_numeric import NumericEvidenceError

            if (file_record(model) != artifact
                    or (tpu_identity is not None and file_record(tpu_output) != tpu_identity)
                    or (tpu_reference_missing and (tpu_output.exists() or tpu_output.is_symlink()))
                    or file_record(reference_input) != simulation_input
                    or file_record(reference_output) != reference_output_identity
                    or file_record(onnx) != onnx_identity):
                raise NumericEvidenceError("模拟期间 BMODEL、输入、源 ONNX 或 TPU IR 参考发生变化",
                                           stage="BMODEL 模拟输出", cause="bmodel_stage_identity_changed")
            model_output_record = file_record(model_output)
        except (RuntimeError, ValueError, OSError) as error:
            raise sophon_numeric_failure(
                error, stage="BMODEL 模拟输出", numeric_code="SOPHON_BMODEL_NUMERIC_FAILED",
                numeric_message="BMODEL 模拟输出身份校验未通过",
                solution="检查独立 BMODEL 模拟结果及官方比较日志",
            ) from error
        if tpu_mapping_ready:
            try:
                import onnx as onnx_model
                from platform_core.deployment.sophon_numeric import NumericEvidenceError
                graph = onnx_model.load(str(onnx), load_external_data=False).graph
                report, bmodel_mapping = compare_sophon_simulation(
                    model_output, tpu_output, required_outputs=[output.name for output in graph.output],
                    onnx=onnx,
                    command=lambda *args, **kwargs: stage_command(
                        *args, **kwargs),
                    allow_additional_outputs=compare_all_requested,
                    semantic_confirmed=bool(verified_detect_labels), return_mapping=True,
                    differences=post_compile_differences,
                )
                if (file_record(model) != artifact or file_record(tpu_output) != tpu_identity
                        or file_record(reference_input) != simulation_input
                        or file_record(reference_output) != reference_output_identity
                        or file_record(onnx) != onnx_identity):
                    raise NumericEvidenceError("模拟期间 BMODEL、输入、源 ONNX 或 TPU IR 参考发生变化",
                                               stage="BMODEL 模拟输出", cause="bmodel_stage_identity_changed")
            except (RuntimeError, ValueError, OSError) as error:
                raise sophon_numeric_failure(
                    error, stage="BMODEL 模拟输出", numeric_code="SOPHON_BMODEL_NUMERIC_FAILED",
                    numeric_message="BMODEL 模拟输出数值比较未通过",
                    solution="检查独立 BMODEL 模拟结果及官方比较日志",
                ) from error
            split_evidence = {
                "tpu_reference": tpu_identity, "simulation_output": model_output_record,
                "comparison_report": report, "tpu_ir_comparison_report": tpu_ir_report,
                "tpu_mapping_status": {"status": "CONFIRMED", "mapping_source": "platform_contract"},
                "model_deploy": model_deploy_record,
                "output_mappings": {"top_reference": top_mapping, "tpu_ir": tpu_mapping,
                                    "tpu_comparison": tpu_compare_mapping,
                                    "bmodel_comparison": bmodel_mapping},
                "identity_checks": {
                    "model_deploy_exit_code": model_deploy_record.get("exit_code"),
                    "structure": "passed", "source_onnx": onnx_identity,
                    "input": simulation_input, "top_reference": reference_output_identity,
                    "tpu_reference": tpu_identity, "bmodel": artifact,
                },
            }
        elif tpu_reference_missing:
            split_evidence = {
                "tpu_reference": None, "simulation_output": model_output_record,
                "comparison_report": None, "tpu_ir_comparison_report": None,
                "bmodel_comparison": None,
                "tpu_mapping_status": {"status": "NOT_EXECUTED",
                                       "cause": "tpu_ir_reference_missing"},
                "not_executed": list(split_not_executed), "model_deploy": model_deploy_record,
                "output_mappings": {"top_reference": top_mapping, "tpu_ir": None,
                                    "tpu_comparison": None, "bmodel_comparison": None},
                "identity_checks": {
                    "model_deploy_exit_code": model_deploy_record.get("exit_code"),
                    "structure": "passed", "source_onnx": onnx_identity,
                    "input": simulation_input, "top_reference": reference_output_identity,
                    "tpu_reference": None, "bmodel": artifact,
                },
            }
        else:
            # TPU NPZ ownership is unconfirmed; only the simulation itself is
            # recorded.  Comparisons that need the ambiguous TPU archive stay
            # explicitly not executed.
            split_evidence = {
                "tpu_reference": tpu_identity, "simulation_output": model_output_record,
                "comparison_report": None, "tpu_ir_comparison_report": None,
                "bmodel_comparison": None,
                "tpu_ir_mapping": tpu_mapping_unconfirmed,
                "tpu_mapping_status": {"status": "UNCONFIRMED",
                                       "cause": "competing_sdk_alias_candidates"},
                "not_executed": list(split_not_executed), "model_deploy": model_deploy_record,
                "output_mappings": {"top_reference": top_mapping, "tpu_ir": None,
                                    "tpu_comparison": None, "bmodel_comparison": None},
                "identity_checks": {
                    "model_deploy_exit_code": model_deploy_record.get("exit_code"),
                    "structure": "passed", "source_onnx": onnx_identity,
                    "input": simulation_input, "top_reference": reference_output_identity,
                    "tpu_reference": tpu_identity, "bmodel": artifact,
                },
            }
    if (split_evidence and params["precision"] == "fp16"
            and (supplemental or tpu_mapping_unconfirmed is not None or tpu_reference_missing)):
        split_simulation_output = split_evidence.get("simulation_output")
        frozen_input_record = simulation_input
        artifact_record = artifact

        def run_fp16_sample(sample_id, input_file):
            input_path = Path(input_file)
            input_before = file_record(input_path)
            if file_record(model) != artifact_record:
                raise ValueError("FP16 独立源对照期间 BMODEL 身份发生变化")
            if sample_id == "rgb-gradient":
                if input_before != frozen_input_record:
                    raise ValueError("FP16 独立源对照 rgb-gradient 样本输入与本次冻结输入不一致")
                simulation_identity = split_evidence.get("identity_checks") or {}
                reuse_ok = False
                output_identity = None
                if model_output is not None and not model_output.is_symlink() and model_output.is_file():
                    try:
                        output_identity = file_record(model_output)
                    except (OSError, ValueError):
                        output_identity = None
                if (output_identity is not None
                        and output_identity == split_simulation_output
                        and simulation_identity.get("input") == frozen_input_record
                        and simulation_identity.get("bmodel") == artifact_record
                        and simulation_input == frozen_input_record):
                    reuse_ok = True
                if reuse_ok:
                    return model_output
                # A mismatched simulation output must never be reused.  Only the
                # conversion verification stage may re-simulate the legal input;
                # risk confirmation never replays this path.
                output_file = out_dir / "sophon_fp16_rgb-gradient.npz"
            else:
                output_file = out_dir / f"sophon_fp16_{sample_id}.npz"
            output_file.unlink(missing_ok=True)
            stage_command("model_runner", "--input", str(input_path), "--model", str(model),
                          "--output", str(output_file),
                          stage=f"Sophon FP16 源 ONNX 对照 {sample_id}")
            if (file_record(model) != artifact_record
                    or file_record(input_path) != input_before):
                raise ValueError("FP16 独立源对照执行期间输入或 BMODEL 发生变化")
            return output_file

        verifier = None
        check_name = ""
        if supplemental:
            check_name = "verify_sophon_fp16_candidate"
            verifier = lambda: verify_sophon_fp16_candidate(
                onnx, model, supplemental, run_sample=run_fp16_sample)
        elif verified_detect_labels:
            check_name = "verify_sophon_fp16_source"
            verifier = lambda: verify_sophon_fp16_source(
                onnx, model, labels=list(verified_detect_labels),
                preprocessing=params["preprocessing"], shape=[1, 3, height, width],
                frozen_input=reference_input, frozen_input_record=frozen_input_record,
                run_sample=run_fp16_sample)
        if verifier is None:
            if label_evidence_missing:
                split_not_executed.append({
                    "stage": "独立源 ONNX 对照准备",
                    "check": "source_label_and_contract_evidence",
                    "reason": "；".join(label_evidence_missing)[:380],
                    "executed": False,
                })
                split_evidence["not_executed"] = list(split_not_executed)
            if tpu_reference_missing:
                try:
                    record_candidate("TPU_REFERENCE_MISSING", artifact, info)
                except (OSError, ValueError) as evidence_error:
                    append_log(log_file, f"候选 BMODEL 证据记录失败：{evidence_error}")
                details = "；".join(label_evidence_missing[:4]) or "缺少经核验的有序类别标签与检测输出合同"
                raise ConversionError(
                    "SOPHON_TPU_REFERENCE_MISSING",
                    "BMODEL 已生成且结构检查完成，但本次 TPU IR 参考输出缺失或已清理，"
                    f"且独立源 ONNX 对照无法建立：{details}",
                    solution="保留原 BMODEL 与日志；补齐权威来源/摘要/标签顺序/输出合同证据后执行独立核验。",
                )
            split_evidence["independent_source_comparison"] = {
                "status": "NOT_EXECUTED", "evidence": None,
            }
        else:
            try:
                evidence = verifier()
                write_json_atomic(fp16_evidence_path, evidence)
                for row in evidence.get("samples") or []:
                    metrics = row.get("metrics") if isinstance(row, dict) else None
                    for difference in (metrics or {}).get("differences") or []:
                        if isinstance(difference, dict):
                            item = dict(difference)
                            item.setdefault("verification", "fp16_source_comparison")
                            post_compile_differences.append(item)
                split_evidence["independent_source_comparison"] = {
                    "status": "EXECUTED", "evidence": file_record(fp16_evidence_path),
                    "check": check_name,
                }
            except Exception as error:
                append_log(log_file, f"FP16 源 ONNX 独立数值对照未通过：{error}")
                if isinstance(error, ConversionCommandTimeout) and error.scope_stopped:
                    record_candidate("SIMULATION_TIMEOUT", artifact, info,
                                     tpu_reference=split_evidence["tpu_reference"], official_deploy_status="PASSED")
                evidence = None
                if tpu_mapping_unconfirmed is not None:
                    diagnostic = _diagnostic("FAILED")
                    _log_diagnostic(log_file, diagnostic)
                    evidence = {"sophon_failure_diagnostic": diagnostic}
                raise ConversionError("SOPHON_FP16_SOURCE_COMPARISON_FAILED", "FP16 BMODEL 与源 ONNX 独立对照未通过",
                                      solution="检查合成输入对照日志和正式输出合同。",
                                      evidence=evidence) from error
    if tpu_mapping_unconfirmed is not None:
        independent = (split_evidence or {}).get("independent_source_comparison") or {}
        if independent.get("status") != "EXECUTED" or not fp16_evidence_path.is_file():
            # The BMODEL exists but neither the TPU-dependent comparison nor
            # the existing independent source comparison could be executed.
            # Preserve the diagnostic candidate fact and fail with the original
            # hard output-binding semantics; never widen candidate eligibility.
            try:
                record_candidate("NOT_VERIFIED_AGAINST_SOURCE_ONNX", artifact, info,
                                 tpu_reference=(split_evidence or {}).get("tpu_reference"))
            except (OSError, ValueError) as evidence_error:
                append_log(log_file, f"候选 BMODEL 诊断证据记录失败：{evidence_error}")
            append_log(
                log_file,
                "TPU IR 输出归属未确认，且满足既有条件的 FP16 源 ONNX 独立对照未执行；"
                "不进入数值告警候选或正式登记路径")
            diagnostic = _diagnostic("NOT_EXECUTED")
            _log_diagnostic(log_file, diagnostic)
            missing_detail = ("；独立源对照缺项：" + "；".join(label_evidence_missing[:4])
                              if label_evidence_missing else "")
            raise ConversionError(
                "SOPHON_OUTPUT_BINDING_FAILED",
                f"TPU IR 输出归属失败：SDK 别名候选竞争且缺少可信编译器映射证据；"
                f"候选={', '.join(tpu_mapping_unconfirmed.get('candidate_names') or []) or '未记录'}；"
                "依赖该映射的数值对照与既有条件不满足的独立源对照均未执行，BMODEL 不具备下载、候选或正式登记资格。"
                + missing_detail,
                solution="保留本次 BMODEL 与日志；补齐权威来源/摘要/标签顺序/输出合同证据后执行独立源 ONNX 最终核验，"
                         "或如具备真实 SDK 编译器输出映射证据或匹配的 TOP 合成补充证据，按既有入口复核后再决定后续；"
                         "不得按形状、类型、数值接近或命名顺序选键。",
                evidence={"sophon_failure_diagnostic": diagnostic},
            )
    top_differences = (supplemental.get("numeric_differences")
                       if isinstance(supplemental, dict) else [])
    all_differences = [item for item in (top_differences or []) if isinstance(item, dict)]
    all_differences.extend(item for item in post_compile_differences if isinstance(item, dict))
    if all_differences:
        from platform_core.deployment import sophon_warning
        unfinished_verifications = []
        if not split_evidence:
            unfinished_verifications.append("独立 TPU IR/BMODEL 模拟对照未执行")
        elif tpu_mapping_unconfirmed is not None or tpu_reference_missing:
            for item in split_not_executed:
                unfinished_verifications.append(
                    f"{item['stage']}：{item['check']} 未执行（{item['reason']}）")
            if ((split_evidence or {}).get("independent_source_comparison") or {}).get("status") != "EXECUTED":
                unfinished_verifications.append("FP16 源 ONNX 独立对照未执行")
        if not fp16_evidence_path.is_file() and (
                not unfinished_verifications or unfinished_verifications[-1] != "FP16 源 ONNX 独立对照未执行"):
            unfinished_verifications.append("FP16 源 ONNX 独立对照未执行")
        unfinished_verifications.append("真实图片诊断与目标板端推理未验证")
        official_source = supplemental if isinstance(supplemental, dict) else {}
        quality_warning = sophon_warning.build_numeric_warning(
            differences=all_differences,
            samples=(official_source.get("samples") or []),
            official={
                "transform_status": official_source.get("official_transform_status") or "PASSED",
                "exit_code": official_source.get("official_exit_code"),
                "tolerance": official_source.get("official_tolerance") or (
                    "0.99,0.90" if (split_evidence or {}).get("comparison_report") else "0.99,0.99"
                ),
                "failed_tensors": official_source.get("failed_tensors") or [],
                "original_compared": official_source.get("original_compared"),
                "sdk_version": official_source.get("sdk_version") or environment.get("version") or "",
            },
            contract=official_source.get("contract") if official_source else source_contract,
            source_identity=source_identity,
            attempt=int(attempt or 0),
            checkpoint_identity_sha256=(
                sophon_warning.digest(checkpoint_identity)
                if isinstance(checkpoint_identity, dict) and checkpoint_identity else ""
            ),
            unfinished_verifications=unfinished_verifications,
        )
        if isinstance(supplemental, dict):
            supplemental["quality_warning"] = quality_warning
            write_json_atomic(supplemental_path, supplemental)
        write_json_atomic(quality_warning_path, quality_warning)
        append_log(log_file, "数值对照有差异，转换继续：" + "; ".join(
            f"{item.get('stage')}/{item.get('sample_id') or '-'} {item.get('metric')}="
            f"{item.get('actual')} > {item.get('reference_threshold')}"
            for item in quality_warning.get("differences", [])[:4]))
    if quality_warning and tpu_mapping_unconfirmed is not None:
        # Independent source differences are real diagnostic evidence, but
        # without confirmed TPU IR output ownership the project owner has not
        # approved expanding candidate download eligibility.  Keep the
        # evidence and fail; never enter candidate_ready or candidate download.
        record_candidate("DIAGNOSTIC_NUMERIC_DIFFERENCES_UNCONFIRMED", artifact, info,
                         tpu_reference=(split_evidence or {}).get("tpu_reference"),
                         official_deploy_status="UNCONFIRMED_TPU_IR_MAPPING")
        append_log(
            log_file,
            "TPU IR 输出归属未确认：独立源对照数值差异仅保留为诊断证据；"
            "在项目负责人明确同意扩大候选下载资格前，禁止进入 candidate_ready 与候选下载")
        diagnostic = _diagnostic("EXECUTED", differences_present=True)
        _log_diagnostic(log_file, diagnostic)
        raise ConversionError(
            "SOPHON_OUTPUT_BINDING_FAILED",
            "TPU IR 输出归属未确认；独立源 ONNX 对照已执行并记录数值差异，"
            "但缺少同 attempt 可信编译器输出映射，产物仅保留诊断证据，禁止进入 candidate_ready 与候选下载。",
            solution="保留本次 BMODEL、质量告警与未执行检查报告；如需交付，请项目负责人基于现场同 job/attempt 的脱敏日志、"
                     "MLIR 返回关系与实际归档键明确决定是否接入真实映射证据或批准扩大候选资格；不得自行合成映射。",
            evidence={"sophon_quality_warning": quality_warning,
                      "sophon_failure_diagnostic": diagnostic},
        )
    if tpu_mapping_unconfirmed is not None and not supplemental and not quality_warning:
        record_candidate("DIAGNOSTIC_OUTPUT_BINDING_UNCONFIRMED", artifact, info,
                         tpu_reference=(split_evidence or {}).get("tpu_reference"),
                         official_deploy_status="UNCONFIRMED_TPU_IR_MAPPING")
        append_log(
            log_file,
            "TPU IR 输出归属未确认；独立源 ONNX 对照已执行但未记录数值差异，"
            "仍缺少同 attempt 可信编译器输出映射，禁止进入 candidate_ready 与正式登记")
        diagnostic = _diagnostic("EXECUTED", differences_present=False)
        _log_diagnostic(log_file, diagnostic)
        raise ConversionError(
            "SOPHON_OUTPUT_BINDING_FAILED",
            "TPU IR 输出归属未确认；独立源 ONNX 对照已执行但未记录数值差异，"
            "仍缺少同 attempt 可信编译器输出映射，BMODEL 不具备下载、候选或正式登记资格。",
            solution="保留本次 BMODEL、独立对照证据与未执行检查报告；不得按形状/类型/数值接近或命名顺序选键；"
                     "如需交付，请项目负责人明确决定是否接入真实编译器输出映射证据。",
            evidence={"sophon_failure_diagnostic": diagnostic},
        )
    if accepted_quality_exception is not None:
        from platform_core.deployment import sophon_numeric as numeric
        expected = accepted_quality_exception.get("identity") or {}
        try:
            current_mlir = numeric.mlir_records(mlir)
            for key, path in (("onnx", onnx), ("original_input", reference_input),
                              ("top_output", reference_output),
                              ("sdk_input", out_dir / f"{name}_in_f32.npz"),
                              ("sdk_onnx_reference", out_dir / f"{name}_ref_outputs.npz"),
                              ("report", out_dir / "sophon_top_official_replay.csv")):
                if path is None:
                    continue
                if not path.is_file() or path.is_symlink() or file_record(path) != expected.get(key):
                    raise ValueError(f"人工确认续转的必需文件缺失或身份变化：{key}")
            if accepted_quality_exception.get("input"):
                input_path = out_dir / accepted_quality_exception["input"]["name"]
                if not input_path.is_file() or input_path.is_symlink() or file_record(input_path) != accepted_quality_exception["input"]:
                    raise ValueError("人工确认续转的样本输入文件身份发生变化")
            if accepted_quality_exception.get("output"):
                output_path = out_dir / accepted_quality_exception["output"]["name"]
                if not output_path.is_file() or output_path.is_symlink() or file_record(output_path) != accepted_quality_exception["output"]:
                    raise ValueError("人工确认续转的样本输出文件身份发生变化")
            for role, path in tools.items():
                if role in expected:
                    tool_path = Path(str(path))
                    if not tool_path.is_file() or tool_path.is_symlink() or file_record(tool_path) != expected[role]:
                        raise ValueError(f"人工确认续转期间 SDK 工具身份发生变化：{role}")
            if current_mlir["mlir"] != expected.get("mlir") or current_mlir["weights"] != expected.get("weights"):
                raise ValueError("人工确认续转期间 MLIR 或权重身份发生变化")
        except (OSError, ValueError, TypeError) as evidence_error:
            raise ConversionError(
                "SOPHON_NUMERIC_EVIDENCE_FAILED",
                f"人工确认续转的必需文件或运行身份校验失败：{evidence_error}",
                solution="停止续转并核对原失败 attempt 的 MLIR、权重、参考输出与 SDK 文件身份；不得复用缺失或变化的文件。",
                evidence={"quality_exception": accepted_quality_exception},
            ) from evidence_error
        accepted_record = {
            **accepted_quality_exception,
            "continued_from_job_id": quality_continuation["original_job_id"],
            "continued_from_attempt": quality_continuation["original_attempt"],
            "decision_id": quality_continuation["decision_id"],
            "resume_onnx_checkpoint_identity_sha256": quality_continuation["checkpoint_identity_sha256"],
            "subsequent_validation": {
                "model_deploy": "PASSED",
                "inspection": "PASSED",
                "split_simulation": bool(split_evidence),
                "tpu_ir_comparison": (split_evidence or {}).get("tpu_ir_comparison_report"),
                "bmodel_simulation_comparison": (split_evidence or {}).get("comparison_report"),
            },
            "candidate_only": True,
            "validation_passed": False,
            "formal_activation_eligible": False,
            "hardware_verified": False,
            "artifact": artifact,
        }
        write_json_atomic(accepted_exception_path, accepted_record)
        record_candidate("QUALITY_EXCEPTION_CONFIRMED_CONTINUE", artifact, info,
                         tpu_reference=(split_evidence or {}).get("tpu_reference"),
                         official_deploy_status="PASSED")
        append_log(log_file, "已按人工确认继续编译候选；原失败证据保留，未标记验证通过")
        raise ConversionError(quality.CONTINUATION_ERROR_CODE, quality.CONTINUATION_ERROR_MESSAGE,
                              solution=quality.CONTINUATION_SOLUTION,
                              evidence={"quality_exception": accepted_quality_exception,
                                        "quality_exception_accepted": accepted_record})
    if quality_warning and tpu_reference_missing:
        # Independent source differences are preserved, but a missing TPU
        # reference has no approved candidate/risk/download authority.
        record_candidate("TPU_REFERENCE_MISSING", artifact, info,
                         tpu_reference=None, official_deploy_status="PASSED")
        append_log(
            log_file,
            "TPU IR 参考输出缺失：独立源 ONNX 对照记录了纯数值差异，但官方对照未执行；"
            "仅保留诊断与未执行证据，禁止进入 candidate_ready、风险确认、正式登记或外发")
    elif quality_warning:
        record_candidate("NUMERIC_DIFFERENCES_RECORDED", artifact, info,
                         tpu_reference=(split_evidence or {}).get("tpu_reference"),
                         official_deploy_status="PASSED")
        append_log(log_file, "候选已生成 · 数值对照有差异；数值仍为未通过，等待正式验证与登记")
        return model
    if supplemental:
        record_candidate("PASSED_SYNTHETIC_SOURCE_COMPARISON" if fp16_evidence_path.is_file()
                         else "NOT_VERIFIED_AGAINST_SOURCE_ONNX", artifact, info,
                         official_deploy_status="PASSED",
                         tpu_reference=split_evidence["tpu_reference"] if split_evidence else None)
        evidence = None
        if tpu_mapping_unconfirmed is not None:
            diagnostic = _diagnostic(
                "EXECUTED" if fp16_evidence_path.is_file() else "NOT_EXECUTED",
                differences_present=False)
            _log_diagnostic(log_file, diagnostic)
            evidence = {"sophon_failure_diagnostic": diagnostic}
        if fp16_evidence_path.is_file():
            raise ConversionError("SOPHON_SUPPLEMENTAL_CANDIDATE", "BMODEL 候选已通过源 ONNX 合成输入对照，尚未正式登记",
                                  solution="保留原始官方失败和合成输入对照证据，候选仍需经正式验证和登记入口。",
                                  evidence=evidence)
        raise ConversionError("SOPHON_SUPPLEMENTAL_CANDIDATE", "TOP MLIR 补充验证通过，BMODEL 候选仍需独立数值验证",
                              solution="保留候选证据，完成绑定源 ONNX 的独立 BMODEL 数值验证后方可登记。",
                              evidence=evidence)
    if tpu_reference_missing and not quality_warning:
        record_candidate("TPU_REFERENCE_MISSING", artifact, info,
                         tpu_reference=None, official_deploy_status="PASSED")
    independent_evidence_record = file_record(fp16_evidence_path) if fp16_evidence_path.is_file() else None
    fp16_differences = [
        item for item in post_compile_differences
        if isinstance(item, dict) and str(item.get("stage") or "") == "FP16_SOURCE_ONNX_COMPARISON"
    ]
    if independent_evidence_record is not None:
        independent_status = "DIFFERENCES_RECORDED" if fp16_differences else "PASSED"
        independent_executed = True
    else:
        independent_status = "NOT_EXECUTED"
        independent_executed = False
    if tpu_reference_missing:
        official_tpu = {"status": "NOT_EXECUTED", "reason": "tpu_ir_reference_missing"}
        official_bmodel = {"status": "NOT_EXECUTED", "reason": "tpu_ir_reference_missing"}
        resource_sdk_probe = {
            "reference_supported": reference_supported,
            "offline_reference_available": reference_available,
            "numeric_compare_verified": environment.get("numeric_compare_verified") is True,
            "numeric_compare_status": environment.get("numeric_compare_status") or (
                "VERIFIED" if reference_available else "UNSUPPORTED"),
            "separate_bmodel_simulation": environment.get("separate_bmodel_simulation") is True,
        }
        mapping_status = (split_evidence or {}).get("tpu_mapping_status") or {}
        validation_execution = {
            "schema": SOPHON_VALIDATION_EXECUTION_SCHEMA,
            "top_reference": {
                "status": "PASSED" if reference_available else "NOT_EXECUTED",
                "reason": "" if reference_available else "reference_unsupported",
                "mapping_confirmed": bool(top_mapping),
                "input": reference_input_identity, "reference": reference_output_identity,
            },
            "official": {
                "tpu_ir_comparison": official_tpu,
                "bmodel_vs_tpu_reference": official_bmodel,
            },
            "independent_source_comparison": {
                "status": independent_status, "executed": independent_executed,
                "differences_recorded": bool(fp16_differences),
                "evidence": independent_evidence_record,
                "protocol": "sophon-fp16-source-frozen-input-v1",
                "scope": "SYNTHETIC_ONLY",
            },
            "resource_sdk_probe": resource_sdk_probe,
            "tpu_mapping_status": dict(mapping_status) if isinstance(mapping_status, Mapping) else {},
        }
        numeric_status = "official_comparison_not_executed"
        numeric_compare_verified = False
        numeric_compare_status = "NOT_EXECUTED"
        numeric_compare_reason = "tpu_ir_reference_missing"
        model_validation_reason = (
            "TPU IR 参考输出缺失或已清理，TPU IR 官方对照与 BMODEL 对 TPU 参考对照均未执行；"
            "仅保留独立源 ONNX 对照取证结果，真实图片和中台部署前后处理仍须另验")
    else:
        if split_simulation and split_evidence and \
                ((split_evidence.get("tpu_mapping_status") or {}).get("status") == "CONFIRMED"):
            official_tpu = {"status": "PASSED", "report": split_evidence.get("tpu_ir_comparison_report")}
            official_bmodel = {"status": "PASSED", "report": split_evidence.get("comparison_report")}
        elif reference_available:
            official_tpu = {"status": "PASSED", "reason": "official_model_transform_deploy_comparison_passed"}
            official_bmodel = {"status": "PASSED", "reason": "official_model_transform_deploy_comparison_passed"}
        else:
            official_tpu = {"status": "NOT_EXECUTED", "reason": "reference_unsupported"}
            official_bmodel = {"status": "NOT_EXECUTED", "reason": "reference_unsupported"}
        resource_sdk_probe = {
            "reference_supported": reference_supported,
            "offline_reference_available": reference_available,
            "numeric_compare_verified": environment.get("numeric_compare_verified") is True,
            "numeric_compare_status": environment.get("numeric_compare_status") or (
                "VERIFIED" if reference_available else "UNSUPPORTED"),
            "separate_bmodel_simulation": environment.get("separate_bmodel_simulation") is True,
        }
        validation_execution = {
            "schema": SOPHON_VALIDATION_EXECUTION_SCHEMA,
            "top_reference": {
                "status": "PASSED" if reference_available else "NOT_EXECUTED",
                "reason": "" if reference_available else "reference_unsupported",
                "mapping_confirmed": bool(top_mapping),
                "input": reference_input_identity, "reference": reference_output_identity,
            },
            "official": {
                "tpu_ir_comparison": official_tpu,
                "bmodel_vs_tpu_reference": official_bmodel,
            },
            "independent_source_comparison": {
                "status": independent_status, "executed": independent_executed,
                "differences_recorded": bool(fp16_differences),
                "evidence": independent_evidence_record,
                "protocol": "sophon-fp16-source-frozen-input-v1" if independent_evidence_record else "",
                "scope": "SYNTHETIC_ONLY" if independent_evidence_record else "",
            },
            "resource_sdk_probe": resource_sdk_probe,
        }
        numeric_status = "passed_synthetic_reference" if reference_available else "unavailable"
        numeric_compare_verified = reference_available
        numeric_compare_status = environment.get("numeric_compare_status") or (
            "VERIFIED" if reference_available else "UNSUPPORTED"
        )
        numeric_compare_reason = ""
        model_validation_reason = (
            "官方 TPU-MLIR 用确定性合成张量完成编译数值对照；真实图片和中台部署前后处理仍须另验"
            if reference_available else
            "该 SDK 未同时提供 model_transform 和 model_deploy 参考数值对照参数；未执行官方数值比较")
    write_json(out_dir / "sophon_validation.json", {
        "structure": "passed", "chip": params["chip"], "hardware_verified": False,
        "toolchain": environment, "inspection": info, "artifact": artifact,
        "preprocessing": params["preprocessing"],
        "precision": params["precision"], "input_shape": [1,3,height,width],
        "attempt": attempt, "source_identity": source_identity,
        "split_simulation": split_evidence,
        "output_mappings": {"top_reference": top_mapping},
        # Preserve the historical structural/hardware status contract. Compiler
        # numerical verification is independent and must never be inferred from
        # model_tool --info or ordinary successful compilation.
        "model_validation_status": "incomplete",
        "compiler_numeric_status": numeric_status,
        "reference_supported": reference_supported,
        "tpu_reference_missing": tpu_reference_missing,
        "numeric_compare_verified": numeric_compare_verified,
        "numeric_compare_status": numeric_compare_status,
        "numeric_compare_reason": numeric_compare_reason,
        "validation_execution": validation_execution,
        "independent_source_comparison": validation_execution["independent_source_comparison"],
        "official_comparison": validation_execution["official"],
        "model_validation_reason": model_validation_reason,
        "offline_reference": {"protocol": "sophon_compiler_synthetic_v1", "input": file_record(reference_input),
                              "reference": file_record(reference_output), "compare_all": compare_all_requested,
                              "source_onnx": onnx_identity, "contract": source_contract,
                              "official_comparison_executed": not tpu_reference_missing,
                              "comparison_scope": "all_intermediate" if compare_all_requested else "outputs_only"}
            if reference_available else None,
    })
    return model


def build_ascend(onnx: Path, out_dir: Path, resource: Dict[str, Any], params: Dict[str, Any], log_file: Path) -> Path:
    root_raw = str(resource.get('tool_root') or '').strip()
    atc = which([str(resource.get('atc_path') or ''), str(Path(root_raw)/'bin'/'atc') if root_raw else '', 'atc'])
    if not atc:
        raise ConversionError(
            'ATC_NOT_FOUND',
            '未检测到 CANN ATC，无法生成 Ascend OM。',
            solution='请在 Linux 转换服务器安装华为 CANN Toolkit，并配置 ATC 路径和环境脚本。',
        )
    soc = str(params.get('soc_version') or params.get('chip') or '').strip()
    atlas_product = str(params.get('atlas_product') or '').strip()
    if not soc:
        raise RuntimeError('华为 Atlas 转换必须指定 soc_version，例如 Ascend310P3。')
    h = int(params.get('input_height') or params.get('input_size') or 640)
    w = int(params.get('input_width') or params.get('input_size') or 640)
    batch = int(params.get('batch') or 1)
    input_name = str(params.get('input_name') or 'images').strip()
    prefix = out_dir / f'{safe_name(onnx.stem)}_{safe_name(soc)}'
    cmd = [atc, f'--model={onnx}', '--framework=5', f'--output={prefix}', f'--soc_version={soc}', f'--input_shape={input_name}:{batch},3,{h},{w}']
    # Use the same validated contract as API admission and the persisted manifest.
    precision_mode = validate_target('ascend', params)['precision_mode']
    cmd.append(f'--precision_mode={precision_mode}')
    if bool(params.get('aipp_enabled', False)):
        content = str(params.get('aipp_config') or '').strip()
        if not content:
            content = f'''aipp_op {{\n  aipp_mode: static\n  input_format: RGB888_U8\n  src_image_size_w: {w}\n  src_image_size_h: {h}\n  csc_switch: false\n  min_chn_0: 0\n  min_chn_1: 0\n  min_chn_2: 0\n  var_reci_chn_0: 0.003921568627451\n  var_reci_chn_1: 0.003921568627451\n  var_reci_chn_2: 0.003921568627451\n}}'''
        aipp = out_dir / 'aipp.cfg'
        aipp.write_text(content, encoding='utf-8')
        cmd.append(f'--insert_op_conf={aipp}')
    env = os.environ.copy()
    env_script = str(resource.get('env_script') or '').strip()
    # If the resource uses a shell environment script, execute through bash so source takes effect.
    if env_script and os.name != 'nt':
        shell_cmd = 'source ' + shlex_quote(env_script) + ' && ' + ' '.join(shlex_quote(str(x)) for x in cmd)
        run_cmd(['bash', '-lc', shell_cmd], out_dir, log_file, env=env)
    else:
        run_cmd(cmd, out_dir, log_file, env=env)
    om = Path(str(prefix) + '.om')
    if not om.exists(): raise RuntimeError('ATC 执行结束，但没有生成 .om 文件。')
    return om



def build_rockchip(onnx: Path, out_dir: Path, resource: Dict[str, Any], params: Dict[str, Any], calibration_dir: Optional[Path], log_file: Path, *, verified_toolchain: Dict[str, Any] | None = None) -> Path:
    params = validate_target("rockchip", params)
    py = str(resource.get('python_path') or params.get('rknn_python') or sys.executable)
    # Direct callers need the same environment gate as the task-level preflight.
    if verified_toolchain is None:
        preflight_vendor_tool('rockchip', resource, params)
    chip = str(params.get('chip') or '').strip().lower()
    precision = str(params.get('precision') or 'fp16').lower()
    quant = precision in {'int8','i8','u8'}
    dataset_txt = None
    if quant:
        if not calibration_dir or not calibration_dir.exists():
            raise RuntimeError('RKNN INT8 转换需要真实校准图片。请在转换任务选择校准数据集。')
        imgs=[]
        for ext in ['*.jpg','*.jpeg','*.png','*.bmp','*.webp']:
            imgs.extend(calibration_dir.rglob(ext))
        imgs=sorted(set(imgs))
        if not imgs:
            raise RuntimeError('校准目录中没有可用图片。')
        dataset_txt=out_dir/'rknn_dataset.txt'
        dataset_txt.write_text('\n'.join(str(x.resolve()) for x in imgs), encoding='utf-8')
        append_log(log_file, f'RKNN INT8 校准图片：{len(imgs)} 张')
    out=out_dir/f'{safe_name(onnx.stem)}_{chip}_{"int8" if quant else "fp"}.rknn'
    # Never accept a stale RKNN from a previous failed attempt.
    out.unlink(missing_ok=True)
    mean=str(params.get('mean') or '0,0,0')
    std=str(params.get('rknn_std') or '255,255,255')
    runner=Path(__file__).resolve().parent/'rknn_convert_runner.py'
    if not runner.exists(): raise RuntimeError('缺少平台 RKNN 转换执行器 rknn_convert_runner.py')
    cmd=[py,str(runner),'--onnx',str(onnx),'--output',str(out),'--chip',chip,'--precision',precision,'--mean',mean,'--std',std]
    if dataset_txt: cmd += ['--dataset',str(dataset_txt)]
    try:
        run_cmd(cmd, out_dir, log_file)
    except Exception as error:
        raise classify_rknn_conversion_failure(error) from error
    file_record(out)  # Includes nonempty artifact verification.
    return out

def copy_artifact(src: Path, artifacts: Path):
    artifacts.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        dst = artifacts / src.name
        if dst.exists(): shutil.rmtree(dst)
        shutil.copytree(src, dst)
        return dst
    dst = artifacts / src.name
    if src.resolve() != dst.resolve(): shutil.copy2(src, dst)
    return dst


def persist_sophon_candidate_ready(*, job_file: Path, job: Mapping[str, Any], work: Path,
                                   artifacts: Path, onnx: Path, bmodel: Path, params: Mapping[str, Any],
                                   source_identity: Mapping[str, Any] | None, attempt: int | None,
                                   checkpoint_contract: Mapping[str, Any] | None,
                                   environment: Mapping[str, Any], source_sha_recheck: Mapping[str, Any],
                                   log_file: Path) -> dict:
    """Validate, persist and publish the candidate terminal record.

    Every candidate file and identity is written before the job becomes
    candidate_ready. This path deliberately does not write a formal
    converted manifest or successful validation receipt.
    """
    from platform_core.deployment import sophon_candidate, sophon_warning
    if not isinstance(attempt, int) or attempt < 1 or not isinstance(checkpoint_contract, dict) or not checkpoint_contract:
        raise ConversionError(
            "SOPHON_NUMERIC_EVIDENCE_FAILED",
            "候选终态缺少当前转换尝试或检查点身份，拒绝标记为候选已生成",
            solution="使用当前任务的正式 attempt 与冻结 ONNX 检查点重新执行转换。",
        )
    candidate_path = work / sophon_candidate.CANDIDATE_EVIDENCE_NAME
    candidate_record = read_json(candidate_path, {})
    expected_identity = dict(source_identity or {})
    expected_identity.setdefault("job_id", job.get("id"))
    expected_identity.setdefault("project_id", job.get("project_id"))
    try:
        sophon_candidate.validate_candidate_record(
            candidate_record, artifact_path=Path(bmodel), onnx_path=Path(onnx),
            expected_source_identity=expected_identity, expected_attempt=attempt,
            expected_checkpoint_sha256=sophon_warning.digest(dict(checkpoint_contract)),
        )
    except (OSError, ValueError, TypeError) as error:
        raise ConversionError(
            "SOPHON_NUMERIC_EVIDENCE_FAILED",
            f"候选终态文件或身份校验失败：{error}",
            solution="保留原始日志并核对候选回执、BMODEL、ONNX 与当前 attempt 身份；不得把未验证候选登记为可用产物。",
        ) from error
    copied = []
    copied_onnx = copy_artifact(Path(onnx), artifacts)
    if file_record(copied_onnx) != candidate_record["onnx"]:
        raise ConversionError("SOPHON_NUMERIC_EVIDENCE_FAILED", "候选源 ONNX 归档摘要不一致",
                              solution="停止发布候选并重新执行转换。")
    copied_bmodel = copy_artifact(Path(bmodel), artifacts)
    if file_record(copied_bmodel) != candidate_record["artifact"]:
        raise ConversionError("SOPHON_NUMERIC_EVIDENCE_FAILED", "候选 BMODEL 归档摘要不一致",
                              solution="停止发布候选并重新执行转换。")
    copied.extend([copied_onnx, copied_bmodel])
    for key in ("supplemental", "fp16_source_comparison"):
        record = candidate_record.get(key)
        if not isinstance(record, dict):
            continue
        name = str(record.get("name") or "")
        source = work / name
        if not name or source.is_symlink() or not source.is_file() or file_record(source) != record:
            raise ConversionError("SOPHON_NUMERIC_EVIDENCE_FAILED", f"候选证据文件缺失或身份变化：{key}",
                                  solution="保留原始日志并重新执行转换。")
        copied_file = copy_artifact(source, artifacts)
        if file_record(copied_file) != record:
            raise ConversionError("SOPHON_NUMERIC_EVIDENCE_FAILED", f"候选证据归档摘要不一致：{key}",
                                  solution="停止发布候选并重新执行转换。")
        copied.append(copied_file)
    for name in ("sophon_quality_warning.json", sophon_candidate.CANDIDATE_EVIDENCE_NAME):
        source = work / name
        if not source.is_file() or source.is_symlink():
            raise ConversionError("SOPHON_NUMERIC_EVIDENCE_FAILED", f"候选落盘证据缺失：{name}",
                                  solution="保留原始日志并重新执行转换。")
        copied_file = copy_artifact(source, artifacts)
        if file_record(copied_file) != file_record(source):
            raise ConversionError("SOPHON_NUMERIC_EVIDENCE_FAILED", f"候选落盘证据复制后摘要变化：{name}",
                                  solution="停止发布候选并重新执行转换。")
        if name == sophon_candidate.CANDIDATE_EVIDENCE_NAME:
            copied_candidate = copied_file
        else:
            copied_warning = copied_file
        copied.append(copied_file)
    public = sophon_candidate.public_candidate_projection(candidate_record)
    if public is None:
        raise ConversionError("SOPHON_NUMERIC_EVIDENCE_FAILED", "候选公开投影无效",
                              solution="停止发布候选并重新执行转换。")
    output_rows = []
    for path in copied:
        output_rows.append({
            "name": path.name, "path": str(path),
            "rel": path.relative_to(artifacts.parent).as_posix(),
            "size_mb": round(path.stat().st_size / 1024 / 1024, 3),
            "size_bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    completed_at = datetime.now(timezone.utc).isoformat()
    execution_evidence = {
        "compiler_completed": True,
        "compiler_numeric_status": "NUMERIC_DIFFERENCES_RECORDED",
        "compiler_numeric_scope": "synthetic_and_independent_checks",
        "sdk_version": candidate_record.get("sdk_version") or environment.get("version") or "",
        "sophon_candidate_status": "candidate_ready",
        "artifact_integrity": "verified",
        "structure_status": "passed",
        "numeric_status": "failed",
        "hardware_status": "not_verified",
        "source_sha256_recheck": dict(source_sha_recheck or {}),
    }
    update(
        job_file,
        status="candidate_ready", progress=100,
        stage="候选已生成", message="候选已生成 · 数值对照有差异",
        finished_at=completed_at, conversion_finished_at=completed_at,
        outputs=output_rows, params=dict(params), execution_evidence=execution_evidence,
        validation_status="candidate_unverified", conversion_status="candidate_ready",
        runtime_verified=False, hardware_verified=False,
        error="", error_code="", solution="",
        manifest_path="", manifest_digest="", manifest_integrity={},
        source_sha256_recheck=dict(source_sha_recheck or {}),
        sophon_quality_warning=public["quality_warning"], sophon_candidate=public,
        candidate_evidence=file_record(copied_candidate),
        candidate_warning_evidence=file_record(copied_warning),
    )
    append_log(log_file, "候选已生成 · 数值对照有差异；数值保持未通过，未进入正式产物登记或自动外发。")
    return public


def frozen_export_images(params: Dict[str, Any], onnx_validation: Dict[str, Any]) -> Optional[List[int]]:
    """Read the frozen export size from the real ONNX input, never a silent 640."""
    shapes = onnx_validation.get('input_shapes') or []
    if len(shapes) == 1 and len(shapes[0]) == 4 and all(type(dim) is int and dim > 0 for dim in shapes[0]):
        return [int(shapes[0][2]), int(shapes[0][3])]
    if any(key in params for key in ('input_size', 'input_height', 'input_width')):
        try:
            return list(conversion_input_shape(params))
        except (TypeError, ValueError):
            return None
    return None


def manifest_tool_dependencies(python_path: str, toolchain_file: Path, *, source_suffix: str,
                               target: str) -> Dict[str, Any]:
    """Record the export interpreter's real dependency evidence, never invented values."""
    if source_suffix in {'.onnx'}:
        return {'status': 'not_probed', 'reason': '源模型已是 ONNX，本次未执行导出器，无依赖版本证据'}
    if source_suffix in {'.pdparams', '.pdmodel', '.pdiparams'} or target == 'paddle_inference':
        return {'status': 'not_probed', 'reason': 'Paddle 导出由外部命令执行，未回报依赖版本'}
    versions = read_json(toolchain_file, None)
    if isinstance(versions, dict) and 'status' not in versions:
        return {str(name): value for name, value in versions.items()}
    if isinstance(versions, dict) and versions.get('status') == 'unavailable':
        return {'status': 'unavailable', 'reason': str(versions.get('reason') or '')[:512]}
    return {'status': 'unavailable', 'reason': '导出器依赖版本证据缺失'}


def build_conversion_source_manifest(*, source: Path, source_trace: Dict[str, Any],
                                     source_meta: Dict[str, Any], params: Dict[str, Any],
                                     target: str, tool_name: str, tool_version: str,
                                     tool_python: str, toolchain_file: Path,
                                     onnx_record: Optional[Dict[str, Any]],
                                     onnx_validation: Dict[str, Any],
                                     output_records: List[Dict[str, Any]],
                                     source_sha_recheck: Dict[str, Any],
                                     direct_onnx_label_evidence: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One conversion task's immutable identity; shared by every target."""
    dependencies = manifest_tool_dependencies(tool_python, toolchain_file,
                                              source_suffix=source.suffix.lower(), target=target)
    ultralytics_version = dependencies.get('ultralytics') if isinstance(dependencies, dict) else None
    if target != "cambricon" and isinstance(ultralytics_version, str) and ultralytics_version:
        tool_version = ultralytics_version
    export_meta = {
        'opset': params.get('opset'),
        'dynamic': bool(params.get('dynamic', False)),
        'simplify': bool(params.get('simplify', False)),
        'batch': int(params.get('batch') or 1),
        'imgsz': frozen_export_images(params, onnx_validation),
        'precision': params.get('precision'),
        'half': bool(params.get('kind') == 'onnx' and params.get('precision') == 'fp16'),
        'reused_existing_onnx': source.suffix.lower() == '.onnx',
    }
    source_block = {
        'sha256': source_sha_recheck.get('computed_sha256') or '',
        'size_bytes': source.stat().st_size,
        'file_name': source.name,
        'algorithm_id': str(source_trace.get('algorithm_id') or source_meta.get('algorithm_id') or ''),
        'version_id': str(source_trace.get('version_id') or source_meta.get('version_id') or ''),
        'artifact_id': str(source_trace.get('artifact_id') or ''),
        'label_codes': source_trace.get('label_codes'),
        'label_schema': source_trace.get('label_schema'),
        'label_binding': source_trace.get('label_binding'),
        'preprocessing_contract': source_trace.get('preprocessing_contract'),
        'output_contract': source_trace.get('output_contract'),
        'training_lineage': source_trace.get('training_lineage'),
        'sha256_recheck': source_sha_recheck,
    }
    if isinstance(direct_onnx_label_evidence, dict) and direct_onnx_label_evidence:
        source_block['onnx_label_evidence'] = direct_onnx_label_evidence
    elif isinstance(source_trace.get('onnx_label_evidence'), dict):
        source_block['onnx_label_evidence'] = source_trace.get('onnx_label_evidence')
    binding = source_trace.get('label_binding') if isinstance(source_trace.get('label_binding'), dict) else {}
    if binding.get('status') == 'verified':
        codes = source_block.get('label_codes') if isinstance(source_block.get('label_codes'), list) else []
        schema = source_block.get('label_schema') if isinstance(source_block.get('label_schema'), list) else []
        class_ids = binding.get('class_ids') if isinstance(binding.get('class_ids'), list) else []
        if (not codes or binding.get('class_count') != len(codes)
                or class_ids != list(range(len(codes)))
                or str(binding.get('source_sha256') or '') != str(source_block['sha256'])
                or str(binding.get('algorithm_id') or '') != source_block['algorithm_id']
                or str(binding.get('version_id') or '') != source_block['version_id']):
            raise ConversionError(
                'LABEL_BINDING_MISMATCH',
                '冻结类别绑定与源模型 SHA/算法/版本/class_id 顺序不一致',
                solution='请重新冻结源模型类别合同，不能把未核验的 label_binding 写入 manifest。',
            )
        try:
            normalized_schema = sorted(
                [dict(row, class_id=int(row.get('class_id'))) for row in schema],
                key=lambda row: int(row.get('class_id')),
            )
        except (TypeError, ValueError):
            normalized_schema = []
        mapping_sha256 = hashlib.sha256(json.dumps(
            codes, ensure_ascii=False, separators=(',', ':')
        ).encode('utf-8')).hexdigest()
        schema_sha256 = hashlib.sha256(json.dumps(
            normalized_schema, ensure_ascii=False, sort_keys=True, separators=(',', ':')
        ).encode('utf-8')).hexdigest() if normalized_schema else ''
        if (str(binding.get('mapping_sha256') or '') != mapping_sha256
                or str(binding.get('schema_sha256') or '') != schema_sha256):
            raise ConversionError(
                'LABEL_BINDING_MISMATCH',
                '冻结类别 mapping/schema 摘要与真实规范化类别不一致',
                solution='请重新计算并冻结类别摘要，不能只保存字段而不核验内容。',
            )
    elif binding:
        # A historical declaration is not a verified contract. Keep it for audit
        # but never expose it as label_codes to verification.
        source_block['label_codes'] = None
    onnx_block = None
    if onnx_record:
        onnx_block = {
            **onnx_record,
            'opset_imports': onnx_validation.get('opset_imports'),
            'input_shapes': onnx_validation.get('input_shapes'),
            'input_types': onnx_validation.get('input_types'),
            'input_names': onnx_validation.get('input_names'),
            'output_shapes': onnx_validation.get('output_shapes'),
            'output_types': onnx_validation.get('output_types'),
            'output_names': onnx_validation.get('output_names'),
            'output_inferred_shapes': onnx_validation.get('output_inferred_shapes'),
            'output_dtypes': onnx_validation.get('output_dtypes'),
            'floating_tensor_types': onnx_validation.get('floating_tensor_types'),
        }
    return build_source_manifest(
        source=source_block, export=export_meta,
        tool={'name': tool_name, 'version': tool_version,
              'python_path': tool_python, 'dependencies': dependencies},
        onnx=onnx_block, outputs=output_records,
    )



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--job-dir', required=True)
    ap.add_argument('--conversion-attempt', type=int)
    ap.add_argument('--sophon-onnx-resume')
    args = ap.parse_args()
    job_dir = Path(args.job_dir).resolve()
    job_file = job_dir / 'job.json'
    log_file = job_dir / 'convert.log'
    source_dir = job_dir / 'source'
    work = job_dir / 'work'
    artifacts = job_dir / 'artifacts'
    work.mkdir(parents=True, exist_ok=True)
    artifacts.mkdir(parents=True, exist_ok=True)
    job = read_json(job_file, {})
    resource = job.get('resource') or {}
    params = job.get('params') or {}
    source = Path(job.get('source_path') or '')
    calibration_dir = Path(job.get('calibration_dir') or '') if job.get('calibration_dir') else None
    numeric_quality_warning = None
    try:
        update(job_file, status='running', progress=3, stage='准备源模型', message='转换任务已启动', started_at=now())
        append_log(log_file, f"转换目标：{job.get('target')} / 资源：{resource.get('name','')}")
        if not source.exists(): raise RuntimeError(f'源模型不存在：{source}')
        target = str(job.get('target') or '').lower()
        source_trace = job.get('source_trace') or {}
        source_meta = job.get('source_meta') or {}
        computed_source_sha = sha256_file(source)
        recorded_source_sha = str(source_trace.get('sha256') or '').strip().lower()
        # Every target must prove the same source bytes; a task without a usable
        # recorded digest stays explicitly un-rechecked instead of silently skipped.
        if re.fullmatch(r'[0-9a-f]{64}', recorded_source_sha):
            if recorded_source_sha != computed_source_sha:
                raise ConversionError('SOURCE_IDENTITY_MISMATCH', '源模型SHA256与选定版本不一致',
                                      solution='请重新选择已验证算法版本并创建转换任务。')
            source_sha_recheck = {'status': 'matched', 'recorded_sha256': recorded_source_sha,
                                  'computed_sha256': computed_source_sha, 'reason': ''}
        elif recorded_source_sha:
            source_sha_recheck = {'status': 'unavailable', 'recorded_sha256': recorded_source_sha,
                                  'computed_sha256': computed_source_sha,
                                  'reason': '转换任务记录的源 SHA256 不是合法摘要，无法复核'}
        else:
            source_sha_recheck = {'status': 'unavailable', 'recorded_sha256': '',
                                  'computed_sha256': computed_source_sha,
                                  'reason': '转换任务未记录源 SHA256，无法复核'}
        if source_sha_recheck['status'] != 'matched':
            append_log(log_file, '源模型SHA复核不可用：' + source_sha_recheck['reason'])
        target_contract = validate_target(target, params)
        params = target_contract
        toolchain = preflight_vendor_tool(target, resource, params) or {}
        outputs = []
        onnx_validation = {}
        source_pt_label_check = 'unavailable'
        if target == 'onnx':
            update(job_file, progress=18, stage='导出 ONNX', message='正在生成通用 ONNX')
            onnx = prepare_onnx(source, work, resource, params, log_file)
            onnx_validation = validate_onnx_runtime(onnx, params, log_file, expected_precision=params.get('precision') if source.suffix.lower() in {'.pt','.pth'} else None)
            outputs.append(copy_artifact(onnx, artifacts))
        elif target == 'paddle_inference':
            update(job_file, progress=18, stage='导出 Paddle Inference', message='正在导出飞桨推理模型')
            pdir = export_paddle_inference(source, work, resource, params, log_file)
            outputs.append(copy_artifact(pdir, artifacts))
        elif target == 'tensorrt':
            update(job_file, progress=12, stage='准备 ONNX', message='正在生成 TensorRT 中间模型')
            onnx = prepare_onnx(source, work, resource, params, log_file)
            onnx_validation = validate_onnx_runtime(onnx, params, log_file)
            update(job_file, progress=52, stage='编译 TensorRT Engine', message='正在调用 TensorRT')
            engine = build_tensorrt(onnx, work, resource, params, log_file)
            outputs.extend([copy_artifact(onnx, artifacts), copy_artifact(engine, artifacts)])
        elif target == 'sophon':
            from platform_core.deployment.sophon_checkpoint import (
                CHECKPOINT, checkpoint_identity, freeze_onnx_checkpoint, restore_onnx_checkpoint,
            )

            resume = json.loads(args.sophon_onnx_resume) if args.sophon_onnx_resume else None
            quality_continuation = (resume or {}).get("quality_continuation")
            checkpoint_path = work / CHECKPOINT
            checkpoint_path.unlink(missing_ok=True)
            checkpoint_contract = checkpoint_identity(job, params, toolchain, computed_source_sha) if (
                args.conversion_attempt and source_sha_recheck['status'] == 'matched') else None
            if resume:
                update(job_file, progress=10, stage='复核 ONNX 检查点', message='正在复核原转换尝试的 ONNX')
                try:
                    if checkpoint_contract is None:
                        raise ValueError("缺少本次正式转换尝试身份")
                    onnx, export_evidence = restore_onnx_checkpoint(
                        Path(resume["path"]), work, digest=resume["sha256"], job_id=resume["job_id"],
                        attempt=resume["attempt"], identity=checkpoint_contract,
                    )
                    params.update(export_evidence)
                except (OSError, ValueError, TypeError, KeyError) as error:
                    raise ConversionError("SOPHON_ONNX_CHECKPOINT_REJECTED", str(error),
                                          solution="请使用同一算法版本、SDK 和转换参数，或新建完整转换。") from error
            else:
                update(job_file, progress=10, stage='准备 ONNX', message='正在生成 TPU-MLIR 输入模型')
                onnx = prepare_onnx(source, work, resource, params, log_file)
            onnx_validation = validate_onnx_runtime(onnx, params, log_file)
            if checkpoint_contract:
                write_json_atomic(checkpoint_path, freeze_onnx_checkpoint(
                    work, onnx, identity=checkpoint_contract, job_id=job["id"], attempt=args.conversion_attempt,
                    params=params,
                ))
            labels = source_trace.get('label_codes') or []
            binding = source_trace.get('label_binding') or {}
            labels_digest = hashlib.sha256(json.dumps(labels, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
            declared_layout = str((source_trace.get('output_contract') or {}).get('layout') or '').strip().lower()
            label_evidence_missing = []
            direct_onnx_label_evidence = None
            if source.suffix.lower() in {'.pt', '.pth'}:
                observed_names = read_json(work / 'pt_export_class_names.json', None)
                source_pt_label_check = verify_sophon_pt_class_identity(source_trace, observed_names, is_pt=True)
                detect_labels = labels if (
                    source_pt_label_check == 'matched'
                    and source_sha_recheck['status'] == 'matched'
                    and binding.get('source_sha256') == computed_source_sha
                    and binding.get('class_ids') == list(range(len(labels)))
                    and binding.get('mapping_sha256') == labels_digest
                    and declared_layout in {'', 'yolo', 'yolo_v8', 'yolo11', 'ultralytics_yolo'}
                    and read_json(work / 'pt_detect_export.json', None) == file_record(onnx)
                ) else ()
            elif source.suffix.lower() == '.onnx':
                # Directly imported ONNX needs no PT export receipt; reuse
                # authoritative source/label/ONNX-metadata/output-contract evidence.
                direct_onnx_label_evidence = collect_sophon_direct_onnx_label_evidence(
                    source_trace, source=source, computed_source_sha=computed_source_sha,
                    source_sha_recheck=source_sha_recheck, onnx=onnx, source_meta=source_meta)
                label_evidence_missing = list(direct_onnx_label_evidence.get('missing') or [])
                detect_labels = (
                    list(direct_onnx_label_evidence.get('label_codes') or [])
                    if direct_onnx_label_evidence.get('status') == 'verified' else ())
                # Direct ONNX is never a PT label check.
                source_pt_label_check = 'not_applicable_direct_onnx'
            else:
                observed_names = read_json(work / 'pt_export_class_names.json', None)
                source_pt_label_check = verify_sophon_pt_class_identity(source_trace, observed_names, is_pt=False)
                detect_labels = ()
            update(job_file, progress=45 if str(params.get('precision')).lower()!='int8' else 30, stage='TPU-MLIR 编译', message='正在生成 BMODEL')
            if resume and resume.get("bmodel"):
                update(job_file, stage='Sophon BMODEL 续验', message='复核候选并重新运行模拟器')
                bmodel = resume_sophon_bmodel(
                    onnx, work, resource, params, log_file, toolchain=toolchain, resume=resume,
                    identity=checkpoint_contract, job_id=job["id"], attempt=args.conversion_attempt,
                )
            else:
                source_identity = {
                    'job_id': job.get('id'), 'project_id': job.get('project_id'),
                    'algorithm_id': source_trace.get('algorithm_id'),
                    'version_id': source_trace.get('version_id'),
                    'artifact_id': source_trace.get('artifact_id'),
                    'source_sha256': computed_source_sha,
                    'label_mapping_sha256': binding.get('mapping_sha256'),
                }
                build_kwargs = {
                    'verified_toolchain': toolchain,
                    'verified_detect_labels': detect_labels,
                    'checkpoint_identity': checkpoint_contract,
                    'attempt': args.conversion_attempt,
                    'quality_continuation': quality_continuation,
                    'source_identity': source_identity,
                    'stage_update': lambda stage: update(job_file, stage=stage, message=stage),
                }
                if label_evidence_missing:
                    build_kwargs['label_evidence_missing'] = label_evidence_missing
                bmodel = build_sophon(onnx, work, resource, params, calibration_dir, log_file,
                                      **build_kwargs)
                if read_json(work / "sophon_candidate.json", {}).get("terminal_status") == "candidate_ready":
                    persist_sophon_candidate_ready(
                        job_file=job_file, job=job, work=work, artifacts=artifacts,
                        onnx=onnx, bmodel=bmodel, params=params, source_identity=source_identity,
                        attempt=args.conversion_attempt, checkpoint_contract=checkpoint_contract,
                        environment=toolchain, source_sha_recheck=source_sha_recheck,
                        log_file=log_file,
                    )
                    return
            outputs.extend([copy_artifact(onnx, artifacts), copy_artifact(bmodel, artifacts)])
            promotion = read_json(work / "sophon_validation.json", {}).get("promotion")
            if promotion:
                if file_record(artifacts / onnx.name) != promotion["source_onnx"] or file_record(
                        artifacts / bmodel.name) != promotion["artifact"]:
                    raise ValueError("候选晋升归档文件摘要不符")
                for key in ("top_supplemental", "official_simulation_comparison", "synthetic_fp16", "real_image_evidence"):
                    record = promotion[key]
                    copied = copy_artifact(work / record["name"], artifacts)
                    if file_record(copied) != record:
                        raise ValueError("候选晋升证据归档摘要不符")
                    outputs.append(copied)
        elif target == 'cambricon':
            from platform_core.cambricon_runtime import compile_model, require_label_identity, sdk_environment
            update(job_file, progress=12, stage='准备 ONNX', message='核对已冻结源模型和固定输入合同')
            if (source_sha_recheck['status'] != 'matched' or not source_meta.get('algorithm_id')
                    or not source_meta.get('version_id')):
                raise ConversionError('MAGICMIND_SOURCE_UNVERIFIED', '寒武纪转换需要可复核的正式版本源模型')
            onnx = prepare_onnx(source, work, resource, params, log_file)
            imported_onnx = source.suffix.lower() == '.onnx'
            if not imported_onnx:
                require_label_identity(source_trace, read_json(work / 'pt_export_class_names.json', None))
                source_pt_label_check = 'matched'
            update(job_file, progress=45, stage='MagicMind 离线编译', message='核对 ONNX 优化前后输出并编译 MLU370-S4')
            def run_magicmind(command, stage, timeout):
                update(job_file, stage=stage)
                return run_cmd(command, work, log_file, env=sdk_environment(), timeout=timeout, stage=stage)
            try:
                mm_model, compiler_input, magicmind_facts = compile_model(
                    onnx, work, resource, source_trace, run_magicmind, verify_onnx_origin=imported_onnx,
                    job_identity={
                        'project_id': job.get('project_id'), 'job_id': job.get('id'),
                        'task_id': job.get('task_id') or job.get('id'),
                        'attempt': int(args.conversion_attempt or 0) or 1,
                    },
                    params=params,
                )
            except ValueError as error:
                from platform_core.cambricon_container import CambriconContainerError
                if isinstance(error, CambriconContainerError):
                    raise ConversionError(
                        error.reason_code or 'MAGICMIND_CONTAINER_UNAVAILABLE', str(error),
                        solution=error.solution or '请核对受控 MagicMind 权限准备、Runner 状态、任务路径和固定镜像身份。',
                    ) from error
                raise ConversionError('MAGICMIND_CONTRACT_REJECTED', str(error),
                                      solution='请核对 YOLO11 Detect n/s/m/l/x 源模型、640/800 静态输入、标签绑定和 MagicMind 产物回执。') from error
            equivalence = magicmind_facts.get('onnx_equivalence') or {}
            equivalence_differences = equivalence.get('numeric_differences') or []
            if equivalence_differences:
                from platform_core.deployment import sophon_warning
                numeric_quality_warning = sophon_warning.build_numeric_warning(
                    differences=equivalence_differences,
                    samples=[],
                    official={
                        "transform_status": "PASSED",
                        "exit_code": 0,
                        "tolerance": "atol=0.001,rtol=0.0001",
                        "failed_tensors": [],
                        "original_compared": 0,
                        "sdk_version": str(toolchain.get('version') or ''),
                    },
                    contract=magicmind_facts.get('detect_contract'),
                    source_identity={
                        "job_id": job.get('id'), "project_id": job.get('project_id'),
                        "algorithm_id": source_trace.get('algorithm_id'),
                        "version_id": source_trace.get('version_id'),
                        "source_sha256": computed_source_sha,
                    },
                    attempt=int(args.conversion_attempt or 0) or 1,
                    unfinished_verifications=["MagicMind 真机数值对照与 MLU370-S4 板端推理未验证"],
                )
                update(job_file, numeric_quality_warning=numeric_quality_warning)
            outputs.extend(copy_artifact(path, artifacts) for path in (onnx, compiler_input, mm_model))
            magicmind_facts['compiler_input'] = file_record(artifacts / compiler_input.name, relative_to=artifacts)
        elif target == 'ascend':
            update(job_file, progress=12, stage='准备 ONNX', message='正在生成 ATC 输入模型')
            onnx = prepare_onnx(source, work, resource, params, log_file)
            onnx_validation = validate_onnx_runtime(onnx, params, log_file)
            update(job_file, progress=55, stage='ATC 编译', message='正在生成 OM')
            om = build_ascend(onnx, work, resource, params, log_file)
            outputs.extend([copy_artifact(onnx, artifacts), copy_artifact(om, artifacts)])
        elif target == 'rockchip':
            update(job_file, progress=12, stage='准备 ONNX', message='正在生成 RKNN 输入模型')
            onnx = prepare_onnx(source, work, resource, params, log_file)
            onnx_validation = validate_onnx_runtime(onnx, params, log_file)
            update(job_file, progress=52, stage='RKNN 编译', message='正在调用 RKNN-Toolkit2 生成 RKNN')
            rknn = build_rockchip(onnx, work, resource, params, calibration_dir, log_file, verified_toolchain=toolchain)
            outputs.extend([copy_artifact(onnx, artifacts), copy_artifact(rknn, artifacts)])
        else:
            raise RuntimeError(f'不支持的转换目标：{target}')
        if (params.get('csc_contract') or {}).get('capability')=='contract_only':
            from platform_core.conversion_csc import write_csc_deployment_bundle
            write_csc_deployment_bundle(artifacts, params['csc_contract'], include_reference_sources=False)
            outputs.extend(artifacts/name for name in ('csc_deployment_contract.json','csc_deployment_reference.zip'))
        onnx_output = next((p for p in outputs if p.is_file() and p.suffix.lower() == '.onnx'), None)
        output_records = [file_record(p, relative_to=artifacts) for p in outputs if p.is_file()]
        from platform_core.cambricon_artifact import MAGICMIND_OUTPUT_NAME
        if target == 'cambricon' and not any(
            row['name'] == MAGICMIND_OUTPUT_NAME and row['sha256'] == magicmind_facts['artifact_sha256']
            for row in output_records
        ):
            raise ConversionError('MAGICMIND_ARTIFACT_CHANGED', '归档模型与独立加载后的 SHA256 不一致')
        for directory in [p for p in outputs if p.is_dir()]:
            output_records.extend(file_record(p, relative_to=artifacts) for p in directory.rglob('*') if p.is_file())
        tool_names = {
            'onnx': 'ultralytics-export',
            'paddle_inference': 'paddledetection-export',
            'tensorrt': 'trtexec',
            'sophon': 'tpu-mlir',
            'ascend': 'cann-atc',
            'rockchip': 'rknn-toolkit2',
            'cambricon': 'magicmind',
        }
        if onnx_validation and params.get('onnx_topology_evidence'):
            params['onnx_topology_evidence']['runtime'] = 'passed'
        manifest_source = dict(source_trace or {
            'source_id': job.get('source_id'),
            'version_id': source_meta.get('version_id') or '',
            'sha256': computed_source_sha,
        })
        manifest = build_manifest(
            source=manifest_source,
            onnx={**(file_record(onnx_output, relative_to=artifacts) if onnx_output else {}), **onnx_validation},
            target=target_contract,
            parameters=params,
            tool={
                'name': tool_names.get(target, target),
                'version': str(toolchain.get('version') or resource.get('version') or ''),
                'resource_id': resource.get('id') or '',
            },
            outputs=output_records,
            hardware_verified=False,
        )
        manifest['job_id'] = job.get('id')
        if target == 'sophon':
            sophon_facts = read_json(work/'sophon_validation.json', {})
            params["sdk_version"]=str((sophon_facts.get('toolchain') or {}).get('version') or '')
            manifest['parameters']=dict(params)
            manifest['sophon_validation'] = sophon_facts
            if sophon_facts.get("resumed_from"):
                manifest["sophon_resume_identity"] = sophon_facts["resumed_from"]
            if sophon_facts.get("promotion"):
                manifest["sophon_promotion"] = sophon_facts["promotion"]
            manifest['tool'].update(version=sophon_facts.get('toolchain', {}).get('version', ''),
                                    python_path=sophon_facts.get('toolchain', {}).get('python_path', ''))
        # Every target freezes the same immutable source identity. The digest is
        # computed before mutable delivery state (status/board/hardware fields)
        # is added, so later writebacks can never change model identity.
        export_python = ''
        if source.suffix.lower() in {'.pt', '.pth'}:
            export_python = find_ultra_python(resource)
        elif source.suffix.lower() in {'.pdparams', '.pdmodel', '.pdiparams'}:
            export_python = str(resource.get('paddle_python') or resource.get('python_path') or '')
        source_manifest = build_conversion_source_manifest(
            source=source, source_trace=manifest_source, source_meta=source_meta, params=params,
            target=target, tool_name=tool_names.get(target, target),
            tool_version=str(toolchain.get('version') or resource.get('version') or ''),
            tool_python=export_python,
            toolchain_file=work/'pt_export_toolchain.json',
            onnx_record=file_record(onnx_output, relative_to=artifacts) if onnx_output else None,
            onnx_validation=onnx_validation, output_records=output_records,
            source_sha_recheck=source_sha_recheck,
            direct_onnx_label_evidence=direct_onnx_label_evidence)
        manifest['source_manifest'] = source_manifest
        if target == 'onnx':
            manifest['status'] = 'runtime_verified'
            manifest['runtime_verified'] = True
        compiler_precision = {
            'sophon': {'fp16': 'F16', 'fp32': 'F32'}.get(params.get('precision')),
            'rockchip': 'do_quantization=' + str(params.get('precision') == 'int8').lower(),
            'ascend': params.get('precision_mode'),
            'tensorrt': '--fp16' if params.get('precision') == 'fp16' else '--noTF32',
            'cambricon': 'force_float16',
        }.get(target)
        evidence = {
            'source_training_precision': params.get('source_training_precision'),
            'resolved_precision': params.get('precision'),
            'compiler_precision': compiler_precision,
            'input_color_order': params.get('input_color_order'),
            'source_color_order': params.get('source_color_order'),
            'color_adapter': params.get('color_adapter_evidence'),
            'onnx_topology': params.get('onnx_topology_evidence'),
            'pt_onnx_numeric_validation': 'not_performed',  # Checker/ORT synthetic inference is not PT parity.
            'csc': params.get('csc_contract'),
            'artifact_precision': None,  # No dtype inspection; compiler mode is not an artifact dtype.
            'onnx_export': 'reused_existing_onnx' if source.suffix.lower() == '.onnx' else 'exported',
            'onnx_export_parameters_applied': source.suffix.lower() != '.onnx',
            'sdk_version': manifest['tool']['version'],
            'compiler_completed': target in {'sophon','rockchip','ascend','tensorrt','cambricon'},
            'onnx_input_shape': next((shape for shape in onnx_validation.get('input_shapes', []) if len(shape)==4 and all(type(d) is int and 0<d<=8192 for d in shape)), None) if len(onnx_validation.get('input_shapes', []))==1 else None,
            'onnx_input_types': onnx_validation.get('input_types') or [],
            'onnx_floating_tensor_types': onnx_validation.get('floating_tensor_types') or [],
            'onnx_opset_imports': onnx_validation.get('opset_imports') or {},
            # Actual ONNX Runtime probe evidence, reused (no second load).
            'onnx_output_shapes': onnx_validation.get('output_shapes') or [],
            'onnx_output_types': onnx_validation.get('output_types') or [],
            'onnx_output_dtypes': onnx_validation.get('output_dtypes') or [],
            'onnx_output_inferred_shapes': onnx_validation.get('output_inferred_shapes') or [],
            'manifest_digest': '',  # Filled by the seal below; never a second identity.
            'source_sha256_recheck': source_sha_recheck,
        }
        if target == 'cambricon':
            evidence['magicmind'] = magicmind_facts
        if target == 'sophon':
            sophon_validation_facts = manifest.get('sophon_validation') or {}
            evidence['compiler_numeric_status'] = sophon_validation_facts.get('compiler_numeric_status', 'unavailable')
            if sophon_validation_facts.get('tpu_reference_missing') is True:
                evidence['compiler_numeric_scope'] = 'independent_source_only_not_official'
            else:
                evidence['compiler_numeric_scope'] = (
                    'synthetic_and_real_image_diagnostics' if manifest.get('sophon_promotion')
                    else 'synthetic_only' if evidence['compiler_numeric_status'] in {
                        'passed_synthetic_reference'} else 'unverified'
                )
            evidence['tpu_reference_missing'] = sophon_validation_facts.get('tpu_reference_missing') is True
            evidence['numeric_compare_verified'] = sophon_validation_facts.get('numeric_compare_verified') is True
            evidence['numeric_compare_status'] = str(sophon_validation_facts.get('numeric_compare_status') or '')
            validation_execution = sophon_validation_facts.get('validation_execution')
            if isinstance(validation_execution, Mapping):
                evidence['official_comparison'] = dict(validation_execution.get('official') or {})
                evidence['independent_source_comparison'] = dict(
                    validation_execution.get('independent_source_comparison') or {})
                evidence['resource_sdk_probe'] = dict(validation_execution.get('resource_sdk_probe') or {})
                evidence['top_reference'] = dict(validation_execution.get('top_reference') or {})
            source_binding = (manifest.get('source') or {}).get('label_binding') or {}
            labels = (manifest.get('source') or {}).get('label_codes') or []
            binding_status = source_binding.get('status') if isinstance(source_binding, dict) else 'unknown'
            manifest_source = manifest.get('source') if isinstance(manifest.get('source'), Mapping) else {}
            if direct_onnx_label_evidence is not None:
                direct_verified = direct_onnx_label_evidence_verified(
                    direct_onnx_label_evidence, labels=labels,
                    source_sha256=str(manifest_source.get('sha256') or ''),
                    algorithm_id=str(source_trace.get('algorithm_id') or source_meta.get('algorithm_id') or ''),
                    version_id=str(source_trace.get('version_id') or source_meta.get('version_id') or ''),
                    layout=str((source_trace.get('output_contract') or {}).get('layout') or '').strip().lower())
                label_ready = (
                    binding_status == 'verified' and direct_verified
                    and isinstance(labels, list) and bool(labels)
                )
                class_mapping_status = (
                    DIRECT_ONNX_CLASS_MAPPING_STATUS if label_ready else 'incomplete')
            else:
                label_ready = (
                    binding_status == 'verified' and source_pt_label_check == 'matched'
                    and isinstance(labels, list) and bool(labels)
                )
                class_mapping_status = 'verified_pt_and_version' if label_ready else 'incomplete'
            # One existing manifest owns the portable caller contract. A compiler
            # cannot certify that an independent VMS has actually honored it.
            manifest['inference_contract'] = {
                'schema_version': 1,
                'model_sha256': next((row['sha256'] for row in output_records if row['name'].endswith('.bmodel')), ''),
                'source_model_sha256': str((manifest.get('source') or {}).get('sha256') or ''),
                'input': dict(params.get('preprocessing') or {}),
                'input_shape': [1, 3, *conversion_input_shape(params)],
                'output_names': onnx_validation.get('output_names') or [],
                'output_count': onnx_validation.get('output_count'),
                'output_decoder': 'unverified_external',
                'postprocessing': {'owner': 'caller', 'nms': 'external', 'confidence_threshold': None,
                                   'nms_iou_threshold': None, 'coordinates': 'unverified'},
                'class_mapping': [{'class_id': i, 'code': code} for i, code in enumerate(labels)] if label_ready else [],
                'class_mapping_sha256': source_binding.get('mapping_sha256', '') if label_ready else '',
                'class_mapping_status': class_mapping_status,
                'caller_acknowledged': False,
                'status': 'requires_caller_ack' if label_ready else 'incomplete',
            }
            evidence['deployment_contract_status'] = manifest['inference_contract']['status']
            evidence['source_pt_label_check'] = source_pt_label_check
            if direct_onnx_label_evidence is not None:
                evidence['direct_onnx_label_evidence'] = direct_onnx_label_evidence
                evidence['label_evidence_source'] = 'direct_onnx'
            elif source_pt_label_check == 'matched':
                evidence['label_evidence_source'] = 'pt_export_receipt'
            else:
                evidence['label_evidence_source'] = 'unverified'
        elif target == 'rockchip':
            # SDK build/export alone does not establish numerical or board parity.
            evidence['compiler_numeric_status'] = 'unavailable'
            evidence['compiler_numeric_scope'] = 'unverified'
        manifest['execution_evidence'] = evidence
        # Seal only once every immutable field exists: ``inference_contract`` is
        # part of model identity, so it must be built before the digest. The seal
        # self-verifies and raises instead of ever publishing an unverifiable
        # manifest as a successful conversion.
        completed_at = datetime.now(timezone.utc).isoformat()
        manifest['completed_at'] = completed_at
        finalize_conversion_manifest(manifest)
        write_json_atomic(artifacts/'manifest.json', manifest)
        if target == 'sophon' and sophon_missing_tpu_reference_blocks_delivery(
                manifest.get('sophon_validation') or {}):
            warning = read_json(work / 'sophon_quality_warning.json', None)
            raise ConversionError(
                "SOPHON_TPU_REFERENCE_MISSING",
                "TPU IR 参考输出缺失或已清理，TPU IR 官方对照与 BMODEL 对 TPU 参考对照均未执行；"
                "独立源 ONNX 对照仅保留取证与未执行证据，禁止进入普通成功、正式登记、下载或外发。",
                solution="保留本次诊断、未执行项与独立源对照证据；使用已审计且通过产物保留源码校验的 TPU-MLIR 1.30.2 重新转换；不得将独立源对照通过当作官方对照通过或套入风险确认路径。",
                evidence=({"sophon_quality_warning": warning} if isinstance(warning, dict) else {}),
            )
        output_rows=[]
        verified_digests = {row['name']: row['sha256'] for row in output_records} if target == 'cambricon' else {}
        for p in artifacts.rglob('*'):
            if p.is_file() and p.suffix.lower() not in {'.py','.md'}:
                row = {'name':p.name,'path':str(p),'rel':str(p.relative_to(job_dir)),'size_mb':round(p.stat().st_size/1024/1024,3)}
                if target == 'cambricon':
                    row['sha256'] = verified_digests.get(p.relative_to(artifacts).as_posix()) or sha256_file(p)
                output_rows.append(row)
        runtime_verified = target == 'onnx'
        update(job_file, status='done', progress=100, stage='转换完成', message='ONNX Runtime 已真实加载验证' if runtime_verified else '部署模型已生成（尚未实机验证）', finished_at=completed_at, conversion_finished_at=completed_at, outputs=output_rows, params=params, execution_evidence=evidence, validation_status='runtime_verified' if runtime_verified else 'converted_unverified', runtime_verified=runtime_verified, manifest_path=str(artifacts/'manifest.json'), manifest_digest=manifest['manifest_digest'], manifest_integrity=manifest['manifest_integrity'], source_sha256_recheck=source_sha_recheck, **({'numeric_quality_warning': numeric_quality_warning} if numeric_quality_warning else {}))
        append_log(log_file, '转换完成。')
    except Exception as e:
        append_log(log_file, '转换失败：' + str(e))
        evidence = getattr(e, 'evidence', None)
        extra = {}
        if isinstance(evidence, dict):
            for key in ("quality_exception", "quality_exception_accepted", "sophon_quality_warning",
                        "numeric_quality_warning", "sophon_failure_diagnostic"):
                if isinstance(evidence.get(key), dict):
                    extra[key] = evidence[key]
        if numeric_quality_warning and isinstance(numeric_quality_warning, dict):
            extra.setdefault("numeric_quality_warning", numeric_quality_warning)
        update(
            job_file,
            status='failed',
            stage='转换失败',
            message=str(e),
            error=str(e),
            error_code=str(getattr(e, 'code', 'CONVERSION_FAILED')),
            solution=str(getattr(e, 'solution', '请查看转换日志并检查源模型、目标参数和官方编译工具。')),
            finished_at=now(),
            **extra,
        )
        raise


if __name__ == '__main__':
    main()
