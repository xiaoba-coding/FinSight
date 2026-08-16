"""下载 ollama Windows 便携版并解压到脚本所在目录的 ollama/ 子目录。"""
import os
import ssl
import urllib.request
import zipfile
from pathlib import Path

ssl._create_default_https_context = ssl._create_unverified_context

# 解压到脚本所在目录的 ollama/
DEST_DIR = Path(__file__).resolve().parent / "ollama"
ZIP_PATH = DEST_DIR / "ollama-windows-amd64.zip"
URL = "https://ollama.com/download/ollama-windows-amd64.zip"


def main() -> None:
    DEST_DIR.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()  # 上次下载截断，删除重下
    print("下载 ollama zip（~1GB）...")
    req = urllib.request.Request(URL, headers={"User-Agent": "FinSight"})
    with urllib.request.urlopen(req, timeout=900) as resp, open(ZIP_PATH, "wb") as f:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
    print(f"下载完成 {ZIP_PATH.stat().st_size/1e6:.0f}MB")
    # 校验 EOCD
    with open(ZIP_PATH, "rb") as f:
        f.seek(-22, 2)
        tail = f.read()
    if tail[:4] != b"PK\x05\x06":
        raise RuntimeError("zip 不完整（无 EOCD），请重试")
    with zipfile.ZipFile(ZIP_PATH) as z:
        z.extractall(DEST_DIR)
    exe = DEST_DIR / "ollama.exe"
    print("解压完成，ollama.exe 存在:", exe.exists())
    if exe.exists():
        print("ollama.exe 大小:", exe.stat().st_size / 1e6, "MB")


if __name__ == "__main__":
    main()
