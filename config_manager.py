"""
运营决策大脑（ODB）- 总配置模块
负责全局参数、内容类型和平台指标的管理
"""

import sqlite3
from datetime import datetime
from typing import List, Dict, Optional
from db_schema import get_connection, init_database


class ConfigManager:
    """配置管理器"""

    def __init__(self):
        init_database()

    # ==================== 内容类型管理 ====================

    def get_content_types(self, platform: str = '') -> List[Dict]:
        """获取内容类型列表"""
        conn = get_connection()
        cursor = conn.cursor()

        if platform:
            cursor.execute('''
            SELECT id, platform, type_name, type_desc, is_default
            FROM content_types
            WHERE platform = ?
            ORDER BY is_default DESC, type_name
            ''', (platform,))
        else:
            cursor.execute('''
            SELECT id, platform, type_name, type_desc, is_default
            FROM content_types
            ORDER BY platform, type_name
            ''')

        rows = cursor.fetchall()
        conn.close()

        return [
            {
                'id': row[0],
                'platform': row[1],
                'type_name': row[2],
                'type_desc': row[3],
                'is_default': row[4]
            }
            for row in rows
        ]

    def get_content_types_by_platform(self, platform: str) -> List[Dict]:
        """获取指定平台的内容类型"""
        return self.get_content_types(platform)

    def create_content_type(self, platform: str, type_name: str, type_desc: str = '') -> int:
        """创建内容类型"""
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute('''
            INSERT INTO content_types (platform, type_name, type_desc)
            VALUES (?, ?, ?)
            ''', (platform, type_name, type_desc))

            type_id = cursor.lastrowid
            conn.commit()
            return type_id
        except sqlite3.IntegrityError:
            return None
        finally:
            conn.close()

    def update_content_type(self, type_id: int, type_desc: str = None,
                            is_default: int = None) -> bool:
        """更新内容类型"""
        conn = get_connection()
        cursor = conn.cursor()

        update_fields = []
        update_values = []

        if type_desc is not None:
            update_fields.append('type_desc = ?')
            update_values.append(type_desc)

        if is_default is not None:
            update_fields.append('is_default = ?')
            update_values.append(is_default)

        if not update_fields:
            conn.close()
            return False

        update_values.append(type_id)

        cursor.execute(f'''
        UPDATE content_types
        SET {', '.join(update_fields)}
        WHERE id = ?
        ''', update_values)

        conn.commit()
        conn.close()
        return True

    def delete_content_type(self, type_id: int) -> bool:
        """删除内容类型"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM content_types WHERE id = ?", (type_id,))
        affected = cursor.rowcount

        conn.commit()
        conn.close()
        return affected > 0

    def batch_update_content_types_platform(self, source_platform: str, target_platform: str) -> int:
        """批量将一个 platform 下的所有内容类型迁移到另一个 platform。
        处理 UNIQUE(platform, type_name) 冲突：
        - 若目标平台已存在同名 type_name，则删除源记录（保留目标平台的现有记录）
        - 否则直接 UPDATE
        返回: 实际迁移的数量（不含被删除的冲突记录）
        """
        conn = get_connection()
        cursor = conn.cursor()

        if source_platform == target_platform:
            conn.close()
            return 0

        # 1. 找出源平台所有记录
        cursor.execute(
            "SELECT id, type_name FROM content_types WHERE platform = ?",
            (source_platform,)
        )
        source_rows = cursor.fetchall()
        if not source_rows:
            conn.close()
            return 0

        migrated = 0
        deleted_conflicts = 0
        for row_id, type_name in source_rows:
            # 2. 检查目标平台是否已存在同名类型
            cursor.execute(
                "SELECT id FROM content_types WHERE platform = ? AND type_name = ?",
                (target_platform, type_name)
            )
            exists = cursor.fetchone()
            if exists:
                # 冲突：删除源记录（保留目标平台的现有记录）
                cursor.execute("DELETE FROM content_types WHERE id = ?", (row_id,))
                deleted_conflicts += 1
            else:
                # 无冲突：更新 platform
                cursor.execute(
                    "UPDATE content_types SET platform = ? WHERE id = ?",
                    (target_platform, row_id)
                )
                migrated += 1

        conn.commit()
        conn.close()
        return migrated

    def get_content_types_platform_stats(self) -> List[Dict]:
        """获取各 platform 的内容类型数量统计（用于诊断）"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT platform, COUNT(*) as cnt
            FROM content_types
            GROUP BY platform
            ORDER BY cnt DESC
        ''')
        rows = cursor.fetchall()
        conn.close()
        return [{'platform': r[0], 'count': r[1]} for r in rows]

    def get_orphan_content_type_platforms(self, valid_keys) -> List[Dict]:
        """
        获取不在合法平台 key 集合中的内容类型 platform 值
        （即这些内容类型挂载的 platform 不是任何已注册的平台）
        """
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT platform, COUNT(*) FROM content_types GROUP BY platform")
        result = []
        for r in cursor.fetchall():
            if r[0] not in valid_keys:
                result.append({'platform': r[0], 'count': r[1]})
        conn.close()
        return result

    def get_content_type_id(self, platform: str, type_name: str) -> Optional[int]:
        """根据平台和类型名获取ID"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id FROM content_types
        WHERE platform = ? AND type_name = ?
        ''', (platform, type_name))

        row = cursor.fetchone()
        conn.close()

        return row[0] if row else None

    # ==================== 平台指标管理 ====================

    def get_platform_metrics(self, platform: str) -> List[Dict]:
        """获取平台指标配置"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, platform, metric_key, metric_label, metric_type,
               is_enabled, is_judge_active, placeholder, sort_order
        FROM platform_metrics
        WHERE platform = ?
        ORDER BY sort_order
        ''', (platform,))

        rows = cursor.fetchall()
        conn.close()

        return [
            {
                'id': row[0],
                'platform': row[1],
                'metric_key': row[2],
                'metric_label': row[3],
                'metric_type': row[4],
                'is_enabled': row[5],
                'is_judge_active': row[6],
                'placeholder': row[7],
                'sort_order': row[8]
            }
            for row in rows
        ]

    def get_active_metrics(self, platform: str) -> List[Dict]:
        """获取启用的指标"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, metric_key, metric_label, metric_type, placeholder
        FROM platform_metrics
        WHERE platform = ? AND is_enabled = 1
        ORDER BY sort_order
        ''', (platform,))

        rows = cursor.fetchall()
        conn.close()

        return [
            {
                'id': row[0],
                'metric_key': row[1],
                'metric_label': row[2],
                'metric_type': row[3],
                'placeholder': row[4]
            }
            for row in rows
        ]

    def get_judge_active_metrics(self, platform: str) -> List[str]:
        """获取用于判定的指标key列表"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT metric_key FROM platform_metrics
        WHERE platform = ? AND is_judge_active = 1 AND is_enabled = 1
        ORDER BY sort_order
        ''', (platform,))

        rows = cursor.fetchall()
        conn.close()

        return [row[0] for row in rows]

    def update_metric(self, metric_id: int, **kwargs) -> bool:
        """更新指标配置"""
        conn = get_connection()
        cursor = conn.cursor()

        update_fields = []
        update_values = []

        for key in ['is_enabled', 'is_judge_active', 'sort_order', 'placeholder', 'metric_label']:
            if key in kwargs:
                update_fields.append(f'{key} = ?')
                update_values.append(kwargs[key])

        if not update_fields:
            conn.close()
            return False

        update_values.append(metric_id)

        cursor.execute(f'''
        UPDATE platform_metrics
        SET {', '.join(update_fields)}
        WHERE id = ?
        ''', update_values)

        conn.commit()
        conn.close()
        return True

    def create_metric(self, platform: str, metric_key: str, metric_label: str,
                      metric_type: str = 'number', is_enabled: int = 1,
                      is_judge_active: int = 1, placeholder: str = '',
                      sort_order: int = 0) -> Optional[int]:
        """创建新指标"""
        conn = get_connection()
        cursor = conn.cursor()

        # 自动设置排序号：取当前平台最大序号 + 1
        try:
            cursor.execute("SELECT MAX(sort_order) FROM platform_metrics WHERE platform = ?", (platform,))
            max_order = cursor.fetchone()[0]
            if sort_order <= 0:
                sort_order = (max_order or 0) + 1
        except Exception:
            sort_order = sort_order or 1

        try:
            cursor.execute('''
            INSERT INTO platform_metrics
            (platform, metric_key, metric_label, metric_type,
             is_enabled, is_judge_active, placeholder, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (platform, metric_key, metric_label, metric_type,
                  is_enabled, is_judge_active, placeholder, sort_order))
            metric_id = cursor.lastrowid
            conn.commit()
            return metric_id
        except sqlite3.IntegrityError:
            return None
        finally:
            conn.close()

    def delete_metric(self, metric_id: int) -> bool:
        """删除指标"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM platform_metrics WHERE id = ?", (metric_id,))
        affected = cursor.rowcount

        conn.commit()
        conn.close()
        return affected > 0

    def get_metric_by_id(self, metric_id: int) -> Optional[Dict]:
        """根据ID获取指标"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, platform, metric_key, metric_label, metric_type,
               is_enabled, is_judge_active, placeholder, sort_order
        FROM platform_metrics
        WHERE id = ?
        ''', (metric_id,))

        row = cursor.fetchone()
        conn.close()

        if not row:
            return None

        return {
            'id': row[0],
            'platform': row[1],
            'metric_key': row[2],
            'metric_label': row[3],
            'metric_type': row[4],
            'is_enabled': row[5],
            'is_judge_active': row[6],
            'placeholder': row[7],
            'sort_order': row[8]
        }

    # ==================== 全局配置管理 ====================

    def get_config(self, config_key: str) -> Optional[str]:
        """获取配置值"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT config_value FROM global_config
        WHERE config_key = ?
        ''', (config_key,))

        row = cursor.fetchone()
        conn.close()

        return row[0] if row else None

    def get_all_configs(self) -> List[Dict]:
        """获取所有配置"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, config_key, config_value, config_type, description, updated_at
        FROM global_config
        ORDER BY config_key
        ''')

        rows = cursor.fetchall()
        conn.close()

        return [
            {
                'id': row[0],
                'config_key': row[1],
                'config_value': row[2],
                'config_type': row[3],
                'description': row[4],
                'updated_at': row[5]
            }
            for row in rows
        ]

    def set_config(self, config_key: str, config_value: str,
                    config_type: str = 'string', description: str = '') -> bool:
        """设置配置值"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        INSERT OR REPLACE INTO global_config
        (config_key, config_value, config_type, description, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ''', (config_key, config_value, config_type, description,
              datetime.now().strftime('%Y-%m-%d %H:%M:%S')))

        conn.commit()
        conn.close()
        return True

    def delete_config(self, config_key: str) -> bool:
        """删除配置"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM global_config WHERE config_key = ?", (config_key,))
        affected = cursor.rowcount

        conn.commit()
        conn.close()
        return affected > 0