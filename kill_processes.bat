@echo off
chcp 65001 >nul 2>&1
setlocal enabledelayedexpansion
title ODB 系统进程清理工具

echo ═══════════════════════════════════════════════════
echo          ODB 运营策略助手 - 进程清理工具
echo ═══════════════════════════════════════════════════
echo.

:: ===== 配置区 =====
:: 项目端口
set "PORT=8501"
:: 项目路径关键字（用于匹配命令行中包含此路径的进程）
set "PROJ_PATH=运营策略助手"
:: 目标进程名列表（分号分隔）
set "TARGET_PROCS=streamlit;python.exe"

echo [扫描目标]
echo   端口: %PORT%
echo   路径关键字: %PROJ_PATH%
echo   进程名: %TARGET_PROCS%
echo.

:: ===== 扫描进程 =====
set "found_count=0"
set "killed_count=0"
set "failed_count=0"
set "pid_list="
set "pid_names="

echo [1/3] 正在扫描相关进程...
echo ───────────────────────────────────────────────────

:: 方法1：通过端口查找进程（最精准）
for /f "tokens=5" %%a in ('netstat -ano -p tcp 2^>nul ^| findstr ":!PORT! " ^| findstr "LISTENING"') do (
    set "pid=%%a"
    set "already=0"
    :: 去重检查
    for %%p in (!pid_list!) do (
        if "%%p"=="!pid!" set "already=1"
    )
    if "!already!"=="0" (
        set /a found_count+=1
        set "pid_list=!pid_list! !pid!"
        :: 获取进程名
        set "proc_name=未知"
        for /f "tokens=1" %%n in ('tasklist /fi "PID eq !pid!" /nh /fo csv 2^>nul') do (
            set "proc_name=%%~n"
        )
        set "pid_names=!pid_names!!pid!|!proc_name!|端口%PORT%,"
        echo   [!found_count!] PID:!pid!  进程:!proc_name!  匹配:端口%PORT%
    )
)

:: 方法2：通过进程名 + 项目路径匹配
for %%P in (%TARGET_PROCS:;= %) do (
    for /f "tokens=2 delims=," %%a in ('tasklist /fi "imagename eq %%P" /nh /fo csv 2^>nul') do (
        set "pid=%%a"
        set "pid=!pid:"=!"
        :: 去掉引号
        set "pid=!pid: =!"
        :: 去重
        set "already=0"
        for %%p in (!pid_list!) do (
            if "%%p"=="!pid!" set "already=1"
        )
        if "!already!"=="0" (
            :: 检查命令行是否包含项目路径（使用wmic）
            set "path_match=0"
            for /f "tokens=*" %%cmd in ('wmic process where "ProcessId=!pid!" get CommandLine /value 2^>nul ^| findstr /i "%PROJ_PATH%"') do (
                set "path_match=1"
            )
            if "!path_match!"=="1" (
                set /a found_count+=1
                set "pid_list=!pid_list! !pid!"
                set "pid_names=!pid_names!!pid!|%%P|项目路径,"
                echo   [!found_count!] PID:!pid!  进程:%%P  匹配:项目路径
            )
        )
    )
)

:: 方法3：匹配 streamlit 进程（无论路径）
for /f "tokens=2 delims=," %%a in ('tasklist /fi "imagename eq streamlit.exe" /nh /fo csv 2^>nul') do (
    set "pid=%%a"
    set "pid=!pid:"=!"
    set "pid=!pid: =!"
    set "already=0"
    for %%p in (!pid_list!) do (
        if "%%p"=="!pid!" set "already=1"
    )
    if "!already!"=="0" (
        set /a found_count+=1
        set "pid_list=!pid_list! !pid!"
        set "pid_names=!pid_names!!pid!|streamlit.exe|进程名,"
        echo   [!found_count!] PID:!pid!  进程:streamlit.exe  匹配:进程名
    )
)

echo ───────────────────────────────────────────────────
echo.
echo 扫描完成：共发现 %found_count% 个相关进程
echo.

if "%found_count%"=="0" (
    echo ✅ 未发现任何相关进程，系统已是干净状态。
    echo.
    pause
    exit /b 0
)

:: ===== 确认提示 =====
echo [2/3] 确认清理
echo ───────────────────────────────────────────────────
echo 以下进程将被终止：
for %%p in (%pid_list%) do (
    echo   - PID: %%p
)
echo.
echo ⚠️  此操作不可撤销，请确认！
echo.
choice /c YN /m "确认终止以上进程 (Y=是 N=否)"
if errorlevel 2 (
    echo.
    echo ❌ 已取消操作，未终止任何进程。
    echo.
    pause
    exit /b 0
)

echo.
echo [3/3] 正在终止进程...
echo ───────────────────────────────────────────────────

:: ===== 执行终止 =====
set "success_list="
set "failed_list="

for %%p in (%pid_list%) do (
    :: 跳过系统关键进程（PID 0=System Idle, 4=System, 等等）
    if "%%p"=="0" (
        echo   [跳过] PID:%%p 是系统关键进程 (System Idle)
    ) else if "%%p"=="4" (
        echo   [跳过] PID:%%p 是系统关键进程 (System)
    ) else if "%%p"=="8" (
        echo   [跳过] PID:%%p 是系统关键进程 (System)
    ) else (
        :: 尝试终止进程
        taskkill /f /pid %%p >nul 2>&1
        if !errorlevel! equ 0 (
            set /a killed_count+=1
            set "success_list=!success_list! %%p"
            :: 获取进程名
            set "pname=未知"
            for %%n in (!pid_names!) do (
                for /f "tokens=1,2 delims=|" %%a in ("%%n") do (
                    if "%%a"=="%%p" set "pname=%%b"
                )
            )
            echo   [成功] PID:%%p  进程:!pname!  已终止
        ) else (
            set /a failed_count+=1
            set "failed_list=!failed_list! %%p"
            echo   [失败] PID:%%p  可能需要管理员权限
        )
    )
)

echo ───────────────────────────────────────────────────
echo.
echo ═══════════════════════════════════════════════════
echo                    清理结果报告
echo ═══════════════════════════════════════════════════
echo.
echo   扫描到的进程:  %found_count%
echo   成功终止:      %killed_count%
echo   未能终止:      %failed_count%
echo.

if %killed_count% gtr 0 (
    echo ✅ 已终止的进程:
    for %%p in (%success_list%) do (
        set "pname=未知"
        set "pmatch=未知"
        for %%n in (!pid_names!) do (
            for /f "tokens=1,2,3 delims=|" %%a in ("%%n") do (
                if "%%a"=="%%p" (
                    set "pname=%%b"
                    set "pmatch=%%c"
                )
            )
        )
        echo     PID:%%p  进程:!pname!  匹配方式:!pmatch!
    )
    echo.
)

if %failed_count% gtr 0 (
    echo ❌ 未能终止的进程:
    for %%p in (%failed_list%) do (
        echo     PID:%%p  (可能需要管理员权限或进程已自行退出)
    )
    echo.
    echo 💡 提示: 如果有进程未能终止，请右键此脚本选择
    echo          "以管理员身份运行"后重试。
    echo.
)

:: ===== 清理残留日志文件 =====
if exist "%~dp0streamlit.log" (
    del "%~dp0streamlit.log" >nul 2>&1
    if not exist "%~dp0streamlit.log" (
        echo 🗑️  已清理残留日志文件: streamlit.log
    )
)

echo ═══════════════════════════════════════════════════
echo.

:: 弹窗提示清理结果
set "msg=进程清理完成！\n\n扫描到: %found_count% 个进程\n成功终止: %killed_count% 个\n未能终止: %failed_count% 个"
if %failed_count% gtr 0 (
    set "msg=%msg%\n\n部分进程未能终止，可能需要管理员权限。"
)
mshta javascript:alert(decodeURIComponent("%msg%").replace(/\\n/g,"\n"));close()

echo 清理完成。
echo.
pause
