@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ============================================
echo  Prospect AI - Extrator LOCAL (Google Maps)
echo ============================================

where docker >nul 2>nul
if errorlevel 1 (
  echo [ERRO] Docker nao encontrado. Instale o Docker Desktop: https://www.docker.com/products/docker-desktop/
  pause
  exit /b 1
)

docker info >nul 2>nul
if not errorlevel 1 goto docker_ready

echo.
echo Docker Desktop nao esta em execucao. Iniciando o Docker Desktop...
if exist "C:\Program Files\Docker\Docker\Docker Desktop.exe" (
  start "" "C:\Program Files\Docker\Docker\Docker Desktop.exe"
) else (
  if exist "%LOCALAPPDATA%\Docker\Docker Desktop.exe" (
    start "" "%LOCALAPPDATA%\Docker\Docker Desktop.exe"
  ) else (
    echo [ERRO] Nao encontrei o Docker Desktop. Abra-o manualmente e rode este arquivo novamente.
    pause
    exit /b 1
  )
)

echo Aguardando o motor do Docker iniciar (pode levar 1-3 minutos)...
set /a docker_tentativas=0
:docker_wait
timeout /t 3 /nobreak >nul
docker info >nul 2>nul
if not errorlevel 1 goto docker_ready
set /a docker_tentativas+=1
if %docker_tentativas% geq 100 (
  echo.
  echo [ERRO] O Docker nao terminou de iniciar em ~5 minutos.
  echo Abra o Docker Desktop, aguarde o status "Engine running" e rode este arquivo de novo.
  pause
  exit /b 1
)
goto docker_wait

:docker_ready
echo Docker pronto.
echo.
echo Subindo Postgres, Redis, backend, worker, agendador e frontend...
echo O primeiro build instala o Chromium e pode demorar alguns minutos.
echo.

docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build postgres redis backend celery_worker celery_beat frontend
if errorlevel 1 (
  echo.
  echo [ERRO] Falha ao iniciar os containers. Veja as mensagens acima.
  pause
  exit /b 1
)

echo.
echo Aguardando o frontend compilar (primeira vez pode levar 1-2 minutos)...
timeout /t 15 /nobreak >nul
start "" http://localhost:3000/extrator

echo.
echo Extrator local iniciado em: http://localhost:3000/extrator
echo Se a pagina nao abrir, aguarde alguns segundos e atualize o navegador.
echo Para parar os servicos locais, execute: parar-extrator-local.bat
echo.
pause
endlocal
