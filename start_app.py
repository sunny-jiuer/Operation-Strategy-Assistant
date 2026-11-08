# -*- coding: utf-8 -*-
"""
ODB 运营决策大脑 - 一键启动器
双击 start.bat 即自动运行此脚本
功能：环境检查、依赖安装、配置初始化、启动应用
"""

import os
import sys
import subprocess
import time


def check_python():
    print("[1/4] 检查 Python 环境...")
    version = sys.version.split()[0]
    major, minor = int(version.split('.')[0]), int(version.split('.')[1])
    if major < 3 or (major == 3 and minor < 10):
        print(f"\n  [错误] Python 版本过低: {version}")
        print(f"  需要 Python 3.10 或更高版本")
        print(f"  下载地址: https://www.python.org/downloads/")
        print(f"  安装时请勾选 'Add Python to PATH'\n")
        return False
    print(f"  [OK] Python {version}")
    return True


def check_dependencies():
    print("\n[2/4] 检查依赖包...")
    required = [
        ('streamlit', 'streamlit'),
        ('openai', 'openai'),
        ('pandas', 'pandas'),
        ('openpyxl', 'openpyxl'),
        ('docx', 'python-docx'),
        ('PyPDF2', 'PyPDF2'),
    ]
    missing = []
    for module, package in required:
        try:
            __import__(module)
        except ImportError:
            missing.append(package)

    if missing:
        print(f"  发现缺失依赖: {', '.join(missing)}")
        print("  正在安装（使用国内镜像源加速）...\n")
        try:
            result = subprocess.run(
                [sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt',
                 '-i', 'https://pypi.tuna.tsinghua.edu.cn/simple'],
                capture_output=False,
                text=True,
                cwd=os.path.dirname(os.path.abspath(__file__))
            )
            if result.returncode != 0:
                print("\n  [错误] 依赖安装失败！")
                print("  请检查网络连接后重试，或手动执行:")
                print("  pip install -r requirements.txt\n")
                return False
        except Exception as e:
            print(f"\n  [错误] 依赖安装异常: {e}\n")
            return False
        print("\n  [OK] 依赖安装完成")
    else:
        print("  [OK] 所有依赖已就绪")
    return True


def check_config():
    print("\n[3/4] 检查配置文件...")
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
    example_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env.example')

    if not os.path.exists(env_path):
        if os.path.exists(example_path):
            import shutil
            shutil.copy(example_path, env_path)
            print("  [!] 已从模板创建 .env 配置文件")
            print("      请编辑 .env 填写 OPENAI_API_KEY 后重启")
            print("      不填写也可使用，但 AI 诊断功能将不可用")
        else:
            print("  [!] 未找到 .env.example 模板")
            print("      AI 诊断功能将不可用")
    else:
        print("  [OK] 配置文件已存在")
    return True


def launch_app():
    print("\n[4/4] 启动应用...")
    print()
    print("=" * 50)
    print("  应用启动中，请稍候...")
    print("  浏览器将自动打开")
    print("  如未打开请访问: http://localhost:8501")
    print()
    print("  关闭此窗口即可退出应用")
    print("=" * 50)
    print()

    launch_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'launch.py')
    try:
        result = subprocess.run(
            [sys.executable, launch_script],
            cwd=os.path.dirname(os.path.abspath(__file__))
        )
        return result.returncode == 0
    except KeyboardInterrupt:
        print("\n\n  用户中断，正在退出...")
        return True
    except Exception as e:
        print(f"\n  [错误] 启动失败: {e}\n")
        return False


def main():
    print("=" * 50)
    print("  运营决策大脑 (ODB) - 一键启动")
    print("=" * 50)
    print()

    if not check_python():
        input("\n按回车键退出...")
        sys.exit(1)

    if not check_dependencies():
        input("\n按回车键退出...")
        sys.exit(1)

    if not check_config():
        input("\n按回车键退出...")
        sys.exit(1)

    try:
        success = launch_app()
    except KeyboardInterrupt:
        print("\n\n  用户中断，已退出。")
        return

    if not success:
        print("\n应用异常退出")
        input("\n按回车键退出...")
        sys.exit(1)


if __name__ == '__main__':
    main()
