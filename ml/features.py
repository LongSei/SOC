import pandas as pd


def transform_for_model(preprocessor, frame, feature_columns=None):
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("Model input must be a pandas DataFrame")

    clean = preprocessor.transform(frame)

    if feature_columns is None:
        fitted_columns = getattr(preprocessor, "feature_columns", None)
        if fitted_columns:
            feature_columns = fitted_columns

    if feature_columns is not None:
        columns = list(feature_columns)
        if len(columns) != len(set(columns)):
            raise ValueError("Model feature list contains duplicates")

        missing = [name for name in columns if name not in clean.columns]
        if missing:
            raise ValueError("Missing model features: " + ", ".join(missing))

        clean = clean.loc[:, columns].copy()

    # Bundle m?i ?? c? CategoricalDtype v?i vocabulary c? ??nh t? Train.
    # Ch? chuy?n object/string c?a bundle c?, kh?ng t?o l?i category vocabulary.
    for name in clean.select_dtypes(include=["object", "string"]).columns:
        clean[name] = clean[name].astype("category")

    return clean
