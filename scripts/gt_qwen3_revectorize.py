"""Qwen3-0.6B 验证侧：对 10 家 GT 调 /revectorize 写入 knowledge_base_qwen3（1024 维）。

前置：后端已切 TEI 配置（embedding.api.url=8802, model=bge-m3）；GT 文件已 ingest 过（MySQL 有分块）。
"""
import hashlib
import time

import httpx

BASE = "http://localhost:8081"
INDEX = "knowledge_base_qwen3"

GT_PDFS = [
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\603421.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\603707.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\600569.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\600933.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\603228.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\600225.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\603316.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\600626.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\603313.pdf",
    r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\603201.pdf",
]


def md5_of(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    login = httpx.post(f"{BASE}/api/v1/users/login",
                       json={"username": "finsight_test", "password": "Test123456"}).json()
    token = login["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}

    for i, pdf in enumerate(GT_PDFS, 1):
        md5 = md5_of(pdf)
        try:
            r = httpx.post(f"{BASE}/api/v1/eval/revectorize", headers=headers,
                           json={"fileMd5": md5, "indexName": INDEX}, timeout=3600)
            st = r.status_code
            body = r.json() if st == 200 else {}
            print(f"[{i}/10] {pdf.split(chr(92))[-1][:28]}: {st} chunks={body.get('chunkCount')} {r.text[:60]}")
        except Exception as e:
            print(f"[{i}/10] {pdf.split(chr(92))[-1][:28]}: ERR {str(e)[:70]}")
        time.sleep(1)


if __name__ == "__main__":
    main()
