# TEST_M2_RESULT.md — 模块05 财务计算引擎（/calc）与模块04 Rerank 重排（/rerank）本地验证

> 契约依据：docs/00-索引.md 主控裁决 #2（steps 四端统一 [{step,value,unit}]）、
> docs/06-API设计.md §1.2/§1.3 与 §二（NL2Program schema）、docs/design/05-calc-engine.md、
> docs/design/04-search-rerank.md（/rerank 降级链）。

## 1. 环境
- Python: 3.12.9
- 依赖: fastapi / pydantic-settings / httpx / pandas（pandas 用于 Markdown 表格重建）
- 测试方式: 直接调用 calc_service / rerank_service + FastAPI TestClient 路由级验证
- API key: 不注入（rerank 规则分兜底路径验证；DashScope 主/降级路径用 mock 模拟）

## 2. /calc 财务计算引擎

### 2.1 测试表格（本地构造，表头单位：万元）
```markdown
单位：万元
| 项目 | 2023年 | 2022年 | 2021年 |
|---|---|---|---|
| 营业总收入 | 4,110.5 | 3,890.2 | 3,410.6 |
| 营业成本 | 3,050.2 | 2,890.5 | 2,600.1 |
| 净利润 | 626.1 | 558.9 | 420.3 |
| 毛利率 | 25.8% | 23.6% | 22.4% |
| 信用减值损失 | (234.5) | (156.2) | (98.7) |

```
```markdown
金额单位：万元
| 项目 | 2023年 | 2022年 |
|---|---|---|
| 资产总计 | 8,900.5 | 7,800.3 |
| 负债合计 | 3,200.1 | 2,900.7 |
| 所有者权益合计 | 5,700.4 | 4,899.6 |

```

### 2.2 校验汇总
- [PASS] 用例1 毛利率 result ≈ 0.15231724（实际 0.15231723634594332）
- [PASS] 用例1 顶层 unit = 倍（倍）
- [PASS] 用例1 steps 步数 = 3
- [PASS] 用例1 每步含 unit 字段（主控裁决 #2）
- [PASS] 用例1 步0 文本 = 营业总收入 = 4,110.5万元（营业总收入 = 4,110.5万元）
- [PASS] 用例1 步0 value 归一化到元 = 41105000.0（41105000.0）
- [PASS] 用例1 步0 unit = 元（元）
- [PASS] 用例2 同比增速 result ≈ 0.05662948（实际 0.05662947920415403）
- [PASS] 用例2 unit = 倍（倍）
- [PASS] 用例2 steps 均含 unit
- [PASS] 用例3 换算 result = 0.41105（实际 0.41105）
- [PASS] 用例3 unit = 亿元（亿元）
- [PASS] 用例3 步1 unit = 亿元（亿元）
- [PASS] 用例4 agg sum result = 114113000.0（实际 114113000.0）
- [PASS] 用例4 unit = 元（元）
- [PASS] 用例5 1基索引 result 与用例1一致（实际 0.15231723634594332）
- [PASS] 用例6 跨表 ROE 近似 result（实际 0.10983439758613431）
- [PASS] 用例6 unit = 倍（倍）
- [PASS] 用例7 同义词 lookup（合并利润表→利润表）（41105000.0）
- [PASS] 用例7 行名同义词（总资产→资产总计）（89005000.0）
- [PASS] 用例7 mul(元, 字面量) = 元（实际 20552500.0）
- [PASS] 用例8 '最近'→最大年份 2023（41105000.0）
- [PASS] 用例8 括号负值 (234.5)万元 → -2345000.0 元（-2345000.0）
- [PASS] 用例9 除零 → result=None 且 steps 为空
- [PASS] 用例9 message 含'除零'（除零错误：第2步 营业总收入 / 常数，除数为 0）
- [PASS] 用例10 行不存在 → result=None（表「利润表」无行「不存在科目」）
- [PASS] 用例10 message 含'无行'（表「利润表」无行「不存在科目」）
- [PASS] 用例11 单位不一致(元+%) → result=None（单位不一致：营业总收入（元）与 毛利率（%）不能相加）
- [PASS] 用例11 message 含'单位不一致'（单位不一致：营业总收入（元）与 毛利率（%）不能相加）
- [PASS] 用例12 op 不在白名单 → CalcProgramError（第1步 op 非法或不在白名单: 'evil'（白名单: ['add', 'agg', 'compare', 'div', 'lookup', 'mul', 'sub', 'unit_convert']））
- [PASS] 用例12 抛出 CalcProgramError
- [PASS] 用例13 ref 越界 → CalcProgramError（第2步引用步骤 5 越界（当前已执行 1 步，0 基索引））
- [PASS] 路由 /calc 合法程序 → 200（200）
- [PASS] 路由 /calc 200 body 含 process_steps/unit
- [PASS] 路由 /calc 非法 op → 400（400）
- [PASS] 路由 /calc 400 error_code=INVALID_PROGRAM（{"error_code": "INVALID_PROGRAM", "message": "第1步 op 非法或不在白名单: 'evil'（白名单: ['add', 'agg', 'compare', 'div', 'lookup', 'mul', 'sub', 'unit_convert']）"}）
- [PASS] 路由 /calc 除零语义失败 → 200 result=null（200）

### 2.3 实际输出样例（json.dumps 原样）

**用例1 毛利率(lookup+div)**
```json
{
  "result": 0.15231723634594332,
  "unit": "倍",
  "process_steps": [
    {
      "step": "营业总收入 = 4,110.5万元",
      "value": 41105000.0,
      "unit": "元"
    },
    {
      "step": "净利润 = 626.1万元",
      "value": 6261000.0,
      "unit": "元"
    },
    {
      "step": "净利润 / 营业总收入 = 0.15231724倍",
      "value": 0.15231723634594332,
      "unit": "倍"
    }
  ]
}
```

**用例2 收入同比增速(sub+div)**
```json
{
  "result": 0.05662947920415403,
  "unit": "倍",
  "process_steps": [
    {
      "step": "营业总收入 = 4,110.5万元",
      "value": 41105000.0,
      "unit": "元"
    },
    {
      "step": "营业总收入 = 3,890.2万元",
      "value": 38902000.0,
      "unit": "元"
    },
    {
      "step": "营业总收入 - 营业总收入 = 2,203,000元",
      "value": 2203000.0,
      "unit": "元"
    },
    {
      "step": "营业总收入 - 营业总收入 / 营业总收入 = 0.05662948倍",
      "value": 0.05662947920415403,
      "unit": "倍"
    }
  ]
}
```

**用例3 unit_convert 万元→亿元**
```json
{
  "result": 0.41105,
  "unit": "亿元",
  "process_steps": [
    {
      "step": "营业总收入 = 4,110.5万元",
      "value": 41105000.0,
      "unit": "元"
    },
    {
      "step": "营业总收入 由 万元 换算为 亿元 = 0.41105亿元",
      "value": 0.41105,
      "unit": "亿元"
    }
  ]
}
```

**用例4 agg sum 三年收入**
```json
{
  "result": 114113000.0,
  "unit": "元",
  "process_steps": [
    {
      "step": "sum(营业总收入)（2021,2022,2023） = 114,113,000元",
      "value": 114113000.0,
      "unit": "元"
    }
  ]
}
```

**用例6 跨表 ROE**
```json
{
  "result": 0.10983439758613431,
  "unit": "倍",
  "process_steps": [
    {
      "step": "净利润 = 626.1万元",
      "value": 6261000.0,
      "unit": "元"
    },
    {
      "step": "所有者权益合计 = 5,700.4万元",
      "value": 57004000.0,
      "unit": "元"
    },
    {
      "step": "净利润 / 所有者权益合计 = 0.1098344倍",
      "value": 0.10983439758613431,
      "unit": "倍"
    }
  ]
}
```

**用例9 除零（语义失败）**
```json
{
  "result": null,
  "unit": null,
  "process_steps": [],
  "message": "除零错误：第2步 营业总收入 / 常数，除数为 0"
}
```

**用例11 单位不一致（语义失败）**
```json
{
  "result": null,
  "unit": null,
  "process_steps": [],
  "message": "单位不一致：营业总收入（元）与 毛利率（%）不能相加"
}
```

## 3. /rerank 重排服务

### 3.1 校验汇总
- [PASS] 用例1 规则分 输出为数组且 3 项（[{"index": 0, "score": 1.0}, {"index": 1, "score": 0.056}, {"index": 2, "score": 0.0}]）
- [PASS] 用例1 分数均在 [0,1] 且按 score 降序
- [PASS] 用例1 相关文档(收入增长)排第一（首项 index=0 score=1.0）
- [PASS] 用例1 index 覆盖完整
- [PASS] 用例2 qwen3 主方案：分数透传 0.95/0.12/0.03 且降序（[{"index": 0, "score": 0.95}, {"index": 1, "score": 0.12}, {"index": 2, "score": 0.03}]）
- [PASS] 用例2 HTTP 尝试次数 = 1（未触发降级）（尝试 1 次）
- [PASS] 用例3 qwen3 400 → gte 成功：分数 0.88/0.21/0.05（[{"index": 0, "score": 0.88}, {"index": 1, "score": 0.21}, {"index": 2, "score": 0.05}]）
- [PASS] 用例3 HTTP 尝试次数 = 2（降级链走了一步）（尝试 2 次）
- [PASS] 用例4 双失败 → 规则分兜底（接口恒可用）（[{"index": 0, "score": 1.0}, {"index": 1, "score": 0.056}, {"index": 2, "score": 0.0}]）
- [PASS] 用例4 规则分 0-1 降序
- [PASS] 用例4 HTTP 尝试次数 = 2（两次后兜底）（尝试 2 次）
- [PASS] 用例5 无重叠词 → 双 0.5（[{"index": 7, "score": 0.5}, {"index": 8, "score": 0.5}]）
- [PASS] 路由 /rerank → 200（200）
- [PASS] 路由 /rerank 输出 [{index,score}] 且降序
- [PASS] 路由 /rerank 结构非法 → 400 INVALID_REQUEST（{"error_code": "INVALID_REQUEST", "message": "docs 必须是数组"}）

### 3.2 实际输出样例

**查询**: `2023年营业总收入同比增长`

**docs（index: text）**
- `0`: 公司2023年营业总收入为4,110.5万元，同比增长5.66%。
- `1`: 公司2023年净利润为626.1万元，毛利率为15.23%。
- `2`: 本公司主要产品为智能穿戴设备，销往东南亚市场。

**① 规则分兜底（未配置 API key，BM25 词频相似度归一化）**
```json
[
  {
    "index": 0,
    "score": 1.0
  },
  {
    "index": 1,
    "score": 0.056
  },
  {
    "index": 2,
    "score": 0.0
  }
]
```

**② 主方案 mock（qwen3-reranker 成功）**
```json
[
  {
    "index": 0,
    "score": 0.95
  },
  {
    "index": 1,
    "score": 0.12
  },
  {
    "index": 2,
    "score": 0.03
  }
]
```

**③ 降级① mock（qwen3 400/模型不存在 → gte-rerank）**
```json
[
  {
    "index": 0,
    "score": 0.88
  },
  {
    "index": 1,
    "score": 0.21
  },
  {
    "index": 2,
    "score": 0.05
  }
]
```

**④ 降级② mock（qwen3 与 gte 均失败 → 规则分兜底）**
```json
[
  {
    "index": 0,
    "score": 1.0
  },
  {
    "index": 1,
    "score": 0.056
  },
  {
    "index": 2,
    "score": 0.0
  }
]
```

## 4. 结论与遗留问题
- 结论：/calc 白名单引擎与 /rerank 降级链均按契约工作（详见上方 PASS 明细与输出样例）。
- /rerank 真实 DashScope 调用：未启用（默认 mock；如需真实 DashScope 调用请设 FINSIGHT_RERANK_API_KEY 并加 --live）。
- 遗留：
  - 行名同义词表为保守初始集（营业总收入↔营业收入 等），冷门科目依赖包含匹配/精确匹配；
  - unit_convert 目前限定金额族与百分比；复合单位（如 元/股）暂不支持，属后续扩展；
  - 规则分兜底为词频级（非语义），真实环境应依赖 DashScope 精排，规则分仅保证接口可用；
  - /calc 数值缺失（如单元格为 '—'）判定为语义失败（200 result=null），若上游期望跳过缺失需另行约定。
