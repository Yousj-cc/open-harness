"""按行感知的文本切块：尽量在行边界断开，相邻块带重叠，避免把关键行拦腰切断。"""
from __future__ import annotations


def chunk_text(text: str, size: int = 1000, overlap: int = 120) -> list[str]:
    if not text:
        return []
    if len(text) <= size:
        return [text]
    lines = text.splitlines(keepends=True)
    chunks: list[str] = []
    buf = ""
    for line in lines:
        # 单行超长时硬切
        while len(line) > size:
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.append(line[:size])
            line = line[size:]
        if len(buf) + len(line) > size and buf:
            chunks.append(buf)
            tail = buf[-overlap:] if overlap else ""
            # 重叠从行边界开始，避免半行
            nl = tail.find("\n")
            if nl >= 0:
                tail = tail[nl + 1:]
            buf = tail
        buf += line
    if buf:
        chunks.append(buf)
    return chunks
