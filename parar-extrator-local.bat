@echo off
cd /d "%~dp0"
echo Parando os servicos locais do Prospect AI...
docker compose -f docker-compose.yml -f docker-compose.local.yml stop
echo Servicos parados. Os dados do banco local foram preservados.
pause
