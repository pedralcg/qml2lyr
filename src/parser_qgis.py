# -*- coding: utf-8 -*-
"""Parser de simbologia QGIS (.qml / .qgz) -> modelo intermedio.

Alcance: los cuatro renderers vectoriales (singleSymbol, categorizedSymbol,
graduatedSymbol, RuleRenderer) con simbolos fill (solido / hueco / tramado /
multicapa), line y marker; y los dos raster (paletted y pseudocolor DISCRETE).
Lo que no encaje lanza SimbologiaNoSoportada (avisar y saltar, nunca degradar
en silencio).

Los simbolos de relleno MULTICAPA (relleno hueco + trama superpuesta, como se
dibujan Red Natura y los espacios protegidos) van a MultiLayerFillSymbol.
Linea y marcador siguen aceptando una sola symbol-layer.

Soporta el formato moderno de QGIS 3.x (mapa de <Option>). Compatible py2.7.

Nota de nombre: NO llamarlo parser.py — colisiona con el modulo stdlib
`parser` de Python 2.7.
"""
import base64
import os
import re
import unicodedata
import struct
import zipfile
import xml.etree.ElementTree as ET

from modelo import (Contorno, SimboloRelleno, SimboloLinea, SimboloMarcador,
                    SimboloMarcadorCaracter, SimboloTramado, SimboloImagen, SimboloMultiCapa,
                    SimboloMultiCapaLinea, SimboloMultiCapaMarcador,
                    SimboloRellenoMarcadores,
                    RendererSimple,
                    ClaseValor, RendererValoresUnicos, ClaseRango,
                    RendererGraduado, RendererRasterValoresUnicos,
                    ClaseCorteRaster, RendererRasterCortes,
                    ParadaColor, RendererRasterEstirado,
                    RendererRasterRGB, AjusteColor, CapaEstilo,
                    ServicioWMS, ServicioWMTS, Etiquetado,
                    SimbologiaNoSoportada)

try:
    from urllib import unquote as _unquote_bytes  # py2.7 (el motor)

    def _unquote(texto):
        """Como el de py3: los %XX son bytes UTF-8. El de py2 sobre unicode
        los toma por latin-1 («Límites» -> «LÃ\xadmites», R-15)."""
        return _unquote_bytes(texto.encode("utf-8")).decode("utf-8",
                                                            "replace")
except ImportError:
    from urllib.parse import unquote as _unquote  # py3

_MM2PT = 2.834645669  # 1 mm = 2.834... puntos
_PX2PT = 0.75         # 1 px a 96 dpi = 72/96 pt

# Formas de SimpleMarker que ArcMap sabe representar tal cual
_FORMAS_MARCADOR = {"circle": "circulo", "square": "cuadrado", "cross": "cruz",
                    "cross2": "equis", "diamond": "diamante"}

# Formas que SimpleMarkerSymbol de ArcMap NO tiene y se dibujan con un glifo de
# la fuente ESRI Default Marker (esri_11.ttf, instalada con ArcGIS Desktop).
# forma QGIS -> (codigo del glifo relleno, factor de tamanyo, giro extra).
# Codigos leidos de una hoja de glifos y cajas medidas con QRawFont a em=1000
# (2026-09-24). El factor calibra el tamanyo: QGIS da el tamanyo de la FORMA y
# ArcMap el de la FUENTE, y el glifo ocupa solo ~2/3 del em. Es el lado mayor
# del glifo / em, salvo `equilateral_triangle`: QGIS lo dibuja mas pequenyo
# que su `size` (81 px frente a 94 del glifo a 0,615, render del verificador)
# y se corrige el factor. El giro extra (grados, sentido QGIS) alinea el glifo
# con la forma de QGIS: el hexagono de QGIS tiene un VERTICE arriba y el
# glifo 37 un LADO (visto por render, 2026-09-24).
_GLIFOS_MARCADOR = {
    "triangle": (35, 0.615, 0.0),
    "equilateral_triangle": (35, 0.714, 0.0),
    "pentagon": (36, 0.675, 0.0),
    "hexagon": (37, 0.679, 30.0),
    "octagon": (38, 0.680, 0.0),
    "star": (94, 0.572, 0.0),
}

# Estilos de trazo de QGIS con equivalente en esriSimpleLineStyle. Los nombres
# llevan espacios porque asi los escribe QGIS ("dash dot", no "dashdot").
_ESTILOS_LINEA = ("solid", "dash", "dot", "dash dot", "dash dot dot")

# Los discontinuos: ArcMap los dibuja CONTINUOS a partir de cierto grosor.
_ESTILOS_LINEA_DISCONTINUOS = ("dash", "dot", "dash dot", "dash dot dot")

# Ancho a partir del cual el patron de guiones de esriSimpleLineStyle deja de
# verse. Medido por render real (arcpy.mapping -> PNG, 2026-09-20): a 0,5 y 1 pt
# el patron se ve; a 2, 3 y 6 pt la linea sale continua en los tres estilos
# discontinuos probados.
_ANCHO_PT_TRAZO_CONTINUO = 2.0

# Ancho con el que se emite una linea o un contorno de ancho 0. QGIS los dibuja
# de 1 px de dispositivo (hairline); ArcMap no pinta un ancho 0, pero con uno
# minimo pinta 1 px. Medido por render a 96 y a 300 dpi (2026-12-16).
_ANCHO_PT_HAIRLINE = 0.01

# Patrones de relleno tramado de QGIS (Qt brush) que ArcMap sabe reproducir con
# esriSimpleFillStyle. El emisor los traduce al enum concreto.
_TRAMAS_RELLENO = ("horizontal", "vertical", "cross", "b_diagonal",
                   "f_diagonal", "diagonal_x")

# Tramas `denseN` de QGIS: son los pinceles Qt::DenseNPattern, un mapa de bits
# de 8x8 en PIXELES DE DISPOSITIVO (medido el 2026-10-10: a 96 y a 300 dpi el
# patron en pixeles es el mismo, asi que en papel QGIS lo afina). Leidos de
# Qt directamente y comparados con el render de QGIS 3.44.12: iguales salvo
# fase. Cobertura: 93,75 / 87,5 / 62,5 / 50 / 37,5 / 12,5 / 6,25 %.
_TRAMAS_DENSAS = {
    "dense1": ("11111111", "11011101", "11111111", "11111111",
               "11111111", "11011101", "11111111", "11111111"),
    "dense2": ("11101110", "11111111", "10111011", "11111111",
               "11101110", "11111111", "10111011", "11111111"),
    "dense3": ("10101010", "11011101", "10101010", "01110111",
               "10101010", "11011101", "10101010", "01110111"),
    "dense4": ("01010101", "10101010", "01010101", "10101010",
               "01010101", "10101010", "01010101", "10101010"),
    "dense5": ("01010101", "00100010", "01010101", "10001000",
               "01010101", "00100010", "01010101", "10001000"),
    "dense6": ("00010001", "00000000", "01000100", "00000000",
               "00010001", "00000000", "01000100", "00000000"),
    "dense7": ("00000000", "00100010", "00000000", "00000000",
               "00000000", "00100010", "00000000", "00000000"),
}


def _bmp_1bit(filas):
    """Filas de '0'/'1' -> bytes de un BMP de 1 bit (paleta 0 blanco, 1
    negro). El emisor pinta el 1 con el color del relleno y deja el 0
    transparente. Escrito a mano: el Python de ArcGIS no trae PIL."""
    ancho, alto = len(filas[0]), len(filas)
    por_fila = ((ancho + 31) // 32) * 4
    datos = b""
    for fila in reversed(filas):  # un BMP va de abajo arriba
        valor = int(fila, 2) << (por_fila * 8 - ancho)
        datos += b"".join(struct.pack(">B", (valor >> (8 * k)) & 0xFF)
                          for k in reversed(range(por_fila)))
    paleta = struct.pack("<8B", 255, 255, 255, 0, 0, 0, 0, 0)
    inicio = 14 + 40 + len(paleta)
    return (struct.pack("<2sIHHI", b"BM", inicio + len(datos), 0, 0, inicio)
            + struct.pack("<IiiHHIIiiII", 40, ancho, alto, 1, 1, 0,
                          len(datos), 3780, 3780, 2, 2)
            + paleta + datos)


def _bmp_trama_densa(estilo):
    """Tesela de 32x32 (el patron de 8x8 cuatro veces por lado): con 8x8 no
    se probo y 32x32 se midio por render."""
    return _bmp_1bit([f * 4 for f in _TRAMAS_DENSAS[estilo]] * 4)


# Como nombra IUniqueValueRenderer un NULL real al componer el valor.
# Verificado por render (2026-09-20) y con SymbolByFeature (2026-09-25): con
# "<Null>" la entidad nula recibe su simbolo; con "NULL", "" o "<null>" cae al
# simbolo por defecto. En valores de VARIOS campos cada nulo sale como "<Null>"
# dentro del valor compuesto ("1, <Null>").
_VALOR_NULO_ARCMAP = u"<Null>"


def _opciones(layer_elem):
    """Opciones directas de un <layer class=...> de un symbol-layer de QGIS.

    Dos serializaciones, misma informacion y MISMAS CLAVES (`color`,
    `outline_color`, `line_width`, `name`, `distance`...):

    - Moderna (QGIS 3.x): un mapa <Option type="Map"> con hijos <Option
      name= value=>.
    - Legada (<prop k= v=>): hijos directos del <layer>. La usan proyectos 2.x
      y bastantes 3.x guardados/migrados por cierto camino (F4bis, 2026-07-16:
      2 de 3 proyectos reales revisados venian asi). Antes esto reventaba
      con un KeyError crudo al pedir `opts['color']`; ahora se lee.

    GOTCHA (F2): en la forma moderna hay que leer SOLO el <Option type="Map">
    hijo directo, no todos los <Option> descendientes: dentro de
    <data_defined_properties> vive otro mapa con claves homonimas (`name`,
    `type`) y valores vacios que pisan las reales. Con `elem.iter("Option")` un
    SimpleMarker pierde su name="circle". Por el mismo motivo la rama legada usa
    `findall("prop")` (hijos DIRECTOS), no `.iter("prop")`: asi ignora los
    <prop> anidados en <data_defined_properties>.
    """
    mapa = None
    for hijo in layer_elem:
        if hijo.tag == "Option" and hijo.get("type") == "Map":
            mapa = hijo
            break
    if mapa is not None:
        opts = {}
        for opt in mapa:
            if opt.tag != "Option":
                continue
            name, value = opt.get("name"), opt.get("value")
            if name is not None and value is not None:
                opts[name] = value
        return opts
    # Fallback al formato legado <prop k= v=>.
    opts = {}
    for prop in layer_elem.findall("prop"):
        k, v = prop.get("k"), prop.get("v")
        if k is not None and v is not None:
            opts[k] = v
    return opts


def _rgb(valor, que=u"color"):
    """'125,139,143,255,rgb:...' -> ((125,139,143), alpha 0-255).

    Los cuatro primeros campos son siempre r,g,b,a en decimal; lo que sigue
    (rgb:... / hsv:...) es notacion redundante de QGIS y se ignora.

    Un color vacio o ilegible NO se inventa: QGIS lo decodifica a un QColor
    invalido (aparecen en estilos migrados de QGIS 2.x, donde la clave se
    llamaba `border_color`) y lo que Qt pinte con eso no es algo que se pueda
    deducir del XML. Se avisa y se salta la capa.
    """
    partes = (valor or u"").split(",")
    if len(partes) < 3:
        raise SimbologiaNoSoportada(
            u"%s vacio o ilegible (%r): estilo QGIS malformado, normalmente un "
            u"resto de migracion 2.x. Fijalo en QGIS y reexporta" % (que, valor))
    try:
        r, g, b = int(partes[0]), int(partes[1]), int(partes[2])
    except ValueError:
        raise SimbologiaNoSoportada(u"%s ilegible (%r)" % (que, valor))
    a = int(partes[3]) if len(partes) > 3 and partes[3].isdigit() else 255
    return (r, g, b), a


def _rgb_avisando(valor, que, avisos):
    """_rgb() para colores donde la transparencia parcial se pierde.

    ArcMap no tiene alfa por color en estos simbolos: solo opaco o nulo. Un
    alfa intermedio se descarta, pero avisando.
    """
    rgb, alpha = _rgb(valor, que)
    if alpha not in (0, 255):
        avisos.append(_aviso_alfa_opaco(que, alpha))
    return rgb


def _alfa(valor):
    """Alfa (0-255) de un color de QGIS; None si no se puede leer.

    Solo para DECIDIR si un elemento es invisible: un color ilegible no se
    resuelve aqui, lo rechaza despues `_rgb` con su mensaje.
    """
    try:
        return _rgb(valor, u"color")[1]
    except SimbologiaNoSoportada:
        return None


def _aviso_alfa_opaco(que, alpha):
    """Texto del aviso de alfa por simbolo que ArcMap no sabe reproducir.

    Esta redaccion existe porque la anterior ("ArcMap lo pinta opaco") se leia
    como una contradiccion: el 2026-09-21, en el QA de una capa con opacidad de
    CAPA al 50%, el aviso decia "opaco" y en ArcMap se veia translucida. Son
    dos transparencias distintas y el aviso tiene que distinguirlas: la de capa
    SI viaja (`transparencia_pct`), la de simbolo no. Y lo que se pierde de
    verdad no es "algo de transparencia", es la DIFERENCIA entre clases: dos
    clases con alfa 90 y 50 acaban igual de opacas bajo la misma capa.
    """
    return (u"%s con alfa %s/255 (%d%%): el SIMBOLO se emite opaco, ArcMap no "
            u"tiene alfa por simbolo. La transparencia de CAPA si viaja, pero "
            u"es unica para todas las clases"
            % (que, alpha, round(100.0 * int(alpha) / 255.0)))


def _a_puntos(valor, unidad, que, avisos):
    """Convierte una medida de QGIS a puntos respetando la unidad declarada.

    DECISION F2 (Pedro, 2026-07-15): se respeta la unidad. El motor original
    aplicaba el factor mm a todo, asi que una anchura declarada en Point salia
    2,83 veces mas gruesa en ArcMap que en QGIS.

    `Pixel` (estilos pensados para pantalla) se convierte a 96 dpi, 1 px =
    0,75 pt, y se avisa: en QGIS el tamanyo depende del dispositivo (en papel
    a 300 dpi sale menor) y en ArcMap es fijo en puntos. `avisos` es
    obligatorio para que ningun camino pueda convertir pixeles callando.
    Las unidades de mapa (`MapUnit`, `RenderMetersInMapUnits`) y `Inch` se
    siguen rechazando: una medida en unidades de mapa no tiene equivalente en
    un simbolo de .lyr.
    """
    v = float(valor)
    if unidad in ("MM", "Millimeter"):
        return v * _MM2PT
    if unidad in ("Point", "Points"):
        return v
    if unidad in ("Pixel", "Pixels"):
        avisos.append(
            u"%s en pixeles (%g px): se emite a 96 dpi como %.2f pt. En QGIS "
            u"el tamanyo depende del dispositivo (en papel a 300 dpi sale "
            u"menor); en ArcMap es fijo" % (que, v, v * _PX2PT))
        return v * _PX2PT
    raise SimbologiaNoSoportada(
        u"%s con unidad '%s' (solo MM, Point y Pixel)" % (que, unidad))


def _avisar_trazo_grueso(estilo, ancho_pt, que, avisos):
    """Aviso del trazo discontinuo que ArcMap engorda hasta hacerlo continuo.

    El patron de esriSimpleLineStyle esta definido en unidades de dispositivo y
    lo tapa el propio grosor de la pluma. Medido por render real el 2026-09-20
    (ver `_ANCHO_PT_TRAZO_CONTINUO`). No hay nada mejor que emitir con
    esriSLS*: se emite el estilo pedido y se avisa.
    """
    if estilo in _ESTILOS_LINEA_DISCONTINUOS \
            and ancho_pt >= _ANCHO_PT_TRAZO_CONTINUO:
        avisos.append(
            u"%s con trazo '%s' y ancho %.2f pt: medido en ArcMap, a partir de "
            u"%g pt el patron de guiones desaparece y la linea sale CONTINUA"
            % (que, estilo, ancho_pt, _ANCHO_PT_TRAZO_CONTINUO))


#: Ancho (pt) desde el que se notan el extremo y la union de una linea.
_ANCHO_PT_EXTREMOS = 2.0


def _extremos(linea, opts, clave_extremo):
    """Pone `extremo` y `union` a una linea o contorno si hacen falta.

    La linea simple de ArcMap es SIEMPRE redonda (medido por render el
    2026-12-17). No se toca si QGIS tambien la pinta redonda, si lleva lo que
    QGIS pone por defecto (square/bevel: estaria en casi todos los estilos, y
    la diferencia es la esquina), si es fina (no se nota) o si es discontinua
    (la cartografica de ArcMap necesitaria su propio patron)."""
    union = opts.get("joinstyle") or "bevel"
    if clave_extremo is None:
        # Contorno: es cerrado y no tiene extremos, solo cuenta la union.
        extremo = "round" if union == "round" else "square"
    else:
        extremo = opts.get(clave_extremo) or "square"
    if linea.style != "solid" or linea.width_pt < _ANCHO_PT_EXTREMOS \
            or (extremo, union) in (("square", "bevel"), ("round", "round")):
        return linea
    if extremo in ("flat", "square", "round") \
            and union in ("miter", "bevel", "round"):
        linea.extremo, linea.union = extremo, union
    return linea


def _ancho_de_trazo(ancho_pt):
    """Ancho 0 (1 px en QGIS) -> el minimo que ArcMap pinta de 1 px."""
    return ancho_pt if ancho_pt > 0 else _ANCHO_PT_HAIRLINE


def _es_offset_no_nulo(valor):
    """'0,0' / '0' / '' -> False; cualquier desplazamiento real -> True."""
    if valor in (None, u"", u"0"):
        return False
    for trozo in valor.split(","):
        try:
            if abs(float(trozo)) > 1e-9:
                return True
        except ValueError:
            # Un offset ilegible tampoco se puede trasladar: cuenta como aviso.
            return True
    return False


def _propiedades_data_defined(elem):
    """Nombres de las propiedades data-defined ACTIVAS de un <layer>/<symbol>.

    Formato real de QGIS 3.x (verificado contra saveNamedStyle):

        <data_defined_properties>
          <Option type="Map">
            <Option type="Map" name="properties">
              <Option type="Map" name="fillColor">
                <Option type="bool" name="active" value="true"/>
                ...

    Se mira solo el <data_defined_properties> hijo DIRECTO, por el mismo motivo
    que `_opciones`: si no, se cuelan los de los sub-simbolos.
    """
    activas = []
    for dd in elem.findall("data_defined_properties"):
        for mapa in dd.findall("Option"):
            for props in mapa.findall("Option"):
                if props.get("name") != "properties":
                    continue
                for prop in props.findall("Option"):
                    for campo in prop.findall("Option"):
                        if campo.get("name") == "active" \
                                and (campo.get("value") or u"").lower() == u"true":
                            activas.append(prop.get("name") or u"?")
    return activas


def _avisar_data_defined(elem, que, avisos):
    """Una propiedad data-defined activa cambia el simbolo entidad a entidad.

    ArcMap no tiene equivalente: el .lyr sale con el valor FIJO que el XML
    declara como respaldo, que puede no parecerse a lo que pinta QGIS.
    """
    activas = _propiedades_data_defined(elem)
    if activas:
        avisos.append(
            u"%s con propiedades data-defined activas (%s): ArcMap no las "
            u"reproduce, el simbolo sale con el valor fijo del estilo"
            % (que, u", ".join(activas)))


def _contorno_desde_opts(opts, avisos, prefijo="outline"):
    """Lee outline_color / outline_style / outline_width de un SimpleFill."""
    estilo = opts.get(prefijo + "_style", "solid")
    if estilo == "no":
        return Contorno(style="no")
    if estilo not in _ESTILOS_LINEA:
        raise SimbologiaNoSoportada(u"%s_style='%s'" % (prefijo, estilo))
    if _alfa(opts.get(prefijo + "_color")) == 0:
        # Contorno de color invisible: en QGIS no se ve. Es lo mismo que
        # outline_style="no" (hasta la v0.4.0 salia opaco y sin aviso).
        return Contorno(style="no")
    rgb = _rgb_avisando(opts[prefijo + "_color"], u"contorno", avisos)
    ancho = _ancho_de_trazo(_a_puntos(
        opts.get(prefijo + "_width", "0.26"),
        opts.get(prefijo + "_width_unit", "MM"), prefijo + "_width", avisos))
    _avisar_trazo_grueso(estilo, ancho, u"contorno", avisos)
    return _extremos(Contorno(rgb=rgb, width_pt=ancho, style=estilo), opts,
                     None)


def _linea_desde_opts(opts, avisos):
    """Lee un symbol-layer SimpleLine -> SimboloLinea."""
    estilo = opts.get("line_style", "solid")
    if opts.get("use_custom_dash") == "1":
        # QGIS IGNORA line_style cuando el guion personalizado esta activo y
        # dibuja el patron de `customdash`. Emitir el line_style (normalmente
        # "solid") daria una linea continua donde QGIS dibuja guiones.
        avisos.append(
            u"linea con guion personalizado activo (use_custom_dash=1, patron "
            u"'%s'): QGIS ignora line_style y dibuja ese patron; ArcMap no lo "
            u"reproduce y la linea sale con el estilo '%s'"
            % (opts.get("customdash") or u"?", estilo))
    if estilo == "no":
        return SimboloLinea(style="no")
    if estilo not in _ESTILOS_LINEA:
        raise SimbologiaNoSoportada(u"line_style='%s'" % estilo)
    if _alfa(opts.get("line_color")) == 0:
        # Linea de color invisible: igual que line_style="no".
        return SimboloLinea(style="no")
    rgb = _rgb_avisando(opts["line_color"], u"linea", avisos)
    ancho = _ancho_de_trazo(_a_puntos(
        opts.get("line_width", "0.26"), opts.get("line_width_unit", "MM"),
        "line_width", avisos))
    if _es_offset_no_nulo(opts.get("offset")):
        avisos.append(u"linea desplazada %s %s respecto al eje (offset): "
                      u"ArcMap la dibuja sobre el eje"
                      % (opts.get("offset"), opts.get("offset_unit") or u""))
    _avisar_trazo_grueso(estilo, ancho, u"linea", avisos)
    return _extremos(SimboloLinea(rgb=rgb, width_pt=ancho, style=estilo),
                     opts, "capstyle")


def _contorno_desde_linea(linea):
    """SimboloLinea -> Contorno (misma info, distinto rol)."""
    contorno = Contorno(rgb=linea.rgb, width_pt=linea.width_pt,
                        style=linea.style)
    contorno.extremo, contorno.union = linea.extremo, linea.union
    return contorno


def _relleno_simple(opts, avisos):
    """symbol-layer SimpleFill -> SimboloRelleno.

    Ademas de solido y hueco, QGIS admite rellenos TRAMADOS con los patrones de
    Qt (b_diagonal, f_diagonal, horizontal, vertical, cross, diagonal_x): ArcMap
    los reproduce con los estilos equivalentes de esriSimpleFillStyle, dibujando
    las lineas del patron con el color del relleno. El emisor hace el mapeo; el
    parser solo valida y deja el nombre de estilo de QGIS en el modelo.
    """
    estilo = opts.get("style", "solid")
    if _es_offset_no_nulo(opts.get("offset")):
        avisos.append(u"relleno desplazado %s %s respecto al poligono "
                      u"(offset): ArcMap lo dibuja sin desplazar"
                      % (opts.get("offset"), opts.get("offset_unit") or u""))
    if estilo in _TRAMAS_DENSAS:
        return _relleno_denso(estilo, opts, avisos)
    if estilo not in ("solid", "no") and estilo not in _TRAMAS_RELLENO:
        raise SimbologiaNoSoportada(u"fill style='%s'" % estilo)
    rgb = None
    if estilo == "solid":
        rgb, alpha = _rgb(opts["color"], u"relleno")
        # Relleno declarado solido pero totalmente transparente: en QGIS es la
        # forma habitual de dibujar solo el contorno.
        if alpha == 0:
            estilo, rgb = "no", None
        elif alpha != 255:
            avisos.append(_aviso_alfa_opaco(u"relleno", alpha))
    elif estilo in _TRAMAS_RELLENO:
        # El color del SimpleFill es el color de las lineas del tramado. Con
        # alfa 0 la trama no se ve: relleno hueco, como en _relleno_denso.
        if _alfa(opts.get("color")) == 0:
            estilo, rgb = "no", None
        else:
            rgb = _rgb_avisando(opts["color"], u"relleno tramado", avisos)
    return SimboloRelleno(rgb=rgb, style=estilo,
                          contorno=_contorno_desde_opts(opts, avisos))


def _relleno_denso(estilo, opts, avisos):
    """SimpleFill con trama `denseN` -> relleno de imagen con el MISMO mapa de
    bits de Qt, pintado del color del relleno y con el fondo transparente.

    Medido el 2026-10-10 contra QGIS 3.44.12: la cobertura coincide a 96 dpi
    (93,9 / 62,5 / 37,5 / 6,1 %) y a 300 dpi (94,3 / 62,7 / 37,3 / 5,6 %); a
    96 dpi el dibujo es el mismo pixel a pixel, y el fondo deja ver la capa de
    debajo. Se descarto la rejilla de marcadores que proponia el plan:
    ArcMap dibuja los cuadrados pequenyos con un numero impar de pixeles y la
    cobertura en pantalla va a saltos (14 / 39 / 76 / 100 %).

    Lo que no es igual, y se avisa: al exportar a mas resolucion QGIS afina el
    patron (es de pixeles de dispositivo) y ArcMap conserva el grano de
    pantalla. La cobertura, la misma.
    """
    contorno = _contorno_desde_opts(opts, avisos)
    rgb, alpha = _rgb(opts["color"], u"relleno de trama")
    if alpha == 0:
        # Trama de color invisible: en QGIS solo se ve el borde.
        return SimboloRelleno(rgb=None, style="no", contorno=contorno)
    if alpha != 255:
        avisos.append(_aviso_alfa_opaco(u"relleno de trama", alpha))
    avisos.append(
        u"trama '%s' de QGIS emitida como relleno de imagen con el mismo "
        u"patron de pixeles y el fondo transparente: misma cobertura y, en "
        u"pantalla, el mismo dibujo. Al exportar a mas resolucion QGIS afina "
        u"la trama y ArcMap conserva el grano de pantalla" % estilo)
    return SimboloImagen(imagen_bytes=_bmp_trama_densa(estilo), formato="bmp",
                         contorno=contorno, color=rgb)


def _tramado(layer_elem, avisos):
    """symbol-layer LinePatternFill -> SimboloTramado (LineFillSymbol).

    GOTCHA (F2): la raya del tramado NO son las opciones planas del layer
    (`color`, `line_width`, restos heredados que QGIS 3.x ya no usa) sino un
    <symbol type="line"> ANIDADO dentro del layer. Leer las planas da el color
    equivocado.
    """
    opts = _opciones(layer_elem)
    sub = layer_elem.find("symbol")
    if sub is None:
        raise SimbologiaNoSoportada(u"LinePatternFill sin sub-simbolo de linea")
    linea = _simbolo_desde_symbol(sub, avisos, anidado=True)
    if not isinstance(linea, SimboloLinea):
        raise SimbologiaNoSoportada(
            u"LinePatternFill con sub-simbolo %s" % type(linea).__name__)
    if linea.style == "no":
        # Raya invisible (alfa 0 o estilo "no"): QGIS no dibuja el tramado.
        avisos.append(u"tramado con la raya invisible (alfa 0 o sin estilo): "
                      u"se emite como relleno hueco")
        return SimboloRelleno(rgb=None, style="no", contorno=Contorno(style="no"))
    separacion = _a_puntos(opts.get("distance", "5"),
                           opts.get("distance_unit", "MM"), "distance", avisos)
    if _es_offset_no_nulo(opts.get("offset")):
        # ILineFillSymbol no tiene desplazamiento del patron: el tramado sale
        # pegado al origen. Hasta 2026-09-21 esto se perdia mudo; hay casos
        # reales con offset=1.5.
        avisos.append(u"tramado con offset %s: ArcMap no desplaza el patron "
                      u"de lineas y lo dibuja sin ese desplazamiento"
                      % opts.get("offset"))
    return SimboloTramado(angulo=float(opts.get("angle", "45")),
                          separacion_pt=separacion,
                          linea=linea,
                          contorno=Contorno(style="no"))


def _imagen_embebida(valor, avisos):
    """imageFile de un RasterFill -> (bytes, formato).

    QGIS embebe la imagen como 'base64:...' dentro del .qgz. Tambien admite una
    ruta a fichero, que aqui no se resuelve (dependeria de rutas del proyecto):
    en ese caso se avisa y se salta.
    """
    if valor and valor.startswith("base64:"):
        try:
            crudo = base64.b64decode(valor[7:])
        except Exception:
            raise SimbologiaNoSoportada(u"RasterFill con base64 ilegible")
        # Firma del formato (solo PNG en los proyectos reales; ArcMap 10.5
        # tambien carga BMP/GIF/JPG por si aparecen).
        if crudo[:8] == b"\x89PNG\r\n\x1a\n":
            formato = "png"
        elif crudo[:2] == b"BM":
            formato = "bmp"
        elif crudo[:3] == b"GIF":
            formato = "gif"
        elif crudo[:2] == b"\xff\xd8":
            formato = "jpg"
        else:
            raise SimbologiaNoSoportada(u"RasterFill con formato de imagen "
                                        u"desconocido")
        return crudo, formato
    raise SimbologiaNoSoportada(
        u"RasterFill con imagen por ruta (no embebida): fijala como embebida "
        u"en QGIS o reexporta")


def _relleno_imagen(layer_elem, avisos):
    """symbol-layer RasterFill -> SimboloImagen (PictureFillSymbol)."""
    opts = _opciones(layer_elem)
    imagen, formato = _imagen_embebida(opts.get("imageFile"), avisos)
    ancho = _a_puntos(opts.get("width", "0"),
                      opts.get("width_unit", "Point"), "width", avisos) \
        if opts.get("width") else 0.0
    alpha = opts.get("alpha")
    if alpha is not None and abs(float(alpha) - 1.0) > 1e-6:
        avisos.append(u"RasterFill con opacidad %s en QGIS: ArcMap tesela la "
                      u"imagen tal cual" % alpha)
    avisos.append(u"RasterFill emitido como relleno con imagen (PictureFill): "
                  u"la transparencia del PNG y el tamanyo exacto del mosaico "
                  u"pueden diferir de QGIS; requiere QA visual en ArcMap")
    return SimboloImagen(imagen_bytes=imagen, formato=formato, ancho_pt=ancho,
                         angulo=float(opts.get("angle", "0") or 0),
                         contorno=Contorno(style="no"))


def _rejillas_de_puntos(dx, dy, disp_x, disp_y):
    """Patron de QGIS -> rejillas (sep_x, sep_y, desfase_x, desfase_y) de
    ArcMap cuya union es el mismo conjunto de puntos.

    Medido en QGIS 3.44.12 (2026-10-10, centros de marcador sobre un render
    a 96 dpi): el punto (i, j) cae en x = i*dx + disp_x*[j impar],
    y = j*dy + disp_y*[i impar]. Una rejilla de ArcMap solo es una red
    rectangular, asi que con desplazamiento se parte por paridad de fila
    y/o columna: 2 rejillas con un desplazamiento, 4 con los dos.

    El SIGNO de cada eje no importa: la red con +d y con -d es la misma
    trasladada (cambiar j por j+1), y lo mismo al reflejarla. Por eso el
    sentido de los ejes de ArcMap no puede estropear el patron, solo su fase.
    """
    hay_x, hay_y = abs(disp_x) > 1e-9, abs(disp_y) > 1e-9
    if not hay_x and not hay_y:
        return [(dx, dy, 0.0, 0.0)]
    if not hay_y:
        return [(dx, 2 * dy, 0.0, 0.0), (dx, 2 * dy, disp_x % dx, dy)]
    if not hay_x:
        return [(2 * dx, dy, 0.0, 0.0), (2 * dx, dy, dx, disp_y % dy)]
    return [(2 * dx, 2 * dy, (a * dx + b * disp_x) % (2 * dx),
             (b * dy + a * disp_y) % (2 * dy))
            for a in (0, 1) for b in (0, 1)]


def _relleno_puntos(layer_elem, avisos):
    """symbol-layer PointPatternFill -> rejilla(s) de MarkerFillSymbol.

    Viajan el marcador, la separacion y el desplazamiento de filas y
    columnas (exacto, ver `_rejillas_de_puntos`). No viajan, y se avisa: el
    desplazamiento aleatorio, el giro del patron y los modos de recorte que no
    son el de por defecto. El ORIGEN del patron tampoco: QGIS lo ancla a cada
    entidad y ArcMap al mapa, asi que los puntos pueden salir corridos (el
    dibujo es el mismo).
    """
    opts = _opciones(layer_elem)
    sub = layer_elem.find("symbol")
    if sub is None:
        raise SimbologiaNoSoportada(u"PointPatternFill sin sub-simbolo")
    marcador = _simbolo_desde_symbol(sub, avisos, anidado=True)
    if not isinstance(marcador, (SimboloMarcador, SimboloMarcadorCaracter)):
        raise SimbologiaNoSoportada(
            u"PointPatternFill con sub-simbolo %s" % type(marcador).__name__)
    for capa_marcador in sub.findall("layer"):
        if _es_offset_no_nulo(_opciones(capa_marcador).get("offset")):
            # Medido por render (QGIS 3.44.12, 2026-11-27, capa real «Red de
            # Corredores»): dentro de un relleno de puntos QGIS dibuja el
            # patron como un mosaico y RECORTA en su borde el marcador
            # desplazado: salen trozos («rayitas») en vez de puntos. No es
            # el desplazamiento de filas/columnas: ese casa con ArcMap.
            avisos.append(
                u"relleno de puntos con el marcador desplazado (offset): QGIS "
                u"lo recorta en el borde de su mosaico y dibuja trozos del "
                u"marcador; ArcMap dibuja los puntos enteros, y el dibujo NO "
                u"se parece. Quita el offset del marcador en QGIS")
            break

    def medida(clave, defecto):
        return _a_puntos(opts.get(clave) or defecto,
                         opts.get(clave + "_unit") or "MM", clave, avisos)
    dx, dy = medida("distance_x", "3"), medida("distance_y", "3")
    if dx <= 0 or dy <= 0:
        raise SimbologiaNoSoportada(
            u"PointPatternFill con distancia no positiva (%g x %g pt)"
            % (dx, dy))
    rejillas = _rejillas_de_puntos(dx, dy, medida("displacement_x", "0"),
                                   medida("displacement_y", "0"))

    for clave in ("random_deviation_x", "random_deviation_y"):
        if _es_offset_no_nulo(opts.get(clave)):
            avisos.append(u"relleno de puntos con desviacion aleatoria (%s=%s): "
                          u"ArcMap pone los puntos en rejilla exacta"
                          % (clave, opts.get(clave)))
    if _es_offset_no_nulo(opts.get("angle")):
        avisos.append(u"relleno de puntos girado %s grados: el patron sale sin "
                      u"girar" % opts.get("angle"))
    if (opts.get("clip_mode") or u"shape") != u"shape":
        avisos.append(u"relleno de puntos con recorte '%s': ArcMap recorta los "
                      u"marcadores por el borde del poligono"
                      % opts.get("clip_mode"))
    if _es_offset_no_nulo(opts.get("offset_x")) or \
            _es_offset_no_nulo(opts.get("offset_y")):
        avisos.append(u"relleno de puntos con offset %s, %s: no se traslada "
                      u"(ArcMap ancla el patron al mapa y QGIS a cada "
                      u"entidad); el dibujo es el mismo, corrido"
                      % (opts.get("offset_x"), opts.get("offset_y")))
    if len(rejillas) > 1:
        avisos.append(u"relleno de puntos con filas o columnas desplazadas: se "
                      u"emite como %d rejillas superpuestas de ArcMap"
                      % len(rejillas))

    grids = [SimboloRellenoMarcadores(marcador, sx, sy, ox, oy)
             for sx, sy, ox, oy in rejillas]
    return grids[0] if len(grids) == 1 else SimboloMultiCapa(grids)


def _capa_de_relleno(layer_elem, avisos):
    """UNA symbol-layer de un <symbol type="fill"> -> simbolo del modelo.

    Formas vistas en proyectos reales:
      - SimpleFill       -> relleno solido o hueco
      - SimpleLine       -> relleno hueco cuyo contorno es esa linea
                            (asi dibuja QGIS un poligono "solo borde")
      - LinePatternFill  -> tramado
      - RasterFill       -> relleno con imagen en mosaico
      - PointPatternFill -> rejilla(s) de marcadores
    """
    clase = layer_elem.get("class")

    if clase == "SimpleFill":
        return _relleno_simple(_opciones(layer_elem), avisos)

    if clase == "SimpleLine":
        linea = _linea_desde_opts(_opciones(layer_elem), avisos)
        return SimboloRelleno(rgb=None, style="no",
                              contorno=_contorno_desde_linea(linea))

    if clase == "LinePatternFill":
        return _tramado(layer_elem, avisos)

    if clase == "RasterFill":
        return _relleno_imagen(layer_elem, avisos)

    if clase == "PointPatternFill":
        return _relleno_puntos(layer_elem, avisos)

    raise SimbologiaNoSoportada(u"symbol-layer class='%s' en un fill" % clase)


def _con_pasada(simbolo, layer_elem):
    """Anota la pasada (`pass`) de una symbol-layer en su simbolo y, si sale
    en varias capas (relleno de puntos), en todas."""
    pasada = int(layer_elem.get("pass") or 0)
    for s in [simbolo] + list(getattr(simbolo, "capas", ())):
        s.pasada = pasada
    return simbolo


def _simbolo_fill(layers, avisos):
    """<symbol type="fill"> -> simbolo del modelo.

    Varias symbol-layers superpuestas (relleno hueco + trama = Red Natura, ENP)
    se traducen a un simbolo multicapa; ArcMap lo representa con
    MultiLayerFillSymbol. Una sola capa se emite plana, sin envoltorio.

    Una symbol-layer que ya sale multicapa (el relleno de puntos con filas
    desplazadas son varias rejillas) se APLANA en el multicapa del simbolo:
    sus capas van seguidas, en el sitio que ocupaba ella en el orden de QGIS.
    """
    if len(layers) == 1:
        return _con_pasada(_capa_de_relleno(layers[0], avisos), layers[0])
    capas = []
    for l in layers:
        simbolo = _con_pasada(_capa_de_relleno(l, avisos), l)
        if isinstance(simbolo, SimboloMultiCapa):
            capas.extend(simbolo.capas)
        else:
            capas.append(simbolo)
    return SimboloMultiCapa(capas)


def _simbolo_desde_symbol(symbol_elem, avisos, anidado=False):
    """<symbol> -> simbolo del modelo, con su opacidad (`alpha`) en
    `simbolo.opacidad`.

    La opacidad de un simbolo de CLASE se resuelve despues, al ver todas las
    clases de la capa (`_opacidad_de_simbolos`). La de un sub-simbolo
    (`anidado`: la raya de un tramado, el marcador de un relleno de puntos)
    no tiene adonde ir en ArcMap y se avisa aqui.
    """
    opacidad = float(symbol_elem.get("alpha") or 1.0)
    if anidado and abs(opacidad - 1.0) > 1e-6:
        avisos.append(
            u"sub-simbolo %s con opacidad %g dentro de otro simbolo: ArcMap "
            u"no tiene opacidad por simbolo y lo pinta OPACO"
            % (symbol_elem.get("type"), opacidad))
    simbolo = _simbolo_sin_opacidad(symbol_elem, avisos)
    if not anidado:
        simbolo.opacidad = opacidad
    return simbolo


def _simbolo_sin_opacidad(symbol_elem, avisos):
    tipo = symbol_elem.get("type")
    layers = symbol_elem.findall("layer")
    if not layers:
        raise SimbologiaNoSoportada(u"symbol type='%s' sin symbol-layers" % tipo)

    # QGIS no dibuja los symbol-layers desactivados; el .lyr tampoco debe.
    apagados = [l for l in layers if l.get("enabled") == "0"]
    if apagados:
        avisos.append(u"%d symbol-layer(s) desactivados en QGIS: no se emiten"
                      % len(apagados))
        layers = [l for l in layers if l.get("enabled") != "0"]
        if not layers:
            raise SimbologiaNoSoportada(
                u"symbol type='%s' con todos los symbol-layers desactivados" % tipo)

    # Propiedades data-defined: ni el simbolo ni sus symbol-layers pueden
    # trasladarlas a ArcMap, pero el usuario tiene que enterarse.
    _avisar_data_defined(symbol_elem, u"simbolo '%s'" % tipo, avisos)
    for l in layers:
        _avisar_data_defined(l, u"symbol-layer %s" % l.get("class"), avisos)

    if tipo == "fill":
        return _simbolo_fill(layers, avisos)

    if tipo == "line":
        no_simples = [l.get("class") for l in layers
                      if l.get("class") != "SimpleLine"]
        if no_simples:
            # MarkerLine, HashLine, ArrowLine... no tienen traduccion
            # verificada (docs/limitaciones.md).
            raise SimbologiaNoSoportada(
                u"linea con symbol-layers %s (solo SimpleLine, una o varias)"
                % ", ".join(no_simples))
        lineas = [_con_pasada(_linea_desde_opts(_opciones(l), avisos), l)
                  for l in layers]
        if len(lineas) == 1:
            return lineas[0]
        # Casing de carreteras y rios: varias SimpleLine superpuestas, en el
        # orden de dibujo de QGIS (la primera, abajo).
        return SimboloMultiCapaLinea(lineas)

    if tipo == "marker":
        no_simples = [l.get("class") for l in layers
                      if l.get("class") != "SimpleMarker"]
        if no_simples:
            raise SimbologiaNoSoportada(
                u"marcador con symbol-layers %s (solo SimpleMarker, uno o "
                u"varios)" % ", ".join(no_simples))
        marcadores = [_con_pasada(_marcador_desde_opts(_opciones(l), avisos),
                                  l) for l in layers]
        if len(marcadores) == 1:
            return marcadores[0]
        for m in marcadores:
            if isinstance(m, SimboloMarcadorCaracter) and m.contorno_rgb:
                # El borde del glifo es un HALO del multicapa que lo envuelve
                # (emisor); dentro de otro multicapa no hay donde ponerlo.
                avisos.append(u"glifo con borde dentro de un marcador "
                              u"multicapa: el borde (halo) no se emite")
                m.contorno_rgb, m.contorno_pt = None, 0.0
        return SimboloMultiCapaMarcador(marcadores)

    raise SimbologiaNoSoportada(u"symbol type='%s'" % tipo)


def _colores_de_cruz(opts, ancho, avisos):
    """`cross` y `cross2` -> (rgb, contorno_rgb, contorno_pt).

    QGIS los pinta SOLO con el trazo: el color de relleno no sale (R-12). En
    ArcMap la cruz es una linea de 1 px de `Color` y su contorno la engorda
    por los dos lados, asi que el grosor del trazo sale con un contorno del
    mismo color y la MITAD del ancho; con ancho 0 (1 px en QGIS), sin
    contorno. Medido a 300 dpi el 2026-12-16 con 0 / 0,2 / 0,4 / 0,8 mm:
    1 / 3 / 5 / 9 px en QGIS 3.44.15 y 1 / 2 / 4 / 10 en ArcMap."""
    if opts.get("outline_style", "solid") == "no" \
            or _alfa(opts.get("outline_color")) == 0:
        return None, None, 0.0  # sin trazo no se ve nada, tampoco en QGIS
    rgb = _rgb_avisando(opts["outline_color"], u"trazo del marcador", avisos)
    if ancho <= 0:
        return rgb, None, 0.0
    return rgb, rgb, ancho / 2.0


def _marcador_desde_opts(opts, avisos):
    """Lee un symbol-layer SimpleMarker -> SimboloMarcador o, si la forma solo
    existe como glifo en ArcMap, SimboloMarcadorCaracter."""
    forma = opts.get("name", "circle")
    if forma not in _FORMAS_MARCADOR and forma not in _GLIFOS_MARCADOR:
        # ArcMap solo tiene 5 formas en SimpleMarkerSymbol (circulo,
        # cuadrado, cruz, equis, diamante). Unas pocas mas se dibujan con
        # un glifo de ESRI Default Marker (_GLIFOS_MARCADOR). El resto
        # (arrow, half_square, heart...) no tiene glifo verificado: no se
        # inventa.
        raise SimbologiaNoSoportada(
            u"marcador de forma '%s': ArcMap solo tiene circle, square, "
            u"cross, cross2 y diamond, y por glifo %s. Cambia la forma en "
            u"QGIS o edita el simbolo en ArcMap"
            % (forma, u", ".join(sorted(_GLIFOS_MARCADOR))))
    # Relleno de color invisible: ArcMap dibuja solo el borde (NullColor).
    es_cruz = forma in ("cross", "cross2")
    if es_cruz or _alfa(opts.get("color")) == 0:
        rgb = None
    else:
        rgb = _rgb_avisando(opts["color"], u"marcador", avisos)
    tam = _a_puntos(opts.get("size", "2"), opts.get("size_unit", "MM"),
                    "size", avisos)
    ancho_contorno = _a_puntos(opts.get("outline_width", "0"),
                               opts.get("outline_width_unit", "MM"),
                               "outline_width", avisos)
    contorno_rgb = None
    if es_cruz:
        rgb, contorno_rgb, ancho_contorno = _colores_de_cruz(
            opts, ancho_contorno, avisos)
    elif ancho_contorno > 0 and opts.get("outline_style", "solid") != "no" \
            and _alfa(opts.get("outline_color")) == 0:
        # Borde invisible: sin borde, fiel a QGIS y sin aviso.
        ancho_contorno = 0.0
    elif ancho_contorno > 0 and opts.get("outline_style", "solid") != "no":
        contorno_rgb = _rgb_avisando(opts["outline_color"],
                                     u"contorno del marcador", avisos)
    else:
        if ancho_contorno == 0 and opts.get("outline_style", "solid") != "no":
            # DECISION (2026-09-20): QGIS dibuja el borde de ancho 0 como
            # hairline (pluma cosmetica de 1 px); ArcMap no tiene hairline
            # y un OutlineSize minimo inventado engordaria el simbolo a
            # cualquier escala de impresion. Se emite SIN borde y se avisa.
            avisos.append(
                u"borde del marcador con ancho 0 y estilo '%s': QGIS lo "
                u"dibuja como linea fina de 1 px (hairline) y el .lyr sale "
                u"SIN borde; ponle un ancho explicito en QGIS si lo quieres"
                % opts.get("outline_style", "solid"))
        ancho_contorno = 0.0
    if ancho_contorno > 0 and opts.get("outline_style", "solid") != "solid":
        avisos.append(u"marcador con el borde '%s': ArcMap lo dibuja continuo"
                      % opts.get("outline_style"))
    if _es_offset_no_nulo(opts.get("offset")):
        avisos.append(u"marcador desplazado %s %s respecto al punto "
                      u"(offset): ArcMap lo dibuja centrado"
                      % (opts.get("offset"), opts.get("offset_unit") or u""))
    angulo = float(opts.get("angle", "0") or 0)
    if forma in _GLIFOS_MARCADOR:
        codigo, lado, giro_extra = _GLIFOS_MARCADOR[forma]
        avisos.append(
            u"marcador '%s' dibujado con un glifo de la fuente ESRI Default "
            u"Marker: tamanyo aproximado%s"
            % (forma, u", y el borde sale como halo por fuera de la forma"
                      if contorno_rgb else u""))
        return SimboloMarcadorCaracter(
            rgb=rgb, size_pt=tam / lado, char_relleno=codigo,
            contorno_rgb=contorno_rgb, contorno_pt=ancho_contorno,
            angulo=(angulo + giro_extra) % 360.0)
    return SimboloMarcador(rgb=rgb, size_pt=tam, forma=_FORMAS_MARCADOR[forma],
                           contorno_rgb=contorno_rgb, contorno_pt=ancho_contorno,
                           angulo=angulo)


def _simbolos_por_nombre(rend_elem, avisos, solo=None):
    """<symbols> -> {name: simbolo}. Los que no se sepan traducir revientan.

    `solo`: nombres de simbolo que de verdad se van a emitir. Los demas NO se
    parsean: un simbolo no soportado en una regla desmarcada tumbaba la capa
    entera por algo que QGIS no dibuja y el .lyr no iba a llevar (2026-09-24).
    """
    fuera = {}
    symbols = rend_elem.find("symbols")
    if symbols is None:
        raise SimbologiaNoSoportada(u"renderer sin <symbols>")
    for s in symbols.findall("symbol"):
        if solo is not None and s.get("name") not in solo:
            continue
        fuera[s.get("name")] = _simbolo_desde_symbol(s, avisos)
    return fuera


# Nombre de campo aceptable: empieza por letra (UNICODE, no solo A-Z) o '_' y
# sigue con letras, digitos o '_'. Con el patron ASCII anterior, un campo
# legitimo como 'Año' o 'Señal' se rechazaba con el mensaje "categorizado por
# expresion", que mandaba a buscar una expresion inexistente.
_RE_CAMPO = re.compile(u"^[^\\W\\d]\\w*$", re.UNICODE)


def _campo(attr, que=u"renderer"):
    """attr del renderer -> nombre de campo.

    QGIS entrecomilla el campo unas veces si y otras no ('Infraestru' vs
    '"SubtipoRie"'). `que` solo sirve para que el mensaje de error nombre el
    renderer real (categorizado, graduado...) en vez de uno fijo.
    """
    attr = attr or u""
    if isinstance(attr, bytes):
        # ElementTree de py2.7 devuelve str cuando el valor es ASCII puro.
        attr = attr.decode("utf-8")
    attr = attr.strip()
    if len(attr) >= 2 and attr[0] == u'"' and attr[-1] == u'"':
        attr = attr[1:-1]
    if not attr:
        raise SimbologiaNoSoportada(u"%s sin campo de clasificacion" % que)
    if not _RE_CAMPO.match(attr):
        # Un attr que no es un nombre de campo es una expresion: fuera del MVP.
        raise SimbologiaNoSoportada(
            u"%s clasificado por la expresion '%s' y no por un campo: fuera "
            u"del alcance (ArcMap no evalua expresiones de QGIS)" % (que, attr))
    return attr


#: Campos que ArcMap admite en un valor unico compuesto y que se traducen.
_MAX_CAMPOS_MULTI = 3


def _partir_nivel_superior(texto, sep):
    """Parte `texto` por `sep` fuera de comillas ('..' y "..") y parentesis."""
    trozos, actual, prof, comilla, i = [], [], 0, None, 0
    while i < len(texto):
        c = texto[i]
        if comilla:
            actual.append(c)
            if c == comilla:
                # '' y "" dentro de una cadena son la comilla escapada.
                if texto[i + 1:i + 2] == comilla:
                    actual.append(comilla)
                    i += 1
                else:
                    comilla = None
        elif c in u"'\"":
            comilla = c
            actual.append(c)
        elif c == u"(":
            prof += 1
            actual.append(c)
        elif c == u")":
            prof -= 1
            actual.append(c)
        elif prof == 0 and texto.startswith(sep, i):
            trozos.append(u"".join(actual).strip())
            actual = []
            i += len(sep)
            continue
        else:
            actual.append(c)
        i += 1
    trozos.append(u"".join(actual).strip())
    return trozos


_RE_LITERAL = re.compile(u"^'((?:[^']|'')*)'$")
_RE_COALESCE = re.compile(u"^coalesce\\s*\\((.*)\\)$", re.IGNORECASE)


def _termino_concat(termino):
    """Un termino de la concatenacion -> ('campo', nombre, nulo_vacio) o
    ('literal', texto, None); None si no es ninguno de los dos."""
    m = _RE_LITERAL.match(termino)
    if m:
        return (u"literal", m.group(1).replace(u"''", u"'"), None)
    m = _RE_COALESCE.match(termino)
    if m:
        args = _partir_nivel_superior(m.group(1), u",")
        if len(args) == 2 and args[1] == u"''":
            campo = _termino_concat(args[0])
            if campo and campo[0] == u"campo":
                return (u"campo", campo[1], True)
        return None
    try:
        return (u"campo", _campo(termino), False)
    except SimbologiaNoSoportada:
        return None


def _expresion_multicampo(attr):
    """Categorizado por `concat(A, 'sep', B[, 'sep', C])` o `A || 'sep' || B`
    -> (campos, separador, nulo_vacio por campo); None si no es ese patron.

    Es el equivalente de un UniqueValueRenderer de ArcMap de 2-3 campos con
    FieldDelimiter. Solo campos (o `coalesce(campo, '')`) alternando con UN
    MISMO separador literal no vacio; cualquier otra cosa sigue siendo una
    expresion que ArcMap no sabe evaluar.

    `nulo_vacio[i]` dice si QGIS convierte el nulo del campo i en '' dentro
    del valor: siempre con concat() (convierte los NULL en cadena vacia) y con
    coalesce(campo, ''). Con `||` sin coalesce, un nulo anula el valor entero
    y la entidad cae en "todos los demas" (medido en QGIS 3.44.12)."""
    attr = (attr or u"").strip()
    if isinstance(attr, bytes):
        attr = attr.decode("utf-8")
    m = re.match(u"^concat\\s*\\((.*)\\)$", attr, re.IGNORECASE | re.DOTALL)
    if m:
        terminos, con_concat = _partir_nivel_superior(m.group(1), u","), True
    else:
        terminos, con_concat = _partir_nivel_superior(attr, u"||"), False
    if len(terminos) < 3 or len(terminos) % 2 == 0:
        return None
    analizados = [_termino_concat(t) for t in terminos]
    if None in analizados:
        return None
    campos = analizados[0::2]
    seps = analizados[1::2]
    if any(t[0] != u"campo" for t in campos) or \
            any(t[0] != u"literal" for t in seps):
        return None
    separadores = set(t[1] for t in seps)
    if len(separadores) != 1 or not seps[0][1] or \
            len(campos) > _MAX_CAMPOS_MULTI:
        return None
    return ([t[1] for t in campos], seps[0][1],
            [con_concat or t[2] for t in campos])


def _variantes_nulas(valor, separador, nulo_vacio):
    """Valores con los que ArcMap compone lo que QGIS ve como `valor`.

    QGIS convierte el nulo en '' (concat / coalesce), y ArcMap no: medido con
    SymbolByFeature el 2026-09-25, un componente nulo sale "<Null>" en una
    geodatabase y un texto vacio de shapefile sale ' ' (un espacio). Cada
    componente vacio de un campo con `nulo_vacio` genera esas dos variantes.
    Si el valor no se parte en tantos trozos como campos (un campo con el
    separador dentro), no se generan: no se sabe que trozo es cual."""
    partes = valor.split(separador)
    if len(partes) != len(nulo_vacio):
        return []
    opciones = []
    for parte, nv in zip(partes, nulo_vacio):
        if parte == u"" and nv:
            opciones.append([u"", _VALOR_NULO_ARCMAP, u" "])
        else:
            opciones.append([parte])
    combinados = [u""]
    for i, alternativas in enumerate(opciones):
        combinados = [c + (separador if i else u"") + a
                      for c in combinados for a in alternativas]
    return [c for c in combinados if c != valor]


def _simbolos_visibles(contenedor, etiqueta):
    """Nombres de simbolo de las clases que QGIS SI dibuja (render != false)."""
    return set(e.get("symbol") for e in contenedor.findall(etiqueta)
               if e.get("render") != "false")


def _simbolo_invisible(tipo):
    """Simbolo que ArcMap no dibuja, del tipo de geometria del `<symbol>`."""
    if tipo == "line":
        return SimboloLinea(rgb=None, style="no")
    if tipo == "marker":
        # Tamanyo 0 lo rechaza ArcObjects (E_INVALIDARG); con color nulo y sin
        # borde, 1 pt no pinta nada.
        return SimboloMarcador(rgb=None, size_pt=1.0)
    return _simbolo_nulo()


def _categorias_ocultas(ocultas, rend_elem, hay_resto, avisos):
    """Categorias desmarcadas (render="false") -> clases que no se dibujan.

    Sin «todos los demas» basta con no emitirlas: ArcMap tampoco dibuja un
    valor sin clase. CON el, ArcMap las mandaba al simbolo por defecto y las
    pintaba, y QGIS no (medido 2026-12-09: `willRenderFeature` False en QGIS,
    `SymbolByFeature` el del resto en ArcMap; R-03). Entonces van como clase
    con simbolo nulo, igual que el raster paletado. Su simbolo no se parsea
    (uno no soportado tumbaria la capa): basta su tipo, del `<symbol>`."""
    if not ocultas:
        return []
    tipos = {}
    symbols = rend_elem.find("symbols")
    if symbols is not None:
        tipos = dict((s.get("name"), s.get("type"))
                     for s in symbols.findall("symbol"))
    clases = []
    for cat in ocultas:
        label = cat.get("label") or u""
        valores = [v.get("value") for v in cat.findall("val")] \
            or [cat.get("value")]
        nombre = label or u", ".join(v or u"" for v in valores)
        es_resto = cat.get("type") == "NULL" or valores == [None] \
            or valores == [u""]
        if not hay_resto or es_resto:
            avisos.append(u"categoria '%s' oculta en QGIS: no se emite (ArcMap "
                          u"tampoco la dibuja)" % nombre)
            continue
        for valor in valores:
            clases.append(ClaseValor(
                valor=valor, label=label,
                simbolo=_simbolo_invisible(tipos.get(cat.get("symbol")))))
        avisos.append(u"categoria '%s' oculta en QGIS: se emite con simbolo "
                      u"nulo para que no caiga en «todos los demas»" % nombre)
    return clases


def _renderer_categorizado(rend_elem, avisos):
    multi = _expresion_multicampo(rend_elem.get("attr"))
    if multi:
        campos, separador, nulo_vacio = multi
        avisos.append(
            u"categorizado por la expresion '%s': se emite como valores unicos "
            u"de %d campos (%s) con separador '%s'"
            % (rend_elem.get("attr"), len(campos), u", ".join(campos),
               separador))
    else:
        campos = [_campo(rend_elem.get("attr"), u"renderer categorizado")]
        separador, nulo_vacio = None, None
    clases, default_simbolo, default_label = [], None, u""

    cats = rend_elem.find("categories")
    if cats is None:
        raise SimbologiaNoSoportada(u"categorizado sin <categories>")
    # Solo los simbolos de categorias VISIBLES: uno no soportado en una
    # categoria oculta tumbaba la capa entera (igual que en las reglas).
    simbolos = _simbolos_por_nombre(
        rend_elem, avisos, solo=_simbolos_visibles(cats, "category"))

    ocultas = []
    for cat in cats.findall("category"):
        if cat.get("render") == "false":
            ocultas.append(cat)
            continue
        simbolo = simbolos[cat.get("symbol")]
        label = cat.get("label") or u""

        # GOTCHA (F2): una categoria MULTI-VALOR de QGIS no lleva atributo
        # `value` sino hijos <val>. Confundirla con el "todos los demas" (que
        # tampoco lleva `value`) manda sus valores al simbolo por defecto y se
        # come la clase entera. En un proyecto real, una categoria {X, Si} caia ahi.
        vals = cat.findall("val")
        if vals:
            for v in vals:
                valor = v.get("value")
                if valor is None:
                    raise SimbologiaNoSoportada(
                        u"categoria '%s' con <val> sin value" % label)
                # ArcMap no agrupa valores bajo una clase: se emite uno por
                # valor con el mismo simbolo y etiqueta.
                clases.append(ClaseValor(valor=valor, label=label,
                                         simbolo=simbolo))
            if len(vals) > 1:
                avisos.append(
                    u"categoria '%s' agrupa %d valores (%s): en ArcMap sale una "
                    u"entrada de leyenda por valor"
                    % (label, len(vals), u", ".join(v.get("value") for v in vals)))
            continue

        if cat.get("type") == "NULL":
            # La categoria NULL de QGIS (type="NULL" value="NULL") NO es "solo
            # los nulos": es el cajon de "todos los demas valores". Medido con
            # symbolForFeature en QGIS 3.44.12 (2026-09-25): recoge los nulos
            # Y cualquier valor sin categoria. Su equivalente en ArcMap es el
            # simbolo por defecto, que tambien recoge los nulos (medido con
            # SymbolByFeature). Emitirla como clase "<Null>" (lo que se hacia)
            # dejaba SIN DIBUJAR en ArcMap todo valor sin categoria.
            default_simbolo, default_label = simbolo, label
            continue

        valor = cat.get("value")
        if valor is None or valor == u"":
            # Sin `value` y sin <val>: es el "todos los demas" de QGIS.
            default_simbolo, default_label = simbolo, label
            continue
        clases.append(ClaseValor(valor=valor, label=label, simbolo=simbolo))

    if not clases:
        raise SimbologiaNoSoportada(u"categorizado sin clases con valor")
    clases.extend(_categorias_ocultas(ocultas, rend_elem,
                                      default_simbolo is not None, avisos))
    if multi:
        _anadir_variantes_nulas(clases, separador, nulo_vacio, avisos)
    return RendererValoresUnicos(campos=campos, clases=clases,
                                 default_simbolo=default_simbolo,
                                 default_label=default_label,
                                 separador=separador)


def _anadir_variantes_nulas(clases, separador, nulo_vacio, avisos):
    """Cuelga de cada clase los valores con que ArcMap escribe sus nulos
    (`_variantes_nulas`). Una variante que ya es el valor de otra clase no se
    anade: en QGIS esa otra clase es la que manda para ese valor."""
    explicitos = set(c.valor for c in clases)
    for clase in clases:
        variantes = [v for v in _variantes_nulas(clase.valor, separador,
                                                 nulo_vacio)
                     if v not in explicitos]
        if not variantes:
            continue
        clase.variantes = variantes
        explicitos.update(variantes)
        avisos.append(
            u"categoria '%s' con un campo vacio: en QGIS casa tambien el nulo, "
            u"asi que en ArcMap agrupa ademas %s (nulo de geodatabase y texto "
            u"vacio de shapefile). Si ese campo es NUMERICO en un shapefile, "
            u"ArcMap lee su nulo como 0 y esas entidades no casaran"
            % (clase.label or clase.valor,
               u", ".join(u"'%s'" % v for v in variantes)))


def _renderer_graduado(rend_elem, avisos):
    """graduatedSymbol -> RendererGraduado (ClassBreaksRenderer)."""
    metodo = rend_elem.get("graduatedMethod") or "GraduatedColor"
    if metodo != "GraduatedColor":
        # Tamanyo graduado: ArcMap lo hace con simbolos proporcionales, que es
        # otro renderer. Fuera del MVP.
        raise SimbologiaNoSoportada(u"graduatedMethod='%s'" % metodo)

    campo = _campo(rend_elem.get("attr"), u"renderer graduado")

    contenedor = rend_elem.find("ranges")
    if contenedor is None:
        raise SimbologiaNoSoportada(u"graduado sin <ranges>")
    simbolos = _simbolos_por_nombre(
        rend_elem, avisos, solo=_simbolos_visibles(contenedor, "range"))

    rangos = []
    for rg in contenedor.findall("range"):
        label = rg.get("label") or u""
        if rg.get("render") == "false":
            avisos.append(u"intervalo '%s' oculto en QGIS: no se emite" % label)
            continue
        if rg.get("lower") is None or rg.get("upper") is None:
            raise SimbologiaNoSoportada(u"intervalo '%s' sin lower/upper" % label)
        inferior, superior = float(rg.get("lower")), float(rg.get("upper"))
        if inferior > superior:
            # Un intervalo invertido generaria cortes no ascendentes y un .lyr
            # malformado. La UI de QGIS no los produce, pero un .qml editado a
            # mano si.
            raise SimbologiaNoSoportada(
                u"intervalo '%s' invertido (%s > %s)" % (label, inferior, superior))
        rangos.append(ClaseRango(inferior=inferior, superior=superior,
                                 label=label,
                                 simbolo=simbolos[rg.get("symbol")]))
    if not rangos:
        raise SimbologiaNoSoportada(u"graduado sin intervalos visibles")

    rangos.sort(key=lambda r: r.inferior)
    for previo, siguiente in zip(rangos, rangos[1:]):
        hueco = abs(previo.superior - siguiente.inferior)
        # QGIS separa clases contiguas con un salto de ~1 ppm (p.ej. 4.0 -> el
        # siguiente empieza en 4.000001, o 2500.0 -> 2500.000001) para que un
        # valor exacto caiga en una sola clase. Es un artefacto de serializacion,
        # no un hueco real, y ArcMap lo absorbe solo: como solo guarda el corte
        # SUPERIOR de cada clase, el suelo del siguiente pasa a ser ese corte y
        # el salto desaparece. Se tolera un desajuste relativo de 1 ppm.
        tol = 1e-6 * max(1.0, abs(previo.superior), abs(siguiente.inferior))
        if hueco > tol:
            # Un hueco DE VERDAD (mayor que el epsilon) si importa: al emitir se
            # rellenaria solo y las entidades del hueco cambiarian de color en
            # silencio. Ahi se avisa y se salta.
            raise SimbologiaNoSoportada(
                u"intervalos graduados no contiguos: %s termina en %s y el "
                u"siguiente empieza en %s" % (previo.label, previo.superior,
                                              siguiente.inferior))
    return RendererGraduado(campo=campo, rangos=rangos)


def _hex_rgb(valor, que=u"color"):
    """'#1b7837' -> (27, 120, 55). Los raster de QGIS usan hex, no r,g,b,a."""
    h = (valor or u"").lstrip(u"#")
    if len(h) != 6:
        raise SimbologiaNoSoportada(u"%s ilegible (%r)" % (que, valor))
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        raise SimbologiaNoSoportada(u"%s ilegible (%r)" % (que, valor))


def _simbolo_nulo():
    """Relleno que ArcMap no dibuja (es como se reproduce 'invisible')."""
    return SimboloRelleno(rgb=None, style="no", contorno=Contorno(style="no"))


def _relleno_raster(color_hex, alpha, que, avisos, permitir_nulo=False):
    """Color de una clase raster -> SimboloRelleno solido sin contorno.

    `permitir_nulo` lo pone el renderer que SI puede dejar una clase sin
    dibujar (el paletado, con simbolo nulo). El clasificado y el estirado no
    pueden: ahi un alfa 0 solo se puede avisar.
    """
    if alpha is not None and int(alpha) == 0:
        # Alfa 0 = la clase es INVISIBLE en QGIS. Devolver el relleno solido
        # la pintaba opaca, que es justo lo contrario, y sin ruido.
        if permitir_nulo:
            return _simbolo_nulo()
        avisos.append(
            u"%s es totalmente transparente en QGIS (alfa 0): ArcMap no puede "
            u"ocultar una clase de este renderer y la pinta OPACA" % que)
    elif alpha is not None and int(alpha) != 255:
        avisos.append(_aviso_alfa_opaco(que, alpha))
    return SimboloRelleno(rgb=_hex_rgb(color_hex, que), style="solid",
                          contorno=Contorno(style="no"))


def _transparencias_por_valor(rr_elem, avisos):
    """<rasterTransparency> -> {valor: % transparente}.

    QGIS deja ocultar valores sueltos de un raster al margen de la paleta (asi
    se oculta, p.ej., el 0 'No combustible' de un raster de modelos de
    combustible). El elemento
    cuelga DENTRO de <rasterrenderer>, no del <pipe>.

    ArcMap no tiene transparencia por clase: solo se puede reproducir el 100%
    (simbolo nulo). Lo demas se avisa.
    """
    fuera = {}
    rt = rr_elem.find("rasterTransparency")
    if rt is None:
        return fuera
    # Las dos listas usan la misma etiqueta; las entradas de tres valores (RGB)
    # llevan red/green/blue en vez de min/max (R-11).
    rgb = [e for e in rt.findall("threeValuePixelList/pixelListEntry")
           if float(e.get("percentTransparent") or 0) > 0]
    if rgb:
        avisos.append(u"QGIS hace transparente el color RGB %s: el .lyr no lo "
                      u"reproduce y ArcMap lo pinta opaco"
                      % u"; ".join(u"(%s)" % u", ".join(
                          e.get(c) or u"?" for c in ("red", "green", "blue"))
                          for e in rgb))
    for e in rt.findall("singleValuePixelList/pixelListEntry"):
        pct = float(e.get("percentTransparent") or 0)
        if pct == 0:
            continue
        vmin, vmax = e.get("min"), e.get("max")
        if vmin != vmax:
            avisos.append(u"QGIS oculta el rango %s-%s al %g%%: ArcMap solo "
                          u"puede ocultar valores sueltos" % (vmin, vmax, pct))
            continue
        if pct != 100:
            avisos.append(u"QGIS pinta el valor %s al %g%% de transparencia: "
                          u"ArcMap no tiene transparencia por clase, sale opaco"
                          % (vmin, pct))
            continue
        fuera[float(vmin)] = pct
    return fuera


#: Realces de contraste de QGIS que se traducen, por banda.
_REALCES_RGB = (u"NoEnhancement", u"StretchToMinimumMaximum",
                u"StretchAndClipToMinimumMaximum", u"ClipToMinimumMaximum")


def _banda_rgb(valor):
    n = int(valor or -1)
    return n if n >= 1 else None


def _renderer_rgb(rr_elem, avisos):
    """<rasterrenderer type="multibandcolor"> -> RendererRasterRGB.

    Medido el 2026-09-25 con la orto PNOA 2025 de Murcia: QGIS sin realce y
    ArcMap RGB 1-2-3 sin estirado dan las mismas medias por canal (+-0,1).
    Los realces se traducen solo si las tres bandas usan el mismo: mezclar
    «sin realce» en una y «estirado» en otra exige el rango del tipo de dato,
    que el estilo no dice."""
    bandas = tuple(_banda_rgb(rr_elem.get(k))
                   for k in ("redBand", "greenBand", "blueBand"))
    if not any(bandas):
        raise SimbologiaNoSoportada(u"RGB sin ninguna banda asignada")
    alfa = _banda_rgb(rr_elem.get("alphaBand"))
    _transparencias_por_valor(rr_elem, avisos)
    realces = []
    for color, banda in zip((u"red", u"green", u"blue"), bandas):
        if banda is None:
            continue
        ce = rr_elem.find(color + "ContrastEnhancement")
        algoritmo = ce.findtext("algorithm") if ce is not None else \
            u"NoEnhancement"
        if algoritmo not in _REALCES_RGB:
            raise SimbologiaNoSoportada(
                u"RGB con realce '%s' en la banda %s: solo se traduce sin "
                u"realce o estirado entre minimo y maximo" % (algoritmo, color))
        minimo = float(ce.findtext("minValue")) if ce is not None else None
        maximo = float(ce.findtext("maxValue")) if ce is not None else None
        realces.append((algoritmo, minimo, maximo))
    if len(set(a for a, _, _ in realces)) > 1:
        raise SimbologiaNoSoportada(
            u"RGB con realces distintos por banda (%s): ArcMap estira las "
            u"tres igual" % u", ".join(a for a, _, _ in realces))
    algoritmo = realces[0][0]
    if algoritmo == u"NoEnhancement":
        return RendererRasterRGB(bandas=bandas, alfa=alfa)
    if algoritmo != u"StretchToMinimumMaximum":
        avisos.append(u"RGB con '%s': QGIS no pinta los valores fuera del "
                      u"rango y ArcMap los pinta con el color del extremo"
                      % algoritmo)
    return RendererRasterRGB(bandas=bandas, alfa=alfa,
                             estirado=[(mn, mx) for _, mn, mx in realces])


def _pseudocolor_interpolado(rr_elem, shader, ocultos, avisos):
    """singlebandpseudocolor INTERPOLATED -> RendererRasterEstirado.

    El rango del estirado es el de la clasificacion QGIS
    (classificationMin/Max del rasterrenderer, o minimumValue/maximumValue del
    shader como respaldo), NO el min/max del raster: asi el reparto de color
    coincide exactamente con lo que pinta QGIS.
    """
    if shader.get("clip") == "1":
        avisos.append(u"el shader tiene 'clip' activo en QGIS: ArcMap no "
                      u"recorta fuera de rango igual")
    if ocultos:
        avisos.append(u"QGIS oculta los valores %s: un renderer estirado de "
                      u"ArcMap no puede ocultar valores sueltos"
                      % u", ".join(str(v) for v in sorted(ocultos)))

    paradas = []
    for it in shader.iter("item"):
        rgb = _hex_rgb(it.get("color"), u"parada '%s'" % (it.get("label") or u""))
        alpha = it.get("alpha")
        if alpha is not None and int(alpha) == 0:
            # Una parada invisible no se puede reproducir: un renderer
            # estirado de ArcMap no tiene clases que ocultar.
            avisos.append(
                u"la parada %s es totalmente transparente en QGIS (alfa 0): un "
                u"renderer estirado de ArcMap no puede ocultarla y la pinta "
                u"OPACA" % it.get("value"))
        elif alpha is not None and int(alpha) != 255:
            avisos.append(u"parada %s con transparencia %s/255: ArcMap la pinta "
                          u"opaca" % (it.get("value"), alpha))
        paradas.append(ParadaColor(valor=float(it.get("value")), rgb=rgb,
                                   label=it.get("label") or u""))
    if len(paradas) < 2:
        raise SimbologiaNoSoportada(
            u"pseudocolor INTERPOLATED con menos de 2 paradas de color")
    paradas.sort(key=lambda p: p.valor)

    def _num(*valores):
        for v in valores:
            if v not in (None, u""):
                return float(v)
        return None

    minimo = _num(rr_elem.get("classificationMin"), shader.get("minimumValue"),
                  paradas[0].valor)
    maximo = _num(rr_elem.get("classificationMax"), shader.get("maximumValue"),
                  paradas[-1].valor)
    if maximo <= minimo:
        raise SimbologiaNoSoportada(
            u"pseudocolor INTERPOLATED con rango invalido (%s..%s)"
            % (minimo, maximo))
    return RendererRasterEstirado(minimo=minimo, maximo=maximo, paradas=paradas)


def _gris_banda_unica(rr_elem, ocultos, avisos):
    """<rasterrenderer type="singlebandgray"> -> RendererRasterEstirado de
    dos paradas, negro->blanco (`gradient="BlackToWhite"`) o al reves.

    Es el renderer POR DEFECTO de cualquier raster monobanda en QGIS (MDT,
    pendientes, orientaciones). El rango sale de <contrastEnhancement>; sin
    realce (`NoEnhancement`) QGIS pinta el valor tal cual, 0-255. El emisor
    estira sobre el min/max del DATASET y avisa si no coincide con este rango
    (lo normal si QGIS usa el corte acumulado 2-98 %, su valor por defecto).
    Medido por render el 2026-11-27 contra QGIS 3.44.12: mismo gris por
    celda en flotante, en las dos direcciones y en 8 bits sin realce.

    `hillshade` no pasa por aqui: ArcMap 10.5 no tiene un renderer de
    sombreado al vuelo (docs/limitaciones.md)."""
    ce = rr_elem.find("contrastEnhancement")
    algoritmo = ce.findtext("algorithm") if ce is not None else None
    if algoritmo in (None, "NoEnhancement"):
        minimo, maximo = 0.0, 255.0
    elif algoritmo in ("StretchToMinimumMaximum",
                       "StretchAndClipToMinimumMaximum",
                       "ClipToMinimumMaximum"):
        try:
            minimo = float(ce.findtext("minValue"))
            maximo = float(ce.findtext("maxValue"))
        except (TypeError, ValueError):
            raise SimbologiaNoSoportada(u"gris con minimo/maximo ilegibles")
        if algoritmo != "StretchToMinimumMaximum":
            avisos.append(u"gris con realce '%s': QGIS deja transparente lo que "
                          u"cae fuera de %g..%g; ArcMap lo pinta en negro o "
                          u"blanco" % (algoritmo, minimo, maximo))
    else:
        raise SimbologiaNoSoportada(
            u"gris con realce '%s' (solo sin realce y estirados min-max)"
            % algoritmo)
    if maximo <= minimo:
        raise SimbologiaNoSoportada(u"gris con rango invalido (%g..%g)"
                                    % (minimo, maximo))
    if ocultos:
        avisos.append(u"QGIS oculta los valores %s: un estirado de ArcMap no "
                      u"puede ocultar valores sueltos"
                      % u", ".join(str(v) for v in sorted(ocultos)))
    negro, blanco = (0, 0, 0), (255, 255, 255)
    gradiente = rr_elem.get("gradient") or "BlackToWhite"
    if gradiente == "WhiteToBlack":
        negro, blanco = blanco, negro
    elif gradiente != "BlackToWhite":
        raise SimbologiaNoSoportada(u"gris con gradiente '%s'" % gradiente)
    return RendererRasterEstirado(
        minimo=minimo, maximo=maximo,
        paradas=[ParadaColor(minimo, negro, u"%g" % minimo),
                 ParadaColor(maximo, blanco, u"%g" % maximo)])


def _renderer_raster(rr_elem, avisos):
    """<rasterrenderer> -> renderer del modelo. paletted, pseudocolor DISCRETE
    (clases) y pseudocolor INTERPOLATED (estirado), y gris.

    La BANDA que pintan (`band`, o `grayBand` en el gris) viaja en
    `renderer.banda`. Hasta la v0.5.1 no se leia y ArcMap pintaba la banda 1
    de un raster multibanda, sin aviso (medido por render, R-02)."""
    tipo = rr_elem.get("type")

    if tipo == "multibandcolor":
        return _renderer_rgb(rr_elem, avisos)

    renderer = _renderer_raster_banda_unica(rr_elem, tipo, avisos)
    clave = "grayBand" if tipo == "singlebandgray" else "band"
    try:
        renderer.banda = int(rr_elem.get(clave) or "1")
    except ValueError:
        raise SimbologiaNoSoportada(u"banda ilegible (%s=%r)"
                                    % (clave, rr_elem.get(clave)))
    if renderer.banda < 1:
        raise SimbologiaNoSoportada(u"banda %d (%s)" % (renderer.banda, clave))
    return renderer


def _renderer_raster_banda_unica(rr_elem, tipo, avisos):
    """Los renderers de UNA banda (todos menos el RGB), sin la banda."""

    if rr_elem.get("alphaBand") not in (None, "-1"):
        avisos.append(u"la capa usa banda alfa (%s): ArcMap no la aplica"
                      % rr_elem.get("alphaBand"))

    ocultos = _transparencias_por_valor(rr_elem, avisos)

    if tipo == "paletted":
        clases = []
        for pal in rr_elem.iter("paletteEntry"):
            label = pal.get("label") or u""
            if float(pal.get("value")) in ocultos:
                # Invisible en QGIS: se emite la clase (para que la leyenda
                # siga igual) pero con simbolo nulo, que es como ArcMap no
                # dibuja nada.
                simbolo = _simbolo_nulo()
            else:
                # permitir_nulo: en el paletado una clase con alfa 0 tambien
                # se reproduce con simbolo nulo, igual que las ocultas por
                # <rasterTransparency>.
                simbolo = _relleno_raster(pal.get("color"), pal.get("alpha"),
                                          u"clase '%s'" % label, avisos,
                                          permitir_nulo=True)
            clases.append(ClaseValor(valor=pal.get("value"), label=label,
                                     simbolo=simbolo))
        if not clases:
            raise SimbologiaNoSoportada(u"paletted sin <paletteEntry>")
        # El campo de un raster paletado en ArcMap es siempre el valor de celda.
        return RendererRasterValoresUnicos(campo=u"Value", clases=clases)

    if tipo == "singlebandpseudocolor":
        shader = rr_elem.find("rastershader/colorrampshader")
        if shader is None:
            raise SimbologiaNoSoportada(u"pseudocolor sin <colorrampshader>")
        rampa = shader.get("colorRampType")
        if rampa == "INTERPOLATED":
            # Rampa continua: el color se interpola entre paradas. Va a un
            # renderer estirado, no a uno de clases. EXACT (valores sueltos)
            # sigue fuera del MVP.
            return _pseudocolor_interpolado(rr_elem, shader, ocultos, avisos)
        if rampa != "DISCRETE":
            raise SimbologiaNoSoportada(
                u"pseudocolor con colorRampType='%s' (solo DISCRETE e "
                u"INTERPOLATED)" % rampa)
        if shader.get("clip") == "1":
            avisos.append(u"el shader tiene 'clip' activo en QGIS: ArcMap no "
                          u"recorta fuera de rango igual")
        if ocultos:
            avisos.append(u"QGIS oculta los valores %s: en un clasificado de "
                          u"ArcMap no se puede ocultar una clase"
                          % u", ".join(str(v) for v in sorted(ocultos)))
        clases = []
        for it in shader.iter("item"):
            label = it.get("label") or u""
            clases.append(ClaseCorteRaster(
                superior=float(it.get("value")), label=label,
                simbolo=_relleno_raster(it.get("color"), it.get("alpha"),
                                        u"clase '%s'" % label, avisos)))
        if not clases:
            raise SimbologiaNoSoportada(u"pseudocolor sin <item>")
        clases.sort(key=lambda c: c.superior)
        return RendererRasterCortes(clases=clases)

    if tipo == "singlebandgray":
        return _gris_banda_unica(rr_elem, ocultos, avisos)

    raise SimbologiaNoSoportada(u"rasterrenderer type='%s'" % tipo)


#: Funciones de QGIS que arcpy 10.5 acepta en ALGUN formato. Medido el
#: 2026-12-17: las 379 funciones de QgsExpression.Functions() de QGIS 3.44.15
#: contra una GDB, un shapefile y un GeoPackage. En los tres: abs, cos, sin,
#: tan, atan, log, log10, round, floor, lower y upper. Las demas, solo en
#: alguno (coalesce, no en shapefile; concat, no en GeoPackage; length o
#: substr, solo en GeoPackage): esas llegan a arcpy, que es quien sabe el
#: formato, y `emisor` traduce su error.
_FUNCIONES_ARCPY = frozenset([
    u"ABS", u"ACOS", u"ASIN", u"ATAN", u"CHAR", u"COALESCE", u"CONCAT",
    u"COS", u"FLOOR", u"LENGTH", u"LOG", u"LOG10", u"LOWER", u"LTRIM",
    u"MAX", u"MIN", u"NULLIF", u"REPLACE", u"ROUND", u"RTRIM", u"SIN",
    u"SOUNDEX", u"SUBSTR", u"TAN", u"TRIM", u"UPPER",
    # SQL de ArcGIS que no es funcion de QGIS: no se juzga aqui.
    u"CAST", u"SUBSTRING", u"EXTRACT", u"POSITION", u"CHAR_LENGTH"])
#: Palabras que pueden ir delante de un parentesis sin ser una funcion.
_PALABRAS_CASE = frozenset([u"CASE", u"WHEN", u"THEN", u"ELSE", u"END"])
#: Operadores de QGIS que arcpy no acepta en ningun formato (misma medicion).
_OPERADORES_NO_ARCPY = frozenset([u"~", u"^", u"//"])


def _no_evaluable(filtro):
    """Lo que usa un filtro de QGIS y arcpy no evalua en ningun formato, en
    orden y sin repetir; [] si nada (o si no se sabe leer el filtro: entonces
    decide arcpy).

    `$area` o `@variable` no siempre dan error: en un GeoPackage, SQLite los
    toma por parametros sin valor y la capa sale VACIA, sin ruido (R-16)."""
    try:
        tokens = _tokens_filtro(filtro)
    except _FiltroNoAnalizable:
        return []
    malos = []
    for k, (tipo, texto, _, fin) in enumerate(tokens):
        siguiente = tokens[k + 1] if k + 1 < len(tokens) else (None, u"", 0, 0)
        malo = None
        if tipo == "palabra" and texto.upper() == u"ILIKE":
            malo = u"ILIKE"
        elif tipo == "palabra" and siguiente[0] == "(":
            if texto.upper() not in _FUNCIONES_ARCPY | _PALABRAS_SQL \
                    | _PALABRAS_CASE:
                malo = texto + u"()"
        elif tipo == "op" and texto.startswith(u"$"):
            malo = texto
        elif texto == u"@":
            malo = u"@" + siguiente[1]
        elif tipo == "op":
            if texto == siguiente[1] == u"/" and siguiente[2] == fin:
                texto = u"//"
            if texto in _OPERADORES_NO_ARCPY:
                malo = texto
        if malo and malo not in malos:
            malos.append(malo)
    return malos


def _campos_citados(filtro):
    """Nombres de campo entrecomillados en un filtro QGIS, en orden. Solo
    para la formula de respaldo del ELSE (`_defquery_else`)."""
    vistos, fuera = set(), []
    for m in re.finditer(u'"([^"]+)"', filtro):
        if m.group(1) not in vistos:
            vistos.add(m.group(1))
            fuera.append(m.group(1))
    return fuera


class _FiltroNoAnalizable(Exception):
    """El filtro tiene algo que `_arbol_filtro` no sabe clasificar."""


# Literal '...' (con '' dentro), campo "..." (con "" dentro), parentesis,
# palabra (letra unicode o _), numero, operador de dos caracteres o cualquier
# otro caracter suelto.
_RE_TOKEN = re.compile(
    u"\\s*(?:('(?:[^']|'')*')|(\"(?:[^\"]|\"\")*\")|(\\()|(\\))"
    u"|([^\\W\\d]\\w*)|(\\d+(?:\\.\\d*)?(?:[eE][-+]?\\d+)?|\\.\\d+)"
    u"|(<>|!=|<=|>=|\\|\\||\\$\\w+|\\S))", re.UNICODE)
_PALABRAS_SQL = frozenset([u"AND", u"OR", u"NOT", u"IS", u"NULL", u"LIKE",
                           u"ILIKE", u"IN", u"BETWEEN", u"TRUE", u"FALSE",
                           u"ESCAPE"])
# Funciones que devuelven algo NO nulo con un argumento nulo: con ellas un
# atomo deja de ser «desconocido si su campo es nulo» y la cuenta no vale.
_FUNCIONES_QUE_TAPAN_NULOS = frozenset([u"COALESCE", u"IFNULL", u"NULLIF",
                                        u"IF", u"CASE", u"TRY"])


def _tokens_filtro(filtro):
    """-> lista de (tipo, texto, inicio, fin). Tipos: str, campo, (, ),
    palabra, num, op."""
    tipos = ("str", "campo", "(", ")", "palabra", "num", "op")
    fuera, pos = [], 0
    filtro = filtro.rstrip()
    while pos < len(filtro):
        m = _RE_TOKEN.match(filtro, pos)
        if not m or m.end() == pos:
            raise _FiltroNoAnalizable(u"no se puede leer en la posicion %d"
                                      % pos)
        for n, tipo in enumerate(tipos):
            if m.group(n + 1) is not None:
                fuera.append((tipo, m.group(n + 1), m.start(n + 1),
                              m.end(n + 1)))
                break
        pos = m.end()
    return fuera


def _es(token, palabra):
    return token[0] == "palabra" and token[1].upper() == palabra


def _arbol_filtro(filtro):
    """Filtro de QGIS -> arbol booleano: ("and"|"or", [hijos]), ("not", hijo)
    o ("atomo", texto, campos, dos_valores).

    Un ATOMO es lo que queda entre AND/OR de primer nivel (`"A" = 1`,
    `"A" IN (1, 2)`, `"A" BETWEEN 1 AND 5`, `lower("A") LIKE 'x%'`).
    `dos_valores`: nunca es desconocido (`"A" IS [NOT] NULL`, o sin campos);
    los demas son desconocidos si y solo si alguno de sus campos es nulo, que
    es lo que hace SQL con una comparacion. Los campos se reconocen con y sin
    comillas (`G = '1'` es valido en QGIS), nunca dentro de un literal."""
    tokens = _tokens_filtro(filtro)
    pos = [0]

    def ver(k=0):
        return tokens[pos[0] + k] if pos[0] + k < len(tokens) else None

    def o():
        hijos = [y()]
        while ver() is not None and _es(ver(), u"OR"):
            pos[0] += 1
            hijos.append(y())
        return hijos[0] if len(hijos) == 1 else ("or", hijos)

    def y():
        hijos = [no()]
        while ver() is not None and _es(ver(), u"AND"):
            pos[0] += 1
            hijos.append(no())
        return hijos[0] if len(hijos) == 1 else ("and", hijos)

    def no():
        if ver() is not None and _es(ver(), u"NOT"):
            pos[0] += 1
            return ("not", no())
        if ver() is not None and ver()[0] == "(":
            pos[0] += 1
            dentro = o()
            if ver() is None or ver()[0] != ")":
                raise _FiltroNoAnalizable(u"parentesis sin cerrar")
            pos[0] += 1
            siguiente = ver()
            if siguiente is not None and siguiente[0] != ")" and not (
                    _es(siguiente, u"AND") or _es(siguiente, u"OR")):
                # `("A" + 1) > 2`: el parentesis era de una expresion, no
                # de un grupo booleano.
                raise _FiltroNoAnalizable(u"parentesis de expresion")
            return dentro
        return atomo()

    def atomo():
        inicio, nivel, entre = pos[0], 0, False
        while ver() is not None:
            tk = ver()
            if tk[0] == "(":
                nivel += 1
            elif tk[0] == ")":
                if nivel == 0:
                    break
                nivel -= 1
            elif nivel == 0 and _es(tk, u"BETWEEN"):
                entre = True
            elif nivel == 0 and _es(tk, u"AND") and entre:
                entre = False  # el AND de BETWEEN x AND y es del atomo
            elif nivel == 0 and (_es(tk, u"AND") or _es(tk, u"OR")):
                break
            pos[0] += 1
        trozo = tokens[inicio:pos[0]]
        if not trozo:
            raise _FiltroNoAnalizable(u"falta una condicion")
        campos = []
        for k, tk in enumerate(trozo):
            siguiente = trozo[k + 1] if k + 1 < len(trozo) else None
            if tk[0] == "palabra" and siguiente is not None \
                    and siguiente[0] == "(":
                if tk[1].upper() in _FUNCIONES_QUE_TAPAN_NULOS:
                    raise _FiltroNoAnalizable(u"funcion %s" % tk[1])
                continue
            if tk[0] == "palabra" and tk[1].upper() == u"CASE":
                raise _FiltroNoAnalizable(u"CASE")
            if tk[0] == "campo":
                nombre = tk[1][1:-1].replace(u'""', u'"')
            elif tk[0] == "palabra" and tk[1].upper() not in _PALABRAS_SQL:
                nombre = tk[1]
            else:
                continue
            if nombre not in campos:
                campos.append(nombre)
        texto = filtro[trozo[0][2]:trozo[-1][3]]
        palabras = [tk[1].upper() for tk in trozo if tk[0] == "palabra"]
        es_nulo = len(campos) == 1 and len(trozo) in (3, 4) \
            and palabras[-2:] in ([u"IS", u"NULL"], [u"NOT", u"NULL"]) \
            and _es(trozo[1], u"IS")
        return ("atomo", texto, campos, es_nulo or not campos)

    arbol = o()
    if ver() is not None:
        raise _FiltroNoAnalizable(u"sobra '%s'" % ver()[1])
    return arbol


def _no_verdad(nodo):
    """SQL que es cierto si y solo si `nodo` NO es cierto (falso o
    desconocido), sin dar nunca desconocido. Es «IS NOT TRUE», que el SQL de
    ArcGIS no tiene."""
    tipo = nodo[0]
    if tipo == "atomo":
        _, texto, campos, dos_valores = nodo
        if dos_valores:
            return u"NOT (%s)" % texto
        return u" OR ".join([u"NOT (%s)" % texto] +
                            [u'"%s" IS NULL' % c for c in campos])
    if tipo == "not":
        return _no_falso(nodo[1])
    junta = u" OR " if tipo == "and" else u" AND "
    return junta.join(u"(%s)" % _no_verdad(h) for h in nodo[1])


def _no_falso(nodo):
    """SQL que es cierto si y solo si `nodo` NO es falso (cierto o
    desconocido), sin dar nunca desconocido."""
    tipo = nodo[0]
    if tipo == "atomo":
        _, texto, campos, dos_valores = nodo
        if dos_valores:
            return u"(%s)" % texto
        return u" OR ".join([u"(%s)" % texto] +
                            [u'"%s" IS NULL' % c for c in campos])
    if tipo == "not":
        return _no_verdad(nodo[1])
    junta = u" AND " if tipo == "and" else u" OR "
    return junta.join(u"(%s)" % _no_falso(h) for h in nodo[1])


def _defquery_else(filtros, avisos=None):
    """Filtro de la regla ELSE = lo que no casa con ninguna otra regla.

    QGIS mete una entidad en el ELSE si NINGUN filtro es CIERTO (un filtro
    desconocido por un nulo cuenta como no cierto). En SQL eso es
    `f IS NOT TRUE`, que ArcGIS no tiene: `_no_verdad` lo reescribe sobre el
    arbol del filtro (`_arbol_filtro`) sin que pueda salir desconocido, y el
    ELSE es la conjuncion `(_no_verdad(f1)) AND (_no_verdad(f2))`.

    Historia: hasta la v0.4.0 era `NOT (f1 OR f2) OR "A" IS NULL OR ...`
    (una entidad con A nulo que casaba con la regla 2 entraba tambien en el
    ELSE). La v0.5.0 lo hizo por regla, `NOT (f) OR <IS NULL de sus campos
    entre comillas>`, que solo es exacto si el filtro nunca es cierto con un
    campo nulo: `"G" IS NULL OR "G" = ''` (o un OR entre dos campos) metia la
    entidad en su regla Y en el ELSE, y un campo sin comillas (`G = '1'`) no
    llevaba su IS NULL y los nulos no salian en ningun .lyr (medido en GDB,
    R-04 y R-05). Para un filtro de una sola comparacion las dos formulas
    coinciden.

    Si un filtro tiene algo que no se sabe clasificar (COALESCE, CASE, un
    parentesis de expresion), se usa para el la formula de la v0.5.0 y se
    avisa: con nulos, la entidad puede salir en dos .lyr o en ninguno.
    """
    if not filtros:
        raise SimbologiaNoSoportada(u"regla ELSE sin reglas hermanas")
    conjuncion = []
    for filtro in filtros:
        try:
            conjuncion.append(_no_verdad(_arbol_filtro(filtro)))
        except _FiltroNoAnalizable as e:
            partes = [u"NOT ((%s))" % filtro]
            for campo in _campos_citados(filtro):
                parte = u'"%s" IS NULL' % campo
                if parte not in partes:
                    partes.append(parte)
            conjuncion.append(u" OR ".join(partes))
            if avisos is not None:
                avisos.append(
                    u"no se puede garantizar el ELSE con nulos para el filtro "
                    u"«%s» (%s): una entidad con un campo nulo puede salir en "
                    u"dos .lyr o en ninguno" % (filtro, e))
    if len(conjuncion) == 1:
        return conjuncion[0]
    return u" AND ".join(u"(%s)" % c for c in conjuncion)


def _regla_activa(regla):
    """QGIS no dibuja las reglas desmarcadas en el panel de capas.

    Verificado contra QGIS 3.44 (`saveNamedStyle` de un RuleRenderer con una
    regla `setActive(False)`): el atributo se llama **`checkstate`**, no
    `checked`. Se acepta tambien `checked` por si alguna version lo escribiera
    asi; cualquiera de los dos a "0" apaga la regla.
    """
    return regla.get("checkstate") != "0" and regla.get("checked") != "0"


def _escalas_de_regla(regla):
    """Escalas declaradas en una regla (0 / ausente = sin limite)."""
    fuera = []
    for clave in ("scalemindenom", "scalemaxdenom"):
        valor = regla.get(clave)
        if valor not in (None, u"", u"0"):
            fuera.append(u"%s=%s" % (clave, valor))
    return fuera


def _es_regla_else(regla):
    return (regla.get("filter") or u"").strip().upper() == u"ELSE"


def _capas_desde_reglas(rend_elem, nombre_base, avisos):
    """RuleRenderer -> una CapaEstilo por regla (ArcMap no tiene rule-based).

    Cada regla se convierte en su propia capa con la definition query de su
    filtro. Solo el caso plano: reglas sin anidar y con simbolo. Una regla SIN
    filtro es legitima en QGIS (dibuja todas las entidades) y se emite sin
    definition query.
    """
    contenedor = rend_elem.find("rules")
    if contenedor is None:
        raise SimbologiaNoSoportada(u"RuleRenderer sin <rules>")

    reglas = []
    for regla in contenedor.findall("rule"):
        if not _regla_activa(regla):
            avisos.append(
                u"regla '%s' desmarcada en QGIS: alli no se dibuja, asi que no "
                u"se emite .lyr y tampoco cuenta para el filtro del ELSE"
                % (regla.get("label") or regla.get("filter") or u""))
            continue
        reglas.append(regla)

    for regla in reglas:
        if regla.find("rule") is not None:
            raise SimbologiaNoSoportada(u"reglas anidadas")
        if regla.get("symbol") is None:
            raise SimbologiaNoSoportada(u"regla sin simbolo (solo agrupa)")
        escalas = _escalas_de_regla(regla)
        if escalas:
            # La visibilidad por escala de una REGLA no tiene sitio en el .lyr:
            # ArcMap solo tiene escalas por capa, y la capa ya lleva las suyas.
            avisos.append(
                u"regla '%s' con visibilidad por escala (%s): se ignora, el "
                u".lyr se dibuja a cualquier escala"
                % (regla.get("label") or u"", u", ".join(escalas)))

    # Solo DESPUES de descartar las desmarcadas: sus simbolos no se tocan.
    # Cada simbolo con SU lista de avisos: cada regla es un .lyr aparte, y un
    # aviso del simbolo de una regla aparecia tambien en las demas.
    simbolos, avisos_simbolo = {}, {}
    for nombre in set(r.get("symbol") for r in reglas):
        propios = []
        simbolos.update(_simbolos_por_nombre(rend_elem, propios,
                                             solo=set([nombre])))
        avisos_simbolo[nombre] = propios

    normales = [r for r in reglas if not _es_regla_else(r)]
    filtros_normales = [(r.get("filter") or u"").strip() for r in normales
                        if (r.get("filter") or u"").strip()]
    sin_filtro = [r for r in normales if not (r.get("filter") or u"").strip()]

    # Primera pasada: decidir la def-query de cada regla y acumular TODOS los
    # avisos. Las capas se construyen despues porque cada una se lleva una
    # COPIA de la lista, y un aviso decidido tarde no llegaria a las ya hechas.
    plan = []
    rechazos = {}  # id(regla) -> por que no se puede emitir
    for regla in normales:
        malos = _no_evaluable((regla.get("filter") or u"").strip())
        if malos:
            rechazos[id(regla)] = (
                u"el filtro «%s» usa %s de QGIS, que ArcMap no evalua. Calcula "
                u"el resultado en un campo y filtra por el"
                % (regla.get("filter").strip(), u", ".join(malos)))
    for regla in reglas:
        filtro = (regla.get("filter") or u"").strip()
        etiqueta = regla.get("label") or u""
        if _es_regla_else(regla):
            if sin_filtro:
                # Con una regla que dibuja TODO, en QGIS el ELSE no casa nada.
                avisos.append(
                    u"la regla ELSE '%s' no se emite: la regla '%s' no tiene "
                    u"filtro y ya dibuja todas las entidades, asi que en QGIS "
                    u"el ELSE se queda sin ninguna"
                    % (etiqueta, sin_filtro[0].get("label") or u""))
                continue
            if not filtros_normales:
                avisos.append(
                    u"la regla ELSE '%s' es la unica regla activa: se emite sin "
                    u"definition query, que es lo que dibuja QGIS" % etiqueta)
                plan.append((regla, None))
                continue
            culpables = [r for r in normales if id(r) in rechazos]
            if culpables:
                rechazos[id(regla)] = (
                    u"la regla ELSE es lo que no cumple ninguna otra, y ArcMap "
                    u"no evalua el filtro de %s" % u", ".join(
                        u"'%s'" % (r.get("label") or r.get("filter"))
                        for r in culpables))
                plan.append((regla, None))
                continue
            plan.append((regla, _defquery_else(filtros_normales, avisos)))
            continue
        if filtro:
            plan.append((regla, filtro))
            continue
        avisos.append(
            u"regla '%s' sin filtro: en QGIS dibuja todas las entidades, asi "
            u"que su .lyr sale sin definition query" % etiqueta)
        plan.append((regla, None))

    capas = []
    for regla, defquery in plan:
        capas.append(CapaEstilo(
            nombre=regla.get("label") or nombre_base,
            renderer=RendererSimple(simbolos[regla.get("symbol")]),
            defquery=defquery,
            # list(avisos): cada capa se lleva su COPIA. Compartir la lista
            # hacia que un aviso de una regla apareciese en las demas.
            avisos=list(avisos) + avisos_simbolo.get(regla.get("symbol"), [])))
        capas[-1].rechazo = rechazos.get(id(regla))
    if not capas:
        raise SimbologiaNoSoportada(
            u"RuleRenderer sin ninguna regla que emitir (todas desmarcadas o "
            u"sin simbolo)")
    return capas


def _renderer_desde_elem(rend_elem, avisos):
    """Renderers de capa unica (los que no multiplican capas)."""
    tipo = rend_elem.get("type")
    if tipo == "singleSymbol":
        symbols = rend_elem.find("symbols")
        symbol = symbols.find("symbol") if symbols is not None else None
        if symbol is None:
            raise SimbologiaNoSoportada(u"singleSymbol sin <symbol>")
        return RendererSimple(_simbolo_desde_symbol(symbol, avisos))
    if tipo == "categorizedSymbol":
        return _renderer_categorizado(rend_elem, avisos)
    if tipo == "graduatedSymbol":
        return _renderer_graduado(rend_elem, avisos)
    raise SimbologiaNoSoportada(u"renderer-v2 type='%s'" % tipo)


def combinar_defquery(externa, propia):
    """Une la def-query de la CAPA con la de una regla. Cualquiera puede faltar.

    Una regla sin filtro (legitima en QGIS: dibuja todas las entidades) deja
    `propia` a None; concatenar a ciegas producia la cadena literal
    "(subset) AND (None)".
    """
    if externa and propia:
        return u"(%s) AND (%s)" % (externa, propia)
    return externa or propia or None


#: Credenciales en una URI de QGIS (PostGIS, WMS, XYZ) o de OGR (`PG:`). El
#: valor puede ir entre comillas simples con escapes; si la comilla no se
#: cierra (URI cortada), se quita hasta el final.
_RE_CREDENCIAL = re.compile(
    u"(?i)\\b(password|passwd|pwd|api_?key|access_token)(\\s*=\\s*)"
    u"(?:'(?:\\\\.|[^'\\\\])*(?:'|$)|[^\\s&']+)")
_RE_USUARIO_EN_URL = re.compile(u"(?i)\\b([a-z][a-z0-9+.-]*://)[^/@\\s]+@")


def sin_credenciales(texto):
    """`texto` sin contrasenas ni claves, para lo que se ensena al usuario (el
    JSON del emisor acaba en el informe del plugin, y de ahi en un correo)."""
    return _RE_USUARIO_EN_URL.sub(u"\\1***@", _RE_CREDENCIAL.sub(
        u"\\1\\2***", texto))


#: Proveedores de QGIS cuyo dato sabe abrir el emisor (fichero o WMS/WMTS).
_PROVEEDORES = (u"ogr", u"gdal", u"wms")
#: Conexiones a base de datos que OGR abre como si fueran una ruta.
_RE_BASE_DE_DATOS = re.compile(u"(?i)^(PG|MySQL|MSSQL|OCI|ODBC|MongoDB):")


def _exigir_proveedor(proveedor):
    """Rechaza una capa sin fichero (PostGIS, memoria, WFS...) por su
    proveedor. El mensaje NO lleva el origen de datos: el de PostGIS trae la
    contrasena, y hasta la v0.6.0 salia en el error (R-21)."""
    if proveedor and proveedor not in _PROVEEDORES:
        raise SimbologiaNoSoportada(
            u"la capa es del proveedor '%s' de QGIS, no un fichero que ArcMap "
            u"pueda abrir por su ruta. Exportala a shapefile o GeoPackage"
            % proveedor)


def ruta_dataset(ruta, layername=None, layerid=None):
    """Ruta OGR de QGIS -> ruta de dataset que arcpy sabe abrir.

    Un GeoPackage es un contenedor MULTICAPA: arcpy 10.5 abre una capa suya
    como `ruta.gpkg\\main.<layername>` (verificado el 2026-09-20 con
    MakeFeatureLayer y con una emision completa a .lyr). El `.gpkg` pelado NO
    lo abre ("el dataset ... no existe"), asi que sin `layername` no hay nada
    que resolver y se avisa con un mensaje que diga que hacer.
    """
    if _RE_BASE_DE_DATOS.match(ruta):
        raise SimbologiaNoSoportada(
            u"el origen es una conexion a base de datos (%s), no un fichero "
            u"que ArcMap pueda abrir por su ruta. Exportala a shapefile o "
            u"GeoPackage" % ruta.split(u":")[0])
    ext = os.path.splitext(ruta)[1].lower()
    if ext == u".gpkg":
        if layername:
            if u"." in layername:
                # Medido el 2026-09-21: con un punto en el nombre,
                # `Exists(...\main.t12_2_Art12Polygons_12.1)` da False y
                # MakeFeatureLayer casca con ERROR 000732 culpando al DATASET.
                # El mismo GPKG con el punto cambiado por `_` abre sin more.
                # Sin este aviso el usuario busca el fallo donde no esta.
                raise SimbologiaNoSoportada(
                    u"la capa '%s' de %s lleva un PUNTO en el nombre y arcpy "
                    u"10.5 no sabe abrirla (el punto separa esquema y tabla: "
                    u"cree que main.%s es un esquema). Renombra la tabla "
                    u"dentro del GeoPackage sin puntos, o exportala a "
                    u"shapefile" % (layername, ruta, layername.split(u".")[0]))
            return u"%s\\main.%s" % (ruta, layername)
        raise SimbologiaNoSoportada(
            u"capa de GeoPackage sin nombre de capa en el datasource (%s): "
            u"arcpy no abre un .gpkg entero. Vuelve a cargarla en QGIS desde "
            u"el selector de capas del GeoPackage, o exportala a shapefile"
            % ruta)
    if layername:
        raise SimbologiaNoSoportada(
            u"capa multicapa '%s' dentro de %s: solo se soportan shapefile, "
            u"raster de fichero y GeoPackage. Exportala a shapefile"
            % (layername, ruta))
    # `layerid` suelto se ignora: QGIS lo anyade tambien a shapefiles de una
    # sola capa y ahi no aporta nada.
    return ruta


#: Nombres que Windows reserva para dispositivos, con o sin extension.
_RE_RESERVADO = re.compile(
    u"(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\\.|$)")


def nombre_fichero(nombre):
    """Nombre de capa -> nombre de fichero seguro.

    Las tildes se transliteran antes de sanear ("Vias", no "V_as") y un nombre
    reservado de Windows lleva un `_` delante: `CON.lyr` no se puede crear.
    Gemela de `nombre_fichero` del plugin (`datos.py`): cambiar las dos.
    """
    plano = u"".join(c for c in unicodedata.normalize("NFKD", nombre or u"capa")
                     if not unicodedata.combining(c))
    limpio = re.sub(u"[^0-9A-Za-z._-]+", u"_", plano).strip(u"_") or u"capa"
    return u"_" + limpio if _RE_RESERVADO.match(limpio) else limpio


def _prefijo_ruta(texto):
    """Prefijo de ruta normalizado: barras de Windows y sin separador final.
    `Z:`, `Z:\\` y `Z:/` quedan igual (`Z:`)."""
    return texto.strip().replace(u"/", u"\\").rstrip(u"\\")


def parse_remap(texto):
    """'Z:=L:\\Mi unidad\\Carto' -> (u'Z:', u'L:\\Mi unidad\\Carto').

    Regla de `--remap`: el prefijo de la IZQUIERDA es el que escribe el
    proyecto (y el que conserva el .lyr); el de la DERECHA, donde se lee el dato
    en esta maquina. Se parte por el PRIMER `=`: una ruta de Windows no lo lleva
    en la unidad, pero si podria llevarlo mas adentro."""
    origen, sep, destino = texto.partition(u"=")
    origen, destino = _prefijo_ruta(origen), _prefijo_ruta(destino)
    if not sep or not origen or not destino:
        raise ValueError(u"regla de --remap mal formada: %r (se espera "
                         u"ORIGEN=DESTINO, p.ej. \"Z:=L:\\Mi unidad\\Carto\")"
                         % texto)
    return origen, destino


def remapear(ruta, reglas):
    """Aplica la primera regla cuyo ORIGEN es prefijo de `ruta`.

    -> (ruta donde leer el dato, regla aplicada o None). El prefijo tiene que
    acabar en un separador de la ruta: `C:\\datos` no casa con
    `C:\\datos_viejos\\x.shp`. Sin distinguir mayusculas, como Windows."""
    if not ruta:
        return ruta, None
    normal = ruta.replace(u"/", u"\\")
    for origen, destino in reglas or ():
        n = len(origen)
        if normal[:n].lower() == origen.lower() and (
                len(normal) == n or normal[n] == u"\\"):
            return destino + normal[n:], (origen, destino)
    return ruta, None


#: Tokens del URI de OGR que sabemos leer o descartar a sabiendas. Cualquier
#: otro se avisa en vez de tirarse en silencio.
_TOKENS_DATASOURCE = (u"subset=", u"layername=", u"layerid=", u"geometrytype=")


def _partir_datasource(datasource, avisos=None):
    """'ruta.shp|subset=...' -> (ruta de dataset, defquery).

    QGIS mete la definition query del proveedor OGR dentro del datasource, no
    en <subsetstring>. Asi viaja la def-query de las capas filtradas. El mismo
    separador `|` lleva `layername=` en los contenedores multicapa: tirarlo
    (lo que se hacia antes) dejaba una ruta que arcpy no sabe abrir.

    GOTCHA (2026-09-21): el valor de `subset=` es SQL y puede llevar `|`
    dentro de un literal ('x|y') o el concatenador `||`. Partir por TODOS los
    `|` truncaba la def-query por la mitad y tiraba el resto sin decir nada:
    `subset="A" = 'x|y'` se quedaba en `"A" = 'x`. Por eso se corta en el
    PRIMER `|subset=` y todo lo que va detras es la def-query, literal.
    QGIS lo escribe siempre el ultimo (QgsOgrProviderMetadata), asi que no se
    pierde ningun otro token por hacerlo asi.
    """
    if not datasource:
        return None, None
    cabeza, sep, cola = datasource.partition(u"|subset=")
    defquery = cola if sep else None
    trozos = cabeza.split(u"|")
    layername, layerid = None, None
    for trozo in trozos[1:]:
        if trozo.startswith(u"layername="):
            layername = trozo[len(u"layername="):]
        elif trozo.startswith(u"layerid="):
            layerid = trozo[len(u"layerid="):]
        elif avisos is not None and not trozo.startswith(_TOKENS_DATASOURCE):
            # Nunca callar lo que se descarta: si QGIS mete un token que no
            # conocemos, que se vea en vez de perderse.
            avisos.append(u"token '%s' del origen de datos ignorado: no se "
                          u"traslada al .lyr" % trozo)
    return ruta_dataset(trozos[0], layername, layerid), defquery


def _vbscript_literal(texto):
    return u'"%s"' % texto.replace(u'"', u'""')


def _expresion_etiqueta(texto, es_expresion, avisos):
    """Campo o expresion de etiqueta de QGIS -> expresion VBScript de ArcMap,
    o None si no se sabe traducir.

    Se traduce un campo suelto y la concatenacion de campos y literales
    (`concat(...)`, `||`, con o sin `coalesce(campo, '')`): `[A] & " - " & [B]`.
    El `&` de VBScript trata el nulo como cadena vacia, igual que concat() y
    coalesce(); con `||` sin coalesce QGIS no etiqueta si un campo es nulo, y
    eso se avisa."""
    texto = (texto or u"").strip()
    if not texto:
        return None
    if not es_expresion:
        return u"[%s]" % texto
    m = re.match(u"^concat\\s*\\((.*)\\)$", texto, re.IGNORECASE | re.DOTALL)
    if m:
        terminos, con_barras = _partir_nivel_superior(m.group(1), u","), False
    else:
        terminos = _partir_nivel_superior(texto, u"||")
        con_barras = len(terminos) > 1
    partes, nulos_anulan = [], False
    for termino in terminos:
        analizado = _termino_concat(termino)
        if analizado is None:
            return None
        tipo, valor, nulo_vacio = analizado
        if tipo == u"literal":
            partes.append(_vbscript_literal(valor))
        else:
            partes.append(u"[%s]" % valor)
            nulos_anulan = nulos_anulan or (con_barras and not nulo_vacio)
    if nulos_anulan:
        avisos.append(u"etiqueta '%s': con '||' QGIS no etiqueta la entidad si "
                      u"un campo es nulo; ArcMap (con &) etiqueta el resto"
                      % texto)
    return u" & ".join(partes)


def _dd_activas_etiqueta(settings):
    """Propiedades data-defined ACTIVAS del etiquetado (`<dd_properties>`,
    mismo formato que `<data_defined_properties>` de los simbolos)."""
    activas = []
    for dd in settings.findall("dd_properties"):
        for mapa in dd.findall("Option"):
            for props in mapa.findall("Option"):
                if props.get("name") != "properties":
                    continue
                for prop in props.findall("Option"):
                    for campo in prop.findall("Option"):
                        if campo.get("name") == "active" and \
                                (campo.get("value") or u"").lower() == u"true":
                            activas.append(prop.get("name") or u"?")
    return activas


def _etiquetado(elem, avisos):
    """<labeling> de la capa -> Etiquetado, o None avisando de por que no.

    Solo el etiquetado SIMPLE de QGIS. Lo que no se sabe traducir se avisa y la
    capa sale sin etiquetas: la simbologia no depende de ello."""
    if elem.get("labelsEnabled") != "1":
        return None
    lab = elem.find("labeling")
    tipo = lab.get("type") if lab is not None else None
    if tipo != u"simple":
        avisos.append(u"etiquetado '%s' de QGIS (solo se traduce el simple): "
                      u"el .lyr sale sin etiquetar" % (tipo or u"desconocido"))
        return None
    settings = lab.find("settings")
    estilo = settings.find("text-style") if settings is not None else None
    if estilo is None:
        avisos.append(u"etiquetado sin <text-style>: el .lyr sale sin etiquetar")
        return None
    rend = settings.find("rendering")
    if rend is not None and rend.get("drawLabels") == "0":
        # Modo «Bloqueo»: la etiqueta reserva su sitio pero no se pinta (R-17).
        avisos.append(u"etiquetas en modo «Bloqueo»: QGIS no las pinta, solo "
                      u"aparta las de otras capas; el .lyr sale sin etiquetar")
        return None
    expresion = _expresion_etiqueta(estilo.get("fieldName"),
                                    estilo.get("isExpression") == "1", avisos)
    if expresion is None:
        avisos.append(u"etiqueta por la expresion '%s': ArcMap no evalua "
                      u"expresiones de QGIS (solo campos y concatenaciones); "
                      u"el .lyr sale sin etiquetar" % estilo.get("fieldName"))
        return None
    try:
        tamano = _a_puntos(estilo.get("fontSize") or 10,
                           estilo.get("fontSizeUnit") or u"Point",
                           u"tamano de etiqueta", avisos)
        color, alfa = _rgb(estilo.get("textColor"), u"color de etiqueta")
        halo = None
        # <text-buffer> cuelga DENTRO de <text-style> (QGIS 3.44).
        buf = estilo.find("text-buffer")
        if buf is not None and buf.get("bufferDraw") == "1":
            halo_rgb, halo_alfa = _rgb(buf.get("bufferColor"),
                                       u"color del halo")
            halo = (_a_puntos(buf.get("bufferSize") or 1,
                              buf.get("bufferSizeUnits") or u"MM",
                              u"tamano del halo", avisos), halo_rgb)
            if halo_alfa != 255 or \
                    float(buf.get("bufferOpacity") or 1) < 1:
                avisos.append(u"halo de etiqueta semitransparente: ArcMap lo "
                              u"pinta opaco")
    except SimbologiaNoSoportada as e:
        avisos.append(u"%s: el .lyr sale sin etiquetar" % e)
        return None
    if alfa != 255 or float(estilo.get("textOpacity") or 1) < 1:
        avisos.append(u"texto de etiqueta semitransparente: ArcMap lo pinta "
                      u"opaco")
    for etiqueta_xml, atributo, que in (("shadow", "shadowDraw", u"sombra"),
                                        ("background", "shapeDraw", u"fondo")):
        detalle = estilo.find(etiqueta_xml)
        if detalle is not None and detalle.get(atributo) == "1":
            avisos.append(u"etiquetas con %s: no se traslada, el .lyr lleva "
                          u"solo el texto y su halo" % que)
    escala_min, escala_max = 0.0, 0.0
    if rend is not None and rend.get("scaleVisibility") == "1":
        # GOTCHA (medido en QGIS 3.44.12, 2026-09-25): en el XML de etiquetas
        # los nombres van AL REVES que en la API. `scaleMax` es el
        # minimumScale de QgsPalLayerSettings (limite ALEJADO, denominador
        # grande) y `scaleMin` el maximumScale (limite acercado).
        escala_min = float(rend.get("scaleMax") or 0)
        escala_max = float(rend.get("scaleMin") or 0)
    activas = _dd_activas_etiqueta(settings)
    if activas:
        avisos.append(u"etiquetas con propiedades data-defined activas (%s): "
                      u"ArcMap usa el valor fijo del estilo" % u", ".join(activas))
    avisos.append(u"etiquetas con el motor ESTANDAR de ArcMap: la colocacion "
                  u"de QGIS no se traslada. En un mapa con Maplex se pintan "
                  u"igual, pero la colocacion la decide Maplex")
    return Etiquetado(expresion=expresion,
                      fuente=estilo.get("fontFamily") or u"Arial",
                      tamano_pt=tamano, color=color,
                      negrita=int(estilo.get("fontWeight") or 50) >= 63,
                      cursiva=estilo.get("fontItalic") == "1", halo=halo,
                      escala_min=escala_min, escala_max=escala_max)


#: `blendMode` del XML (QgsPainting::BlendMode) -> nombre en la interfaz.
_MODOS_DE_FUSION = {
    u"1": u"Aclarar", u"2": u"Pantalla", u"3": u"Sobreexponer", u"4": u"Suma",
    u"5": u"Oscurecer", u"6": u"Multiplicar", u"7": u"Subexponer",
    u"8": u"Superponer", u"9": u"Luz suave", u"10": u"Luz fuerte",
    u"11": u"Diferencia", u"12": u"Sustraer"}


def _efectos_activos(rend_elem):
    """Tipos de efecto que QGIS dibuja en el renderer o en sus symbol-layers.
    Una pila apagada, o que solo pinta el original (`drawSource`), no cuenta."""
    tipos = []
    for pila in rend_elem.iter("effect"):
        if pila.get("type") != "effectStack" or pila.get("enabled") != "1":
            continue
        for efecto in pila.findall("effect"):
            tipo = efecto.get("type")
            if tipo != "drawSource" and tipo not in tipos \
                    and _opciones(efecto).get("enabled", "1") == "1":
                tipos.append(tipo)
    return sorted(tipos)


def _ajuste_de_color(elem):
    """<brightnesscontrast> y <huesaturation> de un raster -> (AjusteColor o
    None, lo que no cabe en el: saturacion, grises y coloreado)."""
    bc = elem.find("pipe/brightnesscontrast")
    hs = elem.find("pipe/huesaturation")
    bc = bc.attrib if bc is not None else {}
    hs = hs.attrib if hs is not None else {}
    ajuste = AjusteColor(brillo=int(bc.get("brightness") or 0),
                         contraste=int(bc.get("contrast") or 0),
                         gamma=float(bc.get("gamma") or 1),
                         invertir=hs.get("invertColors") == "1")
    fuera = [que for clave, que in (("saturation", u"saturacion"),
                                    ("grayscaleMode", u"escala de grises"),
                                    ("colorizeOn", u"coloreado"))
             if hs.get(clave) not in (None, u"", u"0")]
    neutro = not (ajuste.brillo or ajuste.contraste or ajuste.invertir) \
        and ajuste.gamma == 1.0
    return (None if neutro else ajuste), fuera


def _ajustar_raster(elem, renderer, avisos):
    """Lo que QGIS hace con el color DESPUES del renderer de un raster de
    fichero: ajustes de imagen y color de las celdas sin dato."""
    ajuste, fuera = _ajuste_de_color(elem)
    if isinstance(renderer, RendererRasterRGB) and ajuste is not None:
        # El color sale de las bandas: no hay clases ni rampa que cambiar.
        fuera = [u"brillo, contraste, gamma o invertir"] + fuera
        ajuste = None
    if fuera:
        avisos.append(u"ajustes de imagen de QGIS que no se trasladan (%s): "
                      u"ArcMap pinta los colores sin ellos"
                      % u", ".join(fuera))
    if ajuste is not None:
        if isinstance(renderer, RendererRasterEstirado):
            renderer.ajuste = ajuste
        else:
            for clase in renderer.clases:
                if clase.simbolo.rgb is not None:
                    clase.simbolo.rgb = ajuste.aplicar(clase.simbolo.rgb)
    nodata = elem.find("pipe/rasterrenderer").get("nodataColor")
    if nodata and _alfa(nodata) != 0:
        rgb = _rgb_avisando(nodata, u"color de NoData", avisos)
        renderer.color_nodata = ajuste.aplicar(rgb) if ajuste else rgb


def _avisar_perdidas_de_capa(elem, avisos):
    """Propiedades de capa de QGIS sin sitio en un .lyr de ArcMap 10.5. Solo
    avisa si tienen un valor distinto del neutro (R-18): QGIS las escribe
    todas en cualquier estilo."""
    for clave, que in (("blendMode", u"la capa"),
                       ("featureBlendMode", u"las entidades")):
        modo = elem.findtext(clave)
        if modo not in (None, u"", u"0"):
            avisos.append(
                u"modo de fusion de %s (%s): ArcMap no lo tiene y la pinta "
                u"normal, encima de lo de abajo"
                % (que, _MODOS_DE_FUSION.get(modo, modo)))
    for hijo in elem:
        if not hijo.tag.endswith("DiagramRenderer"):
            continue
        if any(c.get("enabled") != "0" for c in hijo.iter("DiagramCategory")):
            avisos.append(u"diagramas de QGIS: no se trasladan, el .lyr lleva "
                          u"solo los simbolos")
    if elem.findtext("provider") == u"wms" \
            or elem.find("pipe/rasterrenderer[@type='singlebandcolordata']") \
            is not None:
        ajuste, fuera = _ajuste_de_color(elem)
        if ajuste is not None or fuera:
            avisos.append(u"ajustes de imagen de QGIS (brillo, contraste, "
                          u"saturacion...): no se trasladan a una capa de "
                          u"servicio")
    rend = elem.find("renderer-v2")
    if rend is None:
        return
    if rend.get("enableorderby") == "1":
        campos = [c.text or u"?" for c in rend.findall("orderby/orderByClause")]
        avisos.append(u"orden de dibujado por campo (%s): ArcMap dibuja las "
                      u"entidades en el orden de la tabla"
                      % u", ".join(campos))
    escala = float(rend.get("referencescale") or -1)
    if escala > 0:
        avisos.append(u"simbolos con escala de referencia 1:%d: en ArcMap esa "
                      u"escala es del marco de datos, no de la capa. Ponla "
                      u"alli (clic derecho en el marco, Reference Scale)"
                      % round(escala))
    efectos = _efectos_activos(rend)
    if efectos:
        avisos.append(u"efectos de QGIS (%s): ArcMap no los tiene, los "
                      u"simbolos salen sin ellos" % u", ".join(efectos))


def _cabecera_capa(elem, avisos):
    """Atributos de CAPA (no de simbolo) -> dict, y avisos de lo que se pierde.

    Vale igual para el <maplayer> de un .qgs y para la raiz <qgis> de un .qml:
    QGIS escribe los MISMOS atributos en los dos sitios (`labelsEnabled`,
    `hasScaleBasedVisibilityFlag` + `minScale`/`maxScale`, hijo
    <layerOpacity>). Verificado contra `saveNamedStyle` de QGIS 3.44.

    Esta funcion existe para que los dos caminos no puedan volver a divergir:
    hasta 2026-09-20 `parse_qml` no leia <layerOpacity> (la transparencia de
    capa se perdia entera por la via del plugin) ni avisaba de las etiquetas.

    GOTCHA heredado: en un raster la opacidad NO esta en <layerOpacity> (que no
    aparece) sino en el atributo `opacity` del <rasterrenderer>.
    """
    etiquetado = _etiquetado(elem, avisos)
    _avisar_perdidas_de_capa(elem, avisos)

    rr_elem = elem.find("pipe/rasterrenderer")
    if rr_elem is not None:
        opacidad = float(rr_elem.get("opacity") or 1.0)
    else:
        # Opacidad de CAPA (no de simbolo): QGIS la guarda 0-1, ArcMap la
        # expresa como transparencia 0-100 (lo traduce el emisor).
        opacidad = float(elem.findtext("layerOpacity") or 1.0)

    escala_min, escala_max = 0.0, 0.0
    if elem.get("hasScaleBasedVisibilityFlag") == "1":
        # Misma convencion en los dos programas: son DENOMINADORES y 0 = sin
        # limite. QGIS `minScale` (el mayor, limite alejado) -> ArcMap
        # MinimumScale; QGIS `maxScale` (el menor, limite acercado) ->
        # MaximumScale. Comprobado en los .qgs reales, donde la capa sin
        # limites sale con minScale=1e+08 y maxScale=0.
        escala_min = float(elem.get("minScale") or 0)
        escala_max = float(elem.get("maxScale") or 0)
    return {"opacidad": opacidad, "escala_min": escala_min,
            "escala_max": escala_max, "etiquetado": etiquetado}


def _capas_desde_estilo(elem, nombre, avisos):
    """Tronco comun de parse_maplayer y parse_qml: el XML del ESTILO -> capas.

    Devuelve la lista de CapaEstilo sin los atributos de capa (los pone
    `_aplicar_cabecera`). Un RuleRenderer da N capas, una por regla.
    """
    rr_elem = elem.find("pipe/rasterrenderer")
    if rr_elem is not None:
        renderer = _renderer_raster(rr_elem, avisos)
        _ajustar_raster(elem, renderer, avisos)
        return [CapaEstilo(nombre=nombre, renderer=renderer, avisos=avisos)]

    rend_elem = elem.find("renderer-v2")
    if rend_elem is None:
        raise SimbologiaNoSoportada(
            u"capa '%s' sin renderer (ni <renderer-v2> ni "
            u"<pipe/rasterrenderer>)" % (nombre or u"sin nombre"))

    if rend_elem.get("type") == "RuleRenderer":
        capas = _capas_desde_reglas(rend_elem, nombre, avisos)
    else:
        capas = [CapaEstilo(nombre=nombre,
                            renderer=_renderer_desde_elem(rend_elem, avisos),
                            avisos=avisos)]
    if rend_elem.get("symbollevels") == "1":
        for capa in capas:
            _niveles_de_simbolo(capa)
            if len(capas) > 1:
                capa.avisos.append(
                    u"niveles de simbolo en un estilo por reglas: en ArcMap "
                    u"cada regla es una capa y los niveles solo valen dentro "
                    u"de ella, no entre reglas")
    return capas


def _niveles_de_simbolo(capa):
    """Niveles de simbolo: QGIS pinta la pasada 0 de TODAS las entidades,
    despues la 1... y dentro de cada pasada, simbolo a simbolo en el orden de
    la leyenda. Cada symbol-layer se lleva su puesto en ese orden, que en
    ArcMap es su `MapLevel` (medido por render el 2026-12-17)."""
    hojas = []
    for i, (_, simbolo) in enumerate(_simbolos_de_clase(capa.renderer)):
        for j, hoja in enumerate(getattr(simbolo, "capas", None) or [simbolo]):
            hojas.append((hoja.pasada, i, j, hoja))
    if len(hojas) < 2:
        return
    for nivel, (_, _, _, hoja) in enumerate(sorted(hojas,
                                                   key=lambda h: h[:3])):
        hoja.nivel = nivel
    capa.niveles = True


def _simbolos_de_clase(renderer):
    """Los simbolos que el renderer vectorial dibuja -> [(etiqueta, simbolo)].
    Vacio en raster y servicios, que no tienen simbolos de QGIS."""
    if isinstance(renderer, RendererSimple):
        return [(renderer.label, renderer.simbolo)]
    if isinstance(renderer, RendererValoresUnicos):
        pares = [(c.label or c.valor, c.simbolo) for c in renderer.clases]
        if renderer.default_simbolo is not None:
            pares.append((renderer.default_label or u"resto",
                          renderer.default_simbolo))
        return pares
    if isinstance(renderer, RendererGraduado):
        return [(r.label, r.simbolo) for r in renderer.rangos]
    return []


def _opacidad_de_simbolos(capa):
    """Opacidad de SIMBOLO (`alpha` del <symbol>) -> transparencia de CAPA.

    ArcMap no tiene opacidad por simbolo, pero si TODOS los simbolos que se
    dibujan llevan la misma `o`, pintar cada uno a `o` es lo mismo que pintar
    la capa a `o` (salvo donde se solapan entidades: ahi QGIS acumula color y
    ArcMap no). Se multiplica por la opacidad de capa que ya hubiera:
    transparencia = 1 - opacidad_capa * o.

    Si difieren entre clases no hay transparencia de capa que lo reproduzca:
    los simbolos salen opacos y se avisa. Hasta 2026-10-10 se avisaba
    siempre, con la redaccion "ArcMap lo pinta opaco", que se leia como falsa
    al ver la capa translucida por su transparencia de capa.
    """
    pares = _simbolos_de_clase(capa.renderer)
    opacidades = sorted(set(round(s.opacidad, 6) for _, s in pares))
    if not opacidades or opacidades == [1.0]:
        return
    if len(opacidades) == 1:
        capa.opacidad *= opacidades[0]
        capa.avisos.append(
            u"opacidad de simbolo %g, la misma en todas las clases: se emite "
            u"como transparencia de CAPA (%d%%). Se ve igual salvo donde se "
            u"solapan entidades: QGIS acumula el color y ArcMap no"
            % (opacidades[0], int(round((1.0 - capa.opacidad) * 100))))
        return
    capa.avisos.append(
        u"simbolos con opacidades distintas segun la clase (%s): ArcMap no "
        u"tiene opacidad por simbolo, asi que todas las clases salen OPACAS. "
        u"La transparencia de CAPA si viaja, pero es una sola para todas"
        % u", ".join(u"'%s' %g" % (etiqueta or u"?", s.opacidad)
                     for etiqueta, s in pares))


def _aplicar_cabecera(capas, cabecera, datasource=None, defquery=None):
    """Pega los atributos de capa a cada CapaEstilo (tambien a las de reglas)."""
    for capa in capas:
        capa.opacidad = cabecera["opacidad"]
        _opacidad_de_simbolos(capa)
        capa.escala_min = cabecera["escala_min"]
        capa.escala_max = cabecera["escala_max"]
        capa.etiquetado = cabecera.get("etiquetado")
        if datasource is not None:
            capa.datasource = datasource
        # La def-query de la CAPA acota a todas las reglas.
        capa.defquery = combinar_defquery(defquery, capa.defquery)
    return capas


def _parametros_uri(datasource):
    """URI de proveedor de QGIS (`clave=valor&clave=valor`) -> lista de pares,
    en orden y con las claves repetidas (`layers=` y `styles=` lo son)."""
    pares = []
    for trozo in (datasource or u"").split(u"&"):
        clave, _, valor = trozo.partition(u"=")
        if clave:
            pares.append((clave, _unquote(valor)))
    return pares


def _servicio_wms(maplayer_elem, nombre, avisos):
    """<maplayer> con proveedor `wms` -> ServicioWMS o ServicioWMTS."""
    return servicio_desde_datasource(maplayer_elem.findtext("datasource"),
                                     nombre, avisos)


def _wmts_desde_gettile(url):
    """URL de teselas XYZ que es en realidad un GetTile de WMTS en forma KVP
    (`...?SERVICE=WMTS&REQUEST=GetTile&LAYER=...&TILEMATRIXSET=...&
    TileMatrix={z}...`) -> ServicioWMTS contra la URL base; None si no lo es.

    Es una forma habitual de cargar un WMTS en QGIS como XYZ (el PNOA del IGN
    circula asi). Solo se reconoce la forma KVP: lleva servicio, capa y
    matriz por su nombre. La REST (`.../wmts/1.0.0/capa/estilo/matriz/{z}/
    {y}/{x}.jpg`) no dice donde esta el GetCapabilities y no se adivina."""
    base, _, consulta = (url or u"").partition(u"?")
    if not consulta:
        return None
    params = dict((k.lower(), v) for k, v in
                  (trozo.partition(u"=")[::2] for trozo in consulta.split(u"&"))
                  if k)
    if params.get(u"service", u"").upper() != u"WMTS" or \
            params.get(u"request", u"").lower() != u"gettile" or \
            not params.get(u"layer") or not params.get(u"tilematrixset"):
        return None
    return ServicioWMTS(url=base, capa=params[u"layer"],
                        matriz=params[u"tilematrixset"],
                        estilo=params.get(u"style") or None,
                        formato=params.get(u"format") or None)


#: WMTS que ArcMap 10.5 conecta y de los que pide las teselas correctas, pero
#: que NO dibuja. Medido el 2026-11-27 con un proxy entre ArcMap y el IGN:
#: piden y reciben (200, image/jpeg) las teselas justas y la ventana sale en
#: blanco. Con el mismo emisor, el World Imagery de Esri y `mapa-raster` e
#: `ign-base` del IGN si pintan. Descartados: CRS en forma URN, notacion
#: cientifica del GetCapabilities y el JPEG. La causa no esta aislada.
#: -> (servicio sin esquema ni consulta, alternativa que si pinta)
_WMTS_QUE_ARCMAP_NO_PINTA = (
    (u"www.ign.es/wmts/pnoa-ma",
     u"el WMS https://www.ign.es/wms-inspire/pnoa-ma (capa "
     u"OI.OrthoimageCoverage)"),
)


def _servicio_sin_esquema(url):
    """URL de un servicio -> `host/ruta` para comparar: sin http(s), sin la
    consulta (una conexion de QGIS guarda la URL del GetCapabilities, con
    `?request=GetCapabilities&service=WMTS`) y en minusculas."""
    ruta = (url or u"").partition(u"?")[0].strip().lower()
    return re.sub(u"^https?://", u"", ruta).rstrip(u"/")


def _avisar_wmts_que_no_pinta(wmts, avisos):
    for servicio, alternativa in _WMTS_QUE_ARCMAP_NO_PINTA:
        if _servicio_sin_esquema(wmts.url) == servicio:
            avisos.append(
                u"el WMTS %s conecta en ArcMap 10.5 pero NO se dibuja (medido: "
                u"ArcMap pide y recibe las teselas y la vista sale en blanco). "
                u"Para verlo en ArcMap, cargalo en QGIS como %s y vuelve a "
                u"convertir" % (wmts.url, alternativa))


def servicio_desde_datasource(datasource, nombre, avisos):
    """Origen de datos del proveedor `wms` de QGIS (el `<datasource>` del
    .qgs o el `layer.source()` de la capa viva) -> ServicioWMS o ServicioWMTS
    (el mismo proveedor sirve los dos); SimbologiaNoSoportada si es un XYZ
    (salvo que su URL sea un GetTile de WMTS, ver `_wmts_desde_gettile`).

    `nombre` falta en la via del plugin (el .qml no lo trae y el emisor lo
    pone despues): los mensajes dicen entonces «la capa», no «'None'»."""
    nombre = u"'%s'" % nombre if nombre else u"la capa"
    pares = _parametros_uri(datasource)
    params = dict(pares)
    url = params.get(u"url")
    if params.get(u"type") == u"xyz":
        wmts = _wmts_desde_gettile(url)
        if wmts is not None:
            avisos.append(
                u"%s es una capa XYZ de QGIS, pero su URL es un GetTile de "
                u"WMTS: se emite como capa WMTS (capa %s, matriz %s) contra "
                u"el GetCapabilities de %s" % (nombre, wmts.capa, wmts.matriz,
                                                wmts.url))
            _avisar_wmts_que_no_pinta(wmts, avisos)
            return wmts
        pista = u""
        if u"wmts" in (url or u"").lower():
            pista = (u". Su URL parece un WMTS en forma REST, de la que no se "
                     u"deduce el GetCapabilities: anadela en QGIS como WMTS")
        raise SimbologiaNoSoportada(
            u"%s es una capa de teselas XYZ (%s): ArcMap 10.5 no tiene un "
            u"tipo de capa para ellas%s" % (nombre, url, pista))
    if not url:
        raise SimbologiaNoSoportada(u"capa WMS %s sin url= en el origen de "
                                    u"datos" % nombre)
    capas = [v for k, v in pares if k == u"layers" and v]
    if not capas:
        raise SimbologiaNoSoportada(u"capa WMS %s sin layers=: no se sabe "
                                    u"que subcapas encender" % nombre)
    if params.get(u"tileMatrixSet"):
        # WMTS: una capa y una matriz de teselas (QGIS no pide mas de una).
        if len(capas) > 1:
            raise SimbologiaNoSoportada(
                u"WMTS %s con varias capas (%s): un WMTS sirve una"
                % (nombre, u", ".join(capas)))
        wmts = ServicioWMTS(url=url, capa=capas[0],
                            matriz=params[u"tileMatrixSet"],
                            estilo=params.get(u"styles") or None,
                            formato=params.get(u"format"))
        _avisar_wmts_que_no_pinta(wmts, avisos)
        return wmts
    estilos = [v for k, v in pares if k == u"styles"]
    if any(estilos):
        avisos.append(u"estilos WMS (%s) no trasladados: ArcMap pide cada "
                      u"subcapa con su estilo por defecto"
                      % u", ".join(e for e in estilos if e))
    if params.get(u"authcfg") or params.get(u"username"):
        avisos.append(u"el servicio usa credenciales en QGIS: el .lyr no las "
                      u"lleva y ArcMap las pedira al conectar")
    return ServicioWMS(url=url, capas=capas, estilos=estilos,
                       formato=params.get(u"format"), crs=params.get(u"crs"))


def parse_maplayer(maplayer_elem):
    """<maplayer> de un .qgs -> LISTA de CapaEstilo.

    Es una lista porque un RuleRenderer de QGIS se traduce a N capas de ArcMap
    (una por regla, con definition query).
    """
    nombre = maplayer_elem.findtext("layername") or u"sin_nombre"
    avisos = []
    if maplayer_elem.findtext("provider") == u"wms":
        capa = CapaEstilo(nombre=nombre, renderer=None, avisos=avisos)
        capa.servicio = _servicio_wms(maplayer_elem, nombre, avisos)
        return _aplicar_cabecera([capa], _cabecera_capa(maplayer_elem, avisos))
    _exigir_proveedor(maplayer_elem.findtext("provider"))
    ruta, defquery_ds = _partir_datasource(
        maplayer_elem.findtext("datasource"), avisos)
    defquery = maplayer_elem.findtext("subsetstring") or defquery_ds or None

    cabecera = _cabecera_capa(maplayer_elem, avisos)
    capas = _capas_desde_estilo(maplayer_elem, nombre, avisos)
    return _aplicar_cabecera(capas, cabecera, datasource=ruta,
                             defquery=defquery)


def parse_qml(ruta_qml):
    """Un .qml exportado por QGIS (`saveNamedStyle` de la capa viva).

    Un .qml es solo estilo: no trae ni nombre ni dato ni def-query (el llamador
    los conoce: es la via principal del plugin, ADR-001). SI trae, en cambio,
    los atributos de capa de la cabecera (opacidad, etiquetas, escalas), que se
    leen con el mismo codigo que en el .qgz (`_cabecera_capa`).
    """
    raiz = ET.parse(ruta_qml).getroot()
    avisos = []
    cabecera = _cabecera_capa(raiz, avisos)
    capas = _capas_desde_estilo(raiz, None, avisos)
    return _aplicar_cabecera(capas, cabecera)


def parse_servicio_qml(ruta_qml, datasource):
    """Capa de servicio VIVA (la via del plugin): el .qml de `saveNamedStyle`
    trae opacidad y escalas pero no el origen, que llega aparte (el
    `layer.source()`). -> lista con una CapaEstilo con `servicio`."""
    raiz = ET.parse(ruta_qml).getroot()
    avisos = []
    cabecera = _cabecera_capa(raiz, avisos)
    capa = CapaEstilo(nombre=None, renderer=None, avisos=avisos)
    capa.servicio = servicio_desde_datasource(datasource, None, avisos)
    return _aplicar_cabecera([capa], cabecera)


def _raiz_qgs(ruta_qgz):
    zf = zipfile.ZipFile(ruta_qgz)
    try:
        nombre_qgs = [n for n in zf.namelist() if n.lower().endswith(".qgs")][0]
        return ET.fromstring(zf.read(nombre_qgs))
    finally:
        zf.close()


def parse_qgz(ruta_qgz, nombre_capa):
    """Extrae el estilo de una capa concreta de un proyecto .qgz.

    Devuelve lista de CapaEstilo (ver parse_maplayer).
    """
    raiz = _raiz_qgs(ruta_qgz)
    candidatas = [ml for ml in raiz.iter("maplayer")
                  if ml.findtext("layername") == nombre_capa]
    if not candidatas:
        raise KeyError(u"capa '%s' no encontrada en %s" % (nombre_capa, ruta_qgz))
    capas = parse_maplayer(candidatas[0])
    if len(candidatas) > 1:
        # Un .qgz puede repetir el nombre de capa (el fixture trae 04_ZAR dos
        # veces). Se usa la primera, pero el usuario tiene que saberlo.
        for capa in capas:
            capa.avisos.append(
                u"el proyecto tiene %d capas llamadas '%s': se usa la primera"
                % (len(candidatas), nombre_capa))
    return capas
