"""
运营决策大脑（ODB）- 统一数据库架构
集中管理所有数据表结构和连接
含索引优化、自动备份、数据归档
"""

import sqlite3
import os
import sys
import shutil
from datetime import datetime, timedelta


def get_app_dir():
    """获取应用根目录（源码目录）"""
    return os.path.dirname(os.path.abspath(__file__))


def get_data_dir():
    """获取用户数据目录（data文件夹）"""
    d = os.path.join(get_app_dir(), 'data')
    os.makedirs(d, exist_ok=True)
    return d


# ===== 路径常量（全部基于应用根目录的绝对路径） =====
DB_PATH = os.path.join(get_data_dir(), 'odb_main.db')
BACKUP_DIR = os.path.join(get_data_dir(), 'backups')
BACKUP_RETENTION_DAYS = 30  # 备份保留30天
ARCHIVE_THRESHOLD_MONTHS = 3  # 3个月以上数据归档

# 初始化状态标记（避免 Streamlit 每次 rerun 重复执行重操作）
_initialized = False

def get_db_path():
    """获取数据库路径"""
    return DB_PATH

def init_database(db_path=None):
    """初始化所有数据表（仅首次执行重操作）"""
    global _initialized
    if db_path is None:
        db_path = DB_PATH

    data_dir = os.path.dirname(db_path)
    if not os.path.exists(data_dir):
        os.makedirs(data_dir)

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 检查是否需要创建新表（首次初始化）
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    existing_tables = {row[0] for row in cursor.fetchall()}

    # 始终执行的轻量操作：自动迁移（添加缺失的列/表）
    if 'works' not in existing_tables:
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS works (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            work_title TEXT NOT NULL,
            content_type_id INTEGER,
            publish_time TIME,
            raw_data TEXT DEFAULT '{}',
            diagnosis_signal TEXT,
            diagnosis_conclusion TEXT,
            diagnosis_reason TEXT,
            diagnosis_action TEXT,
            diagnosed_at TIMESTAMP,
            file_size INTEGER DEFAULT 0,
            creator TEXT DEFAULT '',
            thumbnail_path TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (task_id) REFERENCES task_plans(id),
            FOREIGN KEY (content_type_id) REFERENCES content_types(id)
        )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_work_task ON works(task_id)')
        conn.commit()
    else:
        # 自动迁移：检查works表是否缺少新列
        cursor.execute("PRAGMA table_info(works)")
        work_columns = {row[1] for row in cursor.fetchall()}
        if 'publish_time' not in work_columns:
            cursor.execute("ALTER TABLE works ADD COLUMN publish_time TIME")
        if 'file_size' not in work_columns:
            cursor.execute("ALTER TABLE works ADD COLUMN file_size INTEGER DEFAULT 0")
        if 'creator' not in work_columns:
            cursor.execute("ALTER TABLE works ADD COLUMN creator TEXT DEFAULT ''")
        if 'thumbnail_path' not in work_columns:
            cursor.execute("ALTER TABLE works ADD COLUMN thumbnail_path TEXT DEFAULT ''")
        conn.commit()

    if 'documents' not in existing_tables:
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
            upload_status TEXT DEFAULT 'completed',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_documents_category ON documents(category)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_documents_platform ON documents(platform)')
        conn.commit()

    # 以下表使用 CREATE TABLE IF NOT EXISTS，幂等安全
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        account_name TEXT NOT NULL,
        platform TEXT NOT NULL,
        account_desc TEXT DEFAULT '',
        publish_time TIME DEFAULT '12:00:00',
        last_publish_date DATE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(account_name, platform)
    )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_account_platform ON accounts(platform)')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS content_types (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT NOT NULL,
        type_name TEXT NOT NULL,
        type_desc TEXT DEFAULT '',
        is_default INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(platform, type_name)
    )
    ''')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS task_plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        plan_date DATE NOT NULL,
        account_id INTEGER,
        task_name TEXT NOT NULL,
        content_type_id INTEGER,
        previous_content_type_id INTEGER,
        publish_time TIME DEFAULT '12:00:00',
        task_description TEXT DEFAULT '',
        plan_quantity INTEGER NOT NULL DEFAULT 0,
        submitted_quantity INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'not_started',
        priority INTEGER DEFAULT 0,
        deadline DATE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (account_id) REFERENCES accounts(id),
        FOREIGN KEY (content_type_id) REFERENCES content_types(id),
        FOREIGN KEY (previous_content_type_id) REFERENCES content_types(id)
    )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_task_plan_date ON task_plans(plan_date)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_task_status ON task_plans(status)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_task_account ON task_plans(account_id)')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS diagnosis_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER,
        account_id INTEGER,
        platform TEXT NOT NULL,
        signal TEXT NOT NULL,
        signal_code TEXT NOT NULL,
        conclusion TEXT,
        reason TEXT,
        action TEXT,
        raw_data TEXT,
        cleaned_data TEXT,
        diagnosis_mode TEXT DEFAULT 'single',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (task_id) REFERENCES task_plans(id),
        FOREIGN KEY (account_id) REFERENCES accounts(id)
    )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_diagnosis_task ON diagnosis_records(task_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_diagnosis_platform ON diagnosis_records(platform)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_diagnosis_date ON diagnosis_records(created_at)')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS works (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER NOT NULL,
        work_title TEXT NOT NULL,
        content_type_id INTEGER,
        raw_data TEXT DEFAULT '{}',
        diagnosis_signal TEXT,
        diagnosis_conclusion TEXT,
        diagnosis_reason TEXT,
        diagnosis_action TEXT,
        diagnosed_at TIMESTAMP,
        file_size INTEGER DEFAULT 0,
        creator TEXT DEFAULT '',
        thumbnail_path TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (task_id) REFERENCES task_plans(id),
        FOREIGN KEY (content_type_id) REFERENCES content_types(id)
    )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_work_task ON works(task_id)')

    # works 自动迁移：添加 video_path 列
    cursor.execute("PRAGMA table_info(works)")
    w_columns = {row[1] for row in cursor.fetchall()}
    if 'video_path' not in w_columns:
        cursor.execute("ALTER TABLE works ADD COLUMN video_path TEXT DEFAULT ''")
    if 'video_size' not in w_columns:
        cursor.execute("ALTER TABLE works ADD COLUMN video_size INTEGER DEFAULT 0")
    # 模块联动：works 关联选题（继承所属任务的选题）
    if 'topic_id' not in w_columns:
        cursor.execute("ALTER TABLE works ADD COLUMN topic_id INTEGER")
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_work_topic ON works(topic_id)')

    # task_plans 自动迁移：检查 deadline 列
    cursor.execute("PRAGMA table_info(task_plans)")
    tp_columns = {row[1] for row in cursor.fetchall()}
    if 'deadline' not in tp_columns:
        cursor.execute("ALTER TABLE task_plans ADD COLUMN deadline DATE")
    # 模块联动：任务关联选题（选题 → 任务 → 作品 闭环）
    if 'topic_id' not in tp_columns:
        cursor.execute("ALTER TABLE task_plans ADD COLUMN topic_id INTEGER")
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_task_topic ON task_plans(topic_id)')

    # 确保视频上传目录存在
    video_dir = os.path.join(get_data_dir(), 'videos')
    os.makedirs(video_dir, exist_ok=True)
    # 按账号分目录
    accounts_dir = os.path.join(video_dir, 'by_account')
    os.makedirs(accounts_dir, exist_ok=True)

    conn.commit()

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS knowledge_base (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        title TEXT NOT NULL,
        content TEXT NOT NULL,
        platform TEXT,
        priority INTEGER DEFAULT 0,
        is_enabled INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_knowledge_category ON knowledge_base(category)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_knowledge_platform ON knowledge_base(platform)')

    # 知识分类表（自定义分类）
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS knowledge_categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        sort_order INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # 初始化默认分类（如果表为空）
    cursor.execute("SELECT COUNT(*) FROM knowledge_categories")
    if cursor.fetchone()[0] == 0:
        default_cats = ['平台规则', '运营策略', '内容优化', '数据分析', '其他']
        for i, cat_name in enumerate(default_cats):
            cursor.execute("INSERT OR IGNORE INTO knowledge_categories (name, sort_order) VALUES (?, ?)",
                           (cat_name, i))

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS rag_chunks (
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
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_rag_source ON rag_chunks(source_type, source_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_rag_platform ON rag_chunks(platform)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_rag_category ON rag_chunks(category)')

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
        upload_status TEXT DEFAULT 'completed',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_documents_category ON documents(category)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_documents_platform ON documents(platform)')

    # 预设文档标签池（独立于 documents.tags 的自由文本，支持增删改查与颜色标记）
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

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS global_config (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        config_key TEXT NOT NULL UNIQUE,
        config_value TEXT,
        config_type TEXT DEFAULT 'string',
        description TEXT DEFAULT '',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS platform_metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT NOT NULL,
        metric_key TEXT NOT NULL,
        metric_label TEXT NOT NULL,
        metric_type TEXT DEFAULT 'number',
        is_enabled INTEGER DEFAULT 1,
        is_judge_active INTEGER DEFAULT 1,
        placeholder TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0,
        UNIQUE(platform, metric_key)
    )
    ''')

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS custom_platforms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform_key TEXT NOT NULL UNIQUE,
        platform_name TEXT NOT NULL,
        icon TEXT DEFAULT '🎯',
        sort_order INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # ==================== 选题库 ====================
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS topics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        platform TEXT,
        content_type_id INTEGER,
        category TEXT DEFAULT '通用',
        description TEXT DEFAULT '',
        source TEXT DEFAULT 'manual',
        status TEXT DEFAULT 'idea',
        tags TEXT DEFAULT '',
        priority INTEGER DEFAULT 0,
        account_id INTEGER,
        performance_note TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_topic_status ON topics(status)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_topic_platform ON topics(platform)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_topic_category ON topics(category)')

    # ==================== 社区模块已移除 ====================
    # 社区相关数据模型（community_posts / community_comments）已彻底删除，
    # 残留表将在首次初始化的清理流程中自动 DROP（见下方 _drop_legacy_tables）。

    conn.commit()
    conn.close()

    # ---- 以下操作为"重操作"，仅首次初始化时执行 ----
    if _initialized:
        return

    _initialized = True

    # 清理已移除模块的残留数据表
    _drop_legacy_tables()

    # 索引优化
    _optimize_indexes()

    # 启动时自动备份
    _auto_backup()

    # 数据归档表
    _init_archive_tables()

    # 自动归档旧数据
    _auto_archive()

    # 清理旧备份
    _cleanup_old_backups()

    # 初始化默认数据
    _init_default_data()


def _drop_legacy_tables():
    """删除已移除模块（社区）的残留数据表，确保系统中无残留数据模型"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    for table in ('community_comments', 'community_posts'):
        try:
            cursor.execute(f"DROP TABLE IF EXISTS {table}")
        except Exception:
            pass
    conn.commit()
    conn.close()


def _optimize_indexes():
    """添加复合索引优化查询性能"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # 任务表：按日期+状态查询（最常用）
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_task_date_status ON task_plans(plan_date, status)')
    # 任务表：按日期+账号查询
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_task_date_account ON task_plans(plan_date, account_id)')

    # 作品表：按创建时间查询（诊断报告排序）
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_work_created ON works(created_at)')
    # 作品表：按信号灯查询（诊断报告分组）
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_work_signal ON works(diagnosis_signal)')

    # 诊断记录：按日期+平台查询
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_diag_date_platform ON diagnosis_records(created_at, platform)')

    # 知识库：按分类+优先级查询
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_kb_cat_priority ON knowledge_base(category, priority)')

    conn.commit()
    conn.close()


def _parse_backup_date(filename):
    """
    从备份文件名中解析日期。
    支持格式：
      - odb_backup_YYYYMMDD.db         -> datetime(YYYY, MM, DD)
      - odb_backup_YYYYMMDD_HHMMSS.db   -> datetime(YYYY, MM, DD, HH, MM, SS)
      - odb_manual_YYYYMMDD_HHMMSS.db   -> datetime(YYYY, MM, DD, HH, MM, SS)
    解析失败返回 None。
    """
    try:
        name = filename[:-3]  # 去掉 .db 后缀
        for prefix in ('odb_backup_', 'odb_manual_', 'odb_emergency_'):
            if name.startswith(prefix):
                date_part = name[len(prefix):]
                break
        else:
            return None

        # YYYYMMDD_HHMMSS 或 YYYYMMDD
        if '_' in date_part:
            date_str, time_str = date_part.split('_', 1)
            return datetime(
                int(date_str[0:4]), int(date_str[4:6]), int(date_str[6:8]),
                int(time_str[0:2]), int(time_str[2:4]), int(time_str[4:6])
            )
        else:
            return datetime(
                int(date_part[0:4]), int(date_part[4:6]), int(date_part[6:8])
            )
    except Exception:
        return None


def _auto_backup():
    """启动时自动备份数据库（每天最多1次）"""
    if not os.path.exists(DB_PATH):
        return

    os.makedirs(BACKUP_DIR, exist_ok=True)

    today = datetime.now().strftime('%Y%m%d')
    backup_name = f"odb_backup_{today}.db"
    backup_path = os.path.join(BACKUP_DIR, backup_name)

    # 今天已备份则跳过
    if os.path.exists(backup_path):
        return

    try:
        shutil.copy2(DB_PATH, backup_path)
    except Exception:
        pass  # 备份失败不中断启动


def _cleanup_old_backups():
    """清理超过保留期的备份文件（按文件名中的日期判断）"""
    if not os.path.exists(BACKUP_DIR):
        return

    threshold = datetime.now() - timedelta(days=BACKUP_RETENTION_DAYS)

    for filename in os.listdir(BACKUP_DIR):
        if not filename.endswith('.db'):
            continue
        # 跳过当前数据库文件
        if filename == os.path.basename(DB_PATH):
            continue
        # 只处理我们命名规则的备份
        if not (filename.startswith('odb_backup_') or
                filename.startswith('odb_manual_') or
                filename.startswith('odb_emergency_')):
            continue

        # ⚠️ 安全检查：不删除7天内的备份，防止误删
        filepath = os.path.join(BACKUP_DIR, filename)
        file_date = _parse_backup_date(filename)
        if file_date is None:
            # 文件名无法解析时，退回用 mtime，保守处理不删除
            continue
        if file_date < threshold:
            age_days = (datetime.now() - file_date).days
            if age_days < 7:
                continue  # 禁止删除7天内的备份
            try:
                os.remove(filepath)
            except Exception:
                pass


def _init_archive_tables():
    """初始化归档表（结构与原表相同）"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # 任务归档表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS archived_tasks (
        id INTEGER PRIMARY KEY,
        plan_date DATE NOT NULL,
        account_id INTEGER,
        task_name TEXT NOT NULL,
        content_type_id INTEGER,
        previous_content_type_id INTEGER,
        publish_time TIME,
        task_description TEXT,
        plan_quantity INTEGER DEFAULT 0,
        submitted_quantity INTEGER DEFAULT 0,
        status TEXT,
        priority INTEGER DEFAULT 0,
        created_at TIMESTAMP,
        updated_at TIMESTAMP,
        archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # 作品归档表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS archived_works (
        id INTEGER PRIMARY KEY,
        task_id INTEGER NOT NULL,
        work_title TEXT NOT NULL,
        content_type_id INTEGER,
        publish_time TIME,
        raw_data TEXT,
        diagnosis_signal TEXT,
        diagnosis_conclusion TEXT,
        diagnosis_reason TEXT,
        diagnosis_action TEXT,
        diagnosed_at TIMESTAMP,
        created_at TIMESTAMP,
        updated_at TIMESTAMP,
        archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # 诊断记录归档表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS archived_diagnosis (
        id INTEGER PRIMARY KEY,
        task_id INTEGER,
        account_id INTEGER,
        platform TEXT NOT NULL,
        signal TEXT NOT NULL,
        signal_code TEXT NOT NULL,
        conclusion TEXT,
        reason TEXT,
        action TEXT,
        raw_data TEXT,
        cleaned_data TEXT,
        diagnosis_mode TEXT,
        created_at TIMESTAMP,
        archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    cursor.execute('CREATE INDEX IF NOT EXISTS idx_archived_task_date ON archived_tasks(plan_date)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_archived_work_task ON archived_works(task_id)')

    conn.commit()
    conn.close()


def _auto_archive():
    """自动归档超过3个月的旧数据"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    threshold = (datetime.now() - timedelta(days=ARCHIVE_THRESHOLD_MONTHS * 30)).strftime('%Y-%m-%d')

    try:
        # 归档旧任务
        cursor.execute('''
        INSERT OR IGNORE INTO archived_tasks
        SELECT *, CURRENT_TIMESTAMP FROM task_plans WHERE plan_date < ?
        ''', (threshold,))
        archived_tasks = cursor.rowcount

        # 归档旧作品（关联旧任务）
        cursor.execute('''
        INSERT OR IGNORE INTO archived_works
        SELECT *, CURRENT_TIMESTAMP FROM works
        WHERE task_id IN (SELECT id FROM task_plans WHERE plan_date < ?)
        ''', (threshold,))
        archived_works = cursor.rowcount

        # 归档旧诊断记录
        cursor.execute('''
        INSERT OR IGNORE INTO archived_diagnosis
        SELECT *, CURRENT_TIMESTAMP FROM diagnosis_records WHERE created_at < ?
        ''', (threshold,))
        archived_diag = cursor.rowcount

        # 删除已归档的数据（只删除任务，作品和诊断记录通过外键或手动清理）
        if archived_tasks > 0:
            # 先删作品，再删任务
            cursor.execute('DELETE FROM works WHERE task_id IN (SELECT id FROM task_plans WHERE plan_date < ?)', (threshold,))
            cursor.execute('DELETE FROM task_plans WHERE plan_date < ?', (threshold,))

        conn.commit()
    except Exception:
        conn.rollback()
    finally:
        conn.close()


def get_archive_stats():
    """获取归档统计信息"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    stats = {'tasks': 0, 'works': 0, 'diagnosis': 0}
    try:
        cursor.execute("SELECT COUNT(*) FROM archived_tasks")
        stats['tasks'] = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM archived_works")
        stats['works'] = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM archived_diagnosis")
        stats['diagnosis'] = cursor.fetchone()[0]
    except sqlite3.OperationalError:
        pass  # 归档表不存在
    finally:
        conn.close()

    return stats


def get_backup_list():
    """获取备份文件列表（日期从文件名中解析，而非文件修改时间）"""
    if not os.path.exists(BACKUP_DIR):
        return []

    backups = []
    for filename in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if not filename.endswith('.db'):
            continue
        if not (filename.startswith('odb_backup_') or
                filename.startswith('odb_manual_') or
                filename.startswith('odb_emergency_')):
            continue
        filepath = os.path.join(BACKUP_DIR, filename)
        try:
            size = os.path.getsize(filepath)
        except Exception:
            continue
        # 优先从文件名中解析日期；失败时退回文件修改时间
        file_date = _parse_backup_date(filename)
        if file_date:
            # 文件名中包含时间（HHMMSS）则显示完整，否则只显示日期
            name_no_ext = filename[:-3]
            has_time = name_no_ext.count('_') >= 2
            if has_time:
                date_str = file_date.strftime('%Y-%m-%d %H:%M:%S')
            else:
                date_str = file_date.strftime('%Y-%m-%d')
        else:
            mtime = datetime.fromtimestamp(os.path.getmtime(filepath))
            date_str = mtime.strftime('%Y-%m-%d %H:%M:%S') + ' ⚠️'
        backups.append({
            'filename': filename,
            'size': size,
            'date': date_str
        })
    return backups


def restore_from_backup(backup_filename):
    """从备份恢复数据库"""
    backup_path = os.path.join(BACKUP_DIR, backup_filename)
    if not os.path.exists(backup_path):
        return False, "备份文件不存在"

    try:
        # 先备份当前数据库
        if os.path.exists(DB_PATH):
            emergency_backup = f"odb_emergency_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
            shutil.copy2(DB_PATH, os.path.join(BACKUP_DIR, emergency_backup))

        # 恢复
        shutil.copy2(backup_path, DB_PATH)
        return True, "恢复成功"
    except Exception as e:
        return False, f"恢复失败: {str(e)}"


def export_to_csv(table_name, start_date=None, end_date=None):
    """导出数据为CSV"""
    import csv

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    date_field_map = {
        'task_plans': 'plan_date',
        'works': 'created_at',
        'diagnosis_records': 'created_at'
    }

    date_field = date_field_map.get(table_name, 'created_at')

    query = f"SELECT * FROM {table_name}"
    params = []
    conditions = []

    if start_date:
        conditions.append(f"{date_field} >= ?")
        params.append(start_date)
    if end_date:
        conditions.append(f"{date_field} <= ?")
        params.append(end_date)

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY " + date_field + " DESC"

    cursor.execute(query, params)
    rows = cursor.fetchall()
    columns = [desc[0] for desc in cursor.description]

    csv_path = os.path.join(get_data_dir(), f"export_{table_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
    with open(csv_path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)

    conn.close()
    return csv_path, len(rows)


def _init_default_data():
    """初始化默认数据"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # 检查是否已初始化
    cursor.execute("SELECT COUNT(*) FROM content_types")
    count = cursor.fetchone()[0]
    if count > 0:
        conn.close()
        return

    # 初始化默认内容类型
    default_content_types = {
        "douyin": [
            ("口播", "真人出镜讲解"),
            ("录屏", "屏幕录制演示"),
            ("图文", "图文轮播形式"),
            ("剧情", "故事剧情演绎"),
            ("知识科普", "干货知识分享")
        ],
        "xiaohongshu": [
            ("图文笔记", "图片+文字形式"),
            ("口播视频", "真人出镜讲解"),
            ("Vlog", "生活记录视频"),
            ("测评", "产品测评推荐"),
            ("教程", "保姆级教程")
        ],
        "wechat_video": [
            ("口播", "真人出镜讲解"),
            ("录屏", "屏幕录制演示"),
            ("品牌宣传", "品牌形象展示"),
            ("知识分享", "干货知识分享"),
            ("社交内容", "社交互动内容")
        ]
    }

    for platform, types in default_content_types.items():
        for name, desc in types:
            cursor.execute('''
            INSERT OR IGNORE INTO content_types (platform, type_name, type_desc, is_default)
            VALUES (?, ?, ?, 1)
            ''', (platform, name, desc))

    # 初始化平台指标配置
    default_metrics = {
        "douyin": [
            ("play_count", "播放量", "number", 1, 1, "请输入播放量", 1),
            ("completion_rate", "完播率(%)", "percent", 1, 1, "如 45", 2),
            ("like_count", "点赞数", "number", 1, 1, "请输入点赞数", 3),
            ("comment_count", "评论数", "number", 1, 1, "请输入评论数", 4),
            ("share_count", "转发数", "number", 1, 1, "请输入转发数", 5),
            ("collection_count", "收藏数", "number", 0, 0, "非核心指标", 6)
        ],
        "xiaohongshu": [
            ("view_count", "浏览量", "number", 1, 1, "请输入浏览量", 1),
            ("like_count", "点赞数", "number", 1, 1, "请输入点赞数", 2),
            ("collection_count", "收藏数", "number", 1, 1, "请输入收藏数", 3),
            ("comment_count", "评论数", "number", 1, 1, "请输入评论数", 4),
            ("share_count", "转发数", "number", 0, 0, "非核心指标", 5),
            ("completion_rate", "完播率(%)", "percent", 0, 0, "非核心指标", 6)
        ],
        "wechat_video": [
            ("play_count", "播放量", "number", 1, 1, "请输入播放量", 1),
            ("completion_rate", "完播率(%)", "percent", 1, 1, "如 40", 2),
            ("like_count", "点赞数", "number", 1, 1, "请输入点赞数", 3),
            ("share_count", "转发数", "number", 1, 1, "请输入转发数", 4),
            ("comment_count", "评论数", "number", 0, 0, "非核心指标", 5),
            ("collection_count", "收藏数", "number", 0, 0, "非核心指标", 6)
        ]
    }

    for platform, metrics in default_metrics.items():
        for key, label, mtype, enabled, is_judge, placeholder, sort in metrics:
            cursor.execute('''
            INSERT OR IGNORE INTO platform_metrics
            (platform, metric_key, metric_label, metric_type, is_enabled, is_judge_active, placeholder, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (platform, key, label, mtype, enabled, is_judge, placeholder, sort))

    # 初始化全局配置
    default_configs = [
        ("current_platform", "douyin", "string", "当前选中的平台"),
        ("default_publish_time", "12:00:00", "string", "默认发布时间"),
        ("ai_model", "gpt-4o-mini", "string", "AI模型名称"),
        ("ai_base_url", "https://api.openai.com/v1", "string", "AI接口地址"),
        ("batch_size", "10", "integer", "批量诊断数量上限")
    ]

    for key, value, ctype, desc in default_configs:
        cursor.execute('''
        INSERT OR IGNORE INTO global_config (config_key, config_value, config_type, description)
        VALUES (?, ?, ?, ?)
        ''', (key, value, ctype, desc))

    # 初始化默认知识库
    default_knowledge = [
        ("平台规则", "抖音初始流量池", "抖音新作品需突破500播放量才能进入下一轮推荐池", "douyin", 1, 1),
        ("平台规则", "小红书初始流量池", "小红书新作品需突破200浏览量才能进入下一轮推荐", "xiaohongshu", 1, 1),
        ("平台规则", "视频号初始流量池", "视频号新作品需突破300播放量才能进入下一轮推荐", "wechat_video", 1, 1),
        ("运营策略", "抖音爆款结构", "开头痛点+中间干货+结尾引导关注", "douyin", 2, 1),
        ("运营策略", "小红书标题技巧", "标题带'保姆级/教程/避坑/清单'等关键词", "xiaohongshu", 2, 1),
        ("运营策略", "视频号社交属性", "口播增加'转发给需要的朋友'引导", "wechat_video", 2, 1),
        ("内容优化", "抖音完播率优化", "前3秒强钩子，BGM卡点，节奏紧凑", "douyin", 3, 1),
        ("内容优化", "小红书封面设计", "使用大字报风格，突出核心卖点", "xiaohongshu", 3, 1),
        ("内容优化", "视频号发布时间", "建议18:00-22:00发布，用户活跃度最高", "wechat_video", 3, 1)
    ]

    for cat, title, content, platform, priority, enabled in default_knowledge:
        cursor.execute('''
        INSERT OR IGNORE INTO knowledge_base
        (category, title, content, platform, priority, is_enabled)
        VALUES (?, ?, ?, ?, ?, ?)
        ''', (cat, title, content, platform, priority, enabled))

    conn.commit()
    conn.close()


def get_connection():
    """获取数据库连接"""
    return sqlite3.connect(DB_PATH)


def test_connection():
    """测试数据库连接"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM accounts")
        count = cursor.fetchone()[0]
        conn.close()
        return True, f"数据库连接成功，账号数: {count}"
    except Exception as e:
        return False, f"数据库连接失败: {str(e)}"


if __name__ == "__main__":
    init_database()
    success, msg = test_connection()
    print(f"数据库初始化: {msg}")