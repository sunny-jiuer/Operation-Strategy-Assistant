"""
运营决策大脑（ODB）- 任务规划模块（增强版）
支持账号关联、作品类型、发布时间等字段
"""

import sqlite3
from datetime import datetime, timedelta, date
from typing import List, Dict, Optional
from db_schema import get_connection, init_database

# 任务状态常量
STATUS_NOT_STARTED = "not_started"
STATUS_IN_PROGRESS = "in_progress"
STATUS_COMPLETED = "completed"
STATUS_OVER_COMPLETED = "over_completed"
STATUS_FAILED = "failed"

STATUS_LABELS = {
    STATUS_NOT_STARTED: "⬜ 未开始",
    STATUS_IN_PROGRESS: "🔄 进行中",
    STATUS_COMPLETED: "✅ 已完成",
    STATUS_OVER_COMPLETED: "🎉 超额完成",
    STATUS_FAILED: "❌ 已失败"
}

STATUS_COLORS = {
    STATUS_NOT_STARTED: "#95a5a6",
    STATUS_IN_PROGRESS: "#f39c12",
    STATUS_COMPLETED: "#27ae60",
    STATUS_OVER_COMPLETED: "#e74c3c",
    STATUS_FAILED: "#c0392b"
}


class TaskPlanner:
    """任务规划器（增强版）"""

    def __init__(self):
        init_database()

    def _calculate_status(self, plan_quantity, submitted_quantity) -> str:
        if plan_quantity is None:
            plan_quantity = 0
        if submitted_quantity is None:
            submitted_quantity = 0

        plan_quantity = int(plan_quantity)
        submitted_quantity = int(submitted_quantity)

        if submitted_quantity <= 0:
            return STATUS_NOT_STARTED
        elif plan_quantity > 0 and submitted_quantity >= plan_quantity:
            if submitted_quantity > plan_quantity:
                return STATUS_OVER_COMPLETED
            return STATUS_COMPLETED
        else:
            return STATUS_IN_PROGRESS

    def create_task(self, plan_date: str, task_name: str, plan_quantity: int,
                    account_id: int = None, content_type_id: int = None,
                    previous_content_type_id: int = None,
                    publish_time: str = '12:00:00',
                    task_description: str = '', priority: int = 0,
                    deadline: str = None, topic_id: int = None) -> int:
        """创建任务（增强版，支持关联选题）"""
        status = self._calculate_status(plan_quantity, 0)

        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute('''
            INSERT INTO task_plans
            (plan_date, account_id, task_name, content_type_id,
             previous_content_type_id, publish_time, task_description,
             plan_quantity, submitted_quantity, status, priority, deadline, topic_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
            ''', (plan_date, account_id, task_name, content_type_id,
                  previous_content_type_id, publish_time, task_description,
                  plan_quantity, status, priority, deadline, topic_id))

            task_id = cursor.lastrowid
            conn.commit()
            return task_id
        except sqlite3.IntegrityError:
            return None
        finally:
            conn.close()

    def update_task(self, task_id: int, **kwargs) -> bool:
        """更新任务信息"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM task_plans WHERE id = ?", (task_id,))
        task = cursor.fetchone()

        if not task:
            conn.close()
            return False

        # 列索引映射 (对应 SELECT * 的列顺序)
        # id=0, plan_date=1, account_id=2, task_name=3, content_type_id=4,
        # previous_content_type_id=5, publish_time=6, task_description=7,
        # plan_quantity=8, submitted_quantity=9, status=10, priority=11,
        # deadline=12, created_at=13, updated_at=14
        update_fields = []
        update_values = []

        field_map = {
            'task_name': 3, 'account_id': 2, 'content_type_id': 4,
            'previous_content_type_id': 5, 'publish_time': 6,
            'task_description': 7, 'plan_quantity': 8,
            'submitted_quantity': 9, 'priority': 11,
            'deadline': 12, 'topic_id': 15
        }

        for key in field_map:
            if key in kwargs:
                update_fields.append(f'{key} = ?')
                val = kwargs[key]
                if key in ('plan_quantity', 'submitted_quantity', 'priority', 'account_id', 'content_type_id', 'previous_content_type_id'):
                    val = int(val) if val is not None else None
                update_values.append(val)

        if not update_fields:
            conn.close()
            return False

        # 重新计算状态 - 确保使用正确的列索引
        new_plan = int(kwargs.get('plan_quantity', task[8]) or 0)
        new_submitted = int(kwargs.get('submitted_quantity', task[9]) or 0)
        new_status = self._calculate_status(new_plan, new_submitted)

        update_fields.append('status = ?')
        update_values.append(new_status)

        update_fields.append('updated_at = ?')
        update_values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        update_values.append(task_id)

        cursor.execute(f'''
        UPDATE task_plans
        SET {', '.join(update_fields)}
        WHERE id = ?
        ''', update_values)

        conn.commit()
        conn.close()
        return True

    def update_submitted_quantity(self, task_id: int, submitted_quantity: int) -> bool:
        """更新提交数量"""
        return self.update_task(task_id, submitted_quantity=submitted_quantity)

    def mark_as_failed(self, task_id: int) -> bool:
        """标记任务为失败状态"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("UPDATE task_plans SET status = ?, updated_at = ? WHERE id = ?",
                      (STATUS_FAILED, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), task_id))
        affected = cursor.rowcount

        conn.commit()
        conn.close()
        return affected > 0

    def delete_task(self, task_id: int) -> bool:
        """删除任务"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM task_plans WHERE id = ?", (task_id,))
        affected = cursor.rowcount

        conn.commit()
        conn.close()
        return affected > 0

    def get_task_by_id(self, task_id: int) -> Optional[Dict]:
        """根据ID获取任务"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT tp.id, tp.plan_date, tp.account_id, tp.task_name, tp.content_type_id,
               tp.previous_content_type_id, tp.publish_time, tp.task_description,
               tp.plan_quantity, tp.submitted_quantity, tp.status, tp.priority, tp.deadline,
               tp.created_at, tp.updated_at, tp.topic_id, t.title AS topic_title, t.status AS topic_status
        FROM task_plans tp
        LEFT JOIN topics t ON tp.topic_id = t.id
        WHERE tp.id = ?
        ''', (task_id,))

        row = cursor.fetchone()
        conn.close()

        if not row:
            return None

        return self._row_to_dict(row)

    def get_tasks_by_date(self, plan_date: str, account_id: int = None) -> List[Dict]:
        """获取指定日期的任务"""
        conn = get_connection()
        cursor = conn.cursor()

        if account_id:
            cursor.execute('''
            SELECT tp.id, tp.plan_date, tp.account_id, tp.task_name, tp.content_type_id,
                   tp.previous_content_type_id, tp.publish_time, tp.task_description,
                   tp.plan_quantity, tp.submitted_quantity, tp.status, tp.priority, tp.deadline,
                   tp.created_at, tp.updated_at, tp.topic_id, t.title AS topic_title, t.status AS topic_status
            FROM task_plans tp
            LEFT JOIN topics t ON tp.topic_id = t.id
            WHERE tp.plan_date = ? AND tp.account_id = ?
            ORDER BY tp.priority DESC, tp.id ASC
            ''', (plan_date, account_id))
        else:
            cursor.execute('''
            SELECT tp.id, tp.plan_date, tp.account_id, tp.task_name, tp.content_type_id,
                   tp.previous_content_type_id, tp.publish_time, tp.task_description,
                   tp.plan_quantity, tp.submitted_quantity, tp.status, tp.priority, tp.deadline,
                   tp.created_at, tp.updated_at, tp.topic_id, t.title AS topic_title, t.status AS topic_status
            FROM task_plans tp
            LEFT JOIN topics t ON tp.topic_id = t.id
            WHERE tp.plan_date = ?
            ORDER BY tp.priority DESC, tp.id ASC
            ''', (plan_date,))

        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def get_tasks_by_account(self, account_id: int) -> List[Dict]:
        """获取指定账号的所有任务"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT tp.id, tp.plan_date, tp.account_id, tp.task_name, tp.content_type_id,
               tp.previous_content_type_id, tp.publish_time, tp.task_description,
               tp.plan_quantity, tp.submitted_quantity, tp.status, tp.priority, tp.deadline,
               tp.created_at, tp.updated_at, tp.topic_id, t.title AS topic_title, t.status AS topic_status
        FROM task_plans tp
        LEFT JOIN topics t ON tp.topic_id = t.id
        WHERE tp.account_id = ?
        ORDER BY tp.plan_date DESC, tp.priority DESC
        ''', (account_id,))

        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def get_dates_with_tasks(self) -> List[str]:
        """获取所有有任务的日期"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT DISTINCT plan_date
        FROM task_plans
        ORDER BY plan_date DESC
        ''')

        rows = cursor.fetchall()
        conn.close()

        return [row[0] for row in rows]

    def get_statistics_by_date(self, plan_date: str) -> Dict:
        """获取指定日期的统计数据"""
        tasks = self.get_tasks_by_date(plan_date)

        total_tasks = len(tasks)
        completed = sum(1 for t in tasks if t['status'] in (STATUS_COMPLETED, STATUS_OVER_COMPLETED))
        in_progress = sum(1 for t in tasks if t['status'] == STATUS_IN_PROGRESS)
        not_started = sum(1 for t in tasks if t['status'] == STATUS_NOT_STARTED)
        failed = sum(1 for t in tasks if t['status'] == STATUS_FAILED)

        total_plan = sum(t['plan_quantity'] for t in tasks)
        total_submitted = sum(t['submitted_quantity'] for t in tasks)

        completion_rate = 0
        if total_plan > 0:
            completion_rate = min(100, (total_submitted / total_plan) * 100)

        return {
            'date': plan_date,
            'total_tasks': total_tasks,
            'completed_tasks': completed,
            'in_progress_tasks': in_progress,
            'not_started_tasks': not_started,
            'failed_tasks': failed,
            'total_plan_quantity': total_plan,
            'total_submitted_quantity': total_submitted,
            'completion_rate': round(completion_rate, 1)
        }

    def get_tasks_by_date_range(self, start_date: str, end_date: str) -> List[Dict]:
        """获取指定日期范围内的所有任务"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT tp.id, tp.plan_date, tp.account_id, tp.task_name, tp.content_type_id,
               tp.previous_content_type_id, tp.publish_time, tp.task_description,
               tp.plan_quantity, tp.submitted_quantity, tp.status, tp.priority, tp.deadline,
               tp.created_at, tp.updated_at, tp.topic_id, t.title AS topic_title, t.status AS topic_status
        FROM task_plans tp
        LEFT JOIN topics t ON tp.topic_id = t.id
        WHERE tp.plan_date BETWEEN ? AND ?
        ORDER BY tp.plan_date DESC, tp.priority DESC, tp.id ASC
        ''', (start_date, end_date))

        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def get_summary_by_date_range(self, start_date: str, end_date: str) -> Dict:
        """获取日期范围内的汇总统计"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT
            COUNT(DISTINCT plan_date) as total_days,
            COUNT(*) as total_tasks,
            SUM(CASE WHEN status IN ('completed', 'over_completed') THEN 1 ELSE 0 END) as completed_tasks,
            SUM(CASE WHEN status = 'in_progress' THEN 1 ELSE 0 END) as in_progress_tasks,
            SUM(CASE WHEN status = 'not_started' THEN 1 ELSE 0 END) as not_started_tasks,
            SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) as failed_tasks,
            SUM(plan_quantity) as total_plan,
            SUM(submitted_quantity) as total_submitted
        FROM task_plans
        WHERE plan_date BETWEEN ? AND ?
        ''', (start_date, end_date))

        row = cursor.fetchone()
        conn.close()

        if not row:
            return {}

        total_plan = row[6] or 0
        total_submitted = row[7] or 0
        completion_rate = 0
        if total_plan > 0:
            completion_rate = min(100, (total_submitted / total_plan) * 100)

        return {
            'start_date': start_date,
            'end_date': end_date,
            'total_days': row[0],
            'total_tasks': row[1],
            'completed_tasks': row[2],
            'in_progress_tasks': row[3],
            'not_started_tasks': row[4],
            'failed_tasks': row[5],
            'total_plan_quantity': total_plan,
            'total_submitted_quantity': total_submitted,
            'completion_rate': round(completion_rate, 1)
        }

    def batch_create_tasks(self, plan_date: str, tasks: List[Dict]) -> int:
        """批量创建任务"""
        count = 0
        for task in tasks:
            result = self.create_task(
                plan_date=plan_date,
                task_name=task.get('task_name', ''),
                plan_quantity=task.get('plan_quantity', 0),
                account_id=task.get('account_id'),
                content_type_id=task.get('content_type_id'),
                previous_content_type_id=task.get('previous_content_type_id'),
                publish_time=task.get('publish_time', '12:00:00'),
                task_description=task.get('task_description', ''),
                priority=task.get('priority', 0)
            )
            if result:
                count += 1
        return count

    def _row_to_dict(self, row) -> Dict:
        """将数据库行转换为字典"""
        return {
            'id': row[0],
            'plan_date': row[1],
            'account_id': row[2],
            'task_name': row[3],
            'content_type_id': row[4],
            'previous_content_type_id': row[5],
            'publish_time': row[6],
            'task_description': row[7],
            'plan_quantity': row[8],
            'submitted_quantity': row[9],
            'status': row[10],
            'status_label': STATUS_LABELS.get(row[10], row[10]),
            'priority': row[11],
            'deadline': row[12],
            'created_at': row[13],
            'updated_at': row[14],
            'topic_id': row[15] if len(row) > 15 else None,
            'topic_title': row[16] if len(row) > 16 else None,
            'topic_status': row[17] if len(row) > 17 else None,
        }

    def get_tasks_by_topic(self, topic_id: int) -> List[Dict]:
        """获取关联指定选题的所有任务（用于选题库展示联动信息）"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT tp.id, tp.plan_date, tp.account_id, tp.task_name, tp.content_type_id,
               tp.previous_content_type_id, tp.publish_time, tp.task_description,
               tp.plan_quantity, tp.submitted_quantity, tp.status, tp.priority, tp.deadline,
               tp.created_at, tp.updated_at, tp.topic_id
        FROM task_plans tp
        WHERE tp.topic_id = ?
        ORDER BY tp.created_at DESC
        ''', (topic_id,))

        rows = cursor.fetchall()
        conn.close()

        result = []
        for row in rows:
            item = self._row_to_dict(row)
            item['topic_title'] = None
            item['topic_status'] = None
            result.append(item)
        return result