@echo off
REM Versión web (Django). Primera vez: se crea el entorno y la base de datos.
cd /d %~dp0
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements-web.txt
python manage.py migrate
REM Permite entrar desde otros aparatos de la red del local (celular, tablet)
set ALLOWED_HOSTS=*
python manage.py runserver 0.0.0.0:8000
