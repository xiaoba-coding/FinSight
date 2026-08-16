"""解析 FinAR-Bench dev.txt 结构。"""
import json

with open(r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\dev.txt", encoding="utf-8") as f:
    lines = f.readlines()
print("dev.txt 行数:", len(lines))

# 解析第一行
first = json.loads(lines[0])
print("顶层 keys:", list(first.keys()))
for k, v in first.items():
    if isinstance(v, str):
        print(f"  {k}: str len={len(v)} 前80字: {v[:80]!r}")
    elif isinstance(v, list):
        print(f"  {k}: list len={len(v)}")
    elif isinstance(v, dict):
        print(f"  {k}: dict keys={list(v.keys())[:8]}")
    else:
        print(f"  {k}: {type(v).__name__} = {v}")

# instances 的 task_type 分布
types = {}
for line in lines:
    d = json.loads(line)
    for inst in d.get("instances", []):
        t = inst.get("task_type", "?")
        types[t] = types.get(t, 0) + 1
print("\n所有行 task_type 分布:", types)
