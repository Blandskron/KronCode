"""Sustituye el hook de Django incluido en PyInstaller.

El hook estándar copia la base `db.sqlite3` que encuentre junto a `manage.py`
(datos reales del usuario) y añade todo el código fuente de Django como datos.
`kroncode.spec` declara explícitamente los submódulos, plantillas y traducciones.
"""

datas = []
hiddenimports = []
