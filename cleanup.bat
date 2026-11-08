@echo off
REM ============================================
REM  ODB Project Regular Cleanup Script
REM  Cleans: temp files, caches, old logs, old backups
REM  Safety: never delete current DB, never delete backups within 7 days
REM ============================================
setlocal enabledelayedexpansion

cd /d "%~dp0"
echo ============================================
echo   ODB Project Cleanup Script
echo ============================================
echo.

REM 1. Clean Python cache directories
echo [1] Cleaning Python cache directories...
if exist "__pycache__" (
    rmdir /s /q "__pycache__" 2>nul
    echo     Removed: __pycache__
)
for /d %%d in (*.pyc) do (
    if exist "%%d\__pycache__" (
        rmdir /s /q "%%d\__pycache__" 2>nul
        echo     Removed: %%d\__pycache__
    )
)
del /s /q *.pyc 2>nul
echo     Done.
echo.

REM 2. Clean temporary files
echo [2] Cleaning temporary files...
del /q *.tmp 2>nul
del /q *.bak 2>nul
del /q *.swp 2>nul
del /q *.old 2>nul
del /q *.orig 2>nul
del /q _dup_report.txt 2>nul
del /q _dup_output.txt 2>nul
echo     Done.
echo.

REM 3. Clean old log files (keep current streamlit.log if locked)
echo [3] Cleaning old log files...
if exist "data\streamlit.log" (
    REM Try to delete, ignore error if file is locked
    del /q "data\streamlit.log" 2>nul
    if exist "data\streamlit.log" (
        echo     Note: streamlit.log is locked by running process, skipped.
    ) else (
        echo     Removed: data\streamlit.log
    )
)
echo     Done.
echo.

REM 4. Clean old backups (older than 7 days)
REM Safety: never delete current database, never delete backups within 7 days
echo [4] Cleaning old backups (older than 7 days)...
set "today_date=%date%"
set /a backup_count=0

if exist "data\backups" (
    pushd "data\backups"
    forfiles /M *.db /D -7 /C "cmd /c if @isdir==FALSE echo     Deleting old backup: @file && del /q @path 2>nul"
    popd
) else (
    echo     No backup directory found.
)
echo     Done.
echo.

REM 5. Clean old cleanup backups (older than 30 days)
echo [5] Cleaning old cleanup backups (older than 30 days)...
if exist "backup_before_cleanup" (
    pushd "backup_before_cleanup"
    forfiles /D -30 /C "cmd /c if @isdir==TRUE echo     Removing old cleanup backup: @file && rmdir /s /q @path 2>nul"
    popd
) else (
    echo     No cleanup backup directory found.
)
echo     Done.
echo.

REM 6. Verify current database integrity
echo [6] Verifying current database...
if exist "data\odb_main.db" (
    echo     OK: data\odb_main.db exists (not deleted)
) else (
    echo     WARNING: data\odb_main.db not found!
)
echo.

echo ============================================
echo   Cleanup Complete!
echo ============================================
echo.
echo Notes:
echo   - Current database (odb_main.db) is never deleted
echo   - Backups within 7 days are preserved
echo   - Run this script periodically to keep project clean
echo.
pause
