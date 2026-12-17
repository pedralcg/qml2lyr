# CLAUDE.md — qml2lyr

Convierte simbología QGIS a archivos `.lyr` de ArcMap 10.5, vectorial y ráster.
**Forma del producto: plugin QGIS** ("Guardar estilo como .lyr" sobre la capa
activa). Cubre la dirección que SLYR no ofrece gratis (QGIS→ArcMap).

**Restricción de arquitectura que lo condiciona todo:** el plugin corre en el
Python 3 de QGIS; el `.lyr` exige ArcObjects en el Python 2.7 de ArcGIS 10.5.
El plugin SIEMPRE delega en el emisor como subproceso (ADR-001, abajo).

No-gos: dirección inversa ArcMap→QGIS (la hace SLYR community gratis),
rule-based por expresión arbitraria, ArcGIS Pro `.lyrx` (fase futura),
expresiones / geometry-generators / data-defined, etiquetado por reglas.

## Flujo de ramas (GitHub Flow)

`main` es lo publicado y **solo cambia por pull request con el CI en verde**. La
regla la impone GitHub (ruleset sobre `main`): PR obligatorio, checks
`parser (py2.7)` y `plugin (py3)` obligatorios, sin force-push. Sin revisores
obligatorios: con un solo mantenedor nadie podría aprobar sus propios PR.

1. `git switch -c <tipo>/<tema>` desde `main` actualizado (`feat/…`, `fix/…`, `docs/…`).
2. Commits en Conventional Commits, en español.
3. **Antes de abrir el PR, en local y con ArcGIS 10.5**:
   `C:\Python27\ArcGIS10.5\python.exe run_regresion_qml.py` — el CI **no** puede
   correr esta suite (no hay ArcGIS en un runner de GitHub), solo `tests/test_parser.py`.
   Pegar el `TOTAL` en la descripción del PR.
4. `git push -u origin <rama>` y `gh pr create`. Merge desde GitHub cuando el CI
   esté en verde (squash), y borrar la rama.
5. **Versiones**: la etiqueta (`vX.Y.Z`) se crea sobre `main` **después** del
   merge, nunca en una rama. Subir antes `version=` en `plugin/qml2lyr/metadata.txt`
   (por PR), con su entrada en `CHANGELOG.md` (completa) y en `changelog=` del
   `metadata.txt` (solo la última); `tests/test_empaquetar.py` lo comprueba. Al empujar el tag, `release.yml` empaqueta con `plugin/empaquetar.py`
   y adjunta `qml2lyr-qgis-plugin-X.Y.Z.zip` al release (nunca `qml2lyr-X.Y.Z.zip`:
   se llama igual que el «Source code» de GitHub y el usuario baja el que no es); **aborta si el tag no casa con
   `version=`**.

## Empaquetado: el motor va dentro del plugin

El zip (y `deploy.ps1`) copian **todos los `src/*.py`** a `qml2lyr/motor/`: el
usuario instala el zip y no configura nada. `plugin/qml2lyr/motor/` **no se
versiona** (`.gitignore`): el código del motor vive solo en `src/`.

`rutas.resolver()` decide qué ejecutar:
- Python 2.7: ajuste `qml2lyr/python27` si está relleno; si no, el registro
  `HKLM\SOFTWARE\WOW6432Node\ESRI\Python10.5\PythonDir` + `ArcGIS10.5\python.exe`,
  y en último caso `C:\Python27\ArcGIS10.5\python.exe`.
- Motor: ajuste `qml2lyr/emisor` si está relleno; si no, `motor/emisor.py`.
- **Un ajuste relleno que no existe es un error**, no un permiso para caer a la
  ruta automática. Vacío = automático.

El CI empaqueta en cada PR y comprueba que el zip lleva `motor/emisor.py`.

## Entorno de ejecución

- **Python 2.7 de ArcGIS 10.5**: `C:\Python27\ArcGIS10.5\python.exe` En Torre tiene
  comtypes 1.1.7, **pero se instaló a mano: ArcGIS 10.5 no lo trae.** Por eso el zip
  lleva `vendor/comtypes/` en `motor/comtypes/` (ver `vendor/README.md`); no
  quitarlo creyendo que sobra porque en Torre funcione sin él.
- ArcObjects vía comtypes para emitir; `xml.etree` para parsear; `argparse` para el CLI.
- Sin BD, sin auth, sin red, sin `.env` (no hay secretos).
- Dependencia dura: ArcGIS 10.5 instalado (registro `SOFTWARE\Wow6432Node\ESRI\Desktop10.5`).
- PyQGIS (QGIS 3.44) solo para generar fixtures: `python-qgis-ltr.bat <fichero.py>`
  (el `.bat` **ignora `-c`**: hay que pasarle un fichero).

## Arquitectura

```
src/parser_qgis.py  →  lee .qml/.qgz (XML) → construye el modelo
src/modelo.py       →  estructura intermedia (renderers + símbolos), agnóstica de origen y destino
src/emisor.py       →  modelo → .lyr vía híbrido arcpy + ArcObjects; CLI del subproceso
src/lyr_dump.py     →  lector ArcObjects: vuelca el renderer de un .lyr a JSON (base de los tests)
plugin/qml2lyr/     →  el plugin de QGIS (py3)
run_regresion_qml.py        → cadena completa .qml/.qgz → .lyr → volcado (necesita ArcGIS)
tests/test_parser.py        → solo el parser, Python puro (lo corre el CI)
tests/generar_fixtures_qgis.py → fixtures escritos por PyQGIS
```

`parser_qgis.py` NO puede llamarse `parser.py`: colisiona con el módulo stdlib
`parser` de Python 2.7.

La estructura intermedia es la clave: desacopla parser de emisor para poder añadir
un emisor `.lyrx` (ArcGIS Pro) en el futuro sin tocar el parser.

## Interfaz de subproceso (contrato con el plugin — ADR-001)

`emisor.py` tiene `__main__`. El plugin QGIS (py3) lo invoca con el py2.7
de ArcGIS y lee **JSON por stdout** (los errores de arcpy van a stderr, no lo
contaminan). Responde **siempre** con JSON, también ante una excepción
inesperada (`_responder`; el traceback va a stderr), y quita contraseñas de
errores y avisos (`_sin_credenciales`). Cuatro formas de llamarlo:
- **Recomendado, y el que usa siempre el plugin**: `emisor.py --args-json
  <args.json>` — fichero **UTF-8**. Clave `modo`: `"qml"` (por defecto: `qml`,
  `salida` y `dato` **o** `servicio` —el `source()` de una capa WMS/WMTS viva—,
  más `nombre`, `defquery`, `dir_tmp` y `sobrescribir`) o `"mxd"` (`qgz`, `salida`, más
  `plantilla`, `remap` como lista de `"ORIGEN=DESTINO"`, `dir_tmp`, `agrupar_wms`
  `"grupo"`/`"proyecto"`). Las claves se
  validan por modo: una desconocida o de otro modo se **rechaza** (una errata
  tipo `def_query` perdería la def-query en silencio), y `dato` + `servicio` a la
  vez también. Existe por el gotcha de `sys.argv` en cp1252 (ver abajo), y de
  paso saca la def-query —llena de comillas— de la línea de comandos.
- Posicional (clásico, retrocompatible): `emisor.py <estilo.qml> <ruta_dato>
  <salida.lyr> [--nombre N] [--defquery Q]` — el plugin genera el `.qml` de la
  capa viva con `saveNamedStyle`. `parse_qml` soporta vectorial y ráster. Un
  `.qml` rule-based da N `.lyr` (sufijo `_<etiqueta>`). Con `sobrescribir:
  false` (lo que manda el plugin) y alguno ya en disco, no convierte:
  `SalidaExiste` y la lista en `existentes`; el plugin pregunta y relanza.
- Batch: `emisor.py --batch <proyecto.qgz> <dir_salida> [--remap ORIGEN=DESTINO]...`
  — resuelve el datasource de cada capa (relativo al `.qgz` o absoluto/red) y
  emite un `.lyr` por capa. `--remap` (solo batch, repetible, primera regla que
  casa, prefijo con frontera de separador) **lee** el dato en DESTINO y el `.lyr`
  se reapunta a ORIGEN sin validar (`findAndReplaceWorkspacePath(..., False)`),
  releyendo después el `dataSource`. Si el reapuntado falla, la capa sale
  `ok=False`, `tipo_error: ReapunteFallido`. La clave `dato` del JSON es la ruta
  final del `.lyr`; si su unidad no existe en la máquina, va un aviso.
- **MXD**: `emisor.py --mxd <proyecto.qgz> <salida.mxd> [--plantilla X.mxd]
  [--remap ...]` → `emitir_mxd`. Corre el batch a `<salida>_lyr/` (cada
  resultado lleva `id`, el id de la capa en QGIS, que lo casa con el árbol
  `layer-tree-group`) y monta el árbol con arcpy: grupos desde un `.lyr` de
  `GroupLayer` vacío, `AddLayer`/`AddLayerToGroup` en `BOTTOM`, visibilidad de
  `checked`, SRC de `projectCrs` y extensión de `<mapcanvas>` (o de
  `ProjectViewSettings/DefaultViewExtent`). Lo que no convierte va a
  `omitidas` con su motivo; un grupo que se queda vacío, también; un ráster
  `multibandcolor` cuyo estilo no se pudo traducir entra con `MakeRasterLayer`
  (render por defecto) y aviso. `relativePaths` +
  `saveACopy`, y **verifica reabriendo**: capas y grupos (sin bajar dentro de
  un servicio), rutas relativas y fuentes rotas; una rota que apunta a un
  origen de `--remap` o a una unidad inexistente es esperada, cualquier otra da
  `ok=False`, `tipo_error: VerificacionFallida`, exit 2. Si el `.mxd` existe:
  `SalidaExiste`. `mxd_en_disco` dice si ESTA pasada dejó el `.mxd` escrito
  (puede ser `true` con `ok=False`: `VerificacionFallida`); el plugin solo
  sustituye en un reintento ese, y si nadie lo ha tocado (`informe.MxdFallido`).
  **`mxd.title` de arcpy no se guarda** (ni con `saveACopy` ni
  con `save`): el título del proyecto no se traslada.
  `--agrupar-wms grupo|proyecto` (`_plan_agrupar_wms`): las WMS con la misma
  `url=`, opacidad y escalas van en UNA capa de ArcMap (hermanas de un grupo,
  con el grupo identificado por NODO y no por nombre; o todo el proyecto en el
  sitio de la primera que SE VE). Sin la opción, el MXD de siempre.
  Tras verificar, `_lyr_primer_nivel` escribe `NN_<nombre>.lyr` por nodo de
  primer nivel en `dir_lyr` (`lyr_primer_nivel` en el JSON): un grupo entero
  para `add_layer` en un ArcMap abierto. Si falla, aviso; el `.mxd` vale.
- JSON por capa: `ok`/`nombre`/`salida`/`avisos` o `error`/`tipo_error`, más una
  lista `avisos` de nivel superior para lo que no es de ninguna capa (p.ej. un
  temporal que no se pudo borrar). Una capa que falla se reporta `ok=False` y NO
  aborta el batch (avisar-y-saltar). Exit 0/1 single, 0/2 batch — **el batch da
  exit 0 y `ok=True` aunque falle alguna capa**: el fallo va por capa. Nombres de
  fichero deduplicados (`_nombre_unico`) para no pisar `.lyr` en silencio cuando
  dos capas sanean al mismo nombre.

**La def-query la aporta el llamador, no el `.qml`.** Es propiedad del
*proveedor*, no del estilo: `saveNamedStyle` no la escribe. El plugin la lee con
`QgsVectorLayer.subsetString()` (solo capas vectoriales) y la pasa al emisor;
`emitir_qml` la combina con la de cada regla igual que hace `parse_maplayer` con
la del `.qgz` — las dos por `parser_qgis.combinar_defquery`, que tolera que
cualquiera de las dos falte.

Cobertura: fill sólido/hueco/tramado (los 6 patrones Qt) / tramas `dense1-7`
(relleno de imagen de 1 bit) / multicapa / relleno
de puntos (`PointPatternFill`) / línea
(`solid`, `dash`, `dot`, `dash dot`, `dash dot dot`; varias `SimpleLine` →
`MultiLayerLineSymbol`) / marcador (5 formas simples + 6 por glifo + rotación;
varios `SimpleMarker` → `MultiLayerMarkerSymbol`) / def-query / opacidad de
capa / visibilidad por escala. Unidades: mm, pt y px (a 96 dpi, con aviso).
Categorizado por concatenación de 2-3 campos (`concat`/`||`, con o sin
`coalesce(campo,'')`) → valores únicos multicampo con `FieldDelimiter`; los
nulos que QGIS convierte en `''` se emiten además como `<Null>` y `' '`,
agrupados con `AddReferenceValue` (`parser_qgis._expresion_multicampo`).
Ráster: paletted, pseudocolor DISCRETE (clases) e INTERPOLATED (estirado),
**gris** (`singlebandgray`: estirado de dos paradas negro↔blanco),
**RGB** (`multibandcolor`: bandas, alfa, sin realce o estirado mín-máx por banda).
`hillshade` se rechaza (ArcMap 10.5 no sombrea al vuelo).
RasterFill (imagen). Datos: shapefile, ráster de fichero y **GeoPackage**.
Servicios en `--batch` (`CapaEstilo.servicio`, sin renderer): **WMS** → `.lyr` con
`WMSMapLayer`, **WMTS** → `.lyr` con `WMTSLayer`; XYZ se rechaza, salvo que su
URL sea un `GetTile` KVP de WMTS (`parser_qgis._wmts_desde_gettile`): entonces
es un WMTS contra la URL base.

## Gotchas críticos (no redescubrir)

- **`sys.argv` de py2.7 llega en cp1252, no en UTF-8.** El plugin es py3 y pasa
  `str`; Windows se lo entrega al hijo py2.7 en bytes de la codepage ANSI. Un
  `--nombre "Vías pecuarias"` hacía reventar `json.dumps(..., ensure_ascii=False)`
  con `UnicodeDecodeError` **después** de escribir el `.lyr`: el plugin veía
  stdout vacío y exit 1 sobre un fichero que sí existía. Doble cinturón:
  `emisor._u()` decodifica argv al entrar y `emisor._unicodizar()` barre el
  resultado antes del `json.dumps`. Y el plugin usa `--args-json`.
- **Asimetría `.qml` vs `.qgz`, cerrada a propósito.** `parse_qml` y
  `parse_maplayer` leen el MISMO XML de estilo. Los atributos de CAPA se leen en
  un único `_cabecera_capa(elem, avisos)` —vale igual para el `<maplayer>` del
  `.qgs` y para la raíz `<qgis>` del `.qml`— y el estilo en `_capas_desde_estilo`.
  **Al añadir algo a uno de los dos caminos, va en esas funciones o volverán a
  divergir.**
- **Reglas desmarcadas: el atributo es `checkstate`, no `checked`** (verificado
  contra `saveNamedStyle` de QGIS 3.44). Una regla desmarcada no se emite, **su
  filtro no entra en el `NOT(...)` del ELSE** y **su símbolo ni se parsea**
  (`_simbolos_por_nombre(..., solo=)`): un símbolo no soportado en una regla que
  QGIS no dibuja tumbaba la capa entera. Lo mismo en categorizado y graduado: los
  símbolos de las clases con `render="false"` tampoco se parsean
  (`_simbolos_visibles`).
- **La categoría `type="NULL"` de QGIS es «todos los demás valores», no «solo
  los nulos»** (medido con `symbolForFeature` en QGIS 3.44.12, 2026-09-25: recoge
  los nulos **y** todo valor sin categoría). Va al **símbolo por defecto** de
  ArcMap, que también recoge los nulos (medido con `SymbolByFeature`). Hasta el
  2026-09-25 se emitía como clase `<Null>` y los valores sin categoría **no se
  dibujaban** en ArcMap.
- **Cómo compone ArcMap el valor de un nulo** (medido con `SymbolByFeature`): en
  una geodatabase, `<Null>` (y en varios campos, `1, <Null>`). En un **shapefile**
  arcpy lee el texto vacío como `' '` (un espacio) y el numérico vacío como `0`;
  QGIS lee los dos como NULL. `SymbolByFeature` no casa nada sin
  `PrepareFilter` antes: la regresión lo usa en `_color_por_entidad`.
- **Categorizado sobre un campo DECIMAL** (medido 2026-12-13, `SymbolByFeature`):
  ArcMap compone el valor de cada entidad **en el locale de la máquina que
  dibuja** — Double con 15 cifras, Float con 7, exponente `E+NN` y la coma de
  es-ES (`0,3`, `0,666666666666667`, `1,234568E+07`, `0,00001`) — y busca la
  clase por ese texto. Es la conversión COM de VARIANT a texto: el emisor la
  pide a `oleaut32.VarBstrFromR8/R4` (`emisor._texto_variant`) en el locale de
  la máquina, es-ES y en-US, y emite una grafía como valor y las otras como
  `AddReferenceValue`. Hasta la v0.5.1 la clase `1.5` no casaba: invisible.
  **QGIS y ArcMap no leen el mismo número de un `.dbf`**: OGR redondea a los
  decimales del campo (`F 19,11`: QGIS ve `0.66666666667`, ArcMap
  `0.666666666667`), así que el emisor lee los valores del dato
  (`_valores_del_dato`) y añade como referencia los que difieren del de QGIS
  solo por redondeo (relativo 1e-9). QGIS tampoco casa del todo consigo mismo:
  al recargar su `.qml` en una GDB, `0.1+0.2` no casa con `"0.3"`.
- **Ancho 0** (medido 2026-12-16 a 96 y 300 dpi): QGIS pinta 1 px; ArcMap, nada
  si `Width = 0` y 1 px con cualquier ancho mínimo. Se emite 0,01 pt
  (`_ANCHO_PT_HAIRLINE`). El borde de un marcador sigue saliendo sin borde y con
  aviso (decisión del 2026-09-20).
- **La línea simple de ArcMap es SIEMPRE redonda** (extremo y unión; medido por
  render 2026-12-17). QGIS pone `square`/`bevel` por defecto. Otro valor, en
  línea continua de ≥ 2 pt → `CartographicLineSymbol` (`_extremos`,
  `emisor._linea`): cap 0/1/2 = flat/round/square, join 0/1/2 =
  miter/round/bevel. No avisar de `round`: es lo que ArcMap ya pinta.
- **Niveles de símbolo**: `ISymbolLevels.UseSymbolLevels` en la capa **y**
  `IMapLevel.MapLevel` en cada capa del símbolo, con −1 en el multicapa que las
  envuelve; con solo lo primero no cambia nada (medido). QGIS ordena por (pasada,
  símbolo de la leyenda, symbol-layer): `_niveles_de_simbolo` da un puesto a cada
  una. Sobreviven al `.lyr` y al `.mxd`.
- **Brillo/contraste/gamma/invertir** de QGIS se aplican al color ya pintado
  (también al de NoData): en una banda se hornean en las clases o en la rampa
  (`modelo.AjusteColor`, fórmula comprobada en los 256 niveles).
  `IRasterDisplayProps.NoDataColor` va en el renderer, con `Update()` detrás.
- **Avisos de pérdidas** (`_avisar_perdidas_de_capa`): QGIS escribe todas las
  propiedades en cualquier estilo; solo se avisa si el valor no es el neutro.
  `test_perdidas_avisadas` comprueba también que un estilo normal no avise.
- **`cross`/`cross2`**: QGIS usa solo el trazo. En ArcMap la cruz es una línea
  de 1 px de `Color`, y `OutlineSize` la engorda **por los dos lados**: el grosor
  de QGIS sale con un contorno del mismo color y la MITAD del ancho.
- **`SymbolByFeature` con un renderer de cortes** da `E_FAIL`, no un símbolo
  nulo, para un valor fuera de ellos. ArcMap no lo dibuja (render).
- **El origen de una capa PostGIS lleva la contraseña**, y puede contener `|`:
  no partirlo ni citarlo en un mensaje. `_exigir_proveedor` la rechaza antes.
- **Los errores de arcpy llegan en bytes UTF-8**, y `_u` prueba antes cp1252, que
  los acepta y deja «FallÃ³»: los errores, por `_texto_error`.
- **ArcMap corta el nombre de una subcapa WMS en una entidad XML numérica**
  (`L&#237;mites` → «L»; medido 2026-12-17). Con la tilde en UTF-8, bien.
- **`tempfile.gettempdir()` da bytes en py2.7**: pasarlo por `_u` antes de
  juntarlo con un nombre unicode, o revienta con un `%TEMP%` con tilde.
- **Solo ArcGIS 10.5** (decisión de Pedro, 2026-12-13): `_comprobar_version`
  en el emisor y `rutas.py` en el plugin dicen qué versión hay.
- **Trazo discontinuo con ancho ≥ 2 pt: ArcMap lo dibuja CONTINUO** (medido por
  render). El patrón de `esriSimpleLineStyle` está en unidades de dispositivo y
  lo tapa el grosor de la pluma. Se emite el estilo pedido y **se avisa**.
- **Valor de celda FUERA de la paleta: ArcMap lo deja TRANSPARENTE** (verificado
  por render). No hace falta emitir una clase con símbolo nulo para él.
- **GeoPackage**: arcpy 10.5 abre una capa suya como `ruta.gpkg\main.<capa>`. El
  `.gpkg` pelado NO, así que sin `layername=` en el datasource se avisa y se
  salta. Con un **punto** en el nombre de la tabla tampoco (arcpy lo toma por
  separador de esquema y culpa al dataset): se detecta antes y se avisa. La
  resolución vive en `parser_qgis.ruta_dataset` (batch) y en
  `plugin/qml2lyr/datos.py` (plugin, sin QGIS) — son dos porque son dos runtimes;
  `tests/test_plugin_datos.py` comprueba caso a caso que aceptan y rechazan lo
  mismo (la guarda del punto estuvo solo en el motor hasta la v0.6.0).
- **`ILayer.MinimumScale`/`MaximumScale` y el `Angle` del marcador sobreviven al
  `.lyr`.** Las escalas usan la MISMA convención que QGIS (denominadores, 0 = sin
  límite): `minScale` → `MinimumScale`, `maxScale` → `MaximumScale`.
- **Rotación de marcador: QGIS gira en sentido HORARIO, ArcMap en ANTIHORARIO**
  (render ArcMap vs QGIS: un triángulo a 30° apunta a la izquierda en QGIS y a la
  derecha en ArcMap con el mismo número). `emisor._angulo_arcmap` emite
  `(-a) % 360`; el modelo guarda el ángulo de QGIS. Al probar una rotación, usar
  una forma que no sea simétrica respecto al giro probado: un cuadrado a 45° se
  ve igual en los dos sentidos.
- **Formas de marcador sin `SimpleMarkerSymbol` → glifo de ESRI Default Marker**
  (`esri_11.ttf`, instalada con ArcGIS Desktop): `CharacterMarkerSymbol` con el
  código de `parser_qgis._GLIFOS_MARCADOR` (35 triángulo, 36 pentágono, 37
  hexágono, 38 octógono, 94 estrella). El tamaño de QGIS es el de la FORMA y el
  de ArcMap el de la FUENTE: se divide por el lado mayor del glifo (~0,6 del em,
  medido con `QRawFont`). Render: 90-105 % del de QGIS. **El borde va como HALO
  (`IMask`)**, no con el glifo hueco encima (ArcMap coloca cada glifo por el
  origen de la fuente y se descuadraban). `IMask` **no** lo expone
  `CharacterMarkerSymbol` sino `MultiLayerMarkerSymbol`: el glifo va dentro de
  un multicapa de una capa. **Dos ajustes medidos por render**: el hexágono de
  QGIS tiene un VÉRTICE arriba y el glifo 37 un LADO, así que lleva **+30° de
  giro extra** (tercer valor de `_GLIFOS_MARCADOR`); y `equilateral_triangle`
  QGIS lo dibuja más pequeño que su `size`, así que lleva **factor propio
  (0,714)**. Al añadir una forma, renderizarla en los dos programas: la hoja de
  glifos no dice la orientación.
- **`ExportToPNG` con `data_frame` ignora `resolution`**: para medir tamaños de
  símbolo por render, exportar la PÁGINA (`ExportToPNG(mxd, png, resolution=300)`),
  donde px = pt × 300/72.
- **El subproceso py2.7 hereda el Python de QGIS y revienta**: QGIS deja en su
  entorno `PYTHONHOME`/`PYTHONPATH` apuntando a su Python 3, y el py2.7 muere con
  `SyntaxError` en el `site.py` de QGIS antes de ejecutar nada. El subproceso se
  lanza con un entorno saneado (`emisor_runner._entorno_limpio`).
- `ShapefileWorkspaceFactory.OpenFromFile` **falla siempre** en standalone
  (COMError 0x80041068), con licencia OK y ruta válida. **Solución híbrida
  obligatoria**: arcpy crea la `.lyr` base (`MakeFeatureLayer` + `SaveToLayerFile`
  ABSOLUTE) y ArcObjects solo intercambia el renderer (`ILayerFile.Open` →
  `IGeoFeatureLayer.Renderer`). arcpy.mapping NO puede fijar colores de clases.
- Licencia: `AoInitialize.Initialize(esriLicenseProductCodeAdvanced)` antes de nada.
- `sys.coinit_flags = 2` antes de importar comtypes.
- **Unidades: QGIS declara la unidad de cada medida** (`*_width_unit`, `size_unit`,
  `distance_unit`). mm → ×2.834645669; **Point → tal cual, sin factor**. El modelo
  viaja siempre en puntos y el emisor no convierte nada.
- **`<Option>` anidados**: leer solo el `<Option type="Map">` hijo directo del
  `<layer>`. Con `elem.iter("Option")` se cuelan los de `<data_defined_properties>`,
  que traen claves homónimas vacías y pisan las reales.
- **Categoría multi-valor**: en QGIS no lleva atributo `value` sino hijos `<val>`.
  El "todos los demás" tampoco lleva `value`. Distinguir por la presencia de `<val>`.
- **Tramado (`LinePatternFill`)**: la raya real es un `<symbol type="line">`
  **anidado** dentro del layer. Las opciones planas del layer (`color`,
  `line_width`) son restos heredados que QGIS 3.x ya no usa.
- La def-query de una capa viaja dentro del `<datasource>` (`ruta.shp|subset=...`),
  no en `<subsetstring>`. El `subset=` puede llevar `|` dentro (literal o `||`):
  se corta en el PRIMER `|subset=`, no en todos los `|`.
- **Formato de símbolo legacy `<prop>`**: `_opciones()` lee tanto el mapa
  `<Option>` moderno como los `<prop k= v=>` hijos directos (QGIS 2.x y bastantes
  3.x). Usar `findall("prop")` (hijos DIRECTOS), no `.iter`.
- **Epsilon del graduado**: QGIS separa clases contiguas con un salto de ~1 ppm
  (4.0 → 4.000001). No es un hueco real; se tolera un desajuste relativo de 1 ppm.
- **Estirado INTERPOLATED**: `IMultiPartColorRamp` exige fijar su `Size` total
  ANTES de `CreateRamp()`; si no, el estirado renderiza gris. Leer color por
  `IColor.RGB` (BGR empaquetado): el QI a `IRgbColor` aquí es poco fiable.
- **Estirado, rango**: ArcMap estira la rampa ENTERA sobre el min/max del
  DATASET (de la banda que pinta) en 256 niveles. QGIS colorea por los valores
  absolutos de las paradas y, por fuera, con el color de la parada del extremo
  (`shade` sin `clip`). La rampa se construye sobre el rango del raster con el
  color de QGIS en cada valor (`emisor._color_qgis`): así se reproduce aunque
  la clasificación no coincida con el raster (hasta la v0.5.1 solo se avisaba,
  y los colores salían corridos: R-08).
- **Estirado, `MultiPartColorRamp`** (medido por render, 2026-12-13): **reparte
  el rango en partes IGUALES por subrampa e ignora el `Size` de cada una.** La
  rampa son 256 partes iguales en valor (`_rampa_multiparte`). Hasta la v0.5.1
  cada tramo entre paradas llevaba 32 subrampas: todos los tramos ocupaban lo
  mismo fuera cual fuera su ancho (paradas 20/50/80 sobre 0-100 caían en
  25/50/75; un tramo 0-10 de 0-1000, en la mitad de la rampa: R-09).
  Un tramo con degradado que ocupe menos de 3 de los 256 niveles no se puede
  reproducir: se avisa. El color, de QGIS en RGB lineal y por parte en HSV
  (ArcObjects no tiene RGB lineal; `esriLinearAlgorithm` no existe y hasta la
  v0.5.0 caía en LabLCh: un gris 128 salía 99). Residuo: ±4 niveles.
- **ELSE de un rule-based** = «ningún filtro es CIERTO» (en QGIS un filtro
  desconocido por un nulo cuenta como no cierto). En SQL es `f IS NOT TRUE`,
  que ArcGIS no tiene: `parser_qgis._arbol_filtro` parte el filtro en átomos
  (comparaciones, desconocidas si y solo si un campo suyo es nulo; o
  `IS [NOT] NULL`, de dos valores) y `_no_verdad`/`_no_falso` lo reescriben
  sin desconocidos. ELSE = `(_no_verdad(f1)) AND (_no_verdad(f2))`. Para una
  comparación suelta da `NOT (f) OR "A" IS NULL`, la fórmula de la v0.5.0, que
  fallaba con `"G" IS NULL OR …`, con un `OR` entre campos (la entidad salía en
  su regla y en el ELSE) y con campos sin comillas (`G = '1'`: los nulos en
  ningún `.lyr`). Medido en GDB, R-04/R-05; en shapefile no se ve porque arcpy
  lee el vacío como `' '`. Lo que no se sabe analizar (COALESCE, CASE, un
  paréntesis de expresión) usa la fórmula vieja con aviso. Para saber qué regla
  da QGIS a cada entidad, **`legendKeysForFeature`**: `symbolsForFeature`
  devuelve el símbolo del ELSE en TODAS las entidades.
- **Filtros de QGIS que arcpy no evalúa** (`_no_evaluable`, medido 2026-12-17 con
  las 379 funciones en GDB, shapefile y GeoPackage): se rechazan antes de emitir
  solo los que no acepta NINGÚN formato; el resto llega a arcpy y el emisor
  traduce su `ERROR 000358`. **En un GeoPackage `$area` y `@var` no fallan**:
  SQLite los toma por parámetros sin valor y la capa sale vacía. Al añadir una
  función, medirla en los tres. `!=` solo vale en GeoPackage. Algunas
  combinaciones de tipos en `nullif()` **tumban el proceso** (segfault de arcpy).
- **Alfa 0 vectorial** = invisible, no "transparencia parcial": contorno/línea
  → `style="no"`, trama Qt → hueco, relleno de marcador → `rgb=None` (el emisor
  lo pinta `NullColor` con `_color_o_nulo`, solo en marcadores: en el resto un
  `rgb=None` es un cableado roto y `_color` revienta).
- **Marcador con `offset` dentro de un `PointPatternFill`**: QGIS pinta el
  patrón como mosaico y RECORTA en su borde el marcador desplazado (trozos en
  vez de puntos; medido por render, «Red de Corredores»). ArcMap no lo imita:
  aviso específico. El desplazamiento de filas/columnas mayor que la distancia
  NO es eso: casa con ArcMap.
- **`lyr_dump`, líneas**: el multicapa (`IMultiLayerLineSymbol`) se prueba antes
  que `ISimpleLineSymbol`, y su capa 0 es la de ARRIBA. `ILineProperties.Template`
  nulo (línea cartográfica continua) **revienta** con «NULL COM pointer access»
  en vez de devolver None. HashLine y MarkerLine solo se identifican, como
  `no-soportado`; nunca el nombre del puntero (dos contornos distintos se
  volcarían igual).
- **Etiquetas**: un fallo de ArcObjects en `_etiquetar` deja la capa SIN
  etiquetas y con aviso (limpia `AnnotationProperties`), no la tumba.
- **Tramas `denseN`** (medido 2026-10-10): son `Qt::DenseNPattern`, 8×8 en
  **píxeles de dispositivo** (a 300 dpi QGIS pinta el mismo patrón en píxeles,
  más fino en papel). Van a un `PictureFillSymbol` con un **BMP de 1 bit**
  (`parser_qgis._bmp_1bit`, escrito con `struct`: el Python de ArcGIS no trae
  PIL): `IFillSymbol.Color` pinta los 1 y un `BackgroundColor` **nulo** deja
  los 0 transparentes. Cobertura igual a Qt a 96 y 300 dpi. **No usar una
  rejilla de marcadores**: ArcMap dibuja un cuadrado pequeño con un número
  impar de píxeles y unos 2 de más, y la cobertura en pantalla va a saltos.
- **RasterFill**: ArcObjects 10.5 SÍ soporta `esriIPicturePNG` en
  `CreateFillSymbolFromFile`. El tamaño exacto del mosaico y la transparencia alfa
  quedan para QA visual.
- **Cortes ráster**: `IRasterClassifyColorRampRenderer` **no tiene `MinimumBreak`**.
  Tiene `ClassCount+1` cortes y **`Break[0]` es el mínimo**: el techo de la clase
  `i` es `Break[i+1]`. **Todos los cortes (con `Break[0]` = mínimo de
  `GetRasterProperties`) van ANTES del primer `Update()`**: con los cortes sin
  fijar, `Update()` clasifica por su cuenta y necesita el **histograma**, que un
  `.aux.xml` escrito por GDAL/QGIS no trae (min/max sí) → «Error no
  especificado». Era la pendiente de 2 GB de Majal Blanco: ni el tamaño ni Drive
  (medido 2026-09-25; mismo render con y sin histograma). Etiquetas y símbolos,
  **después** del `Update()`: escribir un `Break` regenera la etiqueta.
- **Errores de ArcObjects con nombre de paso**: `emisor._paso(...)` envuelve
  estadísticas, apertura del ráster y renderer, y el error dice
  `fallo en <paso>: COMError: ...`.
- **Ráster, opacidad**: no está en `<layerOpacity>` sino en el atributo `opacity`
  del `<rasterrenderer>`.
- **Opacidad de SÍMBOLO** (`alpha` del `<symbol>`) ≠ alfa de color ≠ opacidad
  de capa. El parser la guarda en `simbolo.opacidad` y `_aplicar_cabecera` la
  pasa a `capa.opacidad` (multiplicando) si es la MISMA en todas las clases
  que se dibujan (`_opacidad_de_simbolos`); si no, aviso. El emisor no la lee.
  La de un sub-símbolo (`anidado=True`) solo se avisa.
- **Ráster, valores ocultos**: `<rasterTransparency>` cuelga DENTRO de
  `<rasterrenderer>` y oculta valores sueltos al margen de la paleta. ArcMap no
  tiene transparencia por clase: el 100% se reproduce con símbolo nulo y lo demás
  se avisa.
- **WMS**: el `WMSMapLayer` conectado trae **todas las subcapas apagadas**. Los
  grupos del árbol de capas **no exponen su nombre WMS**; se resuelve sobre las
  descripciones del servicio (`IWMSGroupLayer.WMSServiceDescription` →
  `LayerDescription[i]`), que sí lo tienen. `IWMSMapLayer.WMSServiceDescription`
  **no se deja leer desde comtypes** (AttributeError): usar la de
  `IWMSGroupLayer`. La URL guardada se lee de `IDataLayer.DataSourceName` →
  `IWMSConnectionName.ConnectionProperties`. Abrir un `.lyr` WMS **reconecta**:
  el test mantiene vivo el WMS local (`tests/wms_local.py`) mientras vuelca.
- **WMTS**: `WMTSLayer` está en esriCarto y `WMTSConnectionName` en
  esriGISClient. Al conectar se queda con la **primera matriz de teselas** del
  servicio (EPSG:4326 en el IGN) aunque el PropertySet lleve `TILEMATRIXSET`:
  `TileMatrixSet`, `Style` e `ImageFormat` se fijan en la capa **después** de
  `Connect` y se leen de vuelta. El WMTS local de los tests pone la 4326 primero
  para cazarlo.
  **Que pinte solo se ve en un ArcMap ABIERTO**: ni `ExportToPNG` de arcpy ni
  las capturas por export del add-in dibujan un WMTS. Lo que sirve es capturar
  la ventana (`PrintWindow`). Medido así el 2026-11-27: `pnoa-ma` del IGN
  **no se dibuja** (ArcMap pide y recibe las teselas justas, comprobado con un
  proxy), mientras que `mapa-raster`, `ign-base` y el World Imagery de Esri sí.
  La causa no está aislada (descartados el CRS URN, la notación científica del
  GetCapabilities y el JPEG). `_WMTS_QUE_ARCMAP_NO_PINTA` del parser avisa y da
  la alternativa WMS.
- **Etiquetas**: `LabelEngineLayerProperties` **estándar**, nunca las de Maplex:
  medido (2026-09-25, render) que un `.lyr` estándar se pinta igual en un mapa
  estándar y en uno Maplex, y uno Maplex **no** se pinta en uno estándar. El
  fallo de Maplex de [arcmap-mcp] es otro: modificar capas **dentro** de un MXD
  Maplex. Para saber si un MXD de prueba es Maplex **no** fiarse de leer
  `IMap.AnnotationEngine` en standalone (arcmap-mcp lo vio mentir): el
  discriminador es que un `.lyr` con propiedades Maplex pinta 0 píxeles en un
  mapa estándar y >0 en uno Maplex. Así se verificó, sobre un MXD con Maplex
  activado a mano en la interfaz. Poner Maplex por script no persiste. En el XML de QGIS `<text-buffer>` cuelga **dentro** de
  `<text-style>`, y las escalas van **al revés** que en la API: `scaleMax` es el
  `minimumScale` (límite alejado) → `AnnotationMinimumScale`. La fuente, con
  `CreateObject("StdFont")`.
- **RGB (`RasterRGBRenderer`), medido por render el 2026-09-25**: no expone
  `IRasterStretchMinMax`; el mín/máx por banda va como estadísticas propias
  (`StretchStatsType = GlobalStats` + `IArray` de **`StatsHistogram`**, no
  `RasterStatistics`, que revienta `Update()`). El `IArray` se crea por ProgID
  (`esriSystem.Array`: `esriSystem.Array` choca con el `Array` de ctypes).
  **Depende del tipo de dato**: en **8 bits**, `NONE` es la identidad (= QGIS
  sin realce) y `MinimumMaximum` estira exactamente entre las estadísticas; en
  **16 bits**, `NONE` reparte el color sobre 0-65535 (un 0-255 sale negro) y
  `MinimumMaximum` pinta entre mín + 5 % y máx − 5 % con el mín recortado a 0:
  se compensa ensanchando el rango, y si el mínimo compensado baja de 0 se avisa.
  La media y la desviación típica no influyen. Los datos de prueba de 8 bits
  se fuerzan con `CopyRaster`: `CompositeBands` saca 16 bits.
- **Estadísticas del ráster**: `CalculateStatistics` reescribe los sidecars
  `.aux.xml` en cada pasada (resync inútil en una carpeta sincronizada). Se
  calcula solo si `GetRasterProperties` falla.
- `IRasterUniqueValueRenderer` indexa `Value[heading, clase, i]` con `ValueCount`:
  el ráster **sí** agrupa varios valores por clase. Su campo se llama `Field`,
  pero el del clasificado es **`ClassField`**.
- **Multicapa**: `IMultiLayerFillSymbol.AddLayer` **inserta en el índice 0**: hay
  que añadir en el orden del `.qgz` y el volcado sale invertido respecto al XML.
- **`PointPatternFill`** (medido 2026-10-10, centros de marcador en un render a
  96 dpi): el punto (i, j) de QGIS cae en `x = i·dx + disp_x·[j impar]`,
  `y = j·dy + disp_y·[i impar]`. Con desplazamiento no cabe en UNA rejilla de
  `MarkerFillSymbol`: se parte por paridad en 2 o 4 rejillas
  (`parser_qgis._rejillas_de_puntos`). El **signo** de los ejes no importa (la
  red con ±d es la misma trasladada), así que no hace falta saber hacia dónde
  crece el `YOffset` de ArcMap. Una symbol-layer que sale multicapa se
  **aplana** dentro del multicapa del símbolo (`_simbolo_fill`).
- **Color vacío** (`outline_color=""`, estilos migrados de QGIS 2.x): lo que Qt
  pinte con eso no se deduce del XML → se avisa y se salta, NO se inventa un negro.
- Encoding: Python 2.7 + acentos → literales `u""` siempre.
- **Temporales por proceso**: la capa en memoria de arcpy es `tmpL_<pid>` y el
  directorio temporal por defecto `qml2lyr_tmp_<pid>`, que se borra al terminar
  (solo si lo creó el emisor).
- **Nada de `.get(clave, por_defecto)` al traducir a enums de ArcObjects**: se
  usa `_enum()`, que revienta con `SimbologiaNoSoportada`. Un default silencioso
  esconde un cableado roto.
- Ante variante XML de QGIS no soportada: **avisar y saltar la capa**. Nunca `except: pass`.
- Degradación consciente → añadir a `capa.avisos`, nunca callar. `_qi()` del
  emisor es sondeo (devuelve None a propósito); si la conversión es obligatoria,
  usar `_qi_exig()`.

## Tests

- **`tests/test_parser.py`** — Python 2.7 puro, sin ArcGIS: el parser sobre los
  fixtures. Es lo que corre el CI. El CI comprueba además que `parser_qgis`
  **importa en Python 3** (`python -W error`): nada de literales `ur""`, y las
  barras de las regex escapadas (`u"\\s"`).
- **`tests/test_plugin_informe.py`**, **`test_plugin_datos.py`**,
  **`test_plugin_rutas.py`** y **`test_plugin_runner.py`** — py3 sin QGIS (CI
  `plugin (py3)`): el informe del `.mxd` y su reintento, la resolución del dato y
  el nombre de fichero (plugin y motor, caso a caso), los ajustes y las rutas, y
  el puente con el Python 2.7 (argumentos, entorno y errores).
- **`tests/test_empaquetar.py`** — py3 (CI): el empaquetador aborta con un tag
  que no casa o con código en una subcarpeta de `src/` (ni él ni `deploy.ps1`
  la copiarían).
- **QGIS 4**: `metadata.txt` declara `qgisMaximumVersion=4.99` (sin ella el máximo
  implícito es 3.99 y QGIS 4 no carga el plugin). `deploy.ps1 -Qgis 4` despliega
  al perfil `QGIS4`. Medido el 2026-12-13 en QGIS 4.0.0 / Qt 6.8.1 sin interfaz:
  `run()` (vectorial con def-query, ráster) y `exportar_mxd` con capa real.
- **`run_regresion_qml.py`** — la cadena entera con ArcGIS 10.5: lanza `emisor.py`
  como **subproceso de verdad** en sus modos (`--args-json`, posicional y
  `--batch`) y comprueba cada `.lyr` con `lyr_dump`. Datos sintéticos con arcpy
  en `tmp/regresion_qml/`, salidas en `out/qml/` (ambos en `.gitignore`). Para el
  modo posicional codifica los argumentos a la codepage ANSI a mano: es lo que
  Windows entrega a un py2.7 lanzado desde el py3 del plugin. El `stdout` se
  decodifica **en estricto** a propósito. Vacía `out/qml/` al empezar y
  `_lanzar` borra el `.lyr` de destino: un caso no puede pasar con un fichero
  viejo.
- **Fixtures**: en `tests/fixtures/`. **Todos** los escribe **QGIS de verdad**
  (`tests/generar_fixtures_qgis.py`, necesita antes los datos de
  `run_regresion_qml.py`). Nunca escribir uno a mano: si QGIS escribiera algo
  distinto a lo que suponemos, el caso pasaría igual sin probar nada (pasó: el
  `reglas_con_desmarcada.qml` a mano tenía `scalemindenom`/`scalemaxdenom`
  invertidos respecto a QGIS 3.44).
- **Regenerar solo lo que se toca**: `generar_fixtures_qgis.py <nombre> ...`
  (`--listar` da los nombres). QGIS cambia UUID, orden de atributos y colores
  aleatorios en cada pasada: regenerarlos todos ensucia el diff.
- `batch_sintetico.qgz` guarda rutas **relativas** a `tmp/regresion_qml/`: vale en
  cualquier clon del repo.
- La regresión solo compara lo que `lyr_dump` vuelca. Al añadir una propiedad al
  emisor, añadirla también al volcado **y a un fixture con valor distinto del
  neutro**, o el test no la cubre. Las propiedades nuevas se vuelcan solo si no
  son el valor neutro, para no cambiar la forma de los volcados existentes.
- Un caso nuevo que arregla un defecto debe **fallar contra el código anterior**:
  comprobarlo antes de dar el arreglo por probado.

## Qué NO tocar

- No copiar código fuente de SLYR (GPL): el emisor debe ser original.
- No versionar datos reales de terceros: los fixtures son sintéticos o generados
  a propósito.

## Convenciones

- Comentarios, commits y documentación en español (Conventional Commits); código en inglés.
