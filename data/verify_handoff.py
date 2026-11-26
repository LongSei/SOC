"""Verify delivered ZIP bytes, target separation, CSV alignment and consumer helpers.

Read-only: never extracts archives, trains a model or publishes data.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {'label', 'attack_cat', 'record_id', 'source_file', 'source_row',
             'ground_truth', 'target', 'srcip', 'dstip', 'stime', 'ltime'}
HELPERS = {
    'consumer_code/data/load_dataset.py': 'data/load_dataset.py',
    'consumer_code/data/prepare_split.py': 'data/prepare_split.py',
    'requirements-prepare-split.txt': 'data/requirements-prepare-split.txt',
}


def stream_hash(stream):
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(block)
    return digest.hexdigest()


def file_hash(path):
    with Path(path).open('rb') as stream:
        return stream_hash(stream)


def inspect_csv(archive, name, expected_header, expected_rows, expected_order=None):
    digest = hashlib.sha256()
    count = 0
    with archive.open(name) as raw, io.TextIOWrapper(raw, encoding='utf-8', newline='') as text:
        reader = csv.reader(text)
        header = next(reader, None)
        if header != expected_header:
            raise ValueError(f'CSV header mismatch: {name}')
        index = header.index('record_id') if 'record_id' in header else None
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f'CSV row width mismatch: {name}')
            if index is not None:
                if count:
                    digest.update(b'\n')
                digest.update(row[index].encode())
            count += 1
    if count != expected_rows:
        raise ValueError(f'CSV row count mismatch: {name}')
    if expected_order is not None and digest.hexdigest() != expected_order:
        raise ValueError(f'CSV ID alignment mismatch: {name}')
    return {'rows': count, 'columns': len(header),
            'id_order_verified': expected_order is not None}


def verify_bundle(path, role, manifest_path, bundle_checksums_path, helper_root=ROOT):
    path, manifest_path = Path(path), Path(manifest_path)
    if role not in {'consumer', 'evaluator'}:
        raise ValueError('Unknown bundle role')
    manifest = json.loads(manifest_path.read_text())
    expected_name = 'SOC-UNSW-v2-for-B.zip' if role == 'consumer' else 'SOC-UNSW-v2-evaluator-A.zip'
    expected = json.loads(Path(bundle_checksums_path).read_text())[expected_name]
    if path.stat().st_size != expected['size_bytes'] or file_hash(path) != expected['sha256']:
        raise ValueError('Bundle checksum/size mismatch: ' + expected_name)
    columns = manifest['feature_columns']
    if len(columns) != 43 or len(set(columns)) != 43 or FORBIDDEN.intersection(columns):
        raise ValueError('Invalid or leaking feature columns')
    csv_names = {f'{split}_{suffix}.csv' for split in ['train', 'validation', 'test']
                 for suffix in ['features', 'ids', 'metadata', 'ground_truth']}
    if set(manifest['artifacts']) != csv_names or manifest.get('dataset_version') != '2.0.0':
        raise ValueError('Expected canonical v2 manifest with twelve CSV artifacts')
    required_csv = csv_names - {'test_ground_truth.csv'} if role == 'consumer' else {'test_ground_truth.csv'}
    required = required_csv | {'split_manifest.json', 'README.txt'}
    if role == 'consumer':
        required |= set(HELPERS) | {'load_example.py', 'consumer_code/data/__init__.py'}
    checks = {}
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError('Duplicate ZIP entries')
        if any(PurePosixPath(n).is_absolute() or '..' in PurePosixPath(n).parts for n in names):
            raise ValueError('Unsafe ZIP entry path')
        if set(names) != required:
            raise ValueError('Unexpected/missing bundle members; check evaluator target separation')
        if hashlib.sha256(archive.read('split_manifest.json')).hexdigest() != file_hash(manifest_path):
            raise ValueError('Packaged manifest differs from the tracked manifest')
        for name in sorted(required_csv):
            with archive.open(name) as stream:
                digest = stream_hash(stream)
            if digest != manifest['artifacts'][name]['sha256']:
                raise ValueError('Artifact checksum mismatch: ' + name)
            split, suffix = name.removesuffix('.csv').split('_', 1)
            stats = manifest['splits'][split]
            if suffix == 'features':
                header, order = columns, None
            elif suffix == 'ids':
                header, order = ['record_id', 'source_file', 'source_row'], stats['id_order_sha256']
            elif suffix == 'metadata':
                header, order = manifest['metadata_columns'], stats['id_order_sha256']
            else:
                header, order = ['record_id', 'label', 'attack_cat'], stats['id_order_sha256']
            checks[name] = {'sha256': digest, **inspect_csv(archive, name, header, stats['rows'], order)}
        if role == 'consumer':
            if archive.read('consumer_code/data/__init__.py') != b'':
                raise ValueError('Expected an empty consumer package marker')
            for name, relative in HELPERS.items():
                if hashlib.sha256(archive.read(name)).hexdigest() != file_hash(Path(helper_root) / relative):
                    raise ValueError('Consumer helper differs from source: ' + name)
    return {'role': role, 'artifact': expected_name, 'status': 'pass',
            'sha256': expected['sha256'], 'size_bytes': path.stat().st_size,
            'manifest_sha256': file_hash(manifest_path), 'csv_checks': checks,
            'test_targets_in_consumer': False if role == 'consumer' else 'evaluator-only',
            'consumer_helpers_match_source': role == 'consumer',
            'limits': ['No extraction/training/raw source re-audit/group-overlap recomputation.',
                       'This checks delivery integrity, headers/counts and ID order, not model quality.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--consumer-bundle', type=Path, required=True)
    parser.add_argument('--evaluator-bundle', type=Path)
    parser.add_argument('--manifest', type=Path, default=ROOT / 'data/reports/unsw-nb15-dataset-v2/split_manifest.json')
    parser.add_argument('--bundle-checksums', type=Path, default=ROOT / 'data/reports/unsw-nb15-dataset-v2/bundle_checksums.json')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    results = [verify_bundle(args.consumer_bundle, 'consumer', args.manifest, args.bundle_checksums)]
    if args.evaluator_bundle:
        results.append(verify_bundle(args.evaluator_bundle, 'evaluator', args.manifest, args.bundle_checksums))
    report = {'task_id': 'v0.1.0-A', 'status': 'pass', 'bundles': results,
              'independent_review': 'pending', 'release_acceptance': False}
    text = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end='')


if __name__ == '__main__':
    main()
