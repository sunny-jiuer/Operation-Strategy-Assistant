"""
ODB 运营决策大脑 - 启动器
架构：subprocess 启动 Streamlit + 自动开浏览器
启动方式: python launch.py → subprocess: python -m streamlit run app.py
"""

import os
import sys
import time
import subprocess
import webbrowser
import socket


def get_app_dir():
    """获取应用根目录"""
    return os.path.dirname(os.path.abspath(__file__))


def find_free_port(start=8501, end=8520):
    """查找可用端口"""
    for port in range(start, end):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('127.0.0.1', port))
                return port
        except OSError:
            continue
    return 8501


def kill_existing_process_on_port(port):
    """终止占用指定端口的进程（防止僵尸进程）"""
    try:
        result = subprocess.run(
            ['netstat', '-ano'],
            capture_output=True, text=True, timeout=5
        )
        pids = set()
        for line in result.stdout.splitlines():
            if f':{port}' in line and 'LISTENING' in line:
                parts = line.strip().split()
                pid = int(parts[-1])
                if pid > 0:
                    pids.add(pid)
        
        for pid in pids:
            print(f"[清理] 终止占用端口 {port} 的进程 PID={pid}")
            subprocess.run(
                ['taskkill', '/F', '/PID', str(pid)],
                capture_output=True, timeout=5
            )
            time.sleep(0.5)
        
        if pids:
            print(f"[清理] 已终止 {len(pids)} 个旧进程")
            time.sleep(1)  # 等待端口释放
    except Exception as e:
        print(f"[清理] 清理旧进程时出错: {e}")


def wait_for_server(port, timeout=60, process=None, log_path=None):
    """
    等待服务器就绪（返回 HTTP 200 或日志显示就绪均算成功）
    如果传入 process 参数，会同时监控子进程是否已退出
    如果传入 log_path，会读取日志文件判断就绪状态
    
    注意: Streamlit 在端口监听后可能返回 404（应用尚未初始化完成），
    此函数会通过 HTTP 状态码 + 日志内容双重判断服务器是否就绪
    """
    import urllib.request
    import urllib.error

    url = f"http://localhost:{port}"
    start_time = time.time()
    last_status = None
    poll_count = 0
    server_alive = False       # 服务器是否已开始响应（即使是404）
    server_alive_time = None   # 服务器首次响应的时间
    log_ready = False           # 日志是否显示"就绪"

    while time.time() - start_time < timeout:
        # 检查子进程是否已退出（启动失败快速发现）
        if process is not None:
            retcode = process.poll()
            if retcode is not None:
                print(f"[错误] 子进程已退出，退出码: {retcode}")
                if log_path and os.path.exists(log_path):
                    try:
                        with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
                            log_content = f.read()
                        if log_content:
                            print("--- 子进程输出 ---")
                            print(log_content[-2000:])
                            print("--- 子进程输出结束 ---")
                    except Exception:
                        pass
                return False

        # 检查日志是否显示就绪
        if not log_ready and log_path and os.path.exists(log_path):
            try:
                with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
                    log_content = f.read()
                if 'You can now view your Streamlit app' in log_content:
                    log_ready = True
                    print("[OK] 日志显示 Streamlit 已就绪")
                    # 给一点时间让 HTTP 端点也准备好
                    time.sleep(1)
                    return True
            except Exception:
                pass

        try:
            resp = urllib.request.urlopen(url, timeout=2)
            status = resp.getcode()
            if status == 200:
                if server_alive:
                    elapsed_alive = time.time() - server_alive_time
                    print(f"[OK] 服务器就绪！(端口 {port}, 已存活 {elapsed_alive:.1f}s 后就绪)")
                return True
            if not server_alive:
                server_alive = True
                server_alive_time = time.time()
                print(f"[信息] 服务器已存活（状态码: {status}），等待应用就绪...")
            last_status = status
        except urllib.error.HTTPError as e:
            if not server_alive:
                server_alive = True
                server_alive_time = time.time()
                print(f"[信息] 服务器已存活（状态码: {e.code}），等待应用就绪...")
            last_status = e.code
        except urllib.error.URLError as e:
            reason = str(e.reason) if hasattr(e, 'reason') else str(e)
            if 'Connection refused' in reason or '10061' in str(e):
                last_status = 'refused'
                server_alive = False
                server_alive_time = None
            elif 'timed out' in reason or '10060' in str(e):
                last_status = 'timeout'
            else:
                last_status = f'urlerror: {reason[:50]}'
        except OSError as e:
            last_status = f'oserror: {e}'
        except Exception as e:
            last_status = f'other: {type(e).__name__}'

        poll_count += 1
        if poll_count % 20 == 0:
            if log_path and os.path.exists(log_path):
                try:
                    with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
                        lines = f.readlines()
                    if lines:
                        print(f"  [日志] {lines[-1].strip()[:100]}")
                except Exception:
                    pass
            alive_info = f", 已存活{time.time() - server_alive_time:.1f}s" if server_alive else ""
            ready_info = ", 日志就绪" if log_ready else ""
            print(f"  等待中... 端口 {port}, 最后状态: {last_status}{alive_info}{ready_info}")

        time.sleep(0.5)

    print(f"[警告] 服务器超时（{timeout}s），最后状态: {last_status}")
    if server_alive:
        print("[警告] 服务器端口已响应但未返回200，可能应用初始化较慢")
    if log_path and os.path.exists(log_path):
        try:
            with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
                log_content = f.read()
            if log_content:
                print("--- 超时后的子进程输出 ---")
                print(log_content[-3000:])
                print("--- 输出结束 ---")
        except Exception:
            pass
    return False


def run_diagnostics():
    """运行启动前诊断检查"""
    print("=" * 50)
    print("  ODB 诊断模式 - 检查环境和依赖")
    print("=" * 50)
    print()

    # 1. Python 版本
    print(f"[1] Python 版本: {sys.version}")

    # 2. 项目目录
    app_dir = get_app_dir()
    print(f"[2] 项目目录: {app_dir}")

    # 3. 检查关键文件
    app_py = os.path.join(app_dir, 'app.py')
    print(f"[3] app.py 存在: {os.path.exists(app_py)}")

    # 4. 检查 Streamlit
    try:
        import streamlit
        print(f"[4] Streamlit: OK (v{streamlit.__version__})")
    except ImportError as e:
        print(f"[4] Streamlit: 缺失 - {e}")
        return False

    # 5. 检查业务模块
    modules = ['db_schema', 'account_manager', 'task_planner', 'config_manager',
               'knowledge_manager', 'work_manager', 'document_manager', 'ai_service']
    for mod_name in modules:
        try:
            if app_dir not in sys.path:
                sys.path.insert(0, app_dir)
            __import__(mod_name)
            print(f"[5] {mod_name}: OK")
        except Exception as e:
            print(f"[5] {mod_name}: 失败 - {e}")
            import traceback
            traceback.print_exc()

    # 6. 尝试导入 app 模块（不含 streamlit 运行）
    print("[6] 尝试加载 app.py ...")
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("app", app_py)
        # 只检查语法和基本导入，不执行模块代码
        import ast
        with open(app_py, 'r', encoding='utf-8') as f:
            ast.parse(f.read())
        print("[6] app.py: 语法检查通过")
    except SyntaxError as e:
        print(f"[6] app.py: 语法错误 - {e}")
        return False
    except Exception as e:
        print(f"[6] app.py: 检查失败 - {e}")

    # 7. 数据库检查
    try:
        from db_schema import get_db_path
        db_path = get_db_path()
        print(f"[7] 数据库路径: {db_path}")
        if os.path.exists(db_path):
            import sqlite3
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [row[0] for row in cursor.fetchall()]
            print(f"[7] 数据库表: {tables}")
            conn.close()
        else:
            print("[7] 数据库: 不存在（将在首次运行时创建）")
    except Exception as e:
        print(f"[7] 数据库检查失败: {e}")

    # 8. 端口检查
    port = find_free_port()
    print(f"[8] 可用端口: {port}")

    print()
    print("[诊断完成]")
    return True


def main():
    """主入口"""
    # ===== 诊断模式 =====
    if '--diagnose' in sys.argv:
        run_diagnostics()
        return

    # ===== 正常启动流程 =====
    # 启动前快速诊断（检查关键模块可导入）
    print("启动前检查...")
    app_dir = get_app_dir()
    try:
        orig_path = sys.path.copy()
        if app_dir not in sys.path:
            sys.path.insert(0, app_dir)
        import account_manager
        import task_planner
        import work_manager
        import config_manager
        print("[OK] 关键模块导入成功")
    except Exception as e:
        print(f"[错误] 启动前检查失败: {e}")
        import traceback
        traceback.print_exc()
        print("提示: 请运行 python launch.py --diagnose 进行详细诊断")
        return
    finally:
        sys.path = orig_path

    port = find_free_port()

    print("=" * 50)
    print("  ODB 运营决策大脑")
    print("=" * 50)
    print(f"  端口: {port}")
    print(f"  应用目录: {get_app_dir()}")
    print("=" * 50)
    print()
    print("正在启动服务器，浏览器将自动打开...")
    print("如未自动打开，请手动访问:")
    print(f"  http://localhost:{port}")
    print("关闭此窗口即可退出应用")
    print()

    # 启动 Streamlit 子进程
    process = None
    log_dir = os.path.join(get_app_dir(), 'data')
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, 'streamlit.log')
    log_file = None

    # 启动前清理：终止占用目标端口的旧进程
    kill_existing_process_on_port(port)

    try:
        # 尝试清理旧日志文件
        try:
            if os.path.exists(log_path):
                os.remove(log_path)
        except PermissionError:
            # 文件被占用，使用带时间戳的新文件名
            log_path = os.path.join(log_dir, f'streamlit_{int(time.time())}.log')
            print(f"[信息] 旧日志被占用，使用新日志文件: {os.path.basename(log_path)}")

        log_file = open(log_path, 'w', encoding='utf-8')

        cmd = [
            sys.executable, '-m', 'streamlit', 'run', 'app.py',
            '--server.port', str(port),
            '--server.headless', 'true',
            '--browser.gatherUsageStats', 'false',
            '--server.maxUploadSize', '50',
            '--global.developmentMode', 'false',
        ]
        env = os.environ.copy()
        env['STREAMLIT_SERVER_HEADLESS'] = 'true'
        process = subprocess.Popen(
            cmd, cwd=get_app_dir(), env=env,
            stdout=log_file, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        )
    except FileNotFoundError as e:
        print(f"[错误] 找不到可执行文件: {e}")
        if log_file:
            log_file.close()
        return
    except PermissionError as e:
        print(f"[错误] 权限不足: {e}")
        if log_file:
            log_file.close()
        return
    except Exception as e:
        print(f"[错误] 启动子进程失败: {e}")
        if log_file:
            log_file.close()
        return

    if process is None:
        print("[错误] 子进程未创建")
        return

    # 等待服务器就绪（传入 process 以便监控子进程是否已退出）
    print("等待服务器就绪...")
    if not wait_for_server(port, timeout=60, process=process, log_path=log_path):
        # 启动失败，强制清理子进程
        print("[错误] 服务器未成功启动，正在清理...")
        try:
            process.kill()
            process.wait(timeout=3)
        except Exception:
            pass
        if log_file:
            log_file.close()
        print("已清理。请检查日志后重试。")
        return

    print(f"[OK] 服务器已启动: http://localhost:{port}")

    # 额外等待 2 秒，确保应用完全加载
    print("等待应用加载完成...")
    time.sleep(2)

    # 打开浏览器
    url = f"http://localhost:{port}"
    print(f"正在打开浏览器: {url}")
    try:
        webbrowser.open(url, new=2)
    except Exception:
        pass

    # 保持主进程存活，等待子进程结束（带超时保护）
    print()
    print("服务器运行中... 关闭此窗口即退出")
    try:
        while True:
            try:
                retcode = process.wait(timeout=1)
                if retcode is not None:
                    print(f"子进程已退出，退出码: {retcode}")
                    break
            except subprocess.TimeoutExpired:
                continue
    except KeyboardInterrupt:
        print("\n正在停止服务...")
        try:
            process.kill()
            process.wait(timeout=3)
        except Exception:
            pass
        print("已停止")
    finally:
        if log_file:
            log_file.close()
        print(f"日志已保存到: {log_path}")


if __name__ == '__main__':
    main()
