@echo off
cd /d "C:\Users\23111\Desktop\docking project"

call .venv\Scripts\activate

start "" http://127.0.0.1:8012

uvicorn app:app --host 127.0.0.1 --port 8012 --reload