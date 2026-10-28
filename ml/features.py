"""Transform dùng chung; không fit hoặc thay đổi preprocessing đã lưu."""
import pandas as pd


def transform_for_model(preprocessor, frame, feature_columns=None):
    clean = preprocessor.transform(frame)
    if feature_columns is not None:
        columns = list(feature_columns)
        missing = [name for name in columns if name not in clean.columns]
        if missing:
            raise ValueError("Missing model features: " + ", ".join(missing))
        # Event A có thể có thêm features hợp lệ mà model này không sử dụng.
        clean = clean.loc[:, columns].copy()
    # 'str' bị pandas 2.3 từ chối; 'string' hỗ trợ StringDtype cùng object/category.
    for name in clean.select_dtypes(include=["object", "category", "string"]).columns:
        clean[name] = clean[name].astype("category")
    return clean
