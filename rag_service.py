"""
运营决策大脑（ODB）- RAG 服务模块
将本地知识库升级为检索增强生成（RAG）：
1. 知识条目 / 上传文档 -> 文本分块（chunk）
2. 使用 OpenAI 兼容的 Embedding 接口向量化
3. 查询时做余弦相似度语义检索，返回 top-k 片段
4. 未配置 Embedding 或索引为空时，自动回退到关键词检索
"""

import logging
import math
import re
import sqlite3
import threading
import time
from datetime import datetime
from typing import Dict, List, Optional

import numpy as np

from db_schema import get_connection, get_db_path, init_database

logger = logging.getLogger('ODB_RAG')

DEFAULT_EMBEDDING_MODEL = 'text-embedding-3-small'
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 80
EMBED_BATCH_SIZE = 16
MIN_CHUNK_CHARS = 20
VECTOR_INDEX_TABLE = 'rag_chunks'

# 后台重建索引队列（避免增删改时阻塞 Streamlit 主线程）
_PENDING = []
_PENDING_LOCK = threading.Lock()
_WORKER = None
_WORKER_LOCK = threading.Lock()


def _ensure_worker() -> None:
    """确保后台索引工作线程在运行"""
    global _WORKER
    with _WORKER_LOCK:
        if _WORKER is not None and _WORKER.is_alive():
            return
        _WORKER = threading.Thread(target=_worker_loop, daemon=True, name='ODB_RAG_INDEXER')
        _WORKER.start()


def _worker_loop() -> None:
    """后台索引工作循环"""
    service = RAGService()
    while True:
        with _PENDING_LOCK:
            if not _PENDING:
                break
            item = _PENDING.pop(0)
        try:
            kind = item.get('kind')
            if kind == 'knowledge':
                service.index_knowledge(item.get('source_id'))
            elif kind == 'document':
                service.index_document(item.get('source_id'))
            elif kind == 'delete':
                service.delete_source(item.get('source_type'), item.get('source_id'))
        except Exception:
            logger.exception('后台索引任务失败: %s', item)
        finally:
            time.sleep(0.05)


def enqueue_reindex(kind: str, source_id: Optional[int] = None,
                    source_type: Optional[str] = None) -> None:
    """把索引任务放入后台队列（自动去重）"""
    item = {'kind': kind, 'source_id': source_id, 'source_type': source_type}
    with _PENDING_LOCK:
        for pending in _PENDING:
            if pending == item:
                return
        _PENDING.append(item)
    _ensure_worker()


class RAGService:
    """RAG 检索服务（向量化 + 语义检索）"""

    def __init__(self):
        init_database()
        self._ensure_tables()
        self._client = None
        self._config = None

    # ==================== 基础 ====================

    def _ensure_tables(self) -> None:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(f'''
        CREATE TABLE IF NOT EXISTS {VECTOR_INDEX_TABLE} (
            chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_type TEXT NOT NULL,
            source_id INTEGER NOT NULL,
            title TEXT DEFAULT '',
            chunk_index INTEGER DEFAULT 0,
            chunk_text TEXT NOT NULL,
            platform TEXT DEFAULT '',
            category TEXT DEFAULT '',
            priority INTEGER DEFAULT 0,
            embedding BLOB,
            embedding_model TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(source_type, source_id, chunk_index)
        )
        ''')
        cursor.execute(f'CREATE INDEX IF NOT EXISTS idx_rag_source ON {VECTOR_INDEX_TABLE}(source_type, source_id)')
        cursor.execute(f'CREATE INDEX IF NOT EXISTS idx_rag_platform ON {VECTOR_INDEX_TABLE}(platform)')
        cursor.execute(f'CREATE INDEX IF NOT EXISTS idx_rag_category ON {VECTOR_INDEX_TABLE}(category)')
        conn.commit()
        conn.close()

    def _get_config(self) -> Dict:
        from ai_service import load_ai_config
        self._config = load_ai_config()
        return self._config

    def _get_embedding_model(self) -> str:
        cfg = self._get_config()
        model = (cfg.get('embedding_model') or '').strip() or DEFAULT_EMBEDDING_MODEL
        return model

    def _get_client(self):
        """懒加载 OpenAI 兼容客户端"""
        if self._client is not None:
            return self._client
        cfg = self._get_config()
        if not cfg.get('api_key'):
            return None
        try:
            from openai import OpenAI
            self._client = OpenAI(
                api_key=cfg.get('api_key'),
                base_url=cfg.get('api_base') or 'https://api.openai.com/v1',
                timeout=cfg.get('timeout') or 180
            )
            return self._client
        except Exception as e:
            logger.warning('初始化 Embedding 客户端失败: %s', e)
            return None

    def reload(self) -> None:
        self._client = None
        self._config = None

    # ==================== 向量化 ====================

    def _embed_texts(self, texts: List[str]) -> Optional[np.ndarray]:
        """批量向量化，失败返回 None"""
        if not texts:
            return None
        client = self._get_client()
        if client is None:
            return None
        model = self._get_embedding_model()
        try:
            response = client.embeddings.create(model=model, input=texts)
            vectors = [item.embedding for item in response.data]
            if not vectors:
                return None
            return np.asarray(vectors, dtype=np.float32)
        except Exception as e:
            logger.warning('Embedding 调用失败（model=%s）: %s', model, e)
            return None

    def _embed_all(self, texts: List[str]) -> Optional[np.ndarray]:
        """分批向量化；任一批失败则整体返回 None（保证索引一致性）"""
        batches = []
        for i in range(0, len(texts), EMBED_BATCH_SIZE):
            batch = texts[i:i + EMBED_BATCH_SIZE]
            vec = self._embed_texts(batch)
            if vec is None:
                return None
            batches.append(vec)
        if not batches:
            return None
        if len(batches) == 1:
            return batches[0]
        return np.vstack(batches)

    def _embed_query(self, text: str) -> Optional[np.ndarray]:
        vec = self._embed_texts([text])
        if vec is None:
            return None
        return vec[0].astype(np.float32)

    # ==================== 分块 ====================

    @staticmethod
    def chunk_text(text: str, max_chars: int = DEFAULT_CHUNK_SIZE,
                   overlap: int = DEFAULT_CHUNK_OVERLAP) -> List[str]:
        """按段落/固定窗口切分文本"""
        if not text:
            return []
        paragraphs = [p.strip() for p in re.split(r'[\n\r]+', text) if p.strip()]
        chunks: List[str] = []
        for para in paragraphs:
            para = re.sub(r'[ \t]+', ' ', para).strip()
            if not para:
                continue
            if len(para) <= max_chars:
                chunks.append(para)
                continue
            start = 0
            while start < len(para):
                end = min(start + max_chars, len(para))
                chunks.append(para[start:end].strip())
                if end >= len(para):
                    break
                start = end - overlap
        return [c for c in chunks if len(c) >= MIN_CHUNK_CHARS]

    @staticmethod
    def _float_to_blob(vec: np.ndarray) -> bytes:
        return np.asarray(vec, dtype=np.float32).tobytes()

    @staticmethod
    def _blob_to_float(blob: bytes) -> np.ndarray:
        return np.frombuffer(blob, dtype=np.float32)

    # ==================== 索引构建 ====================

    def _store_chunks(self, pending: List[Dict]) -> Dict:
        """把待索引 chunk 向量化后写入 rag_chunks 表"""
        if not pending:
            return {'chunks': 0, 'embedded': 0}

        vectors = self._embed_all([p['chunk_text'] for p in pending])
        model = self._get_embedding_model() if vectors is not None else ''

        conn = get_connection()
        cursor = conn.cursor()
        embedded = 0
        try:
            for idx, p in enumerate(pending):
                blob = None
                if vectors is not None and idx < vectors.shape[0]:
                    blob = self._float_to_blob(vectors[idx])
                    embedded += 1
                cursor.execute(f'''
                INSERT OR REPLACE INTO {VECTOR_INDEX_TABLE}
                (source_type, source_id, title, chunk_index, chunk_text,
                 platform, category, priority, embedding, embedding_model, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ''', (
                    p['source_type'], p['source_id'], p['title'], p['chunk_index'],
                    p['chunk_text'], p.get('platform', ''), p.get('category', ''),
                    p.get('priority', 0), blob, model
                ))
            conn.commit()
        finally:
            conn.close()
        return {'chunks': len(pending), 'embedded': embedded}

    def index_knowledge(self, knowledge_id: Optional[int] = None) -> Dict:
        """重建知识条目索引：knowledge_id 为 None 时重建全部已启用条目"""
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if knowledge_id is not None:
            cursor.execute('''
                SELECT id, category, title, content, platform, priority, is_enabled
                FROM knowledge_base WHERE id = ?
            ''', (knowledge_id,))
        else:
            cursor.execute('''
                SELECT id, category, title, content, platform, priority, is_enabled
                FROM knowledge_base WHERE is_enabled = 1
            ''')
        rows = cursor.fetchall()

        pending: List[Dict] = []
        indexed = 0
        for row in rows:
            source_id = row['id']
            cursor.execute(
                f"DELETE FROM {VECTOR_INDEX_TABLE} WHERE source_type='knowledge' AND source_id=?",
                (source_id,)
            )
            if not row['is_enabled']:
                continue
            text = f"{row['title']}\n{row['content']}"
            chunks = self.chunk_text(text)
            if not chunks:
                continue
            for i, chunk in enumerate(chunks):
                pending.append({
                    'source_type': 'knowledge',
                    'source_id': source_id,
                    'title': row['title'],
                    'chunk_index': i,
                    'chunk_text': chunk,
                    'platform': row['platform'] or '',
                    'category': row['category'] or '',
                    'priority': row['priority'] or 0,
                })
            indexed += 1
        conn.commit()
        conn.close()

        result = self._store_chunks(pending)
        result['source'] = 'knowledge'
        result['items'] = indexed
        return result

    def index_document(self, doc_id: Optional[int] = None) -> Dict:
        """重建文档索引：doc_id 为 None 时重建全部文档"""
        from document_manager import DocumentManager
        doc_mgr = DocumentManager()
        docs = [doc_mgr.get_document(doc_id)] if doc_id is not None else doc_mgr.get_all_documents()
        docs = [d for d in docs if d]

        conn = get_connection()
        cursor = conn.cursor()

        pending: List[Dict] = []
        indexed = 0
        skipped = 0
        for doc in docs:
            source_id = doc['id']
            content = doc_mgr.get_document_content(source_id)
            # 未安装解析库时返回的占位提示不参与索引
            if not content or (content.startswith('[') and content.rstrip().endswith(']')):
                skipped += 1
                continue
            cursor.execute(
                f"DELETE FROM {VECTOR_INDEX_TABLE} WHERE source_type='document' AND source_id=?",
                (source_id,)
            )
            text = f"{doc.get('file_name', '')}\n{content}"
            chunks = self.chunk_text(text, max_chars=max(DEFAULT_CHUNK_SIZE, 600))
            if not chunks:
                skipped += 1
                continue
            for i, chunk in enumerate(chunks):
                pending.append({
                    'source_type': 'document',
                    'source_id': source_id,
                    'title': doc.get('file_name', ''),
                    'chunk_index': i,
                    'chunk_text': chunk,
                    'platform': doc.get('platform', '') or '',
                    'category': doc.get('category', '') or '',
                    'priority': 0,
                })
            indexed += 1
        conn.commit()
        conn.close()

        result = self._store_chunks(pending)
        result['source'] = 'document'
        result['items'] = indexed
        result['skipped'] = skipped
        return result

    def reindex_all(self) -> Dict:
        """重建全部索引（知识 + 文档）"""
        kb = self.index_knowledge()
        doc = self.index_document()
        return {
            'knowledge': kb,
            'document': doc,
            'chunks': kb.get('chunks', 0) + doc.get('chunks', 0),
            'embedded': kb.get('embedded', 0) + doc.get('embedded', 0),
            'items': kb.get('items', 0) + doc.get('items', 0),
        }

    def delete_source(self, source_type: str, source_id: Optional[int]) -> int:
        """删除某个来源的所有 chunk"""
        conn = get_connection()
        cursor = conn.cursor()
        if source_id is None:
            cursor.execute(f'DELETE FROM {VECTOR_INDEX_TABLE} WHERE source_type=?', (source_type,))
        else:
            cursor.execute(
                f'DELETE FROM {VECTOR_INDEX_TABLE} WHERE source_type=? AND source_id=?',
                (source_type, source_id)
            )
        affected = cursor.rowcount
        conn.commit()
        conn.close()
        return affected

    # ==================== 检索 ====================

    def _load_rows(self, platform: str = '', source_type: Optional[str] = None):
        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        query = f'SELECT * FROM {VECTOR_INDEX_TABLE} WHERE 1=1'
        params: List = []
        if platform:
            query += ' AND (platform = ? OR platform = "")'
            params.append(platform)
        if source_type:
            query += ' AND source_type = ?'
            params.append(source_type)
        query += ' ORDER BY source_type, source_id, chunk_index'
        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()
        return rows

    @staticmethod
    def _row_to_hit(row, score: float) -> Dict:
        return {
            'chunk_id': row['chunk_id'],
            'source_type': row['source_type'],
            'source_id': row['source_id'],
            'title': row['title'],
            'chunk_index': row['chunk_index'],
            'chunk_text': row['chunk_text'],
            'platform': row['platform'],
            'category': row['category'],
            'priority': row['priority'],
            'score': round(float(score), 4),
        }

    def _keyword_fallback(self, query: str, platform: str = '',
                          source_type: Optional[str] = None, top_k: int = 5) -> List[Dict]:
        """关键词回退检索：优先查知识库条目，其次查已有 chunk 文本"""
        hits: List[Dict] = []
        seen = set()

        from knowledge_manager import KnowledgeManager
        km = KnowledgeManager()
        for item in km.search_knowledge(query, platform=platform or '', is_enabled=1) or []:
            key = ('knowledge', item['id'])
            if key in seen:
                continue
            seen.add(key)
            hits.append({
                'chunk_id': None,
                'source_type': 'knowledge',
                'source_id': item['id'],
                'title': item['title'],
                'chunk_index': 0,
                'chunk_text': item.get('content', '')[:500],
                'platform': item.get('platform', ''),
                'category': item.get('category', ''),
                'priority': item.get('priority', 0),
                'score': 0.0,
            })
            if len(hits) >= top_k:
                return hits

        conn = get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        sql = f"SELECT * FROM {VECTOR_INDEX_TABLE} WHERE chunk_text LIKE ?"
        params: List = [f'%{query}%']
        if source_type:
            sql += ' AND source_type = ?'
            params.append(source_type)
        if platform:
            sql += ' AND (platform = ? OR platform = "")'
            params.append(platform)
        sql += ' LIMIT 50'
        cursor.execute(sql, params)
        for row in cursor.fetchall():
            key = (row['source_type'], row['source_id'])
            if key in seen:
                continue
            seen.add(key)
            hits.append(self._row_to_hit(row, 0.0))
            if len(hits) >= top_k:
                break
        conn.close()
        return hits

    def search(self, query: str, top_k: int = 5, platform: str = '',
               source_type: Optional[str] = None, min_score: float = 0.0,
               use_keyword_fallback: bool = True) -> List[Dict]:
        """语义检索，失败时回退关键词"""
        query = (query or '').strip()
        if not query:
            return []

        rows = self._load_rows(platform=platform, source_type=source_type)
        query_vec = self._embed_query(query)

        if query_vec is not None:
            scored = []
            for row in rows:
                blob = row['embedding']
                if not blob:
                    continue
                try:
                    vec = self._blob_to_float(blob)
                except Exception:
                    continue
                if vec.shape[0] != query_vec.shape[0]:
                    continue
                denom = float(np.linalg.norm(query_vec) * np.linalg.norm(vec))
                if denom == 0:
                    continue
                score = float(np.dot(query_vec, vec) / denom)
                if score >= min_score:
                    scored.append((score, row))
            scored.sort(key=lambda x: x[0], reverse=True)

            # 同一来源去重，保留最高分 chunk
            deduped = []
            seen = set()
            for score, row in scored:
                key = (row['source_type'], row['source_id'])
                if key in seen:
                    continue
                seen.add(key)
                deduped.append(self._row_to_hit(row, score))
                if len(deduped) >= top_k:
                    break
            if deduped:
                return deduped

        if not use_keyword_fallback:
            return []
        return self._keyword_fallback(query, platform=platform, source_type=source_type, top_k=top_k)

    def build_context(self, query: str, platform: str = '', top_k: int = 3,
                      max_chars: int = 1500) -> str:
        """把检索结果拼成给 LLM 的知识上下文"""
        hits = self.search(query, top_k=top_k, platform=platform)
        if not hits:
            return ''

        lines = []
        total = 0
        for hit in hits:
            prefix = '[文档]' if hit['source_type'] == 'document' else f"[{hit.get('category') or '知识'}]"
            title = hit.get('title') or f"来源{hit['source_id']}"
            snippet = (hit.get('chunk_text') or '').strip()
            if max_chars > 0:
                snippet = snippet[:max_chars]
            line = f"- {prefix} {title}: {snippet}"
            lines.append(line)
            total += len(line)
            if max_chars > 0 and total >= max_chars:
                break
        return '\n'.join(lines)

    def get_index_stats(self) -> Dict:
        """索引统计信息，供界面展示"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(f'SELECT COUNT(*) FROM {VECTOR_INDEX_TABLE}')
        total = cursor.fetchone()[0] or 0
        cursor.execute(f"SELECT COUNT(*) FROM {VECTOR_INDEX_TABLE} WHERE embedding IS NOT NULL")
        embedded = cursor.fetchone()[0] or 0
        cursor.execute(f"SELECT COUNT(DISTINCT embedding_model) FROM {VECTOR_INDEX_TABLE} WHERE embedding_model != ''")
        models = cursor.fetchone()[0] or 0
        cursor.execute(
            f"SELECT source_type, COUNT(*) FROM {VECTOR_INDEX_TABLE} GROUP BY source_type"
        )
        by_source = {row[0]: row[1] for row in cursor.fetchall()}
        conn.close()
        return {
            'total': total,
            'embedded': embedded,
            'pending': total - embedded,
            'models': models,
            'by_source': by_source,
        }

    def test_embeddings(self) -> Dict:
        """测试 Embedding 配置是否可用"""
        vec = self._embed_query('测试向量')
        if vec is None:
            return {'success': False, 'message': 'Embedding 调用失败，请检查 API Key / Base URL / Embedding 模型'}
        return {'success': True, 'message': f'Embedding 可用，维度: {int(vec.shape[0])}', 'dim': int(vec.shape[0])}


# ==================== 单例 ====================

_rag_service = None


def get_rag_service() -> RAGService:
    """获取 RAG 服务单例"""
    global _rag_service
    if _rag_service is None:
        _rag_service = RAGService()
    return _rag_service