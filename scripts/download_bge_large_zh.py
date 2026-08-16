"""下载 bge-large-zh-v1.5（中文检索专用）到 E:\\models\\bge-large-zh-v1.5，复用 SSL 绕过。"""
import hashlib
import json
import os
import ssl
import urllib.request
from pathlib import Path

import huggingface_hub

# 禁用 SSL 校验（hf-mirror 证书过期问题）
_old_ctx = ssl._create_default_https_context
ssl._create_default_https_context = ssl._create_unverified_context

MODEL = "BAAI/bge-large-zh-v1.5"
MIRROR = "https://hf-mirror.com"
DEST = Path(r"E:\models\bge-large-zh-v1.5")

FILES = [
    "config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "vocab.txt",
    "added_tokens.json",
]


def download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  跳过（已存在 {dest.name} {dest.stat().st_size/1e6:.0f}MB）")
        return
    print(f"  下载 {dest.name} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "FinSight"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
    print(f"  完成 {dest.name} {dest.stat().st_size/1e6:.0f}MB")


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    # 先确认仓库文件列表（兼容 safetensors 命名）
    api = huggingface_hub.HfApi(endpoint=MIRROR)
    try:
        info = api.model_info(MODEL)
        remote = {f.rfilename for f in info.siblings}
        print("远程文件:", sorted(remote)[:12])
    except Exception as exc:  # noqa: BLE001
        print("model_info 失败（按默认清单下载）:", str(exc)[:80])
        remote = set(FILES)

    targets = [f for f in FILES if f in remote] or FILES
    for f in targets:
        url = f"{MIRROR}/{MODEL}/resolve/main/{f}"
        download(url, DEST / f)

    # 校验关键文件
    sizes = {p.name: p.stat().st_size for p in DEST.iterdir() if p.is_file()}
    print("下载结果:", {k: f"{v/1e6:.0f}MB" for k, v in sizes.items()})


if __name__ == "__main__":
    main()
