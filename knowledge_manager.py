"""
运营决策大脑（ODB）- 知识库管理模块
负责规则、策略、运营知识的管理
"""

import sqlite3
from datetime import datetime
from typing import List, Dict, Optional
from db_schema import get_connection, init_database


def _enqueue_rag(kind: str, source_id: Optional[int] = None,
                 source_type: Optional[str] = None) -> None:
    """知识/文档变更后异步同步 RAG 索引（失败不影响主流程）"""
    try:
        from rag_service import enqueue_reindex
        enqueue_reindex(kind, source_id=source_id, source_type=source_type)
    except Exception:
        pass


class KnowledgeManager:
    """知识库管理器"""

    def __init__(self):
        init_database()

    def create_knowledge(self, category: str, title: str, content: str,
                         platform: str = '', priority: int = 0,
                         is_enabled: int = 1) -> int:
        """创建知识条目"""
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute('''
            INSERT INTO knowledge_base (category, title, content, platform, priority, is_enabled)
            VALUES (?, ?, ?, ?, ?, ?)
            ''', (category, title, content, platform, priority, is_enabled))

            knowledge_id = cursor.lastrowid
            conn.commit()
            _enqueue_rag('knowledge', source_id=knowledge_id)
            return knowledge_id
        except Exception as e:
            return None
        finally:
            conn.close()

    def update_knowledge(self, knowledge_id: int, **kwargs) -> bool:
        """更新知识条目"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM knowledge_base WHERE id = ?", (knowledge_id,))
        item = cursor.fetchone()

        if not item:
            conn.close()
            return False

        update_fields = []
        update_values = []

        for key in ['category', 'title', 'content', 'platform', 'priority', 'is_enabled']:
            if key in kwargs:
                update_fields.append(f'{key} = ?')
                update_values.append(kwargs[key])

        if not update_fields:
            conn.close()
            return False

        update_fields.append('updated_at = ?')
        update_values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        update_values.append(knowledge_id)

        cursor.execute(f'''
        UPDATE knowledge_base
        SET {', '.join(update_fields)}
        WHERE id = ?
        ''', update_values)

        conn.commit()
        _enqueue_rag('knowledge', source_id=knowledge_id)
        conn.close()
        return True

    def delete_knowledge(self, knowledge_id: int) -> bool:
        """删除知识条目"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM knowledge_base WHERE id = ?", (knowledge_id,))
        affected = cursor.rowcount

        conn.commit()
        _enqueue_rag('delete', source_id=knowledge_id, source_type='knowledge')
        conn.close()
        return affected > 0

    def get_knowledge_by_id(self, knowledge_id: int) -> Optional[Dict]:
        """根据ID获取知识"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, category, title, content, platform, priority, is_enabled,
               created_at, updated_at
        FROM knowledge_base
        WHERE id = ?
        ''', (knowledge_id,))

        row = cursor.fetchone()
        conn.close()

        if not row:
            return None

        return self._row_to_dict(row)

    def get_all_knowledge(self, category: str = '', platform: str = '',
                          is_enabled: int = None) -> List[Dict]:
        """获取所有知识"""
        conn = get_connection()
        cursor = conn.cursor()

        query = '''
        SELECT id, category, title, content, platform, priority, is_enabled,
               created_at, updated_at
        FROM knowledge_base
        WHERE 1=1
        '''
        params = []

        if category:
            query += ' AND category = ?'
            params.append(category)

        if platform:
            query += ' AND (platform = ? OR platform = "")'
            params.append(platform)

        if is_enabled is not None:
            query += ' AND is_enabled = ?'
            params.append(is_enabled)

        query += ' ORDER BY category, priority DESC, created_at DESC'

        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def get_categories(self) -> List[str]:
        """获取所有分类（优先从 knowledge_categories 表读取，回退到 knowledge_base 去重）"""
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute('SELECT name FROM knowledge_categories ORDER BY sort_order, name')
            rows = cursor.fetchall()
            if rows:
                return [row[0] for row in rows]
        except sqlite3.OperationalError:
            pass  # 表不存在时回退

        cursor.execute('SELECT DISTINCT category FROM knowledge_base ORDER BY category')
        rows = cursor.fetchall()
        conn.close()
        return [row[0] for row in rows]

    def create_category(self, name: str, sort_order: int = 0) -> Optional[int]:
        """创建自定义分类"""
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("INSERT OR IGNORE INTO knowledge_categories (name, sort_order) VALUES (?, ?)",
                           (name, sort_order))
            conn.commit()
            return cursor.lastrowid
        except Exception:
            return None
        finally:
            conn.close()

    def delete_category(self, name: str) -> bool:
        """删除分类（仅从分类表删除，不影响已有知识条目）"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM knowledge_categories WHERE name = ?", (name,))
        affected = cursor.rowcount
        conn.commit()
        conn.close()
        return affected > 0

    def get_category_usage(self, name: str) -> int:
        """获取分类下知识条目数量"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM knowledge_base WHERE category = ?", (name,))
        count = cursor.fetchone()[0]
        conn.close()
        return count

    def search_knowledge(self, keyword: str, platform: str = '',
                         is_enabled: int = None) -> List[Dict]:
        """搜索知识"""
        conn = get_connection()
        cursor = conn.cursor()

        query = '''
        SELECT id, category, title, content, platform, priority, is_enabled,
               created_at, updated_at
        FROM knowledge_base
        WHERE (title LIKE ? OR content LIKE ? OR category LIKE ?)
        '''
        params = [f'%{keyword}%', f'%{keyword}%', f'%{keyword}%']

        if platform:
            query += ' AND (platform = ? OR platform = "")'
            params.append(platform)

        if is_enabled is not None:
            query += ' AND is_enabled = ?'
            params.append(is_enabled)

        query += ' ORDER BY priority DESC'

        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def get_knowledge_by_platform(self, platform: str) -> List[Dict]:
        """获取指定平台的知识"""
        return self.get_all_knowledge(platform=platform)

    def get_statistics(self) -> Dict:
        """获取知识库统计"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM knowledge_base")
        total = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM knowledge_base WHERE is_enabled = 1")
        enabled = cursor.fetchone()[0]

        cursor.execute('''
        SELECT category, COUNT(*) as count
        FROM knowledge_base
        GROUP BY category
        ORDER BY count DESC
        ''')
        category_stats = {row[0]: row[1] for row in cursor.fetchall()}

        cursor.execute('''
        SELECT platform, COUNT(*) as count
        FROM knowledge_base
        WHERE platform != ''
        GROUP BY platform
        ''')
        platform_stats = {row[0]: row[1] for row in cursor.fetchall()}

        conn.close()

        return {
            'total': total,
            'enabled': enabled,
            'disabled': total - enabled,
            'category_stats': category_stats,
            'platform_stats': platform_stats
        }

    def _row_to_dict(self, row) -> Dict:
        """将数据库行转换为字典"""
        return {
            'id': row[0],
            'category': row[1],
            'title': row[2],
            'content': row[3],
            'platform': row[4],
            'priority': row[5],
            'is_enabled': row[6],
            'created_at': row[7],
            'updated_at': row[8]
        }