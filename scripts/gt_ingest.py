"""重新入库 FinAR-Bench 10 家 GT PDF（新 token，检索评测前置）。"""
import hashlib
import time

import httpx

BASE = "http://localhost:8081"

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

    ok = 0
    for i, pdf in enumerate(GT_PDFS, 1):
        md5 = md5_of(pdf)
        try:
            r = httpx.post(f"{BASE}/api/v1/eval/ingest", headers=headers,
                           json={"fileMd5": md5, "filePath": pdf}, timeout=3600)
            st = r.status_code
            if st == 200:
                ok += 1
            print(f"[{i}/10] {pdf.split(chr(92))[-1][:28]}: {st} {r.text[:90]}")
        except Exception as e:
            print(f"[{i}/10] {pdf.split(chr(92))[-1][:28]}: ERR {str(e)[:70]}")
        time.sleep(2)

    # 归属迁移（test-eval -> 18）
    print("=== 归属迁移 ===")
    try:
        r = httpx.post(f"{BASE}/api/v1/eval/ownership", headers=headers,
                       params={"toUserId": "18"}, timeout=600)
        print(f"ownership: {r.status_code} {r.text[:80]}")
    except Exception as e:
        print(f"ownership ERR: {str(e)[:80]}")

    print(f"GT 入库完成：成功 {ok}/10")


if __name__ == "__main__":
    main()
