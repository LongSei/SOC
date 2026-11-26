"""Report boundary gaps against an isolated app snapshot; failures are not hidden as xfail.

Run explicitly (not pytest collection); nonzero exit means consumer expectations remain unmet.
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from simulator.boundaries import load_cases, verify_offline


def forbidden_paths(value, path=''):
    paths = []
    if isinstance(value, dict):
        for key, child in value.items():
            current = f'{path}.{key}' if path else key
            if key.lower() in {'label', 'attack_cat', 'ground_truth', 'target'}:
                paths.append(current)
            paths.extend(forbidden_paths(child, current))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            paths.extend(forbidden_paths(child, f'{path}[{index}]'))
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-ref', default='HEAD')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError('Use a new report path')
    offline = verify_offline()
    cases, _ = load_cases()
    revision = subprocess.check_output(['git', 'rev-parse', args.source_ref + '^{commit}'], cwd=ROOT, text=True).strip()
    archive = subprocess.check_output(['git', 'archive', revision, 'app', 'llm', 'ml', 'contracts', 'simulator', 'data/fixtures'], cwd=ROOT)
    with tempfile.TemporaryDirectory(prefix='soc-a-boundary-') as tmp:
        app_root = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(app_root, filter='data')
        os.environ['DATABASE_URL'] = 'sqlite:///' + str(app_root / 'boundary.sqlite')
        key = secrets.token_urlsafe(24)
        os.environ.update(SOC_API_KEY=key, SOC_INGEST_API_KEY=key, SOC_AUTO_DISPATCH_BRIEF='true')
        sys.path.insert(0, str(app_root))
        from fastapi.testclient import TestClient
        from app.backend.application import create_app
        from app.backend.core.database import db_transaction
        results = []
        with TestClient(create_app(), raise_server_exceptions=False, headers={'X-API-Key': key}) as client:
            for case in cases:
                steps, alert_ids = [], []
                for event, expected in zip(case['events'], case['expected_http_statuses']):
                    response = client.post('/api/v1/events', json=event)
                    try:
                        value = response.json()
                    except ValueError:
                        value = None
                    alert_ids.append(value.get('alert_id') if isinstance(value, dict) else None)
                    steps.append({'actual_http_status': response.status_code,
                                  'expected_http_statuses': expected,
                                  'status_matches': response.status_code in expected})
                first = case['events'][0]
                with db_transaction() as conn:
                    identity = (first['run_id'], first['event_id'])
                    counts = {table: conn.execute(f'SELECT COUNT(*) FROM {table} WHERE run_id=? AND event_id=?', identity).fetchone()[0]
                              for table in ['events', 'predictions', 'alerts', 'brief_jobs']}
                    evidence = conn.execute('SELECT allowed_evidence_json FROM brief_jobs WHERE run_id=? AND event_id=?', identity).fetchall()
                leaked = [p for row in evidence for p in forbidden_paths(json.loads(row[0]))]
                checks = {'http_statuses_match': all(step['status_matches'] for step in steps),
                          'stored_event_count_matches': counts['events'] == case['expected_stored_events'],
                          'no_prediction_or_jobs_on_invalid': case['inference_allowed'] or all(counts[t] == 0 for t in ['predictions', 'alerts', 'brief_jobs']),
                          'same_alert_on_retry': not case['same_alert_on_retry'] or bool(alert_ids[0]) and len(set(alert_ids)) == 1 and counts['alerts'] == 1 and counts['brief_jobs'] == 1,
                          'worker_evidence_label_free': not leaked}
                results.append({'case_id': case['case_id'], 'kind': case['kind'], 'steps': steps,
                                'stored_counts': counts, 'forbidden_worker_paths': leaked,
                                'checks': checks, 'status': 'pass' if all(checks.values()) else 'fail'})
    failed = [r['case_id'] for r in results if r['status'] == 'fail']
    report = {'task_id': 'v0.1.0-A', 'app_source_commit': revision, 'isolated_database': True,
              'user_server_modified': False, 'offline_fixture_status': offline['status'],
              'case_count': len(results), 'passed': len(results) - len(failed), 'failed': failed,
              'status': 'fail' if failed else 'pass', 'release_acceptance': False, 'cases': results,
              'scope': 'A development schema consumer checks; no detection metrics or live LLM. Failed cases need C review, not producer fixture weakening.'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ['app_source_commit', 'case_count', 'passed', 'failed', 'status']}, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
