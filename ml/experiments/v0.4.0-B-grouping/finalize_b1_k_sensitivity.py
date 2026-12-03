from __future__ import annotations
import csv
import hashlib
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path.cwd()
OUT = ROOT / 'ml/experiments/v0.4.0-B-grouping/k-sensitivity-v1'
REPORT_JSON = ROOT / 'ml/experiments/v0.4.0-B-grouping/eligibility/alert-queue-eligibility.v1.json'
REPORT_MD = ROOT / 'ml/experiments/v0.4.0-B-grouping/eligibility/alert-queue-eligibility.v1.md'
RUN_MANIFEST = OUT / 'run-manifest.json'

KEYS = ('partition', 'batching', 'model', 'seed', 'K')
SUM_FIELDS = {
    'events': 'batch_events',
    'attack_support': 'attack_support',
    'model_fn_count': 'model_fn_count',
    'total_alerts': 'total_alerts',
    'alert_groups': 'alert_groups',
    'selected_groups': 'selected_groups',
    'raw_topK_alert_rows': 'raw_topK_alert_rows',
    'selected_alert_rows_covered': 'selected_alert_rows_covered',
    'misdisposed_attack_count': 'misdisposed_attack_count',
}
BEGIN = '<!-- BEGIN K-SENSITIVITY-V1 -->'
END = '<!-- END K-SENSITIVITY-V1 -->'


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write_json(path: Path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')


def read_csv(path: Path):
    with path.open('r', encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def as_int(row, key):
    return int(float(row[key]))


def fmt(x, digits=4):
    return f'{x:.{digits}f}'


def main():
    required = [
        OUT / 'run-summary.csv', OUT / 'cohort-metrics.csv',
        OUT / 'batch-detail.csv', OUT / 'attack-category-detail.csv',
        OUT / 'full-validation-reproduction.json', RUN_MANIFEST,
        REPORT_JSON, REPORT_MD,
    ]
    missing = [str(p) for p in required if not p.is_file()]
    if missing:
        raise FileNotFoundError('Missing required artifacts: ' + ', '.join(missing))

    runs = read_csv(OUT / 'run-summary.csv')
    cohorts = read_csv(OUT / 'cohort-metrics.csv')
    batches = read_csv(OUT / 'batch-detail.csv')
    categories = read_csv(OUT / 'attack-category-detail.csv')
    run_manifest = load_json(RUN_MANIFEST)
    reproduction = load_json(OUT / 'full-validation-reproduction.json')
    report = load_json(REPORT_JSON)

    if len(runs) != 96 or len(cohorts) != 288 or len(batches) != 1056 or len(categories) != 2160:
        raise ValueError(f'Unexpected row counts: runs={len(runs)}, cohorts={len(cohorts)}, batches={len(batches)}, categories={len(categories)}')
    if reproduction.get('status') != 'pass' or run_manifest.get('full_validation_reproduction', {}).get('status') != 'pass':
        raise ValueError('Full-validation reproduction is not PASS')
    if run_manifest.get('final_test_labels_or_scores_read') is not False:
        raise ValueError('Final test access flag is not false')
    if run_manifest.get('queue_experiment_executed') is not False:
        raise ValueError('Queue experiment flag is not false')
    if run_manifest.get('queue_experiment_authorized') is not False:
        raise ValueError('Queue authorization flag is not false')

    # Reconcile every run-summary row against the sum of its batch details.
    batch_sums = defaultdict(lambda: defaultdict(int))
    for b in batches:
        key = tuple(b[k] for k in KEYS)
        for target, source in SUM_FIELDS.items():
            batch_sums[key][target] += as_int(b, source)
    run_index = {tuple(r[k] for k in KEYS): r for r in runs}
    if len(run_index) != len(runs):
        raise ValueError('Duplicate run-summary keys')
    mismatch = []
    for key, r in run_index.items():
        sums = batch_sums.get(key)
        if sums is None:
            mismatch.append((key, 'missing batch details'))
            continue
        for target in SUM_FIELDS:
            if as_int(r, target) != sums[target]:
                mismatch.append((key, target, as_int(r, target), sums[target]))
    if mismatch:
        raise ValueError('Batch/run reconciliation failed: ' + repr(mismatch[:10]))

    # Reconcile cohort totals with the run-level metrics and seen/unseen partition.
    cohort_index = defaultdict(dict)
    for c in cohorts:
        key = tuple(c[k] for k in KEYS)
        cohort_index[key][c['cohort']] = c
    for key, r in run_index.items():
        cs = cohort_index.get(key, {})
        if set(cs) != {'all', 'seen_in_train', 'unseen_in_train'}:
            raise ValueError(f'Incomplete cohort rows for {key}: {list(cs)}')
        all_c, seen_c, unseen_c = cs['all'], cs['seen_in_train'], cs['unseen_in_train']
        checks = {
            'attack_support': ('attack_support', 'attack_support'),
            'viewed_attack_rows': ('attack_rows_in_viewed_groups', 'viewed_attack_rows'),
            'misdisposed_attack_count': ('misdisposed_attack_count', 'misdisposed_attack_count'),
            'model_fn_count': ('model_fn_count', 'model_fn_count'),
        }
        for run_field, cohort_field in checks.values():
            if as_int(r, run_field) != as_int(all_c, cohort_field):
                raise ValueError(f'All-cohort mismatch for {key}: {run_field}')
            if as_int(seen_c, cohort_field) + as_int(unseen_c, cohort_field) != as_int(all_c, cohort_field):
                raise ValueError(f'Seen/unseen cohort mismatch for {key}: {cohort_field}')

    # Category supports must sum to the all-attack support, for every run.
    cat_support = defaultdict(int)
    cat_mis = defaultdict(int)
    for c in categories:
        if c['cohort'] == 'all':
            key = tuple(c[k] for k in KEYS)
            cat_support[key] += as_int(c, 'attack_support')
            cat_mis[key] += as_int(c, 'misdisposed_attack_count')
    for key, r in run_index.items():
        if cat_support[key] != as_int(r, 'attack_support'):
            raise ValueError(f'Attack-category support mismatch for {key}: {cat_support[key]} vs {r["attack_support"]}')
        if cat_mis[key] != as_int(r, 'misdisposed_attack_count'):
            raise ValueError(f'Attack-category MisdisposedAttack mismatch for {key}')

    # Validate exact partition counts and declared hash rule.
    expected_rule = {
        'formula': "int(sha256(record_id.encode('utf-8')).hexdigest(), 16) % 2",
        'even': 'V_A', 'odd': 'V_B', 'applied_before_batching': True,
        'uses_scores_or_labels': False,
    }
    if run_manifest.get('hash_split') != expected_rule:
        raise ValueError('Run hash split does not match frozen preregistration mapping')
    partition_counts = run_manifest.get('validation_partition_counts', {})
    if partition_counts != {'V_A': 103124, 'V_B': 102817}:
        raise ValueError(f'Unexpected V_A/V_B counts: {partition_counts}')
    if any(r.get('queue_experiment_executed', '').lower() != 'false' for r in runs):
        raise ValueError('A run row claims queue experiment was executed')
    if any(as_int(r, 'misdisposed_attack_count') < 0 for r in runs):
        raise ValueError('Negative MisdisposedAttack count')

    # Aggregate the 96 configurations to 32 rows: split x batching x model x K.
    grouped = defaultdict(list)
    for r in runs:
        grouped[(r['partition'], r['batching'], r['model'], as_int(r, 'K'))].append(r)
    aggregates = []
    for (partition, batching, model, k), rows in sorted(grouped.items()):
        if len({as_int(x, 'seed') for x in rows}) != 3:
            raise ValueError(f'Expected 3 seeds for {(partition, batching, model, k)}')
        gains = [float(x['coverage_gain_pp']) for x in rows]
        aggregates.append({
            'partition': partition, 'batching': batching, 'model': model, 'K': k,
            'seeds': 3,
            'gain_min_pp': min(gains),
            'gain_median_pp': statistics.median(gains),
            'gain_max_pp': max(gains),
            'misdisposed_attack_count_total': sum(as_int(x, 'misdisposed_attack_count') for x in rows),
            'misdisposed_attack_groups_total': sum(as_int(x, 'misdisposed_attack_groups') for x in rows),
            'selected_groups_with_benign_rep_total': sum(as_int(x, 'selected_groups_with_benign_rep') for x in rows),
            'model_fn_count_total': sum(as_int(x, 'model_fn_count') for x in rows),
        })
    if len(aggregates) != 32:
        raise ValueError(f'Expected 32 aggregate rows, got {len(aggregates)}')

    all_mis = sum(as_int(x, 'misdisposed_attack_count') for x in runs)
    all_mis_groups = sum(as_int(x, 'misdisposed_attack_groups') for x in runs)
    fn_totals = {}
    for split in ('V_A', 'V_B'):
        for model in ('baseline', 'candidate'):
            fn_totals[f'{split}_{model}'] = sum(
                as_int(x, 'model_fn_count') for x in runs
                if x['partition'] == split and x['batching'] == 'chronological'
                and x['model'] == model and as_int(x, 'K') == 50
            )
    if all_mis != 0 or all_mis_groups != 0:
        raise ValueError('This report generator expects verified zero MisdisposedAttack as shown in current run output')

    def find_agg(partition, batching, model, k):
        return next(a for a in aggregates if (a['partition'], a['batching'], a['model'], a['K']) == (partition, batching, model, k))

    # Deterministic human-readable summary artifact.
    lines = [
        '# B-1 K sensitivity and corrected MisdisposedAttack', '',
        '## Protocol and provenance', '',
        '- Validation split: SHA-256 of UTF-8 `record_id`; even digest integer modulo 2 = V_A, odd = V_B.',
        '- V_A: 103,124 rows; V_B: 102,817 rows. Split is applied before batching.',
        '- Grouping key: strict; batch size: 10,000 events; chronological order: `stime` ascending, then `record_id` ascending.',
        '- Sensitivity batching: `numpy RandomState(42).permutation` within each validation subset.',
        '- Threshold: 0.85; K values: 25, 50, 100, 200; models: baseline and candidate; seeds: 42, 43, 44.',
        '- Full-validation baseline seed-42 reproduction: **PASS**, 4.0931606848 pp (matches prior 4.0932 pp report).',
        '- Four result tables were reconciled to batch details; cohort and attack-category counts also reconcile.',
        '- Final Test labels/scores: not read. Queue experiment: not executed or authorized.', '',
        '## Chronological coverage gain', '',
        '| Split | Model | K | Min (pp) | Median (pp) | Max (pp) |',
        '|---|---|---:|---:|---:|---:|',
    ]
    for split in ('V_A', 'V_B'):
        for model in ('baseline', 'candidate'):
            for k in (25, 50, 100, 200):
                a = find_agg(split, 'chronological', model, k)
                lines.append(f"| {split} | {model} | {k} | {fmt(a['gain_min_pp'])} | {fmt(a['gain_median_pp'])} | {fmt(a['gain_max_pp'])} |")
    lines += [
        '', '## Random seed-42 sensitivity coverage gain', '',
        '| Split | Model | K | Min (pp) | Median (pp) | Max (pp) |',
        '|---|---|---:|---:|---:|---:|',
    ]
    for split in ('V_A', 'V_B'):
        for model in ('baseline', 'candidate'):
            for k in (25, 50, 100, 200):
                a = find_agg(split, 'random_seed42', model, k)
                lines.append(f"| {split} | {model} | {k} | {fmt(a['gain_min_pp'])} | {fmt(a['gain_median_pp'])} | {fmt(a['gain_max_pp'])} |")
    lines += [
        '', '## Corrected MisdisposedAttack and model FN', '',
        '- Correct definition: count Attack rows in a selected top-K viewed group when the selected group representative has ground-truth label Benign (0).',
        '- Result: **0 MisdisposedAttack rows and 0 MisdisposedAttack groups across all 96 configurations** (both partitions, both batching modes, two models, three seeds, four K values).',
        '- Some selected groups have a Benign representative, but none of those selected groups contains Attack rows; therefore they are not MisdisposedAttack groups.',
        f"- Model false negatives are separate and non-zero. Summed across three seeds for chronological runs: V_A baseline {fn_totals['V_A_baseline']}, V_A candidate {fn_totals['V_A_candidate']}, V_B baseline {fn_totals['V_B_baseline']}, V_B candidate {fn_totals['V_B_candidate']}. These totals repeat across K because the model threshold is unchanged.",
        '', '## Interpretation', '',
        '- At K=50, chronological score-ranked coverage gain remains below 5 pp for every model/seed on both V_A and V_B.',
        '- At K=100, chronological gain also remains below 5 pp across all model/seed combinations.',
        '- K=200 exceeds 5 pp in chronological batches, but this quadruples the K=50 group quota; it is a sensitivity result, not grounds to retrospectively replace the declared K=50 working assumption.',
        '- Random seed-42 batching remains below 5 pp even at K=200. The chronological gain is therefore sensitive to the batch composition/order.',
        '- B-1 has not demonstrated the 5 pp objective at K=50. Do not claim a pass or authorize a queue run from these offline diagnostics.',
        '- DEC04 remains pending A+B agreement; no operational threshold or quota is approved by this analysis.',
        '', '## Artifact inventory', '',
    ]
    for name in ('run-summary.csv', 'cohort-metrics.csv', 'batch-detail.csv', 'attack-category-detail.csv', 'full-validation-reproduction.json', 'run-manifest.json'):
        p = OUT / name
        lines.append(f'- `{name}` — SHA-256 `{sha(p)}`')
    lines.append('')
    summary_path = OUT / 'summary.md'
    summary_path.write_text('\n'.join(lines), encoding='utf-8', newline='\n')

    # Update run manifest with derived report and output hashes.
    outputs = list(run_manifest.get('outputs', []))
    if 'summary.md' not in outputs:
        outputs.append('summary.md')
    run_manifest['outputs'] = outputs
    run_manifest['post_processing'] = {
        'generator': 'finalize_b1_k_sensitivity.py',
        'generator_sha256': sha(Path(__file__).resolve()),
        'reconciliation': 'passed',
        'run_summary_rows': len(runs),
        'cohort_rows': len(cohorts),
        'batch_rows': len(batches),
        'attack_category_rows': len(categories),
        'aggregated_rows': len(aggregates),
        'all_96_misdisposed_attack_counts_zero': True,
        'final_test_accessed': False,
        'queue_experiment_executed': False,
    }
    output_names = outputs
    run_manifest['output_sha256'] = {name: sha(OUT / name) for name in output_names if (OUT / name).is_file()}
    write_json(RUN_MANIFEST, run_manifest)
    run_manifest_sha = sha(RUN_MANIFEST)

    # Update eligibility evidence, retaining all old full-validation figures as historical/legacy.
    followup = {
        'status': 'completed_offline_validation_diagnostic',
        'run_manifest_path': 'ml/experiments/v0.4.0-B-grouping/k-sensitivity-v1/run-manifest.json',
        'run_manifest_sha256': run_manifest_sha,
        'summary_path': 'ml/experiments/v0.4.0-B-grouping/k-sensitivity-v1/summary.md',
        'summary_sha256': sha(summary_path),
        'preregistration_sha256_at_run': run_manifest.get('preregistration_sha256'),
        'validation_partition_counts': partition_counts,
        'K_values': [25, 50, 100, 200],
        'batch_size_N': 10000,
        'threshold': 0.85,
        'reconciliation': 'passed: 96 run rows matched 1,056 batch rows; cohort and attack-category counts reconciled',
        'run_rows': len(runs), 'cohort_rows': len(cohorts), 'batch_rows': len(batches),
        'attack_category_rows': len(categories),
        'misdisposed_attack_definition': 'Attack rows in a selected top-K viewed group whose selected representative has ground-truth label Benign (0), regardless of the Attack row score.',
        'misdisposed_attack_result': {
            'count_across_96_configurations': all_mis,
            'groups_across_96_configurations': all_mis_groups,
            'interpretation': 'No selected group with a Benign representative contained Attack rows in these validation diagnostics.'
        },
        'model_fn_is_separate': True,
        'model_fn_totals_across_three_seeds_chronological': {
            **fn_totals,
        },
        'aggregated_results_min_median_max_pp': aggregates,
        'interpretation': {
            'K50_chronological_5pp_target': 'not_met_on_V_A_or_V_B_for_any_model_seed',
            'K100_chronological_5pp_target': 'not_met_on_V_A_or_V_B_for_any_model_seed',
            'K200_chronological': 'exceeds_5pp_but_uses_four_times_the_K50_quota; sensitivity_only',
            'random_seed42': 'below_5pp_even_at_K200',
            'decision': 'B-1 has not demonstrated the 5pp objective at K=50; do not claim pass or authorize queue experiment.'
        },
        'final_test_labels_or_scores_read': False,
        'queue_experiment_executed': False,
        'queue_experiment_authorized': False,
        'artifacts': {
            name: sha(OUT / name) for name in (
                'run-summary.csv', 'cohort-metrics.csv', 'batch-detail.csv',
                'attack-category-detail.csv', 'full-validation-reproduction.json', 'summary.md'
            )
        }
    }
    report['k_sensitivity_followup_v1'] = followup
    old_recalc = report.get('misdisposed_attack_recalculation')
    if isinstance(old_recalc, dict):
        old_recalc['status'] = 'completed'
        old_recalc['result_path'] = followup['summary_path']
        old_recalc['result'] = '0 MisdisposedAttack rows and 0 groups across 96 configurations; model FN reported separately.'
    write_json(REPORT_JSON, report)

    # Append one idempotent section to Markdown eligibility report.
    md = REPORT_MD.read_text(encoding='utf-8-sig')
    if BEGIN in md and END in md:
        start = md.index(BEGIN)
        stop = md.index(END, start) + len(END)
        md = md[:start].rstrip() + '\n\n' + md[stop:].lstrip()
    section = [
        BEGIN,
        '## Follow-up: K sensitivity and corrected MisdisposedAttack', '',
        'The V_A/V_B follow-up was run after the split mapping had been frozen in preregistration. The previous full-validation values above remain historical diagnostics; this section reports the split follow-up.', '',
        '- Split: SHA-256 of UTF-8 `record_id`; even = V_A (103,124 rows), odd = V_B (102,817 rows), applied before batching.',
        '- Threshold 0.85; strict grouping; 10,000-event batches; K=25/50/100/200; baseline/candidate; seeds 42/43/44.',
        '- Full-validation baseline seed-42 reproduction: PASS, 4.0931606848 pp (prior report: 4.0932 pp).',
        '- Reconciliation: all 96 run configurations match their batch-detail sums; cohort and attack-category supports also reconcile.', '',
        '### Chronological coverage gain (min / median / max across three seeds)', '',
        '| Split | Model | K | Min (pp) | Median (pp) | Max (pp) |',
        '|---|---|---:|---:|---:|---:|',
    ]
    for split in ('V_A', 'V_B'):
        for model in ('baseline', 'candidate'):
            for k in (25, 50, 100, 200):
                a = find_agg(split, 'chronological', model, k)
                section.append(f"| {split} | {model} | {k} | {fmt(a['gain_min_pp'])} | {fmt(a['gain_median_pp'])} | {fmt(a['gain_max_pp'])} |")
    section += [
        '', '### Corrected MisdisposedAttack', '',
        '- Definition: Attack rows in a selected top-K viewed group whose selected representative has ground-truth label Benign (0).',
        '- Result: **0 rows / 0 groups in all 96 configurations**. Selected Benign-representative groups did not contain Attack rows in these runs.',
        f"- Model FN is separate: summed across three seeds in chronological runs, V_A baseline {fn_totals['V_A_baseline']}, V_A candidate {fn_totals['V_A_candidate']}, V_B baseline {fn_totals['V_B_baseline']}, V_B candidate {fn_totals['V_B_candidate']}.",
        '', '### Decision', '',
        '- K=50 does not reach the 5 pp target on any model/seed in either V_A or V_B chronological results.',
        '- K=100 also remains below 5 pp. K=200 exceeds 5 pp chronologically, but quadruples the K=50 quota and is sensitivity-only; random batching stays below 5 pp even at K=200.',
        '- B-1 has **not demonstrated the 5 pp objective at K=50**. No queue experiment is authorized or executed. DEC04 remains pending A+B agreement.',
        '',
        f"Detailed output: `ml/experiments/v0.4.0-B-grouping/k-sensitivity-v1/summary.md` (run-manifest SHA-256 `{run_manifest_sha}`).",
        END,
    ]
    md = md.rstrip() + '\n\n' + '\n'.join(section) + '\n'
    REPORT_MD.write_text(md, encoding='utf-8', newline='\n')

    # Final integrity checks.
    json.loads(REPORT_JSON.read_text(encoding='utf-8'))
    json.loads(RUN_MANIFEST.read_text(encoding='utf-8'))
    for p in (OUT / 'summary.md', REPORT_MD):
        if not p.is_file() or p.stat().st_size == 0:
            raise ValueError(f'Empty output: {p}')
    print('FINALIZATION PASS')
    print('Reconciliation: PASS (96 runs / 1,056 batches / 288 cohorts / 2,160 category rows)')
    print('MisdisposedAttack: 0 rows / 0 groups across 96 configurations; model FN separate')
    print('K=50 chronological 5pp target: NOT MET on V_A or V_B')
    print('K=200 chronological: >5pp, sensitivity only; random batching <5pp at K=200')
    print('Final Test accessed: False; queue experiment executed/authorized: False')
    print('Run manifest SHA256:', run_manifest_sha)
    print('Summary:', summary_path)
    print('Modified:', REPORT_JSON, REPORT_MD, RUN_MANIFEST)


if __name__ == '__main__':
    main()
