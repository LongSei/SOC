import csv
import hashlib
import io
import json
import zipfile

import pytest

from data.verify_handoff import HELPERS, ROOT, file_hash, verify_bundle


def csv_bytes(header, rows):
    text = io.StringIO(newline='')
    writer = csv.writer(text)
    writer.writerow(header)
    writer.writerows(rows)
    return text.getvalue().encode()


def make_bundle(tmp_path, *, include_test_truth=False, wrong_order=False, leaking_columns=False, corrupt_csv=False):
    columns = ['label' if leaking_columns else 'f0'] + [f'f{i}' for i in range(1, 43)]
    files, splits = {}, {}
    for split in ['train', 'validation', 'test']:
        ids = [split + '-1', split + '-2']
        splits[split] = {'rows': 2, 'id_order_sha256': hashlib.sha256('\n'.join(ids).encode()).hexdigest()}
        files[split + '_features.csv'] = csv_bytes(columns, [[0] * 43, [1] * 43])
        files[split + '_ids.csv'] = csv_bytes(['record_id', 'source_file', 'source_row'], [[i, 'fixture.csv', n] for n, i in enumerate(ids, 1)])
        order = ids[::-1] if wrong_order and split == 'train' else ids
        files[split + '_metadata.csv'] = csv_bytes(['record_id'], [[i] for i in order])
        files[split + '_ground_truth.csv'] = csv_bytes(['record_id', 'label', 'attack_cat'], [[i, 0, 'fixture'] for i in ids])
    manifest = {'dataset_version': '2.0.0', 'feature_columns': columns,
                'metadata_columns': ['record_id'], 'splits': splits,
                'artifacts': {name: {'sha256': hashlib.sha256(value).hexdigest()} for name, value in files.items()}}
    manifest_path = tmp_path / 'manifest.json'
    manifest_path.write_text(json.dumps(manifest))
    bundle = tmp_path / 'consumer.zip'
    with zipfile.ZipFile(bundle, 'w') as archive:
        for name, value in files.items():
            if name != 'test_ground_truth.csv' or include_test_truth:
                archive.writestr(name, value + b'bad' if corrupt_csv and name == 'train_features.csv' else value)
        archive.writestr('split_manifest.json', manifest_path.read_bytes())
        archive.writestr('README.txt', 'fixture')
        archive.writestr('load_example.py', '# fixture, not executed')
        archive.writestr('consumer_code/data/__init__.py', b'')
        for name, source in HELPERS.items():
            archive.writestr(name, (ROOT / source).read_bytes())
    checksums = tmp_path / 'checksums.json'
    checksums.write_text(json.dumps({'SOC-UNSW-v2-for-B.zip': {'sha256': file_hash(bundle), 'size_bytes': bundle.stat().st_size}}))
    return bundle, manifest_path, checksums


def test_valid_consumer_package_verified_without_extracting(tmp_path):
    bundle, manifest, checksums = make_bundle(tmp_path)
    report = verify_bundle(bundle, 'consumer', manifest, checksums)
    assert report['status'] == 'pass'
    assert report['test_targets_in_consumer'] is False
    assert len(report['csv_checks']) == 11
    assert report['consumer_helpers_match_source'] is True
    assert not (tmp_path / 'train_features.csv').exists()


@pytest.mark.parametrize('options,message', [
    ({'include_test_truth': True}, 'separation'),
    ({'wrong_order': True}, 'ID alignment'),
    ({'leaking_columns': True}, 'leaking feature'),
    ({'corrupt_csv': True}, 'Artifact checksum'),
])
def test_corruption_or_leakage_is_rejected_even_with_matching_outer_hash(tmp_path, options, message):
    bundle, manifest, checksums = make_bundle(tmp_path, **options)
    with pytest.raises(ValueError, match=message):
        verify_bundle(bundle, 'consumer', manifest, checksums)


def test_outer_hash_mismatch_stops_before_zip_processing(tmp_path):
    bundle, manifest, checksums = make_bundle(tmp_path)
    with bundle.open('ab') as stream:
        stream.write(b'changed')
    with pytest.raises(ValueError, match='Bundle checksum'):
        verify_bundle(bundle, 'consumer', manifest, checksums)
