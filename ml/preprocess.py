import pandas as pd

class Preprocessor:
    def __init__(self):
        # Các cột BẮT BUỘC bị loại bỏ theo Allowlist để chống Data Leakage
        self.forbidden_columns = [
            'srcip', 'dstip', 'sport', 'dsport', 'stime', 'ltime', 
            'label', 'attack_cat'
        ]
        self.is_fitted = False
        self.fill_values = {}

    def fit(self, df_train):
        """
        Chỉ học tham số từ tập Train. Ở mốc v0.1.0, ta tạo khung cơ bản
        để học giá trị điền khuyết (fill missing) bằng 0 hoặc median.
        """
        # Xác định các cột hợp lệ
        allowed_cols = [col for col in df_train.columns if col not in self.forbidden_columns]
        
        # Học tham số: Giả lập lưu giá trị 0 để điền cho dữ liệu missing
        for col in allowed_cols:
            self.fill_values[col] = 0
            
        self.is_fitted = True
        return self

    def transform(self, df):
        """
        Biến đổi dữ liệu (áp dụng cho cả Train, Val, Test và Serving).
        """
        if not self.is_fitted:
            raise ValueError("LỖI: Preprocessor phải được gọi fit() trên tập Train trước khi transform!")
            
        df_transformed = df.copy()
        
        # 1. Loại bỏ các cột gây rò rỉ dữ liệu
        cols_to_drop = [col for col in self.forbidden_columns if col in df_transformed.columns]
        df_transformed = df_transformed.drop(columns=cols_to_drop)
        
        # 2. Điền missing data dựa trên tham số đã học từ Train
        for col, fill_val in self.fill_values.items():
            if col in df_transformed.columns:
                df_transformed[col] = df_transformed[col].fillna(fill_val)
                
        return df_transformed