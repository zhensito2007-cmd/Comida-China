@echo off
REM Versión web (Django) para el local. Primera vez: se crea el entorno y la base de datos.
cd /d %~dp0
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements-web.txt
REM Modo LOCAL con DEBUG=0 (sin pantallas de error técnicas). La clave secreta se crea sola en .secret_key
REM OJO: runserver NO es un servidor de produccion; sirve para un local con pocos aparatos en su red interna.
set DEBUG=0
python manage.py respaldar --motivo inicio
python manage.py migrate
REM Primera vez: sin usuarios no se puede entrar, asi que se pide crear el administrador.
python manage.py shell -c "import sys; from django.contrib.auth.models import User; sys.exit(0 if User.objects.exists() else 1)" >nul 2>&1
if errorlevel 1 echo Primera vez: crea el usuario administrador (la clave no se ve al escribirla).
if errorlevel 1 python manage.py createsuperuser
python manage.py collectstatic --noinput -v 0
echo.
echo Para entrar desde otros aparatos de la red del local usa una de estas direcciones (puerto 8000):
ipconfig | findstr /i "IPv4"
echo Si Windows pregunta por el Firewall, permite solo la red PRIVADA.
echo.
python manage.py runserver 0.0.0.0:8000 --noreload
