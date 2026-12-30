@echo off
setlocal
cd /d "%~dp0"
title Gestão Inteligente de Estoque
if exist ".venv\Scripts\python.exe" goto dependencies
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m venv .venv
) else (
    where python >nul 2>nul
    if errorlevel 1 goto missingpython
    python -m venv .venv
)
if errorlevel 1 goto failed
:dependencies
if exist ".venv\dependencias_v2.ok" goto run
echo Instalando dependencias. A primeira execucao precisa de internet...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
type nul > ".venv\dependencias_v2.ok"
:run
".venv\Scripts\python.exe" executar.py
if errorlevel 1 goto failed
exit /b 0
:missingpython
echo Python nao foi encontrado. Instale Python 3.10 ou superior de python.org
echo e marque Add python.exe to PATH. Se a empresa restringir instalacoes, peca ao TI.
pause
exit /b 1
:failed
echo.
echo Nao foi possivel iniciar. Copie a mensagem de erro acima para diagnostico.
echo Confira Python 3.10 ou superior e acesso a internet na primeira instalacao.
pause
exit /b 1
