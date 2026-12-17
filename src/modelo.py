# -*- coding: utf-8 -*-
"""Estructura intermedia de qml2lyr.

Agnostica de origen (XML QGIS) y de destino (ArcObjects). El parser construye
estos objetos; el emisor los consume. Compatible Python 2.7.

Unidades (cambio de F2): anchos y tamanyos viajan SIEMPRE en PUNTOS. QGIS
declara la unidad de cada medida (MM, Point...) junto al valor, asi que la
conversion es responsabilidad del parser, que es quien ve esa declaracion.
El emisor recibe puntos y no convierte nada.
"""


class _Simbolo(object):
    """Base de los simbolos del modelo.

    `opacidad` es el `alpha` del <symbol> de QGIS (0-1), que pinta el simbolo
    entero semitransparente. ArcMap no tiene opacidad por simbolo: el parser
    la pasa a la transparencia de CAPA cuando es la misma en todas las clases
    visibles (`parser_qgis._opacidad_de_simbolos`) y avisa si no. El emisor
    no la lee.

    `pasada` es el `pass` de la symbol-layer de QGIS, y `nivel`, su puesto en
    el orden de dibujado si la capa usa niveles de simbolo
    (`parser_qgis._niveles_de_simbolo`); None = sin niveles.
    """
    opacidad = 1.0
    pasada = 0
    nivel = None


class Contorno(object):
    """Contorno de un relleno o linea suelta."""

    #: Extremo ("flat" | "square" | "round") y union ("miter" | "bevel" |
    #: "round") si hay que reproducirlos; None = la linea simple de ArcMap, que
    #: es redonda (`parser_qgis._extremos`).
    extremo = None
    union = None

    def __init__(self, rgb=None, width_pt=0.0, style="solid"):
        # rgb: tupla (r, g, b) o None si el contorno es nulo (style "no")
        # style: "solid" | "dash" | "dot" | "no"
        self.rgb = rgb
        self.width_pt = width_pt
        self.style = style


class SimboloRelleno(_Simbolo):
    """SimpleFill de QGIS: relleno solido o hueco con contorno."""

    def __init__(self, rgb=None, style="solid", contorno=None):
        # rgb: (r, g, b) del relleno; None si hueco
        # style: "solid" | "no" (hueco)
        self.rgb = rgb
        self.style = style
        self.contorno = contorno or Contorno()


class SimboloLinea(_Simbolo):
    """SimpleLine de QGIS -> SimpleLineSymbol de ArcMap, o
    CartographicLineSymbol si lleva `extremo` y `union` (ver `Contorno`)."""

    extremo = None
    union = None

    def __init__(self, rgb=None, width_pt=0.0, style="solid"):
        # style: "solid" | "dash" | "dot" | "dash dot" | "dash dot dot" | "no"
        # (los nombres son los de QGIS, con espacios; el emisor los mapea a
        # esriSimpleLineStyle)
        self.rgb = rgb
        self.width_pt = width_pt
        self.style = style


class SimboloMarcador(_Simbolo):
    """SimpleMarker de QGIS -> SimpleMarkerSymbol de ArcMap."""

    def __init__(self, rgb=None, size_pt=0.0, forma="circulo",
                 contorno_rgb=None, contorno_pt=0.0, angulo=0.0):
        # forma: "circulo" | "cuadrado" | "cruz" | "equis" | "diamante"
        # contorno_pt == 0 -> el marcador se emite sin contorno
        # angulo: rotacion en grados (QGIS `angle`) -> IMarkerSymbol.Angle
        self.rgb = rgb
        self.size_pt = size_pt
        self.forma = forma
        self.contorno_rgb = contorno_rgb
        self.contorno_pt = contorno_pt
        self.angulo = angulo


class SimboloMarcadorCaracter(_Simbolo):
    """SimpleMarker de QGIS con forma que ArcMap no tiene como SimpleMarker
    (triangulo, estrella, pentagono...) -> CharacterMarkerSymbol con un glifo
    de la fuente ESRI Default Marker.

    `char_relleno` es el glifo relleno (color `rgb`). El borde, si lo hay, se
    emite como HALO del glifo (`contorno_rgb`, `contorno_pt`). `size_pt` ya es
    tamanyo de FUENTE (el parser lo calibra a la caja del glifo), no el
    tamanyo de QGIS.
    """

    def __init__(self, rgb=None, size_pt=0.0, char_relleno=0,
                 contorno_rgb=None, contorno_pt=0.0, angulo=0.0,
                 fuente=u"ESRI Default Marker"):
        self.rgb = rgb
        self.size_pt = size_pt
        self.char_relleno = char_relleno
        self.contorno_rgb = contorno_rgb
        self.contorno_pt = contorno_pt
        self.angulo = angulo
        self.fuente = fuente


class SimboloTramado(_Simbolo):
    """LinePatternFill de QGIS -> LineFillSymbol de ArcMap.

    `linea` es el SimboloLinea con el que se dibuja cada raya del tramado;
    `separacion_pt` es la distancia entre rayas y `contorno` el borde del
    poligono.
    """

    def __init__(self, angulo=45.0, separacion_pt=5.0, linea=None, contorno=None):
        self.angulo = angulo
        self.separacion_pt = separacion_pt
        self.linea = linea or SimboloLinea()
        self.contorno = contorno or Contorno(style="no")


class SimboloImagen(_Simbolo):
    """RasterFill de QGIS -> PictureFillSymbol de ArcMap.

    Rellena el poligono repitiendo una imagen en mosaico. `imagen_bytes` son los
    bytes de la imagen (QGIS la embebe en base64 dentro del .qgz); `formato` es
    su tipo ('png', 'bmp'...). El emisor la vuelca a un temporal y la carga con
    CreateFillSymbolFromFile. `ancho_pt` es el ancho con el que QGIS dibuja el
    mosaico (para escalar la imagen); `angulo` su rotacion.
    """

    def __init__(self, imagen_bytes, formato="png", ancho_pt=0.0, angulo=0.0,
                 contorno=None, color=None):
        self.imagen_bytes = imagen_bytes
        self.formato = formato
        self.ancho_pt = ancho_pt
        self.angulo = angulo
        self.contorno = contorno or Contorno(style="no")
        # Solo para un BMP de 1 bit (las tramas `dense` de QGIS): (r, g, b) de
        # los pixeles a 1; los pixeles a 0 (el fondo) salen TRANSPARENTES.
        # None = la imagen con sus propios colores (RasterFill).
        self.color = color


class SimboloRellenoMarcadores(_Simbolo):
    """Una rejilla de marcadores -> MarkerFillSymbol de ArcMap (esriMFSGrid).

    Un PointPatternFill de QGIS con filas o columnas desplazadas no cabe en
    una sola rejilla: el parser lo emite como un SimboloMultiCapa de 2 o 4 de
    estas, cada una con su separacion y su desfase (`desfase_*_pt`, el
    XOffset/YOffset de IFillProperties). `marcador` es un SimboloMarcador o
    SimboloMarcadorCaracter.
    """

    def __init__(self, marcador, sep_x_pt, sep_y_pt, desfase_x_pt=0.0,
                 desfase_y_pt=0.0, contorno=None):
        self.marcador = marcador
        self.sep_x_pt = sep_x_pt
        self.sep_y_pt = sep_y_pt
        self.desfase_x_pt = desfase_x_pt
        self.desfase_y_pt = desfase_y_pt
        self.contorno = contorno or Contorno(style="no")


class SimboloMultiCapa(_Simbolo):
    """Varias symbol-layers superpuestas -> MultiLayerFillSymbol de ArcMap.

    Es como QGIS dibuja Red Natura y los espacios protegidos: relleno hueco con
    borde + trama encima.

    `capas` va en ORDEN DE DIBUJO de QGIS: la primera es la de abajo y las
    siguientes se pintan encima.
    """

    def __init__(self, capas):
        self.capas = capas


class SimboloMultiCapaLinea(_Simbolo):
    """Linea con varias symbol-layers SimpleLine -> MultiLayerLineSymbol.

    Es el «casing» de carreteras y rios: una linea ancha oscura debajo y una
    fina clara encima. `capas` (SimboloLinea) va en ORDEN DE DIBUJO de QGIS:
    la primera es la de abajo.
    """

    def __init__(self, capas):
        self.capas = capas


class SimboloMultiCapaMarcador(_Simbolo):
    """Marcador con varias symbol-layers -> MultiLayerMarkerSymbol.

    `capas` (SimboloMarcador o SimboloMarcadorCaracter) va en ORDEN DE DIBUJO
    de QGIS: la primera es la de abajo.
    """

    def __init__(self, capas):
        self.capas = capas


class RendererSimple(object):
    """singleSymbol de QGIS -> SimpleRenderer de ArcMap."""

    def __init__(self, simbolo, label=u""):
        self.simbolo = simbolo
        self.label = label


class ClaseValor(object):
    """Una categoria de un renderer de valores unicos."""

    def __init__(self, valor, label, simbolo, variantes=None):
        self.valor = valor
        self.label = label
        self.simbolo = simbolo
        # Otros valores que ArcMap debe agrupar bajo esta clase (una sola
        # entrada de leyenda): los nulos de un valor compuesto de varios campos.
        self.variantes = variantes or []


class RendererValoresUnicos(object):
    """categorizedSymbol de QGIS -> UniqueValueRenderer de ArcMap.

    La categoria de QGIS sin valor (el "todos los demas") no es una clase mas:
    se traduce al simbolo por defecto del renderer de ArcMap.
    """

    def __init__(self, campos, clases, default_simbolo=None, default_label=u"",
                 separador=None):
        self.campos = campos
        self.clases = clases
        self.default_simbolo = default_simbolo
        self.default_label = default_label
        # FieldDelimiter de ArcMap cuando hay varios campos.
        self.separador = separador


class ClaseRango(object):
    """Un intervalo de un renderer graduado. Limites en unidades del campo."""

    def __init__(self, inferior, superior, label, simbolo):
        self.inferior = inferior
        self.superior = superior
        self.label = label
        self.simbolo = simbolo


class RendererGraduado(object):
    """graduatedSymbol de QGIS -> ClassBreaksRenderer de ArcMap.

    ArcMap no guarda el limite inferior de cada clase: guarda un corte por
    clase (su limite superior) mas un minimo global, y da por hecho que las
    clases son contiguas y ascendentes. El parser lo comprueba antes de emitir.
    """

    def __init__(self, campo, rangos):
        self.campo = campo
        self.rangos = rangos  # ordenados ascendentemente


class AjusteColor(object):
    """Brillo, contraste, gamma e invertir de una capa raster de QGIS.

    QGIS los aplica al color ya pintado de cada celda, asi que en un renderer
    de una banda equivalen a cambiar los colores de las clases o de la rampa.
    Medido el 2026-12-17 con un degradado de 256 grises en QGIS 3.44.15: la
    formula da el mismo valor en los 256 para nueve combinaciones."""

    def __init__(self, brillo=0, contraste=0, gamma=1.0, invertir=False):
        self.brillo = brillo          # -255..255
        self.contraste = contraste    # -100..100
        self.gamma = gamma
        self.invertir = invertir

    def aplicar(self, rgb):
        return tuple(self._canal(v) for v in rgb)

    def _canal(self, v):
        if self.brillo or self.contraste or self.gamma != 1.0:
            factor = ((self.contraste + 100) / 100.0) ** 2
            x = (((v / 255.0 - 0.5) * factor + 0.5) * 255 + self.brillo) / 255.0
            x = x ** (1.0 / self.gamma) if x > 0 else 0.0
            v = max(0, min(255, int(255 * x)))
        return 255 - v if self.invertir else v


class RendererRasterValoresUnicos(object):
    """paletted de QGIS -> RasterUniqueValueRenderer de ArcMap.

    A diferencia del vectorial, el renderer raster de ArcMap SI agrupa varios
    valores bajo una clase (Value[heading, clase, i]), pero QGIS declara un
    paletteEntry por valor, asi que aqui va una clase por valor.
    """

    #: Banda del raster que pinta (1 = la primera, como en QGIS). El parser
    #: la fija; el emisor apunta la capa a `<raster>\Band_N` si no es la 1.
    banda = 1
    #: Color (r, g, b) de las celdas sin dato; None = transparentes.
    color_nodata = None

    def __init__(self, campo, clases):
        self.campo = campo
        self.clases = clases  # ClaseValor


class ClaseCorteRaster(object):
    """Un tramo de un pseudocolor DISCRETE de QGIS.

    QGIS solo declara el TECHO de cada tramo (item value): el suelo es el techo
    del tramo anterior, y el del primero es el minimo del raster.
    """

    def __init__(self, superior, label, simbolo):
        self.superior = superior
        self.label = label
        self.simbolo = simbolo


class RendererRasterCortes(object):
    """singlebandpseudocolor DISCRETE -> RasterClassifyColorRampRenderer.

    GOTCHA que costo un bug en el motor original: este renderer NO tiene
    MinimumBreak (el vectorial si). Tiene ClassCount+1 cortes y **Break[0] es
    el minimo**; el techo de la clase i es Break[i+1]. Escribir los techos en
    Break[0..n-1] desplaza todas las clases una posicion.
    """

    #: Banda del raster que pinta (1 = la primera, como en QGIS). El parser
    #: la fija; el emisor apunta la capa a `<raster>\Band_N` si no es la 1.
    banda = 1
    #: Color (r, g, b) de las celdas sin dato; None = transparentes.
    color_nodata = None

    def __init__(self, clases):
        self.clases = clases  # ClaseCorteRaster, ascendentes


class ParadaColor(object):
    """Una parada de una rampa de color continua: valor -> color.

    En una rampa INTERPOLATED de QGIS cada <item> es una parada; el color de un
    valor intermedio se interpola linealmente entre las dos paradas vecinas.
    """

    def __init__(self, valor, rgb, label=u""):
        self.valor = valor
        self.rgb = rgb      # (r, g, b)
        self.label = label


class RendererRasterEstirado(object):
    """singlebandpseudocolor INTERPOLATED de QGIS -> RasterStretchColorRampRenderer.

    A diferencia del DISCRETE (clases con corte), aqui el color varia de forma
    continua entre `minimo` y `maximo`. ArcMap lo representa estirando una rampa
    de color multiparte (una IAlgorithmicColorRamp por cada tramo entre paradas
    consecutivas) sobre el rango [minimo, maximo].

    `minimo`/`maximo` son los de la clasificacion QGIS (classificationMin/Max),
    no necesariamente los del raster; el emisor fuerza ese rango para que el
    reparto de color coincida con QGIS.
    """

    #: Banda del raster que pinta (1 = la primera, como en QGIS). El parser
    #: la fija; el emisor apunta la capa a `<raster>\Band_N` si no es la 1.
    banda = 1
    #: Color (r, g, b) de las celdas sin dato; None = transparentes.
    color_nodata = None

    #: AjusteColor, que no es lineal y no cabe en las paradas: se aplica al
    #: construir la rampa. None = sin ajuste.
    ajuste = None

    def __init__(self, minimo, maximo, paradas):
        self.minimo = minimo
        self.maximo = maximo
        self.paradas = paradas  # ParadaColor, ascendentes por valor


class RendererRasterRGB(object):
    """multibandcolor de QGIS -> RasterRGBRenderer.

    `bandas`: (roja, verde, azul) numeradas desde 1 como en QGIS; None = sin
    esa banda. `alfa`: banda alfa o None. `estirado`: None (valores tal cual,
    NoEnhancement) o una lista de (minimo, maximo) por banda (estirado lineal
    entre esos valores, StretchToMinimumMaximum)."""

    color_nodata = None

    def __init__(self, bandas, alfa=None, estirado=None):
        self.bandas = bandas
        self.alfa = alfa
        self.estirado = estirado


class CapaEstilo(object):
    """Estilo completo de una capa: lo que el emisor convierte en un .lyr."""

    def __init__(self, nombre, renderer, defquery=None, datasource=None,
                 opacidad=1.0, avisos=None, escala_min=0.0, escala_max=0.0):
        self.nombre = nombre          # nombre visible de la capa
        self.renderer = renderer
        self.defquery = defquery      # definition query o None
        self.datasource = datasource  # ruta del dato tal como la declara QGIS (puede ser relativa)
        self.opacidad = opacidad      # 0.0-1.0 como en QGIS (1 = opaca)
        # Visibilidad por escala. Misma convencion que QGIS y que ArcMap: son
        # DENOMINADORES y 0 = sin limite. escala_min es el limite alejado
        # (denominador grande, QGIS `minScale` / ArcMap MinimumScale) y
        # escala_max el limite acercado (QGIS `maxScale` / ArcMap MaximumScale).
        self.escala_min = escala_min
        self.escala_max = escala_max
        # avisos: degradaciones conscientes (p.ej. symbol-layers descartados).
        # Nunca silenciosas: el llamador las imprime o las devuelve en su JSON.
        self.avisos = avisos if avisos is not None else []
        # Por que no se puede emitir (texto), si ya se sabe al leer el estilo;
        # el resto de capas del mismo estilo si se emiten. None = adelante.
        self.rechazo = None
        # Capa de servicio (WMS): ServicioWMS. Sin dato de fichero ni renderer.
        self.servicio = None
        # Niveles de simbolo de QGIS: cada simbolo lleva su `nivel`.
        self.niveles = False
        # Etiquetas: Etiquetado o None.
        self.etiquetado = None


class Etiquetado(object):
    """Etiquetado simple de QGIS -> LabelEngineLayerProperties de ArcMap
    (motor ESTANDAR: medido el 2026-09-25 que un .lyr asi se pinta igual en un
    mapa estandar y en uno Maplex; uno con propiedades Maplex no se pinta en
    uno estandar). Medidas en puntos, escalas como denominadores (0 = sin
    limite, escala_min = limite alejado)."""

    def __init__(self, expresion, fuente, tamano_pt, color, negrita=False,
                 cursiva=False, halo=None, escala_min=0.0, escala_max=0.0):
        self.expresion = expresion    # expresion VBScript de ArcMap: [A] & " " & [B]
        self.fuente = fuente
        self.tamano_pt = tamano_pt
        self.color = color            # (r, g, b)
        self.negrita = negrita
        self.cursiva = cursiva
        self.halo = halo              # (tamano_pt, (r, g, b)) o None
        self.escala_min = escala_min
        self.escala_max = escala_max


class ServicioWMS(object):
    """Capa WMS de QGIS -> WMSMapLayer de ArcMap. No tiene renderer: el estilo
    lo pone el servidor. Va en `CapaEstilo.servicio` y `renderer` queda None."""

    def __init__(self, url, capas, estilos=None, formato=None, crs=None):
        self.url = url
        self.capas = capas          # nombres WMS de `layers=`, en su orden
        self.estilos = estilos or []
        self.formato = formato
        self.crs = crs


class ServicioWMTS(object):
    """Capa WMTS de QGIS -> WMTSLayer de ArcMap. Como ServicioWMS: va en
    `CapaEstilo.servicio` y no tiene renderer."""

    def __init__(self, url, capa, matriz, estilo=None, formato=None):
        self.url = url
        self.capa = capa            # identificador de la capa (`layers=`)
        self.matriz = matriz        # TileMatrixSet (`tileMatrixSet=`)
        self.estilo = estilo
        self.formato = formato


class SimbologiaNoSoportada(Exception):
    """Variante de simbologia QGIS que el parser no sabe traducir.

    Regla del proyecto: ante esto se avisa y se salta la capa. Nunca se
    degrada en silencio.
    """
    pass
