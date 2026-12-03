"""Check versioned planning metadata. Product behavior requires separate tests/review."""
from pathlib import Path, PurePosixPath, PureWindowsPath
import argparse
import hashlib
import json
import re
from datetime import datetime

MEMBERS = set('ABCD')
CONTRACTS = {'Event', 'Prediction', 'Alert', 'BriefJob', 'BriefResult'}
PIN_REFERENCES = {
    'shared_policy_sha256': 'shared_policy',
    'ownership_sha256': 'ownership',
    'contract_catalog_sha256': 'contract_catalog',
    'documentation_sha256': 'documentation',
    'implementation_tasks_sha256': 'implementation_tasks',
}
CORE_RELEASE = {'code_commit_sha','spec_snapshot_commit','contract_schema_digest',
                'shared_policy_digest','environment_manifest','author','reviewer',
                'review_record','release_timestamp'}
ARTIFACTS = {'dataset_manifest_digest','model_bundle_digest','policy_digest',
             'prompt_digest','corpus_digest','index_digest'}
PROTOCOL_KEYS = {
    'dataset_files_and_checksums','split_protocol','feature_allowlist_and_units',
    'review_budget_K','batch_N','recall_target','fpr_max_alpha','recall_at_K_target',
    'playbook_and_query_versions','retrieval_k','hit_at_k_target','brief_pass_rate_target',
    'completion_target','brief_latency_target','load_and_hardware',
    'timeout_retry_and_api_budget','rubric_and_tolerance','user_sample_case_count_and_time_limit',
}
FINAL_GROUPS = {'OUTCOME','GUARDRAILS','SYSTEM_USER','ML','LLM'}


def absolute_or_native(value):
    """True when a metadata path is absolute or OS-specific on POSIX *or* Windows.

    Metadata paths are POSIX strings. Backslashes, drive letters (``C:``) and UNC
    shares are rejected so the same file validates identically on every OS.
    """
    windows = PureWindowsPath(value)
    return ('\\' in value or PurePosixPath(value).is_absolute()
            or bool(windows.drive) or windows.is_absolute())


def package_relative(value):
    """True for a non-empty POSIX package-relative path without '..' traversal."""
    return (isinstance(value, str) and bool(value) and not absolute_or_native(value)
            and '..' not in PurePosixPath(value).parts)


def validate(root, loader):
    root = Path(root).resolve()
    errors = []
    def check(ok, message):
        if not ok:
            errors.append(message)
        return bool(ok)
    def blank(value):
        return value is None or value == '' or value == {} or value == [] or (isinstance(value, str) and value.strip().lower() in {'tbd','todo','unknown','chưa chốt','chưa xác nhận'})
    def sha(value):
        return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None
    def commit(value):
        return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', value) is not None
    def resolve(base, relative, label):
        if not check(isinstance(relative, str) and bool(relative), f'{label}: missing path'):
            return None
        if not check(not absolute_or_native(relative), f'{label}: path must be relative POSIX {relative}'):
            return None
        p = (base / relative).resolve()
        if not check(p.is_relative_to(root) and p.is_file(), f'{label}: missing/outside-package file {relative}'):
            return None
        return p
    def read(path):
        if path is None:
            return {}
        value = loader(path)
        return value if check(isinstance(value, dict), f'{path}: expected mapping') else {}
    def evidence(record, label, expected_commit=None):
        if not check(isinstance(record, dict), f'{label}: expected evidence record'):
            return
        p = resolve(root, record.get('path'), label)
        digest = record.get('sha256')
        check(sha(digest), f'{label}: invalid SHA256')
        if p:
            check(hashlib.sha256(p.read_bytes()).hexdigest() == digest, f'{label}: evidence digest mismatch')
        check(commit(record.get('code_commit_sha')), f'{label}: invalid code commit')
        if expected_commit:
            check(record.get('code_commit_sha') == expected_commit, f'{label}: evidence from a different commit')

    index = read(resolve(root, 'versions.yaml', 'index'))
    entries = index.get('milestones', [])
    if not check(isinstance(entries, list) and bool(entries), 'Milestone list cannot be empty'):
        return errors
    previous = None
    previous_scope = set()
    seen = set()
    for item in entries:
        if not check(isinstance(item, dict), 'Invalid milestone entry'):
            continue
        version = item.get('version')
        if not check(isinstance(version, str) and re.fullmatch(r'v\d+\.\d+\.\d+', version), 'Invalid version'):
            continue
        check(version not in seen, f'{version}: duplicate milestone')
        seen.add(version)
        sp = resolve(root, item.get('spec'), version)
        if sp is None:
            continue
        spec = read(sp)
        check(spec.get('version') == version, f'{version}: spec version mismatch')
        check(spec.get('previous_milestone') == previous, f'{version}: broken milestone chain')
        previous = version
        state = spec.get('status')
        check(state in {'proposed','frozen','superseded'}, f'{version}: invalid spec status')
        check(item.get('status') == state, f'{version}: index/spec status mismatch')
        check(spec.get('actual_progress') in {'not_assessed','in_progress','complete'}, f'{version}: invalid progress')
        check(spec.get('target_week') == item.get('target_week'), f'{version}: week mismatch')
        paths = {key: resolve(sp.parent, spec.get(key), f'{version}:{key}')
                 for key in ['shared_policy','ownership','contract_catalog','documentation',
                             'implementation_tasks','release_record','decision_log']}
        expected_docs = resolve(root, item.get('docs'), version + ':index-docs')
        expected_release = resolve(root, item.get('release'), version + ':index-release')
        check(paths['documentation'] == expected_docs, f'{version}: documentation reference mismatch')
        check(paths['release_record'] == expected_release, f'{version}: release reference mismatch')
        policy = read(paths['shared_policy'])
        ownership = read(paths['ownership'])
        catalog = read(paths['contract_catalog'])
        decisions = read(paths['decision_log'])
        task_manifest = read(paths['implementation_tasks'])
        members = ownership.get('members', {})
        check(set(members) == MEMBERS, f'{version}: four owners required')
        owned_paths = []
        for owner, meta in members.items():
            for p in meta.get('paths', []):
                if check(package_relative(p), f'{version}: invalid owned path'):
                    owned_paths.append((owner, p.rstrip('/') + '/'))
        for i, (a, p) in enumerate(owned_paths):
            for b, q in owned_paths[i+1:]:
                check(a == b or not (p.startswith(q) or q.startswith(p)), f'{version}: overlapping owners {a}:{p}, {b}:{q}')
        check(set(catalog.get('contracts', {})) == CONTRACTS, f'{version}: five contract definitions required')
        scope = spec.get('requirements_in_scope', [])
        check(isinstance(scope, list) and previous_scope.issubset(set(scope)), f'{version}: cumulative FR removed')
        previous_scope = set(scope)
        # Stage requirements are independent of editable release_gate booleans.
        stage = int(version.split('.')[1]) if version.startswith('v0.') else 10
        if stage >= 4:
            check(set(scope) == {f'FR-{n:02d}' for n in range(1,11)}, f'{version}: full FR-01–10 required')
        implementations = spec.get('implementation', {})
        check(set(implementations) == MEMBERS, f'{version}: implementation owners incomplete')
        for owner, relative in implementations.items():
            resolve(sp.parent, relative, f'{version}:{owner} implementation')
        criteria = spec.get('acceptance', [])
        if not check(isinstance(criteria, list) and bool(criteria), f'{version}: acceptance cannot be empty'):
            criteria = []
        ids = [c.get('id') for c in criteria]
        check(all(isinstance(x,str) and x for x in ids) and len(ids) == len(set(ids)), f'{version}: duplicate/invalid criterion IDs')
        check({c.get('owner') for c in criteria} == MEMBERS, f'{version}: acceptance owners incomplete')
        check(version+'-INTEGRATION' in ids, f'{version}: integration gate required')
        if stage >= 5:
            check(all(version+'-'+g in ids for g in FINAL_GROUPS), f'{version}: five metric group gates required')
        for c in criteria:
            check(bool(c.get('criterion')), f'{version}: empty criterion')
            check('status' not in c and 'evidence' not in c, f'{version}: mutable results belong in release record')
        tasks = task_manifest.get('tasks', [])
        check(task_manifest.get('version') == version, f'{version}: task manifest version mismatch')
        check(len(tasks) == 4 and {t.get('owner') for t in tasks} == MEMBERS, f'{version}: four tasks required')
        for task in tasks:
            owner = task.get('owner')
            check(task.get('task_id') == version+'-'+str(owner), f'{version}: task ID mismatch')
            check(task.get('reviewer') in MEMBERS and task.get('reviewer') != owner, f'{version}: independent task reviewer required')
            check(task.get('owned_paths') == members.get(owner, {}).get('paths'), f'{version}: task ownership differs from shared ownership')
            check(bool(task.get('deliverables')) and bool(task.get('development_can_start_with')), f'{version}: deliverables/mock plan missing')
            check(set(task.get('acceptance_ids', [])) == {c['id'] for c in criteria if c.get('owner') == owner}, f'{version}: acceptance/task mismatch')
            check(task.get('status') in {'planned','in_progress','blocked','done'}, f'{version}: invalid task status')
            if task.get('status') != 'planned':
                check(bool(task.get('assignee')), f'{version}: active task needs named assignee')
            handoff_paths = task.get('handoff_paths', [])
            if check(isinstance(handoff_paths, list), f'{version}:{owner}: handoff_paths must be a list'):
                seen_handoffs = set()
                for relative in handoff_paths:
                    if not check(isinstance(relative, str) and bool(relative), f'{version}:{owner}: invalid handoff path'):
                        continue
                    if not check(package_relative(relative),
                                 f'{version}:{owner}: handoff path must be package-relative without traversal'):
                        continue
                    check(relative not in seen_handoffs, f'{version}:{owner}: duplicate handoff path')
                    seen_handoffs.add(relative)
                    resolve(root, relative, f'{version}:{owner}:handoff')
        gate = spec.get('release_gate', {})
        for key in ('peer_review_required','all_required_results_must_pass','evidence_commit_required'):
            check(gate.get(key) is True, f'{version}: mandatory gate disabled {key}')
        required_protocol = set(spec.get('required_protocol_keys', []))
        if stage >= 4:
            check(required_protocol == PROTOCOL_KEYS, f'{version}: benchmark protocol requirements removed')
        if state in {'frozen','superseded'}:
            pins = spec.get('freeze_pins', {})
            for pin, ref in PIN_REFERENCES.items():
                value = pins.get(pin)
                check(sha(value), f'{version}: missing/invalid freeze pin {pin}')
                if paths.get(ref):
                    check(value == hashlib.sha256(paths[ref].read_bytes()).hexdigest(), f'{version}: frozen reference changed {ref}')
            impl_pins = pins.get('implementation_documents_sha256', {})
            check(set(impl_pins) == MEMBERS, f'{version}: implementation pins incomplete')
            for owner, relative in implementations.items():
                p = resolve(sp.parent, relative, version+':implementation pin '+owner)
                value = impl_pins.get(owner)
                check(sha(value), f'{version}: missing implementation pin {owner}')
                if p:
                    check(value == hashlib.sha256(p.read_bytes()).hexdigest(), f'{version}: frozen implementation changed {owner}')
            for key in required_protocol:
                check(not blank(policy.get('unresolved', {}).get(key)), f'{version}: unresolved protocol {key}')
            check(catalog.get('status') == 'frozen_executable_schema', f'{version}: executable contracts not frozen')
            schema_files = catalog.get('schemas', {})
            check(set(schema_files) == CONTRACTS, f'{version}: executable schemas missing')
            for name, rec in schema_files.items():
                if not isinstance(rec, dict):
                    check(False, f'{version}:{name}: invalid schema record');continue
                p = resolve(paths['contract_catalog'].parent, rec.get('path'), version+':schema '+name)
                check(sha(rec.get('sha256')), f'{version}:{name}: invalid schema digest')
                if p:
                    check(rec.get('sha256') == hashlib.sha256(p.read_bytes()).hexdigest(), f'{version}:{name}: schema digest mismatch')
                    try:
                        obj = json.loads(p.read_text(encoding='utf-8'))
                        check(isinstance(obj,dict) and bool(obj), f'{version}:{name}: invalid schema object')
                    except (ValueError,UnicodeError):
                        check(False, f'{version}:{name}: schema must be JSON')
            reports = catalog.get('schema_fixture_test_evidence', [])
            check(bool(reports), f'{version}: schema/fixture test report missing')
            for rec in reports:
                evidence(rec, version+':schema tests')
        release = read(paths['release_record'])
        check(release.get('version') == version, f'{version}: release version mismatch')
        check(release.get('status') in {'not_released','released','withdrawn'}, f'{version}: invalid release status')
        if release.get('status') == 'released':
            check(state in {'frozen','superseded'}, f'{version}: release requires frozen spec')
            check(all(t.get('status') == 'done' and t.get('assignee') for t in tasks), f'{version}: tasks not done/assigned')
            for field in ('code_commit_sha','spec_snapshot_commit'):
                check(commit(release.get(field)), f'{version}: invalid {field}')
            check(release.get('author') in MEMBERS and release.get('reviewer') in MEMBERS and release.get('author') != release.get('reviewer'), f'{version}: independent release review required')
            for key in ('environment_manifest','review_record'):
                evidence(release.get(key), f'{version}:{key}', release.get('code_commit_sha'))
            stamp = release.get('release_timestamp')
            try:
                check(isinstance(stamp,str) and datetime.fromisoformat(stamp.replace('Z','+00:00')).utcoffset() is not None, f'{version}: timezone-aware timestamp required')
            except (ValueError,AttributeError):
                check(False, f'{version}: invalid release timestamp')
            for key in ('contract_schema_digest','shared_policy_digest'):
                check(sha(release.get(key)), f'{version}: mandatory digest {key}')
            check(release.get('contract_schema_digest') == spec.get('freeze_pins', {}).get('contract_catalog_sha256'), f'{version}: release/catalog pin mismatch')
            check(release.get('shared_policy_digest') == spec.get('freeze_pins', {}).get('shared_policy_sha256'), f'{version}: release/policy pin mismatch')
            allowed_na = ARTIFACTS if stage == 1 else ({'prompt_digest','corpus_digest','index_digest'} if stage == 2 else set())
            for key in ARTIFACTS:
                val = release.get(key)
                if isinstance(val, dict):
                    check(key in allowed_na and val.get('status') == 'not_applicable' and bool(val.get('reason')), f'{version}: illegal N/A {key}')
                else:
                    check(sha(val), f'{version}: artifact digest missing/invalid {key}')
            results = release.get('acceptance_results', [])
            result_ids = [x.get('id') for x in results]
            check(len(result_ids) == len(set(result_ids)) and set(result_ids) == set(ids), f'{version}: incomplete/duplicate/extra acceptance results')
            for result in results:
                check(result.get('status') == 'pass', f'{version}: criterion not passed {result.get("id")}')
                evidence(result.get('evidence'), f'{version}:{result.get("id")}', release.get('code_commit_sha'))
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    try:
        import yaml
    except ImportError:
        parser.error('Install tooling-requirements.txt first.')
    # Reject duplicate YAML mapping keys, which otherwise silently overwrite values.
    class UniqueLoader(yaml.SafeLoader):
        pass
    def unique_mapping(loader, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in result:
                raise ValueError(f'Duplicate YAML key {key}')
            result[key] = loader.construct_object(value_node, deep=deep)
        return result
    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)
    def load(path):
        return yaml.load(path.read_text(encoding='utf-8'), Loader=UniqueLoader)
    try:
        errors = validate(args.root, load)
    except (KeyError, TypeError, ValueError, AttributeError, OSError, yaml.YAMLError) as exc:
        errors = [f'Invalid metadata: {exc}']
    for error in errors:
        print('ERROR:', error)
    if errors:
        return 1
    print('Planning metadata valid. Product tests, benchmark quality, real Git identity and review remain separate checks.')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
