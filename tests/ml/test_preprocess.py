import unittest
import sys
import os
import pandas as pd

# Thêm thư mục gốc vào đường dẫn
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

from ml.preprocess import Preprocessor

class TestPreprocessor(unittest.TestCase):
    def setUp(self):
        self.preprocessor = Preprocessor()
        # Tạo dữ liệu giả (có cả cột cấm và cột hợp lệ)
        self.raw_data = pd.DataFrame({
            'srcip': ['192.168.1.1', '10.0.0.1'], # Cột cấm
            'sport': [80, 443],                    # Cột cấm
            'sbytes': [500, 1500],                 # Cột hợp lệ
            'label': [0, 1],                       # Cột cấm (Nhãn)
            'attack_cat': [None, 'Exploits']       # Cột cấm (Nhãn)
        })

    def test_transform_without_fit_raises_error(self):
        """Kiểm tra: Bắt buộc phải fit trước khi transform."""
        with self.assertRaises(ValueError):
            self.preprocessor.transform(self.raw_data)

    def test_forbidden_columns_are_dropped(self):
        """Kiểm tra: Các cột định danh và nhãn phải bị loại bỏ hoàn toàn."""
        # Chạy fit và transform
        self.preprocessor.fit(self.raw_data)
        processed_data = self.preprocessor.transform(self.raw_data)
        
        # Danh sách các cột bị cấm
        forbidden = ['srcip', 'dstip', 'sport', 'dsport', 'stime', 'ltime', 'label', 'attack_cat']
        
        # Đảm bảo không có cột cấm nào lọt vào được dữ liệu đã xử lý
        for col in forbidden:
            self.assertNotIn(col, processed_data.columns, f"Lỗi Data Leakage: Cột {col} chưa bị loại bỏ!")
            
        # Đảm bảo cột hợp lệ vẫn được giữ nguyên
        self.assertIn('sbytes', processed_data.columns)

if __name__ == '__main__':
    unittest.main()