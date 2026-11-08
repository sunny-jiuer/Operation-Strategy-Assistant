"""
文档管理模块 - 知识库文档上传与管理
支持 PDF、Word、Excel、TXT 等格式
为后续 AI 对接预留接口
"""

import sqlite3
import os
import re
import json
import shutil
from datetime import datetime
from typing import Optional, List, Dict, BinaryIO
from db_schema import get_db_path, init_database, get_data_dir


def _enqueue_rag(kind: str, source_id: Optional[int] = None,
                 source_type: Optional[str] = None) -> None:
    """文档/知识变更后异步同步 RAG 索引（失败不影响主流程）"""
    try:
        from rag_service import enqueue_reindex
        enqueue_reindex(kind, source_id=source_id, source_type=source_type)
    except Exception:
        pass


def _split_tags(s: str) -> List[str]:
    """统一按英文逗号 ',' 或中文逗号 '，' 分割标签，返回去重去空列表"""
    if not s:
        return []
    parts = re.split(r'[,，]', s)
    return list({p.strip() for p in parts if p.strip()})

UPLOAD_DIR = os.path.join(get_data_dir(), 'uploads')
ALLOWED_EXTENSIONS = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.txt', '.md', '.csv'}
MAX_FILE_SIZE = 50 * 1024 * 1024  # 单文件大小上限 50MB；设为 0 表示不限制


def get_connection():
    """获取数据库连接"""
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


class DocumentManager:
    def __init__(self):
        init_database()
        self._ensure_table()
        os.makedirs(UPLOAD_DIR, exist_ok=True)

    def _ensure_table(self):
        """确保documents表存在（独立于init_database，防止缓存问题）"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_name TEXT NOT NULL,
            file_path TEXT NOT NULL,
            file_size INTEGER DEFAULT 0,
            file_ext TEXT,
            category TEXT DEFAULT '其他',
            platform TEXT,
            description TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            upload_status TEXT DEFAULT 'completed',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')
        # 兼容旧表：添加 tags 列
        try:
            cursor.execute("ALTER TABLE documents ADD COLUMN tags TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass  # 列已存在
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_documents_category ON documents(category)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_documents_platform ON documents(platform)')
        conn.commit()
        conn.close()

    def upload_document(self, file_name: str, file_data: bytes,
                        category: str = "其他",
                        platform: str = "",
                        description: str = "",
                        tags: str = "") -> Optional[int]:
        """
        上传文档
        :param file_name: 文件名
        :param file_data: 文件二进制数据
        :param category: 分类
        :param platform: 适用平台
        :param description: 描述
        :param tags: 标签（逗号分隔）
        :return: 文档ID
        """
        ext = os.path.splitext(file_name)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(f"不支持的文件格式: {ext}，允许: {', '.join(ALLOWED_EXTENSIONS)}")

        if MAX_FILE_SIZE > 0 and len(file_data) > MAX_FILE_SIZE:
            raise ValueError(f"文件过大: {len(file_data)/1024/1024:.1f}MB")

        # 生成安全存储路径
        unique_name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file_name}"
        file_path = os.path.join(UPLOAD_DIR, unique_name)

        with open(file_path, 'wb') as f:
            f.write(file_data)

        file_size = len(file_data)

        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute('''
            INSERT INTO documents (file_name, file_path, file_size, file_ext,
                                    category, platform, description, tags, upload_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'completed')
            ''', (file_name, file_path, file_size, ext, category, platform, description, tags))

            doc_id = cursor.lastrowid
            conn.commit()
            _enqueue_rag('document', source_id=doc_id)
            # 同步更新标签池使用统计
            if tags and tags.strip():
                self.increment_tag_usage(_split_tags(tags))
            return doc_id
        except Exception as e:
            # 清理已上传文件
            if os.path.exists(file_path):
                os.remove(file_path)
            raise e
        finally:
            conn.close()

    def get_document(self, doc_id: int) -> Optional[Dict]:
        """根据ID获取文档"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_documents_by_names(self, names: List[str]) -> List[Dict]:
        """按文件名批量查询已存在的文档（用于重复文件检测）
        :param names: 文件名列表
        :return: 命中的文档列表 [{id, file_name, file_path, file_size}, ...]
        """
        names = [n for n in names if n]
        if not names:
            return []
        conn = get_connection()
        cursor = conn.cursor()
        placeholders = ','.join('?' * len(names))
        cursor.execute(
            f"SELECT id, file_name, file_path, file_size FROM documents "
            f"WHERE file_name IN ({placeholders})", names
        )
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows

    def compute_file_md5(self, file_path: str) -> Optional[str]:
        """计算已存储文件的 MD5（用于内容级重复检测），文件不存在返回 None"""
        import hashlib
        if not file_path or not os.path.exists(file_path):
            return None
        h = hashlib.md5()
        try:
            with open(file_path, 'rb') as f:
                for chunk in iter(lambda: f.read(65536), b''):
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return None

    def get_all_documents(self, category: str = None,
                          platform: str = None,
                          tag: str = None) -> List[Dict]:
        """获取所有文档"""
        conn = get_connection()
        cursor = conn.cursor()

        query = "SELECT * FROM documents WHERE 1=1"
        params = []

        if category:
            query += " AND category = ?"
            params.append(category)
        if platform:
            query += " AND platform = ?"
            params.append(platform)
        if tag:
            query += " AND (tags LIKE ? OR tags LIKE ? OR tags = ?)"
            like_tag = f"%{tag}%"
            params.extend([like_tag, like_tag, tag])

        query += " ORDER BY created_at DESC"

        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def update_document(self, doc_id: int, **kwargs) -> bool:
        """更新文档信息（category/platform/description/tags）"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM documents WHERE id = ?", (doc_id,))
        if not cursor.fetchone():
            conn.close()
            return False

        update_fields = []
        update_values = []
        for key in ['category', 'platform', 'description', 'tags']:
            if key in kwargs:
                update_fields.append(f'{key} = ?')
                update_values.append(kwargs[key])

        if not update_fields:
            conn.close()
            return False

        update_fields.append('updated_at = CURRENT_TIMESTAMP')
        update_values.append(doc_id)

        cursor.execute(f"UPDATE documents SET {', '.join(update_fields)} WHERE id = ?", update_values)
        conn.commit()
        _enqueue_rag('document', source_id=doc_id)
        conn.close()
        return True

    def get_all_tags(self) -> List[str]:
        """获取所有标签（从 documents 表扫描，保留旧逻辑作补充来源）"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT tags FROM documents WHERE tags != '' AND tags IS NOT NULL")
        rows = cursor.fetchall()
        conn.close()

        all_tags = set()
        for row in rows:
            for tag in _split_tags(row[0]):
                all_tags.add(tag)
        return sorted(list(all_tags))

    # ========== 预设文档标签池（CRUD） ==========

    def _ensure_tag_pool_table(self):
        """确保预设标签池表存在（幂等迁移）"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS doc_tag_pool (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tag_name TEXT NOT NULL UNIQUE,
            color TEXT DEFAULT '#1565c0',
            sort_order INTEGER DEFAULT 0,
            usage_count INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_tag_pool_name ON doc_tag_pool(tag_name)')
        conn.commit()
        conn.close()

    def list_tag_pool(self, include_from_docs=True) -> List[Dict]:
        """获取预设标签池。include_from_docs=True 时同时合并 documents 表中已存在但未入池的标签"""
        self._ensure_tag_pool_table()
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, tag_name, color, sort_order, usage_count, created_at "
            "FROM doc_tag_pool ORDER BY sort_order ASC, tag_name ASC"
        )
        pool = [dict(r) for r in cursor.fetchall()]
        pool_names = {t['tag_name'] for t in pool}
        conn.close()

        if include_from_docs:
            # 从 documents 扫描所有出现过的标签，未入池的自动追加
            doc_tags = self.get_all_tags()
            for t in doc_tags:
                if t not in pool_names:
                    pool.append({
                        'id': None,
                        'tag_name': t,
                        'color': '#94a3b8',
                        'sort_order': 999,
                        'usage_count': 0,
                        'created_at': None,
                    })
        return pool

    def create_tag(self, tag_name: str, color: str = '#1565c0', sort_order: int = 0) -> Optional[int]:
        """新增预设标签。若标签名已存在于池则返回 None（视为失败），若已在 documents 中但未入池则合并入池"""
        tag_name = tag_name.strip()
        if not tag_name:
            return None
        self._ensure_tag_pool_table()
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO doc_tag_pool (tag_name, color, sort_order) VALUES (?, ?, ?)",
                (tag_name, color, sort_order)
            )
            tid = cursor.lastrowid
            conn.commit()
            return tid
        except sqlite3.IntegrityError:
            return None
        finally:
            conn.close()

    def rename_tag(self, tag_id: int, new_name: str) -> bool:
        """重命名预设标签（同时更新 documents.tags 里对应的标签）"""
        new_name = new_name.strip()
        if not new_name:
            return False
        self._ensure_tag_pool_table()
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT tag_name FROM doc_tag_pool WHERE id = ?", (tag_id,))
            row = cursor.fetchone()
            if not row:
                return False
            old_name = row[0]
            if old_name == new_name:
                return True
            cursor.execute("UPDATE doc_tag_pool SET tag_name = ? WHERE id = ?", (new_name, tag_id))
            # 同步更新 documents.tags 中出现的旧名称
            cursor.execute("SELECT id, tags FROM documents WHERE tags != '' AND tags IS NOT NULL")
            for doc_id, tags_str in cursor.fetchall():
                parts = _split_tags(tags_str)
                new_parts = [new_name if t == old_name else t for t in parts]
                if new_parts != parts:
                    cursor.execute("UPDATE documents SET tags = ? WHERE id = ?",
                                   (', '.join(new_parts), doc_id))
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False
        finally:
            conn.close()

    def update_tag_color(self, tag_id: int, color: str) -> bool:
        """更新标签颜色"""
        self._ensure_tag_pool_table()
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE doc_tag_pool SET color = ? WHERE id = ?", (color, tag_id))
        changed = cursor.rowcount
        conn.commit()
        conn.close()
        return changed > 0

    def delete_tag(self, tag_id: int, purge_from_docs: bool = False) -> bool:
        """删除预设标签。

        purge_from_docs=True 时同时从 documents.tags 中移除该标签，
        否则只删除池中的定义（documents 里的旧数据保留为自由文本标签）。
        """
        self._ensure_tag_pool_table()
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT tag_name FROM doc_tag_pool WHERE id = ?", (tag_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return False
        tag_name = row[0]
        cursor.execute("DELETE FROM doc_tag_pool WHERE id = ?", (tag_id,))
        if purge_from_docs:
            cursor.execute("SELECT id, tags FROM documents WHERE tags != '' AND tags IS NOT NULL")
            for doc_id, tags_str in cursor.fetchall():
                parts = [t for t in _split_tags(tags_str) if t != tag_name]
                cursor.execute("UPDATE documents SET tags = ? WHERE id = ?",
                               (', '.join(parts), doc_id))
        conn.commit()
        conn.close()
        return True

    def increment_tag_usage(self, tag_names: List[str]):
        """批量增加标签使用次数（上传/编辑文档后调用）"""
        if not tag_names:
            return
        self._ensure_tag_pool_table()
        conn = get_connection()
        cursor = conn.cursor()
        for name in set(tag_names):
            try:
                cursor.execute(
                    "INSERT OR IGNORE INTO doc_tag_pool (tag_name, usage_count) VALUES (?, 0)",
                    (name.strip(),)
                )
                cursor.execute(
                    "UPDATE doc_tag_pool SET usage_count = usage_count + 1 WHERE tag_name = ?",
                    (name.strip(),)
                )
            except Exception:
                pass
        conn.commit()
        conn.close()

    def merge_docs_tags_into_pool(self) -> int:
        """把 documents 表中已出现但未入池的所有标签合并入池，同时刷新 usage_count。
        返回本次实际新增的标签数量。"""
        doc_tags = self.get_all_tags()
        self._ensure_tag_pool_table()
        conn = get_connection()
        cursor = conn.cursor()

        # 先拉出现有池标签集合，避免对已有标签做 SQL 匹配
        cursor.execute("SELECT tag_name FROM doc_tag_pool")
        pool_names = {r[0] for r in cursor.fetchall()}

        created = 0
        for t in doc_tags:
            if t in pool_names:
                continue
            try:
                cursor.execute(
                    "INSERT INTO doc_tag_pool (tag_name, usage_count) VALUES (?, 0)",
                    (t,)
                )
                created += 1
                pool_names.add(t)
            except sqlite3.IntegrityError:
                # UNIQUE 冲突（并发），忽略
                pass

        # 对所有 doc_tags 刷新 usage_count（用精确匹配，不是 LIKE 子串匹配）
        for t in doc_tags:
            count = 0
            cursor.execute("SELECT tags FROM documents WHERE tags != '' AND tags IS NOT NULL")
            for row in cursor.fetchall():
                parts = _split_tags(row[0])
                if t in parts:
                    count += 1
            cursor.execute(
                "UPDATE doc_tag_pool SET usage_count = ? WHERE tag_name = ?",
                (count, t)
            )

        conn.commit()
        conn.close()
        return created

    def get_document_content(self, doc_id: int) -> Optional[str]:
        """
        获取文档文本内容（为AI对接预留接口）
        支持 TXT、MD、CSV 直接读取
        PDF/Word/Excel 需要额外解析库
        """
        doc = self.get_document(doc_id)
        if not doc:
            return None

        ext = doc['file_ext']
        file_path = doc['file_path']

        if not os.path.exists(file_path):
            return None

        # TXT/MD/CSV 直接读取
        if ext in {'.txt', '.md', '.csv'}:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                return f.read()

        # PDF 解析（预留，需安装 PyPDF2）
        if ext == '.pdf':
            try:
                from PyPDF2 import PdfReader
                reader = PdfReader(file_path)
                text = ""
                for page in reader.pages:
                    text += page.extract_text() or ""
                return text
            except ImportError:
                return f"[PDF文档: {doc['file_name']} - 需安装 PyPDF2 解析]"

        # Word 解析（预留，需安装 python-docx）
        if ext in {'.doc', '.docx'}:
            try:
                from docx import Document
                doc_obj = Document(file_path)
                text = "\n".join([para.text for para in doc_obj.paragraphs])
                return text
            except ImportError:
                return f"[Word文档: {doc['file_name']} - 需安装 python-docx 解析]"

        # Excel 解析（预留，需安装 openpyxl）
        if ext in {'.xls', '.xlsx'}:
            try:
                import pandas as pd
                df = pd.read_excel(file_path)
                return df.to_string()
            except ImportError:
                return f"[Excel文档: {doc['file_name']} - 需安装 openpyxl 解析]"

        return f"[不支持的文档格式: {ext}]"

    def delete_document(self, doc_id: int) -> bool:
        """删除文档"""
        doc = self.get_document(doc_id)
        if not doc:
            return False

        # 删除文件
        if os.path.exists(doc['file_path']):
            os.remove(doc['file_path'])

        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        conn.commit()
        _enqueue_rag('delete', source_id=doc_id, source_type='document')
        conn.close()
        return True

    def get_statistics(self) -> Dict:
        """获取文档统计"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM documents")
        total = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM documents WHERE upload_status = 'completed'")
        completed = cursor.fetchone()[0]

        cursor.execute("SELECT SUM(file_size) FROM documents WHERE upload_status = 'completed'")
        total_size = cursor.fetchone()[0] or 0

        cursor.execute("SELECT category, COUNT(*) as cnt FROM documents GROUP BY category")
        category_stats = {row[0]: row[1] for row in cursor.fetchall()}

        conn.close()

        return {
            'total': total,
            'completed': completed,
            'total_size': total_size,
            'category_stats': category_stats
        }

    def get_file_preview(self, doc_id: int, max_chars: int = 500) -> str:
        """获取文档预览内容（前500字）"""
        content = self.get_document_content(doc_id)
        if not content:
            return "无法预览"
        return content[:max_chars] + ("..." if len(content) > max_chars else "")