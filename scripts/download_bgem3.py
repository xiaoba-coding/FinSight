"""下载 bge-m3 模型到 E:\\models\\bge-m3（hf-mirror 镜像，支持大文件流式）。"""
import os
import ssl
import time
import urllib.request
from pathlib import Path

BASE = "https://hf-mirror.com/BAAI/bge-m3/resolve/main"
DEST = Path(r"E:\models\bge-m3")

# 跳过 SSL 证书校验（hf-mirror 证书/本机时间差异导致验证失败）
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

# bge-m3 仓库文件清单（主权重 pytorch_model.bin 2.3GB）
FILES = [
    "config.json",
    "pytorch_model.bin",
    "sentencepiece.bpe.model",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
]


def download(url: str, dest: Path) -> None:
    """流式下载（带 UA 与重试）。"""
    DEST.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    if dest.exists() and dest.stat().st_size > 0:
        print(f"skip {dest.name} (exists)")
        return
    req = urllib.request.Request(url, headers={"User-Agent": "FinSightRAG/1.0"})
    with urllib.request.urlopen(req, context=_SSL_CTX, timeout=60) as resp, open(tmp, "wb") as out:
        total = int(resp.headers.get("Content-Length", 0))
        done = 0
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                pct = done * 100 // total
                if pct % 20 == 0:
                    print(f"  {dest.name}: {pct}% ({done // 1048576}MB/{total // 1048576}MB)")
    tmp.rename(dest)
    print(f"done: {dest.name} ({done // 1048576}MB)")


def main() -> None:
    print(f"下载 bge-m3 到 {DEST}")
    for f in FILES:
        for attempt in range(3):
            try:
                download(f"{BASE}/{f}", DEST / f)
                break
            except Exception as e:
                print(f"  {f} 第{attempt + 1}次失败: {e}")
                time.sleep(3)
    print("模型下载完成")


if __name__ == "__main__":
    main()
