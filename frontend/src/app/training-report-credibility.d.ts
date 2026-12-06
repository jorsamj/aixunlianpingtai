declare module '*static/modules/training-report-credibility.js' {
  export function metricRatio(value: unknown): number | null;
  export function reportSampleTotal(report: unknown): number;
  export function trainingMetricCredibility(report: unknown): {
    ratio: number;
    display: string;
    sampleTotal: number;
    notes: string[];
  } | null;
}
