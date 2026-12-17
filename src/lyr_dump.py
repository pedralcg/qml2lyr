# -*- coding: utf-8 -*-
"""Lector de .lyr via ArcObjects: vuelca el renderer a un dict comparable.

Base del test de regresion (los .lyr son binarios, no se pueden diffear).
Tambien es la semilla de una futura direccion inversa .lyr -> .qml.

Ejecutar con el Python 2.7 de ArcGIS 10.5.

Alcance F2: SimpleRenderer y UniqueValueRenderer; simbolos SimpleFill,
SimpleLine, LineFill (tramado) y SimpleMarker. Los renderers raster llegan
en F3.
"""
import sys
sys.coinit_flags = 2
import json

from emisor import _init_arcobjects, _lib_path, _mods, _nobj, _qi

# esriSimpleLineStyle
_NOMBRE_ESTILO_LINEA = {0: "solid", 1: "dash", 2: "dot", 3: "dashdot",
                        4: "dashdotdot", 5: "no"}
# esriSimpleFillStyle
_NOMBRE_ESTILO_RELLENO = {0: "solid", 1: "null", 2: "horizontal", 3: "vertical",
                          4: "diagonal_adelante", 5: "diagonal_atras",
                          6: "cruz", 7: "cruz_diagonal"}
# esriSimpleMarkerStyle
_NOMBRE_ESTILO_MARCADOR = {0: "circulo", 1: "cuadrado", 2: "cruz", 3: "equis",
                           4: "diamante"}


def _dump_color(color_obj):
    if color_obj is None:
        return None
    D, _ = _mods()
    c = _qi(color_obj, D.IRgbColor)
    if c is None:
        return {"tipo": "no-rgb"}
    return {"rgb": [c.Red, c.Green, c.Blue], "transparencia": c.Transparency,
            "nulo": bool(c.NullColor)}


def _patron_linea(sym):
    """Patron de guiones de una linea cartografica (`ILineProperties.Template`)
    -> {"patron": [(marca, hueco), ...], "intervalo": x}, o {} si es continua.

    Un Template nulo es una linea CONTINUA, pero leerlo revienta con
    «NULL COM pointer access» en vez de devolver None (visto en «Camino
    forestal» de una Base Cartografica, 2026-11-26)."""
    D, _ = _mods()
    props = _qi(sym, D.ILineProperties)
    if props is None:
        return {}
    try:
        plantilla = props.Template
        n = plantilla.PatternElementCount
    except ValueError:
        return {}
    if not n:
        return {}
    return {"patron": [[round(x, 3) for x in plantilla.GetPatternElement(k)]
                       for k in range(n)],
            "intervalo": round(plantilla.Interval, 3)}


def _dump_linea(sym):
    """Cualquier ILineSymbol -> dict. Lo que no se reconoce sale como
    `no-soportado` con su clase: un volcado que devolviera el nombre del
    puntero haria pasar por iguales dos contornos distintos en la regresion.

    El multicapa se prueba el PRIMERO. Sus capas van en el orden de
    ArcObjects: la 0 es la de ARRIBA, al reves que en QGIS. HashLine y
    MarkerLine solo se identifican."""
    if sym is None:
        return None
    D, _ = _mods()
    ml = _qi(sym, D.IMultiLayerLineSymbol)
    if ml is not None:
        return {"tipo": "MultiLayerLine",
                "capas": [_dump_linea(ml.Layer[i])
                          for i in range(ml.LayerCount)]}
    ls = _qi(sym, D.ISimpleLineSymbol)
    if ls is not None:
        d = {"tipo": "SimpleLine",
             "estilo": _NOMBRE_ESTILO_LINEA.get(ls.Style, ls.Style)}
        if d["estilo"] != "no":
            d["color"] = _dump_color(ls.Color)
            d["ancho_pt"] = round(ls.Width, 3)
        return d
    for interfaz, clase in ((D.IHashLineSymbol, "HashLine"),
                            (D.IMarkerLineSymbol, "MarkerLine")):
        if _qi(sym, interfaz) is not None:
            return {"tipo": "no-soportado", "clase": clase}
    cl = _qi(sym, D.ICartographicLineSymbol)
    if cl is not None:
        d = {"tipo": "CartographicLine", "color": _dump_color(cl.Color),
             "ancho_pt": round(cl.Width, 3), "cap": int(cl.Cap),
             "join": int(cl.Join)}
        d.update(_patron_linea(sym))
        return d
    return {"tipo": "no-soportado", "clase": type(sym).__name__}


def _dump_marcador(ms):
    d = {"tipo": "SimpleMarker",
         "estilo": _NOMBRE_ESTILO_MARCADOR.get(ms.Style, ms.Style),
         "color": _dump_color(ms.Color),
         "tamanyo_pt": round(ms.Size, 3),
         "contorno": bool(ms.Outline)}
    if d["contorno"]:
        d["contorno_color"] = _dump_color(ms.OutlineColor)
        d["contorno_pt"] = round(ms.OutlineSize, 3)
    # Solo si hay rotacion, como `transparencia_pct`: asi el volcado de los
    # golden anteriores (todos con Angle 0) no cambia de forma.
    if round(ms.Angle, 3):
        d["angulo"] = round(ms.Angle, 3)
    return d


def _dump_simbolo(sym):
    """Cualquier ISymbol -> dict canonico. Orden: el mas especifico primero.

    OJO: LineFillSymbol tambien responde a IFillSymbol, por eso se prueba
    antes que SimpleFillSymbol.
    """
    if sym is None:
        return None
    D, _ = _mods()

    # El multicapa responde tambien a IFillSymbol: probarlo el PRIMERO.
    ml = _qi(sym, D.IMultiLayerFillSymbol)
    if ml is not None:
        return {"tipo": "MultiLayerFill",
                "capas": [_dump_simbolo(ml.Layer[i])
                          for i in range(ml.LayerCount)]}

    # PictureFillSymbol tambien responde a IFillSymbol: antes que SimpleFill.
    pf = _qi(sym, D.IPictureFillSymbol)
    if pf is not None:
        d = {"tipo": "PictureFill",
             "angulo": round(pf.Angle, 3),
             "contorno": _dump_linea(_qi(pf, D.IFillSymbol).Outline)}
        # Fondo nulo = trama de 1 bit con el color del relleno. Solo entonces
        # se vuelcan color y fondo: asi los volcados de RasterFill no cambian.
        fondo = _qi(pf.BackgroundColor, D.IColor) if pf.BackgroundColor \
            else None
        if fondo is not None and fondo.NullColor:
            d["color"] = _dump_color(_qi(pf, D.IFillSymbol).Color)
            d["fondo"] = "transparente"
        pic = pf.Picture
        d["tiene_imagen"] = pic is not None
        if pic is not None:
            try:
                d["imagen_tipo"] = int(pic.Type)
            except Exception:
                pass
        return d

    # MarkerFillSymbol tambien responde a IFillSymbol: antes que SimpleFill.
    mf = _qi(sym, D.IMarkerFillSymbol)
    if mf is not None:
        prop = _qi(sym, D.IFillProperties)
        return {"tipo": "MarkerFill",
                "estilo": "rejilla" if mf.Style == D.esriMFSGrid else mf.Style,
                "sep_pt": [round(prop.XSeparation, 3),
                           round(prop.YSeparation, 3)],
                "desfase_pt": [round(prop.XOffset, 3), round(prop.YOffset, 3)],
                "marcador": _dump_simbolo(mf.MarkerSymbol),
                "contorno": _dump_linea(_qi(mf, D.IFillSymbol).Outline)}

    lf = _qi(sym, D.ILineFillSymbol)
    if lf is not None:
        return {"tipo": "LineFill",
                "color": _dump_color(lf.Color),
                "angulo": round(lf.Angle, 3),
                "separacion_pt": round(lf.Separation, 3),
                "linea": _dump_linea(lf.LineSymbol),
                "contorno": _dump_linea(_qi(lf, D.IFillSymbol).Outline)}

    fs = _qi(sym, D.ISimpleFillSymbol)
    if fs is not None:
        return {"tipo": "SimpleFill",
                "estilo": _NOMBRE_ESTILO_RELLENO.get(fs.Style, fs.Style),
                "color": _dump_color(fs.Color),
                "contorno": _dump_linea(fs.Outline)}

    mlm = _qi(sym, D.IMultiLayerMarkerSymbol)
    if mlm is not None:
        d = {"tipo": "MultiLayerMarker",
             "capas": [_dump_simbolo(mlm.Layer[i])
                       for i in range(mlm.LayerCount)]}
        mascara = _qi(sym, D.IMask)
        if mascara is not None and mascara.MaskStyle == D.esriMSHalo:
            relleno = _qi(mascara.MaskSymbol, D.ISimpleFillSymbol)
            d["halo"] = {"tamanyo_pt": round(mascara.MaskSize, 3),
                         "color": _dump_color(relleno.Color)
                         if relleno is not None else None}
        return d

    cm = _qi(sym, D.ICharacterMarkerSymbol)
    if cm is not None:
        d = {"tipo": "CharacterMarker",
             "fuente": cm.Font.Name,
             "caracter": int(cm.CharacterIndex),
             "color": _dump_color(cm.Color),
             "tamanyo_pt": round(cm.Size, 3)}
        if round(cm.Angle, 3):
            d["angulo"] = round(cm.Angle, 3)
        return d

    ms = _qi(sym, D.ISimpleMarkerSymbol)
    if ms is not None:
        return _dump_marcador(ms)

    # Cualquier linea (simple, cartografica, multicapa...): _dump_linea sabe
    # cuales reconoce y marca el resto como no-soportado.
    if _qi(sym, D.ILineSymbol) is not None:
        return _dump_linea(sym)

    return {"tipo": "no-soportado", "clase": type(sym).__name__}


def _dump_valores_unicos(uv):
    """IUniqueValueRenderer -> dict. Conserva el orden de clases del renderer."""
    campos = [uv.Field[i] for i in range(uv.FieldCount)]
    clases = []
    for i in range(uv.ValueCount):
        valor = uv.Value[i]
        clase = {"valor": valor,
                 "label": uv.Label[valor] or u"",
                 "simbolo": _dump_simbolo(uv.Symbol[valor])}
        try:
            # Solo existe para un valor agrupado bajo otro (AddReferenceValue);
            # para uno propio, ArcObjects da E_INVALIDARG.
            clase["referencia"] = uv.ReferenceValue[valor]
        except Exception:
            pass
        clases.append(clase)
    d = {"tipo": "valores_unicos",
         "campos": campos,
         "clases": clases,
         "usa_default": bool(uv.UseDefaultSymbol)}
    if len(campos) > 1:
        d["separador"] = uv.FieldDelimiter
    if d["usa_default"]:
        d["default_label"] = uv.DefaultLabel or u""
        d["default_simbolo"] = _dump_simbolo(uv.DefaultSymbol)
    return d


def _dump_renderer(rend):
    _, CA = _mods()

    uv = _qi(rend, CA.IUniqueValueRenderer)
    if uv is not None:
        return _dump_valores_unicos(uv)

    cb = _qi(rend, CA.IClassBreaksRenderer)
    if cb is not None:
        return {"tipo": "cortes",
                "campo": cb.Field,
                "minimo": round(cb.MinimumBreak, 6),
                "clases": [{"corte_superior": round(cb.Break[i], 6),
                            "label": cb.Label[i] or u"",
                            "simbolo": _dump_simbolo(cb.Symbol[i])}
                           for i in range(cb.BreakCount)]}

    sr = _qi(rend, CA.ISimpleRenderer)
    if sr is not None:
        return {"tipo": "simple", "label": sr.Label or u"",
                "simbolo": _dump_simbolo(sr.Symbol)}

    return {"tipo": "no-soportado", "clase": type(rend).__name__}


def _dump_rgb(rgb, rend):
    """RasterRGBRenderer -> dict (bandas desde 1, como en QGIS)."""
    _, CA = _mods()
    d = {"tipo": "raster_rgb", "bandas": [
        (idx + 1) if usar else None for usar, idx in (
            (rgb.UseRedBand, rgb.RedBandIndex),
            (rgb.UseGreenBand, rgb.GreenBandIndex),
            (rgb.UseBlueBand, rgb.BlueBandIndex))]}
    rgb2 = _qi(rend, CA.IRasterRGBRenderer2)
    if rgb2 is not None and rgb2.UseAlphaBand:
        d["alfa"] = rgb2.AlphaBandIndex + 1
    est = _qi(rend, CA.IRasterStretch2)
    d["estirado"] = {CA.esriRasterStretch_NONE: "ninguno",
                     CA.esriRasterStretch_MinimumMaximum: "minmax"}.get(
        est.StretchType, "otro:%s" % est.StretchType)
    if d["estirado"] == "minmax" and \
            est.StretchStatsType == CA.esriRasterStretchStats_GlobalStats:
        # Tramo EFECTIVO por banda (medido, ver el emisor): en 8 bits, las
        # estadisticas tal cual; en otros tipos ArcMap pinta entre min + 5% y
        # max - 5%.
        import comtypes.gen.esriDataSourcesRaster as DSR
        import comtypes.gen.esriGeoDatabase as GDB
        raster = _qi(rend, CA.IRasterRenderer).Raster
        tipo = _qi(raster, DSR.IRasterProps).PixelType
        ocho_bits = tipo in (GDB.PT_UCHAR, GDB.PT_CHAR)
        tramos = []
        estadisticas = est.StretchStats
        for i in range(estadisticas.Count):
            h = _qi(estadisticas.Element[i], DSR.IStatsHistogram)
            margen = 0.0 if ocho_bits else 0.05 * (h.Max - h.Min)
            tramos.append([round(h.Min + margen, 3), round(h.Max - margen, 3)])
        d["tramos"] = tramos
    return d


def _dump_renderer_raster(rend):
    _, CA = _mods()

    rgb = _qi(rend, CA.IRasterRGBRenderer)
    if rgb is not None:
        return _dump_rgb(rgb, rend)

    uv = _qi(rend, CA.IRasterUniqueValueRenderer)
    if uv is not None:
        clases = []
        for h in range(uv.HeadingCount):
            for i in range(uv.ClassCount[h]):
                clases.append({
                    # Una clase raster puede agrupar varios valores.
                    "valores": [uv.Value[h, i, v]
                                for v in range(uv.ValueCount[h, i])],
                    "label": uv.Label[h, i] or u"",
                    "simbolo": _dump_simbolo(uv.Symbol[h, i])})
        return {"tipo": "raster_valores_unicos", "campo": uv.Field,
                "clases": clases, "usa_default": bool(uv.UseDefaultSymbol)}

    cc = _qi(rend, CA.IRasterClassifyColorRampRenderer)
    if cc is not None:
        # Break[0] es el minimo; el techo de la clase i es Break[i+1].
        return {"tipo": "raster_cortes",
                "minimo": round(cc.Break[0], 6),
                "clases": [{"corte_superior": round(cc.Break[i + 1], 6),
                            "label": cc.Label[i] or u"",
                            "simbolo": _dump_simbolo(cc.Symbol[i])}
                           for i in range(cc.ClassCount)]}

    st = _qi(rend, CA.IRasterStretchColorRampRenderer)
    if st is not None:
        return {"tipo": "raster_estirado",
                "banda": int(st.BandIndex),
                "label_min": st.LabelLow or u"",
                "label_max": st.LabelHigh or u"",
                "rampa": _dump_rampa(st.ColorRamp)}

    return {"tipo": "no-soportado", "clase": type(rend).__name__}


def _rgb_de(color_obj):
    """IColor -> [R,G,B] via la propiedad IColor.RGB (BGR empaquetado).

    Los getters tipados (IRgbColor.Red/Green/Blue) y la enumeracion .Colors de
    una rampa son poco fiables en este build de ArcObjects (devuelven NULL o el
    enum no termina). IColor.RGB si es de fiar.
    """
    D, _ = _mods()
    ic = _qi(color_obj, D.IColor)
    if ic is None:
        return None
    bgr = int(ic.RGB)
    return [bgr & 255, (bgr >> 8) & 255, (bgr >> 16) & 255]


def _dump_rampa(ramp):
    """IColorRamp -> estructura verificable de la rampa.

    Releida de un .lyr, la rampa NO conserva sus 256 colores materializados
    (Size vuelve 0; ArcMap los regenera al dibujar), pero SI conserva su
    definicion: los tramos con FromColor/ToColor. Se vuelca eso, que reproduce
    las paradas de color de QGIS y es lo comparable en el test.
    """
    if ramp is None:
        return None
    D, _ = _mods()
    multi = _qi(ramp, D.IMultiPartColorRamp)
    if multi is not None:
        return {"tipo": "multiparte",
                "tramos": [{"de": _rgb_de(_qi(multi.Ramp[i],
                                              D.IAlgorithmicColorRamp).FromColor),
                            "a": _rgb_de(_qi(multi.Ramp[i],
                                            D.IAlgorithmicColorRamp).ToColor)}
                           for i in range(multi.NumberOfRamps)]}
    alg = _qi(ramp, D.IAlgorithmicColorRamp)
    if alg is not None:
        return {"tipo": "tramo", "de": _rgb_de(alg.FromColor),
                "a": _rgb_de(alg.ToColor)}
    return {"tipo": "otra", "tamanyo": int(ramp.Size)}


def _dump_etiquetas(capa_geo):
    """Clases de etiqueta de la capa (solo si las muestra)."""
    D, CA = _mods()
    col = _qi(capa_geo.AnnotationProperties,
              CA.IAnnotateLayerPropertiesCollection2)
    clases = []
    for k in range(col.Count):
        anotar = col.Properties[k]
        lep = _qi(anotar, CA.ILabelEngineLayerProperties)
        if lep is None:
            clases.append({"tipo": "no-estandar"})
            continue
        ts = lep.Symbol
        fuente = ts.Font
        clase = {"expresion": lep.Expression,
                 "fuente": fuente.Name, "tamano": round(ts.Size, 3),
                 "negrita": bool(fuente.Bold), "cursiva": bool(fuente.Italic),
                 "color": _dump_color(ts.Color)}
        mascara = _qi(ts, D.IMask)
        if mascara is not None and mascara.MaskStyle == D.esriMSHalo:
            clase["halo"] = {"tamano": round(mascara.MaskSize, 3),
                             "color": _dump_color(
                                 _qi(mascara.MaskSymbol, D.IFillSymbol).Color)}
        ap = _qi(anotar, CA.IAnnotateLayerProperties)
        if ap.AnnotationMinimumScale:
            clase["escala_min"] = float(ap.AnnotationMinimumScale)
        if ap.AnnotationMaximumScale:
            clase["escala_max"] = float(ap.AnnotationMaximumScale)
        clases.append(clase)
    return clases


def _wms_encendidas(capa, visible_arriba):
    """Nombres WMS de las hojas que se VEN: visibles ellas y todos sus padres.
    Una hoja encendida bajo un grupo apagado no pinta nada."""
    _, CA = _mods()
    visible = visible_arriba and bool(capa.Visible)
    hoja = _qi(capa, CA.IWMSLayer)
    if hoja is not None:
        return [hoja.WMSLayerDescription.Name] if visible else []
    compuesta = _qi(capa, CA.ICompositeLayer)
    nombres = []
    if compuesta is not None:
        for i in range(compuesta.Count):
            nombres.extend(_wms_encendidas(compuesta.Layer[i], visible))
    return nombres


def dump_lyr(ruta_lyr):
    """Abre un .lyr y devuelve un dict canonico de su simbologia."""
    _init_arcobjects()
    _, CA = _mods()
    lf = _nobj(CA.LayerFile, CA.ILayerFile)
    lf.Open(ruta_lyr)
    try:
        layer = lf.Layer
        resultado = {"nombre": layer.Name}
        efectos = _qi(layer, CA.ILayerEffects)
        if efectos is not None and efectos.Transparency:
            resultado["transparencia_pct"] = int(efectos.Transparency)
        # Visibilidad por escala (ILayer). Se vuelca solo cuando hay limite,
        # igual que la transparencia: 0 = sin limite y es el caso normal.
        if layer.MinimumScale:
            resultado["escala_min"] = float(layer.MinimumScale)
        if layer.MaximumScale:
            resultado["escala_max"] = float(layer.MaximumScale)
        if _qi(layer, CA.IWMSMapLayer) is not None:
            from comtypes.client import GetModule
            GetModule(_lib_path() + "esriGISClient.olb")
            import comtypes.gen.esriGISClient as GC
            # La URL, de la conexion guardada: IWMSMapLayer.WMSServiceDescription
            # no se deja leer desde comtypes.
            conexion = _qi(layer, CA.IDataLayer).DataSourceName
            props = _qi(conexion, GC.IWMSConnectionName).ConnectionProperties
            resultado["wms"] = {"url": props.GetProperty(u"URL"),
                                "encendidas": _wms_encendidas(layer, True)}
            return resultado
        wmts = _qi(layer, CA.IWMTSLayer)
        if wmts is not None:
            from comtypes.client import GetModule
            GetModule(_lib_path() + "esriGISClient.olb")
            import comtypes.gen.esriGISClient as GC
            props = _qi(wmts.DataSourceName,
                        GC.IWMTSConnectionName).ConnectionProperties
            resultado["wmts"] = {"url": props.GetProperty(u"URL"),
                                 "capa": wmts.LayerName,
                                 "matriz": wmts.TileMatrixSet,
                                 "estilo": wmts.Style,
                                 "formato": wmts.ImageFormat}
            return resultado
        rl = _qi(layer, CA.IRasterLayer)
        if rl is not None:
            resultado["renderer"] = _dump_renderer_raster(rl.Renderer)
            return resultado
        gfl = _qi(layer, CA.IGeoFeatureLayer)
        if gfl is not None:
            resultado["renderer"] = _dump_renderer(gfl.Renderer)
        niveles = _qi(layer, CA.ISymbolLevels)
        if niveles is not None and niveles.UseSymbolLevels:
            resultado["niveles_simbolo"] = True
        if gfl is not None and gfl.DisplayAnnotation:
            resultado["etiquetas"] = _dump_etiquetas(gfl)
        fld = _qi(layer, CA.IFeatureLayerDefinition)
        if fld is not None and fld.DefinitionExpression:
            resultado["defquery"] = fld.DefinitionExpression
        return resultado
    finally:
        lf.Close()


def dump_json(ruta_lyr):
    """Volcado canonico en texto: lo que compara el test de regresion."""
    return json.dumps(dump_lyr(ruta_lyr), indent=2, sort_keys=True,
                      ensure_ascii=False)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("uso: python lyr_dump.py <archivo.lyr>")
        sys.exit(2)
    print(dump_json(sys.argv[1]).encode("utf-8"))
