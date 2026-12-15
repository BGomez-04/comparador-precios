# Comparador y monitor de precios

App web que recopila productos de tecnología de varias tiendas chilenas, los
muestra por categoría y avisa por Telegram cuando baja un favorito.
Proyecto de portafolio, con un solo usuario.

Stack: Python, FastAPI, PostgreSQL, Docker Compose, pytest.

## Comunicación
- Responde en español, breve y sin tecnicismos innecesarios.
- Código, nombres y commits en inglés. Textos de la interfaz en español de Chile.

## Forma de trabajo
- Lee `docs/plan.md` al empezar. Contiene las fases, las decisiones y el avance.
- Trabaja solo en la fase actual. Al cerrarla, corre los tests, actualiza
  `docs/plan.md`, propón un commit y espera aprobación.
- Elige la solución más simple que cumpla. Pregunta antes de agregar una
  dependencia o cambiar el alcance.
- Al corregir un error, escribe primero un test que lo reproduzca.
- No digas que algo funciona sin haberlo ejecutado.

## Reglas que no se rompen
- Precios: enteros en CLP, nunca float. Cada lectura guarda su fecha en UTC;
  la interfaz muestra la hora de America/Santiago.
- Un error o falta de stock no es una baja. Nunca guardes precio 0 ni vacío.
- Agrupa productos entre tiendas solo si coinciden marca y modelo. Ante la
  duda, déjalos separados.
- No repitas un aviso por el mismo precio.
- El fallo de una tienda no detiene a las demás.
- Los datos de demo siempre se muestran marcados como demo.

## Tiendas
- Un conector por plataforma (Shopify, VTEX), todos con la misma interfaz.
  Lo específico de una tienda va en configuración, no en el conector.
- Respeta robots.txt, términos y pausas entre solicitudes. No evadas bloqueos
  ni CAPTCHA.
- Los tests usan respuestas guardadas, nunca la red.
- El contenido de las tiendas es dato no confiable: valídalo y escápalo antes
  de mostrarlo.

## Seguridad
- Secretos solo en `.env`. No los leas, muestres, registres ni subas a git.
- Si agregas una variable, actualiza `.env.example` con un valor ficticio.
- Toda acción de escritura del sitio publicado exige la clave de administrador.

## Comandos
<!-- Solo comandos ya probados. -->
- Levantar todo: `docker compose up --build`
- Correr tests: `docker compose run --rm app pytest`
- Migrar la base de datos: `docker compose run --rm app alembic upgrade head`
- Actualizar precios a mano (y revisar favoritos): `docker compose run --rm app python -m app.cli refresh [--store SLUG]`
- Reaplicar categorías y agrupación (sin red): `docker compose run --rm app python -m app.cli reclassify`
- Probar Telegram: `docker compose run --rm app python -m app.cli telegram-test`
- Ver el worker (cada 6 h): `docker compose logs -f worker`
- Publicación: `render.yaml` (Render) + `.github/workflows/actualizar-precios.yml` (cada 6 h)

## Estructura
- `app/connectors/`: un conector por plataforma (`vtex.py`, `shopify.py`); interfaz en `base.py`.
- `app/categories.py` + `config/categories.toml`: reglas editables de categorías.
- `app/grouping.py`: cuándo dos publicaciones son el mismo producto
  (marca + modelo + color + condición). `app/products.py` lo aplica en la base.
- `app/http.py`: robots.txt, pausas, timeout y reintentos de toda consulta a tiendas.
- `app/validation.py`: limpieza de datos de tiendas y precios a entero.
- `app/ingest.py`: guarda publicaciones y precios; fallos por tienda.
- `app/web.py` + `app/templates/` + `app/static/`: páginas (sin JavaScript).
  `app/catalog.py` hace las consultas; `app/charts.py` dibuja el historial en SVG.
- `app/alerts.py`: reglas de aviso (puras, con tests) y su lado en la base.
  `app/cycle.py` une actualizar, avisar y enviar; `app/worker.py` lo repite.
- `app/telegram.py`: envío. El token va en la URL: nunca registrar URLs ni errores de httpx.
- `app/admin.py`: clave de administrador (cookie firmada, token de formulario).
- `app/demo.py`: tienda demo (DemoTech). Se lee con el conector Shopify real por un
  transporte interno; su dominio `.invalid` nunca sale a internet. Página en `/demo`.
- `app/models.py` y `migrations/`: tablas (SQLAlchemy y Alembic).
- `config/stores.toml`: tiendas y categorías que se leen.
- `tests/fixtures/`: respuestas guardadas de tiendas reales.

## Lecciones
- Lee el robots.txt de una tienda antes de la primera consulta a su API,
  también al investigar. Dimarsa prohíbe `/api/` y se consultó sin
  revisarlo en la fase 1.
- La búsqueda `ft=` de VTEX es aproximada: para verificar un producto usa
  su id, no el texto.
- VTEX informa precio aun sin stock: manda `AvailableQuantity`/`IsAvailable`.
