import {expect,test} from '@playwright/test';

test('a near-perfect Val mAP is reported as a caution with real evidence',async({page})=>{
  await page.goto('/static/modules/training-report-credibility.js');
  const result=await page.evaluate(async()=>{
    const module=await import('/static/modules/training-report-credibility.js');
    return {
      high: module.trainingMetricCredibility({
        val_metrics:{map50:0.996},
        test_status:'not_generated',
        sample_distribution:{train:{positive:38,confirmed_negative:2},validation:{positive:10}},
        duplicate_review:{review_kind:'EXPLICIT_SELECTION_ADJUSTMENT'},
      }),
      percent: module.trainingMetricCredibility({val_metrics:{map50:99.6},test_status:'succeeded'}),
      low: module.trainingMetricCredibility({val_metrics:{map50:0.87},test_status:'succeeded'}),
      missing: module.trainingMetricCredibility({val_metrics:{},test_status:'succeeded'}),
      noDistribution: module.trainingMetricCredibility({val_metrics:{map50:0.995}}),
      bad: module.trainingMetricCredibility(null),
    };
  });
  // 38+2 train + 10 validation = 50 frozen members -> small-sample caution.
  expect(result.high.display).toBe('99.60%');
  expect(result.high.sampleTotal).toBe(50);
  expect(result.high.notes.join('\n')).toContain('仅 50 张');
  expect(result.high.notes.join('\n')).toContain('尚无独立 Test 评测记录');
  expect(result.high.notes.join('\n')).toContain('重复内容调整');
  // 0..100 storage is normalized; a succeeded Test run adds no missing-Test note.
  expect(result.percent.display).toBe('99.60%');
  expect(result.percent.notes.join('\n')).not.toContain('尚无独立 Test 评测记录');
  expect(result.percent.notes.join('\n')).not.toContain('仅 0 张');
  // Ordinary metrics and missing data never produce a caution.
  expect(result.low).toBeNull();
  expect(result.missing).toBeNull();
  expect(result.bad).toBeNull();
  expect(result.noDistribution.notes.join('\n')).not.toContain('仅 0 张');
});
