import pandas as pd
import pytest

from ml.features import transform_for_model
from ml.preprocess import Preprocessor


def test_string_extension_dtype_and_ordered_projection():
    frame = pd.DataFrame({'proto': pd.Series(['tcp', 'udp'], dtype='string'),
                          'sbytes': [100, 200], 'sport': [80, 443], 'unused': [1, 2]})
    prep = Preprocessor().fit(frame)
    result = transform_for_model(prep, frame, ['sbytes', 'proto'])
    assert list(result.columns) == ['sbytes', 'proto']
    assert isinstance(result.proto.dtype, pd.CategoricalDtype)
    assert result.sbytes.tolist() == [100, 200]
    assert str(frame.proto.dtype) == 'string'  # caller không bị sửa


def test_required_model_feature_is_not_silently_created():
    frame = pd.DataFrame({'sbytes': [1]})
    with pytest.raises(ValueError, match='Missing model features: dur'):
        transform_for_model(Preprocessor().fit(frame), frame, ['sbytes', 'dur'])
