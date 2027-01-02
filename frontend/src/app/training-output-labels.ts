export type AdvancedOutputLabel = {code: string; class_id: number; output_name: string};

export type TransferClassRow = {
  target_class_id: number;
  target_code: string;
  target_output_name: string;
  source_class_id: number | null;
  source_name: string | null;
  status: string;
  decision?: string;
};

export type TransferPreview = {
  resolved_strategy?: string;
  explanation?: string;
  mapped_class_count?: number;
  new_class_count?: number;
  plan_digest?: string;
  source?: {label?: string; asset_id?: string; base_version_id?: string; nc?: number; kind?: string};
  target?: {nc?: number};
  classes?: TransferClassRow[];
  source_classes?: Array<{class_id: number; name: string}>;
};

export function orderedTransferClasses(preview: TransferPreview | null): TransferClassRow[] {
  if (!preview?.plan_digest || !preview.classes?.length || preview.target?.nc !== preview.classes.length) return [];
  const rows = [...preview.classes].sort((left, right) => left.target_class_id - right.target_class_id);
  const canonicalCodes = new Set(rows.map(row => row.target_code));
  return canonicalCodes.size === rows.length &&
    rows.every((row, id) => row.target_class_id === id && row.target_code && row.target_output_name) ? rows : [];
}

export function previewMatchesOutputLabels(preview: TransferPreview | null, config: AdvancedOutputLabel[]): boolean {
  const rows = orderedTransferClasses(preview);
  return rows.length === config.length && config.every((label, index) => {
    const row = rows[index];
    return row.target_code === label.code && row.target_class_id === label.class_id &&
      row.target_output_name === label.output_name;
  });
}
