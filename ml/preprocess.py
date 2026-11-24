import pandas as pd


class Preprocessor:
    # Giữ tương thích với pipeline và bundle lịch sử 37 features.
    LEGACY_FORBIDDEN_COLUMNS = (
        "srcip", "dstip", "sport", "dsport",
        "stime", "ltime", "label", "attack_cat"
    )

    # Canonical A v2: model nhận đủ 43 features.
    EVENT_43_FORBIDDEN_COLUMNS = (
        "srcip", "dstip", "stime", "ltime",
        "label", "attack_cat"
    )

    def __init__(self, forbidden_columns=None):
        if forbidden_columns is None:
            forbidden_columns = self.LEGACY_FORBIDDEN_COLUMNS

        self.forbidden_columns = list(forbidden_columns)
        self.is_fitted = False
        self.fill_values = {}

    def fit(self, df_train):
        allowed_cols = [
            col for col in df_train.columns
            if col not in self.forbidden_columns
        ]

        for col in allowed_cols:
            self.fill_values[col] = 0

        self.is_fitted = True
        return self

    def transform(self, df):
        if not self.is_fitted:
            raise ValueError(
                "Preprocessor must be fitted on training data first."
            )

        df_transformed = df.copy()

        cols_to_drop = [
            col for col in self.forbidden_columns
            if col in df_transformed.columns
        ]

        df_transformed = df_transformed.drop(
            columns=cols_to_drop
        )

        for col, fill_val in self.fill_values.items():
            if col in df_transformed.columns:
                df_transformed[col] = (
                    df_transformed[col].fillna(fill_val)
                )

        return df_transformed