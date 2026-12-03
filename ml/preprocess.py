import math
import numbers
import pandas as pd


class Preprocessor:
    LEGACY_FORBIDDEN_COLUMNS = (
        "srcip", "dstip", "sport", "dsport",
        "stime", "ltime", "label", "attack_cat"
    )

    EVENT_43_FORBIDDEN_COLUMNS = (
        "srcip", "dstip", "stime", "ltime",
        "label", "attack_cat"
    )

    PORT_COLUMNS = {"sport", "dsport"}

    def __init__(self, forbidden_columns=None):
        if forbidden_columns is None:
            forbidden_columns = self.LEGACY_FORBIDDEN_COLUMNS

        self.forbidden_columns = list(forbidden_columns)
        self.is_fitted = False
        self.fill_values = {}
        self.input_columns = []
        self.feature_columns = []
        self.numeric_columns = []
        self.categorical_levels = {}
        self.categorical_missing_tokens = {}
        self.categorical_unknown_tokens = {}
        self.preprocessing_format_version = 2

    @staticmethod
    def normalize_port_value(value):
        # Missing th?t s? v?n l? missing; kh?ng nh?m v?i sentinel "-".
        try:
            if pd.isna(value):
                return float("nan")
        except (TypeError, ValueError):
            pass

        if isinstance(value, bool):
            return -1

        if isinstance(value, numbers.Integral):
            port = int(value)
        elif isinstance(value, numbers.Real):
            numeric = float(value)
            if not math.isfinite(numeric):
                return float("nan")
            port = int(numeric) if numeric.is_integer() else -1
        else:
            raw = str(value).strip()

            if not raw:
                return float("nan")
            if raw == "-":
                return -1

            try:
                port = (
                    int(raw, 16)
                    if raw.lower().startswith("0x")
                    else int(raw, 10)
                )
            except ValueError:
                return -1

        return port if 0 <= port <= 65535 else -1

    @classmethod
    def normalize_port_series(cls, series):
        return series.map(cls.normalize_port_value)

    @staticmethod
    def _coerce_numeric_series(series, column):
        boolean_mask = series.map(
            lambda value: (
                isinstance(value, bool) or type(value).__name__ == "bool_"
            )
        )
        if boolean_mask.any():
            raise ValueError(
                f"Boolean value supplied for numeric feature '{column}'"
            )

        try:
            numeric = pd.to_numeric(series, errors="coerce")
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Invalid values in numeric feature '{column}'"
            ) from exc

        invalid_mask = series.notna() & numeric.isna()
        if invalid_mask.any():
            examples = (
                series.loc[invalid_mask].astype(str).head(3).tolist()
            )
            raise ValueError(
                f"Invalid non-numeric values in numeric feature "
                f"'{column}': {examples}"
            )

        if pd.api.types.is_complex_dtype(numeric.dtype):
            raise ValueError(
                f"Complex values are not allowed in numeric feature '{column}'"
            )

        finite_mask = numeric.dropna().map(
            lambda value: math.isfinite(float(value))
        )
        if not finite_mask.all():
            raise ValueError(
                f"Non-finite values in numeric feature '{column}'"
            )

        return numeric

    @staticmethod
    def _reserved_token(base, existing):
        token = base
        while token in existing:
            token = "_" + token
        return token

    def fit(self, df_train):
        if not isinstance(df_train, pd.DataFrame):
            raise TypeError("Training input must be a pandas DataFrame")
        if df_train.columns.duplicated().any():
            raise ValueError("Training input contains duplicate columns")

        self.input_columns = list(df_train.columns)
        self.feature_columns = [
            col for col in self.input_columns
            if col not in self.forbidden_columns
        ]

        if not self.feature_columns:
            raise ValueError("No usable model features found in training data")

        self.fill_values = {}
        self.numeric_columns = []
        self.categorical_levels = {}
        self.categorical_missing_tokens = {}
        self.categorical_unknown_tokens = {}

        for col in self.feature_columns:
            series = df_train[col]

            if col in self.PORT_COLUMNS:
                series = self.normalize_port_series(series)

            is_categorical = (
                pd.api.types.is_object_dtype(series.dtype)
                or isinstance(series.dtype, pd.CategoricalDtype)
                or pd.api.types.is_string_dtype(series.dtype)
            )

            if is_categorical:
                observed = set(series.dropna().astype(str).tolist())

                missing_token = self._reserved_token(
                    "__SOC_MISSING__", observed
                )
                observed.add(missing_token)

                unknown_token = self._reserved_token(
                    "__SOC_UNKNOWN__", observed
                )

                categories = sorted(
                    value for value in observed
                    if value != missing_token
                )
                categories.extend([missing_token, unknown_token])

                self.categorical_levels[col] = categories
                self.categorical_missing_tokens[col] = missing_token
                self.categorical_unknown_tokens[col] = unknown_token
                self.fill_values[col] = missing_token
            else:
                numeric = self._coerce_numeric_series(series, col)
                median = numeric.median()
                fill_value = 0.0 if pd.isna(median) else float(median)

                self.fill_values[col] = fill_value
                self.numeric_columns.append(col)

        self.is_fitted = True
        return self

    def transform(self, df):
        if not getattr(self, "is_fitted", False):
            raise ValueError(
                "Preprocessor must be fitted on training data first."
            )
        if not isinstance(df, pd.DataFrame):
            raise TypeError("Transform input must be a pandas DataFrame")
        if df.columns.duplicated().any():
            raise ValueError("Transform input contains duplicate columns")

        result = df.copy()

        forbidden = [
            col for col in getattr(self, "forbidden_columns", [])
            if col in result.columns
        ]
        if forbidden:
            result = result.drop(columns=forbidden)

        fitted_columns = getattr(self, "feature_columns", [])
        if fitted_columns:
            missing = [
                col for col in fitted_columns
                if col not in result.columns
            ]
            if missing:
                raise ValueError(
                    "Missing input features: " + ", ".join(missing)
                )
            result = result.loc[:, fitted_columns].copy()

        categorical_levels = getattr(self, "categorical_levels", {})
        numeric_columns = getattr(self, "numeric_columns", [])

        for col, fill_value in self.fill_values.items():
            if col not in result.columns:
                continue

            if col in self.PORT_COLUMNS:
                result[col] = self.normalize_port_series(result[col])

            if col in categorical_levels:
                missing_token = self.categorical_missing_tokens[col]
                unknown_token = self.categorical_unknown_tokens[col]
                categories = categorical_levels[col]

                values = result[col].astype("string")
                values = values.fillna(missing_token).astype(str)

                allowed = set(categories)
                values = values.where(values.isin(allowed), unknown_token)

                result[col] = pd.Series(
                    pd.Categorical(values, categories=categories),
                    index=result.index,
                )

            elif col in numeric_columns:
                numeric = self._coerce_numeric_series(result[col], col)
                result[col] = numeric.fillna(float(fill_value))

            else:
                # Compatibility path for old serialized preprocessors.
                series = result[col].astype(object)
                missing_mask = series.isna()
                if missing_mask.any():
                    series.loc[missing_mask] = fill_value
                result[col] = series.infer_objects(copy=False)

        return result
