"""下载 Qwen3-Embedding-0.6B（中英双语，~1.3GB）到 E:\\models\\Qwen3-Embedding-0.6B。"""
import ssl
import urllib.request
from pathlib import Path

import httpx

ssl._create_default_https_context = ssl._create_unverified_context

MODEL = "Qwen/Qwen3-Embedding-0.6B"
MIRROR = "https://hf-mirror.com"
DEST = Path(r"E:\models\Qwen3-Embedding-0.6B")


def download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  跳过（已存在 {dest.name} {dest.stat().st_size/1e6:.0f}MB）")
        return
    print(f"  下载 {dest.name} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "FinSight"})
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
    print(f"  完成 {dest.name} {dest.stat().st_size/1e6:.0f}MB")


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    # 获取真实文件列表
    r = httpx.get(f"https://huggingface.co/api/models/{MODEL}", timeout=30)
    r.raise_for_status()
    remote = {s["rfilename"] for s in r.json().get("siblings", [])}
    print("远程文件:", sorted(remote))
    # 关键文件（跳过 .gitattributes 等）
    keys = ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json",
            "generation_config.json", "special_tokens_map.json"]
    for f in keys:
        if f in remote:
            download(f"{MIRROR}/{MODEL}/resolve/main/{f}", DEST / f)
    total = sum(p.stat().st_size for p in DEST.iterdir() if p.is_file()) / 1e9
    print(f"下载完成，总计 {total:.2f}GB")


if __name__ == "__main__":
    main()
