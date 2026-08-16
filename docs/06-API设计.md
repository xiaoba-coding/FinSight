# FinSight RAG API 设计

> 契约唯一权威：`docs/00-索引.md` 裁决表；Python 端 schema 单源 `python/parse-service/schemas/parse_result.schema.json`。

## 一、Python 微服务（端口 8801）

### 1.1 POST /parse —— 解析（模块 01）

请求：
```json
{ "filePath": "/data/finsight/tmp/xxx.pdf", "sourceFile": "可选.pdf", "language": "auto|zh|en" }
```
响应（200）：
```json
{
  "docId": "fileMd5",
  "sourceFile": "xxx.pdf",
  "totalPages": 120,
  "version": "1.0",
  "scanned": false,
  "ocrConfidence": null,
  "ocrError": null,
  "blocks": [
    { "blockId": "b-001", "blockType": "table", "pageNo": 1,
      "text": "", "tableMarkdown": "| 项目 | 2024 | 2023 |\n|---|---|---|\n| 营业总收入 | ... | ... |",
      "headingPath": "第十节 财务报告", "bbox": {"x0":72,"y0":540,"x1":523,"y1":620} }
  ]
}
```
错误：`400 {"error_code":"PARSE_UNSUPPORTED|PDF_ENCRYPTED|TABLE_PARSE_FAILED","message":"..."}`（不可重试）；`200 + scanned=true + blocks=[] + ocrError="OCR_MODEL_MISSING"`（模型缺失）；5xx 可重试 1 次。

### 1.2 POST /calc —— 财务计算（模块 05）

请求（program 由 LLM 生成，schema 见 §二）：
```json
{ "program": [ {"op":"lookup","table":"利润表","row":"营业总收入","period":"2023"},
               {"op":"div","a":1,"b":2} ],
  "tables": { "利润表": "| 项目 | 2024 | 2023 |\n|...|" } }
```
响应（200）：
```json
{ "result": 0.1523, "unit": "%",
  "process_steps": [ {"step":"营业总收入 = 4,110.5万元","value":41105000.0,"unit":"元"},
                     {"step":"净利润 = 626.1万元","value":6261000.0,"unit":"元"},
                     {"step":"毛利率 = 净利润 / 营业总收入","value":0.1523,"unit":""} ] }
```
语义失败（200）：`{ "result": null, "unit": null, "process_steps": [], "message": "除零错误:..." }`。

### 1.3 POST /rerank —— 重排（模块 04）

请求：
```json
{ "query": "2023年营业总收入同比增长", "docs": [ {"index":0,"text":"..."}, {"index":1,"text":"..."} ] }
```
响应（200）：`[ {"index":0,"score":0.87}, {"index":1,"score":0.31} ]`（分数 0-1）。3s 超时，降级 DashScope gte-rerank → 规则分。

## 二、NL2Program 程序 schema（模块 05）

LLM 输出受限 JSON 数组，op 白名单：

| op | 参数 | 说明 |
|---|---|---|
| lookup | table, row, period | 取单元格值，返回 (value, unit)，表单位随步传播 |
| div / mul / add / sub | a, b | a、b 可为前面步骤索引(1基)或数字；add/sub 须同单位 |
| compare | a, b, op(gt/lt/eq) | 比较，返回布尔 |
| agg | table, row, periods[], func(sum/avg/min/max) | 跨期聚合 |
| unit_convert | a, from, to | 显式单位换算 |

示例（"2023年毛利率较2022年变化多少"）：
```json
[ {"op":"lookup","table":"利润表","row":"营业总收入","period":"2023"},
  {"op":"lookup","table":"利润表","row":"净利润","period":"2023"},
  {"op":"div","a":2,"b":1},
  {"op":"lookup","table":"利润表","row":"营业总收入","period":"2022"},
  {"op":"lookup","table":"利润表","row":"净利润","period":"2022"},
  {"op":"div","a":5,"b":4},
  {"op":"sub","a":3,"b":6} ]
```

## 三、Java REST（新增/变更）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | /api/v1/eval/ingest | 评测入库（模块 02+03 交付，M1）；JSON {fileMd5,filePath,userId,orgTag,isPublic}；走生产链路；test-eval 隔离 |
| GET | /api/v1/documents/preview?fileMd5=xx&pageNo=N | 打开原文（主控裁决 #9）；保留 fileName+token 旧路径；返回 {previewUrl, content} |
| POST | /api/es/reindex | 触发 ES 蓝绿重建（ADMIN） |
| GET | /api/v1/search | 现有搜索（SearchResult 新增字段返回） |
| POST | /api/v1/documents/upload | 现有上传（新增 parseStatus 回写） |

## 四、WebSocket 聊天协议（模块 06，主控裁决 #6）

定序：`start → status → chunk/citation/calc → completion{status:"finished"} / error{message,error}`

| 事件 | 载荷 | 说明 |
|---|---|---|
| start | {"type":"start","msgId"} | 必在 assistant 消息 push 之后 |
| status | {"type":"status","message"} | 渐进提示（calc 分支先发） |
| chunk | {"type":"chunk","content":..,"chunk":..} | 流式文本（过渡期双字段） |
| citation | {"type":"citation","msgId","citations":[{chunkId,fileMd5,fileName,pageNo,headingPath,blockType,snippet(≤200),score,hitTerms[]}]} | chunkId 去重、score 降序、上限 5 |
| calc | {"type":"calc","msgId","calculable":true,"result":..,"unit":"%","steps":[{step,value,unit}],"message":..} | calculable=false 不发 calc，改 QA 降级（前缀"无法确定性计算:"） |
| completion | {"type":"completion","status":"finished","message":..,"timestamp":..} | 结束 |
| error | {"type":"error","message":..,"error":..} | 服务异常 |
| stop | {"type":"stop","message":..} | 停止响应（现有） |

## 五、前端消费契约

- 前端不直连 8801、不调 /rerank；
- 引用溯源：citations 渲染角标，hover 弹 snippet + hitTerms `<mark>` 高亮，点击 `preview?fileMd5&pageNo` 打开物理页（失败降级 download）；
- 计算面板：calc 事件 steps 逐行渲染 step=value+unit，结果行 result+unit；
- 知识库列表：/documents/uploads 行新增 parseStatus(pending/parsing/success/failed)/errorMsg/chunkCount/tableChunks/totalPages，缺字段显示 "-"。
