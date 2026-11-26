"""A-only development boundary fixtures; not shared contract or detection benchmark."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from simulator.events import canonical_bytes, file_sha256, validate_event

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / 'data/fixtures/v0.1.0-a-boundaries'


def load_cases(folder=PACK):
    folder = Path(folder)
    manifest = json.loads((folder / 'manifest.json').read_text())
    cases_path = folder / manifest['cases_file']
    if cases_path.resolve().parent != folder.resolve() or file_sha256(cases_path) != manifest['cases_sha256']:
        raise ValueError('Boundary fixture checksum/path mismatch')
    for path_key, digest_key in [('source_replay', 'source_replay_sha256'),
                                 ('development_schema', 'development_schema_sha256')]:
        path = ROOT / manifest[path_key]
        if not path.resolve().is_relative_to(ROOT) or file_sha256(path) != manifest[digest_key]:
            raise ValueError('Referenced A input/schema checksum mismatch')
    body = json.loads(cases_path.read_text())
    cases = body['cases']
    if len(cases) != manifest['case_count'] or len({c['case_id'] for c in cases}) != len(cases):
        raise ValueError('Fixture count/ID mismatch')
    return cases, json.loads((ROOT / manifest['development_schema']).read_text())


def verify_offline(folder=PACK):
    cases, schema = load_cases(folder)
    checker = FormatChecker()

    # jsonschema's optional RFC3339 dependency is not installed in every A environment.
    @checker.checks('date-time', raises=(ValueError, TypeError))
    def timezone_timestamp(value):
        return isinstance(value, str) and datetime.fromisoformat(value.replace('Z', '+00:00')).utcoffset() is not None

    validator = Draft202012Validator(schema, format_checker=checker)
    results = []
    for case in cases:
        if len(case['events']) != len(case['producer_should_accept']) or len(case['events']) != len(case['expected_http_statuses']):
            raise ValueError('Case step lengths mismatch')
        for event, expected in zip(case['events'], case['producer_should_accept']):
            try:
                validate_event(event, schema)
                accepted = True
            except (ValueError, TypeError, KeyError):
                accepted = False
            schema_accepted = not list(validator.iter_errors(event))
            if accepted != expected or schema_accepted != expected:
                raise ValueError('Producer/JSON Schema expectation mismatch: ' + case['case_id'])
        if case['kind'] in {'retry', 'conflict'}:
            first, second = case['events']
            if (first['run_id'], first['event_id']) != (second['run_id'], second['event_id']):
                raise ValueError('Retry/conflict must keep IDs')
            equal = canonical_bytes(first) == canonical_bytes(second)
            if equal != (case['kind'] == 'retry'):
                raise ValueError('Full payload expectation mismatch')
        results.append({'case_id': case['case_id'], 'status': 'pass'})
    return {'task_id': 'v0.1.0-A', 'status': 'pass', 'case_count': len(cases),
            'scope': 'offline A development fixtures; not HTTP consumer acceptance', 'cases': results}
