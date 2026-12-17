# Cambios de qml2lyr

Lo que cambia para quien usa el plugin o el motor, de la versión más nueva a la
más antigua. El detalle de lo que no se reproduce está en
[`docs/limitaciones.md`](docs/limitaciones.md).

## [0.8.0] - 2026-12-17

### Nuevo
- **Niveles de símbolo**: los cruces de carreteras con *casing* salen como en QGIS.
- **Extremos y uniones de línea** (plano, inglete…) en líneas continuas de 2 pt o más.
- **Ráster**: se trasladan el color de NoData y, en los de una banda, el brillo, el
  contraste, la gamma y la inversión de colores.
- **Avisos** de lo que antes se perdía sin decir nada: modo de fusión, efectos,
  diagramas, orden de dibujado por campo, escala de referencia, borde discontinuo de
  un marcador, saturación, y sombra y fondo de las etiquetas.

### Corregido
- Las etiquetas en modo **Bloqueo**, que QGIS no pinta, salían pintadas en ArcMap.
- Una regla con `$area` o una `@variable` sobre un **GeoPackage** daba una capa vacía sin
  avisar. Ahora toda regla con algo que ArcMap no evalúa se rechaza diciendo qué es.
- `.mxd` con una plantilla que ya trae capas: quedan debajo de las del proyecto, y un
  WMS o un segundo marco en la plantilla ya no hacen fallar la comprobación.
- Un `.mxd` que no pasa la comprobación se queda en disco: el informe lo dice y un nuevo
  intento lo sustituye, si nadie lo ha modificado.
- Un estilo por reglas pregunta antes de pisar los `.lyr` de las reglas que ya existan.
- Las subcapas WMS con tilde en el nombre no se encontraban.
- Mensajes de error de ArcGIS con las tildes rotas («FallÃ³»).
- Una regla sin etiqueta se llama como la capa, no `sin_nombre`.

### Cambiado
- El mínimo pasa a ser **QGIS 3.44**, la versión más antigua en la que se ha probado.

## [0.7.0] - 2026-12-16

### Seguridad
- El error de una capa **PostGIS** copiaba la contraseña de la conexión al informe.

### Corregido
- Las líneas y los contornos de ancho 0 no se dibujaban en ArcMap.
- `cross` y `cross2` salen del color y el grosor del trazo, como en QGIS.
- Un RGB con un color transparente no se convertía.
- `--mxd` responde siempre con un informe, también si la plantilla no vale; con otra
  versión de ArcGIS, el error dice que solo vale la 10.5.

## [0.6.0] - 2026-12-13

### Nuevo
- Compatible con **QGIS 4**.

### Corregido
- Un categorizado sobre un campo **decimal** salía invisible en un ArcMap en español.
- Un ráster de una banda pintaba siempre la banda 1.
- Rampas continuas: colores corridos cuando las paradas no cubrían todo el ráster.
- Regla ELSE con valores nulos: entidades repetidas o perdidas.
- Una categoría desmarcada se pintaba si había «todos los demás valores».
- Dos capas cuyo nombre solo difiere en las mayúsculas se pisaban el `.lyr`.

## [0.5.1] - 2026-11-27

### Corregido
- Aviso de que el WMTS del PNOA (IGN) conecta pero no se dibuja en ArcMap 10.5.

## [0.5.0] - 2026-11-27

### Nuevo
- Líneas y marcadores de varias capas; ráster en gris de una banda; unidades en píxeles.
- Un `.lyr` por grupo o capa de primer nivel, para llevar el proyecto a un ArcMap abierto.

### Corregido
- Un color con alfa 0 salía opaco.
- Rampas de color más fieles: un gris 128 salía 99.

## [0.4.0] - 2026-11-27

### Nuevo
- Relleno de puntos y tramas `dense1` a `dense7`.
- La opacidad de símbolo pasa a la capa si es la misma en todas las clases.
- Opción de juntar en una sola las capas del mismo servicio WMS.
- Un XYZ que en realidad es un WMTS se convierte como WMTS.

## [0.3.0] - 2026-09-26

### Nuevo
- El plugin exporta el **proyecto entero a `.mxd`** y convierte capas WMS y WMTS.

## [0.2.0] - 2026-09-25

### Nuevo
- Motor: modo `--mxd`, `--remap`, WMS y WMTS, ráster RGB, etiquetas simples y
  categorizado por varios campos.

### Corregido
- La categoría «todos los demás valores» no se dibujaba en ArcMap.

## [0.1.1] - 2026-09-25

### Corregido
- El plugin fallaba en un ArcGIS recién instalado porque le faltaba `comtypes`.

## [0.1.0] - 2026-09-24

Primera versión pública: plugin instalable desde un zip, con el motor dentro.
