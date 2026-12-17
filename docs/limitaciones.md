# Limitaciones conocidas de qml2lyr (F6)

> Qué **no** reproduce el motor QGIS → ArcMap y por qué. La regla de oro del
> proyecto es *avisar y saltar, nunca callar*: casi todo lo de aquí se emite en
> tiempo real como `aviso` en el JSON del emisor y el plugin lo muestra en la UI.
> Este documento consolida esos avisos.
>
> Última revisión: 2026-12-16 (v0.7.0) · Referencia técnica: `CLAUDE.md` del repo.

## 1. Fuera del alcance del MVP (no-gos, por diseño)

No se convierten y así se decidió en el kickoff / ADR-001:

- **Dirección inversa** ArcMap → QGIS (`.lyr` → `.qml`). La cubre SLYR Community gratis.
- **ArcGIS Pro `.lyrx`** (JSON/CIM). Fase 2 futura; no necesitaría ArcObjects.
- **Etiquetas**: desde 2026-09-25 **sí** se traduce el etiquetado **simple**:
  un campo o una concatenación de campos y literales (`concat`, `||`,
  `coalesce(campo, '')` → `[A] & " - " & [B]`), fuente, tamaño (pt o mm),
  color, negrita, cursiva, **halo** (buffer) y las escalas de las etiquetas. Se
  emite con el **motor estándar** de ArcMap, que se pinta igual en un mapa
  estándar y en uno **Maplex** (medido por render, texto y halo píxel a píxel);
  en un mapa Maplex la **colocación** la decide Maplex, y siempre se avisa. **No
  viajan**: la colocación de QGIS, el etiquetado **por reglas**, las
  expresiones con funciones (`upper()`...), las propiedades *data-defined*, las
  sombras y los fondos. En esos casos la capa sale igual, sin etiquetas o con
  el valor fijo, y se avisa (la sombra y el fondo, desde la v0.8.0). Las
  etiquetas en modo **Bloqueo**, que QGIS no pinta, tampoco salen en el `.lyr`;
  hasta la v0.7.0 ArcMap las pintaba.
- **Rule-based por expresión arbitraria**, geometry-generators, data-defined
  properties, expresiones. Solo se soporta el rule-based que se traduce a
  def-query simple (un `.lyr` por regla). Una propiedad **data-defined activa**
  se **avisa** (nombrando cuál): ArcMap emite el valor fijo del estilo.
- **Clasificación por expresión** (un `renderer-v2` cuyo `attr` no es un nombre
  de campo): se rechaza con mensaje explícito. Sí se aceptan nombres de campo
  con tilde o ñ (`"Año"`, `Señal_2`).
  **Excepción (2026-09-25): la concatenación de 2 o 3 campos** en un
  categorizado — `concat("A", ', ', "B")`, `"A" || ' - ' || "B"`, con o sin
  `coalesce(campo, '')` — se traduce a los **valores únicos de varios campos**
  de ArcMap, con el separador como `FieldDelimiter`. Un solo separador, el
  mismo entre todos los campos y no vacío; cualquier otra expresión se sigue
  rechazando.
  - **Nulos**: con `concat()` o `coalesce(campo, '')` QGIS convierte el nulo en
    cadena vacía (`1, `); ArcMap escribe `1, <Null>` en una geodatabase y `1,  `
    (un espacio) con el texto vacío de un shapefile. Esas variantes se agrupan
    bajo la misma clase (una entrada de leyenda) y se avisa. Medido en los dos
    programas, entidad a entidad.
  - **No resuelto**: un campo **numérico** nulo en un **shapefile** ArcMap lo lee
    como `0`, que no se puede distinguir de un 0 real: esas entidades caen en
    «todos los demás». Un campo **decimal** dentro del valor compuesto no está
    medido: ArcMap lo escribe con el separador decimal de la máquina y la clase
    puede no casar (se avisa).
- **Categorizado sobre un campo decimal** (Double o Float; desde la v0.6.0):
  ArcMap compone el valor de cada entidad en el idioma de la máquina que
  **dibuja** (en español, `1,5`), y QGIS guarda `1.5`. Cada clase lleva el
  valor con coma y con punto, así que el `.lyr` casa en un ArcMap en español
  o en inglés. Además se leen los valores del dato: en un shapefile QGIS
  redondea a los decimales que declara el `.dbf` y ArcMap no, y los dos
  números se agrupan en la misma clase. Hasta la v0.5.1 esas clases salían
  **invisibles** sin aviso. Medido entidad a entidad en GDB y shapefile.
- **Categoría desmarcada** (`render="false"`): QGIS no la dibuja. Si hay
  «todos los demás valores», se emite con **símbolo nulo** para que ArcMap no
  la meta en el símbolo por defecto (hasta la v0.5.1 la pintaba); si no lo
  hay, no se emite. Su símbolo no se lee, así que uno sin equivalente no tumba
  la capa.

## 2. Tipos de dato: qué se convierte y qué se rechaza

Vale lo mismo para el plugin (clic derecho en la capa) y para los modos
`--batch` y `--mxd`.

### Se rechazan (aviso, y la capa no sale)

El `.lyr` necesita un dato que arcpy pueda abrir por ruta:

- **Capas de memoria, PostGIS, WFS** y cualquier otra sin fichero, también una
  base de datos abierta por OGR (`PG:…`): no convertibles. El mensaje dice el
  proveedor y **no** el origen: hasta la v0.6.0, el error de una capa PostGIS en
  un `.qgz` copiaba la URI con la **contraseña** al JSON y al informe del plugin.
  Además, todo error o aviso pasa por un filtro de credenciales.
- **Otros contenedores multicapa** (`.kml|layername=…`, `.sqlite`…): se rechazan
  con mensaje claro; hay que exportar a shapefile.
- **Teselas XYZ**, salvo las que son un WMTS (ver abajo).

### Se convierten, con condiciones

- **WMS** (desde 2026-09-25): sale un `.lyr` de servicio
  (`WMSMapLayer`) con **encendidas solo las subcapas que QGIS pide en
  `layers=`** (o todo lo que cuelga de un grupo pedido); el resto, apagado. Se
  casa por el **nombre** WMS, no por el título que muestra ArcMap. Viajan la
  opacidad y las escalas. No viajan: el **orden** de `layers=` (ArcMap pinta en
  el orden del servicio), los **estilos** WMS (se avisa) ni las credenciales (se
  avisa). Convertir **necesita red**: la conexión lee el `GetCapabilities`.
  Los nombres con tilde (`Límites`) funcionan desde la v0.8.0: hasta la v0.7.0
  la subcapa no se encontraba y la capa fallaba.
  Una subcapa que el servicio ya no ofrece se avisa; si no queda ninguna, la
  capa falla.
- **WMTS** (desde 2026-09-25): sale un `.lyr` con un
  `WMTSLayer` con la capa, la **matriz de teselas**, el estilo y el formato que
  pide QGIS. Necesita red, como el WMS. Probado con el `mapa-raster` del IGN.
- **Teselas XYZ**: se rechazan diciendo qué son (ArcMap 10.5 no tiene ese tipo
  de capa). **Excepción (2026-10-10)**: un XYZ cuya URL es un `GetTile` de
  **WMTS en forma KVP** (`…?SERVICE=WMTS&REQUEST=GetTile&LAYER=…&TILEMATRIXSET=…`,
  como se suele cargar el PNOA del IGN) se emite como **capa WMTS** contra la
  URL base, con la capa, la matriz, el estilo y el formato de la URL, y se avisa.
  **El PNOA (`pnoa-ma`) del IGN conecta en ArcMap 10.5 pero NO se dibuja**
  (medido el 2026-11-27 en un ArcMap abierto, con un proxy entre ArcMap y el
  IGN: pide y recibe las teselas correctas y la vista sale en blanco). No es la
  conversión: con el mismo código, `mapa-raster` e `ign-base` del IGN y el
  World Imagery de Esri sí se dibujan. Desde la v0.5.1 se avisa y se propone la
  alternativa, el **WMS** del PNOA (`https://www.ign.es/wms-inspire/pnoa-ma`);
  desde la v0.7.0 el aviso salta también con la URL que guarda una conexión de
  QGIS (`…/pnoa-ma?request=GetCapabilities&service=WMTS`) y con `http`.
  Para comprobar un WMTS no vale un export de arcpy, que no dibuja ninguno: hay
  que mirarlo en un ArcMap abierto. La forma **REST**
  (`…/wmts/1.0.0/capa/estilo/matriz/{z}/{y}/{x}.jpg`) no dice dónde está el
  `GetCapabilities`: se rechaza con la pista de cargarla en QGIS como WMTS.
  Caso que lo motivó y que **no** se arregla así: las dos capas de Sentinel-2
  cloudless de **EOX**. La KVP (`s2maps-tiles.eu`) solo responde con una
  cabecera `Referer`; sin ella da 403, también a ArcMap, que no puede conectar
  (medido el 2026-10-10). La REST (`tiles.maps.eox.at`) no responde.
- **GeoPackage**: **sí se convierte** desde 2026-09-20. arcpy 10.5 abre la capa
  como `ruta.gpkg\main.<layername>` (verificado con `MakeFeatureLayer` y con una
  emisión completa a `.lyr`). Requisito: que el origen de la capa en QGIS diga
  qué capa del contenedor usa (`…gpkg|layername=…`). Si no lo dice, se avisa
  con instrucciones (volver a añadirla desde el selector de capas del GPKG) —
  antes esto acababa en un error críptico de arcpy.
  **Con un PUNTO en el nombre de la tabla no funciona** (`|layername=t12_2_…_12.1`):
  arcpy 10.5 interpreta el punto como separador de esquema, `Exists()` da
  `False` y `MakeFeatureLayer` casca con `ERROR 000732` **culpando al
  dataset**, que manda a buscar el fallo donde no está. Medido el 2026-09-21
  (el mismo GPKG con el punto cambiado por `_` abre sin problema); desde esa
  fecha se detecta antes y se avisa diciendo que hay que renombrar la tabla.
- **Definition query**: **ya no se pierde**. Viaja por `subsetString()` de la
  capa viva (plugin) o por el `|subset=` del datasource (batch), y se combina
  con la de cada regla cuando el renderer es rule-based. Desde el 2026-09-21
  soporta un `|` **dentro** del SQL (un literal `'x|y'`, el concatenador `||`):
  antes se partía por todos los `|` y la def-query se **truncaba en silencio**.

## 2 bis. Modo `--mxd` (proyecto entero)

- Lo que no convierte se **omite** del `.mxd` y se lista en `omitidas` con su
  motivo (p. ej. un generador de geometría); un grupo cuyas capas se omiten
  todas, también. No se mete con una simbología por defecto que aparente
  estar convertida.
- **Excepción**: un ráster **RGB** (`multibandcolor`) cuyo estilo no se pudo
  traducir (p. ej. realces distintos por banda) entra con el render RGB por
  defecto de ArcMap, avisando. El RGB normal se convierte como cualquier capa.
- No viajan: el **título** del proyecto (arcpy no lo guarda), el **orden de
  dibujado propio** (se dibuja en el orden del árbol, y se avisa), los temas de
  mapa, los marcadores ni las composiciones.
- Si la plantilla ya trae capas, se conservan **debajo** de las del proyecto (y
  se avisa; hasta la v0.7.0 quedaban arriba, y con un WMS o un segundo marco en
  la plantilla la comprobación fallaba sin motivo). Una fuente rota que ya traía
  la plantilla se avisa y no hace fallar la conversión. Una
  plantilla que no existe o que ArcGIS no abre se rechaza **antes** de convertir
  nada (`PlantillaNoValida`).
- **Agrupar las capas WMS del mismo servicio** (opción `--agrupar-wms`, desde
  el 2026-10-10; por defecto no se agrupa). Un `WMSMapLayer` de ArcMap arrastra
  el **catálogo entero** del servicio y al abrir el `.mxd` cada capa WMS pide su
  `GetCapabilities`. Con la opción, las capas que piden la misma `url=` con la
  misma opacidad y las mismas escalas van en **una** capa de ArcMap, con
  encendidas las subcapas de las que eran visibles (si no lo era ninguna, se
  encienden las de todas y la capa queda apagada). Dos alcances, a elegir:
  - `grupo`: solo hermanas de un mismo grupo de QGIS. El árbol no cambia; la
    capa agrupada ocupa el sitio de la primera.
  - `proyecto`: todas, en el sitio de la **primera que se ve** (la capa y sus
    grupos encendidos; si no se ve ninguna, la primera del árbol). Las demás
    salen de sus grupos, y un grupo que se queda vacío por eso se lista con ese
    motivo. Hasta la v0.5.0 la ponía siempre la primera del árbol, y si estaba
    en un grupo **apagado** la capa agrupada no se veía en ArcMap.

  Dos grupos hermanos con el **mismo nombre** son dos grupos (hasta la v0.5.0,
  en `grupo`, se juntaban sus WMS como si fueran uno).

  Lo que se pierde, y se avisa: el **nombre** de QGIS de cada capa (la subcapa
  lleva el del servicio; la capa agrupada se llama como la primera, «(+N del
  mismo WMS)») y, con varias encendidas, el **orden** (el servicio dibuja sus
  subcapas en su orden). Las de opacidad o escalas distintas no se juntan. Los
  WMTS no se agrupan: un `WMTSLayer` es una capa, no un catálogo.
- **Un `.lyr` por nodo de primer nivel** (desde la v0.5.0): además del `.mxd`,
  en `<mxd>_lyr/` sale `NN_<nombre>.lyr` por cada grupo o capa suelta de primer
  nivel, en el orden del árbol (clave `lyr_primer_nivel` del JSON). Es el camino
  para llevar el proyecto a un **ArcMap ya abierto**: añadir el `.lyr` de un
  grupo mete el grupo entero, con su árbol, simbología y visibilidades. Si no se
  pueden escribir, el `.mxd` sale igual y se avisa.

- Un `.mxd` que se guarda pero **no pasa la comprobación** al reabrirlo se queda
  en disco y el informe lo dice (hasta la v0.7.0 decía «No se pudo crear»). Si se
  vuelve a exportar con el mismo nombre y nadie lo ha modificado, se sustituye;
  cualquier otro `.mxd` existente no se sobrescribe nunca.

## 3. Degradaciones que ArcMap 10.5 no puede representar (se avisan)

ArcMap tiene menos expresividad que QGIS en varios puntos. El motor emite el
símbolo más fiel posible y **avisa** de la pérdida:

- **Transparencia alfa por color** (relleno, contorno, marcador, parada de rampa
  con alpha < 255): *"el SÍMBOLO se emite opaco, ArcMap no tiene alfa por
  símbolo"*. ArcMap solo tiene transparencia **de capa entera**, y esa sí viaja
  (`layerOpacity` → `transparencia_pct`).
  **Ojo al leer el aviso** (redactado de nuevo el 2026-09-21, porque el texto
  anterior — *"ArcMap lo pinta opaco"* — se leía como una contradicción en una
  capa que en ArcMap se veía translúcida): son **dos transparencias
  distintas**. Lo que se pierde no es "algo de transparencia", es la
  **diferencia entre clases**: dos clases con alfa 90/255 y 50/255 acaban
  igual de opacas bajo la misma transparencia de capa.
  **Alfa 0** (color invisible en QGIS) no es una transparencia parcial: desde la
  v0.5.0 se reproduce. Contorno o línea → sin trazo; trama Qt → relleno hueco;
  relleno de un marcador → color nulo (solo se ve el borde, y si el borde
  también es invisible, nada); raya de un tramado → relleno hueco, avisando.
  Hasta la v0.5.0 todos esos salían **opacos y sin aviso**.
- **Opacidad de SÍMBOLO** (el control de opacidad del símbolo en QGIS, `alpha`
  del `<symbol>`): desde el 2026-10-10, si **todos** los símbolos que se dibujan
  tienen la misma (siempre en símbolo único y en cada `.lyr` de regla; en
  categorizado y graduado si coinciden), **se emite como transparencia de
  capa**, multiplicada por la de capa que ya hubiera: transparencia =
  1 − opacidad_capa × opacidad_símbolo. Medido por render: un relleno al 50 %
  sale del mismo color en los dos programas (±1 nivel). La única diferencia,
  que se avisa, es donde se **solapan entidades** de la capa: QGIS acumula el
  color y ArcMap no. Si la opacidad **difiere entre clases**, no hay
  transparencia de capa que lo reproduzca: las clases salen opacas y se avisa
  nombrando la de cada una. La opacidad de un **sub-símbolo** (la raya de un
  tramado, el marcador de un relleno de puntos) tampoco viaja y se avisa.
- **Relleno de puntos** (`PointPatternFill`, desde el 2026-10-10) → rejilla de
  `MarkerFillSymbol`. Viajan el marcador, la separación y el desplazamiento de
  filas y columnas alternas (`displacement_x/y`). Como una rejilla de ArcMap
  solo es una red rectangular, con desplazamiento se emiten **2 rejillas**
  superpuestas (filas o columnas) o **4** (las dos), y se avisa. La red de
  puntos se midió por render contra QGIS 3.44 en cinco configuraciones (centros
  de cada marcador, vectores a los vecinos): **idéntica** en separación,
  escalonado y tamaño de marcador. Lo que **no** viaja: el **origen** del
  patrón (QGIS lo ancla a cada entidad y ArcMap al mapa, así que los puntos
  pueden salir corridos; el dibujo es el mismo) y por tanto tampoco el
  `offset`; la **desviación aleatoria**, el **giro** del patrón y los modos de
  **recorte** distintos del de por defecto. Todos se avisan.
  **Marcador desplazado dentro del relleno** (`offset` del sub-símbolo): QGIS
  dibuja el patrón como un mosaico y **recorta** en su borde el marcador
  desplazado, así que salen trozos («rayitas») en vez de puntos. ArcMap dibuja
  los puntos enteros y el dibujo **no se parece**: aviso específico desde la
  v0.5.0 (medido por render en una capa real con el marcador a 7 mm). Un
  desplazamiento de filas o columnas **mayor que la distancia** no es problema:
  casa con ArcMap.
- **Tramas `dense1`–`dense7`** (desde el 2026-10-10): son pinceles de Qt, un
  mapa de bits de 8×8 en **píxeles de dispositivo**. Se emiten como relleno de
  imagen con **el mismo mapa de bits**, pintado del color del relleno y con el
  **fondo transparente** (deja ver lo de debajo). Medido por render contra QGIS
  3.44: la cobertura coincide a 96 y a 300 dpi (`dense5`: 37,5 % en los dos) y a
  96 dpi el dibujo es el mismo píxel a píxel. La diferencia, que se avisa: al
  exportar a más resolución QGIS **afina** la trama (sigue siendo de 1 píxel de
  dispositivo) y ArcMap conserva el **grano de pantalla**; la cobertura es la
  misma. (La rejilla de puntos que se probó antes da en pantalla saltos de
  14 / 39 / 76 / 100 % de cobertura y se descartó.)
- **Offset del tramado** (`LinePatternFill` con `offset` ≠ 0): `ILineFillSymbol`
  no desplaza el patrón; se dibuja sin ese desplazamiento. Se avisa desde el
  2026-09-21 (antes se perdía mudo; hay casos reales con `offset=1.5`).
- **RasterFill (relleno con imagen)**: se emite como `PictureFillSymbol`, pero el
  **tamaño exacto del mosaico** (no se fija XScale/YScale) y la **transparencia
  alfa** (ArcMap usa color-clave, no alfa) quedan para **QA visual**.
- **Símbolos multicapa de relleno** (relleno hueco + trama = Red Natura / ENP):
  orden y dibujado comprobados por render en capas reales (2026-11-27).
- **Líneas y marcadores multicapa** (desde la v0.5.0): varias `SimpleLine`
  superpuestas (el *casing* de carreteras y ríos) → `MultiLayerLineSymbol`;
  varios `SimpleMarker` → `MultiLayerMarkerSymbol`, con la última capa de QGIS
  encima (comprobado por render). Dentro de un marcador multicapa, el borde de
  una forma dibujada por **glifo** (que en ArcMap es un halo) no se emite y se
  avisa. **Siguen rechazadas**, con mensaje: `MarkerLine`, `HashLine`,
  `ArrowLine` y cualquier otra symbol-layer de línea o marcador que no sea la
  simple.
- **symbol-layers desactivados** en QGIS: no se emiten (se avisa cuántos).
- **Categorías / intervalos ocultos** en QGIS: no se emiten (se avisa por cada uno).
- **Trazo discontinuo con ancho ≥ 2 pt**: ArcMap lo dibuja **continuo**. Medido
  por render el 2026-09-20 (`dash`, `dot`, `dash dot` a 0,5 / 1 / 2 / 3 / 6 pt:
  a partir de 2 pt sale una sola línea). El patrón de `esriSimpleLineStyle` está
  en unidades de dispositivo y lo tapa el grosor de la pluma. Se emite el estilo
  pedido y **se avisa**.
- **Guion personalizado** (`use_custom_dash="1"`): QGIS **ignora** `line_style` y
  dibuja el patrón de `customdash`. ArcMap no lo reproduce y la línea sale con
  el `line_style` (normalmente `solid`) → **aviso fuerte**, con el patrón que se
  pierde.
- **`offset` de línea, de marcador o de relleno**: ArcMap dibuja sobre el eje,
  centrado en el punto o sin desplazar el polígono (se avisa con el
  desplazamiento y su unidad; el del relleno, desde la v0.5.0).
- **Unidades**: milímetros y puntos viajan tal cual. **Píxeles** (estilos
  pensados para pantalla), desde la v0.5.0, a 96 dpi (1 px = 0,75 pt) y con
  aviso: en QGIS ese tamaño depende del dispositivo (en papel a 300 dpi sale
  menor) y en ArcMap es fijo. **Unidades de mapa** (`MapUnit`,
  `RenderMetersInMapUnits`) y **pulgadas** se rechazan: un tamaño en unidades
  de mapa no tiene equivalente en un símbolo de `.lyr`.
- **Línea o contorno de ancho 0**: QGIS los dibuja de 1 px. ArcMap no pinta un
  ancho 0, así que desde la v0.7.0 se emiten con 0,01 pt, que ArcMap dibuja
  también de 1 px (medido a 96 y a 300 dpi). Hasta la v0.6.0 no se veían, y sin
  aviso.
- **`cross` y `cross2`**: QGIS los dibuja **solo con el trazo**, y desde la
  v0.7.0 el `.lyr` también: del color del trazo y con su grosor (medido a 300
  dpi, ±1 px). Hasta la v0.6.0 salían del color del relleno con halo del trazo.
- **Borde de marcador con ancho 0** (las demás formas): en QGIS es un *hairline* (1 px) y sí se ve.
  ArcMap no tiene hairline y un ancho mínimo inventado engordaría el símbolo a
  cualquier escala de impresión → el `.lyr` sale **sin borde** y se avisa
  (decisión 2026-09-20; la solución es poner un ancho explícito en QGIS).
- **Formas de marcador**: ArcMap solo tiene `circle`, `square`, `cross`,
  `cross2` y `diamond` en `SimpleMarkerSymbol`. `triangle`,
  `equilateral_triangle`, `pentagon`, `hexagon`, `octagon` y `star` se dibujan
  con un **glifo de la fuente *ESRI Default Marker*** (verificado por render el
  2026-09-24): el tamaño es **aproximado** (90-105 % del de QGIS) y el borde sale
  como **halo** por fuera de la forma. Se avisa. El resto (`arrow`,
  `half_square`, `heart`…) se **rechaza** con mensaje explícito: no hay glifo
  verificado y no se inventa. **Sí** viaja la rotación (`angle`), con el
  sentido invertido (QGIS gira en horario y ArcMap en antihorario).
- **Regla ELSE** de un rule-based: su def-query es «ningún otro filtro es
  cierto», con los nulos como en QGIS (un filtro que no se puede evaluar por
  un nulo cuenta como no cierto). Desde la v0.6.0 se calcula sobre la
  estructura del filtro, así que también acierta con reglas que ya casan con
  el nulo (`"G" IS NULL OR …`), con un `OR` entre campos y con campos sin
  comillas (`G = '1'`). Medido entidad a entidad contra QGIS sobre una
  geodatabase con nulos. Un filtro con `coalesce`, `CASE` o paréntesis de
  cálculo se resuelve como en la v0.5 y se **avisa**: con nulos, una entidad
  puede salir en dos `.lyr` o en ninguno. Hasta la v0.5.0, con reglas sobre
  campos distintos, una entidad con un campo nulo podía caer en su regla
  **y** en el ELSE, y ArcMap la dibujaba dos veces.
- **Reglas con funciones u operadores de QGIS** (desde la v0.8.0): `$area`,
  `regexp_match()`, `ILIKE`, `^`, `@variable`… ArcMap no los evalúa en ningún
  formato. Esa regla no se emite y el error dice qué es lo que no se puede
  evaluar; el **ELSE**, que niega a las demás, tampoco. Las otras reglas salen
  igual. Hasta la v0.7.0 daban el `ERROR 000358` de arcpy, o algo peor: en un
  **GeoPackage**, `$area` y `@variable` daban una capa **vacía** sin aviso. La
  solución es calcular el resultado en un campo y filtrar por él. Medido con las
  379 funciones de QGIS 3.44.15: valen en los tres formatos `lower`, `upper`,
  `round`, `floor`, `abs`, `log`, `log10` y las trigonométricas básicas; en
  alguno, `coalesce`, `concat`, `length`, `trim`, `substr`, `replace`… El
  operador `!=` solo lo admite el GeoPackage: en los demás hay que escribir `<>`.
- **Visibilidad por escala de una REGLA** (`scalemindenom`/`scalemaxdenom` en un
  rule-based): se ignora y se avisa. ArcMap solo tiene escalas por capa, y la
  capa ya lleva las suyas (esas **sí** se trasladan).
- **Categoría «Todos los demás valores»** (la categoría NULL de QGIS): pasa al
  **símbolo por defecto** de ArcMap. En QGIS esa categoría recoge los nulos y
  todo valor sin categoría propia, igual que el símbolo por defecto de ArcMap
  (medido en los dos programas el 2026-09-25). Hasta esa fecha se emitía como
  una clase `<Null>` y en ArcMap **no se dibujaban** los valores sin categoría.

- **Niveles de símbolo** (desde la v0.8.0): **se reproducen** con los niveles de
  símbolo de ArcMap, en el orden de QGIS (pasada, clase de la leyenda,
  symbol-layer). Medido por render: en el cruce de dos carreteras con *casing*
  no se ve el borde. En un estilo **por reglas** cada regla es una capa de
  ArcMap: los niveles valen dentro de ella y no entre reglas (se avisa).
- **Extremos y uniones de línea** (desde la v0.8.0): la línea simple de ArcMap es
  siempre **redonda**. Si en QGIS son otros que los de por defecto (`flat`,
  `miter`…), la línea es continua y mide 2 pt o más, se emite como línea
  cartográfica, que los reproduce (medido por render). Por debajo de 2 pt no se
  nota y sale la simple, y lo mismo con los de por defecto de QGIS (cuadrado y
  bisel): en una línea muy gruesa la esquina de ArcMap es algo más redonda.
- **Sin equivalente en ArcMap 10.5**, y se avisa desde la v0.8.0 si el estilo lo
  usa: **modo de fusión** de la capa o de las entidades, **efectos** (sombras,
  resplandores…), **diagramas**, **orden de dibujado por campo**, **escala de
  referencia** de los símbolos (en ArcMap es del marco de datos) y el borde
  **discontinuo de un marcador** (sale continuo).
- **Etiquetas que ArcObjects no acepta**: desde la v0.5.0 la capa sale **sin
  etiquetas** y con aviso, en vez de fallar entera.

### Ráster, específico

- **Gris de banda única** (`singlebandgray`, el render por defecto de un MDT o
  de una pendiente; desde la v0.5.0): estirado de negro a blanco (o de blanco a
  negro) con el mínimo y el máximo del realce de QGIS; sin realce, 0-255. Como
  todo estirado, la rampa se construye sobre el mínimo y el máximo del
  **dataset**, con el negro y el blanco planos por fuera del realce, como los
  pinta QGIS (desde la v0.6.0; medido en el pseudocolor, ver «Estirado»).
  Con los realces que recortan, QGIS deja transparente lo
  que cae fuera del rango y ArcMap lo pinta en negro o blanco: se avisa. Medido
  por render, celda a celda contra QGIS: ±4 niveles.
- **Sombreado** (`hillshade`): se rechaza. ArcMap 10.5 no tiene un render de
  sombreado al vuelo; hay que generar el sombreado como ráster.

- **RGB** (`multibandcolor`): viajan las bandas (también cambiadas, p. ej.
  falso color 4-3-2), la banda alfa, «sin realce» y el estirado entre mínimo y
  máximo por banda (también con recorte, avisando: QGIS no pinta lo que queda
  fuera y ArcMap lo pinta con el color del extremo). Medido por render, celda a
  celda contra QGIS (±3 niveles). **No** viajan otros realces
  (`UserDefinedEnhancement`) ni **realces distintos por banda**: se rechaza con
  mensaje. En datos de **16 bits** sin realce, ArcMap no puede empezar el
  estirado en 0 y los tonos más bajos (hasta ~14 niveles) salen algo más
  oscuros: se avisa.

- **Ajustes de imagen** (desde la v0.8.0): en un ráster de **una banda**, el
  brillo, el contraste, la gamma y «invertir colores» se **reproducen**
  cambiando los colores de las clases o de la rampa (medido celda a celda contra
  QGIS, ±6 niveles); la leyenda de ArcMap enseña, por tanto, los colores ya
  ajustados. La **saturación**, la escala de grises y el coloreado no, y en un
  **RGB** o un WMS no viaja ninguno: se avisa.
- **Color de NoData** (desde la v0.8.0): se reproduce.
- **Valores ocultos por transparencia** (`rasterTransparency`): ArcMap no tiene
  transparencia por clase. El 100% oculto se reproduce con símbolo nulo
  (p.ej. el 0 "No combustible" de un ráster de modelos de combustible); transparencias
  parciales solo se avisan.
- **Clase con alfa 0** (invisible en QGIS):
  - *paletted*: **se reproduce** con símbolo nulo, igual que las ocultas por
    `<rasterTransparency>`. Antes salía opaca y sin aviso.
  - *pseudocolor DISCRETE / INTERPOLATED*: ArcMap no puede ocultar una clase ni
    una parada de estos renderers → sale **opaca** y se **avisa**.
- **Valor de celda fuera de la paleta**: ArcMap lo deja **transparente**
  (verificado por render el 2026-09-20). No hay nada que emitir; se documenta
  para que no se confunda con un fallo de conversión.
- **Banda alfa** del ráster: ArcMap no la aplica (se avisa).
- **Banda** de un paletado, pseudocolor o gris (desde la v0.6.0): la capa de
  ArcMap apunta a esa banda del ráster (`ráster.tif\Band_2`), como cuando se
  añade una banda desde el catálogo de ArcMap. Hasta la v0.5.1 se pintaba la
  banda 1 sin aviso. Medido por render en los cuatro, celda a celda.
- **Shader con `clip` activo**: ArcMap no recorta igual (se avisa).
- **Estirado (INTERPOLATED)**: ArcMap estira la rampa sobre el mínimo y el
  máximo del **dataset** en 256 niveles. Desde la v0.6.0 la rampa se construye
  sobre ese rango con el color que QGIS da a cada valor, incluido el color
  del extremo por fuera de las paradas, así que coincide aunque la
  clasificación de QGIS no coincida con el ráster. Medido por render, celda a
  celda (±4 niveles). Hasta la v0.5.1 los colores salían corridos (solo se
  avisaba), y los tramos de la rampa ocupaban todos lo mismo fuera cual fuera
  su ancho. **No se reproduce** un degradado que ocupe menos de 3 de los 256
  niveles (p. ej. paradas en 0, 10 y 1000): sale escalonado y se **avisa**.
  **Color entre paradas**: QGIS interpola en RGB y ArcObjects no tiene ese
  algoritmo; la rampa son 256 tramos cortos con los extremos calculados en RGB.
  Hasta la v0.5.0 se usaba en silencio el algoritmo LabLCh, y un gris medio de
  QGIS (128) salía 99 en ArcMap.
- **Color RGB transparente** (p. ej. el negro del marco de una ortofoto): el
  `.lyr` no lo reproduce, sale opaco y se avisa diciendo qué color es. Hasta la
  v0.6.0 la capa no se convertía (`TypeError`).

## 4. Datos malformados (se saltan, no se inventan)

- **`outline_color=""`** (estilos migrados de QGIS 2.x donde la clave era
  `border_color`): QGIS lo decodifica a un QColor inválido cuyo render no se
  deduce del XML → la capa se **avisa y se salta**, no se inventa un negro.
  **Solución**: fijar el color del borde en QGIS y reexportar.

## 5. Limitaciones de entorno (no del motor)

- **Doble dependencia dura**: la máquina necesita **QGIS y ArcGIS Desktop 10.5**.
  El plugin no funciona en equipos sin ArcGIS 10.5 (el emisor es ArcObjects/py2.7).
  **Solo la 10.5**: con otra versión (10.6-10.8) o con su Python, el error lo
  dice y nombra la versión encontrada.
- **Rutas absolutas**: el emisor abre el dato por su ruta. Si el shapefile/GeoTIFF
  se mueve, el `.lyr` apunta a la ruta ABSOLUTA con la que se generó (comportamiento
  de ArcMap, no del motor).
- Los **tests** (`run_regresion_qml.py`) necesitan ArcGIS 10.5 para emitir y
  volcar los `.lyr`; se fabrican sus propios datos sintéticos con arcpy.

## 6. Qué SÍ se reproduce (contexto)

Para no leer esta lista como "no hace casi nada": el motor cubre el 80% real de
los mapas temáticos forestales — fill sólido/hueco/tramado (6 patrones Qt) /
tramas `dense1-7` / relleno de puntos / multicapa / línea (`solid`, `dash`, `dot`, `dash dot`, `dash dot dot`,
también multicapa) / marcador (5 formas + 6 por glifo + rotación, también multicapa) / def-query /
opacidad de capa / visibilidad por escala; ráster paletted, pseudocolor DISCRETE e INTERPOLATED, gris
de banda única, RGB y RasterFill; los
4 renderers vectoriales (single, categorized, graduated, rule-based); shapefile,
ráster de fichero y GeoPackage. Validado contra `.lyr` entregados en proyectos
reales, contra decenas de capas de proyectos QGIS de terceros y, en este repo,
contra los casos sintéticos de `run_regresion_qml.py`.
