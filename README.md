# Cambio de uso de local a vivienda · Barcelona

Introduce una referencia catastral y la app:

1. **Catastro**: rellena calle, número, escalera, planta, puerta, código postal, uso, superficie y año del inmueble, y lee
   todos los inmuebles de la finca (con 20 caracteres, el local; con 14, la finca entera).
2. **PIU** (Portal d'Informació Urbanística): comprueba la calificación urbanística de la parcela. Tiene que ser **13a** o **13b**.
3. **Densidad**: suma los m² construidos **sobre rasante** de todos los inmuebles de la finca (planta baja incluida, sin
   sótanos ni semisótanos) y divide entre **80, 85 y 100 m²** para obtener el número máximo de viviendas.
   Cabe si *viviendas actuales + 1 ≤ máximo*.
4. **Veredicto**: sí / no / depende del módulo, con avisos (patrimonio, suspensiones de licencias, 13E Eixample...).

Los edificios sin división horizontal (un solo inmueble, planta «OD») se desglosan con el detalle por plantas del Catastro.

Solo usa datos públicos (sin titulares ni valores). Es orientativo: no sustituye la consulta urbanística ni el informe técnico.

## Local

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/uvicorn app.main:app --reload
.venv/bin/python -m pytest -q
```

## Granollers

Si el Catastro sitúa la finca en Granollers, la calificación se toma del Mapa Urbanístic de Catalunya
(servicio de la Diputació de Barcelona) en el centro de la parcela, y se evalúa con el POUM de Granollers
(`app/granollers.py`): 1A, 1B y 1C admiten vivienda. La densidad usa un único módulo de 85 m² con el redondeo
del POUM (fracción ≥ 0,50 hacia arriba). Criterio completo en `/calificaciones?municipio=granollers`.

## Les Franqueses del Vallès

Misma vía que Granollers (Mapa Urbanístic de Catalunya), con el criterio del PGO y su modificación sobre densidad
y vivienda en planta baja (DOGC 10-3-2025, `app/franqueses.py`): Zona I (illa tancada) y Zona II (perímetres
reguladors, plurifamiliar) admiten vivienda; densidad = techo / 80 m², redondeado al entero más próximo (art. 56.bis).
Un local (techo previsto para otros usos) solo puede pasar a vivienda con protección oficial (art. 173.3): la app lo
avisa siempre. El código común está en `app/muc.py`; añadir otro municipio es un fichero de reglas más.

## Acceso

La app pide iniciar sesión. Quien tenga el **código de invitación** se registra en `/registro`
(nombre, correo y contraseña). La primera cuenta que se crea es administradora (o las de `ADMIN_EMAILS`)
y en **Usuarios** puede ver las cuentas, desactivarlas, borrarlas, darles una contraseña nueva y cambiar el código.

Variables de entorno:

- `DATABASE_URL`: PostgreSQL donde se guardan los usuarios (tablas `cu_usuarios` y `cu_ajustes`). Sin ella se usa SQLite local, que en Render se borra en cada despliegue.
- `SECRET_KEY`: clave para firmar la cookie de sesión.
- `SESSION_HTTPS_ONLY=1`: cookie solo por HTTPS.
- `INVITE_CODE`: código de invitación inicial (luego se cambia desde Usuarios).
- `ADMIN_EMAILS` (opcional): correos separados por comas que serán administradores al registrarse.
