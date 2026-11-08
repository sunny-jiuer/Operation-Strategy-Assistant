"""
模拟数据生成脚本
用于生成包含不同状态（未开始、进行中、完成、失败）的任务数据
方便本地预览状态流程的实际效果

使用方法:
    python generate_mock_data.py          # 生成模拟数据（不清空现有）
    python generate_mock_data.py --clear  # 清空现有任务后重新生成
    python generate_mock_data.py --force  # 跳过确认，强制清空并生成
"""

import sys
import os
from datetime import datetime, timedelta

# 添加项目路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from db_schema import init_database, get_connection
from task_planner import TaskPlanner, STATUS_NOT_STARTED, STATUS_IN_PROGRESS, STATUS_COMPLETED, STATUS_FAILED


def create_mock_accounts():
    """创建模拟账号"""
    conn = get_connection()
    cursor = conn.cursor()

    # 检查是否已有账号
    cursor.execute("SELECT COUNT(*) FROM accounts")
    count = cursor.fetchone()[0]
    if count > 0:
        print(f"[INFO] 已有 {count} 个账号，跳过创建")
        conn.close()
        return

    # 创建模拟账号
    mock_accounts = [
        ("抖音主号-科技解说", "douyin", "科技类账号，专注AI和编程教学"),
        ("抖音副号-生活日常", "douyin", "生活记录、Vlog分享"),
        ("小红书-穿搭达人", "xiaohongshu", "时尚穿搭、好物推荐"),
        ("小红书-读书笔记", "xiaohongshu", "读书分享、知识博主"),
        ("视频号-品牌宣传", "wechat_video", "企业品牌官方账号")
    ]

    for name, platform, desc in mock_accounts:
        cursor.execute('''
            INSERT OR IGNORE INTO accounts (account_name, platform, account_desc)
            VALUES (?, ?, ?)
        ''', (name, platform, desc))

    conn.commit()
    conn.close()
    print(f"[SUCCESS] 创建了 {len(mock_accounts)} 个模拟账号")


def create_mock_content_types():
    """创建模拟内容类型（如果不存在）"""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM content_types")
    count = cursor.fetchone()[0]
    if count > 0:
        print(f"[INFO] 已有 {count} 个内容类型，跳过创建")
        conn.close()
        return

    mock_types = [
        ("douyin", "口播", "真人出镜讲解"),
        ("douyin", "录屏", "屏幕录制演示"),
        ("douyin", "图文", "图文轮播形式"),
        ("xiaohongshu", "图文笔记", "图片+文字形式"),
        ("xiaohongshu", "口播视频", "真人出镜讲解"),
        ("wechat_video", "品牌宣传", "品牌形象展示"),
        ("wechat_video", "知识分享", "干货知识分享")
    ]

    for platform, name, desc in mock_types:
        cursor.execute('''
            INSERT OR IGNORE INTO content_types (platform, type_name, type_desc)
            VALUES (?, ?, ?)
        ''', (platform, name, desc))

    conn.commit()
    conn.close()
    print(f"[SUCCESS] 创建了 {len(mock_types)} 个模拟内容类型")


def create_mock_tasks(clear_existing=False):
    """创建包含四种状态的模拟任务"""
    planner = TaskPlanner()
    conn = get_connection()
    cursor = conn.cursor()

    # 清空现有任务
    if clear_existing:
        cursor.execute("DELETE FROM task_plans")
        conn.commit()
        print("[INFO] 已清空现有任务")

    # 获取账号和内容类型ID
    cursor.execute("SELECT id, account_name, platform FROM accounts")
    accounts = cursor.fetchall()

    cursor.execute("SELECT id, platform, type_name FROM content_types")
    content_types = cursor.fetchall()

    conn.close()

    if not accounts:
        print("[ERROR] 没有可用的账号，请先创建账号")
        return

    # 获取今天的日期
    today = datetime.now().strftime('%Y-%m-%d')
    yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
    tomorrow = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')

    # 准备四种状态的任务数据
    mock_tasks = [
        # 1. 未开始状态
        {
            'plan_date': tomorrow,
            'task_name': '【未开始】科技类AI工具评测视频',
            'plan_quantity': 3,
            'submitted_quantity': 0,
            'status': STATUS_NOT_STARTED,
            'description': '评测最新AI工具，对比功能和优缺点',
            'priority': 2
        },
        {
            'plan_date': tomorrow,
            'task_name': '【未开始】春日穿搭图文笔记',
            'plan_quantity': 5,
            'submitted_quantity': 0,
            'status': STATUS_NOT_STARTED,
            'description': '春季日常穿搭分享，5套搭配方案',
            'priority': 1
        },
        # 2. 进行中状态
        {
            'plan_date': today,
            'task_name': '【进行中】Python编程教学视频系列',
            'plan_quantity': 10,
            'submitted_quantity': 4,
            'status': STATUS_IN_PROGRESS,
            'description': 'Python从入门到实战，每周更新2-3集',
            'priority': 2
        },
        {
            'plan_date': today,
            'task_name': '【进行中】读书笔记分享',
            'plan_quantity': 4,
            'submitted_quantity': 2,
            'status': STATUS_IN_PROGRESS,
            'description': '本月读完4本书，分享核心观点',
            'priority': 1
        },
        {
            'plan_date': today,
            'task_name': '【进行中】品牌宣传片拍摄',
            'plan_quantity': 2,
            'submitted_quantity': 1,
            'status': STATUS_IN_PROGRESS,
            'description': '新版品牌形象宣传视频，分上下两集',
            'priority': 3
        },
        # 3. 已完成状态
        {
            'plan_date': yesterday,
            'task_name': '【已完成】短视频剪辑技巧教程',
            'plan_quantity': 5,
            'submitted_quantity': 5,
            'status': STATUS_COMPLETED,
            'description': '分享5种常用的短视频剪辑技巧',
            'priority': 2
        },
        {
            'plan_date': yesterday,
            'task_name': '【已完成】护肤好物推荐',
            'plan_quantity': 3,
            'submitted_quantity': 3,
            'status': STATUS_COMPLETED,
            'description': '本月回购的3款护肤好物测评',
            'priority': 1
        },
        # 4. 已失败状态
        {
            'plan_date': yesterday,
            'task_name': '【已失败】AI绘画教程系列',
            'plan_quantity': 8,
            'submitted_quantity': 2,
            'status': STATUS_FAILED,
            'description': 'AI绘画工具教程系列，但效果不及预期',
            'priority': 2
        },
        {
            'plan_date': yesterday,
            'task_name': '【已失败】职场技能分享',
            'plan_quantity': 6,
            'submitted_quantity': 1,
            'status': STATUS_FAILED,
            'description': '职场软技能分享系列，数据表现不佳',
            'priority': 1
        }
    ]

    # 为每个任务分配账号和内容类型
    created_count = 0
    for i, task in enumerate(mock_tasks):
        # 循环分配账号
        account = accounts[i % len(accounts)]
        account_id = account[0]
        platform = account[2]

        # 获取该平台的内容类型
        platform_types = [ct for ct in content_types if ct[1] == platform]
        content_type_id = platform_types[i % len(platform_types)][0] if platform_types else None

        # 创建任务
        task_id = planner.create_task(
            plan_date=task['plan_date'],
            task_name=task['task_name'],
            plan_quantity=task['plan_quantity'],
            account_id=account_id,
            content_type_id=content_type_id,
            task_description=task['description'],
            priority=task['priority']
        )

        if task_id:
            # 更新提交数量和状态
            conn = get_connection()
            cursor = conn.cursor()

            if task['status'] == STATUS_FAILED:
                # 失败状态：直接设置，不通过计算
                cursor.execute('''
                    UPDATE task_plans
                    SET submitted_quantity = ?, status = ?, updated_at = ?
                    WHERE id = ?
                ''', (task['submitted_quantity'], task['status'],
                      datetime.now().strftime('%Y-%m-%d %H:%M:%S'), task_id))
            else:
                # 其他状态：通过 update_task 更新
                planner.update_task(task_id, submitted_quantity=task['submitted_quantity'])

            conn.commit()
            conn.close()
            created_count += 1
            print(f"  + 创建任务: {task['task_name']} [{task['status']}]")

    print(f"\n[SUCCESS] 共创建了 {created_count} 个模拟任务")


def show_summary():
    """显示模拟数据汇总"""
    conn = get_connection()
    cursor = conn.cursor()

    print("\n" + "=" * 60)
    print("模拟数据汇总")
    print("=" * 60)

    # 统计各状态数量
    cursor.execute('''
        SELECT status, COUNT(*) as count
        FROM task_plans
        GROUP BY status
        ORDER BY count DESC
    ''')
    status_stats = cursor.fetchall()

    status_labels = {
        'not_started': '⬜ 未开始',
        'in_progress': '🔄 进行中',
        'completed': '✅ 已完成',
        'over_completed': '🎉 超额完成',
        'failed': '❌ 已失败'
    }

    print("\n📊 任务状态分布:")
    for status, count in status_stats:
        label = status_labels.get(status, status)
        bar = '█' * count
        print(f"  {label}: {count} 个 {bar}")

    # 按日期统计
    cursor.execute('''
        SELECT plan_date, COUNT(*) as count
        FROM task_plans
        GROUP BY plan_date
        ORDER BY plan_date DESC
    ''')
    date_stats = cursor.fetchall()

    print("\n📅 按日期分布:")
    for date, count in date_stats:
        print(f"  {date}: {count} 个任务")

    # 总统计
    cursor.execute('''
        SELECT
            COUNT(*) as total,
            SUM(plan_quantity) as total_plan,
            SUM(submitted_quantity) as total_submitted
        FROM task_plans
    ''')
    total_info = cursor.fetchone()

    if total_info and total_info[0] > 0:
        completion_rate = min(100, (total_info[2] or 0) / max(total_info[1], 1) * 100)
        print(f"\n📈 总体进度:")
        print(f"  总任务数: {total_info[0]}")
        print(f"  计划数量: {total_info[1]}")
        print(f"  完成数量: {total_info[2]}")
        print(f"  完成率: {completion_rate:.1f}%")

    conn.close()
    print("\n" + "=" * 60)
    print("✅ 模拟数据生成完成！请启动 Streamlit 查看效果")
    print("   运行命令: streamlit run app.py")
    print("=" * 60)


def main():
    """主函数"""
    # 解析命令行参数
    clear_existing = '--clear' in sys.argv or '--force' in sys.argv
    skip_confirm = '--force' in sys.argv

    print("=" * 60)
    print("📝 ODB 模拟数据生成器")
    print("=" * 60)
    print("\n本脚本将生成包含以下四种状态的任务数据:")
    print("  ⬜ 未开始  (not_started)")
    print("  🔄 进行中  (in_progress)")
    print("  ✅ 已完成  (completed)")
    print("  ❌ 已失败  (failed)")
    print()

    if clear_existing and not skip_confirm:
        print("[WARN] 即将清空所有现有任务！")
        print("[WARN] 按 Ctrl+C 取消，继续等待 3 秒...")
        import time
        try:
            time.sleep(3)
        except KeyboardInterrupt:
            print("\n[INFO] 已取消")
            sys.exit(0)

    # 确保数据库已初始化
    init_database()

    try:
        # 创建基础数据
        create_mock_accounts()
        create_mock_content_types()

        # 创建任务
        create_mock_tasks(clear_existing=clear_existing)

        # 显示汇总
        show_summary()

    except Exception as e:
        print(f"\n[ERROR] 生成模拟数据时出错: {str(e)}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()