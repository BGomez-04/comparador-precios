# Precios Tech: monitor de precios de tecnología en Chile

Reúne audífonos, teclados, mouse y monitores de tres tiendas chilenas, guarda
el historial de cada precio y avisa por **Telegram** cuando baja un producto
que sigues.

**Sitio:** <https://comparador-precios-k672.onrender.com> (plan gratis: si está dormido, tarda cerca de un minuto en abrir) · Hecho con Python, FastAPI, PostgreSQL y Docker.

![Catálogo filtrado por mouse](docs/screenshots/catalogo.jpg)

## En un minuto

- **Catálogo** con buscador, categorías, filtros por tienda y precio, y orden
  por precio o por mayor baja. Funciona en el celular.
- **Ficha** de cada producto: foto, precio por tienda, precio más bajo
  registrado, gráfico del historial y link a la tienda.
- **Favoritos** con precio objetivo opcional. Hay aviso por Telegram si el
  precio baja 5% o más, o si cruza el objetivo. Nunca dos avisos por el mismo precio.
- **Actualización automática** cada 6 horas.
- **Tienda demo**, marcada como DEMO, para ver un aviso sin esperar a que
  baje un precio real: en `/demo` bajas un precio y llega exactamente un aviso.

| Ficha con historial | Tienda demo | Celular |
|---|---|---|
| ![Ficha](docs/screenshots/historial.jpg) | ![Demo](docs/screenshots/demo.jpg) | ![Celular](docs/screenshots/celular.jpg) |

El aviso que mandó la demo por Telegram (en una tienda real no lleva la
primera línea y el link va a la tienda):

```
[DEMO] Precio de la tienda de demostración, no es real.
Bajó de precio: Mouse Gamer DemoTech DM305 Negro
Tienda Demo: $24.990 → $22.490 (-10%)
http://127.0.0.1:8000/demo
```

## Datos: de dónde salen y qué no hace

| Tienda | Plataforma | Qué se lee |
|---|---|---|
| Casa Royal | VTEX | Audífonos, parlantes, mouse, teclados y monitores gamer |
| Audiomusica | VTEX | Audífonos y parlantes |
| Acer Store | Shopify | Monitores y accesorios Acer |

- Solo se leen **catálogos públicos**: `products.json` en Shopify y la
  búsqueda pública de VTEX. No se hace scraping de HTML.
- Antes de cada consulta se lee y se respeta el **robots.txt**. Hay pausas
  de 2 s entre solicitudes, timeout, pocos reintentos y un User-Agent que
  identifica al proyecto. No se evaden bloqueos. Revisé unas 80 tiendas y
  la mayoría bloquea este tipo de acceso o no usa Shopify ni VTEX.
- **Limitación honesta:** estas tres tiendas casi no venden los mismos
  productos, así que hoy la app funciona sobre todo como **monitor de
  precios** (historial, bajas y avisos). La agrupación entre tiendas está
  hecha y probada, pero solo junta productos cuando coinciden marca y
  modelo. Si se suma una tienda con productos en común, las comparaciones
  aparecen solas.
- Los precios son los que publica cada tienda. El precio final lo define la
  tienda.

## Arquitectura

```mermaid
flowchart LR
  subgraph Tiendas
    V[VTEX<br/>Casa Royal, Audiomusica]
    S[Shopify<br/>Acer Store]
    D[Tienda demo<br/>dentro de la app]
  end
  C[Cliente HTTP<br/>robots.txt, pausas, reintentos] --> V & S
  CV[Conector VTEX] --> C
  CS[Conector Shopify] --> C
  CS -. transporte interno .-> D
  I[Ingesta<br/>validación, categorías, agrupación] --> CV & CS
  I --> DB[(PostgreSQL)]
  A[Reglas de aviso] --> DB
  A --> T[Telegram]
  W[Cada 6 h<br/>worker local o GitHub Actions] --> I
  W --> A
  WEB[Web FastAPI<br/>HTML sin JavaScript] --> DB
```

- **Un conector por plataforma** con la misma interfaz. Lo propio de cada
  tienda (dominio, categorías, etiquetas) vive en `config/stores.toml`.
- **Ingesta:** valida todo lo que llega de una tienda (es dato no
  confiable), convierte precios a enteros en CLP y guarda una lectura con
  fecha en UTC. Sin stock o con error, no se guarda precio. El fallo de una
  tienda no detiene a las demás; tras 3 fallos seguidos, la tienda se
  muestra "con problemas".
- **Categorías** con reglas editables en `config/categories.toml`. Lo que
  no calza queda en "sin clasificar".
- **Agrupación conservadora:** dos publicaciones son el mismo producto solo
  si coinciden marca, código de modelo, color y condición. Ante la duda,
  quedan separadas.
- **Avisos:** la referencia es el precio al marcar el favorito y después el
  del último aviso. Cada aviso se guarda antes de enviarse, así un corte de
  Telegram no lo repite ni lo pierde.

## Decisiones técnicas

- **HTML generado en el servidor, sin JavaScript.** La política de
  seguridad del sitio (CSP) bloquea cualquier script. El gráfico del
  historial es un SVG dibujado en Python, con la misma información en tabla.
- **Enteros para el dinero.** Los precios se leen como `Decimal` y se
  guardan como enteros en CLP. El 5% se calcula con enteros, sin `float`.
- **Reglas de aviso como funciones puras**, escritas primero como tests:
  baja de 5% exacta y justo bajo 5%, rearme del objetivo, mismo precio
  repetido, sin stock.
- **Clave de administrador** para toda escritura: cookie firmada con HMAC,
  HttpOnly y SameSite=Strict, token en cada formulario, chequeo de origen y
  bloqueo tras 5 intentos fallidos. Leer el sitio es público.
- **Secretos solo en variables de entorno.** El token de Telegram va en la
  URL de su API, así que los registros de la librería HTTP están apagados y
  hay un test que verifica que el token no aparezca en logs ni errores.
- **La tienda demo pasa por el conector real:** sus solicitudes van a un
  dominio `.invalid`, que no existe en internet, y la app las responde
  internamente desde la base. Su marca es ficticia (DemoTech), para que
  nunca se agrupe con productos reales.
- **Sin librerías de tareas ni de Telegram.** Basta un ciclo simple y una
  llamada HTTP.

## Correr en local

Requisito: Docker.

```bash
cp .env.example .env    # y completa los valores (ver comentarios del archivo)
docker compose up --build
```

Abre <http://127.0.0.1:8000>. La primera carga de precios:

```bash
docker compose run --rm app python -m app.cli refresh
```

| Comando | Para qué |
|---|---|
| `docker compose run --rm app pytest` | Tests (usan respuestas guardadas, nunca la red) |
| `docker compose run --rm app python -m app.cli refresh [--store SLUG]` | Actualizar precios y revisar favoritos |
| `docker compose run --rm app python -m app.cli reclassify` | Reaplicar categorías y agrupación sin consultar tiendas |
| `docker compose run --rm app python -m app.cli telegram-test` | Probar la configuración de Telegram |
| `docker compose logs -f worker` | Ver la actualización automática |

## Publicación (Render, plan gratis)

`render.yaml` crea el sitio y una base PostgreSQL gratuitos. El plan
gratis no incluye un worker, así que la actualización cada 6 horas la hace
GitHub Actions (`.github/workflows/actualizar-precios.yml`): llama a un
endpoint protegido con la clave de administrador. Si la última
actualización fue hace menos de una hora, la llamada se omite.

Límites del plan gratis, según la documentación de Render:

- El sitio se duerme tras 15 minutos sin visitas y tarda cerca de un minuto
  en despertar.
- La base gratuita **vence a los 30 días** de creada; hay 14 días más para
  pasarla a pago antes de que se borre.
- GitHub pausa las tareas programadas de un repositorio público sin
  actividad durante 60 días.

## Tests

212 tests con pytest sobre una base PostgreSQL real de prueba. Cubren:

- Los conectores, con respuestas reales guardadas de cada tienda.
- robots.txt, pausas y reintentos.
- Validación de precios y agrupación.
- Reglas de aviso y envío a Telegram (simulado).
- Fallos de tiendas, clave de administrador y escape de contenido.
- La tienda demo, incluido "exactamente un aviso por baja".

---

Proyecto personal de portafolio, sin relación con las tiendas.
