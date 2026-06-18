@echo off
cd /d "%~dp0"
echo Starting Bank Credit Agent at http://127.0.0.1:8000
echo Keep this window open while using the web page.
agent1\Scripts\python.exe -m bank_agent.server --host 127.0.0.1 --port 8000
pause
