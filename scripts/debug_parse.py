"""本地复现 /parse 500：调用 ParsePipeline.run() 打印完整 traceback。"""
import sys
import traceback

sys.path.insert(0, r"E:\ai_test\PaiSmart-main\python\parse-service")

from app.service.parse_pipeline import ParsePipeline

p = ParsePipeline()
try:
    result = p.run(r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\603421.pdf")
    print("OK blocks:", len(result.get("blocks", [])))
except Exception:
    traceback.print_exc()
