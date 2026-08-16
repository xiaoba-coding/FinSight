"""模块异常族：解析失败信号与错误码映射（契约见 docs/06-API设计.md §1.1）。

错误契约：
- 400（不可重试）：PARSE_UNSUPPORTED / PDF_ENCRYPTED / TABLE_PARSE_FAILED；
- 200 + scanned=true + blocks=[] + ocrError="OCR_MODEL_MISSING"：OCR 模型缺失（OcrModelMissing 信号）；
- 5xx（可重试）：未捕获的内部错误。
"""
from __future__ import annotations


class ParseError(Exception):
    """解析失败信号（HTTP 400，不可重试，Java 侧直达死信）。

    属性:
        error_code: 契约错误码（PARSE_UNSUPPORTED|PDF_ENCRYPTED|TABLE_PARSE_FAILED）
        message: 人类可读错误描述
    """

    def __init__(self, error_code: str, message: str):
        self.error_code = error_code
        self.message = message
        super().__init__(f"{error_code}: {message}")


class ParseUnsupportedError(ParseError):
    """不支持的文件类型/不存在（PARSE_UNSUPPORTED）。"""

    def __init__(self, message: str):
        super().__init__("PARSE_UNSUPPORTED", message)


class PdfEncryptedError(ParseError):
    """加密 PDF（PDF_ENCRYPTED），Java 不降级 Tika、标记失败直达死信。"""

    def __init__(self, message: str):
        super().__init__("PDF_ENCRYPTED", message)


class TableParseError(ParseError):
    """表格解析失败（TABLE_PARSE_FAILED），不可重试。"""

    def __init__(self, message: str):
        super().__init__("TABLE_PARSE_FAILED", message)


class OcrModelMissing(Exception):
    """OCR 模型/依赖缺失信号：由上层转为 200 + scanned=true + blocks=[] + ocrError="OCR_MODEL_MISSING"。"""
