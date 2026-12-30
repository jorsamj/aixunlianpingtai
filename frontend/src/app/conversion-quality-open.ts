// One-shot handoff for row actions that open the detail owner's existing
// quality-continuation confirmation flow.  It stores only the target job ID;
// request identity remains owned by ConversionDetailPanel/sessionStorage.
const pending = new Set<string>();

export function requestConversionQualityOpen(jobId: string): void {
  if (jobId) pending.add(jobId);
}

export function consumeConversionQualityOpen(jobId: string): boolean {
  if (!jobId || !pending.has(jobId)) return false;
  pending.delete(jobId);
  return true;
}
