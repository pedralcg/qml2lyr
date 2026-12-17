# -*- coding: utf-8 -*-
"""Emisor: modelo intermedio -> .lyr de ArcMap 10.5.

Ejecutar SIEMPRE con el Python 2.7 de ArcGIS 10.5:
    C:\\Python27\\ArcGIS10.5\\python.exe

Metodo hibrido obligatorio (ver CLAUDE.md): arcpy crea la .lyr base
(ShapefileWorkspaceFactory.OpenFromFile falla siempre en standalone,
COMError 0x80041068) y ArcObjects solo intercambia el renderer.

Unidades: el modelo ya viaja en puntos (lo convierte el parser, que es quien
ve la unidad declarada por QGIS). Aqui no se convierte nada.
"""
import sys
sys.coinit_flags = 2  # antes de importar comtypes
import os
import traceback
import _winreg

import contextlib
import hashlib
import json
import re as _re

from modelo import (SimboloRelleno, SimboloLinea, SimboloMarcador,
                    SimboloMarcadorCaracter, SimboloTramado, SimboloImagen, SimboloMultiCapa,
                    SimboloRellenoMarcadores, SimboloMultiCapaLinea,
                    SimboloMultiCapaMarcador,
                    RendererSimple, RendererValoresUnicos, RendererGraduado,
                    RendererRasterValoresUnicos, RendererRasterCortes,
                    RendererRasterEstirado, RendererRasterRGB,
                    ServicioWMTS,
                    SimbologiaNoSoportada)

# Directorio temporal de la emision en curso: lo fija emitir() y lo consume la
# rama de relleno con imagen de _simbolo() (necesita volcar el PNG a fichero,
# porque CreateFillSymbolFromFile solo acepta rutas). La emision es en serie
# por la regla COM, asi que un estado de modulo es seguro.
_TMP = {"dir": None}

# esriIPictureType por formato de imagen.
_PICTURE_TYPES = {"bmp": "esriIPictureBitmap", "emf": "esriIPictureEMF",
                  "gif": "esriIPictureGIF", "jpg": "esriIPictureJPG",
                  "png": "esriIPicturePNG"}

_RENDERERS_RASTER = (RendererRasterValoresUnicos, RendererRasterCortes,
                     RendererRasterEstirado, RendererRasterRGB)

# Color con el que se emite un relleno hueco: gris claro totalmente
# transparente (convencion heredada del motor validado a mano).
_HUECO_RGB = (240, 240, 240)

_inicializado = {"ok": False}


# Unica version soportada (decision del 2026-12-13): las rutas, las OLB y las
# mediciones de este motor son de la 10.5.
_VERSION_ARCGIS = u"10.5"
_CLAVE_ESRI = u"SOFTWARE\\Wow6432Node\\ESRI"
# El Python de ArcGIS vive en ...\ArcGIS10.x: dice de que version es.
_PREFIJO_PYTHON = sys.prefix


class VersionNoSoportada(Exception):
    """No esta ArcGIS Desktop 10.5, o el Python es el de otra version."""


def _versiones_instaladas():
    """Versiones de ArcGIS Desktop 10.x en el registro: [u"10.5"]."""
    versiones = []
    try:
        clave = _winreg.OpenKey(_winreg.HKEY_LOCAL_MACHINE, _CLAVE_ESRI)
        for i in range(_winreg.QueryInfoKey(clave)[0]):
            m = _re.match(u"^Desktop(10\\.\\d+)$", _winreg.EnumKey(clave, i))
            if m:
                versiones.append(_u(m.group(1)))
    except WindowsError:
        pass  # sin la clave de ESRI: no hay ninguna
    return sorted(versiones)


def _dir_instalacion():
    """Carpeta de ArcGIS Desktop 10.5, o VersionNoSoportada diciendo que hay."""
    try:
        clave = _winreg.OpenKey(_winreg.HKEY_LOCAL_MACHINE, u"%s\\Desktop%s"
                                % (_CLAVE_ESRI, _VERSION_ARCGIS))
        return _u(_winreg.QueryValueEx(clave, "InstallDir")[0])
    except WindowsError:
        otras = [v for v in _versiones_instaladas() if v != _VERSION_ARCGIS]
        raise VersionNoSoportada(
            u"qml2lyr solo funciona con ArcGIS Desktop %s, y en este equipo %s"
            % (_VERSION_ARCGIS, u"esta instalada la %s" % u", ".join(otras)
               if otras else u"no esta instalado"))


def _comprobar_version():
    """VersionNoSoportada si el Python o ArcGIS no son de la 10.5. Sin esto,
    el fallo era un `[Error 2]` que no decia de que version se trataba."""
    m = _re.search(u"ArcGIS(?:x64)?(10\\.\\d+)", _u(_PREFIJO_PYTHON))
    if m and m.group(1) != _VERSION_ARCGIS:
        raise VersionNoSoportada(
            u"qml2lyr solo funciona con ArcGIS Desktop %s, y este Python (%s) "
            u"es el de la %s" % (_VERSION_ARCGIS, _u(_PREFIJO_PYTHON),
                                 m.group(1)))
    _dir_instalacion()


def _lib_path():
    return _dir_instalacion() + u"com\\"


def _init_arcobjects():
    """Carga OLBs e inicializa licencia. Idempotente."""
    if _inicializado["ok"]:
        return
    from comtypes.client import GetModule, CreateObject
    for olb in ["esriSystem.olb", "esriGeometry.olb", "esriDisplay.olb",
                "esriGeoDatabase.olb", "esriCarto.olb"]:
        GetModule(_lib_path() + olb)
    import comtypes.gen.esriSystem as S
    estado = CreateObject(S.AoInitialize, interface=S.IAoInitialize).Initialize(
        S.esriLicenseProductCodeAdvanced)
    # Sin licencia Advanced no se aborta (puede bastar la de arcpy), pero si
    # luego falla algo, el error lo dice (`_nota_licencia`).
    _inicializado["sin_licencia"] = None if estado in (
        S.esriLicenseCheckedOut, S.esriLicenseAlreadyInitialized) else estado
    _inicializado["ok"] = True


def _nota_licencia():
    """Coletilla para el error de una capa si ArcGIS no dio la licencia."""
    estado = _inicializado.get("sin_licencia")
    if estado is None:
        return u""
    return (u". Ademas, ArcGIS no dio la licencia Advanced (estado %s): qml2lyr "
            u"solo funciona con ArcGIS Desktop %s y su licencia"
            % (estado, _VERSION_ARCGIS))


def _mods():
    import comtypes.gen.esriDisplay as D
    import comtypes.gen.esriCarto as CA
    return D, CA


def _nobj(clase, interfaz):
    from comtypes.client import CreateObject
    return CreateObject(clase, interface=interfaz)


def _qi(obj, interfaz):
    """QueryInterface de SONDEO: None si el objeto no expone la interfaz.

    Solo para preguntar "¿eres esto?" (lyr_dump lo usa para identificar el
    tipo de simbolo). Si la conversion es obligatoria, usar _qi_exig: un None
    colado en un Renderer da un .lyr roto sin ruido.
    """
    try:
        return obj.QueryInterface(interfaz)
    except Exception:
        return None


def _qi_exig(obj, interfaz):
    """QueryInterface OBLIGATORIO: revienta si el objeto no expone la interfaz."""
    convertido = _qi(obj, interfaz)
    if convertido is None:
        raise SimbologiaNoSoportada(
            u"%s no expone %s (ArcObjects)"
            % (type(obj).__name__, getattr(interfaz, "__name__", interfaz)))
    return convertido


def _color(rgb, alpha=255):
    D, _ = _mods()
    c = _nobj(D.RgbColor, D.IRgbColor)
    c.Red, c.Green, c.Blue = rgb
    c.Transparency = alpha
    if alpha == 0:
        c.NullColor = True
    return c


def _color_o_nulo(rgb):
    """Color de RELLENO de un marcador: `rgb=None` es un relleno invisible
    (alfa 0 en QGIS) y sale como NullColor, de modo que ArcMap dibuja solo el
    borde. Solo para los marcadores: en el resto, un rgb None es un cableado
    roto y `_color` revienta."""
    if rgb is None:
        return _color((0, 0, 0), alpha=0)
    return _color(rgb)


# Trama de relleno QGIS -> nombre del miembro esriSimpleFillStyle.
_TRAMAS_RELLENO_AO = {"horizontal": "esriSFSHorizontal",
                      "vertical": "esriSFSVertical",
                      "cross": "esriSFSCross",
                      "b_diagonal": "esriSFSBackwardDiagonal",
                      "f_diagonal": "esriSFSForwardDiagonal",
                      "diagonal_x": "esriSFSDiagonalCross"}

# esriSimpleLineStyle (valores leidos del OLB de ArcGIS 10.5, 2026-09-20).
# Los nombres son los de QGIS, con espacios ("dash dot", no "dashdot").
_ESTILOS_LINEA = {"solid": 0, "dash": 1, "dot": 2, "dash dot": 3,
                  "dash dot dot": 4}
_ESTILOS_MARCADOR = {"circulo": 0, "cuadrado": 1, "cruz": 2, "equis": 3,
                     "diamante": 4}  # esriSMS*


def _enum(tabla, clave, que):
    """Traduce un nombre del modelo a su enum de ArcObjects, o revienta.

    Un `.get(clave, por_defecto)` silencioso esconde un cableado roto: si el
    parser empieza a aceptar un estilo que aqui no esta mapeado, el .lyr sale
    con el estilo por defecto y nadie se entera. Mejor fallar y saltar la capa.
    """
    if clave not in tabla:
        raise SimbologiaNoSoportada(
            u"%s '%s' sin equivalente en ArcMap (mapeados: %s)"
            % (que, clave, u", ".join(sorted(tabla))))
    return tabla[clave]


def _linea_simple(rgb, width_pt, style):
    """-> ISimpleLineSymbol ya configurado."""
    D, _ = _mods()
    ls = _nobj(D.SimpleLineSymbol, D.ISimpleLineSymbol)
    if style == "no":
        ls.Style = D.esriSLSNull
    else:
        ls.Style = _enum(_ESTILOS_LINEA, style, u"estilo de linea")
        ls.Color = _color(rgb)
        ls.Width = float(width_pt)
    return ls


# Extremo y union de QGIS -> esriLineCapStyle / esriLineJoinStyle (medido por
# render el 2026-12-17: las nueve combinaciones se ven como en QGIS).
_EXTREMOS_LINEA = {"flat": 0, "round": 1, "square": 2}
_UNIONES_LINEA = {"miter": 0, "round": 1, "bevel": 2}


def _linea(linea):
    """SimboloLinea o Contorno -> ILineSymbol. La linea simple de ArcMap tiene
    siempre extremos y uniones redondos: si el parser pide otros, va una
    cartografica."""
    D, _ = _mods()
    if linea.extremo is None and linea.union is None:
        return _qi_exig(_linea_simple(linea.rgb, linea.width_pt, linea.style),
                        D.ILineSymbol)
    cl = _nobj(D.CartographicLineSymbol, D.ICartographicLineSymbol)
    cl.Color = _color(linea.rgb)
    cl.Width = float(linea.width_pt)
    cl.Cap = _enum(_EXTREMOS_LINEA, linea.extremo, u"extremo de linea")
    cl.Join = _enum(_UNIONES_LINEA, linea.union, u"union de linea")
    return _qi_exig(cl, D.ILineSymbol)


def _contorno(contorno):
    """modelo.Contorno -> ILineSymbol para usar como borde."""
    return _linea(contorno)


def _volcar_imagen(imagen_bytes, formato):
    """Escribe los bytes de la imagen a un fichero temporal y devuelve su ruta.

    CreateFillSymbolFromFile solo acepta rutas, no bytes. Se nombra por hash del
    contenido: varias categorias comparten la misma textura y asi se escribe
    una sola vez.
    """
    if _TMP["dir"] is None:
        raise SimbologiaNoSoportada(
            u"relleno con imagen sin directorio temporal (bug del emisor)")
    nombre = "img_%s.%s" % (hashlib.md5(imagen_bytes).hexdigest()[:12], formato)
    ruta = os.path.join(_TMP["dir"], nombre)
    if not os.path.exists(ruta):
        f = open(ruta, "wb")
        try:
            f.write(imagen_bytes)
        finally:
            f.close()
    return ruta


def _simbolo_imagen(simbolo):
    """SimboloImagen -> IPictureFillSymbol con la imagen teselada."""
    D, _ = _mods()
    tipo_nombre = _PICTURE_TYPES.get(simbolo.formato)
    if tipo_nombre is None:
        raise SimbologiaNoSoportada(
            u"formato de imagen '%s' no soportado por ArcMap" % simbolo.formato)
    ruta = _volcar_imagen(simbolo.imagen_bytes, simbolo.formato)
    pf = _nobj(D.PictureFillSymbol, D.IPictureFillSymbol)
    pf.CreateFillSymbolFromFile(getattr(D, tipo_nombre), ruta)
    if simbolo.angulo:
        pf.Angle = float(simbolo.angulo)
    relleno = _qi_exig(pf, D.IFillSymbol)
    if getattr(simbolo, "color", None) is not None:
        # BMP de 1 bit (trama `dense`): IFillSymbol.Color pinta los pixeles a
        # 1 y un BackgroundColor nulo deja los pixeles a 0 transparentes.
        # Medido por render el 2026-10-10 sobre una capa roja: 0 % de blanco.
        relleno.Color = _color(simbolo.color)
        pf.BackgroundColor = _color(_HUECO_RGB, alpha=0)
    relleno.Outline = _contorno(simbolo.contorno)
    return pf


def _simbolo(simbolo):
    """Cualquier simbolo del modelo -> ISymbol de ArcObjects, con su nivel si
    la capa usa niveles de simbolo."""
    D, _ = _mods()
    nivel = simbolo.nivel
    if any(c.nivel is not None for c in getattr(simbolo, "capas", ())):
        nivel = -1  # multicapa: manda el nivel de cada una de sus capas
    ao = _simbolo_sin_nivel(simbolo)
    if nivel is not None:
        _qi_exig(ao, D.IMapLevel).MapLevel = nivel
    return ao


def _simbolo_sin_nivel(simbolo):
    D, _ = _mods()

    if isinstance(simbolo, SimboloRelleno):
        fs = _nobj(D.SimpleFillSymbol, D.ISimpleFillSymbol)
        if simbolo.style == "no":
            fs.Style = D.esriSFSSolid
            fs.Color = _color(_HUECO_RGB, alpha=0)
        elif simbolo.style == "solid":
            fs.Style = D.esriSFSSolid
            fs.Color = _color(simbolo.rgb)
        else:
            # Tramado: el estilo esriSFS pinta las lineas del patron con Color.
            fs.Style = getattr(D, _enum(_TRAMAS_RELLENO_AO, simbolo.style,
                                        u"trama de relleno"))
            fs.Color = _color(simbolo.rgb)
        fs.Outline = _contorno(simbolo.contorno)
        return _qi_exig(fs, D.ISymbol)

    if isinstance(simbolo, SimboloLinea):
        return _qi_exig(_linea(simbolo), D.ISymbol)

    if isinstance(simbolo, SimboloTramado):
        lf = _nobj(D.LineFillSymbol, D.ILineFillSymbol)
        lf.Angle = float(simbolo.angulo)
        lf.Separation = float(simbolo.separacion_pt)
        lf.LineSymbol = _qi_exig(_linea_simple(simbolo.linea.rgb,
                                               simbolo.linea.width_pt,
                                               simbolo.linea.style),
                                 D.ILineSymbol)
        if simbolo.linea.rgb is not None:
            lf.Color = _color(simbolo.linea.rgb)
        _qi_exig(lf, D.IFillSymbol).Outline = _contorno(simbolo.contorno)
        return _qi_exig(lf, D.ISymbol)

    if isinstance(simbolo, SimboloMultiCapa):
        ml = _nobj(D.MultiLayerFillSymbol, D.IMultiLayerFillSymbol)
        # ORDEN (comprobado): AddLayer INSERTA EN EL INDICE 0, no apila al
        # final; Layer[0] es la ultima anyadida. En ArcObjects el indice 0 es
        # la capa de delante (por eso AddLayer la pone ahi), igual que la
        # ultima symbol-layer de QGIS es la de encima. Anyadir en el orden de
        # QGIS deja, pues, el dibujado correcto — y el volcado sale invertido
        # respecto al .qgz, que es lo esperado.
        for capa in simbolo.capas:
            ml.AddLayer(_qi_exig(_simbolo(capa), D.IFillSymbol))
        return _qi_exig(ml, D.ISymbol)

    if isinstance(simbolo, SimboloMultiCapaLinea):
        # Mismo gotcha que el relleno: AddLayer inserta en el indice 0 (la
        # capa de ARRIBA). Anyadir en el orden de QGIS deja la ultima
        # symbol-layer de QGIS encima, como alli.
        ml = _nobj(D.MultiLayerLineSymbol, D.IMultiLayerLineSymbol)
        for capa in simbolo.capas:
            ml.AddLayer(_qi_exig(_simbolo(capa), D.ILineSymbol))
        return _qi_exig(ml, D.ISymbol)

    if isinstance(simbolo, SimboloMultiCapaMarcador):
        ml = _nobj(D.MultiLayerMarkerSymbol, D.IMultiLayerMarkerSymbol)
        for capa in simbolo.capas:
            ml.AddLayer(_qi_exig(_simbolo(capa), D.IMarkerSymbol))
        return _qi_exig(ml, D.ISymbol)

    if isinstance(simbolo, SimboloImagen):
        return _qi_exig(_simbolo_imagen(simbolo), D.ISymbol)

    if isinstance(simbolo, SimboloRellenoMarcadores):
        mf = _nobj(D.MarkerFillSymbol, D.IMarkerFillSymbol)
        mf.Style = D.esriMFSGrid
        mf.MarkerSymbol = _qi_exig(_simbolo(simbolo.marcador), D.IMarkerSymbol)
        propiedades = _qi_exig(mf, D.IFillProperties)
        propiedades.XSeparation = float(simbolo.sep_x_pt)
        propiedades.YSeparation = float(simbolo.sep_y_pt)
        propiedades.XOffset = float(simbolo.desfase_x_pt)
        propiedades.YOffset = float(simbolo.desfase_y_pt)
        _qi_exig(mf, D.IFillSymbol).Outline = _contorno(simbolo.contorno)
        return _qi_exig(mf, D.ISymbol)

    if isinstance(simbolo, SimboloMarcador):
        ms = _nobj(D.SimpleMarkerSymbol, D.ISimpleMarkerSymbol)
        ms.Style = _enum(_ESTILOS_MARCADOR, simbolo.forma, u"forma de marcador")
        ms.Color = _color_o_nulo(simbolo.rgb)
        ms.Size = float(simbolo.size_pt)
        # Rotacion: ISimpleMarkerSymbol expone Angle y el .lyr la conserva
        # (verificado por ida y vuelta el 2026-09-20). Solo se toca si hay
        # angulo, para no escribir un 0 donde antes no se escribia nada.
        if getattr(simbolo, "angulo", 0):
            ms.Angle = _angulo_arcmap(simbolo.angulo)
        if simbolo.contorno_pt and simbolo.contorno_pt > 0:
            ms.Outline = True
            ms.OutlineColor = _color(simbolo.contorno_rgb)
            ms.OutlineSize = float(simbolo.contorno_pt)
        else:
            ms.Outline = False
        return _qi_exig(ms, D.ISymbol)

    if isinstance(simbolo, SimboloMarcadorCaracter):
        relleno = _marcador_caracter(simbolo.fuente, simbolo.char_relleno,
                                     simbolo.size_pt, simbolo.rgb,
                                     simbolo.angulo)
        if simbolo.contorno_rgb is not None and simbolo.contorno_pt > 0:
            # Borde = HALO del glifo relleno (IMask). Superponer el glifo
            # hueco de la fuente se descuadraba (visto por render,
            # 2026-09-24); el halo rodea la forma exacta y respeta el grosor.
            # IMask no lo expone CharacterMarkerSymbol sino el multicapa
            # (sondeado 2026-09-24): el glifo va dentro de uno de una capa.
            ml = _nobj(D.MultiLayerMarkerSymbol, D.IMultiLayerMarkerSymbol)
            ml.AddLayer(_qi_exig(relleno, D.IMarkerSymbol))
            relleno = ml
            mascara = _qi_exig(relleno, D.IMask)
            mascara.MaskStyle = D.esriMSHalo
            mascara.MaskSize = float(simbolo.contorno_pt)
            halo = _nobj(D.SimpleFillSymbol, D.ISimpleFillSymbol)
            halo.Style = D.esriSFSSolid
            halo.Color = _color(simbolo.contorno_rgb)
            sin_borde = _nobj(D.SimpleLineSymbol, D.ISimpleLineSymbol)
            sin_borde.Style = D.esriSLSNull
            halo.Outline = sin_borde
            mascara.MaskSymbol = _qi_exig(halo, D.IFillSymbol)
        return _qi_exig(relleno, D.ISymbol)

    raise SimbologiaNoSoportada(
        u"simbolo %s sin emisor" % type(simbolo).__name__)


def _marcador_caracter(fuente, codigo, size_pt, rgb, angulo):
    """-> ICharacterMarkerSymbol con un glifo de `fuente`."""
    D, _ = _mods()
    from comtypes.client import CreateObject
    import comtypes.gen.stdole as stdole
    font = CreateObject(stdole.StdFont, interface=stdole.IFontDisp)
    font.Name = fuente
    cm = _nobj(D.CharacterMarkerSymbol, D.ICharacterMarkerSymbol)
    cm.Font = font
    cm.CharacterIndex = int(codigo)
    cm.Color = _color_o_nulo(rgb)
    cm.Size = float(size_pt)
    if angulo:
        cm.Angle = _angulo_arcmap(angulo)
    return cm


def _angulo_arcmap(angulo_qgis):
    """Rotacion de marcador QGIS -> IMarkerSymbol.Angle.

    QGIS gira los marcadores en sentido HORARIO y ArcMap en ANTIHORARIO
    (visto por render el 2026-09-24: un triangulo a 30 grados apunta a la
    izquierda en QGIS y a la derecha en ArcMap). Hasta entonces se copiaba el
    angulo tal cual; el unico caso con test era un cuadrado a 45, simetrico,
    que se ve igual girado en los dos sentidos.
    """
    return (-float(angulo_qgis)) % 360.0


# Locales con los que se escribe cada valor decimal: el de la maquina primero
# (el que ArcMap compone aqui), y despues los dos separadores que existen,
# coma (es-ES) y punto (en-US), para que el .lyr case en cualquier ArcMap.
_LCID_USUARIO, _LCID_ES, _LCID_EN = 0x0400, 0x0C0A, 0x0409


def _texto_variant(numero, simple, lcid):
    """Texto que da COM a un numero, como lo compone ArcMap para casarlo
    con el valor de una clase de un UniqueValueRenderer.

    Medido el 2026-12-13 (`SymbolByFeature`, GDB y shapefile, es-ES): ArcMap
    escribe un Double con 15 cifras y uno Float con 7, con el separador
    decimal del locale y el exponente en mayuscula («0,3», «0,666666666666667»,
    «1,234568E+07», «0,00001»). Es la conversion de VARIANT a texto de
    `oleaut32` (`VarBstrFromR8`/`VarBstrFromR4`): reproduce las 30 grafias
    medidas, incluida «0,00001», que ningun formato de Python daba."""
    import ctypes
    from ctypes import wintypes
    oa = ctypes.windll.oleaut32
    funcion = oa.VarBstrFromR4 if simple else oa.VarBstrFromR8
    funcion.argtypes = [ctypes.c_float if simple else ctypes.c_double,
                        wintypes.DWORD, wintypes.ULONG,
                        ctypes.POINTER(ctypes.c_void_p)]
    oa.SysFreeString.argtypes = [ctypes.c_void_p]
    bstr = ctypes.c_void_p()
    hr = funcion(numero, lcid, 0, ctypes.byref(bstr))
    if hr != 0:
        raise SimbologiaNoSoportada(
            u"no se pudo escribir %r como texto de ArcMap (HRESULT %#x)"
            % (numero, hr & 0xFFFFFFFF))
    try:
        return ctypes.wstring_at(bstr.value)
    finally:
        oa.SysFreeString(bstr)


def _valores_del_dato(ruta_dato, campo, avisos):
    """Valores distintos (float) de un campo del dato, o None si no se leen.

    Hacen falta porque QGIS y ArcMap no siempre LEEN el mismo numero: en un
    shapefile, OGR redondea a los decimales que declara el .dbf (`F 19,11`
    guarda «6.66666666667e-001» y QGIS ve 0.66666666667) y ArcMap lee el
    texto entero (0.666666666667). Medido el 2026-12-13."""
    import arcpy
    try:
        with arcpy.da.SearchCursor(ruta_dato, [campo]) as cursor:
            return set(fila[0] for fila in cursor if fila[0] is not None)
    except Exception as e:
        avisos.append(u"no se pudieron leer los valores del campo '%s' (%s): "
                      u"una clase cuyo valor redondee distinto en QGIS y en "
                      u"ArcMap puede no casar" % (campo, _texto_error(e)))
        return None


def _clases_numericas(renderer_modelo, tipo_campo, avisos, valores_dato=None):
    """Valores de las clases de un categorizado sobre un campo DECIMAL ->
    el texto con el que ArcMap compone el valor de la entidad.

    QGIS escribe «1.5»; ArcMap compone el valor de cada entidad en el locale
    de la maquina que DIBUJA (es-ES: «1,5») y busca la clase por ese texto.
    Hasta la v0.5.1 la clase «1.5» no casaba con nada y salia invisible, sin
    aviso (revision 2026-12-09, R-01). Cada clase lleva ahora su valor en el
    locale de esta maquina y, como referencia (`AddReferenceValue`), en el
    otro separador: el .lyr casa tambien abierto en un ArcMap en ingles.
    `tipo_campo`: "Double" o "Single" (Float: 7 cifras, no 15).

    `valores_dato` (los del campo, `_valores_del_dato`): los que solo difieren
    del de la clase por redondeo (relativo 1e-9) entran tambien como
    referencia, con su grafia de ArcMap."""
    simple = tipo_campo == u"Single"
    vistos = set()
    clases = []
    for clase in renderer_modelo.clases:
        try:
            numero = float(clase.valor)
        except (TypeError, ValueError):
            avisos.append(u"categoria '%s' sobre el campo decimal '%s' no es "
                          u"un numero: no casara con ninguna entidad en "
                          u"ArcMap" % (clase.valor, renderer_modelo.campos[0]))
            clases.append(clase)
            continue
        tolerancia = 1e-9 * max(1.0, abs(numero))
        cercanos = sorted(v for v in (valores_dato or ())
                          if v != numero and abs(v - numero) <= tolerancia)
        grafias = []
        for valor in [numero] + cercanos:
            for lcid in (_LCID_USUARIO, _LCID_ES, _LCID_EN):
                texto = _texto_variant(valor, simple, lcid)
                if texto not in grafias:
                    grafias.append(texto)
        if grafias[0] in vistos:
            avisos.append(u"categorias '%s' y otra anterior son el mismo valor "
                          u"para ArcMap (%s, con %d cifras): se emite solo la "
                          u"primera" % (clase.valor, grafias[0],
                                        7 if simple else 15))
            continue
        grafias = [grafias[0]] + [g for g in grafias[1:] if g not in vistos]
        vistos.update(grafias)
        clase.valor = grafias[0]
        clase.variantes = list(clase.variantes) + grafias[1:]
        clases.append(clase)
    renderer_modelo.clases = clases


def _tipo_de_campo(layer, campo):
    """Tipo de un campo de la capa ("Double", "Single", ...) o None."""
    _, CA = _mods()
    import comtypes.gen.esriGeoDatabase as G
    fc = _qi_exig(layer, CA.IFeatureLayer).FeatureClass
    i = fc.FindField(campo)
    if i < 0:
        return None
    tipo = fc.Fields.Field[i].Type
    if tipo == G.esriFieldTypeDouble:
        return u"Double"
    if tipo == G.esriFieldTypeSingle:
        return u"Single"
    return None


def _renderer(renderer_modelo):
    _, CA = _mods()

    if isinstance(renderer_modelo, RendererSimple):
        r = _nobj(CA.SimpleRenderer, CA.ISimpleRenderer)
        r.Symbol = _simbolo(renderer_modelo.simbolo)
        if renderer_modelo.label:
            r.Label = renderer_modelo.label
        return _qi_exig(r, CA.IFeatureRenderer)

    if isinstance(renderer_modelo, RendererValoresUnicos):
        r = _nobj(CA.UniqueValueRenderer, CA.IUniqueValueRenderer)
        r.FieldCount = len(renderer_modelo.campos)
        for i, campo in enumerate(renderer_modelo.campos):
            r.Field[i] = campo
        if renderer_modelo.separador is not None:
            r.FieldDelimiter = renderer_modelo.separador
        for clase in renderer_modelo.clases:
            r.AddValue(clase.valor, "", _simbolo(clase.simbolo))
            r.Label[clase.valor] = clase.label
            for variante in clase.variantes:
                # Agrupa el valor bajo la clase: mismo simbolo, una sola
                # entrada de leyenda (el "agrupar valores" de ArcMap).
                r.AddReferenceValue(variante, clase.valor)
        if renderer_modelo.default_simbolo is not None:
            r.DefaultSymbol = _simbolo(renderer_modelo.default_simbolo)
            r.UseDefaultSymbol = True
            r.DefaultLabel = renderer_modelo.default_label
        else:
            r.UseDefaultSymbol = False
        return _qi_exig(r, CA.IFeatureRenderer)

    if isinstance(renderer_modelo, RendererGraduado):
        r = _nobj(CA.ClassBreaksRenderer, CA.IClassBreaksRenderer)
        r.Field = renderer_modelo.campo
        rangos = renderer_modelo.rangos
        # BreakCount dimensiona los arrays: fijarlo ANTES de tocar Break/Symbol.
        r.BreakCount = len(rangos)
        r.MinimumBreak = rangos[0].inferior
        for i, rango in enumerate(rangos):
            # ArcMap guarda solo el corte SUPERIOR de cada clase; el inferior
            # es el corte de la clase previa (o MinimumBreak en la primera).
            r.Break[i] = rango.superior
            r.Symbol[i] = _simbolo(rango.simbolo)
            r.Label[i] = rango.label
        return _qi_exig(r, CA.IFeatureRenderer)

    raise SimbologiaNoSoportada(
        u"renderer %s sin emisor" % type(renderer_modelo).__name__)


def _renderer_raster(renderer_modelo, raster, minimo=None, avisos=None,
                     rango=None):
    """Renderer raster del modelo -> IRasterRenderer ya enganchado al raster.

    `minimo`: minimo del raster, para el Break[0] del clasificado."""
    _, CA = _mods()

    if isinstance(renderer_modelo, RendererRasterValoresUnicos):
        uvr = _nobj(CA.RasterUniqueValueRenderer, CA.IRasterUniqueValueRenderer)
        rr = _qi_exig(uvr, CA.IRasterRenderer)
        rr.Raster = raster
        rr.Update()
        uvr.Field = renderer_modelo.campo
        uvr.HeadingCount = 1
        uvr.ClassCount[0] = len(renderer_modelo.clases)
        for i, clase in enumerate(renderer_modelo.clases):
            uvr.AddValue(0, i, str(clase.valor))
            uvr.Label[0, i] = clase.label
            uvr.Symbol[0, i] = _simbolo(clase.simbolo)
        rr.Update()
        return rr

    if isinstance(renderer_modelo, RendererRasterCortes):
        ccr = _nobj(CA.RasterClassifyColorRampRenderer,
                    CA.IRasterClassifyColorRampRenderer)
        rr = _qi_exig(ccr, CA.IRasterRenderer)
        rr.Raster = raster
        ccr.ClassCount = len(renderer_modelo.clases)
        # GOTCHA: hay ClassCount+1 cortes y Break[0] es el MINIMO (este
        # renderer no tiene MinimumBreak, al reves que el vectorial), asi que
        # el techo de la clase i es Break[i+1]. El motor original escribia los
        # techos en Break[0..n-1]: desplazaba todas las clases una posicion,
        # dejaba la ultima vacia y el tramo inferior sin clase. Verificado
        # 2026-07-15 contra los datos.
        #
        # GOTCHA (2026-09-25): los cortes van TODOS antes del primer Update().
        # Con los cortes sin fijar, Update() clasifica el raster por su cuenta
        # y para eso necesita su HISTOGRAMA; unas estadisticas escritas por
        # GDAL/QGIS (.aux.xml sin histograma) le bastan a GetRasterProperties
        # pero no a Update(), que casca con «Error no especificado». Con los
        # cortes puestos no clasifica, no lo necesita y dibuja igual (medido:
        # mismo render con y sin histograma).
        if minimo is None:
            raise RuntimeError(u"sin minimo del raster para el primer corte")
        # Si el primer techo de QGIS queda POR DEBAJO del minimo, esa clase
        # no tiene celdas, pero Break[0] = minimo > Break[1] deja los cortes
        # sin ascender y ArcMap pinta celdas con el color de otra clase
        # (medido por render, R-10). Con Break[0] en el techo, la clase queda
        # vacia (como en QGIS) y sigue en la leyenda.
        ccr.Break[0] = min(minimo, float(renderer_modelo.clases[0].superior))
        for i, clase in enumerate(renderer_modelo.clases):
            ccr.Break[i + 1] = float(clase.superior)
        rr.Update()
        # Etiquetas y simbolos DESPUES del Update(): escribir un Break regenera
        # la etiqueta de su clase, y un Update() sin el previo las rehace todas.
        for i, clase in enumerate(renderer_modelo.clases):
            ccr.Label[i] = clase.label
            ccr.Symbol[i] = _simbolo(clase.simbolo)
        rr.Update()
        return rr

    if isinstance(renderer_modelo, RendererRasterEstirado):
        return _renderer_estirado(renderer_modelo, raster, rango,
                                  avisos if avisos is not None else [])

    if isinstance(renderer_modelo, RendererRasterRGB):
        return _renderer_rgb(renderer_modelo, raster,
                             avisos if avisos is not None else [])

    raise SimbologiaNoSoportada(
        u"renderer raster %s sin emisor" % type(renderer_modelo).__name__)


def _renderer_rgb(renderer_modelo, raster, avisos):
    """RendererRasterRGB -> RasterRGBRenderer. Bandas de QGIS (desde 1) a
    indices de ArcMap (desde 0); estirado MinimumMaximum que reproduce el
    tramo [minimo, maximo] de QGIS por banda ([0, 255] si no hay realce)."""
    _, CA = _mods()
    rgb = _nobj(CA.RasterRGBRenderer, CA.IRasterRGBRenderer)
    rr = _qi_exig(rgb, CA.IRasterRenderer)
    rr.Raster = raster
    import comtypes.gen.esriDataSourcesRaster as DSR
    bandas_raster = _qi(raster, DSR.IRasterBandCollection)
    n_bandas = bandas_raster.Count if bandas_raster is not None else None
    usadas = [b for b in renderer_modelo.bandas if b] + \
        ([renderer_modelo.alfa] if renderer_modelo.alfa else [])
    if n_bandas is not None and max(usadas) > n_bandas:
        raise SimbologiaNoSoportada(
            u"el estilo usa la banda %d y el raster tiene %d"
            % (max(usadas), n_bandas))
    roja, verde, azul = renderer_modelo.bandas
    for usar, indice, banda in ((u"UseRedBand", u"RedBandIndex", roja),
                                (u"UseGreenBand", u"GreenBandIndex", verde),
                                (u"UseBlueBand", u"BlueBandIndex", azul)):
        setattr(rgb, usar, banda is not None)
        if banda is not None:
            setattr(rgb, indice, banda - 1)
    if renderer_modelo.alfa:
        rgb2 = _qi_exig(rgb, CA.IRasterRGBRenderer2)
        rgb2.UseAlphaBand = True
        rgb2.AlphaBandIndex = renderer_modelo.alfa - 1
    # Estirado. RasterRGBRenderer no expone IRasterStretchMinMax: el minimo y
    # maximo por banda van como estadisticas propias (StretchStatsType =
    # GlobalStats + un IArray de StatsHistogram en orden R, G, B). Medido el
    # 2026-09-25 sobre degradados de 256 valores; DEPENDE DEL TIPO DE DATO:
    # - 8 bits: NONE es la identidad (y es lo que hace QGIS sin realce), y
    #   MinimumMaximum estira exactamente entre el min y el max dados.
    # - 16 bits: NONE reparte el color sobre 0-65535 (un 0-255 sale negro), y
    #   MinimumMaximum pinta lineal entre min + 5% y max - 5% del rango dado,
    #   con el min recortado a 0. Se compensa pasando el rango ensanchado
    #   (R = (b - a) / 0.9, min = a - 0.05 R, max = b + 0.05 R); si ese min
    #   baja de 0 no hay compensacion posible y se avisa de lo que pintara.
    # La media y la desviacion tipica no influyen (medido).
    import comtypes.gen.esriGeoDatabase as GDB
    import comtypes.gen.esriSystem as S
    from comtypes.client import CreateObject
    tipo = _qi_exig(raster, DSR.IRasterProps).PixelType
    ocho_bits = tipo in (GDB.PT_UCHAR, GDB.PT_CHAR)
    estirar = _qi_exig(rgb, CA.IRasterStretch2)
    if renderer_modelo.estirado is None and ocho_bits:
        estirar.StretchType = CA.esriRasterStretch_NONE
        rr.Update()
        return rr
    if not ocho_bits and tipo != GDB.PT_USHORT:
        avisos.append(u"RGB sobre datos de tipo %s: el estirado de ArcMap solo "
                      u"se ha medido en 8 y 16 bits sin signo" % tipo)
    estirar.StretchType = CA.esriRasterStretch_MinimumMaximum
    tramos = iter(renderer_modelo.estirado or [])
    estadisticas = CreateObject("esriSystem.Array", interface=S.IArray)
    for color, banda in zip((u"roja", u"verde", u"azul"),
                            renderer_modelo.bandas):
        a, b = (next(tramos) if renderer_modelo.estirado and banda
                else (0.0, 255.0))
        minimo, maximo = a, b
        if not ocho_bits:
            rango = (b - a) / 0.9
            minimo, maximo = a - 0.05 * rango, b + 0.05 * rango
            if minimo < 0 and banda:
                # Recortado a 0 por ArcMap: se conserva el techo.
                minimo, maximo = 0.0, b / 0.95
                avisos.append(
                    u"banda %s: QGIS estira entre %g y %g; con este tipo de "
                    u"dato ArcMap no puede empezar por debajo de %.1f, asi que "
                    u"los valores mas bajos salen algo mas oscuros"
                    % (color, a, b, 0.05 * maximo))
        h = _nobj(DSR.StatsHistogram, DSR.IStatsHistogram)
        h.Min, h.Max = minimo, maximo
        h.Mean, h.StdDev = (a + b) / 2.0, (b - a) / 4.0
        estadisticas.Add(h)
    estirar.StretchStatsType = CA.esriRasterStretchStats_GlobalStats
    estirar.StretchStats = estadisticas
    rr.Update()
    return rr


def _color_qgis(paradas, valor):
    """Color que da QGIS a `valor` con una rampa INTERPOLATED: lineal EN RGB
    entre paradas y, por fuera, el color de la parada del extremo
    (`QgsColorRampShader::shade` sin `clip`; medido por render, R-08)."""
    if valor <= paradas[0].valor:
        return paradas[0].rgb
    if valor >= paradas[-1].valor:
        return paradas[-1].rgb
    for a, b in zip(paradas, paradas[1:]):
        if a.valor <= valor <= b.valor:
            t = (valor - a.valor) / float(b.valor - a.valor) \
                if b.valor > a.valor else 1.0
            return tuple(int(round(ca + (cb - ca) * t))
                         for ca, cb in zip(a.rgb, b.rgb))
    return paradas[-1].rgb


def _rampa_multiparte(paradas, minimo, maximo, partes=None, ajuste=None):
    """Paradas de QGIS -> IColorRamp multiparte que ArcMap estira entera
    sobre [minimo, maximo] (el min/max del raster).

    La rampa son `partes` tramos IGUALES en valor, cada uno del color que da
    QGIS en un extremo (`_color_qgis`: RGB lineal y, fuera de las paradas,
    el color del extremo) al del otro. Medido por render el 2026-12-13:
    **`MultiPartColorRamp` reparte el rango en partes iguales por subrampa e
    ignora el `Size` de cada una.** Hasta la v0.5.1 cada tramo entre paradas
    llevaba 32 subrampas, asi que todos los tramos ocupaban lo mismo
    cualquiera que fuera su ancho (paradas 20/50/80 sobre 0-100 caian en
    25/50/75; un tramo 0-10 de 0-1000 ocupaba la mitad de la rampa), y la
    rampa se ponia sobre la clasificacion de QGIS y no sobre el raster (R-08,
    R-09). Con `_NIVELES_ESTIRADO` partes, una por nivel del estirado.

    Cada parte es tan corta que el algoritmo de ArcObjects (HSV: no tiene el
    RGB lineal de QGIS, y `esriLinearAlgorithm` no existe) no se separa de la
    recta: hasta la v0.5.0 se caia en LabLCh y un gris 128 salia 99.

    `ajuste`: AjusteColor, que se aplica al color de cada parte."""
    D, _ = _mods()
    partes = partes or _NIVELES_ESTIRADO
    valores = [minimo + (maximo - minimo) * k / float(partes)
               for k in range(partes + 1)]
    colores = [_color_qgis(paradas, v) for v in valores]
    if ajuste is not None:
        colores = [ajuste.aplicar(c) for c in colores]
    multi = _nobj(D.MultiPartColorRamp, D.IMultiPartColorRamp)
    total = 0
    for desde, hasta in zip(colores, colores[1:]):
        seg = _nobj(D.AlgorithmicColorRamp, D.IAlgorithmicColorRamp)
        seg.Algorithm = D.esriHSVAlgorithm
        seg.FromColor = _color(desde)
        seg.ToColor = _color(hasta)
        seg.Size = 4
        if seg.CreateRamp() is False:
            raise SimbologiaNoSoportada(u"no se pudo crear el tramo de rampa")
        total += seg.Size
        multi.AddRamp(_qi_exig(seg, D.IColorRamp))
    # GOTCHA: hay que fijar el Size total del multiparte ANTES de su CreateRamp;
    # si no, queda en Size 0, CreateRamp lanza E_FAIL y el estirado renderiza
    # gris. (Verificado 2026-07-16 muestreando Color[i].)
    multi.Size = total
    if multi.CreateRamp() is False:
        raise SimbologiaNoSoportada(u"no se pudo crear la rampa multiparte")
    return _qi_exig(multi, D.IColorRamp)


#: Niveles en que el estirado de ArcMap reparte el rango del raster: un tramo
#: de la rampa que ocupe menos de `_NIVELES_MINIMOS` sale escalonado.
_NIVELES_ESTIRADO = 256
_NIVELES_MINIMOS = 3


def _prop_raster(arcpy, ruta_dato, propiedad):
    """GetRasterProperties -> float, o None si falla. Tolera la coma decimal
    del locale es-ES (arcpy devuelve p.ej. '67,09')."""
    try:
        texto = arcpy.GetRasterProperties_management(
            ruta_dato, propiedad).getOutput(0)
    except Exception:
        return None
    try:
        return float(texto.replace(",", "."))
    except (ValueError, AttributeError):
        return None


def _renderer_estirado(renderer_modelo, raster, rango=None, avisos=None):
    """RendererRasterEstirado -> IRasterStretchColorRampRenderer.

    ArcMap estira la rampa sobre el min/max del DATASET (`rango`, StretchType
    MinimumMaximum) en `_NIVELES_ESTIRADO` niveles; la rampa se construye
    sobre ese rango con el color de QGIS en cada valor. Sin `rango` (no se
    pudo leer), sobre la clasificacion de QGIS, y emitir() ya lo ha avisado.
    Un tramo con degradado que ocupe menos de `_NIVELES_MINIMOS` niveles no
    se puede reproducir: se avisa (R-09)."""
    _, CA = _mods()
    m = renderer_modelo
    minimo, maximo = rango if rango is not None else (m.minimo, m.maximo)
    if maximo <= minimo:
        maximo = minimo + 1.0  # raster constante: cualquier ancho vale
    if avisos is not None:
        for a, b in zip(m.paradas, m.paradas[1:]):
            lo, hi = max(a.valor, minimo), min(b.valor, maximo)
            niveles = _NIVELES_ESTIRADO * (hi - lo) / (maximo - minimo)
            if hi > lo and a.rgb != b.rgb and niveles < _NIVELES_MINIMOS:
                avisos.append(
                    u"el tramo %g-%g de la rampa ocupa %.1f de los %d niveles "
                    u"en que ArcMap reparte el raster (%g-%g): su degradado "
                    u"sale escalonado" % (a.valor, b.valor, niveles,
                                          _NIVELES_ESTIRADO, minimo, maximo))
    rsr = _nobj(CA.RasterStretchColorRampRenderer,
                CA.IRasterStretchColorRampRenderer)
    rr = _qi_exig(rsr, CA.IRasterRenderer)
    rr.Raster = raster
    rr.Update()
    rsr.BandIndex = 0
    rsr.ColorRamp = _rampa_multiparte(m.paradas, minimo, maximo,
                                      ajuste=m.ajuste)
    rsr.LabelLow = u"%g" % minimo
    rsr.LabelHigh = u"%g" % maximo
    est = _qi_exig(rsr, CA.IRasterStretch)
    est.StretchType = CA.esriRasterStretch_MinimumMaximum
    rr.Update()
    return rr


def _wms_hojas_pedidas(descripciones, pedidas, dentro, hojas, halladas):
    """Expande los nombres de `layers=` a nombres de HOJA sobre el arbol de
    descripciones del servicio (IWMSLayerDescription). QGIS puede pedir un
    grupo por su nombre y eso enciende todo lo que cuelga de el.

    El arbol de capas de ArcMap no sirve para esto: sus grupos no exponen el
    nombre WMS (medido el 2026-09-25); las descripciones si."""
    for d in descripciones:
        pedida = d.Name in pedidas
        if pedida:
            halladas.add(d.Name)
        hijos = [d.LayerDescription[j] for j in range(d.LayerDescriptionCount)]
        if hijos:
            _wms_hojas_pedidas(hijos, pedidas, dentro or pedida, hojas,
                               halladas)
        elif (dentro or pedida) and d.Name:
            hojas.add(d.Name)


def _wms_encender(capa, hojas, encendidas):
    """Enciende las hojas de `hojas` (por su NOMBRE WMS, no por el titulo que
    muestra ArcMap) y los grupos que las contienen; apaga todo lo demas. El
    WMSMapLayer recien conectado trae las subcapas APAGADAS (medido el
    2026-09-25) y encender solo el padre no pinta nada.
    -> True si queda algo encendido en esta rama."""
    _, CA = _mods()
    hoja = _qi(capa, CA.IWMSLayer)
    if hoja is not None:
        nombre = hoja.WMSLayerDescription.Name
        encendida = nombre in hojas
        if encendida:
            encendidas.append(nombre)
    else:
        encendida = False
        compuesta = _qi(capa, CA.ICompositeLayer)
        for i in range(compuesta.Count if compuesta is not None else 0):
            encendida = _wms_encender(compuesta.Layer[i], hojas,
                                      encendidas) or encendida
    capa.Visible = encendida
    return encendida


def _emitir_wms(capa_estilo, ruta_lyr_salida):
    """CapaEstilo con `servicio` -> .lyr con un WMSMapLayer conectado.

    Receta probada en el MXD de Majal Blanco (2026-09-25): PropertySet con URL
    -> WMSConnectionName -> IDataLayer.Connect. Necesita red: la conexion lee
    el GetCapabilities del servidor."""
    from comtypes.client import GetModule
    GetModule(_lib_path() + "esriGISClient.olb")
    import comtypes.gen.esriGISClient as GC
    import comtypes.gen.esriSystem as S
    _, CA = _mods()
    servicio = capa_estilo.servicio
    props = _nobj(S.PropertySet, S.IPropertySet)
    props.SetProperty(u"URL", servicio.url)
    conexion = _nobj(GC.WMSConnectionName, GC.IWMSConnectionName)
    conexion.ConnectionProperties = props
    wms = _nobj(CA.WMSMapLayer, CA.IWMSGroupLayer)
    try:
        _qi_exig(wms, CA.IDataLayer).Connect(_qi_exig(conexion, S.IName))
    except Exception as e:
        raise RuntimeError(u"no se pudo conectar al WMS %s (sin red, o el "
                           u"servidor no responde a GetCapabilities): %s"
                           % (servicio.url, _texto_error(e)))
    capa = _qi_exig(wms, CA.ILayer)
    desc = wms.WMSServiceDescription
    hojas, halladas, encendidas = set(), set(), []
    _wms_hojas_pedidas([desc.LayerDescription[i]
                        for i in range(desc.LayerDescriptionCount)],
                       set(servicio.capas), False, hojas, halladas)
    _wms_encender(capa, hojas, encendidas)
    faltan = [c for c in servicio.capas if c not in halladas]
    if not encendidas:
        raise SimbologiaNoSoportada(
            u"ninguna de las subcapas pedidas (%s) esta en el WMS %s"
            % (u", ".join(servicio.capas), servicio.url))
    if faltan:
        capa_estilo.avisos.append(
            u"subcapas que QGIS pide y el WMS ya no ofrece: %s"
            % u", ".join(faltan))
    capa.Visible = True
    return _guardar_capa_servicio(capa_estilo, capa, ruta_lyr_salida)


def _etiquetar(capa_geo, etiquetado):
    """Etiquetado del modelo -> LabelEngineLayerProperties ESTANDAR.

    Receta probada en el MXD de Majal Blanco (2026-09-25). Estandar y no
    Maplex, medido: un .lyr con propiedades estandar se pinta igual (texto y
    halo) en un mapa estandar y en uno Maplex; uno con propiedades Maplex no
    se pinta en un mapa estandar."""
    from comtypes.client import CreateObject
    D, CA = _mods()
    texto = _nobj(D.TextSymbol, D.ITextSymbol)
    fuente = CreateObject("StdFont")
    fuente.Name = etiquetado.fuente
    fuente.Bold = etiquetado.negrita
    fuente.Italic = etiquetado.cursiva
    texto.Font = fuente
    texto.Size = etiquetado.tamano_pt
    texto.Color = _color(etiquetado.color)
    if etiquetado.halo is not None:
        tamano, rgb = etiquetado.halo
        mascara = _qi_exig(texto, D.IMask)
        mascara.MaskStyle = D.esriMSHalo
        mascara.MaskSize = tamano
        relleno = _nobj(D.SimpleFillSymbol, D.ISimpleFillSymbol)
        relleno.Color = _color(rgb)
        borde = _nobj(D.SimpleLineSymbol, D.ISimpleLineSymbol)
        borde.Style = D.esriSLSNull
        relleno.Outline = borde
        mascara.MaskSymbol = relleno
    props = _nobj(CA.LabelEngineLayerProperties,
                  CA.ILabelEngineLayerProperties)
    props.Expression = etiquetado.expresion
    props.IsExpressionSimple = True
    props.Symbol = texto
    anotar = _qi_exig(props, CA.IAnnotateLayerProperties)
    if etiquetado.escala_min:
        anotar.AnnotationMinimumScale = float(etiquetado.escala_min)
    if etiquetado.escala_max:
        anotar.AnnotationMaximumScale = float(etiquetado.escala_max)
    coleccion = capa_geo.AnnotationProperties
    coleccion.Clear()
    coleccion.Add(anotar)
    capa_geo.DisplayAnnotation = True


@contextlib.contextmanager
def _paso(que):
    """Pone nombre al paso en el que falla ArcObjects/arcpy. Un COMError
    «Error no especificado» a secas no dice si fallo abrir el dato, las
    estadisticas o el renderer. Lo no soportado pasa tal cual."""
    try:
        yield
    except SimbologiaNoSoportada:
        raise
    except Exception as e:
        raise RuntimeError(u"fallo en %s: %s: %s"
                           % (que, type(e).__name__, _texto_error(e)))


def _emitir_wmts(capa_estilo, ruta_lyr_salida):
    """CapaEstilo con un ServicioWMTS -> .lyr con un WMTSLayer conectado.

    GOTCHA (medido con el WMTS del IGN, 2026-09-25): al conectar, ArcObjects
    se queda con la PRIMERA matriz de teselas del servicio (EPSG:4326 en el
    IGN) aunque el PropertySet lleve TILEMATRIXSET. La matriz, el estilo y el
    formato se fijan en la capa DESPUES de conectar y se leen de vuelta."""
    from comtypes.client import GetModule
    GetModule(_lib_path() + "esriGISClient.olb")
    import comtypes.gen.esriGISClient as GC
    import comtypes.gen.esriSystem as S
    _, CA = _mods()
    servicio = capa_estilo.servicio
    props = _nobj(S.PropertySet, S.IPropertySet)
    props.SetProperty(u"URL", servicio.url)
    props.SetProperty(u"LAYERNAME", servicio.capa)
    conexion = _nobj(GC.WMTSConnectionName, GC.IWMTSConnectionName)
    conexion.ConnectionProperties = props
    wmts = _nobj(CA.WMTSLayer, CA.IWMTSLayer)
    try:
        conectado = wmts.Connect(_qi_exig(conexion, S.IName))
        motivo = u"Connect devolvio False"
    except Exception as e:
        conectado, motivo = False, _texto_error(e)
    if not conectado:
        raise RuntimeError(u"no se pudo conectar al WMTS %s, capa %s (sin "
                           u"red, o el servicio no la ofrece): %s"
                           % (servicio.url, servicio.capa, motivo))
    pedido = [(u"TileMatrixSet", servicio.matriz),
              (u"Style", servicio.estilo), (u"ImageFormat", servicio.formato)]
    for propiedad, valor in pedido:
        if not valor:
            continue
        try:
            setattr(wmts, propiedad, valor)
        except Exception as e:
            raise RuntimeError(u"el WMTS no acepta %s=%s: %s"
                               % (propiedad, valor, _texto_error(e)))
        if getattr(wmts, propiedad) != valor:
            raise RuntimeError(u"el WMTS dejo %s=%s y QGIS pide %s"
                               % (propiedad, getattr(wmts, propiedad), valor))
    capa = _qi_exig(wmts, CA.ILayer)
    capa.Visible = True
    return _guardar_capa_servicio(capa_estilo, capa, ruta_lyr_salida)


def _guardar_capa_servicio(capa_estilo, capa, ruta_lyr_salida):
    """Nombre, opacidad y escalas de la capa de servicio, y al .lyr."""
    _, CA = _mods()
    if capa_estilo.nombre:
        capa.Name = capa_estilo.nombre
    if abs(capa_estilo.opacidad - 1.0) > 1e-6:
        _qi_exig(capa, CA.ILayerEffects).Transparency = int(
            round((1.0 - capa_estilo.opacidad) * 100))
    if capa_estilo.escala_min:
        capa.MinimumScale = float(capa_estilo.escala_min)
    if capa_estilo.escala_max:
        capa.MaximumScale = float(capa_estilo.escala_max)
    if os.path.exists(ruta_lyr_salida):
        os.remove(ruta_lyr_salida)
    fichero = _nobj(CA.LayerFile, CA.ILayerFile)
    fichero.New(ruta_lyr_salida)
    fichero.ReplaceContents(capa)
    fichero.Save()
    fichero.Close()
    return ruta_lyr_salida


def _apuntar_a_banda(rl, banda):
    """La capa raster pasa a ser SOLO la banda `banda` (desde 1) del dataset.

    Los renderers de valores unicos y de clases de ArcObjects pintan la banda
    1 y no tienen como elegir otra (el estirado si, `BandIndex`, pero se trata
    igual). Una banda de un dataset es a su vez un `IRasterDataset`: con
    `CreateFromDataset` la capa queda sobre `<raster>\\Band_N`, que es lo que
    hace ArcMap al anyadir una banda desde el catalogo, y el .lyr la guarda
    asi. `MakeRasterLayer` con `band_index` o sobre `Band_N` NO vale: deja
    la capa sobre un .afr temporal de %TEMP% (medido 2026-12-13)."""
    import comtypes.gen.esriDataSourcesRaster as DSR
    import comtypes.gen.esriGeoDatabase as G
    bandas = _qi_exig(rl.Raster, DSR.IRasterBandCollection)
    if banda > bandas.Count:
        raise SimbologiaNoSoportada(
            u"el estilo pinta la banda %d y el raster tiene %d"
            % (banda, bandas.Count))
    rl.CreateFromDataset(_qi_exig(bandas.Item(banda - 1), G.IRasterDataset))


def _formato_de_dato(ruta):
    for extension, nombre in ((u".shp", u"shapefile"), (u".gdb", u"geodatabase"),
                              (u".gpkg", u"GeoPackage")):
        if extension in ruta.lower():
            return nombre
    return os.path.basename(ruta)


def emitir(capa_estilo, ruta_dato, ruta_lyr_salida, dir_tmp):
    """Genera un .lyr desde una CapaEstilo del modelo.

    ruta_dato: shapefile o raster fuente (absoluto). La resolucion de
    datasources relativos del .qgs es responsabilidad del llamador (fase F4).
    Una capa de servicio (WMS) no tiene dato: `ruta_dato` se ignora.
    """
    if capa_estilo.rechazo:
        raise SimbologiaNoSoportada(capa_estilo.rechazo)
    _init_arcobjects()
    if isinstance(getattr(capa_estilo, "servicio", None), ServicioWMTS):
        return _emitir_wmts(capa_estilo, ruta_lyr_salida)
    if getattr(capa_estilo, "servicio", None) is not None:
        return _emitir_wms(capa_estilo, ruta_lyr_salida)
    import arcpy
    _, CA = _mods()

    es_raster = isinstance(capa_estilo.renderer, _RENDERERS_RASTER)
    # Banda que pinta un renderer de una banda (R-02). Las estadisticas se
    # piden a `<raster>\Band_N`, que arcpy abre sin crear nada; la capa se
    # cambia a esa banda despues, con ArcObjects (`_apuntar_a_banda`).
    banda = getattr(capa_estilo.renderer, "banda", 1)
    ruta_banda = ruta_dato if banda == 1 else u"%s\\Band_%d" % (ruta_dato,
                                                                 banda)
    if banda != 1 and not arcpy.Exists(ruta_banda):
        raise SimbologiaNoSoportada(
            u"el estilo pinta la banda %d y el raster %s no la tiene"
            % (banda, ruta_dato))
    if isinstance(capa_estilo.renderer,
                  (RendererRasterCortes, RendererRasterEstirado)):
        # Ambos leen el min/max del raster: el clasificado para colocar Break[0]
        # (si no, saldria mal) y el estirado para el rango del estirado y para el
        # aviso de divergencia de abajo. Se calculan SOLO si faltan: son datos
        # del usuario y CalculateStatistics reescribe sus sidecars (.aux.xml) en
        # cada pasada; en una carpeta sincronizada eso dispara un resync inutil.
        with _paso(u"estadisticas del raster"):
            try:
                arcpy.GetRasterProperties_management(ruta_banda, "MINIMUM")
            except Exception:
                arcpy.CalculateStatistics_management(ruta_dato)

    rango = None
    if isinstance(capa_estilo.renderer, RendererRasterEstirado):
        # ArcMap estira la rampa sobre el min/max del DATASET (StretchType
        # MinimumMaximum), no sobre la clasificacion de QGIS: la rampa se
        # construye sobre ese rango con el color que QGIS da a cada valor
        # (`_rampa_multiparte`). Hasta la v0.5.1 se construia sobre la
        # clasificacion y, si no coincidia, solo se avisaba (R-08).
        d_min = _prop_raster(arcpy, ruta_banda, "MINIMUM")
        d_max = _prop_raster(arcpy, ruta_banda, "MAXIMUM")
        if d_min is None or d_max is None:
            m = capa_estilo.renderer
            capa_estilo.avisos.append(
                u"no se pudo leer el minimo y el maximo del raster: la rampa "
                u"se reparte sobre la clasificacion de QGIS (%g..%g) y, si el "
                u"raster tiene otro rango, los colores diferiran"
                % (m.minimo, m.maximo))
        else:
            rango = (d_min, d_max)

    if not os.path.isdir(dir_tmp):
        os.makedirs(dir_tmp)
    _TMP["dir"] = dir_tmp  # lo consume la rama de relleno con imagen
    base = os.path.join(dir_tmp, "base.lyr")

    # Nombre de la capa en memoria y del .lyr base: unicos POR PROCESO. Con
    # nombres fijos, dos QGIS convirtiendo a la vez comparten el mismo
    # base.lyr del temporal y se pisan.
    tmp_layer = "tmpL_%d" % os.getpid()
    if arcpy.Exists(tmp_layer):
        arcpy.Delete_management(tmp_layer)
    if os.path.exists(base):
        os.remove(base)
    if es_raster:
        with _paso(u"abrir el raster"):
            arcpy.MakeRasterLayer_management(ruta_dato, tmp_layer)
    elif capa_estilo.defquery:
        try:
            arcpy.MakeFeatureLayer_management(ruta_dato, tmp_layer,
                                              capa_estilo.defquery)
        except arcpy.ExecuteError as e:
            if u"000358" not in _texto_error(e):
                raise
            raise SimbologiaNoSoportada(
                u"ArcMap no acepta el filtro «%s» en este dato (%s): cada "
                u"formato admite unas funciones y unos operadores distintos"
                % (capa_estilo.defquery, _formato_de_dato(ruta_dato)))
    else:
        arcpy.MakeFeatureLayer_management(ruta_dato, tmp_layer)
    arcpy.SaveToLayerFile_management(tmp_layer, base, "ABSOLUTE")

    lf = _nobj(CA.LayerFile, CA.ILayerFile)
    lf.Open(base)
    layer = lf.Layer
    if capa_estilo.nombre:
        layer.Name = capa_estilo.nombre
    if es_raster:
        rl = _qi_exig(layer, CA.IRasterLayer)
        if banda != 1:
            with _paso(u"apuntar la capa a la banda %d" % banda):
                _apuntar_a_banda(rl, banda)
            if capa_estilo.nombre:
                layer.Name = capa_estilo.nombre
        minimo = None
        if isinstance(capa_estilo.renderer, RendererRasterCortes):
            minimo = _prop_raster(arcpy, ruta_banda, "MINIMUM")
        with _paso(u"renderer %s del raster"
                   % type(capa_estilo.renderer).__name__):
            rr = _renderer_raster(capa_estilo.renderer, rl.Raster, minimo,
                                  capa_estilo.avisos, rango)
            if capa_estilo.renderer.color_nodata is not None:
                _qi_exig(rr, CA.IRasterDisplayProps).NoDataColor = _color(
                    capa_estilo.renderer.color_nodata)
                rr.Update()
            rl.Renderer = rr
    else:
        rend = capa_estilo.renderer
        if isinstance(rend, RendererValoresUnicos):
            decimales = [c for c in rend.campos
                         if _tipo_de_campo(layer, c) is not None]
            if decimales and len(rend.campos) == 1:
                _clases_numericas(
                    rend, _tipo_de_campo(layer, decimales[0]),
                    capa_estilo.avisos,
                    _valores_del_dato(ruta_dato, decimales[0],
                                      capa_estilo.avisos))
            elif decimales:
                capa_estilo.avisos.append(
                    u"valor compuesto con campos decimales (%s): ArcMap los "
                    u"escribe con el separador decimal de la maquina que "
                    u"dibuja, y una clase puede no casar"
                    % u", ".join(decimales))
        _qi_exig(layer, CA.IGeoFeatureLayer).Renderer = _renderer(rend)
        if capa_estilo.niveles:
            _qi_exig(layer, CA.ISymbolLevels).UseSymbolLevels = True

    # Opacidad QGIS (0-1) -> transparencia ArcMap (0-100), redondeada al entero
    # que admite ILayerEffects.
    if abs(capa_estilo.opacidad - 1.0) > 1e-6:
        _qi_exig(layer, CA.ILayerEffects).Transparency = int(
            round((1.0 - capa_estilo.opacidad) * 100))

    # Visibilidad por escala. Misma semantica que QGIS (denominadores, 0 = sin
    # limite): minScale = limite alejado -> MinimumScale; maxScale = limite
    # acercado -> MaximumScale. Verificado que el .lyr las conserva al releerlo.
    if getattr(capa_estilo, "escala_min", 0):
        layer.MinimumScale = float(capa_estilo.escala_min)
    if getattr(capa_estilo, "escala_max", 0):
        layer.MaximumScale = float(capa_estilo.escala_max)

    if capa_estilo.etiquetado is not None and not es_raster:
        # Las etiquetas son secundarias, como en el parser (`_etiquetado`
        # avisa y devuelve None ante lo que no traduce): un fallo de
        # ArcObjects al etiquetar deja la capa SIN etiquetas y con aviso, no
        # tumba una simbologia que ya estaba bien (auditoria 2026-10-25).
        geo = _qi_exig(layer, CA.IGeoFeatureLayer)
        try:
            with _paso(u"etiquetas"):
                _etiquetar(geo, capa_estilo.etiquetado)
        except (RuntimeError, SimbologiaNoSoportada) as e:
            # Si _etiquetar fallo a medias, que no quede nada a medio poner.
            # Si ni esto se puede, la capa falla: mejor que un .lyr dudoso.
            geo.AnnotationProperties.Clear()
            geo.DisplayAnnotation = False
            capa_estilo.avisos.append(u"etiquetas no emitidas: %s"
                                      % _texto_error(e))

    if capa_estilo.defquery:
        fld = _qi(layer, CA.IFeatureLayerDefinition)
        if fld is not None:
            fld.DefinitionExpression = capa_estilo.defquery

    if os.path.exists(ruta_lyr_salida):
        os.remove(ruta_lyr_salida)
    olf = _nobj(CA.LayerFile, CA.ILayerFile)
    olf.New(ruta_lyr_salida)
    olf.ReplaceContents(_qi_exig(layer, CA.ILayer))
    olf.Save()
    olf.Close()
    lf.Close()
    return ruta_lyr_salida


# ---------------------------------------------------------------------------
# Contrato F4: interfaz de subproceso para el plugin (ADR-001).
#
# El plugin QGIS (py3) no puede tocar ArcObjects, asi que lanza este modulo con
# el Python 2.7 de ArcGIS como subproceso y lee un JSON por stdout. Tres modos:
#   Recomendado: emisor.py --args-json <args.json>   (el que usa el plugin)
#   Posicional:  emisor.py <estilo.qml> <ruta_dato> <salida.lyr>
#                          [--nombre N] [--defquery Q]
#   Batch:       emisor.py --batch <proyecto.qgz> <dir_salida>
# El JSON reporta ok/avisos/error por capa: la UI hace "avisar y saltar" sin que
# el subproceso reviente. Una capa que falla NO aborta el batch.
# ---------------------------------------------------------------------------

def _u(valor):
    """Cualquier texto -> unicode. Nunca revienta.

    GOTCHA (reproducido el 2026-09-20): en py2.7 `sys.argv` llega en BYTES de
    la codepage ANSI de Windows (cp1252 aqui), NO en utf-8. Un `--nombre "Vias
    pecuarias"` con tilde entraba al dict de resultado como str cp1252 y
    `json.dumps(..., ensure_ascii=False)` reventaba con UnicodeDecodeError al
    juntar trozos str con los avisos unicode del parser -- y lo hacia DESPUES
    de escribir el .lyr, asi que el plugin veia stdout vacio y exit 1 sobre un
    fichero que si existia. Sin avisos unicode no reventaba, pero escupia
    bytes cp1252 en un stdout que el plugin decodifica como utf-8 (mojibake).
    """
    if valor is None or isinstance(valor, unicode):
        return valor
    if isinstance(valor, bytes):
        for codec in (sys.getfilesystemencoding() or "mbcs", "utf-8"):
            try:
                return valor.decode(codec)
            except (UnicodeDecodeError, LookupError):
                continue
        return valor.decode("utf-8", "replace")
    return valor


def _unicodizar(obj):
    """Recorre el resultado y deja TODO texto en unicode antes del json.dumps."""
    if isinstance(obj, dict):
        return dict((_u(k), _unicodizar(v)) for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return [_unicodizar(v) for v in obj]
    if isinstance(obj, bytes):
        return _u(obj)
    return obj


def _texto_error(e):
    try:
        return _u(unicode(e))
    except UnicodeDecodeError:
        # Mensaje en bytes: `unicode(e)` intenta ascii y falla. arcpy los da
        # en UTF-8 (medido 2026-12-17), y `_u` prueba antes cp1252, que los
        # acepta y los deja «FallÃ³» (R-23). Al reves no hay confusion: un
        # cp1252 con tildes no es UTF-8 valido.
        texto = str(e)
        try:
            return texto.decode("utf-8")
        except UnicodeDecodeError:
            return _u(texto)
    except Exception:
        return _u(repr(e))


def _nombre_fichero(nombre):
    """Nombre de capa -> nombre de fichero seguro."""
    import parser_qgis
    return parser_qgis.nombre_fichero(_u(nombre))


def _nombre_unico(etiqueta, usados):
    """Etiqueta de fichero no usada aun, registrandola en `usados`.

    `usados` es un set con TODAS las etiquetas finales ya asignadas (incluidas
    las sufijadas). Al comprobar el candidato contra ese conjunto se evitan las
    dos colisiones que detecto el verificador: dos nombres que sanean igual (p.ej.
    labels que solo difieren en puntuacion) Y un nombre base que coincide con un
    sufijo autogenerado (['foo','foo','foo_1']). Sin esto, .lyr se pisaban en
    silencio con ok=True mentiroso.

    `usados` guarda las etiquetas en MINUSCULAS (`_clave_fichero`): Windows no
    distingue mayusculas, y «Rios»/«RIOS» daban dos `ok=True` y un solo fichero
    (en `--mxd`, dos capas del TOC sobre el mismo `.lyr`). Medido 2026-12-09.
    Las tildes ya las iguala `_nombre_fichero`, que las translitera."""
    candidato = etiqueta
    n = 1
    while _clave_fichero(candidato) in usados:
        candidato = u"%s_%d" % (etiqueta, n)
        n += 1
    usados.add(_clave_fichero(candidato))
    return candidato


def _clave_fichero(etiqueta):
    """Como compara Windows dos nombres de fichero: sin mayusculas."""
    return etiqueta.lower()


def _resolver_datasource(ruta, dir_proyecto):
    """Ruta de dato del .qgs -> ruta absoluta. Los datasources relativos van
    contra la carpeta del proyecto; los absolutos (C:\\, unidad de red, UNC) se
    dejan igual.

    Aqui ya NO se parte por `|`: lo hace `parser_qgis._partir_datasource`, que
    es quien sabe distinguir un `subset=` de un `layername=` de GeoPackage.
    Partir otra vez se comia el `\\main.<capa>` de un .gpkg ya resuelto."""
    if not ruta:
        return None
    if _re.match(u"^[A-Za-z]:", ruta) or ruta.startswith(u"\\\\") \
            or ruta.startswith(u"/"):
        return os.path.normpath(ruta)
    return os.path.normpath(os.path.join(dir_proyecto, ruta))


def _existe_dataset(ruta):
    """Existe el dato? Un .gpkg resuelto (`x.gpkg\\main.capa`) no es un fichero
    del sistema, asi que `os.path.exists` diria que no: para esos se comprueba
    que exista el contenedor."""
    if os.path.exists(ruta):
        return True
    contenedor = os.path.dirname(ruta)
    return bool(contenedor) and os.path.splitext(contenedor)[1].lower() \
        == u".gpkg" and os.path.exists(contenedor)


def _reapuntar_lyr(ruta_lyr, regla):
    """Devuelve el .lyr (leido por el DESTINO de una regla de --remap) a la
    ruta ORIGINAL del proyecto, sin validar: la unidad original puede no
    existir en esta maquina, que es justo el caso de uso.

    -> (dataSource final leido de vuelta, avisos). Se relee el fichero: lo que
    cuenta es lo que quedo guardado, no lo que se pidio."""
    import arcpy
    import parser_qgis
    origen, destino = regla
    avisos = []
    lyr = arcpy.mapping.Layer(ruta_lyr)
    ws = lyr.workspacePath
    ws_original, aplicada = parser_qgis.remapear(ws, [(destino, origen)])
    if aplicada is None:
        raise RuntimeError(u"el espacio de trabajo del .lyr (%s) no empieza "
                           u"por %s: no se puede reapuntar a %s"
                           % (_u(ws), destino, origen))
    lyr.findAndReplaceWorkspacePath(ws, ws_original, False)
    lyr.save()
    del lyr
    final = _u(arcpy.mapping.Layer(ruta_lyr).dataSource)
    if not final.lower().startswith(ws_original.lower()):
        raise RuntimeError(u"el .lyr quedo apuntando a %s, no a %s"
                           % (final, ws_original))
    unidad = os.path.splitdrive(ws_original)[0]
    if unidad and not unidad.startswith(u"\\\\") \
            and not os.path.exists(unidad + u"\\"):
        avisos.append(u"el .lyr apunta a %s y la unidad %s no existe en esta "
                      u"maquina: ArcMap vera la capa rota hasta abrirla donde "
                      u"%s exista" % (final, unidad, unidad))
    return final, avisos


def _emitir_capa_segura(capa, ruta_dato, ruta_salida, dir_tmp):
    """Emite UNA capa y devuelve su dict de resultado. NUNCA lanza: un fallo se
    reporta como ok=False (doctrina avisar-y-saltar)."""
    try:
        emitir(capa, ruta_dato, ruta_salida, dir_tmp)
        return {"ok": True, "nombre": capa.nombre, "salida": ruta_salida,
                "avisos": list(capa.avisos)}
    except SimbologiaNoSoportada as e:
        return {"ok": False, "nombre": capa.nombre,
                "error": _texto_error(e), "tipo_error": "SimbologiaNoSoportada",
                "avisos": list(capa.avisos)}
    except Exception as e:
        return {"ok": False, "nombre": capa.nombre,
                "error": _texto_error(e) + _nota_licencia(),
                "tipo_error": type(e).__name__,
                "avisos": list(capa.avisos)}


def _dir_tmp_por_defecto(dir_tmp):
    """-> (directorio temporal, hay_que_borrarlo_al_terminar).

    El nombre lleva el PID: dos QGIS convirtiendo a la vez tenian el mismo
    `qml2lyr_tmp` y se pisaban el `base.lyr` y las texturas."""
    if dir_tmp:
        return dir_tmp, False
    import tempfile
    # En unicode: gettempdir() da BYTES y, con un %TEMP% con tilde, juntarlos
    # despues con un nombre unicode reventaba (R-19).
    return (os.path.join(_u(tempfile.gettempdir()),
                         u"qml2lyr_tmp_%d" % os.getpid()), True)


def _limpiar_dir_tmp(dir_tmp, avisos):
    """Borra el temporal propio (base.lyr + texturas). Un fallo se AVISA."""
    import shutil
    if not os.path.isdir(dir_tmp):
        return
    try:
        shutil.rmtree(dir_tmp)
    except OSError as e:
        avisos.append(u"no se pudo borrar el directorio temporal %s: %s"
                      % (_u(dir_tmp), _texto_error(e)))


def emitir_qml(ruta_qml, ruta_dato, ruta_lyr_salida, nombre=None, dir_tmp=None,
               defquery=None, servicio=None, sobrescribir=True):
    """Modo principal: un .qml (estilo de la capa viva) -> .lyr.

    Un .qml normal da una capa; un .qml rule-based da N (una .lyr por regla,
    con sufijo _<etiqueta> sobre la ruta de salida).

    `defquery` es la definition query de la capa VIVA de QGIS
    (`QgsVectorLayer.subsetString()`): el .qml no la lleva, asi que la aporta
    el llamador. Si la capa es rule-based, acota a todas las reglas, igual que
    hace `parse_maplayer` con la del .qgz.

    `servicio`: origen de datos de una capa WMS/WMTS viva (`layer.source()`);
    entonces no hay `ruta_dato` y el .lyr es de servicio.

    `sobrescribir=False`: si un estilo por reglas fuera a pisar algun
    `X_<regla>.lyr`, no convierte nada y los lista en `existentes`
    (`SalidaExiste`). Esos nombres solo se saben aqui: quien eligio `X.lyr` en
    un dialogo no sabe que se van a tocar otros. Por `X.lyr` ya pregunto el."""
    import parser_qgis
    dir_tmp, propio = _dir_tmp_por_defecto(dir_tmp)
    avisos_globales = []
    try:
        if servicio:
            capas = parser_qgis.parse_servicio_qml(ruta_qml, servicio)
        else:
            capas = parser_qgis.parse_qml(ruta_qml)
    except Exception as e:
        return {"ok": False, "modo": "qml", "entrada": ruta_qml,
                "error": _texto_error(e), "tipo_error": type(e).__name__,
                "capas": [], "avisos": avisos_globales}
    base, ext = os.path.splitext(ruta_lyr_salida)
    plan = []
    usados = set()
    for i, capa in enumerate(capas):
        if capa.nombre is None and nombre:
            capa.nombre = nombre
        capa.defquery = parser_qgis.combinar_defquery(defquery, capa.defquery)
        if len(capas) == 1:
            salida = ruta_lyr_salida
        else:
            etiqueta = _nombre_unico(
                _nombre_fichero(capa.nombre or (u"regla_%d" % i)), usados)
            salida = u"%s_%s%s" % (base, etiqueta, ext)
        plan.append((capa, salida))
    existentes = [s for c, s in plan if not c.rechazo and os.path.exists(s)] \
        if len(plan) > 1 and not sobrescribir else []
    if existentes:
        return {"ok": False, "modo": "qml", "entrada": ruta_qml,
                "error": u"ya existen: %s" % u", ".join(
                    os.path.basename(s) for s in existentes),
                "tipo_error": "SalidaExiste", "existentes": existentes,
                "capas": [], "avisos": avisos_globales}
    resultados = [_emitir_capa_segura(capa, ruta_dato, salida, dir_tmp)
                  for capa, salida in plan]
    if propio:
        _limpiar_dir_tmp(dir_tmp, avisos_globales)
    return {"ok": all(r["ok"] for r in resultados) if resultados else False,
            "modo": "qml", "entrada": ruta_qml, "capas": resultados,
            "avisos": avisos_globales}


def _resultados_maplayer(ml, dir_proyecto, dir_salida, dir_tmp, remap,
                         usados):
    """Un <maplayer> del proyecto -> lista de resultados (uno por .lyr; un
    rule-based da varios). Nunca lanza: los fallos van como ok=False."""
    import parser_qgis
    nombre_capa = ml.findtext("layername") or u"sin_nombre"
    try:
        capas = parser_qgis.parse_maplayer(ml)
    except SimbologiaNoSoportada as e:
        return [{"ok": False, "nombre": nombre_capa, "error": _texto_error(e),
                 "tipo_error": "SimbologiaNoSoportada", "avisos": []}]
    except Exception as e:
        return [{"ok": False, "nombre": nombre_capa, "error": _texto_error(e),
                 "tipo_error": type(e).__name__, "avisos": []}]
    resultados = []
    for capa in capas:
        etiqueta = _nombre_unico(
            _nombre_fichero(capa.nombre or nombre_capa), usados)
        salida = os.path.join(dir_salida, etiqueta + u".lyr")
        if capa.servicio is not None:
            resultados.append(_emitir_capa_segura(capa, None, salida, dir_tmp))
            continue
        ruta_dato = _resolver_datasource(capa.datasource, dir_proyecto)
        ruta_lectura, regla = parser_qgis.remapear(ruta_dato, remap)
        if not ruta_lectura or not _existe_dataset(ruta_lectura):
            usados.discard(_clave_fichero(etiqueta))
            donde = capa.datasource
            if regla:
                donde = u"%s (leido como %s por --remap)" % (
                    capa.datasource, ruta_lectura)
            resultados.append({"ok": False, "nombre": capa.nombre,
                               "error": u"dato no encontrado: %s" % donde,
                               "tipo_error": "DatoNoEncontrado",
                               "avisos": list(capa.avisos)})
            continue
        resultado = _emitir_capa_segura(capa, ruta_lectura, salida, dir_tmp)
        if regla and resultado["ok"]:
            try:
                final, avisos = _reapuntar_lyr(salida, regla)
                resultado["dato"] = final
                resultado["avisos"].extend(avisos)
            except Exception as e:
                # El .lyr existe pero apunta a la ruta de LECTURA, no a la del
                # proyecto: no es lo que se pidio, asi que no es ok.
                resultado.update({
                    "ok": False, "tipo_error": "ReapunteFallido",
                    "error": u"el .lyr se escribio leyendo %s pero no se "
                             u"pudo reapuntar a la ruta original: %s"
                             % (ruta_lectura, _texto_error(e))})
        resultados.append(resultado)
    return resultados


def emitir_qgz(ruta_qgz, dir_salida, dir_tmp=None, remap=None):
    """Modo batch (secundario): un proyecto .qgz entero -> un .lyr por capa.

    Resuelve la ruta del dato de cada capa (relativa al .qgz). Una capa sin dato
    o con simbologia no soportada se reporta ok=False y se salta; el batch sigue.

    `remap`: reglas (origen, destino) de `parser_qgis.parse_remap`. Una capa
    cuya ruta empieza por `origen` se LEE en `destino` y su .lyr se guarda
    apuntando a la ruta ORIGINAL (caso: un proyecto con rutas `Z:` convertido
    en una maquina donde esa unidad se llama de otra forma)."""
    import parser_qgis
    dir_tmp, propio = _dir_tmp_por_defecto(dir_tmp)
    avisos_globales = []
    dir_proyecto = os.path.dirname(os.path.abspath(ruta_qgz))
    try:
        raiz = parser_qgis._raiz_qgs(ruta_qgz)
    except Exception as e:
        return {"ok": False, "modo": "qgz", "entrada": ruta_qgz,
                "error": _texto_error(e), "tipo_error": type(e).__name__,
                "capas": [], "avisos": avisos_globales}
    if not os.path.isdir(dir_salida):
        os.makedirs(dir_salida)
    resultados = []
    usados = set()
    for ml in raiz.iter("maplayer"):
        for resultado in _resultados_maplayer(ml, dir_proyecto, dir_salida,
                                              dir_tmp, remap, usados):
            # El id de QGIS casa cada resultado con el arbol de capas (modo
            # --mxd); una capa por reglas da varios resultados con el mismo id.
            resultado["id"] = ml.findtext("id")
            resultados.append(resultado)
    if propio:
        _limpiar_dir_tmp(dir_tmp, avisos_globales)
    ok = sum(1 for r in resultados if r["ok"])
    return {"ok": True, "modo": "qgz", "entrada": ruta_qgz,
            "resumen": {"ok": ok, "error": len(resultados) - ok,
                        "total": len(resultados)},
            "capas": resultados, "avisos": avisos_globales}


# ---------------------------------------------------------------------------
# Modo --mxd: el .qgz entero a un .mxd (arbol, orden, visibilidad).
#
# Receta probada a mano en Majal Blanco (2026-09-25, montar_mxd.py): arcpy no
# crea documentos en blanco, se parte de una plantilla de ArcGIS; los grupos se
# anaden desde un .lyr de GroupLayer vacio; rutas relativas + saveACopy directo
# al destino, y se verifica REABRIENDO (una ruta relativa larga se pierde sin
# error al guardar).
# ---------------------------------------------------------------------------

_PLANTILLA_MXD = (u"MapTemplates\\Standard Page Sizes\\ISO (A) Page Sizes"
                  u"\\ISO A3 Landscape.mxd")


def _plantilla_por_defecto():
    return os.path.join(_dir_instalacion(), _PLANTILLA_MXD)


def _error_de_plantilla(plantilla):
    """Por que no vale la plantilla, o None. Se mira ANTES de convertir: hasta
    la v0.6.0 fallaba despues de emitir todas las capas, y sin JSON (R-19)."""
    import arcpy
    if not os.path.isfile(plantilla):
        return u"la plantilla no existe: %s" % plantilla
    try:
        marcos = arcpy.mapping.ListDataFrames(
            arcpy.mapping.MapDocument(plantilla))
    except Exception as e:
        return u"ArcGIS no puede abrir la plantilla %s: %s" % (
            plantilla, _texto_error(e))
    return None if marcos else \
        u"la plantilla %s no tiene ningun marco de datos" % plantilla


def _arbol_qgs(raiz):
    """<layer-tree-group> raiz del .qgs -> lista de nodos, de ARRIBA a ABAJO
    como el panel de capas de QGIS (y la tabla de contenidos de ArcMap):
    {"grupo", "visible", "hijos"} o {"id", "nombre", "visible"}."""
    def recorrer(nodo):
        salida = []
        for hijo in nodo:
            visible = hijo.get("checked") == "Qt::Checked"
            if hijo.tag == "layer-tree-group":
                salida.append({"grupo": hijo.get("name") or u"", "visible":
                               visible, "hijos": recorrer(hijo)})
            elif hijo.tag == "layer-tree-layer":
                salida.append({"id": hijo.get("id"), "nombre": hijo.get("name"),
                               "visible": visible})
        return salida
    arbol = raiz.find("layer-tree-group")
    return recorrer(arbol) if arbol is not None else []


def _srs_proyecto(raiz):
    """-> (arcpy.SpatialReference o None, texto del SRC)."""
    import arcpy
    srs = raiz.find("projectCrs/spatialrefsys")
    if srs is None:
        return None, None
    authid = srs.findtext("authid") or u""
    if authid.upper().startswith(u"EPSG:"):
        try:
            return arcpy.SpatialReference(int(authid.split(u":")[1])), authid
        except Exception:
            pass
    return None, authid or srs.findtext("description")


def _extension_proyecto(raiz):
    """Extension del lienzo al guardar (<mapcanvas>, proyectos guardados desde
    la interfaz) o, si no hay, la vista por defecto del proyecto."""
    claves = ("xmin", "ymin", "xmax", "ymax")
    try:
        ext = raiz.find("mapcanvas/extent")
        if ext is not None:
            return [float(ext.findtext(k)) for k in claves]
        ext = raiz.find("ProjectViewSettings/DefaultViewExtent")
        if ext is not None:
            return [float(ext.get(k)) for k in claves]
    except (TypeError, ValueError):
        pass
    return None


def _lyr_grupo_vacio(dir_tmp):
    """.lyr de un GroupLayer vacio: arcpy no crea grupos."""
    _, CA = _mods()
    ruta = os.path.join(dir_tmp, u"grupo_vacio.lyr")
    if not os.path.exists(ruta):
        grupo = _nobj(CA.GroupLayer, CA.ILayer)
        grupo.Name = u"grupo"
        fichero = _nobj(CA.LayerFile, CA.ILayerFile)
        fichero.New(ruta)
        fichero.ReplaceContents(grupo)
        fichero.Save()
        fichero.Close()
    return ruta


def _raster_rgb(ml):
    """El <maplayer> es un raster RGB (multibandcolor) de fichero?"""
    if ml.findtext("provider") not in (None, u"gdal"):
        return False
    rr = ml.find("pipe/rasterrenderer")
    return rr is not None and rr.get("type") == "multibandcolor"


def _es_rota_esperada(capa_arcpy, remap):
    """Rota a proposito: apunta a un ORIGEN de --remap (la ruta tal como la
    escribe el proyecto, que en esta maquina puede no existir) o a una unidad
    que aqui no esta montada."""
    import parser_qgis
    try:
        fuente = capa_arcpy.dataSource
    except Exception:
        return False
    if parser_qgis.remapear(fuente, remap)[1] is not None:
        return True
    unidad = os.path.splitdrive(fuente)[0]
    return bool(unidad) and not unidad.startswith(u"\\\\") and \
        not os.path.exists(unidad + u"\\")


def _capas_del_documento(mxd):
    """Capas y grupos PROPIOS del documento (todos los marcos), sin bajar
    dentro de una capa de servicio (un WMS aparece en ListLayers con todas sus
    subcapas). -> [(capa, es_grupo)]."""
    import arcpy
    propias = []
    for marco in arcpy.mapping.ListDataFrames(mxd):
        servicios = []
        for capa in arcpy.mapping.ListLayers(mxd, "", marco):
            nombre = capa.longName
            if any(nombre.startswith(s + u"\\") for s in servicios):
                continue
            es_servicio = capa.supports("SERVICEPROPERTIES") or \
                getattr(capa, "isServiceLayer", False)
            if es_servicio:
                servicios.append(nombre)
            propias.append((capa, capa.isGroupLayer and not es_servicio))
    return propias


def _primer_nivel(mxd, marco):
    """Capas y grupos de primer nivel de un marco, de arriba a abajo."""
    import arcpy
    return [c for c in arcpy.mapping.ListLayers(mxd, "", marco)
            if u"\\" not in c.longName]


def _plantilla_al_final(mxd, marco, n_plantilla):
    """Baja las `n_plantilla` capas de primer nivel que ya traia la plantilla,
    que tras `AddLayer(..., "BOTTOM")` quedan ARRIBA, debajo de las del
    proyecto y en su orden."""
    import arcpy
    for _ in range(n_plantilla):
        capas = _primer_nivel(mxd, marco)
        if len(capas) > n_plantilla:
            arcpy.mapping.MoveLayer(marco, capas[-1], capas[0], "AFTER")


#: Valores de `agrupar_wms` del modo --mxd (None = no agrupar).
AGRUPAR_WMS = ("grupo", "proyecto")


def _plan_agrupar_wms(arbol, maplayers, por_id, modo):
    """Que capas WMS del arbol se juntan en una sola capa de ArcMap.

    Un WMSMapLayer de ArcMap arrastra el catalogo ENTERO del servicio como
    subcapas, y al abrir el .mxd cada capa WMS pide su GetCapabilities: once
    ortofotos de un mismo servidor son once catalogos y once peticiones. Se
    juntan las que piden el mismo servicio (misma `url=`, que lleva la version
    si la hay) con la misma opacidad y las mismas escalas, que son de la CAPA
    en ArcMap; las que difieren se quedan sueltas. Los WMTS no entran: un
    WMTSLayer es una capa del servicio, no un catalogo.

    `modo` "grupo": solo hermanas de un mismo grupo de QGIS (el arbol no
    cambia). "proyecto": todas, y la capa agrupada va donde estaba la primera.

    -> lista de {"miembros": [(nodo, visible)], "servicio": ServicioWMS,
    "opacidad", "escala_min", "escala_max"}, en el orden del arbol. `visible`
    es la del nodo en "grupo" y la efectiva (con la de sus grupos) en
    "proyecto"."""
    import parser_qgis
    from modelo import ServicioWMS
    conjuntos, orden = {}, []

    def recorrer(nodos, ruta, visible_arriba):
        for nodo in nodos:
            if "grupo" in nodo:
                # La ruta es la IDENTIDAD del nodo, no su nombre: dos grupos
                # hermanos con el mismo nombre son dos grupos, y en "grupo"
                # el arbol no puede cambiar (revision del PR #8).
                recorrer(nodo["hijos"], ruta + (id(nodo),),
                         visible_arriba and nodo["visible"])
                continue
            ml = maplayers.get(nodo["id"])
            convertidas = [r for r in por_id.get(nodo["id"], []) if r["ok"]]
            if ml is None or len(convertidas) != 1 or \
                    ml.findtext("provider") != u"wms":
                continue
            try:
                capa = parser_qgis.parse_maplayer(ml)[0]
            except Exception:
                continue
            if not isinstance(capa.servicio, ServicioWMS):
                continue
            clave = (ruta if modo == "grupo" else None, capa.servicio.url,
                     round(capa.opacidad, 6), capa.escala_min, capa.escala_max)
            if clave not in conjuntos:
                conjuntos[clave] = {"miembros": [], "capas": [],
                                    "url": capa.servicio.url,
                                    "opacidad": capa.opacidad,
                                    "escala_min": capa.escala_min,
                                    "escala_max": capa.escala_max}
                orden.append(clave)
            visible = nodo["visible"] and (modo == "grupo" or visible_arriba)
            conjuntos[clave]["miembros"].append((nodo, visible))
            conjuntos[clave]["capas"].append(capa.servicio.capas)

    recorrer(arbol, (), True)
    plan = []
    for clave in orden:
        c = conjuntos[clave]
        if len(c["miembros"]) < 2:
            continue
        if modo == "proyecto":
            # La capa agrupada va donde esta el miembros[0]. Si ese esta en un
            # grupo APAGADO y otro miembro se ve, en ArcMap no se veria nada:
            # la pone el primero que se ve (su visibilidad ya es la efectiva).
            primera = next((i for i, (_, v) in enumerate(c["miembros"]) if v),
                           0)
            if primera:
                for lista in (c["miembros"], c["capas"]):
                    lista.insert(0, lista.pop(primera))
        encendidas = []
        for (nodo, visible), capas in zip(c["miembros"], c["capas"]):
            if visible:
                encendidas.extend(x for x in capas if x not in encendidas)
        # Si ninguna estaba encendida, se encienden las subcapas de todas y se
        # apaga la capa: al marcarla en ArcMap sale lo que eran las de QGIS.
        if not encendidas:
            for capas in c["capas"]:
                encendidas.extend(x for x in capas if x not in encendidas)
        c["servicio"] = ServicioWMS(url=c["url"], capas=encendidas)
        plan.append(c)
    return plan


def _emitir_wms_agrupado(conjunto, dir_lyr, dir_tmp, usados):
    """Un conjunto del plan -> resultado de emitir su capa WMS agrupada."""
    from modelo import CapaEstilo
    miembros = [n for n, _ in conjunto["miembros"]]
    nombre = u"%s (+%d del mismo WMS)" % (miembros[0]["nombre"],
                                          len(miembros) - 1)
    capa = CapaEstilo(nombre=nombre, renderer=None,
                      opacidad=conjunto["opacidad"],
                      escala_min=conjunto["escala_min"],
                      escala_max=conjunto["escala_max"])
    capa.servicio = conjunto["servicio"]
    salida = os.path.join(dir_lyr, _nombre_unico(_nombre_fichero(nombre),
                                                 usados) + u".lyr")
    return _emitir_capa_segura(capa, None, salida, dir_tmp)


def emitir_mxd(ruta_qgz, ruta_mxd, plantilla=None, remap=None, dir_tmp=None,
               agrupar_wms=None):
    """Modo --mxd: un proyecto .qgz -> un .mxd con el mismo arbol de capas.

    Convierte cada capa como el batch (los .lyr quedan en `<mxd>_lyr/`) y los
    monta en el orden, los grupos y la visibilidad del panel de capas de QGIS,
    con el SRC y la extension del proyecto. Lo que no convierte se OMITE y se
    lista con su motivo; un raster RGB entra con el render por defecto de
    ArcMap, avisando. No sobrescribe un .mxd existente.

    `agrupar_wms` ("grupo", "proyecto" o None): junta en una capa las WMS del
    mismo servicio (`_plan_agrupar_wms`). Sin el, el .mxd es el de siempre."""
    dir_tmp, propio = _dir_tmp_por_defecto(dir_tmp)
    sobrantes = []
    try:
        resultado = _montar_mxd(ruta_qgz, ruta_mxd, plantilla, remap, dir_tmp,
                                agrupar_wms)
    finally:
        # Tambien si algo revienta: no dejar el temporal atras.
        if propio:
            _limpiar_dir_tmp(dir_tmp, sobrantes)
    resultado["avisos"].extend(sobrantes)
    return resultado


def _montar_mxd(ruta_qgz, ruta_mxd, plantilla, remap, dir_tmp, agrupar_wms):
    """El trabajo de `emitir_mxd`, con el directorio temporal ya decidido."""
    import arcpy
    import parser_qgis
    resultado = {"ok": False, "modo": "mxd", "entrada": ruta_qgz,
                 "salida": ruta_mxd, "capas": [], "omitidas": [], "avisos": [],
                 "mxd_en_disco": False}
    avisos, omitidas = resultado["avisos"], resultado["omitidas"]
    if agrupar_wms not in (None,) + AGRUPAR_WMS:
        resultado.update({"error": u"agrupar_wms='%s' desconocido (validos: "
                                   u"%s)" % (agrupar_wms,
                                             u", ".join(AGRUPAR_WMS)),
                          "tipo_error": "ValueError"})
        return resultado
    if os.path.splitext(ruta_mxd)[1].lower() != u".mxd":
        # arcpy lo rechaza al guardar, tras convertirlo todo y hablando de
        # permisos y espacio en disco (R-23).
        resultado.update({"error": u"la salida tiene que acabar en .mxd: %s"
                                   % ruta_mxd,
                          "tipo_error": "SalidaNoValida"})
        return resultado
    if os.path.exists(ruta_mxd):
        resultado.update({"error": u"%s ya existe: el modo --mxd no "
                                   u"sobrescribe" % ruta_mxd,
                          "tipo_error": "SalidaExiste"})
        return resultado
    try:
        raiz = parser_qgis._raiz_qgs(ruta_qgz)
    except Exception as e:
        resultado.update({"error": _texto_error(e),
                          "tipo_error": type(e).__name__})
        return resultado
    plantilla = plantilla or _plantilla_por_defecto()
    mala = _error_de_plantilla(plantilla)
    if mala:
        resultado.update({"error": mala, "tipo_error": "PlantillaNoValida"})
        return resultado
    dir_lyr = os.path.splitext(ruta_mxd)[0] + u"_lyr"
    resultado["dir_lyr"] = dir_lyr
    if not os.path.isdir(dir_tmp):
        os.makedirs(dir_tmp)

    lote = emitir_qgz(ruta_qgz, dir_lyr, dir_tmp=dir_tmp, remap=remap)
    resultado["capas"] = lote.get("capas") or []
    avisos.extend(lote.get("avisos") or [])
    por_id = {}
    for r in resultado["capas"]:
        por_id.setdefault(r.get("id"), []).append(r)
    maplayers = dict((ml.findtext("id"), ml) for ml in raiz.iter("maplayer"))
    dir_proyecto = os.path.dirname(os.path.abspath(ruta_qgz))

    # Capas WMS agrupadas: la primera de cada conjunto pone la capa agrupada
    # y las demas no ponen nada.
    agrupada_por_id, absorbidas = {}, {}
    if agrupar_wms:
        resultado["agrupadas"] = []
        usados = set(_clave_fichero(os.path.splitext(_u(f))[0])
                     for f in os.listdir(dir_lyr)) \
            if os.path.isdir(dir_lyr) else set()
        for conjunto in _plan_agrupar_wms(_arbol_qgs(raiz), maplayers, por_id,
                                          agrupar_wms):
            hecho = _emitir_wms_agrupado(conjunto, dir_lyr, dir_tmp, usados)
            nombres = [n["nombre"] for n, _ in conjunto["miembros"]]
            if not hecho["ok"]:
                avisos.append(u"no se pudieron juntar %s (%s): van sueltas. %s"
                              % (u", ".join(nombres), conjunto["url"],
                                 hecho.get("error") or u""))
                continue
            visibles = [n["nombre"] for n, v in conjunto["miembros"] if v]
            primero = conjunto["miembros"][0][0]["id"]
            agrupada_por_id[primero] = (hecho, bool(visibles))
            for nodo, _ in conjunto["miembros"][1:]:
                absorbidas[nodo["id"]] = hecho["salida"]
            resultado["agrupadas"].append({
                "nombre": hecho["nombre"], "salida": hecho["salida"],
                "servicio": conjunto["url"], "capas": nombres,
                "encendidas": visibles, "avisos": hecho["avisos"]})
            avisos.append(
                u"%d capas del WMS %s juntas en una ('%s'): %s. Las subcapas "
                u"llevan el nombre del servicio, no el de QGIS%s"
                % (len(nombres), conjunto["url"], hecho["nombre"],
                   u", ".join(nombres),
                   u"; y con varias encendidas, el servicio las dibuja en SU "
                   u"orden, no en el de QGIS" if len(visibles) > 1 else u""))

    mxd = arcpy.mapping.MapDocument(plantilla)
    df = arcpy.mapping.ListDataFrames(mxd)[0]
    # Lo que ya traia la plantilla, contado igual que al verificar: en todos
    # los marcos y sin las subcapas de un WMS. Hasta la v0.7.0 se contaba de
    # otra forma y la verificacion fallaba sin motivo (R-20).
    previas_capas = len([c for c, g in _capas_del_documento(mxd) if not g])
    previas_grupos = len([c for c, g in _capas_del_documento(mxd) if g])
    n_plantilla = len(_primer_nivel(mxd, df))
    rotas_plantilla = [c.longName
                       for c in arcpy.mapping.ListBrokenDataSources(mxd)]
    if previas_capas or previas_grupos:
        avisos.append(u"la plantilla ya traia %d capas y %d grupos: se "
                      u"conservan debajo de las del proyecto"
                      % (previas_capas, previas_grupos))
    if rotas_plantilla:
        avisos.append(u"la plantilla ya traia capas con la fuente rota: %s"
                      % u", ".join(rotas_plantilla))
    srs, texto_srs = _srs_proyecto(raiz)
    if srs is not None:
        df.spatialReference = srs
    elif texto_srs:
        avisos.append(u"SRC del proyecto (%s) sin codigo EPSG: el marco de "
                      u"datos toma el de la primera capa" % texto_srs)
    if raiz.find("layer-tree-group/custom-order") is not None and \
            raiz.find("layer-tree-group/custom-order").get("enabled") == "1":
        avisos.append(u"el proyecto usa un orden de dibujado propio: el MXD "
                      u"dibuja en el orden del arbol de capas")
    grupo_vacio = _lyr_grupo_vacio(dir_tmp)
    puestas = {"capas": 0, "grupos": 0, "absorbidas": 0}

    def capas_arcpy(nodo):
        """Capa del arbol -> lista de capas de arcpy (vacia si se omite)."""
        if nodo["id"] in absorbidas:
            for r in por_id.get(nodo["id"], []):
                r["agrupada_en"] = absorbidas[nodo["id"]]
            return []
        if nodo["id"] in agrupada_por_id:
            hecho, visible = agrupada_por_id[nodo["id"]]
            for r in por_id.get(nodo["id"], []):
                r["agrupada_en"] = hecho["salida"]
            capa = arcpy.mapping.Layer(hecho["salida"])
            capa.name = hecho["nombre"]
            nodo["visible"] = visible
            return [capa]
        convertidas = [r for r in por_id.get(nodo["id"], []) if r["ok"]]
        salida = []
        for r in convertidas:
            capa = arcpy.mapping.Layer(r["salida"])
            capa.name = r.get("nombre") or nodo["nombre"]
            salida.append(capa)
            r["en_mxd"] = True
        if salida:
            # Una capa por reglas con alguna regla fallida entra A MEDIAS: lo
            # que falta se dice en `omitidas`. Hasta la v0.5.1 entraba con
            # ok=True, omitidas vacio y sin aviso (R-07).
            for r in por_id.get(nodo["id"], []):
                if not r["ok"]:
                    omitidas.append({
                        "nombre": u"%s › %s" % (nodo["nombre"],
                                                r.get("nombre") or u"?"),
                        "motivo": r.get("error") or u"sin motivo"})
            return salida
        ml = maplayers.get(nodo["id"])
        fallos = por_id.get(nodo["id"], [])
        if ml is not None and _raster_rgb(ml):
            ruta, _ = parser_qgis._partir_datasource(ml.findtext("datasource"))
            ruta = _resolver_datasource(ruta, dir_proyecto)
            lectura, regla = parser_qgis.remapear(ruta, remap)
            if lectura and os.path.exists(lectura):
                capa = arcpy.MakeRasterLayer_management(
                    lectura, u"rgb_%d" % len(avisos)).getOutput(0)
                if regla:
                    capa.findAndReplaceWorkspacePath(
                        capa.workspacePath,
                        parser_qgis.remapear(capa.workspacePath,
                                             [(regla[1], regla[0])])[0], False)
                capa.name = nodo["nombre"]
                # Respaldo: el RGB se convierte como cualquier capa; aqui solo
                # llega el que no se pudo traducir (p. ej. realces mezclados).
                avisos.append(u"'%s': raster RGB con el render por defecto de "
                              u"ArcMap, porque su estilo no se pudo traducir "
                              u"(%s)" % (nodo["nombre"], u"; ".join(
                                  r.get("error") or u"" for r in fallos)))
                return [capa]
        motivo = u"; ".join(r.get("error") or u"" for r in fallos) or \
            u"capa sin resultado de conversion"
        omitidas.append({"nombre": nodo["nombre"], "motivo": motivo})
        return []

    def poner(nodos, grupo):
        for nodo in nodos:
            if "grupo" in nodo:
                # Se crea solo si algo de dentro entra: un grupo vacio en el MXD
                # parece una capa convertida sin nada.
                g = arcpy.mapping.Layer(grupo_vacio)
                g.name = nodo["grupo"]
                g.visible = nodo["visible"]
                _anadir(g, grupo)
                nuevo = _ultimo_grupo(nodo["grupo"], grupo)
                antes = puestas["capas"]
                antes_absorbidas = puestas["absorbidas"]
                poner(nodo["hijos"], nuevo)
                if puestas["capas"] == antes:
                    arcpy.mapping.RemoveLayer(df, nuevo)
                    omitidas.append({
                        "nombre": u"[grupo] %s" % nodo["grupo"],
                        "motivo": u"sus capas WMS van en una capa agrupada de "
                                  u"otro grupo" if puestas["absorbidas"] >
                        antes_absorbidas else u"todas sus capas se omitieron"})
                else:
                    puestas["grupos"] += 1
                continue
            if nodo["id"] in absorbidas:
                puestas["absorbidas"] += 1
            for capa in capas_arcpy(nodo):
                capa.visible = nodo["visible"]
                _anadir(capa, grupo)
                puestas["capas"] += 1

    def _anadir(capa, grupo):
        if grupo is None:
            arcpy.mapping.AddLayer(df, capa, "BOTTOM")
        else:
            arcpy.mapping.AddLayerToGroup(df, grupo, capa, "BOTTOM")

    def _ultimo_grupo(nombre, grupo):
        # Con "BOTTOM" el grupo recien anadido (vacio) es el ultimo de la
        # lista en el orden de la tabla de contenidos.
        todas = arcpy.mapping.ListLayers(grupo if grupo is not None else mxd,
                                         "", None if grupo is not None else df)
        return [c for c in todas if c.isGroupLayer and c.name == nombre][-1]

    try:
        poner(_arbol_qgs(raiz), None)
        _plantilla_al_final(mxd, df, n_plantilla)
        extension = _extension_proyecto(raiz)
        if extension:
            df.extent = arcpy.Extent(*extension)
        mxd.relativePaths = True
        salida_dir = os.path.dirname(os.path.abspath(ruta_mxd))
        if not os.path.isdir(salida_dir):
            os.makedirs(salida_dir)
        mxd.saveACopy(ruta_mxd)
        resultado["mxd_en_disco"] = True
    except Exception as e:
        resultado.update({"error": u"montando el MXD: %s" % _texto_error(e),
                          "tipo_error": type(e).__name__})
        return resultado
    finally:
        mxd = None  # suelta el documento (py2: no se puede `del` aqui)

    # Verificacion REABRIENDO lo guardado: lo que cuenta es el fichero.
    try:
        m2 = arcpy.mapping.MapDocument(ruta_mxd)
    except Exception as e:
        resultado.update({"error": u"ArcGIS no puede reabrir el MXD que acaba "
                                   u"de guardar: %s" % _texto_error(e),
                          "tipo_error": "VerificacionFallida"})
        return resultado
    propias = _capas_del_documento(m2)
    rotas = arcpy.mapping.ListBrokenDataSources(m2)
    inesperadas = [c.longName for c in rotas
                   if not _es_rota_esperada(c, remap)]
    for nombre in rotas_plantilla:  # no son de esta conversion
        if nombre in inesperadas:
            inesperadas.remove(nombre)
    verificacion = {
        "capas": len([c for c, grupo in propias if not grupo]),
        "grupos": len([c for c, grupo in propias if grupo]),
        "rutas_relativas": bool(m2.relativePaths),
        "rotas": [c.longName for c in rotas],
        "rotas_inesperadas": inesperadas,
        "arbol": [(u"x " if c.visible else u"- ") + c.longName
                  for c, _ in propias]}
    if previas_capas or previas_grupos:
        verificacion["capas_de_la_plantilla"] = previas_capas + previas_grupos
    del m2
    resultado["verificacion"] = verificacion
    esperado = {"capas": puestas["capas"] + previas_capas,
                "grupos": puestas["grupos"] + previas_grupos}
    fallos = []
    if (verificacion["capas"], verificacion["grupos"]) != \
            (esperado["capas"], esperado["grupos"]):
        fallos.append(u"al reabrir hay %d capas y %d grupos; se pusieron %d y %d"
                      % (verificacion["capas"], verificacion["grupos"],
                         esperado["capas"], esperado["grupos"]))
    if not verificacion["rutas_relativas"]:
        fallos.append(u"el MXD reabierto no guarda rutas relativas")
    if inesperadas:
        fallos.append(u"fuentes rotas al reabrir: %s" % u", ".join(inesperadas))
    if fallos:
        resultado.update({"error": u"; ".join(fallos),
                          "tipo_error": "VerificacionFallida"})
        return resultado
    resultado["ok"] = True
    try:
        resultado["lyr_primer_nivel"] = _lyr_primer_nivel(ruta_mxd, dir_lyr,
                                                          n_plantilla)
    except Exception as e:
        # El .mxd ya esta hecho y verificado: esto es un extra, no lo tumba.
        avisos.append(u"no se pudieron escribir los .lyr de primer nivel: %s"
                      % _texto_error(e))
    return resultado


def _lyr_primer_nivel(ruta_mxd, dir_lyr, n_plantilla):
    """Un .lyr por nodo de PRIMER NIVEL del .mxd ya guardado (grupo entero o
    capa suelta), `NN_<nombre>.lyr` en el orden del arbol, en `dir_lyr`.

    Es el camino a un ArcMap ABIERTO: `add_layer(NN_grupo.lyr)` mete el grupo
    con su arbol, simbologia y visibilidades, sin abrir otro documento. Hasta
    la v0.5.0 habia que abrir el .mxd con arcpy y hacer `saveACopy` de cada
    capa a mano (ID2026_043, 2026-11-26). Las capas de la plantilla, que van
    al final, no se escriben. -> lista de rutas, en orden."""
    import arcpy
    mxd = arcpy.mapping.MapDocument(ruta_mxd)
    try:
        df = arcpy.mapping.ListDataFrames(mxd)[0]
        primer_nivel = _primer_nivel(mxd, df)
        if n_plantilla:
            primer_nivel = primer_nivel[:-n_plantilla]
        rutas = []
        for i, capa in enumerate(primer_nivel, 1):
            ruta = os.path.join(dir_lyr, u"%02d_%s.lyr"
                                % (i, _nombre_fichero(capa.name)))
            if os.path.exists(ruta):
                os.remove(ruta)
            capa.saveACopy(ruta)
            rutas.append(ruta)
        return rutas
    finally:
        del mxd


#: Claves del JSON con texto para el usuario, que puede citar un origen de
#: datos. Las de rutas (`salida`, `dato`...) no se tocan: son el contrato.
_CLAVES_DE_TEXTO = (u"error", u"motivo", u"avisos", u"servicio")


def _sin_credenciales(obj, es_texto=False):
    """Quita contrasenas de los textos del resultado (ver
    `parser_qgis.sin_credenciales`). Cinturon: el error de una capa PostGIS ya
    no lleva la URI, pero uno de arcpy o de un servicio podria citarla."""
    import parser_qgis
    if isinstance(obj, dict):
        return dict((k, _sin_credenciales(v, k in _CLAVES_DE_TEXTO))
                    for k, v in obj.items())
    if isinstance(obj, list):
        return [_sin_credenciales(v, es_texto) for v in obj]
    if es_texto and isinstance(obj, unicode):
        return parser_qgis.sin_credenciales(obj)
    return obj


def _imprimir_json(obj):
    """JSON utf-8 por stdout. `_unicodizar` es el cinturon: aunque algo entre
    en bytes al dict de resultado, aqui ya no puede reventar el json.dumps."""
    texto = json.dumps(_sin_credenciales(_unicodizar(obj)), ensure_ascii=False,
                       indent=2, sort_keys=True)
    if isinstance(texto, bytes):
        texto = texto.decode("utf-8", "replace")
    sys.stdout.write(texto.encode("utf-8") + "\n")


#: Claves de `--args-json` por modo: (obligatorias, opcionales). En el modo
#: "qml" hace falta `dato` (capa de fichero) o `servicio` (el `source()` de
#: una capa WMS/WMTS viva), uno de los dos.
_CLAVES_ARGS_JSON = {
    "qml": (("qml", "salida"),
            ("dato", "servicio", "nombre", "defquery", "dir_tmp",
             "sobrescribir")),
    "mxd": (("qgz", "salida"), ("plantilla", "remap", "dir_tmp",
                                "agrupar_wms")),
}


def _leer_args_json(ruta):
    """Fichero JSON en UTF-8 con los argumentos del emisor.

    Es la via del plugin: asi ni los textos con tilde (que en py2.7 llegan a
    `sys.argv` en cp1252 y rompen el JSON de salida) ni la def-query (llena de
    comillas) tienen que pasar por la linea de comandos.

    Clave `modo`: "qml" (por defecto: una capa, ver `_CLAVES_ARGS_JSON`) o
    "mxd" (el proyecto entero a un .mxd; `remap` es una lista de reglas
    "ORIGEN=DESTINO").
    """
    f = open(ruta, "rb")
    try:
        # utf-8-sig: el Bloc de notas y PowerShell anteponen un BOM.
        datos = json.loads(f.read().decode("utf-8-sig"))
    finally:
        f.close()
    if not isinstance(datos, dict):
        raise ValueError(u"%s no contiene un objeto JSON" % _u(ruta))
    modo = datos.pop("modo", "qml")
    if modo not in _CLAVES_ARGS_JSON:
        raise ValueError(u"modo '%s' desconocido en %s (validos: %s)"
                         % (modo, _u(ruta), u", ".join(sorted(
                             _CLAVES_ARGS_JSON))))
    obligatorias, opcionales = _CLAVES_ARGS_JSON[modo]
    faltan = [k for k in obligatorias if not datos.get(k)]
    if modo == "qml" and not (datos.get("dato") or datos.get("servicio")):
        faltan.append(u"dato o servicio")
    if faltan:
        raise ValueError(u"faltan claves obligatorias en %s: %s"
                         % (_u(ruta), u", ".join(faltan)))
    if modo == "qml" and datos.get("dato") and datos.get("servicio"):
        raise ValueError(u"%s lleva 'dato' y 'servicio': una capa es de "
                         u"fichero o de servicio, no las dos" % _u(ruta))
    sobran = [k for k in datos if k not in obligatorias + opcionales]
    if sobran:
        # Una clave de mas suele ser una errata (`def_query` por `defquery`):
        # ignorarla en silencio perderia la def-query sin que nadie lo note.
        raise ValueError(u"claves no reconocidas en %s: %s (validas en modo "
                         u"%s: %s)" % (_u(ruta), u", ".join(sorted(sobran)),
                                       modo, u", ".join(obligatorias +
                                                        opcionales)))
    datos["modo"] = modo
    return datos


def _responder(modo, entrada, salida, rc_fallo, funcion):
    """Ejecuta un modo del contrato e imprime SIEMPRE un JSON -> exit code.

    Una excepcion que no sea de una capa salia como traceback con el stdout
    vacio, y el plugin ensenaba «JSON no valido» (R-19). El traceback sigue
    yendo a stderr."""
    try:
        _comprobar_version()
        resultado = funcion()
    except Exception as e:
        if not isinstance(e, VersionNoSoportada):
            traceback.print_exc(file=sys.stderr)
        resultado = {"ok": False, "modo": modo, "entrada": entrada,
                     "error": _texto_error(e), "tipo_error": type(e).__name__,
                     "capas": [], "avisos": []}
        if modo == "mxd":
            resultado.update({"salida": salida, "omitidas": []})
    _imprimir_json(resultado)
    return 0 if resultado.get("ok") else rc_fallo


def _main(argv):
    import argparse
    # py2.7 entrega argv en bytes de la codepage ANSI: se decodifica ANTES de
    # que nada de esto entre en el dict de resultado (ver `_u`).
    argv = [_u(a) for a in argv]
    p = argparse.ArgumentParser(
        prog="emisor.py",
        description="Emite .lyr de ArcMap desde estilo QGIS (contrato F4).")
    p.add_argument("--batch", action="store_true",
                   help="modo batch: entrada=.qgz, salida=directorio")
    p.add_argument("--mxd", action="store_true",
                   help="modo MXD: entrada=.qgz, salida=.mxd (no sobrescribe)")
    p.add_argument("--agrupar-wms", dest="agrupar_wms", default=None,
                   choices=AGRUPAR_WMS,
                   help="modo --mxd: junta en una capa las WMS del mismo "
                        "servicio, dentro de cada grupo o en todo el proyecto")
    p.add_argument("--plantilla", default=None,
                   help="modo --mxd: .mxd de partida (por defecto, ISO A3 "
                        "horizontal de ArcGIS)")
    p.add_argument("--args-json", dest="args_json", default=None,
                   help="fichero JSON utf-8 con los argumentos; modo 'qml' "
                        "(qml, dato o servicio, salida...) o 'mxd' (qgz, "
                        "salida, plantilla, remap). Es la via del plugin: "
                        "evita la codepage de la linea de comandos")
    p.add_argument("--nombre", default=None,
                   help="nombre de la capa en el .lyr (modo .qml de una capa)")
    p.add_argument("--defquery", default=None,
                   help="definition query de la capa (modo .qml)")
    p.add_argument("--remap", action="append", default=[],
                   metavar="ORIGEN=DESTINO",
                   help="modo --batch, repetible: lee en DESTINO lo que el "
                        "proyecto tiene en ORIGEN y deja el .lyr apuntando a "
                        "ORIGEN (p.ej. \"Z:=L:\Mi unidad\Carto\")")
    p.add_argument("posicionales", nargs="*",
                   help=".qml <dato> <salida.lyr>  |  --batch .qgz <dir_salida>")
    args = p.parse_args(argv)
    if args.remap and not (args.batch or args.mxd):
        # En los modos .qml el llamador ya pasa la ruta del dato resuelta.
        p.error("--remap solo vale en los modos --batch y --mxd")
    if args.plantilla and not args.mxd:
        p.error("--plantilla solo vale en modo --mxd")
    if args.agrupar_wms and not args.mxd:
        p.error("--agrupar-wms solo vale en modo --mxd")

    if args.mxd:
        if len(args.posicionales) != 2:
            p.error("modo --mxd: <proyecto.qgz> <salida.mxd>")
        import parser_qgis
        try:
            reglas = [parser_qgis.parse_remap(r) for r in args.remap]
        except ValueError as e:
            p.error(_texto_error(e).encode("utf-8"))
        qgz, salida = args.posicionales
        return _responder("mxd", qgz, salida, 2, lambda: emitir_mxd(
            qgz, salida, plantilla=args.plantilla, remap=reglas,
            agrupar_wms=args.agrupar_wms))

    if args.args_json:
        if args.posicionales:
            p.error("--args-json no lleva argumentos posicionales")
        try:
            datos = _leer_args_json(args.args_json)
        except Exception as e:
            _imprimir_json({"ok": False, "modo": "qml",
                            "entrada": args.args_json,
                            "error": _texto_error(e),
                            "tipo_error": type(e).__name__,
                            "capas": [], "avisos": []})
            return 1
        if datos["modo"] == "mxd":
            import parser_qgis
            try:
                reglas = [parser_qgis.parse_remap(r)
                          for r in datos.get("remap") or []]
            except ValueError as e:
                _imprimir_json({"ok": False, "modo": "mxd",
                                "entrada": datos["qgz"],
                                "salida": datos["salida"],
                                "error": _texto_error(e),
                                "tipo_error": "ValueError", "capas": [],
                                "omitidas": [], "avisos": []})
                return 2
            return _responder(
                "mxd", datos["qgz"], datos["salida"], 2, lambda: emitir_mxd(
                    datos["qgz"], datos["salida"],
                    plantilla=datos.get("plantilla"), remap=reglas,
                    dir_tmp=datos.get("dir_tmp"),
                    agrupar_wms=datos.get("agrupar_wms")))
        return _responder(
            "qml", datos["qml"], datos["salida"], 1, lambda: emitir_qml(
                datos["qml"], datos.get("dato"), datos["salida"],
                nombre=datos.get("nombre"), defquery=datos.get("defquery"),
                dir_tmp=datos.get("dir_tmp"), servicio=datos.get("servicio"),
                sobrescribir=datos.get("sobrescribir", True)))

    if args.batch:
        if len(args.posicionales) != 2:
            p.error("modo --batch: <proyecto.qgz> <dir_salida>")
        import parser_qgis
        try:
            reglas = [parser_qgis.parse_remap(r) for r in args.remap]
        except ValueError as e:
            p.error(_texto_error(e).encode("utf-8"))
        qgz, salida = args.posicionales
        return _responder("qgz", qgz, salida, 2,
                          lambda: emitir_qgz(qgz, salida, remap=reglas))

    if len(args.posicionales) != 3:
        p.error("modo .qml: <estilo.qml> <ruta_dato> <salida.lyr>")
    qml, dato, salida = args.posicionales
    return _responder("qml", qml, salida, 1, lambda: emitir_qml(
        qml, dato, salida, nombre=args.nombre, defquery=args.defquery))


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
