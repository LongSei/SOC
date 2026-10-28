"""Entry cũ giữ tương thích tên file; thực tế chỉ đánh giá validation."""
from pathlib import Path
import sys

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml.evaluate import main

if __name__ == "__main__":
    main()
