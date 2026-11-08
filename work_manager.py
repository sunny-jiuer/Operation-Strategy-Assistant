"""
运营决策大脑（ODB）- 作品管理模块
负责单条作品的创建、数据录入、诊断、视频存储和查询
"""

import sqlite3
import json
import os
import shutil
import hashlib
from datetime import datetime
from typing import List, Dict, Optional
from db_schema import get_connection, init_database, get_data_dir


def get_video_dir(account_id: int = None, account_name: str = '') -> str:
    """获取视频存储目录（按账号分目录）"""
    base = os.path.join(get_data_dir(), 'videos', 'by_account')
    if account_id:
        dir_name = f"{account_id}_{account_name}" if account_name else str(account_id)
    else:
        dir_name = 'unsassigned'
    target = os.path.join(base, dir_name)
    os.makedirs(target, exist_ok=True)
    # 按日期分子目录
    today = datetime.now().strftime('%Y-%m-%d')
    dated = os.path.join(target, today)
    os.makedirs(dated, exist_ok=True)
    return dated


def save_video_file(uploaded_file, account_id: int = None, account_name: str = '') -> tuple:
    """
    保存上传的视频文件到账号目录
    返回 (相对路径, 文件大小, 文件扩展名)
    """
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    if not ext:
        ext = '.mp4'

    date_dir = get_video_dir(account_id, account_name)
    # 生成唯一文件名: 时间戳_随机哈希.扩展名
    ts = datetime.now().strftime('%H%M%S')
    rand_hash = hashlib.md5(str(datetime.now().timestamp()).encode()).hexdigest()[:6]
    safe_name = f"{ts}_{rand_hash}{ext}"
    file_path = os.path.join(date_dir, safe_name)

    with open(file_path, 'wb') as f:
        f.write(uploaded_file.getvalue())

    file_size = os.path.getsize(file_path)
    # 返回相对于 data 目录的相对路径
    rel_path = os.path.relpath(file_path, get_data_dir())
    return rel_path, file_size, ext


def get_video_full_path(rel_path: str) -> str:
    """将相对路径转换为绝对路径"""
    if not rel_path:
        return ''
    if os.path.isabs(rel_path):
        return rel_path
    return os.path.join(get_data_dir(), rel_path)


def delete_video_file(video_path: str) -> bool:
    """删除视频文件"""
    if not video_path:
        return False
    full_path = get_video_full_path(video_path)
    if os.path.exists(full_path):
        try:
            os.remove(full_path)
            return True
        except Exception:
            return False
    return False


class WorkManager:
    """作品管理器"""

    def __init__(self):
        init_database()

    def create_work(self, task_id: int, work_title: str,
                    content_type_id: int = None,
                    publish_time: str = None,
                    raw_data: str = '{}',
                    file_size: int = 0,
                    creator: str = '',
                    thumbnail_path: str = '',
                    video_path: str = '',
                    video_size: int = 0,
                    topic_id: int = None) -> int:
        """创建作品（未显式指定 topic_id 时自动继承所属任务的选题，实现选题→任务→作品联动）"""
        conn = get_connection()
        cursor = conn.cursor()

        try:
            effective_topic_id = topic_id
            if effective_topic_id is None:
                cursor.execute("SELECT topic_id FROM task_plans WHERE id = ?", (task_id,))
                row = cursor.fetchone()
                effective_topic_id = row[0] if row and row[0] else None

            cursor.execute('''
            INSERT INTO works (task_id, work_title, content_type_id, publish_time, raw_data,
                              file_size, creator, thumbnail_path, video_path, video_size, topic_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (task_id, work_title, content_type_id, publish_time, raw_data,
                  file_size, creator, thumbnail_path, video_path, video_size, effective_topic_id))

            work_id = cursor.lastrowid
            conn.commit()
            return work_id
        except Exception as e:
            print(f"创建作品失败: {e}")
            return None
        finally:
            conn.close()

    def update_work(self, work_id: int, **kwargs) -> bool:
        """更新作品"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM works WHERE id = ?", (work_id,))
        work = cursor.fetchone()

        if not work:
            conn.close()
            return False

        update_fields = []
        update_values = []

        for key in ['work_title', 'content_type_id', 'raw_data',
                     'diagnosis_signal', 'diagnosis_conclusion',
                     'diagnosis_reason', 'diagnosis_action', 'diagnosed_at',
                     'video_path', 'video_size', 'publish_time']:
            if key in kwargs:
                update_fields.append(f'{key} = ?')
                update_values.append(kwargs[key])

        if not update_fields:
            conn.close()
            return False

        update_fields.append('updated_at = ?')
        update_values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        update_values.append(work_id)

        cursor.execute(f'''
        UPDATE works
        SET {', '.join(update_fields)}
        WHERE id = ?
        ''', update_values)

        conn.commit()
        conn.close()
        return True

    def delete_work(self, work_id: int) -> bool:
        """删除作品（同时删除关联视频文件）"""
        conn = get_connection()
        cursor = conn.cursor()

        # 先获取 video_path 以便清理文件
        cursor.execute("SELECT video_path FROM works WHERE id = ?", (work_id,))
        row = cursor.fetchone()
        video_path = row[0] if row else ''

        cursor.execute("DELETE FROM works WHERE id = ?", (work_id,))
        affected = cursor.rowcount

        conn.commit()
        conn.close()

        # 删除视频文件
        if video_path:
            delete_video_file(video_path)

        return affected > 0

    def get_work_by_id(self, work_id: int) -> Optional[Dict]:
        """根据ID获取作品"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
               SELECT id, task_id, work_title, content_type_id, publish_time, raw_data,
               diagnosis_signal, diagnosis_conclusion, diagnosis_reason,
               diagnosis_action, diagnosed_at, file_size, creator, thumbnail_path,
               created_at, updated_at, video_path, video_size, topic_id
        FROM works
        WHERE id = ?
        ''', (work_id,))

        row = cursor.fetchone()
        conn.close()

        if not row:
            return None

        return self._row_to_dict(row)

    def get_works_by_task(self, task_id: int) -> List[Dict]:
        """获取指定任务下的所有作品"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, task_id, work_title, content_type_id, publish_time, raw_data,
               diagnosis_signal, diagnosis_conclusion, diagnosis_reason,
               diagnosis_action, diagnosed_at, file_size, creator, thumbnail_path,
               created_at, updated_at, video_path, video_size, topic_id
        FROM works
        WHERE task_id = ?
        ORDER BY created_at DESC
        ''', (task_id,))

        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def get_works_count_by_task(self, task_id: int) -> int:
        """获取任务下的作品数量"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM works WHERE task_id = ?", (task_id,))
        count = cursor.fetchone()[0]
        conn.close()

        return count

    def update_work_data(self, work_id: int, raw_data: Dict) -> bool:
        """更新作品数据"""
        return self.update_work(work_id, raw_data=json.dumps(raw_data, ensure_ascii=False))

    def update_work_diagnosis(self, work_id: int, signal: str,
                                conclusion: str, reason: str, action: str) -> bool:
        """更新作品诊断结果"""
        return self.update_work(
            work_id,
            diagnosis_signal=signal,
            diagnosis_conclusion=conclusion,
            diagnosis_reason=reason,
            diagnosis_action=action,
            diagnosed_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        )

    def delete_works_by_task(self, task_id: int) -> int:
        """删除任务下的所有作品"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM works WHERE task_id = ?", (task_id,))
        count = cursor.rowcount

        conn.commit()
        conn.close()
        return count

    def batch_create_works(self, task_id: int, titles: list,
                           content_type_id: int = None,
                           publish_time: str = None,
                           raw_data: str = '{}',
                           creator: str = '',
                           topic_id: int = None) -> int:
        """批量创建作品（自动继承所属任务的选题）"""
        conn = get_connection()
        cursor = conn.cursor()
        success_count = 0

        try:
            effective_topic_id = topic_id
            if effective_topic_id is None:
                cursor.execute("SELECT topic_id FROM task_plans WHERE id = ?", (task_id,))
                row = cursor.fetchone()
                effective_topic_id = row[0] if row and row[0] else None

            for title in titles:
                cursor.execute('''
                INSERT INTO works (task_id, work_title, content_type_id, publish_time, raw_data,
                                  file_size, creator, thumbnail_path, topic_id)
                VALUES (?, ?, ?, ?, ?, 0, ?, '', ?)
                ''', (task_id, title, content_type_id, publish_time, raw_data, creator, effective_topic_id))
                success_count += 1
            conn.commit()
        except Exception as e:
            print(f"批量创建作品失败: {e}")
            conn.rollback()
        finally:
            conn.close()

        return success_count

    def batch_delete_works(self, work_ids: list) -> int:
        """批量删除作品（同时清理关联视频文件）"""
        if not work_ids:
            return 0

        conn = get_connection()
        cursor = conn.cursor()
        placeholders = ','.join('?' * len(work_ids))

        try:
            # 先取出关联的视频路径，删除后清理磁盘文件
            cursor.execute(
                f"SELECT video_path FROM works WHERE id IN ({placeholders}) AND video_path IS NOT NULL AND video_path != ''",
                work_ids
            )
            video_paths = [row[0] for row in cursor.fetchall()]

            cursor.execute(f"DELETE FROM works WHERE id IN ({placeholders})", work_ids)
            count = cursor.rowcount
            conn.commit()

            for vp in video_paths:
                delete_video_file(vp)
            return count
        except Exception as e:
            print(f"批量删除作品失败: {e}")
            conn.rollback()
            return 0
        finally:
            conn.close()

    def batch_update_works(self, work_ids: list, **kwargs) -> int:
        """批量更新作品"""
        if not work_ids:
            return 0

        allowed_fields = ['work_title', 'content_type_id', 'publish_time', 'raw_data',
                          'diagnosis_signal', 'diagnosis_conclusion',
                          'diagnosis_reason', 'diagnosis_action', 'diagnosed_at']
        update_fields = []
        update_values = []

        for key in allowed_fields:
            if key in kwargs:
                update_fields.append(f'{key} = ?')
                update_values.append(kwargs[key])

        if not update_fields:
            return 0

        update_fields.append('updated_at = ?')
        update_values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        update_values.extend(work_ids)

        conn = get_connection()
        cursor = conn.cursor()

        try:
            placeholders = ','.join('?' * len(work_ids))
            cursor.execute(f'''
            UPDATE works
            SET {', '.join(update_fields)}
            WHERE id IN ({placeholders})
            ''', update_values)
            count = cursor.rowcount
            conn.commit()
            return count
        except Exception as e:
            print(f"批量更新作品失败: {e}")
            conn.rollback()
            return 0
        finally:
            conn.close()

    def _row_to_dict(self, row) -> Dict:
        """将数据库行转换为字典"""
        raw_data = row[5]
        try:
            raw_data_dict = json.loads(raw_data) if raw_data else {}
        except (json.JSONDecodeError, TypeError):
            raw_data_dict = {}

        return {
            'id': row[0],
            'task_id': row[1],
            'work_title': row[2],
            'content_type_id': row[3],
            'publish_time': row[4],
            'raw_data': raw_data_dict,
            'raw_data_str': raw_data or '{}',
            'diagnosis_signal': row[6],
            'diagnosis_conclusion': row[7],
            'diagnosis_reason': row[8],
            'diagnosis_action': row[9],
            'diagnosed_at': row[10],
            'file_size': row[11] or 0,
            'creator': row[12] or '',
            'thumbnail_path': row[13] or '',
            'created_at': row[14],
            'updated_at': row[15],
            'video_path': row[16] if len(row) > 16 else '',
            'video_size': row[17] if len(row) > 17 else 0,
            'topic_id': row[18] if len(row) > 18 else None,
        }