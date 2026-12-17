# qml2lyr

Plugin de QGIS que guarda el estilo de una capa como `.lyr` de **ArcMap 10.5**:
clic derecho sobre la capa → **«Guardar estilo como .lyr…»**. Vectorial y ráster.

Cubre la dirección **QGIS → ArcMap**, que [SLYR](https://north-road.com/slyr/)
no ofrece en su versión gratuita (esa hace ArcMap → QGIS).

## Por qué existe

En equipos que trabajan con QGIS y tienen que entregar en ArcMap, la simbología
se rehace a mano capa por capa: categorías, colores, grosores, tramas, filtros.
qml2lyr lee el estilo que ya tienes en QGIS y escribe el `.lyr` equivalente.

## Cómo funciona

El plugin corre en el Python 3 de QGIS, pero escribir un `.lyr` exige
**ArcObjects**, que solo vive en el Python 2.7 de ArcGIS 10.5. No pueden
compartir proceso, así que el plugin exporta el estilo de la capa y lanza el
motor (`src/emisor.py`) como subproceso:

```
capa de QGIS ──saveNamedStyle──▶ estilo.qml ─┐
             ──subsetString()──▶ def-query  ─┼─▶ emisor.py (py2.7 + ArcObjects) ──▶ capa.lyr
                                             ┘         │
                                         JSON por stdout: avisos y errores por capa
```

La regla del motor es **avisar y saltar, nunca callar**: lo que ArcMap no puede
representar se avisa en el resultado, y lo que no se sabe traducir se rechaza
con un mensaje que dice qué cambiar. Nunca se sustituye en silencio por un
estilo por defecto.

## Qué convierte

| | |
|---|---|
| **Renderers** | símbolo único, categorizado (también por la concatenación de 2 o 3 campos), graduado y basado en reglas (un `.lyr` por regla, con su definition query) |
| **Relleno** | sólido, hueco, tramado (6 patrones), tramas densas (`dense1-7`), multicapa, relleno con imagen, relleno de puntos (también con filas o columnas desplazadas) |
| **Línea** | `solid`, `dash`, `dot`, `dash dot`, `dash dot dot`; varias superpuestas (el *casing* de carreteras y ríos) |
| **Marcador** | círculo, cuadrado, cruz, equis y diamante; triángulo, pentágono, hexágono, octógono y estrella con glifos de la fuente *ESRI Default Marker*; rotación; varios superpuestos |
| **Capa** | definition query, opacidad de capa (y la de símbolo cuando es la misma en todas las clases), visibilidad por escala |
| **Etiquetas** | etiquetado simple: campo o concatenación, fuente, tamaño, color, negrita, cursiva, halo y escalas |
| **Ráster** | paletado (valores únicos), pseudocolor discreto (clases) e interpolado (estirado), gris de banda única (MDT, pendientes), RGB (bandas y estirado entre mínimo y máximo) |
| **Datos** | shapefile, ráster de fichero y GeoPackage |
| **Servicios** | WMS (con las subcapas que pide QGIS encendidas) y WMTS, también el que QGIS carga como XYZ con una URL `GetTile` |
| **Proyecto** | el `.qgz` entero a un `.mxd`: grupos, orden, visibilidad, SRC y extensión (plugin y `--mxd`), y un `.lyr` por grupo de primer nivel para añadirlo a un ArcMap abierto |

Lo que **no** convierte (etiquetado por reglas, expresiones, propiedades
definidas por datos, ArcGIS Pro `.lyrx`…) y por qué está en [`docs/limitaciones.md`](docs/limitaciones.md).

## Requisitos

- Windows con **QGIS 3.44 a 4.x** y **ArcGIS Desktop 10.5** (licencia Advanced) en la
  misma máquina.
- El Python 2.7 de ArcGIS: `C:\Python27\ArcGIS10.5\python.exe`. ArcGIS **no**
  trae `comtypes`, pero el zip del plugin ya lo lleva dentro. Solo hace falta
  instalarlo (`python.exe -m pip install comtypes==1.1.7`) para usar el motor
  desde la línea de comandos, sin el plugin.
- Sin red, sin base de datos, sin credenciales.

## Instalación y uso

Descarga `qml2lyr-qgis-plugin-X.Y.Z.zip` del último [release](https://github.com/pedralcg/qml2lyr/releases/latest)
(no los «Source code», que son el repositorio) e instálalo en QGIS con **Complementos → Administrar e instalar complementos →
Instalar a partir de ZIP**. No hay que configurar nada: el zip lleva el motor y
el Python 2.7 de ArcGIS 10.5 se detecta solo. Detalles y la instalación desde el
repositorio, en [`plugin/README.md`](plugin/README.md).

El motor también se usa sin QGIS, desde la línea de comandos:

```
C:\Python27\ArcGIS10.5\python.exe src\emisor.py <estilo.qml> <dato> <salida.lyr> [--defquery "..."]
C:\Python27\ArcGIS10.5\python.exe src\emisor.py --batch <proyecto.qgz> <carpeta_salida>
C:\Python27\ArcGIS10.5\python.exe src\emisor.py --mxd <proyecto.qgz> <salida.mxd> [--plantilla <x.mxd>] [--agrupar-wms grupo|proyecto]
```

El modo `--mxd` monta el proyecto entero en un `.mxd`: las mismas capas, en el
mismo orden, con los mismos grupos y la misma visibilidad que el panel de capas
de QGIS, con el SRC y la extensión del proyecto y rutas relativas. Parte de la
plantilla ISO A3 horizontal de ArcGIS (o de la que se le pase), deja los `.lyr`
de cada capa en `<salida>_lyr/` y **no sobrescribe** un `.mxd` que ya exista.
Lo que no sabe convertir lo omite y lo lista con su motivo, y al terminar
**reabre** el `.mxd` para comprobar que tiene lo que se puso. Con
`--agrupar-wms` junta en una sola capa las WMS del mismo servicio (cada una
arrastra en ArcMap el catálogo entero y pide su `GetCapabilities` al abrir).

El modo `--batch` convierte todas las capas de un proyecto. Una capa que falla
se informa y se salta; el lote sigue.

Si el proyecto apunta a una unidad que en esta máquina se llama de otra forma
(vale en `--batch` y en `--mxd`)
(`Z:` es `L:\Mi unidad\Carto`), `--remap` lee el dato donde está y deja el
`.lyr` apuntando a la ruta del proyecto. Es repetible:

```
... --batch proyecto.qgz salida --remap "Z:=L:\Mi unidad\Carto"
```

Si la unidad original no existe aquí, el `.lyr` sale igual y la capa lleva un
aviso: ArcMap la verá rota hasta abrirla donde esa unidad exista.

## Tests

```
C:\Python27\ArcGIS10.5\python.exe tests\test_parser.py     # parser, sin ArcGIS (es lo que corre el CI)
C:\Python27\ArcGIS10.5\python.exe run_regresion_qml.py     # cadena completa hasta el .lyr, con ArcGIS 10.5
```

`run_regresion_qml.py` se fabrica sus datos sintéticos con arcpy (en `tmp/`, fuera
de git) y comprueba cada `.lyr` volcándolo con `src/lyr_dump.py`. Los fixtures
los escribe QGIS de verdad (`tests/generar_fixtures_qgis.py`), no la mano:
un fixture escrito a mano solo prueba lo que *suponemos* que escribe QGIS.

## Estructura

```
src/        parser del XML de QGIS → modelo intermedio → emisor (arcpy + ArcObjects)
plugin/     el plugin de QGIS
tests/      fixtures (.qml, .qgz) y tests del parser
docs/       limitaciones conocidas
CHANGELOG.md  qué cambia en cada versión
```

El modelo intermedio (`src/modelo.py`) no sabe nada de QGIS ni de ArcMap: está
pensado para añadir en el futuro un emisor de `.lyrx` sin tocar el parser.

## Licencia

MIT. Código propio: no incorpora código de SLYR (GPL).
