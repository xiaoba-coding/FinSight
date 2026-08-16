"""查询 Qwen3-Embedding 模型规格。"""
import httpx

for mid in ["Qwen/Qwen3-Embedding-0.6B", "Qwen/Qwen3-Embedding-4B", "Qwen/Qwen3-Embedding-8B"]:
    r = httpx.get(f"https://huggingface.co/api/models/{mid}", timeout=30)
    if r.status_code == 200:
        d = r.json()
        files = [(s["rfilename"], s.get("size", 0)) for s in d.get("siblings", [])]
        total = sum(s for _, s in files) / 1e9
        print(f"== {mid}: {d.get('pipeline_tag')} 总大小 {total:.2f}GB")
        for f, s in files:
            if "safetensors" in f or f in ("config.json", "tokenizer.json", "generation_config.json"):
                print(f"   {f} {s/1e6:.0f}MB")
    else:
        print(f"{mid}: {r.status_code} {r.text[:100]}")
