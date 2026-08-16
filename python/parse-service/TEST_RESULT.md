# TEST_RESULT.md — 模块01 Python PDF 解析微服务本地验证

## 1. 环境
- Python: 3.12.9
- 样本文件: `恒申新材：2026年半年度报告摘要.pdf`
- camelot 可用: True（安装失败时表格降级）
- camelot 导入错误: 无
- paddleocr: 未安装（扫描件 OCR 兜底不可用，属预期）

## 2. 解析统计
- totalPages: 3
- blocks 总数: 106
- 表格块数: 4（blockType=table）
- 段落块数: 102
- scanned: False
- ocrConfidence: None
- ocrError: None

## 3. 结构校验
- [PASS] docId=fileMd5(32hex): True
- [PASS] version=1.0: True
- [PASS] blockId 连续 b-001…: True
- [PASS] blockType 合法: True
- [PASS] bbox 四字段: True
- [PASS] tableMarkdown 非空且每行|一致: True
- [PASS] headingPath 无空段: True
- [PASS] pydantic 契约校验(ParseResult): True
- [PASS] Schema 契约断言: True

## 4. 输出样例（表格块 tableMarkdown）
```markdown
|  | 本报告期 | 上年同期 | 本报告期比上年同期 增减 |
|---|---|---|---|
| 营业收入（元） | 1,282,786,845.27 | 1,217,931,434.30 | 5.33% |
| 归属于上市公司股东的净利润（元） | -46,407,429.11 | -36,698,296.36 | -26.46% |
| 归属于上市公司股东的扣除非经常性损益的净 利润（元） | -46,864,903.52 | -40,146,896.09 | -16.73% |
| 经营活动产生的现金流量净额（元） | -330,637,179.74 | -268,517,226.19 | -23.13% |
```

## 5. 输出样例（headingPath）
```json
{
  "blockId": "b-004",
  "pageNo": 1,
  "headingPath": "一、重要提示",
  "text": "一、重要提示"
}
```

## 6. 结论与遗留问题
- 结论：最小依赖（fastapi/uvicorn/pdfplumber/pydantic-settings）下解析管线可运行，输出符合契约。
- 遗留：
  - OCR 未安装（paddleocr/paddlepaddle）：扫描件将返回 200 + scanned=true + blocks=[] + ocrError=OCR_MODEL_MISSING；
  - camelot 是否可用见上（不可用时 table 块缺失，需主控在正常环境安装后补验表格还原）；
  - 表格块数: 4；若依赖可用预期 ≥1。
