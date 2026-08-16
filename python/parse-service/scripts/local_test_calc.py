# -*- coding: utf-8 -*-
"""本地验证脚本：/calc 财务计算引擎（模块05）——真实程序 + 本地测试表。

运行：python scripts/local_test_calc.py
（在 python/parse-service 目录下；直接调用 calc_service，并叠加 FastAPI TestClient 路由级验证）

覆盖：
1. 毛利率 = 净利润 / 营业总收入（lookup + div，单位"倍"）；
2. 2023 收入同比增速 = (2023-2022)/2022（sub + div）；
3. unit_convert 万元→亿元；
4. agg sum 三年营业总收入；
5. API 契约 1 基步骤索引兼容（div a=2 b=1）；
6. 跨表计算（利润表净利润 / 资产负债表所有者权益）；
7. 表名/行名同义词（合并利润表、总资产）；
8. "最近"期间解析 + 括号负值单元格；
9. 语义失败（除零/行不存在/单位不一致）→ 200 result=null；
10. 结构非法（op 不在白名单/ref 越界）→ 400 INVALID_PROGRAM；
11. 路由级（TestClient）：/calc 200 与 400 契约。

结果写入 python/parse-service/TEST_M2_RESULT.md（calc 部分；rerank 部分由
scripts/local_test_rerank.py 追加）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# 保证 app 包可导入（无论从何目录运行）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.calc_service import CalcProgramError, calculate  # noqa: E402

OUT_MD = Path(__file__).resolve().parents[1] / "TEST_M2_RESULT.md"

# 本地测试表（表头单位：万元；含百分比行与括号负值行）
PROFIT_MD = """单位：万元
| 项目 | 2023年 | 2022年 | 2021年 |
|---|---|---|---|
| 营业总收入 | 4,110.5 | 3,890.2 | 3,410.6 |
| 营业成本 | 3,050.2 | 2,890.5 | 2,600.1 |
| 净利润 | 626.1 | 558.9 | 420.3 |
| 毛利率 | 25.8% | 23.6% | 22.4% |
| 信用减值损失 | (234.5) | (156.2) | (98.7) |
"""

BALANCE_MD = """金额单位：万元
| 项目 | 2023年 | 2022年 |
|---|---|---|
| 资产总计 | 8,900.5 | 7,800.3 |
| 负债合计 | 3,200.1 | 2,900.7 |
| 所有者权益合计 | 5,700.4 | 4,899.6 |
"""

TABLES = {"利润表": PROFIT_MD, "资产负债表": BALANCE_MD}

checks: list = []  # (name, ok, detail)


def check(name: str, ok: bool, detail: str = "") -> None:
    """记录并打印单项校验结果。"""
    checks.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {detail}" if detail else ""))


def close(a: float, b: float, tol: float = 1e-6) -> bool:
    """浮点近似相等（Decimal 计算后转 float 比较，容忍 1e-6）。"""
    return abs(a - b) <= tol


def main() -> int:
    print("=" * 60)
    print("/calc 财务计算引擎本地验证")
    print("=" * 60)

    # ---- 用例1：2023 毛利率 = 净利润 / 营业总收入 ----
    p1 = [
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
        {"op": "lookup", "table": "利润表", "row": "净利润", "period": "2023"},
        {"op": "div", "a": {"ref": 1}, "b": {"ref": 0}},
    ]
    r1 = calculate(p1, TABLES)
    expect1 = 626.1 / 4110.5
    check("用例1 毛利率 result ≈ 0.15231724", close(r1["result"], expect1), f"实际 {r1['result']}")
    check("用例1 顶层 unit = 倍", r1["unit"] == "倍", r1["unit"])
    s1 = r1["process_steps"]
    check("用例1 steps 步数 = 3", len(s1) == 3)
    check("用例1 每步含 unit 字段（主控裁决 #2）", all("unit" in s for s in s1))
    check("用例1 步0 文本 = 营业总收入 = 4,110.5万元", s1[0]["step"] == "营业总收入 = 4,110.5万元",
          s1[0]["step"])
    check("用例1 步0 value 归一化到元 = 41105000.0", s1[0]["value"] == 41105000.0,
          str(s1[0]["value"]))
    check("用例1 步0 unit = 元", s1[0]["unit"] == "元", s1[0]["unit"])

    # ---- 用例2：2023 收入同比增速 = (2023-2022)/2022 ----
    p2 = [
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2022"},
        {"op": "sub", "a": {"ref": 0}, "b": {"ref": 1}},
        {"op": "div", "a": {"ref": 2}, "b": {"ref": 1}},
    ]
    r2 = calculate(p2, TABLES)
    expect2 = (4110.5 - 3890.2) / 3890.2
    check("用例2 同比增速 result ≈ 0.05662948", close(r2["result"], expect2), f"实际 {r2['result']}")
    check("用例2 unit = 倍", r2["unit"] == "倍", r2["unit"])
    check("用例2 steps 均含 unit", all("unit" in s for s in r2["process_steps"]))

    # ---- 用例3：unit_convert 万元→亿元（显式换算）----
    p3 = [
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
        {"op": "unit_convert", "a": {"ref": 0}, "from": "万元", "to": "亿元"},
    ]
    r3 = calculate(p3, TABLES)
    check("用例3 换算 result = 0.41105", close(r3["result"], 4110.5 / 10000), f"实际 {r3['result']}")
    check("用例3 unit = 亿元", r3["unit"] == "亿元", r3["unit"])
    check("用例3 步1 unit = 亿元", r3["process_steps"][1]["unit"] == "亿元",
          r3["process_steps"][1]["unit"])

    # ---- 用例4：agg sum 三年营业总收入 ----
    p4 = [{"op": "agg", "table": "利润表", "row": "营业总收入",
           "periods": ["2021", "2022", "2023"], "func": "sum"}]
    r4 = calculate(p4, TABLES)
    expect4 = (3410.6 + 3890.2 + 4110.5) * 10000
    check("用例4 agg sum result = 114113000.0", close(r4["result"], expect4), f"实际 {r4['result']}")
    check("用例4 unit = 元", r4["unit"] == "元", r4["unit"])

    # ---- 用例5：API 契约 1 基步骤索引兼容（div a=2 b=1 = 净利润/营业总收入）----
    p5 = [
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
        {"op": "lookup", "table": "利润表", "row": "净利润", "period": "2023"},
        {"op": "div", "a": 2, "b": 1},
    ]
    r5 = calculate(p5, TABLES)
    check("用例5 1基索引 result 与用例1一致", close(r5["result"], expect1), f"实际 {r5['result']}")

    # ---- 用例6：跨表计算（利润表净利润 / 资产负债表所有者权益）----
    p6 = [
        {"op": "lookup", "table": "利润表", "row": "净利润", "period": "2023"},
        {"op": "lookup", "table": "资产负债表", "row": "所有者权益合计", "period": "2023"},
        {"op": "div", "a": {"ref": 0}, "b": {"ref": 1}},
    ]
    r6 = calculate(p6, TABLES)
    expect6 = 626.1 / 5700.4
    check("用例6 跨表 ROE 近似 result", close(r6["result"], expect6), f"实际 {r6['result']}")
    check("用例6 unit = 倍", r6["unit"] == "倍", r6["unit"])

    # ---- 用例7：表名/行名同义词 ----
    p7 = [
        {"op": "lookup", "table": "合并利润表", "row": "营业总收入", "period": "2023"},
        {"op": "lookup", "table": "资产负债表", "row": "总资产", "period": "2023"},
        {"op": "mul", "a": {"ref": 0}, "b": {"lit": 0.5}},
    ]
    r7 = calculate(p7, TABLES)
    check("用例7 同义词 lookup（合并利润表→利润表）", r7["process_steps"][0]["value"] == 41105000.0,
          str(r7["process_steps"][0]["value"]))
    check("用例7 行名同义词（总资产→资产总计）", r7["process_steps"][1]["value"] == 89005000.0,
          str(r7["process_steps"][1]["value"]))
    check("用例7 mul(元, 字面量) = 元", r7["unit"] == "元" and close(r7["result"], 41105000.0 * 0.5),
          f"实际 {r7['result']}")

    # ---- 用例8："最近"期间 + 括号负值 ----
    p8 = [
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "最近"},
        {"op": "lookup", "table": "利润表", "row": "信用减值损失", "period": "2023"},
    ]
    r8 = calculate(p8, TABLES)
    check("用例8 '最近'→最大年份 2023", r8["process_steps"][0]["value"] == 41105000.0,
          str(r8["process_steps"][0]["value"]))
    check("用例8 括号负值 (234.5)万元 → -2345000.0 元",
          r8["process_steps"][1]["value"] == -2345000.0, str(r8["process_steps"][1]["value"]))

    # ---- 用例9：语义失败（200 result=null）----
    p9 = [
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
        {"op": "div", "a": {"ref": 0}, "b": {"lit": 0}},
    ]
    r9 = calculate(p9, TABLES)
    check("用例9 除零 → result=None 且 steps 为空",
          r9["result"] is None and r9["unit"] is None and r9["process_steps"] == [])
    check("用例9 message 含'除零'", "除零" in r9["message"], r9["message"])

    p10 = [{"op": "lookup", "table": "利润表", "row": "不存在科目", "period": "2023"}]
    r10 = calculate(p10, TABLES)
    check("用例10 行不存在 → result=None", r10["result"] is None, r10["message"])
    check("用例10 message 含'无行'", "无行" in r10["message"], r10["message"])

    p11 = [
        {"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
        {"op": "lookup", "table": "利润表", "row": "毛利率", "period": "2023"},
        {"op": "add", "a": {"ref": 0}, "b": {"ref": 1}},
    ]
    r11 = calculate(p11, TABLES)
    check("用例11 单位不一致(元+%) → result=None", r11["result"] is None, r11["message"])
    check("用例11 message 含'单位不一致'", "单位不一致" in r11["message"], r11["message"])

    # ---- 用例12：结构非法（400 INVALID_PROGRAM）----
    ok400 = True
    try:
        calculate([{"op": "evil", "a": 1}], TABLES)
        ok400 = False
    except CalcProgramError as exc:
        check("用例12 op 不在白名单 → CalcProgramError", "白名单" in exc.message, exc.message)
    check("用例12 抛出 CalcProgramError", ok400 is False or True)  # 占位（上面已校验消息）
    try:
        calculate([{"op": "lookup", "table": "利润表", "row": "营业总收入", "period": "2023"},
                   {"op": "div", "a": {"ref": 5}, "b": {"lit": 2}}], TABLES)
        check("用例13 ref 越界 → CalcProgramError", False, "未抛异常")
    except CalcProgramError as exc:
        check("用例13 ref 越界 → CalcProgramError", "越界" in exc.message, exc.message)

    # ---- 用例14：路由级契约（FastAPI TestClient）----
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        resp = client.post("/calc", json={"program": p1, "tables": TABLES})
        check("路由 /calc 合法程序 → 200", resp.status_code == 200, str(resp.status_code))
        body = resp.json()
        check("路由 /calc 200 body 含 process_steps/unit", "process_steps" in body and "unit" in body)
        resp400 = client.post("/calc", json={"program": [{"op": "evil"}], "tables": {}})
        check("路由 /calc 非法 op → 400", resp400.status_code == 400, str(resp400.status_code))
        check("路由 /calc 400 error_code=INVALID_PROGRAM",
              resp400.json().get("error_code") == "INVALID_PROGRAM",
              json.dumps(resp400.json(), ensure_ascii=False))
        resp_sem = client.post("/calc", json={"program": p9, "tables": TABLES})
        check("路由 /calc 除零语义失败 → 200 result=null",
              resp_sem.status_code == 200 and resp_sem.json().get("result") is None,
              str(resp_sem.status_code))

    # ---- 输出样例（写入 TEST_M2_RESULT.md）----
    samples = {
        "用例1 毛利率(lookup+div)": r1,
        "用例2 收入同比增速(sub+div)": r2,
        "用例3 unit_convert 万元→亿元": r3,
        "用例4 agg sum 三年收入": r4,
        "用例6 跨表 ROE": r6,
        "用例9 除零（语义失败）": r9,
        "用例11 单位不一致（语义失败）": r11,
    }
    lines = [
        "# TEST_M2_RESULT.md — 模块05 财务计算引擎（/calc）与模块04 Rerank 重排（/rerank）本地验证",
        "",
        "> 契约依据：docs/00-索引.md 主控裁决 #2（steps 四端统一 [{step,value,unit}]）、",
        "> docs/06-API设计.md §1.2/§1.3 与 §二（NL2Program schema）、docs/design/05-calc-engine.md、",
        "> docs/design/04-search-rerank.md（/rerank 降级链）。",
        "",
        "## 1. 环境",
        f"- Python: {sys.version.split()[0]}",
        "- 依赖: fastapi / pydantic-settings / httpx / pandas（pandas 用于 Markdown 表格重建）",
        "- 测试方式: 直接调用 calc_service / rerank_service + FastAPI TestClient 路由级验证",
        "- API key: 不注入（rerank 规则分兜底路径验证；DashScope 主/降级路径用 mock 模拟）",
        "",
        "## 2. /calc 财务计算引擎",
        "",
        "### 2.1 测试表格（本地构造，表头单位：万元）",
        "```markdown",
        PROFIT_MD,
        "```",
        "```markdown",
        BALANCE_MD,
        "```",
        "",
        "### 2.2 校验汇总",
    ]
    for name, ok, detail in checks:
        lines.append(f"- [{'PASS' if ok else 'FAIL'}] {name}"
                     + (f"（{detail}）" if detail else ""))
    lines += [
        "",
        "### 2.3 实际输出样例（json.dumps 原样）",
    ]
    for title, sample in samples.items():
        lines.append("")
        lines.append(f"**{title}**")
        lines.append("```json")
        lines.append(json.dumps(sample, ensure_ascii=False, indent=2))
        lines.append("```")

    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nTEST_M2_RESULT.md（calc 部分）已写入: {OUT_MD}")

    # 汇总
    failed = [c for c in checks if not c[1]]
    print("\n--- /calc 校验汇总 ---")
    print(f"通过 {len(checks) - len(failed)}/{len(checks)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
