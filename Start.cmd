@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto fail
)
".venv\Scripts\python.exe" -c "import langgraph.graph,flask,feedparser,bs4,requests" 2>nul
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
)
echo Open http://127.0.0.1:8765 in your browser
".venv\Scripts\python.exe" app.py
:fail
pause
