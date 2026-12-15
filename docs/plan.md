# Plan: comparador y monitor de precios

Estado: **Fase 7 cerrada: publicado en Render con actualización automática cada 6 h. Proyecto completo.**
Última actualización: 2026-12-15.

Tiendas activas: Casa Royal y Audiomusica (VTEX), y Acer Store (Shopify).
Dimarsa quedó fuera: su robots.txt prohíbe `/api/` y `fq=`.

## 1. Investigación de tiendas (fase 1)

Revisé unos 80 dominios chilenos con un User-Agent identificable
(`ComparadorPreciosCL/0.1 …`), 2 s de pausa entre solicitudes y 1 solicitud
por endpoint. Para cada uno probé `/products.json` (Shopify), la búsqueda
pública de VTEX (`/api/catalog_system/pub/products/search`), `robots.txt` y,
en los aptos, los términos y condiciones.

### Candidatas aptas

Conteo de resultados de búsqueda por término, medido el 2026-12-15.

| Tienda | Plataforma | Audio | Teclados | Mouse | Monitores | robots.txt | Términos |
|---|---|---|---|---|---|---|---|
| Casa Royal (casaroyal.cl) | VTEX | 148 | 87 | 126 | 15 (casi todos portátiles) | No bloquea `/api` | Sin cláusula sobre acceso automatizado. El contenido es suyo; permite copiarlo "a los efectos de ver información". |
| ~~Dimarsa (dimarsa.cl)~~ | VTEX | 78 | 14 | 51 | 0 | **Prohíbe `/api/` y `fq=`.** En la fase 1 lo marqué como permitido sin haberlo leído (error corregido en la fase 3). | Sin cláusula sobre acceso automatizado (secciones 1 a 11 leídas). |
| Acer Store (acerstore.cl) | Shopify | 1 | 1 | 2 | 23 | No bloquea `/products.json` | Sin cláusula sobre acceso automatizado. Operada por Netnow. |
| Audiomusica (audiomusica.com) | VTEX | 281 | 205* | 0 | 131* | No bloquea `/api` | Sin cláusula sobre acceso automatizado. |

\* En Audiomusica, "teclado" son teclados musicales y "monitor" son monitores de
estudio. Sirve para audio y para probar las reglas de categorías, no para
teclados ni monitores de computador.

Las marcas en común entre Casa Royal y Dimarsa (Logitech, JBL, Philips) se
midieron consultando la API de Dimarsa en contra de su robots.txt. Ese dato
no se usa.

### Descartadas

- **Términos restrictivos:** Sony Store (VTEX). Su texto prohíbe usar su
  material para uso comercial o público sin autorización escrita.
- **Catálogo poco útil:** Motorola (VTEX, solo celulares), Tarará (Shopify,
  guitarras), Dimeiggs (VTEX, librería) y baseus.cl (Shopify, mayoría
  carcasas; sus términos redirigen a otro dominio, nvh.cl).
- **Bloquean nuestro User-Agent (403) o tienen la API cerrada:** SP Digital,
  Winpy, PC Express, Weplay, JBL, Logitech, Altronics, Anker, Audiofans,
  Lápiz López, Easy (API 404/502) y Mi Store (API 401). No se evade.
- **Ni Shopify ni VTEX:** PC Factory, Paris, Hites, ABC, La Polar, Zmart,
  Microplay, MacOnline, Reifstore, Keychron.cl, Redragon.cl y otras.
- **Sin respuesta o dominio inexistente:** el resto de la lista.

### Limitaciones a tener en cuenta

- **Monitores tienen poca oferta comparable.** Casi todos son Acer y solo
  están en Acer Store, así que habrá pocas comparaciones de monitores
  entre tiendas.
- **Ninguna tienda entrega EAN ni modelo en un campo aparte.** El modelo sale
  del título (G305, M170, MK250). La agrupación será conservadora.
- **Puede haber duplicados dentro de una misma tienda.** Cada publicación se
  guarda por separado.

### Problema en fase 3: no hay productos comparables

Prueba real del 2026-12-15 con las 3 tiendas activas:

- 727 publicaciones en total: Casa Royal 560, Audiomusica 130 y Acer
  Store 37.
- 0 productos en más de una tienda. Incluso ignorando color y condición, no
  se repite ningún par marca más modelo entre tiendas.
- Solo dos marcas aparecen en dos tiendas (Behringer y Audio-Technica, en
  Casa Royal y Audiomusica), y con productos distintos.

La agrupación funciona, como muestran los tests, pero estas tiendas no venden
lo mismo. Opciones pendientes de decisión:

1. **Seguir con 3 tiendas.** Cumple "productos reales de al menos 3
   tiendas", pero la app sería un monitor de precios con pocas o ninguna
   comparación.
2. **Buscar una cuarta tienda** que venda las marcas de Casa Royal
   (Logitech, JBL, Redragon, UGREEN), revisando primero robots.txt y
   términos. Puede no haber ninguna.

**Decisión (2026-12-15): seguir con 3 tiendas.** La app funciona como
monitor de precios (historial, bajas y avisos) y compara solo cuando un
producto aparece en más de una tienda. El README lo dirá claramente. La
agrupación queda lista por si se suma una tienda después.

## 2. Decisiones técnicas

- **Interfaz:** HTML generado en el servidor con Jinja2 y CSS propio, sin
  framework de JavaScript. El gráfico de historial es SVG generado en
  Python.
- **Base de datos:** PostgreSQL con SQLAlchemy 2 y migraciones con Alembic.
- **HTTP:** httpx con timeout de 20 s, máximo 2 reintentos con espera
  creciente, pausa de 2 s entre páginas y User-Agent identificable.
- **Tareas cada 6 horas:** un contenedor `worker` con un ciclo simple
  (`python -m app.worker`), sin librería de tareas.
- **Telegram:** llamada directa a la API de bots con httpx, sin librería.
- **Clave de administrador:** escribir (favoritos, demo, actualización
  manual) exige `ADMIN_KEY`. Se ingresa una vez y queda en una cookie
  firmada. Leer es público.
- **Imágenes:** se muestran desde la URL de la tienda, sin copiarlas, y
  siempre con link a la tienda.

Dependencias a agregar: `fastapi`, `uvicorn`, `jinja2`, `python-multipart`,
`sqlalchemy`, `psycopg[binary]`, `alembic`, `httpx` y `pytest`.

## 3. Diseño

### Conectores
Interfaz común `fetch(store_config) -> list[RawListing]`, con los campos
`external_id`, `title`, `brand`, `url`, `image_url`, `store_category`,
`price_clp: int | None` y `available`.

- **VTEX:** recorre solo las categorías configuradas (`fq=C:/id/`), 50 por
  página. Precio desde `commertialOffer.Price` y stock desde
  `AvailableQuantity`.
- **Shopify:** `products.json?limit=250&page=N` y precio desde
  `variants[].price`.
- Lo específico de cada tienda va en `config/stores.toml` (dominio,
  plataforma, categorías que se leen).

### Reglas de categorías
Viven en `config/categories.toml` y se pueden editar. Cada regla es: tienda +
categoría de la tienda (o palabra del título) → audio, teclados, mouse o
monitores. Lo que no calza va a "sin clasificar".

### Agrupación
Se agrupa solo si coinciden la marca normalizada y un código de modelo
extraído del título (letras y dígitos, por ejemplo G305 o MK250), y no hay
otro código de modelo en conflicto. Ante la duda, quedan separados. Las
publicaciones sin código de modelo no se agrupan.

### Modelo de datos
- `stores`: plataforma, `is_demo`, estado, fallos seguidos y último error.
- `products`: el producto agrupado (marca, modelo, nombre, categoría).
- `listings`: la publicación en una tienda (URL, imagen, disponibilidad).
- `price_readings`: `listing_id`, `price_clp` (entero, CHECK > 0) y
  `read_at` (timestamptz en UTC).
- `favorites`: `product_id`, `target_price`, `reference_price` y
  `target_armed`.
- `alerts`: precio anterior, precio nuevo, porcentaje, motivo, link y
  fecha.

### Reglas de aviso
- Referencia inicial: el precio mínimo al marcar el favorito. Después, el
  del último aviso.
- Avisa si el precio es menor o igual al 95% de la referencia (cálculo con
  enteros).
- Avisa al cruzar el precio objetivo, y solo si `target_armed`. Se rearma
  cuando el precio vuelve a quedar sobre el objetivo.
- Nunca dos avisos seguidos con el mismo precio.
- Sin stock, error o precio vacío o 0: no se guarda lectura y no es una baja.

### Fallos
Cada tienda se actualiza por separado. Tras 3 fallos seguidos queda "con
problemas" y la interfaz lo muestra. Un éxito la resetea.

### Tienda demo
Productos ficticios de la marca DemoTech, para que nunca se agrupen con
productos reales. Se leen con el conector Shopify real y el mismo cliente
HTTP (robots.txt y `products.json`), pero las solicitudes al dominio
`demo.preciostech.invalid` se responden dentro de la app desde la tabla
`demo_products`. El dominio `.invalid` está reservado, así que la demo nunca
sale a internet. Se muestra marcada como **DEMO** en tarjetas, ficha,
favoritos y avisos. En `/demo`, con la clave, se cambia un precio, la demo
se actualiza al instante y se ve el aviso. "Restablecer" vuelve a los
precios originales y reinicia los favoritos demo para repetir la prueba.

## 4. Fases

| Fase | Contenido | Día |
|---|---|---|
| 1 | Investigación y plan | ✅ |
| 2 | Docker Compose, base de datos, migraciones, conector VTEX con Casa Royal de punta a punta y tests con respuestas guardadas | ✅ |
| 3 | Conector Shopify, resto de las tiendas, reglas de categorías, agrupación y tests | ✅ |
| 4 | Interfaz: inicio, buscador, categorías, filtros, orden, ficha con historial | ✅ |
| 5 | Favoritos, worker cada 6 h, Telegram, reglas de aviso y tests | ✅ |
| 6 | Tienda demo y prueba de "exactamente un aviso" | ✅ |
| 7 | Publicación, README con capturas, arquitectura y decisiones | 6-7 ✅ |

## 5. Pendiente de decidir

- **Dónde publicar (fase 7):** decidido: Render gratis (web + PostgreSQL) y GitHub
  Actions cada 6 h para actualizar, porque el plan gratis no tiene worker.
- **Bot de Telegram (fase 5):** hecho. El usuario creó el bot con BotFather y lo
  deja en `.env`.

## 6. Avance

- 2026-12-15: fase 1 terminada. El usuario eligió las 4 tiendas recomendadas.
- 2026-12-15: empieza la fase 2. Código y tests escritos (Compose, migración
  inicial, cliente HTTP con robots.txt, conector VTEX, guardado de precios y
  conteo de fallos). Sin ejecutar todavía.
- 2026-12-15: instalados Git, Docker Desktop y WSL2. Repositorio git creado
  (sin commits).
- 2026-12-15: fase 2 terminada.
  - Tests: 56 pasan, incluidos los de base de datos contra PostgreSQL.
  - Prueba real con Casa Royal: 559 publicaciones, 340 con precio y stock,
    ningún precio en 0, en 51 segundos con 17 consultas.
  - Comprobado contra la tienda que una publicación sin precio estaba
    realmente sin stock: VTEX igual informa precio en ese caso.
- 2026-12-15: fase 3 en curso (sin commit). Hecho y probado:
  - 108 tests pasan.
  - Conector Shopify (Acer Store, con filtro por etiquetas).
  - Reglas editables de categorías en `config/categories.toml`.
  - Agrupación por marca, modelo, color y condición, con tabla `products`
    (migración 0002) y comando `reclassify`.
  - Prueba real: el cliente bloqueó Dimarsa por su robots.txt. Se retiró
    de la configuración y su respuesta guardada se borró de los tests.
  - Decisión del usuario: seguir con 3 tiendas.
- 2026-12-15: fase 4 cerrada. Hecho y probado:
  - 134 tests pasan (26 nuevos: consultas, filtros, orden, páginas,
    escape de datos de tiendas, hora de Chile, gráfico y marca de demo).
  - Inicio con buscador, categorías con conteo, filtros por tienda y
    precio, orden por precio o mayor baja, y opción de incluir sin stock.
  - Ficha con foto, precio por tienda, mínimo registrado, link a la
    tienda, gráfico SVG del historial y la misma información en tabla.
  - Sin JavaScript. La política de seguridad del sitio bloquea scripts y
    solo permite imágenes por https.
  - Revisado en el navegador en escritorio y celular, modo claro y oscuro.
    Los colores del gráfico pasan el validador de daltonismo.
  - Pendiente por falta de datos: aún no hay bajas reales ni productos en
    más de una tienda. Lo de varias tiendas se probó con datos sintéticos.
- 2026-12-15: fase 5 cerrada. Hecho y probado:
  - 185 tests pasan (51 nuevos). Las reglas de aviso se escribieron
    primero como tests: baja de 5% exacta y justo bajo 5%, redondeo con
    enteros, referencia que se mueve al último aviso, cruce y rearme del
    objetivo, baja y objetivo en un solo aviso, nunca dos avisos seguidos
    por el mismo precio, y sin stock, error o precio 0 que no cuentan.
  - Un aviso se guarda antes de enviarse. Si Telegram falla, se reintenta
    en el ciclo siguiente (hasta 5 veces) sin decidirlo de nuevo.
  - Favoritos con precio objetivo opcional. Si el producto se reagrupa,
    el favorito pasa al producto nuevo.
  - Clave de administrador: cookie firmada con HMAC (sin dependencias
    nuevas), HttpOnly y SameSite=Strict, token en cada formulario, chequeo
    de origen y bloqueo tras 5 claves erradas. Sin `ADMIN_KEY`, la
    escritura queda desactivada.
  - Worker en Docker Compose. Calcula la próxima vuelta desde la última
    actualización guardada, así un reinicio no vuelve a consultar las
    tiendas antes de tiempo.
  - Encontrado por un test: httpx registraba la URL de Telegram, que
    contiene el token. Se silenció ese registro y hay un test que lo cuida.
  - Revisado en el navegador con una clave de prueba temporal: ingresar,
    marcar, objetivo, quitar y salir.
  - Envío real probado con `telegram-test`: Telegram aceptó el mensaje. El bot y
    sus datos están en `.env` (fuera de git).
- 2026-12-15: fase 6 cerrada. Hecho y probado:
  - 197 tests pasan (12 nuevos). La demo pasa por robots.txt,
    `products.json` y el conector Shopify; una tienda demo nunca usa el
    conector de red; los productos demo no se agrupan con los reales.
  - Test de punta a punta por la web: bajar 10% da exactamente un aviso;
    repetir el precio o bajar 2% más no avisa; sin stock no avisa;
    restablecer permite repetir la demo; cambiar precios exige la clave.
  - Prueba real en el navegador con Telegram: marcar el mouse demo,
    bajarlo de $24.990 a $22.490 → 1 aviso, enviado. Guardar el mismo
    precio otra vez → 0 avisos. En la base queda exactamente 1 aviso.
  - El mouse demo quedó como favorito y su aviso en el historial, como
    ejemplo para la fase 7.
- 2026-12-15: fase 7, código listo y probado (sin publicar todavía):
  - 211 tests pasan (14 nuevos).
  - Condiciones de Render verificadas en su documentación: el sitio se
    duerme tras 15 min sin visitas (cerca de 1 min en despertar), la base
    gratis vence a los 30 días y no hay worker gratis.
  - App lista para Render: usa el puerto que entrega Render, acepta su URL
    de base `postgres://`, confía en el https del proxy, y toma su dirección
    pública de `RENDER_EXTERNAL_URL`. Simulado en local con `PORT=10000`.
  - Actualización sin worker: `POST /tareas/actualizar` con la clave de
    administrador (una a la vez; se omite si la anterior fue hace menos de
    una hora), llamado por GitHub Actions cada 6 h. Botón "Actualizar
    precios ahora" en `/admin`.
  - `render.yaml`, workflow de GitHub, README con capturas, arquitectura y
    decisiones.
  - Historial de git revisado antes de publicar: sin `.env` ni tokens.
- 2026-12-15: publicado.
  - Repositorio público: https://github.com/BGomez-04/comparador-precios
  - Sitio: https://comparador-precios-k672.onrender.com
  - Error encontrado al publicar: una acción en `/demo` guardaba una
    actualización de la tienda demo y la actualización real se omitía como
    "reciente". Corregido con su test (solo cuentan las tiendas reales).
  - Primera actualización desde Render: Casa Royal 341 publicaciones
    disponibles, Audiomusica 86, Acer Store 12. Ninguna tienda bloqueó.
  - Actualización automática activa: secretos `SITE_URL` y `ADMIN_KEY` en
    GitHub; la ejecución manual de prueba respondió HTTP 200 "reciente".
