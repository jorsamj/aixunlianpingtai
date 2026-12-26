// Product wording for PT security-verification diagnostics. The backend keeps
// stable English codes; users get one actionable Chinese sentence instead of a
// bare token. Unknown codes stay visible in a clearly secondary position.
const REASONS: Record<string, string> = {
  PT_SANDBOX_NOT_CONFIGURED: '服务器缺少 Linux 隔离校验工具（bwrap），请联系管理员配置后重新校验',
  PT_VERIFY_PYTHON_NOT_CONFIGURED: '独立校验 Python 不存在或不可执行，请联系管理员检查运行环境',
  PT_PYTHON_RUNTIME_NOT_ISOLATABLE: '校验 Python 位于隔离屏蔽目录，请配置受控的独立校验环境',
  PT_SANDBOX_NOT_EXECUTABLE: 'PT安全校验环境启动失败：服务器隔离命名空间不可用。请管理员核查用户命名空间权限后重新校验',
  PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE: 'PT安全校验环境启动失败：服务器隔离挂载目录无法创建（只读文件系统）。请检查部署前置条件后重新校验',
  PT_SANDBOX_MOUNT_TARGET_MISSING: 'PT安全校验环境启动失败：隔离挂载目标不存在。请检查部署前置条件后重新校验',
  PT_SANDBOX_MOUNT_TARGET_UNSAFE: 'PT安全校验环境启动失败：隔离挂载目标不是普通目录。请管理员核查服务器目录后重新校验',
  PT_SANDBOX_MOUNT_INSPECT_FAILED: 'PT安全校验环境启动失败：无法确认隔离挂载目录状态。请管理员核查目录权限后重新校验',
  PT_SANDBOX_MOUNT_FAILED: 'PT安全校验环境挂载失败。请管理员核查 bwrap 挂载配置后重新校验',
  PT_SANDBOX_MOUNT_STATE_CHANGED: 'PT安全校验环境在启动期间发生变化，已安全中止；请稍后重新校验',
  PT_SANDBOX_PYTHON_NOT_EXECUTABLE: 'PT安全校验环境启动失败：校验 Python 无法执行。请管理员核查解释器路径后重新校验',
  PT_VERIFY_DEPENDENCY_MISSING: '隔离校验环境缺少 PyTorch/Ultralytics 依赖，请联系管理员安装后重新校验',
  PT_VERIFY_TIMEOUT: '本次模型校验超时；文件已保留，可稍后重试',
  PT_VERIFY_OUTPUT_LIMIT: '模型校验产生异常大量输出，已安全中止',
  PT_VERIFY_INTERRUPTED: '上次校验因服务中断未完成，可重新校验，无需上传',
  PT_PROBE_FAILED: '校验进程异常结束，请稍后重新校验',
  PT_MODEL_LOAD_FAILED: '模型在隔离环境中加载失败，请检查权重兼容性',
  PT_PROBE_OUTPUT_INVALID: '模型校验输出无法确认，已按未通过处理',
  PT_TASK_NOT_DETECT: '当前母模型仅支持 YOLO 目标检测任务',
  PT_SHA256_CHANGED: '模型文件内容已变化，需要重新上传',
  SANDBOX_UNAVAILABLE: '校验环境不可用',
  INVALID: '安全校验失败',
  INCOMPATIBLE: '模型类型不兼容',
  FAILED: '校验失败',
  INTERRUPTED: '校验中断',
  UNVERIFIED: '尚未完成安全校验',
};

const STATUSES: Record<string, string> = {
  VERIFIED: '校验通过',
  UNVERIFIED: '待校验',
  CHECKING: '校验中',
  INVALID: '安全校验失败',
  INCOMPATIBLE: '模型类型不兼容',
  SANDBOX_UNAVAILABLE: '校验环境不可用',
  FAILED: '校验失败',
  INTERRUPTED: '校验中断',
};

export function verificationStatusLabel(status: unknown): string {
  const key = String(status ?? '').trim();
  return STATUSES[key] || key || '状态未知';
}

export function verificationReason(code: unknown): string {
  const key = String(code ?? '').trim();
  return REASONS[key] || '';
}

// Always returns Chinese text; an unknown code stays visible but secondary.
export function verificationReasonText(code: unknown): string {
  const key = String(code ?? '').trim();
  if (!key) return '暂无详细诊断';
  return REASONS[key] || `安全校验未通过（${key}）`;
}

// Never wraps a free-text reason (for example a download error) in a
// verification sentence: only known codes are translated.
export function localizedReason(value: unknown): string {
  const raw = String(value ?? '').trim();
  return REASONS[raw] || raw;
}
