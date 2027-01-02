declare module '*static/modules/storage.js' {
  export const STORAGE_TYPE_LABELS: Readonly<Record<string, string>>;
  export function buildStorageSourcePayload(values: Record<string, unknown>): {
    name: string; type: string; config: Record<string, unknown>; enabled: boolean;
    credentials?: Record<string, string>;
  };
}

declare module '*static/modules/label-mapping-review.js' {
  export interface LabelMappingRow { classId: string; name: string; imageCount: number; boxCount: number }
  export interface LabelMappingReview {
    rows: LabelMappingRow[];
    mapping: Record<string, string>;
    selected: Record<string, boolean>;
    query: string;
    targetQuery: string;
    page: number;
    pageSize: number;
  }
  export interface LabelMappingSummary {
    total: number; mapped: number; unmapped: number; selected: number;
    images: number; boxes: number; targetCounts: Record<string, number>;
  }
  export interface LabelMappingPage {
    rows: (LabelMappingRow & {code: string; selected: boolean})[];
    total: number; filtered: number; page: number; pageCount: number; pageSize: number;
  }
  export function createLabelMappingReview(classes: unknown[], options?: {pageSize?: number; mapping?: Record<string, string>}): LabelMappingReview;
  export function reconcileLabelMappingReview(review: LabelMappingReview | null | undefined, classes: unknown[]): LabelMappingReview;
  export function labelMappingReviewPage(review: LabelMappingReview): LabelMappingPage;
  export function labelMappingReviewSummary(review: LabelMappingReview): LabelMappingSummary;
  export function setLabelMapping(review: LabelMappingReview, classId: string, code: string): LabelMappingReview;
  export function setLabelMappingSelected(review: LabelMappingReview, classId: string, selected: boolean): LabelMappingReview;
  export function bulkSetLabelMapping(review: LabelMappingReview, code: string): LabelMappingReview;
  export function setLabelMappingReviewSearch(review: LabelMappingReview, query: string): LabelMappingReview;
  export function setLabelMappingTargetSearch(review: LabelMappingReview, query: string): LabelMappingReview;
  export function setLabelMappingReviewPage(review: LabelMappingReview, page: number): LabelMappingReview;
  export function buildManualLabelMapping(review: LabelMappingReview): Record<string, string>;
  export function filterCanonicalLabels(labels: unknown[], query?: string, keepCodes?: string[]): {code: string; display_name?: string; display_name_zh?: string; aliases?: string[]; status?: string}[];
  export function applyExactLabelCodeMatches(review: LabelMappingReview, labels?: unknown[]): number;
  export function labelSampleOverlay(bbox: unknown): {left: number; top: number; width: number; height: number};
}
