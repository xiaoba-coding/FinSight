"""重跑 21 份"假成功"的向量化（用完整 32 位 md5，指数退避已内置）。"""
import subprocess
import time

import httpx

BASE = "http://localhost:8081"

# 之前 16 位 md5 前缀（21 份假成功）
FAILED_PREFIXES = ['5c9a80c7ae76749c', '5b4ad7c93497aa1e', '63f17a8a1b78e635', '5e277b6146bd6540',
                   '662ac6a401fcd6c2', '745a5976e565b005', '848c81225a7a8ba3', 'a6e05c4a9426e35e',
                   '87421cad7c0c48ea', 'a7a0bec5ea9f80cd', 'aaca17333a3084f9', 'b99efd1639176fa1',
                   'c211cace440d7228', 'ab7f33cd4f7e2670', 'c5073470b0488c8d', 'c650b6c6a4117a34',
                   'df34eb90a0ba83a5', 'e0d7cb74ffc06802', 'e6a458c4fb3b2fa8', 'f0efba2b422530a6',
                   'f6dcf6b34de7aed1']

# 从 MySQL 取完整 md5（按前缀）
full_md5 = {}
for p in FAILED_PREFIXES:
    out = subprocess.run(
        ["mysql", "-uroot", "-p123456", "--host=127.0.0.1", "-N", "-e",
         f"SELECT file_md5 FROM PaiSmart.document_vectors WHERE file_md5 LIKE '{p}%' LIMIT 1;"],
        capture_output=True, text=True, timeout=30)
    m = out.stdout.strip()
    if m:
        full_md5[p] = m
    else:
        print(f"WARN: {p} 在 MySQL 未找到")

print(f"待向量化 {len(full_md5)} 份（完整 md5）")

login = httpx.post(f"{BASE}/api/v1/users/login",
                   json={"username": "finsight_test", "password": "Test123456"}).json()
token = login["data"]["token"]
headers = {"Authorization": f"Bearer {token}"}

ok = 0
for i, (prefix, md5) in enumerate(full_md5.items(), 1):
    try:
        r = httpx.post(f"{BASE}/api/v1/eval/revectorize", headers=headers,
                       json={"fileMd5": md5}, timeout=3600)
        st = r.status_code
        if st == 200:
            ok += 1
        print(f"[{i}/{len(full_md5)}] {prefix[:12]} -> {st} {r.text[:80]}")
    except Exception as e:
        print(f"[{i}/{len(full_md5)}] {prefix[:12]} -> ERR {str(e)[:80]}")
    time.sleep(2)  # 请求间隔，限流友好

print(f"完成：成功 {ok}/{len(full_md5)}")
