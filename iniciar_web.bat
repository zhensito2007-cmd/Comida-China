@echo off
REM Versión web (Django) para el local. Primera vez: se crea el entorno y la base de datos.
cd /d %~dp0
if not exist .venv python -m venv .venv
if not exist .venv\Scripts\activate.bat goto sinpython
call .venv\Scripts\activate
REM Si no hay internet pero ya se instalo antes, esto falla sin consecuencias y el sistema arranca igual.
pip install -q -r requirements-web.txt
REM Modo LOCAL con DEBUG=0 (sin pantallas de error técnicas). La clave secreta se crea sola en .secret_key
REM OJO: runserver NO es un servidor de produccion; sirve para un local con pocos aparatos en su red interna.
set DEBUG=0
python manage.py respaldar --motivo inicio
if errorlevel 1 echo AVISO: no se pudo crear el respaldo de inicio. Revisa el mensaje de arriba.
python manage.py migrate
if errorlevel 1 goto error
REM Primera vez: sin un administrador no se puede entrar. El codigo 3 significa "no hay"; otro codigo es un error real.
python manage.py comprobar_admin
if errorlevel 3 goto crearadmin
if errorlevel 1 goto error
goto seguir
:crearadmin
echo.
echo Primera vez: crea el usuario administrador (la clave no se ve al escribirla).
python manage.py createsuperuser
if errorlevel 1 goto error
:seguir
python manage.py collectstatic --noinput -v 0
if errorlevel 1 goto error
echo.
echo Para entrar desde otros aparatos de la red del local usa una de estas direcciones (puerto 8000):
ipconfig | findstr /i "IPv4"
echo Si Windows pregunta por el Firewall, permite solo la red PRIVADA.
echo.
python manage.py runserver 0.0.0.0:8000 --noreload
pause
goto fin
:sinpython
echo No se pudo crear el entorno de Python. Instala Python 3.12 o superior (marca "Add python.exe to PATH") y vuelve a abrir este archivo.
pause
goto fin
:error
echo.
echo El sistema NO se inicio por el error de arriba. Copia el mensaje y avisa a quien lo mantiene.
pause
:fin
