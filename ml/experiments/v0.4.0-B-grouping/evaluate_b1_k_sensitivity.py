from __future__ import annotations
import argparse, gc, hashlib, json, sys
from pathlib import Path
import numpy as np
import pandas as pd


def sha(p):
    h = hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def sha_lf(p):
    return hashlib.sha256(Path(p).read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def manifest_check(root, manifest, name):
    p = root / name
    if not p.is_file():
        raise FileNotFoundError(p)
    expected = manifest.get('artifacts', {}).get(name, {}).get('sha256')
    raw, lf = sha(p), sha_lf(p)
    if expected and expected not in (raw, lf):
        raise ValueError(f'Checksum mismatch {name}: expected={expected}; raw={raw}; LF={lf}')
    return {'file': name, 'expected_sha256': expected, 'raw_sha256': raw,
            'lf_normalized_sha256': lf, 'check': 'pass' if expected else 'not_in_manifest'}


def pct(n, d):
    return None if not d else 100.0 * n / d


def make_batches(df, mode, batch_size, threshold):
    if mode == 'chronological':
        x = df.sort_values(['stime', 'record_id'], kind='mergesort')
    elif mode == 'random_seed42':
        x = df.iloc[np.random.RandomState(42).permutation(len(df))]
    else:
        raise ValueError(mode)
    x = x.reset_index(drop=True).copy()
    x['batch_id'] = np.arange(len(x), dtype=np.int64) // batch_size
    x['is_alert'] = x.score.to_numpy(float) >= threshold
    x['group_id'] = x.groupby(['batch_id', 'strict_group_code'], sort=False,
                              dropna=False, observed=True).ngroup().astype(np.int64)
    return x


def evaluate(x, ks, threshold, model, seed, split, batching):
    rep = (x.sort_values(['score', 'record_id'], ascending=[False, True], kind='mergesort')
             .drop_duplicates('group_id').set_index('group_id')[['score', 'record_id', 'label']]
             .rename(columns={'score':'rep_score', 'record_id':'rep_record_id', 'label':'rep_label'}))
    groups = x.groupby('group_id', sort=False, observed=True).agg(
        batch_id=('batch_id','first'), alert_rows=('is_alert','sum'),
        attack_rows=('label','sum'), seen_in_train=('seen_in_train','first')).join(rep)
    elig = groups.loc[groups.alert_rows > 0].reset_index()
    elig = elig.sort_values(['batch_id','rep_score','rep_record_id'],
                            ascending=[True,False,True], kind='mergesort')
    elig['rank'] = elig.groupby('batch_id', sort=False).cumcount() + 1
    alerts_by_batch = x.groupby('batch_id').is_alert.sum()
    total_alerts = int(x.is_alert.sum())
    all_attack = x.label.to_numpy() == 1
    fn_mask = all_attack & (x.score.to_numpy(float) < threshold)
    runs, cohorts, batches, categories = [], [], [], []

    for k in ks:
        chosen = elig.loc[elig['rank'] <= k]
        chosen_ids = chosen.group_id.to_numpy(np.int64)
        bad = chosen.loc[(chosen.rep_label == 0) & (chosen.attack_rows > 0)]
        bad_ids = bad.group_id.to_numpy(np.int64)
        viewed = x.group_id.isin(chosen_ids).to_numpy()
        mis = x.group_id.isin(bad_ids).to_numpy() & all_attack
        view_attack = viewed & all_attack
        raw = int(sum(min(k, int(v)) for v in alerts_by_batch.tolist()))
        covered = int(chosen.alert_rows.sum())
        gain = None if total_alerts == 0 else 100.0 * (covered - raw) / total_alerts
        runs.append(dict(partition=split, batching=batching, model=model, seed=seed, K=k,
            events=len(x), batches=x.batch_id.nunique(), attack_support=int(all_attack.sum()),
            total_alerts=total_alerts, alert_groups=len(elig), selected_groups=len(chosen),
            raw_topK_alert_rows=raw, selected_alert_rows_covered=covered,
            coverage_gain_pp=gain, selected_groups_with_benign_rep=int((chosen.rep_label==0).sum()),
            misdisposed_attack_groups=len(bad), attack_rows_in_viewed_groups=int(view_attack.sum()),
            misdisposed_attack_count=int(mis.sum()),
            misdisposed_rate_all_attack_pct=pct(int(mis.sum()),int(all_attack.sum())),
            misdisposed_rate_viewed_attack_pct=pct(int(mis.sum()),int(view_attack.sum())),
            model_fn_count=int(fn_mask.sum()), model_fn_rate_all_attack_pct=pct(int(fn_mask.sum()),int(all_attack.sum())),
            queue_experiment_executed=False))

        for cohort in ('all','seen_in_train','unseen_in_train'):
            if cohort == 'all':
                cm = np.ones(len(x), dtype=bool)
                gm = np.ones(len(chosen), dtype=bool)
                bm = np.ones(len(bad), dtype=bool)
            elif cohort == 'seen_in_train':
                cm = x.seen_in_train.to_numpy(bool)
                gm = chosen.seen_in_train.to_numpy(bool)
                bm = bad.seen_in_train.to_numpy(bool)
            else:
                cm = ~x.seen_in_train.to_numpy(bool)
                gm = ~chosen.seen_in_train.to_numpy(bool)
                bm = ~bad.seen_in_train.to_numpy(bool)
            ca = all_attack & cm
            cv = view_attack & cm
            cd = mis & cm
            cf = fn_mask & cm
            cohorts.append(dict(partition=split,batching=batching,model=model,seed=seed,K=k,cohort=cohort,
                attack_support=int(ca.sum()),viewed_attack_rows=int(cv.sum()),misdisposed_attack_count=int(cd.sum()),
                misdisposed_rate_all_attack_pct=pct(int(cd.sum()),int(ca.sum())),
                misdisposed_rate_viewed_attack_pct=pct(int(cd.sum()),int(cv.sum())),
                misdisposed_attack_groups=int(bm.sum()),
                viewed_groups_with_attack=int((chosen.loc[gm,'attack_rows']>0).sum()),
                model_fn_count=int(cf.sum()),model_fn_rate_all_attack_pct=pct(int(cf.sum()),int(ca.sum()))))

        mis_rows = x.loc[mis & all_attack, ['attack_cat','seen_in_train']]
        for cohort in ('all','seen_in_train','unseen_in_train'):
            if cohort == 'all':
                support_rows, disposed_rows = x.loc[all_attack], mis_rows
            elif cohort == 'seen_in_train':
                support_rows = x.loc[all_attack & x.seen_in_train.to_numpy(bool)]
                disposed_rows = mis_rows.loc[mis_rows.seen_in_train]
            else:
                support_rows = x.loc[all_attack & ~x.seen_in_train.to_numpy(bool)]
                disposed_rows = mis_rows.loc[~mis_rows.seen_in_train]
            support_by_cat = support_rows.groupby('attack_cat').size()
            disposed_by_cat = disposed_rows.groupby('attack_cat').size()
            for cat in sorted(set(support_by_cat.index.astype(str)) | set(disposed_by_cat.index.astype(str))):
                support = int(support_by_cat.get(cat, 0))
                disposed = int(disposed_by_cat.get(cat, 0))
                categories.append(dict(partition=split,batching=batching,model=model,seed=seed,K=k,
                    cohort=cohort,attack_cat=cat,attack_support=support,
                    misdisposed_attack_count=disposed,misdisposed_rate_pct=pct(disposed,support)))

        for b in alerts_by_batch.index:
            xb = x.loc[x.batch_id == b]
            eb = elig.loc[elig.batch_id == b]
            cb = chosen.loc[chosen.batch_id == b]
            bb = cb.loc[(cb.rep_label == 0) & (cb.attack_rows > 0)]
            badb = bb.group_id.to_numpy(np.int64)
            mb = xb[xb.group_id.isin(badb) & (xb.label == 1)]
            al = int(xb.is_alert.sum())
            cov = int(cb.alert_rows.sum())
            batches.append(dict(partition=split,batching=batching,model=model,seed=seed,K=k,batch_id=int(b),
                batch_events=len(xb),attack_support=int((xb.label==1).sum()),
                model_fn_count=int(((xb.label==1)&(xb.score<threshold)).sum()),total_alerts=al,
                alert_groups=len(eb),selected_groups=len(cb),raw_topK_alert_rows=min(k,al),
                selected_alert_rows_covered=cov,coverage_gain_rows=cov-min(k,al),
                misdisposed_attack_count=len(mb),misdisposed_seen_in_train=int(mb.seen_in_train.sum()) if len(mb) else 0,
                misdisposed_unseen_in_train=int((~mb.seen_in_train).sum()) if len(mb) else 0))
    diagnostics = dict(batches=int(x.batch_id.nunique()),alert_groups=len(elig),
        multi_alert_groups=int((elig.alert_rows>1).sum()),
        alert_rows_in_multi_alert_groups=int(elig.loc[elig.alert_rows>1,'alert_rows'].sum()))
    return runs, cohorts, batches, categories, diagnostics


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--source-root', required=True, type=Path,
                    help='Workspace containing canonical data and six score CSVs')
    ap.add_argument('--output-dir', type=Path, default=None,
                    help='New result directory; existing directories are never overwritten')
    args = ap.parse_args()

    repo = Path(__file__).resolve().parents[3]
    src = args.source_root.resolve()
    data = src / 'data/processed/unsw-dataset-v2'
    scores_root = src / 'ml/reports/v0.4.0-B-error-analysis-fixed/validation/scores'
    prereg_path = repo / 'ml/experiments/v0.4.0-B-grouping.prereg.json'
    eligibility_path = repo / 'ml/experiments/v0.4.0-B-grouping/eligibility/alert-queue-eligibility.v1.json'
    for p in (prereg_path, eligibility_path, data/'split_manifest.json'):
        if not p.is_file():
            raise FileNotFoundError(p)

    prereg = json.loads(prereg_path.read_text(encoding='utf-8-sig'))
    elig_old = json.loads(eligibility_path.read_text(encoding='utf-8-sig'))
    manifest = json.loads((data/'split_manifest.json').read_text(encoding='utf-8-sig'))
    split_rule = prereg.get('validation_design',{}).get('hash_split_mapping',{})
    formula = "int(sha256(record_id.encode('utf-8')).hexdigest(), 16) % 2"
    if split_rule.get('formula') != formula or split_rule.get('even') != 'V_A' or split_rule.get('odd') != 'V_B':
        raise ValueError('V_A/V_B mapping is not frozen exactly as preregistered')

    threshold = float(prereg.get('scoring',{}).get('primary_threshold',elig_old.get('threshold',0.85)))
    batch_size = int(prereg.get('batching',{}).get('batch_size_N',10000))
    if batch_size != 10000:
        raise ValueError(f'Unexpected batch size: {batch_size}')
    declared = prereg.get('eligibility_diagnostic',{}).get('K_sensitivity',{}).get('values',[25,100,200])
    ks = sorted(set([int(prereg.get('DEC04_locked',{}).get('K',50))] + [int(k) for k in declared]))
    if ks != [25,50,100,200]:
        raise ValueError(f'Unexpected K values: {ks}')

    # The reviewed strict-key definition is already frozen in the PR preregistration
    # and mirrored in the eligibility report. Do not require a duplicate protocol
    # file in the separate data workspace.
    grouping = prereg.get('grouping', {})
    if grouping.get('primary_key') != 'strict':
        raise ValueError('Preregistration primary grouping key is not strict')
    strict_cfg = grouping.get('keys', {}).get('strict')
    if not isinstance(strict_cfg, dict):
        raise ValueError('Missing grouping.keys.strict in preregistration')
    strict_drop = strict_cfg.get('drop_features', strict_cfg.get('drop', []))
    if not isinstance(strict_drop, list) or not strict_drop:
        raise ValueError('Invalid strict drop_features in preregistration')
    if set(strict_drop) != {'sport','stcpb','dtcpb'}:
        raise ValueError(f'Strict key definition differs from reviewed protocol: {strict_drop}')
    eligibility_drop = elig_old.get('strict_drop_features')
    if eligibility_drop is not None and set(eligibility_drop) != set(strict_drop):
        raise ValueError('Preregistration and eligibility strict-key definitions disagree')
    strict_definition = {'key': 'strict', 'drop_features': sorted(strict_drop)}
    strict_definition_sha256 = hashlib.sha256(
        json.dumps(strict_definition, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()
    feature_cols = manifest.get('feature_columns',[])
    if len(feature_cols) != 43:
        raise ValueError(f'Expected 43 features, got {len(feature_cols)}')
    strict_cols = [c for c in feature_cols if c not in set(strict_drop)]
    if len(strict_cols) != 40:
        raise ValueError(f'Expected 40 strict-key features, got {len(strict_cols)}')

    data_hashes = [manifest_check(data,manifest,n) for n in (
        'train_features.csv','validation_features.csv','validation_ids.csv',
        'validation_ground_truth.csv','validation_metadata.csv')]

    print('[1/4] Loading strict features from train + validation only...',flush=True)
    tr = pd.read_csv(data/'train_features.csv',usecols=strict_cols,keep_default_na=False,
                     na_values=[''],float_precision='round_trip')[strict_cols]
    vf = pd.read_csv(data/'validation_features.csv',usecols=strict_cols,keep_default_na=False,
                     na_values=[''],float_precision='round_trip')[strict_cols]
    ntr = len(tr)
    ids = pd.read_csv(data/'validation_ids.csv',dtype={'record_id':'string'},keep_default_na=False)
    truth = pd.read_csv(data/'validation_ground_truth.csv',dtype={'record_id':'string'},keep_default_na=False)
    meta = pd.read_csv(data/'validation_metadata.csv',dtype={'record_id':'string'},keep_default_na=False)
    rid = ids.record_id.astype(str).to_numpy()
    if len(set(rid)) != len(rid):
        raise ValueError('Duplicate validation record_id')
    if not truth.record_id.astype(str).equals(ids.record_id.astype(str)):
        raise ValueError('Ground-truth IDs/order differ from validation_ids')
    if not meta.record_id.astype(str).equals(ids.record_id.astype(str)):
        raise ValueError('Metadata IDs/order differ from validation_ids')
    if len(vf) != len(rid):
        raise ValueError('Validation feature row count differs from IDs')
    labels = pd.to_numeric(truth.label,errors='raise').to_numpy(np.int8)
    if not np.isin(labels,[0,1]).all():
        raise ValueError('Non-binary validation labels')
    cats = truth.attack_cat.astype(str).to_numpy()
    stime = pd.to_numeric(meta.stime,errors='raise').to_numpy(np.int64)

    print('[2/4] Computing exact strict group IDs and train-seen cohort...',flush=True)
    both = pd.concat([tr,vf],ignore_index=True,copy=False)
    all_codes = both.groupby(strict_cols,sort=False,dropna=False,observed=True).ngroup().to_numpy(np.int64)
    train_codes, val_codes = all_codes[:ntr], all_codes[ntr:]
    seen_codes = np.unique(train_codes)
    seen = np.isin(val_codes,seen_codes)
    train_group_count = int(len(seen_codes))
    del tr,vf,both,all_codes,train_codes,seen_codes
    gc.collect()

    parity = np.fromiter((int(hashlib.sha256(x.encode('utf-8')).hexdigest(),16)%2 for x in rid),
                         dtype=np.uint8,count=len(rid))
    base = pd.DataFrame({'record_id':rid,'label':labels,'attack_cat':cats,'stime':stime,
                         'strict_group_code':val_codes,'seen_in_train':seen,
                         'partition':np.where(parity==0,'V_A','V_B')})
    part_counts = {str(k):int(v) for k,v in base.partition.value_counts().items()}
    if set(part_counts) != {'V_A','V_B'}:
        raise ValueError(f'Invalid partition counts: {part_counts}')

    expected_scores = elig_old.get('score_provenance',{}).get('score_exports_sha256',{})
    if not expected_scores:
        raise ValueError('No frozen score hashes in eligibility report')
    score_hashes = {}
    all_runs, all_cohorts, all_batches, all_categories = [],[],[],[]
    full_repro = None

    print('[3/4] Verifying six score exports and reproducing old baseline-42 result...',flush=True)
    for model in ('baseline','candidate'):
        for seed in (42,43,44):
            key = f'{model}-seed-{seed}'
            sp = scores_root/model/f'seed-{seed}.csv'
            if not sp.is_file():
                raise FileNotFoundError(sp)
            actual_hash = sha(sp)
            if actual_hash != expected_scores.get(key):
                raise ValueError(f'Score SHA mismatch {key}: expected={expected_scores.get(key)}, actual={actual_hash}')
            score_hashes[key] = actual_hash
            sd = pd.read_csv(sp,dtype={'record_id':'string'},keep_default_na=False)
            if len(sd) != len(rid) or not sd.record_id.astype(str).equals(ids.record_id.astype(str)):
                raise ValueError(f'Score ID/order mismatch for {key}')
            sv = pd.to_numeric(sd.score,errors='raise').to_numpy(float)
            if not np.isfinite(sv).all() or ((sv<0)|(sv>1)).any():
                raise ValueError(f'Invalid scores in {key}')
            scored = base.copy()
            scored['score'] = sv

            if key == 'baseline-seed-42':
                full = make_batches(scored,'chronological',batch_size,threshold)
                _,_,_,_,diag = evaluate(full,[50],threshold,model,seed,'FULL_VALIDATION_REPRODUCTION','chronological')
                rep = (full.sort_values(['score','record_id'],ascending=[False,True],kind='mergesort')
                       .drop_duplicates('group_id').set_index('group_id')[['score','record_id','label']]
                       .rename(columns={'score':'rep_score','record_id':'rep_record_id','label':'rep_label'}))
                gg = full.groupby('group_id',sort=False,observed=True).agg(
                    batch_id=('batch_id','first'),alert_rows=('is_alert','sum')).join(rep)
                eg = gg.loc[gg.alert_rows>0].reset_index().sort_values(
                    ['batch_id','rep_score','rep_record_id'],ascending=[True,False,True],kind='mergesort')
                eg['rank'] = eg.groupby('batch_id',sort=False).cumcount()+1
                ch = eg.loc[eg['rank']<=50]
                raw50 = int(sum(min(50,int(v)) for v in full.groupby('batch_id').is_alert.sum().tolist()))
                covered50 = int(ch.alert_rows.sum())
                actual = {'batches':int(full.batch_id.nunique()),'total_alerts':int(full.is_alert.sum()),
                    'strict_groups_within_batches':int(len(eg)),'raw_top50_alerts_covered':raw50,
                    'score_ranked_group_top50_covered':covered50,
                    'score_ranked_coverage_gain_pp':100.0*(covered50-raw50)/int(full.is_alert.sum()),
                    'multi_row_groups':int((eg.alert_rows>1).sum()),
                    'alert_rows_in_multi_groups':int(eg.loc[eg.alert_rows>1,'alert_rows'].sum()),
                    'batches_with_more_than_50_groups':int((eg.groupby('batch_id').size()>50).sum())}
                old = next(z for z in elig_old['partitions']['chronological']['results']
                           if z['model']=='baseline' and int(z['seed'])==42)
                check_keys = ('batches','total_alerts','strict_groups_within_batches','raw_top50_alerts_covered',
                    'score_ranked_group_top50_covered','multi_row_groups','alert_rows_in_multi_groups',
                    'batches_with_more_than_50_groups')
                mismatches = {k:{'expected':int(old[k]),'actual':actual[k]} for k in check_keys if int(old[k])!=actual[k]}
                if abs(actual['score_ranked_coverage_gain_pp']-float(old['score_ranked_coverage_gain_pp']))>0.00005:
                    mismatches['score_ranked_coverage_gain_pp']={'expected':float(old['score_ranked_coverage_gain_pp']),
                                                                'actual':actual['score_ranked_coverage_gain_pp']}
                full_repro = {'status':'pass' if not mismatches else 'fail','expected':{k:old[k] for k in check_keys+('score_ranked_coverage_gain_pp',)},
                    'actual':actual,'diagnostics':diag,'mismatches':mismatches,
                    'note':'Reproduction check only; not used to select parameters.'}
                if mismatches:
                    print(json.dumps(full_repro,indent=2),file=sys.stderr)
                    raise RuntimeError('Prior full-validation metric reproduction failed; stop before V_A/V_B analysis.')
                print('FULL-VALIDATION REPRODUCTION PASS:',json.dumps(actual,sort_keys=True),flush=True)
                del full,rep,gg,eg,ch
                gc.collect()

            print('  ',key,flush=True)
            for split in ('V_A','V_B'):
                sub = scored.loc[scored.partition==split].copy()
                for mode in ('chronological','random_seed42'):
                    x = make_batches(sub,mode,batch_size,threshold)
                    rr,cc,bb,cat,_ = evaluate(x,ks,threshold,model,seed,split,mode)
                    all_runs.extend(rr); all_cohorts.extend(cc); all_batches.extend(bb); all_categories.extend(cat)
                    del x
                del sub
            del sd,scored,sv
            gc.collect()

    if full_repro is None or full_repro['status']!='pass':
        raise RuntimeError('Full-validation reproduction did not pass')

    out = args.output_dir or (repo/'ml/experiments/v0.4.0-B-grouping/k-sensitivity-v1')
    out = out.resolve()
    if out.exists():
        raise FileExistsError(f'Refusing to overwrite existing directory: {out}')
    out.mkdir(parents=True)
    pd.DataFrame(all_runs).to_csv(out/'run-summary.csv',index=False,encoding='utf-8')
    pd.DataFrame(all_cohorts).to_csv(out/'cohort-metrics.csv',index=False,encoding='utf-8')
    pd.DataFrame(all_batches).to_csv(out/'batch-detail.csv',index=False,encoding='utf-8')
    pd.DataFrame(all_categories).to_csv(out/'attack-category-detail.csv',index=False,encoding='utf-8')
    (out/'full-validation-reproduction.json').write_text(json.dumps(full_repro,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    result_manifest = {
        'status':'completed_offline_validation_diagnostics','source_root':str(src),
        'dataset_version':manifest.get('dataset_version'),'dataset_manifest_sha256_raw':sha(data/'split_manifest.json'),
        'dataset_manifest_sha256_lf_normalized':sha_lf(data/'split_manifest.json'),
        'preregistration_sha256':sha(prereg_path),'eligibility_reference_sha256':sha(eligibility_path),
        'strict_group_definition_source':'preregistration grouping.keys.strict.drop_features, cross-checked against eligibility strict_drop_features',
        'strict_group_definition':strict_definition,'strict_group_definition_sha256':strict_definition_sha256,
        'data_files_accessed':data_hashes,
        'score_file_sha256':score_hashes,'score_source_commit':elig_old.get('score_provenance',{}).get('score_source_commit'),
        'experiment_run_id':elig_old.get('score_provenance',{}).get('experiment_run_id'),
        'validation_rows':len(base),'validation_partition_counts':part_counts,'hash_split':split_rule,
        'train_strict_group_count':train_group_count,'validation_rows_seen_in_train':int(seen.sum()),
        'threshold':threshold,'batch_size_N':batch_size,'K_values':ks,
        'strict_drop_features':sorted(strict_drop),'strict_feature_count':len(strict_cols),
        'batching_modes':{'chronological':['stime ascending','record_id ascending'],
                          'random_seed42':'numpy RandomState(42).permutation within each hash subset'},
        'misdisposed_attack_definition':'Attack rows inside a selected top-K viewed group whose selected representative has ground-truth label Benign (0); count all Attack rows in that group regardless of their own score.',
        'model_fn_definition':'Attack rows whose own score is below threshold; reported separately, never used as a proxy for MisdisposedAttack.',
        'misdisposed_rate_denominators':{'all_attack':'MisdisposedAttack / all Attack rows in cohort',
            'viewed_attack':'MisdisposedAttack / Attack rows inside selected viewed groups in cohort'},
        'full_validation_reproduction':full_repro,'final_test_labels_or_scores_read':False,
        'final_test_features_read':False,'queue_experiment_executed':False,'queue_experiment_authorized':False,
        'outputs':['run-summary.csv','cohort-metrics.csv','batch-detail.csv','attack-category-detail.csv','full-validation-reproduction.json']}
    result_manifest['script_sha256'] = sha(Path(__file__).resolve())
    (out/'run-manifest.json').write_text(json.dumps(result_manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('\nB-1 SENSITIVITY COMPLETE')
    print('Output:',out)
    print('Run summary rows:',len(all_runs),'Cohort rows:',len(all_cohorts),'Batch rows:',len(all_batches),'Category rows:',len(all_categories))
    print('V_A/V_B counts:',part_counts,'K:',ks)
    print('Final Test accessed: False; queue experiment executed: False')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as e:
        print('ERROR:',e,file=sys.stderr)
        raise
