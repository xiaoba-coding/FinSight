"""M4 收尾：补跑 7 份失败重向量化 + 入库 FinAR-Bench 10 家 GT PDF（检索评测前置）。"""
import subprocess
import time

import httpx

BASE = "http://localhost:8081"

# 7 份后端重启期间失败的文件（16 位前缀）
RETRY_PREFIXES = ['c5073470b048', 'c650b6c6a411', 'df34eb90a0ba', 'e0d7cb74ffc0',
                  'e6a458c4fb3b', 'f0efba2b4225', 'f6dcf6b34de7aed1']

# FinAR-Bench 10 家 GT PDF（file_path basename）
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
    """计算文件 MD5。"""
    import hashlib
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    """补跑重向量化 + GT 入库。"""
    login = httpx.post(f"{BASE}/api/v1/users/login",
                       json={"username": "finsight_test", "password": "Test123456"}).json()
    token = login["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. 补跑 7 份重向量化（完整 md5）
    print("=== 补跑 7 份重向量化 ===")
    for prefix in RETRY_PREFIXES:
        out = subprocess.run(
            ["mysql", "-uroot", "-p123456", "--host=127.0.0.1", "-N", "-e",
             f"SELECT file_md5 FROM PaiSmart.document_vectors WHERE file_md5 LIKE '{prefix}%' LIMIT 1;"],
            capture_output=True, text=True, timeout=30)
        md5 = out.stdout.strip()
        if not md5:
            print(f"  {prefix}: MySQL 未找到")
            continue
        try:
            r = httpx.post(f"{BASE}/api/v1/eval/revectorize", headers=headers,
                           json={"fileMd5": md5}, timeout=3600)
            print(f"  {prefix[:12]}: {r.status_code} {r.text[:80]}")
        except Exception as e:
            print(f"  {prefix[:12]}: ERR {str(e)[:60]}")
        time.sleep(2)

    # 2. 入库 10 家 GT PDF（检索评测数据）
    print("=== 入库 10 家 GT PDF ===")
    for i, pdf in enumerate(GT_PDFS, 1):
        md5 = md5_of(pdf)
        try:
            r = httpx.post(f"{BASE}/api/v1/eval/ingest", headers=headers,
                           json={"fileMd5": md5, "filePath": pdf}, timeout=3600)
            print(f"  [{i}/10] {pdf.split(chr(92))[-1][:28]}: {r.status_code} {r.text[:80]}")
        except Exception as e:
            print(f"  [{i}/10] {pdf.split(chr(92))[-1][:28]}: ERR {str(e)[:60]}")
        time.sleep(2)

    # 3. 迁移 GT 归属（test-eval -> 18）
    print("=== 迁移归属 ===")
    try:
        r = httpx.post(f"{BASE}/api/v1/eval/ownership", headers=headers,
                       params={"toUserId": "18"}, timeout=600)
        print(f"  ownership: {r.status_code} {r.text[:80]}")
    except Exception as e:
        print(f"  ownership ERR: {str(e)[:80]}")

    print("完成")


if __name__ == "__main__":
    main()
