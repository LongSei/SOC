from pathlib import Path
import shutil

import pytest

from ml.adapter import PredictionAdapter


def test_changed_bundle_metadata_fails_checksum_before_deserialization(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[2] / 'ml/bundle'
    for name in ['model.joblib', 'preprocessor.joblib', 'metadata.json', 'manifest.json']:
        shutil.copy2(source / name, tmp_path / name)
    with (tmp_path / 'metadata.json').open('a') as handle:
        handle.write('\n')
    def unexpected_load(*args, **kwargs):
        pytest.fail('joblib.load must not run after checksum mismatch')
    monkeypatch.setattr('ml.adapter.joblib.load', unexpected_load)
    with pytest.raises(ValueError, match='Bundle checksum mismatch: metadata.json'):
        PredictionAdapter(tmp_path)
