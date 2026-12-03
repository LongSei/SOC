"""Synthetic metadata tests; no application code, network or PyYAML needed."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path, PureWindowsPath
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('validator', PACKAGE/'scripts/validate_specs.py')
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)

class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        template = json.loads((PACKAGE/'tests/metadata/template.json').read_text(encoding='utf-8'))
        self.data = template['metadata']
        for relative, text in template['files'].items():
            p=self.root/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf-8')
        self.sync()
    def tearDown(self):
        self.tmp.cleanup()
    def sync(self):
        for relative,obj in self.data.items():
            p=self.root/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf-8')
    def rel(self,p):
        # Metadata keys and paths are POSIX; str() would give backslashes on Windows.
        return p.relative_to(self.root).as_posix()
    def errors(self):
        self.sync()
        return validator.validate(self.root, lambda p: copy.deepcopy(self.data[self.rel(p)]))
    def base(self):return self.data['versions/v0.1.0/spec.yaml']
    def digest(self,p):return hashlib.sha256(p.read_bytes()).hexdigest()
    def evidence(self,name):
        p=self.root/'evidence'/name;p.parent.mkdir(exist_ok=True);p.write_text('{"synthetic_metadata_test":true}')
        return {'path':self.rel(p),'sha256':self.digest(p),'code_commit_sha':'a'*40}
    def release_first(self):
        s=self.base();s['status']='frozen';s['actual_progress']='complete'
        self.data['versions.yaml']['milestones'][0]['status']='frozen'
        catalog=self.data['contracts/v1/catalog.yaml'];catalog['status']='frozen_executable_schema';catalog['schemas']={}
        for name in validator.CONTRACTS:
            p=self.root/'contracts/v1'/f'{name}.json';p.write_text('{"type":"object"}')
            catalog['schemas'][name]={'path':p.name,'sha256':self.digest(p)}
        catalog['schema_fixture_test_evidence']=[self.evidence('schema-tests.json')]
        tasks=self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks']
        for t in tasks:t.update(status='done',assignee='Synthetic '+t['owner'])
        self.sync()
        for pin,ref in validator.PIN_REFERENCES.items():s['freeze_pins'][pin]=self.digest((self.root/'versions/v0.1.0'/s[ref]).resolve())
        s['freeze_pins']['implementation_documents_sha256']={o:self.digest(self.root/'versions/v0.1.0'/r) for o,r in s['implementation'].items()}
        r=self.data['versions/v0.1.0/release.yaml']
        r.update(status='released',code_commit_sha='a'*40,spec_snapshot_commit='b'*40,author='A',reviewer='B',release_timestamp='2026-10-15T12:00:00+07:00',environment_manifest=self.evidence('environment.json'),review_record=self.evidence('review.json'),shared_policy_digest=s['freeze_pins']['shared_policy_sha256'],contract_schema_digest=s['freeze_pins']['contract_catalog_sha256'])
        for field in validator.ARTIFACTS:r[field]={'status':'not_applicable','reason':'Synthetic fixture-only release'}
        r['acceptance_results']=[{'id':c['id'],'status':'pass','evidence':self.evidence(c['id']+'.json')} for c in s['acceptance']]
        return r
    def test_proposed_package(self):self.assertEqual(self.errors(),[])
    def test_synthetic_release_metadata(self):self.release_first();self.assertEqual(self.errors(),[])
    def test_empty_milestones(self):self.data['versions.yaml']['milestones']=[];self.assertTrue(self.errors())
    def test_missing_member(self):self.base()['implementation'].pop('A');self.assertTrue(self.errors())
    def test_empty_criteria(self):self.base()['acceptance']=[];self.assertTrue(self.errors())
    def test_overlap(self):self.data['shared/ownership.v1.yaml']['members']['D']['paths'].append('app/');self.assertTrue(self.errors())
    def test_outside_reference(self):self.base()['documentation']='../../../../escape.md';self.assertTrue(self.errors())
    def test_missing_metric_gate(self):self.data['versions/v0.5.0/spec.yaml']['acceptance']=[c for c in self.data['versions/v0.5.0/spec.yaml']['acceptance'] if not c['id'].endswith('-LLM')];self.assertTrue(self.errors())
    def test_removed_required_protocol(self):self.data['versions/v0.4.0/spec.yaml']['required_protocol_keys']=[];self.assertTrue(self.errors())
    def test_frozen_open_protocol(self):self.data['versions/v0.4.0/spec.yaml']['status']='frozen';self.assertTrue(self.errors())
    def test_mandatory_na(self):r=self.release_first();r['code_commit_sha']={'status':'not_applicable','reason':'skip'};self.assertTrue(self.errors())
    def test_same_reviewer(self):r=self.release_first();r['reviewer']='A';self.assertTrue(self.errors())
    def test_nonexistent_evidence(self):r=self.release_first();r['acceptance_results'][0]['evidence']['path']='missing.json';self.assertTrue(self.errors())
    def test_evidence_wrong_digest(self):r=self.release_first();r['review_record']['sha256']='0'*64;self.assertTrue(self.errors())
    def test_evidence_wrong_commit(self):r=self.release_first();r['review_record']['code_commit_sha']='b'*40;self.assertTrue(self.errors())
    def test_frozen_shared_changed(self):self.release_first();self.data['shared/policy.v1.yaml']['policy_version']='changed';self.assertTrue(self.errors())
    def test_frozen_implementation_changed(self):self.release_first();(self.root/'versions/v0.1.0/implementation/A.md').write_text('changed');self.assertTrue(self.errors())
    def test_duplicate_result(self):r=self.release_first();r['acceptance_results'].append(r['acceptance_results'][0]);self.assertTrue(self.errors())
    def test_fake_schema_status(self):self.release_first();self.data['contracts/v1/catalog.yaml']['schemas']={};self.assertTrue(self.errors())
    def test_incomplete_active_task(self):self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks'][0]['status']='in_progress';self.assertTrue(self.errors())

    def test_existing_handoff_path(self):
        path=self.root/'handoffs/v0.1.0/v0.1.0-A-data-audit.md'
        path.parent.mkdir(parents=True);path.write_text('Synthetic handoff; not runtime evidence.')
        self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks'][0]['handoff_paths']=[self.rel(path)]
        self.assertEqual(self.errors(),[])

    def test_handoff_paths_must_be_list(self):
        self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks'][0]['handoff_paths']='handoff.md'
        self.assertTrue(self.errors())

    def test_missing_handoff_path(self):
        self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks'][0]['handoff_paths']=['handoffs/missing.md']
        self.assertTrue(self.errors())

    def test_handoff_path_rejects_absolute_and_traversal(self):
        for relative in (str(self.root/'README.md'),self.root.as_posix()+'/README.md','../escape.md'):
            with self.subTest(path=relative):
                self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks'][0]['handoff_paths']=[relative]
                self.assertTrue(self.errors())

    def test_handoff_path_rejects_windows_forms(self):
        # These must fail on every OS, not only where the file happens to be missing.
        for relative in ('C:\\pkg\\README.md','C:/pkg/README.md','C:README.md','\\\\srv\\share\\README.md',
                         'docs\\START_HERE.md','docs\\..\\..\\escape.md'):
            with self.subTest(path=relative):
                self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks'][0]['handoff_paths']=[relative]
                self.assertTrue(self.errors())

    def test_evidence_rejects_windows_absolute(self):
        r=self.release_first();rec=r['review_record']
        rec['path']=str(PureWindowsPath('C:/')/rec['path']);self.assertTrue(self.errors())

    def test_reference_rejects_backslash(self):
        doc=self.base()['documentation'];self.assertEqual(self.errors(),[])
        self.base()['documentation']=doc.replace('/','\\') if '/' in doc else '.\\'+doc
        self.assertTrue(self.errors())

    def test_owned_path_rejects_windows_forms(self):
        for owned in ('C:\\app\\','app\\sub/'):
            with self.subTest(path=owned):
                paths=self.data['shared/ownership.v1.yaml']['members']['D']['paths'];paths.append(owned)
                try:self.assertTrue(self.errors())
                finally:paths.remove(owned)

    def test_metadata_paths_are_posix_helpers(self):
        for ok in ('handoffs/v0.4.0/a.md','app/'):
            self.assertTrue(validator.package_relative(ok),ok)
        for bad in ('/abs/a.md','C:\\a.md','C:a.md','\\\\srv\\s\\a.md','a\\b.md','../a.md','a/../../b.md','',None):
            self.assertFalse(validator.package_relative(bad),bad)

    def test_duplicate_handoff_paths(self):
        path=self.root/'handoff.md';path.write_text('Synthetic handoff.')
        self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks'][0]['handoff_paths']=['handoff.md','handoff.md']
        self.assertTrue(self.errors())

    def test_invalid_handoff_path_type(self):
        for relative in (None,{},''):
            with self.subTest(path=relative):
                self.data['versions/v0.1.0/implementation/tasks.yaml']['tasks'][0]['handoff_paths']=[relative]
                self.assertTrue(self.errors())

if __name__=='__main__':unittest.main(verbosity=2)
