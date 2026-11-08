"""
运营决策大脑（ODB）- 选题库管理模块
负责内容选题的创建、管理、筛选和状态追踪
"""

import sqlite3
from datetime import datetime
from typing import List, Dict, Optional
from db_schema import get_connection, init_database


# 选题状态常量
TOPIC_STATUS = {
    'idea': '💡 灵感',
    'planned': '📋 待创作',
    'creating': '🎬 创作中',
    'published': '✅ 已发布',
    'archived': '📦 已归档',
}

TOPIC_SOURCE = {
    'manual': '✍️ 手动',
    'ai': '🤖 AI生成',
    'trending': '🔥 热点',
}

TOPIC_PRIORITY = {
    0: '普通',
    1: '高',
    2: '极高',
    3: '紧急',
}


class TopicManager:
    """选题库管理器"""

    def __init__(self):
        init_database()

    def get_all_topics(self, platform: str = '', category: str = '',
                       status: str = '', search: str = '',
                       account_id: int = None) -> List[Dict]:
        """获取选题列表（支持多维度筛选）"""
        conn = get_connection()
        cursor = conn.cursor()

        conditions = []
        params = []

        if platform:
            conditions.append("t.platform = ?")
            params.append(platform)
        if category:
            conditions.append("t.category = ?")
            params.append(category)
        if status:
            conditions.append("t.status = ?")
            params.append(status)
        if search:
            conditions.append("(t.title LIKE ? OR t.description LIKE ? OR t.tags LIKE ?)")
            search_pattern = f"%{search}%"
            params.extend([search_pattern, search_pattern, search_pattern])
        if account_id:
            conditions.append("t.account_id = ?")
            params.append(account_id)

        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""

        cursor.execute(f'''
            SELECT t.*, a.account_name, a.platform as account_platform,
                   ct.type_name as content_type_name
            FROM topics t
            LEFT JOIN accounts a ON t.account_id = a.id
            LEFT JOIN content_types ct ON t.content_type_id = ct.id
            {where_clause}
            ORDER BY t.priority DESC, t.created_at DESC
        ''', params)
        rows = cursor.fetchall()
        conn.close()

        topics = []
        for row in rows:
            topics.append({
                'id': row[0],
                'title': row[1],
                'platform': row[2] or '',
                'content_type_id': row[3],
                'category': row[4],
                'description': row[5],
                'source': row[6],
                'status': row[7],
                'tags': row[8] or '',
                'priority': row[9],
                'account_id': row[10],
                'performance_note': row[11] or '',
                'created_at': row[12],
                'updated_at': row[13],
                'account_name': row[14] if len(row) > 14 else None,
                'account_platform': row[15] if len(row) > 15 else None,
                'content_type_name': row[16] if len(row) > 16 else None,
            })
        return topics

    def get_topic(self, topic_id: int) -> Optional[Dict]:
        """获取单个选题详情"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT t.*, a.account_name, ct.type_name as content_type_name
            FROM topics t
            LEFT JOIN accounts a ON t.account_id = a.id
            LEFT JOIN content_types ct ON t.content_type_id = ct.id
            WHERE t.id = ?
        ''', (topic_id,))
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        return {
            'id': row[0], 'title': row[1], 'platform': row[2] or '',
            'content_type_id': row[3], 'category': row[4], 'description': row[5],
            'source': row[6], 'status': row[7], 'tags': row[8] or '',
            'priority': row[9], 'account_id': row[10], 'performance_note': row[11] or '',
            'created_at': row[12], 'updated_at': row[13],
            'account_name': row[14] if len(row) > 14 else None,
            'content_type_name': row[15] if len(row) > 15 else None,
        }

    def create_topic(self, title: str, platform: str = '', content_type_id: int = None,
                     category: str = '通用', description: str = '', source: str = 'manual',
                     tags: str = '', priority: int = 0, account_id: int = None) -> int:
        """创建选题"""
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute('''
                INSERT INTO topics (title, platform, content_type_id, category, description,
                                   source, status, tags, priority, account_id)
                VALUES (?, ?, ?, ?, ?, ?, 'idea', ?, ?, ?)
            ''', (title, platform, content_type_id, category, description,
                  source, tags, priority, account_id))
            conn.commit()
            return cursor.lastrowid
        except Exception:
            return None
        finally:
            conn.close()

    def update_topic(self, topic_id: int, **kwargs) -> bool:
        """更新选题"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM topics WHERE id = ?", (topic_id,))
        if not cursor.fetchone():
            conn.close()
            return False

        allowed = ['title', 'platform', 'content_type_id', 'category', 'description',
                    'source', 'status', 'tags', 'priority', 'account_id', 'performance_note']
        fields, values = [], []
        for key in allowed:
            if key in kwargs:
                fields.append(f'{key} = ?')
                values.append(kwargs[key])
        if not fields:
            conn.close()
            return False
        fields.append("updated_at = ?")
        values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        values.append(topic_id)
        cursor.execute(f"UPDATE topics SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
        conn.close()
        return True

    def delete_topic(self, topic_id: int) -> bool:
        """删除选题"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM topics WHERE id = ?", (topic_id,))
        conn.commit()
        conn.close()
        return cursor.rowcount > 0

    def batch_update_status(self, topic_ids: List[int], status: str) -> int:
        """批量更新选题状态"""
        if not topic_ids:
            return 0
        conn = get_connection()
        cursor = conn.cursor()
        placeholders = ','.join('?' * len(topic_ids))
        cursor.execute(
            f"UPDATE topics SET status = ?, updated_at = ? WHERE id IN ({placeholders})",
            [status, datetime.now().strftime('%Y-%m-%d %H:%M:%S')] + topic_ids
        )
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        return affected

    def batch_delete(self, topic_ids: List[int]) -> int:
        """批量删除选题"""
        if not topic_ids:
            return 0
        conn = get_connection()
        cursor = conn.cursor()
        placeholders = ','.join('?' * len(topic_ids))
        cursor.execute(f"DELETE FROM topics WHERE id IN ({placeholders})", topic_ids)
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        return affected

    def get_categories(self) -> List[str]:
        """获取所有已使用的分类"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT category FROM topics ORDER BY category")
        rows = cursor.fetchall()
        conn.close()
        return [row[0] for row in rows if row[0]]

    def get_stats(self) -> Dict:
        """获取选题统计"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM topics")
        total = cursor.fetchone()[0]
        cursor.execute("SELECT status, COUNT(*) FROM topics GROUP BY status")
        by_status = {row[0]: row[1] for row in cursor.fetchall()}
        cursor.execute("SELECT platform, COUNT(*) FROM topics WHERE platform != '' GROUP BY platform")
        by_platform = {row[0]: row[1] for row in cursor.fetchall()}
        conn.close()
        return {'total': total, 'by_status': by_status, 'by_platform': by_platform}

    def get_linked_tasks_map(self, topic_ids: List[int]) -> Dict[int, Dict]:
        """批量获取选题关联的最新任务（模块联动：选题→任务分配 状态展示）

        返回 {topic_id: {task_id, task_name, plan_date, status, plan_quantity, submitted_quantity}}
        """
        if not topic_ids:
            return {}
        conn = get_connection()
        cursor = conn.cursor()
        placeholders = ','.join('?' * len(topic_ids))
        cursor.execute(f'''
            SELECT topic_id, id, task_name, plan_date, status, plan_quantity, submitted_quantity
            FROM task_plans
            WHERE topic_id IN ({placeholders})
            ORDER BY created_at DESC
        ''', topic_ids)
        result = {}
        for row in cursor.fetchall():
            tid = row[0]
            if tid not in result:  # 每个选题只取最新创建的任务
                result[tid] = {
                    'task_id': row[1],
                    'task_name': row[2],
                    'plan_date': row[3],
                    'status': row[4],
                    'plan_quantity': row[5],
                    'submitted_quantity': row[6],
                }
        conn.close()
        return result

    def count_linked_tasks(self, topic_ids: List[int]) -> int:
        """统计已有任务关联的选题数量（用于批量转任务跳过判断）"""
        if not topic_ids:
            return 0
        conn = get_connection()
        cursor = conn.cursor()
        placeholders = ','.join('?' * len(topic_ids))
        cursor.execute(
            f"SELECT COUNT(DISTINCT topic_id) FROM task_plans WHERE topic_id IN ({placeholders})",
            topic_ids
        )
        count = cursor.fetchone()[0]
        conn.close()
        return count
