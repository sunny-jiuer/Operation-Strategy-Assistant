@echo off
chcp 65001 >nul
cd /d "d:\项目集\运营策略助手"
python generate_mock_data.py --force
pause