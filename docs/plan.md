# Plan: comparador y monitor de precios

Estado: **Fase 2 cerrada, esperando aprobación del commit.**
Última actualización: 2026-12-15.

Tiendas elegidas: Casa Royal, Dimarsa y Audiomusica (VTEX), y Acer Store
(Shopify).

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
| Dimarsa (dimarsa.cl) | VTEX | 78 | 14 | 51 | 0 | No bloquea `/api` | Sin cláusula sobre acceso automatizado (secciones 1 a 11 leídas). |
| Acer Store (acerstore.cl) | Shopify | 1 | 1 | 2 | 23 | No bloquea `/products.json` | Sin cláusula sobre acceso automatizado. Operada por Netnow. |
| Audiomusica (audiomusica.com) | VTEX | 281 | 205* | 0 | 131* | No bloquea `/api` | Sin cláusula sobre acceso automatizado. |

\* En Audiomusica, "teclado" son teclados musicales y "monitor" son monitores de
estudio. Sirve para audio y para probar las reglas de categorías, no para
teclados ni monitores de computador.

Marcas en común entre Casa Royal y Dimarsa: Logitech, JBL, Philips, Aiwa,
Genius y Sony. Ejemplo real: Logitech G305 Azul a $46.990 en Casa Royal y
a $69.990 en Dimarsa.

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
- **Hay duplicados dentro de una misma tienda.** Dimarsa tiene el mismo G305
  Azul dos veces con precios distintos. Cada publicación se guarda por separado.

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
Es un endpoint de la propia app con formato Shopify
(`/demo-store/products.json`). Así la demo pasa por el conector real. Se
muestra marcada como **DEMO**. Desde un formulario protegido se baja un
precio, se actualiza la demo y se ve el aviso.

## 4. Fases

| Fase | Contenido | Día |
|---|---|---|
| 1 | Investigación y plan | ✅ |
| 2 | Docker Compose, base de datos, migraciones, conector VTEX con Casa Royal de punta a punta y tests con respuestas guardadas | ✅ |
| 3 | Conector Shopify, resto de las tiendas, reglas de categorías, agrupación y tests | 2 |
| 4 | Interfaz: inicio, buscador, categorías, filtros, orden, ficha con historial | 3 |
| 5 | Favoritos, worker cada 6 h, Telegram, reglas de aviso y tests | 4 |
| 6 | Tienda demo y prueba de "exactamente un aviso" | 5 |
| 7 | Publicación, README con capturas, arquitectura y decisiones | 6-7 |

## 5. Pendiente de decidir

- **Dónde publicar (fase 7):** se decide al llegar.
- **Bot de Telegram (fase 5):** el usuario crea el bot con BotFather y lo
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
