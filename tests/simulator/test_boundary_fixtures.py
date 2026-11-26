import json
import shutil

import pytest

from simulator.boundaries import PACK, load_cases, verify_offline
from simulator.events import canonical_bytes


def test_pack_agrees_with_producer_and_json_schema_and_keeps_negatives_separate():
    report = verify_offline()
    cases, _ = load_cases()
    assert report['case_count'] == 18
    assert all(row['status'] == 'pass' for row in report['cases'])
    assert sum(case['kind'] == 'invalid' for case in cases) == 14
    assert all(not case['inference_allowed'] for case in cases if case['kind'] == 'invalid')
    assert json.loads((PACK / 'cases.json').read_text())['not_benchmark'] is True


def test_retry_and_timestamp_conflict_have_same_ids_but_correct_full_payloads():
    cases, _ = load_cases()
    by_id = {case['case_id']: case for case in cases}
    retry = by_id['identical-retry']['events']
    assert canonical_bytes(retry[0]) == canonical_bytes(retry[1])
    first, second = by_id['changed-timestamp']['events']
    assert first['features'] == second['features']
    assert (first['run_id'], first['event_id']) == (second['run_id'], second['event_id'])
    assert canonical_bytes(first) != canonical_bytes(second)


def test_modified_negative_expectations_do_not_silently_pass(tmp_path):
    shutil.copytree(PACK, tmp_path / 'fixtures')
    path = tmp_path / 'fixtures' / 'cases.json'
    body = json.loads(path.read_text())
    body['cases'][0]['producer_should_accept'] = [False]
    path.write_text(json.dumps(body))
    with pytest.raises(ValueError, match='checksum'):
        verify_offline(path.parent)


def test_referenced_pack_cannot_escape_its_directory(tmp_path):
    manifest = json.loads((PACK / 'manifest.json').read_text())
    manifest['cases_file'] = '../cases.json'
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='checksum/path'):
        load_cases(tmp_path)
