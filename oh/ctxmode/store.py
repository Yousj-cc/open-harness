"""SQLite 存储层：sources 元数据 + FTS5(trigram) 全文索引 + 统计计数。

选 trigram 分词是为了中文子串检索可用（unicode61 会把整段中文当一个 token）。
代价：查询词短于 3 个字符时 trigram 无法命中，这类查询自动退化为 LIKE 扫描。
"""
from __future__ import annotations

import os
import sqlite3
import time

from .chunk import chunk_text


def est_tokens(text: str) -> int:
    """粗估 token 数：中英混排按约 3 字符/ token 折算，只用于统计口径。"""
    return max(1, len(text) // 3)


def default_home() -> str:
    return os.environ.get("CTX_HOME") or os.path.join(os.path.expanduser("~"), ".context-mode")


class Store:
    def __init__(self, home: str | None = None):
        self.home = home or default_home()
        os.makedirs(self.home, exist_ok=True)
        self.db = sqlite3.connect(os.path.join(self.home, "index.db"))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS sources(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                label TEXT NOT NULL,
                created REAL NOT NULL,
                raw_text TEXT NOT NULL,
                raw_chars INTEGER NOT NULL,
                raw_bytes INTEGER NOT NULL,
                est_tokens INTEGER NOT NULL,
                n_chunks INTEGER NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks
                USING fts5(source_id UNINDEXED, chunk_idx UNINDEXED, content,
                           tokenize='trigram');
            CREATE TABLE IF NOT EXISTS counters(
                key TEXT PRIMARY KEY, value INTEGER NOT NULL
            );
            """
        )
        self.db.commit()

    # ---------- 写入 ----------
    def add_source(self, kind: str, label: str, text: str) -> int:
        chunks = chunk_text(text)
        cur = self.db.execute(
            "INSERT INTO sources(kind,label,created,raw_text,raw_chars,raw_bytes,est_tokens,n_chunks)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (kind, label, time.time(), text, len(text), len(text.encode("utf-8")),
             est_tokens(text), len(chunks)),
        )
        sid = int(cur.lastrowid)
        self.db.executemany(
            "INSERT INTO chunks(source_id, chunk_idx, content) VALUES(?,?,?)",
            [(sid, i, c) for i, c in enumerate(chunks)],
        )
        self.db.commit()
        return sid

    # ---------- 检索 ----------
    def search(self, query: str, limit: int = 5, source_id: int | None = None) -> list[dict]:
        terms = [t for t in query.replace('"', " ").split() if t]
        if not terms:
            return []
        rows: list[dict] = []
        # trigram 需要至少 3 字符的词；全部词都太短则走 LIKE 兜底
        if all(len(t) >= 3 for t in terms):
            match = " AND ".join(f'"{t}"' for t in terms)
            sql = ("SELECT source_id, chunk_idx, "
                   "snippet(chunks, 2, '«', '»', '…', 40) AS snip, bm25(chunks) AS score "
                   "FROM chunks WHERE chunks MATCH ?")
            args: list = [match]
            if source_id is not None:
                sql += " AND source_id = ?"
                args.append(source_id)
            sql += " ORDER BY score LIMIT ?"
            args.append(limit)
            try:
                rows = [dict(r) for r in self.db.execute(sql, args)]
            except sqlite3.OperationalError:
                rows = []
        if not rows:
            like = "%" + "%".join(terms) + "%"
            sql = ("SELECT source_id, chunk_idx, substr(content, 1, 400) AS snip, 0 AS score "
                   "FROM chunks WHERE content LIKE ?")
            args = [like]
            if source_id is not None:
                sql += " AND source_id = ?"
                args.append(source_id)
            sql += " LIMIT ?"
            args.append(limit)
            rows = [dict(r) for r in self.db.execute(sql, args)]
        # 回填标签
        for r in rows:
            s = self.db.execute("SELECT kind, label FROM sources WHERE id=?", (r["source_id"],)).fetchone()
            r["kind"] = s["kind"] if s else "?"
            r["label"] = s["label"] if s else "?"
        return rows

    # ---------- 读取/管理 ----------
    def get_source(self, sid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
        return dict(r) if r else None

    def list_sources(self, limit: int = 20) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT id, kind, label, created, raw_chars, est_tokens, n_chunks "
            "FROM sources ORDER BY id DESC LIMIT ?", (limit,))]

    def drop_source(self, sid: int) -> bool:
        self.db.execute("DELETE FROM chunks WHERE source_id=?", (sid,))
        cur = self.db.execute("DELETE FROM sources WHERE id=?", (sid,))
        self.db.commit()
        return cur.rowcount > 0

    # ---------- 统计 ----------
    def bump_returned(self, chars: int) -> None:
        self.db.execute(
            "INSERT INTO counters(key,value) VALUES('returned_chars',?) "
            "ON CONFLICT(key) DO UPDATE SET value=value+excluded.value", (chars,))
        self.db.commit()

    def stats(self) -> dict:
        agg = self.db.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(raw_chars),0) AS chars,"
            " COALESCE(SUM(raw_bytes),0) AS bytes, COALESCE(SUM(est_tokens),0) AS tokens,"
            " COALESCE(SUM(n_chunks),0) AS chunks FROM sources").fetchone()
        rc = self.db.execute("SELECT value FROM counters WHERE key='returned_chars'").fetchone()
        returned_chars = int(rc["value"]) if rc else 0
        returned_tokens = returned_chars // 3
        saved = max(0, agg["tokens"] - returned_tokens)
        pct = (saved / agg["tokens"] * 100) if agg["tokens"] else 0.0
        return {
            "sources": agg["n"], "raw_chars": agg["chars"], "raw_bytes": agg["bytes"],
            "indexed_tokens": agg["tokens"], "chunks": agg["chunks"],
            "returned_chars": returned_chars, "returned_tokens": returned_tokens,
            "saved_tokens": saved, "saved_pct": round(pct, 1),
        }

    def close(self) -> None:
        self.db.close()
