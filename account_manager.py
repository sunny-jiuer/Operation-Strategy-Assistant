"""
运营决策大脑（ODB）- 账号管理模块
负责账号的创建、编辑、删除和查询
"""

import sqlite3
from datetime import datetime
from typing import List, Dict, Optional
from db_schema import get_connection, init_database

# 内置平台常量
PLATFORMS = {
    "douyin": "抖音",
    "xiaohongshu": "小红书",
    "wechat_video": "视频号"
}

# 内置平台图标映射
BUILTIN_PLATFORM_ICONS = {
    "douyin": "🎬",
    "xiaohongshu": "📕",
    "wechat_video": "📺"
}

# 内置平台排序权重
BUILTIN_PLATFORM_ORDER = {
    "douyin": 1,
    "xiaohongshu": 2,
    "wechat_video": 3
}


def get_custom_platforms() -> Dict[str, str]:
    """获取所有自定义平台 {key: name}"""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('''
        SELECT platform_key, platform_name FROM custom_platforms
        ORDER BY sort_order, id
        ''')
        rows = cursor.fetchall()
        return {row[0]: row[1] for row in rows}
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.close()


def get_all_platforms() -> Dict[str, str]:
    """获取所有平台（内置 + 自定义）"""
    result = dict(PLATFORMS)
    custom = get_custom_platforms()
    result.update(custom)
    return result


def get_platform_icon(platform_key: str) -> str:
    """获取平台图标"""
    if platform_key in BUILTIN_PLATFORM_ICONS:
        return BUILTIN_PLATFORM_ICONS[platform_key]
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT icon FROM custom_platforms WHERE platform_key = ?", (platform_key,))
        row = cursor.fetchone()
        if row and row[0]:
            return row[0]
    except sqlite3.OperationalError:
        pass
    finally:
        conn.close()
    return "🎯"


def get_all_platforms_with_meta() -> List[Dict]:
    """获取所有平台及元数据，用于排序展示"""
    result = []
    for key, name in PLATFORMS.items():
        result.append({
            'key': key,
            'name': name,
            'icon': BUILTIN_PLATFORM_ICONS.get(key, '🎯'),
            'is_custom': False,
            'sort_order': BUILTIN_PLATFORM_ORDER.get(key, 99)
        })
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
        SELECT platform_key, platform_name, icon, sort_order FROM custom_platforms
        ORDER BY sort_order, id
        ''')
        for row in cursor.fetchall():
            result.append({
                'key': row[0],
                'name': row[1],
                'icon': row[2] or '🎯',
                'is_custom': True,
                'sort_order': row[3] or 0
            })
        conn.close()
    except sqlite3.OperationalError:
        pass
    return sorted(result, key=lambda x: (x['is_custom'], x['sort_order'], x['key']))


class AccountManager:
    """账号管理器"""

    def __init__(self):
        init_database()

    # ==================== 自定义平台管理 ====================

    def create_custom_platform(self, platform_key: str, platform_name: str,
                                icon: str = '🎯') -> int:
        """创建自定义平台"""
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute('''
            INSERT INTO custom_platforms (platform_key, platform_name, icon)
            VALUES (?, ?, ?)
            ''', (platform_key, platform_name, icon))
            platform_id = cursor.lastrowid
            conn.commit()
            return platform_id
        except sqlite3.IntegrityError:
            return None
        finally:
            conn.close()

    def delete_custom_platform(self, platform_key: str) -> bool:
        """删除自定义平台（需先确认无账号使用该平台）"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM accounts WHERE platform = ?", (platform_key,))
        account_count = cursor.fetchone()[0]

        if account_count > 0:
            conn.close()
            return False

        cursor.execute("DELETE FROM custom_platforms WHERE platform_key = ?", (platform_key,))
        affected = cursor.rowcount
        conn.commit()
        conn.close()
        return affected > 0

    def get_custom_platforms_list(self) -> List[Dict]:
        """获取自定义平台列表"""
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute('''
            SELECT id, platform_key, platform_name, icon, sort_order
            FROM custom_platforms
            ORDER BY sort_order, id
            ''')
            rows = cursor.fetchall()
            return [
                {
                    'id': row[0],
                    'platform_key': row[1],
                    'platform_name': row[2],
                    'icon': row[3] or '🎯',
                    'sort_order': row[4] or 0
                }
                for row in rows
            ]
        except sqlite3.OperationalError:
            return []
        finally:
            conn.close()

    # ==================== 账号管理 ====================

    def create_account(self, account_name: str, platform: str,
                       account_desc: str = '', publish_time: str = '12:00:00') -> int:
        """创建账号"""
        conn = get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute('''
            INSERT INTO accounts (account_name, platform, account_desc, publish_time)
            VALUES (?, ?, ?, ?)
            ''', (account_name, platform, account_desc, publish_time))

            account_id = cursor.lastrowid
            conn.commit()
            return account_id
        except sqlite3.IntegrityError:
            return None
        finally:
            conn.close()

    def update_account(self, account_id: int, **kwargs) -> bool:
        """更新账号信息"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM accounts WHERE id = ?", (account_id,))
        account = cursor.fetchone()

        if not account:
            conn.close()
            return False

        update_fields = []
        update_values = []

        if 'account_name' in kwargs:
            update_fields.append('account_name = ?')
            update_values.append(kwargs['account_name'])

        if 'account_desc' in kwargs:
            update_fields.append('account_desc = ?')
            update_values.append(kwargs['account_desc'])

        if 'publish_time' in kwargs:
            update_fields.append('publish_time = ?')
            update_values.append(kwargs['publish_time'])

        if 'last_publish_date' in kwargs:
            update_fields.append('last_publish_date = ?')
            update_values.append(kwargs['last_publish_date'])

        if not update_fields:
            conn.close()
            return False

        update_fields.append('updated_at = ?')
        update_values.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        update_values.append(account_id)

        cursor.execute(f'''
        UPDATE accounts
        SET {', '.join(update_fields)}
        WHERE id = ?
        ''', update_values)

        conn.commit()
        conn.close()
        return True

    def update_account_platform(self, account_id: int, new_platform: str) -> bool:
        """修改账号的 platform 字段（用于迁移到自定义平台 key）"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE accounts SET platform = ?, updated_at = ? WHERE id = ?",
            (new_platform, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), account_id)
        )
        affected = cursor.rowcount
        conn.commit()
        conn.close()
        return affected > 0

    def batch_update_platform(self, account_ids: list, new_platform: str) -> int:
        """批量修改多个账号的 platform 字段"""
        if not account_ids:
            return 0
        conn = get_connection()
        cursor = conn.cursor()
        now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        placeholders = ','.join('?' * len(account_ids))
        cursor.execute(
            f"UPDATE accounts SET platform = ?, updated_at = ? WHERE id IN ({placeholders})",
            [new_platform, now_str] + list(account_ids)
        )
        affected = cursor.rowcount
        conn.commit()
        conn.close()
        return affected

    def get_platform_mismatch_accounts(self) -> list:
        """获取 platform 字段不在任何自定义平台 key 中的账号（需要迁移的账号）"""
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT platform_key FROM custom_platforms")
        custom_keys = {r[0] for r in cursor.fetchall()}
        # 内置平台 key
        builtin_keys = set(PLATFORMS.keys())
        valid_keys = custom_keys | builtin_keys
        cursor.execute("SELECT id, account_name, platform FROM accounts")
        result = []
        for r in cursor.fetchall():
            if r[2] not in valid_keys:
                result.append({'id': r[0], 'account_name': r[1], 'platform': r[2]})
        conn.close()
        return result

    def delete_account(self, account_id: int) -> bool:
        """删除账号"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        affected = cursor.rowcount

        conn.commit()
        conn.close()
        return affected > 0

    def get_account_by_id(self, account_id: int) -> Optional[Dict]:
        """根据ID获取账号"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, account_name, platform, account_desc,
               publish_time, last_publish_date, created_at, updated_at
        FROM accounts
        WHERE id = ?
        ''', (account_id,))

        row = cursor.fetchone()
        conn.close()

        if not row:
            return None

        return self._row_to_dict(row)

    def get_all_accounts(self) -> List[Dict]:
        """获取所有账号"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, account_name, platform, account_desc,
               publish_time, last_publish_date, created_at, updated_at
        FROM accounts
        ORDER BY platform, account_name
        ''')

        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def get_accounts_by_platform(self, platform: str) -> List[Dict]:
        """获取指定平台的账号"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
        SELECT id, account_name, platform, account_desc,
               publish_time, last_publish_date, created_at, updated_at
        FROM accounts
        WHERE platform = ?
        ORDER BY account_name
        ''', (platform,))

        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def search_accounts(self, keyword: str = '', platform: str = '') -> List[Dict]:
        """搜索账号"""
        conn = get_connection()
        cursor = conn.cursor()

        query = '''
        SELECT id, account_name, platform, account_desc,
               publish_time, last_publish_date, created_at, updated_at
        FROM accounts
        WHERE 1=1
        '''
        params = []

        if keyword:
            query += ' AND (account_name LIKE ? OR account_desc LIKE ?)'
            params.extend([f'%{keyword}%', f'%{keyword}%'])

        if platform:
            query += ' AND platform = ?'
            params.append(platform)

        query += ' ORDER BY platform, account_name'

        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()

        return [self._row_to_dict(row) for row in rows]

    def get_account_statistics(self) -> Dict:
        """获取账号统计"""
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM accounts")
        total = cursor.fetchone()[0]

        cursor.execute('''
        SELECT platform, COUNT(*) as count
        FROM accounts
        GROUP BY platform
        ''')
        platform_stats = {row[0]: row[1] for row in cursor.fetchall()}

        conn.close()

        return {
            'total': total,
            'platform_stats': platform_stats
        }

    def _row_to_dict(self, row) -> Dict:
        """将数据库行转换为字典"""
        all_platforms = get_all_platforms()
        return {
            'id': row[0],
            'account_name': row[1],
            'platform': row[2],
            'platform_label': all_platforms.get(row[2], row[2]),
            'account_desc': row[3],
            'publish_time': row[4],
            'last_publish_date': row[5],
            'created_at': row[6],
            'updated_at': row[7]
        }
