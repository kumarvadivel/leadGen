@echo off
echo Starting containers (restores backup automatically if fresh)...
docker compose up -d --build
echo.
echo Dashboard: http://localhost:3000
echo API:       http://localhost:8000/docs
