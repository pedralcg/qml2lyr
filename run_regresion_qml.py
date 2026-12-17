# -*- coding: utf-8 -*-
"""Regresion del camino del PLUGIN: .qml -> emisor.py (SUBPROCESO) -> .lyr.

La regresion contra proyectos reales ejercitaba solo el camino batch/.qgz
(`parse_maplayer` + `emitir`). El camino que usa de verdad el plugin -- `parse_qml` + `emitir_qml`,
y sobre todo el CONTRATO del subproceso -- no tenia ningun test, y justo ahi
vivian tres fallos: la def-query se perdia, la opacidad de capa se perdia y un
argumento con tilde reventaba el JSON de salida DESPUES de escribir el .lyr.

Aqui `emisor.py` se lanza como proceso hijo de verdad, en sus DOS modos (el
`--args-json` que usa el plugin y el posicional clasico), sobre datos
sinteticos creados con arcpy, y el resultado se verifica con `lyr_dump`.

    C:\\Python27\\ArcGIS10.5\\python.exe run_regresion_qml.py [nombre_caso ...]

Sin argumentos corre todos los casos. No usa datos externos: los
datos sinteticos y las salidas viven en `tmp/` y `out/`, ambos en .gitignore.
"""
import json
import os
import subprocess
import sys

RAIZ = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(RAIZ, "src")
sys.path.insert(0, SRC)

import lyr_dump
import parser_qgis

EMISOR = os.path.join(SRC, "emisor.py")
DIR_QML = os.path.join(RAIZ, "tests", "fixtures", "qml")
DIR_DATOS = os.path.join(RAIZ, "tmp", "regresion_qml")
DIR_OUT = os.path.join(RAIZ, "out", "qml")

SHP_POLIGONOS = os.path.join(DIR_DATOS, "poligonos.shp")
SHP_LINEAS = os.path.join(DIR_DATOS, "lineas.shp")
SHP_PUNTOS = os.path.join(DIR_DATOS, "puntos.shp")
RASTER = os.path.join(DIR_DATOS, "paleta.tif")
#: Lineas que se cruzan entre si y hacen angulo (niveles, extremos y uniones).
SHP_CRUCES = os.path.join(DIR_DATOS, "cruces.shp")
#: 3x3 en 8 bits con la celda del centro SIN DATO (255).
RASTER_NODATA = os.path.join(DIR_DATOS, "nodata.tif")
GPKG = os.path.join(DIR_DATOS, "zonas.gpkg")
GPKG_CAPA = GPKG + u"\\main.zonas"
# Dos campos de texto con nulos: G y R. En la geodatabase son NULL de verdad;
# el shapefile no los guarda y lleva '' (ArcMap lo lee ' ', QGIS NULL).
FILAS_NULOS = [(u"1", u"Forestal MUP"), (u"1", u""), (u"1", None),
               (None, u"Rural"), (None, None), (u"9", u"Otro")]
GDB_NULOS = os.path.join(DIR_DATOS, "nulos.gdb")
FC_NULOS = os.path.join(GDB_NULOS, "cuadros")
SHP_NULOS = os.path.join(DIR_DATOS, "cuadros_nulos.shp")
# Estirados (R-08, R-09): 3x3 flotantes. RASTER_ESTIRADO va de 0 a 100 (las
# paradas del fixture, de 20 a 80, no lo cubren); RASTER_ESTIRADO_DESIGUAL de
# 0 a 1000 con paradas en 0, 10 y 1000 (un tramo fino y uno ancho).
RASTER_ESTIRADO = os.path.join(DIR_DATOS, "estirado.tif")
RASTER_ESTIRADO_DESIGUAL = os.path.join(DIR_DATOS, "estirado_desigual.tif")
VALORES_ESTIRADO = [[0.0, 10.0, 20.0], [35.0, 50.0, 65.0], [80.0, 90.0, 100.0]]
VALORES_ESTIRADO_DESIGUAL = [[0.0, 2.0, 5.0], [8.0, 10.0, 100.0],
                             [500.0, 900.0, 1000.0]]
# Campos numericos con decimales (R-01): Double y Float, en GDB y shapefile.
# 0.1 + 0.2 es 0.30000000000000004 en Double y ArcMap lo compone como «0,3»;
# 0.00001 lo compone «0,00001» (sin exponente) y 2/3 con 15 cifras.
VALORES_DECIMALES = [1.5, 3.0, 0.1 + 0.2, 2.0 / 3, 0.00001, -2.75]
GDB_DECIMALES = os.path.join(DIR_DATOS, "decimales.gdb")
FC_DECIMALES = os.path.join(GDB_DECIMALES, "decimales")
SHP_DECIMALES = os.path.join(DIR_DATOS, "decimales.shp")
RASTER_RGB = os.path.join(DIR_DATOS, "rgb.tif")
RASTER_RGB16 = os.path.join(DIR_DATOS, "rgb16.tif")
# Raster flotante SIN estadisticas: el caso de la pendiente de Majal Blanco.
RASTER_CORTES = os.path.join(DIR_DATOS, "cortes.tif")
# Sidecar que escribe GDAL (estadisticas aproximadas, SIN histograma), como el
# que deja QGIS junto a un raster que ha abierto. Lo genera GDAL desde
# tests/generar_fixtures_qgis.py; no se escribe a mano.
AUX_GDAL_CORTES = os.path.join(RAIZ, "tests", "fixtures", "aux_gdal",
                               "cortes.tif.aux.xml")

# Nombre y ruta con tilde: es lo que reventaba el contrato del subproceso.
NOMBRE_TILDE = u"Vías pecuarias"
# Ω no existe en cp1252: solo puede viajar por el fichero de argumentos.
NOMBRE_EXOTICO = u"Vías pecuarias Ω"


# --------------------------------------------------------------------- datos
def _preparar_datos():
    """Datos sinteticos con arcpy. Se crean una vez y se reutilizan."""
    import arcpy
    arcpy.env.overwriteOutput = True
    if not os.path.isdir(DIR_DATOS):
        os.makedirs(DIR_DATOS)
    sr = arcpy.SpatialReference(25830)  # ETRS89 / UTM 30N

    if not arcpy.Exists(SHP_POLIGONOS):
        arcpy.CreateFeatureclass_management(DIR_DATOS, "poligonos.shp",
                                            "POLYGON", spatial_reference=sr)
        arcpy.AddField_management(SHP_POLIGONOS, "TIPO", "TEXT",
                                  field_length=20)
        cur = arcpy.da.InsertCursor(SHP_POLIGONOS, ["SHAPE@", "TIPO"])
        for i, tipo in enumerate([u"A", u"B"]):
            x, y = 600000 + i * 200, 4200000
            anillo = arcpy.Array([arcpy.Point(x, y), arcpy.Point(x + 100, y),
                                  arcpy.Point(x + 100, y + 100),
                                  arcpy.Point(x, y + 100), arcpy.Point(x, y)])
            cur.insertRow([arcpy.Polygon(anillo, sr), tipo])
        del cur

    if not arcpy.Exists(SHP_LINEAS):
        arcpy.CreateFeatureclass_management(DIR_DATOS, "lineas.shp",
                                            "POLYLINE", spatial_reference=sr)
        arcpy.AddField_management(SHP_LINEAS, "TIPO", "TEXT", field_length=20)
        cur = arcpy.da.InsertCursor(SHP_LINEAS, ["SHAPE@", "TIPO"])
        for i, tipo in enumerate([u"rio", u"rambla", u"acequia"]):
            puntos = arcpy.Array([arcpy.Point(600000 + i * 100, 4200000),
                                  arcpy.Point(600100 + i * 100, 4200100)])
            cur.insertRow([arcpy.Polyline(puntos, sr), tipo])
        del cur

    if not arcpy.Exists(SHP_CRUCES):
        arcpy.CreateFeatureclass_management(DIR_DATOS, "cruces.shp",
                                            "POLYLINE", spatial_reference=sr)
        arcpy.AddField_management(SHP_CRUCES, "TIPO", "TEXT", field_length=20)
        cur = arcpy.da.InsertCursor(SHP_CRUCES, ["SHAPE@", "TIPO"])
        for tipo, vertices in ((u"A", [(20, 50), (180, 50)]),
                               (u"B", [(60, 20), (60, 80)]),
                               (u"A", [(110, 10), (140, 90), (170, 10)])):
            cur.insertRow([arcpy.Polyline(arcpy.Array([
                arcpy.Point(600000 + x, 4200000 + y) for x, y in vertices]),
                sr), tipo])
        del cur

    if not arcpy.Exists(RASTER_NODATA):
        import numpy
        arr = numpy.array([[0, 60, 120], [180, 255, 240], [30, 90, 200]],
                          dtype="uint8")
        arcpy.NumPyArrayToRaster(arr, arcpy.Point(600000, 4200000), 10, 10,
                                 255).save(RASTER_NODATA)
        arcpy.DefineProjection_management(RASTER_NODATA, sr)
        arcpy.CalculateStatistics_management(RASTER_NODATA)

    if not arcpy.Exists(SHP_PUNTOS):
        arcpy.CreateFeatureclass_management(DIR_DATOS, "puntos.shp", "POINT",
                                            spatial_reference=sr)
        arcpy.AddField_management(SHP_PUNTOS, "TIPO", "TEXT", field_length=20)
        cur = arcpy.da.InsertCursor(SHP_PUNTOS, ["SHAPE@", "TIPO"])
        for i, tipo in enumerate([u"hito", u"vertice"]):
            cur.insertRow([arcpy.Point(600000 + i * 50, 4200000), tipo])
        del cur

    if not arcpy.Exists(RASTER):
        import numpy
        arr = numpy.array([[0, 1, 2], [1, 2, 0], [2, 0, 1]], dtype="int32")
        ras = arcpy.NumPyArrayToRaster(arr, arcpy.Point(600000, 4200000),
                                       10, 10)
        ras.save(RASTER)
        arcpy.DefineProjection_management(RASTER, sr)
        arcpy.CalculateStatistics_management(RASTER)

    if not arcpy.Exists(RASTER_CORTES):
        import numpy
        arr = numpy.array([[1.5, 12.0, 25.0], [40.0, 7.0, 33.0],
                           [18.0, 2.25, 45.0]], dtype="float32")
        ras = arcpy.NumPyArrayToRaster(arr, arcpy.Point(600000, 4200000),
                                       10, 10)
        ras.save(RASTER_CORTES)
        arcpy.DefineProjection_management(RASTER_CORTES, sr)
        # Sin CalculateStatistics a proposito: cada caso decide que sidecar
        # lleva el raster.
        for sidecar in (RASTER_CORTES + ".aux.xml", RASTER_CORTES + ".xml"):
            if os.path.exists(sidecar):
                os.remove(sidecar)

    for ruta, valores in ((RASTER_ESTIRADO, VALORES_ESTIRADO),
                          (RASTER_ESTIRADO_DESIGUAL, VALORES_ESTIRADO_DESIGUAL)):
        if not arcpy.Exists(ruta):
            import numpy
            arcpy.NumPyArrayToRaster(
                numpy.array(valores, dtype="float32"),
                arcpy.Point(600000, 4200000), 10, 10).save(ruta)
            arcpy.DefineProjection_management(ruta, sr)
            arcpy.CalculateStatistics_management(ruta)

    # Rasters de 3 bandas con los mismos valores: rgb.tif en 8 bits (como las
    # ortos) y rgb16.tif en 16 bits sin signo. ArcMap estira distinto segun el
    # tipo (medido, ver emisor._renderer_rgb). CompositeBands saca 16 bits
    # aunque las bandas sean de 8: el de 8 se fuerza con CopyRaster.
    if not arcpy.Exists(RASTER_RGB) or not arcpy.Exists(RASTER_RGB16):
        import numpy
        bandas = []
        for i in range(3):
            arr = numpy.array([[0, 128, 255], [64, 192, 32], [255, 0, 128]],
                              dtype="uint8")
            banda = os.path.join(DIR_DATOS, "rgb_b%d.tif" % i)
            arcpy.NumPyArrayToRaster(numpy.roll(arr, i), arcpy.Point(
                600000, 4200000), 10, 10).save(banda)
            bandas.append(banda)
        for ruta in (RASTER_RGB, RASTER_RGB16):
            if arcpy.Exists(ruta):
                arcpy.Delete_management(ruta)
        arcpy.CompositeBands_management(u";".join(bandas), RASTER_RGB16)
        arcpy.DefineProjection_management(RASTER_RGB16, sr)
        arcpy.CopyRaster_management(RASTER_RGB16, RASTER_RGB,
                                    pixel_type="8_BIT_UNSIGNED")
        for banda in bandas:
            arcpy.Delete_management(banda)

    for ws, nombre, ruta in ((GDB_NULOS, "cuadros", FC_NULOS),
                             (DIR_DATOS, "cuadros_nulos.shp", SHP_NULOS)):
        if ws == GDB_NULOS and not arcpy.Exists(GDB_NULOS):
            arcpy.CreateFileGDB_management(DIR_DATOS, "nulos.gdb")
        if arcpy.Exists(ruta):
            continue
        arcpy.CreateFeatureclass_management(ws, nombre, "POLYGON",
                                            spatial_reference=sr)
        for campo in ("G", "R"):
            arcpy.AddField_management(ruta, campo, "TEXT", field_length=20,
                                      field_is_nullable="NULLABLE")
        es_shp = ruta.endswith(".shp")
        cur = arcpy.da.InsertCursor(ruta, ["SHAPE@", "G", "R"])
        for i, (g, r) in enumerate(FILAS_NULOS):
            x = 600000 + i * 200
            anillo = arcpy.Array([arcpy.Point(x, 4200000),
                                  arcpy.Point(x + 100, 4200000),
                                  arcpy.Point(x + 100, 4200100),
                                  arcpy.Point(x, 4200100)])
            if es_shp:
                g, r = g or u"", r or u""
            cur.insertRow([arcpy.Polygon(anillo, sr), g, r])
        del cur

    for ws, nombre, ruta in ((GDB_DECIMALES, "decimales", FC_DECIMALES),
                             (DIR_DATOS, "decimales.shp", SHP_DECIMALES)):
        if ws == GDB_DECIMALES and not arcpy.Exists(GDB_DECIMALES):
            arcpy.CreateFileGDB_management(DIR_DATOS, "decimales.gdb")
        if arcpy.Exists(ruta):
            continue
        arcpy.CreateFeatureclass_management(ws, nombre, "POINT",
                                            spatial_reference=sr)
        arcpy.AddField_management(ruta, "D", "DOUBLE")
        arcpy.AddField_management(ruta, "F", "FLOAT")
        cur = arcpy.da.InsertCursor(ruta, ["SHAPE@XY", "D", "F"])
        for i, v in enumerate(VALORES_DECIMALES):
            cur.insertRow([(600000 + i * 50, 4200000), v, v])
        del cur

    if not os.path.exists(GPKG):
        # GeoPackage sintetico: es el contenedor multicapa que el plugin
        # resuelve a `ruta.gpkg\main.<capa>`.
        arcpy.CreateSQLiteDatabase_management(GPKG, "GEOPACKAGE")
        arcpy.FeatureClassToFeatureClass_conversion(SHP_POLIGONOS, GPKG,
                                                    "zonas")


# ------------------------------------------------------------------ utillaje
def _arg_como_windows(arg):
    """Argumento tal y como lo recibe un py2.7 lanzado desde el plugin (py3).

    El plugin es Python 3 y pasa `str`; Windows se lo entrega al hijo py2.7 en
    BYTES de la codepage ANSI. El `subprocess` de py2.7 no sabe pasar unicode
    (intenta codificar la linea de comandos en ascii y revienta), asi que aqui
    se hace a mano esa misma conversion y el hijo ve exactamente los mismos
    bytes que veria lanzado desde QGIS."""
    if isinstance(arg, unicode):
        return arg.encode(sys.getfilesystemencoding() or "mbcs")
    return arg


def _borrar_salida_previa(argv):
    """Borra el .lyr que la llamada va a escribir. Sin esto, un caso que no
    mire `ok` volcaba el .lyr de la pasada ANTERIOR y pasaba aunque el emisor
    fallara (medido en la revision del 2026-12-09). Un .mxd no se toca: que
    no se sobrescriba es parte de lo que se prueba."""
    salidas = [a for a in argv if a.lower().endswith(u".lyr")]
    if argv and argv[0] == u"--args-json":
        f = open(argv[1], "rb")
        try:
            salidas.append(json.loads(
                f.read().decode("utf-8-sig")).get("salida"))
        finally:
            f.close()
    for salida in salidas:
        if salida and salida.lower().endswith(u".lyr") \
                and os.path.isfile(salida):
            os.remove(salida)


def _lanzar(argv, entorno=None):
    """Lanza emisor.py como SUBPROCESO -> (returncode, stdout, stderr) bytes.
    `entorno`: variables que cambian respecto a las de este proceso."""
    _borrar_salida_previa(argv)
    cmd = [sys.executable, EMISOR] + [_arg_como_windows(a) for a in argv]
    proc = subprocess.Popen(cmd, cwd=SRC, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            env=dict(os.environ, **(entorno or {})))
    salida, error = proc.communicate()
    return proc.returncode, salida, error


def _json_estricto(salida, fallos):
    """stdout -> dict. El decode es ESTRICTO a proposito: el fallo original
    escupia bytes cp1252 por un stdout que el plugin lee como utf-8."""
    try:
        texto = salida.decode("utf-8")
    except UnicodeDecodeError as e:
        fallos.append(u"stdout no es utf-8 valido: %s" % e)
        return None
    try:
        return json.loads(texto)
    except ValueError as e:
        fallos.append(u"stdout no es un JSON valido (%s): %r" % (e, texto[:300]))
        return None


def _escribir_args(nombre_fichero, args):
    """Fichero de argumentos UTF-8 para `emisor.py --args-json`."""
    ruta = os.path.join(DIR_OUT, nombre_fichero)
    f = open(ruta, "wb")
    try:
        f.write(json.dumps(args, ensure_ascii=False).encode("utf-8"))
    finally:
        f.close()
    return ruta


def _igual(fallos, obtenido, esperado, que):
    if obtenido != esperado:
        fallos.append(u"%s: esperado %r, obtenido %r" % (que, esperado, obtenido))


def _salida(nombre):
    return os.path.join(DIR_OUT, nombre)


def _color_por_entidad(ruta_lyr):
    """Color (#rrggbb) que el renderer del .lyr da a cada entidad,
    en orden de OID; None si no la dibuja.

    Usa IFeatureRenderer.SymbolByFeature, que es lo que llama Draw: mide que
    clase casa de verdad, no que valores lleva el renderer. Sin PrepareFilter
    el renderer no resuelve sus campos y no casa nada (medido 2026-09-25)."""
    import emisor
    emisor._init_arcobjects()
    D, CA = emisor._mods()
    from comtypes import COMError
    import comtypes.gen.esriGeoDatabase as G
    lf = emisor._nobj(CA.LayerFile, CA.ILayerFile)
    lf.Open(ruta_lyr)
    capa = lf.Layer
    fc = emisor._qi_exig(capa, CA.IFeatureLayer).FeatureClass
    rend = emisor._qi_exig(capa, CA.IGeoFeatureLayer).Renderer
    filtro = emisor._nobj(G.QueryFilter, G.IQueryFilter)
    rend.PrepareFilter(fc, filtro)
    cursor = fc.Search(filtro, False)
    colores = []
    # Con un renderer de cortes, un valor fuera de ellos no da un simbolo nulo
    # sino un E_FAIL; ArcMap no lo dibuja (medido por render, `caso_graduado`).
    es_cortes = emisor._qi(rend, CA.IClassBreaksRenderer) is not None
    entidad = cursor.NextFeature()
    while entidad:
        try:
            simbolo = rend.SymbolByFeature(entidad)
        except COMError:
            if not es_cortes:
                raise
            simbolo = None
        if not simbolo:
            colores.append(None)
        else:
            con_color = (emisor._qi(simbolo, D.IFillSymbol)
                         or emisor._qi(simbolo, D.ILineSymbol)
                         or emisor._qi_exig(simbolo, D.IMarkerSymbol))
            bgr = con_color.Color.RGB
            colores.append(u"#%02x%02x%02x" % (bgr & 0xFF, (bgr >> 8) & 0xFF,
                                               (bgr >> 16) & 0xFF))
        entidad = cursor.NextFeature()
    lf.Close()
    return colores


# --------------------------------------------------------------------- casos
def caso_defquery_args_json(fallos):
    """(1) La def-query de la capa viva llega al .lyr por --args-json."""
    lyr = _salida(u"defquery_json.lyr")
    args = _escribir_args("args_defquery.json", {
        "qml": os.path.join(DIR_QML, "poligono_simple.qml"),
        "dato": SHP_POLIGONOS, "salida": lyr,
        "nombre": u"Zonas A", "defquery": u"TIPO = 'A'"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    _igual(fallos, datos.get("ok"), True, u"ok del JSON")
    volcado = lyr_dump.dump_lyr(lyr)
    _igual(fallos, volcado.get("defquery"), u"TIPO = 'A'", u"def-query del .lyr")
    _igual(fallos, volcado.get("nombre"), u"Zonas A", u"nombre del .lyr")


def caso_defquery_posicional(fallos):
    """(1bis) Lo mismo por el modo posicional clasico (--defquery)."""
    lyr = _salida(u"defquery_pos.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, "poligono_simple.qml"),
                            SHP_POLIGONOS, lyr,
                            u"--nombre", u"Zonas A",
                            u"--defquery", u"TIPO = 'A'"])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    _igual(fallos, datos.get("ok"), True, u"ok del JSON")
    volcado = lyr_dump.dump_lyr(lyr)
    _igual(fallos, volcado.get("defquery"), u"TIPO = 'A'", u"def-query del .lyr")


def caso_opacidad_capa(fallos):
    """(2) <layerOpacity>0.5</layerOpacity> del .qml -> transparencia 50."""
    lyr = _salida(u"opacidad.lyr")
    args = _escribir_args("args_opacidad.json", {
        "qml": os.path.join(DIR_QML, "poligono_opacidad_50.qml"),
        "dato": SHP_POLIGONOS, "salida": lyr, "nombre": u"Opaca a medias"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    volcado = lyr_dump.dump_lyr(lyr)
    _igual(fallos, volcado.get("transparencia_pct"), 50,
           u"transparencia del .lyr")


def caso_opacidad_simbolo(fallos):
    """(2bis) Opacidad de SIMBOLO igual en todas las clases -> transparencia de
    capa (por la de capa que ya hubiera); distinta entre clases -> opaco y
    aviso. Y que ArcMap pinte de verdad el color que pinta QGIS: un relleno
    al 50 % sobre blanco."""
    for qml, esperada in ((u"opacidad_simbolo_unico.qml", 80),
                          (u"opacidad_categorias_igual.qml", 50),
                          (u"opacidad_categorias_mixta.qml", None)):
        lyr = _salida(qml.replace(u".qml", u".lyr"))
        rc, out, err = _lanzar([os.path.join(DIR_QML, qml), SHP_POLIGONOS, lyr])
        capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
        if not capa.get("ok"):
            fallos.append(u"%s no convirtio: %r" % (qml, capa))
            continue
        _igual(fallos, lyr_dump.dump_lyr(lyr).get("transparencia_pct"),
               esperada, u"transparencia de %s" % qml)
    # Render: la clase A (#e41a1c) al 50 % sobre blanco -> (241, 140, 141).
    # Es la mezcla que hace QGIS y la que tiene que hacer la capa en ArcMap.
    mezcla = tuple(int(round(255 - 0.5 * (255 - c))) for c in (228, 26, 28))
    pixeles = _pixeles_de_color(_salida(u"opacidad_categorias_igual.lyr"),
                                mezcla, _salida(u"opacidad_render.png"),
                                tolerancia=6)
    opaco = _pixeles_de_color(_salida(u"opacidad_categorias_igual.lyr"),
                              (228, 26, 28), _salida(u"opacidad_render2.png"),
                              tolerancia=6)
    if pixeles < 1000 or opaco > 0:
        fallos.append(u"el relleno no sale al 50 %%: %d px de la mezcla "
                      u"%r, %d px del color opaco" % (pixeles, mezcla, opaco))


def _marker_fills(simbolo):
    """MarkerFill de un simbolo volcado (suelto o dentro de un multicapa)."""
    capas = simbolo.get("capas") if simbolo.get("tipo") == "MultiLayerFill" \
        else [simbolo]
    return [c for c in capas if c.get("tipo") == "MarkerFill"]


def caso_relleno_puntos(fallos):
    """(2ter) PointPatternFill -> MarkerFillSymbol: 2 rejillas con las filas
    desplazadas, 4 con filas y columnas, cada una con su separacion y desfase,
    y el borde en el mismo multicapa. Que se dibuja: pixeles del marcador.

    La red de puntos (vectores a los vecinos) se midio por render contra QGIS
    3.44.12 el 2026-10-10 en cinco configuraciones: identica salvo la fase."""
    lyr = _salida(u"relleno_puntos.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"relleno_puntos.qml"),
                            SHP_POLIGONOS, lyr])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    if not capa.get("ok"):
        fallos.append(u"relleno_puntos no convirtio: %r" % capa)
        return
    clases = dict((c["valor"], c["simbolo"])
                  for c in lyr_dump.dump_lyr(lyr)["renderer"]["clases"])
    d, m = round(2.4 * 2.834645669, 3), round(1.2 * 2.834645669, 3)
    a = _marker_fills(clases[u"A"])
    _igual(fallos, sorted((f["sep_pt"], f["desfase_pt"]) for f in a),
           [([d, round(2 * d, 3)], [0.0, 0.0]), ([d, round(2 * d, 3)], [m, d])],
           u"rejillas de A")
    if a:
        _igual(fallos, (a[0]["estilo"], a[0]["marcador"]["tipo"],
                        a[0]["marcador"]["color"]["rgb"]),
               ("rejilla", "SimpleMarker", [51, 160, 44]), u"marcador de A")
    # El borde (SimpleLine de QGIS, el de encima) es la capa 0 del multicapa.
    _igual(fallos, clases[u"A"]["capas"][0].get("tipo"), "SimpleFill",
           u"borde de A delante de las rejillas")
    _igual(fallos, len(_marker_fills(clases[u"B"])), 4, u"rejillas de B")
    pixeles = _pixeles_de_color(lyr, (51, 160, 44),
                                _salida(u"relleno_puntos.png"), tolerancia=30)
    if pixeles < 500:
        fallos.append(u"los marcadores de A no se dibujan: %d px" % pixeles)


def _cobertura_sobre_rojo(ruta_lyr, rgb, png):
    """Dibuja el .lyr (poligono A) ENCIMA de un relleno rojo opaco, a 1:1000 y
    96 dpi (exportando la pagina: con data_frame se ignora la resolucion).
    -> (fraccion de `rgb`, de rojo y de blanco) en 40 mm del interior.
    El rojo que asoma es lo que una trama deja ver; el blanco, un fondo que
    no es transparente."""
    import arcpy
    import emisor
    from modelo import CapaEstilo, Contorno, RendererSimple, SimboloRelleno
    rojo = _salida(u"fondo_rojo.lyr")
    if not os.path.exists(rojo):
        emisor.emitir(CapaEstilo(nombre=u"rojo", renderer=RendererSimple(
            SimboloRelleno(rgb=(255, 0, 0), style="solid",
                           contorno=Contorno(style="no")))),
            SHP_POLIGONOS, rojo, os.path.join(DIR_OUT, u"tmp_rojo"))
    mxd = arcpy.mapping.MapDocument(PLANTILLA_MXD)
    df = arcpy.mapping.ListDataFrames(mxd)[0]
    df.spatialReference = arcpy.SpatialReference(25830)
    arcpy.mapping.AddLayer(df, arcpy.mapping.Layer(rojo), "BOTTOM")
    arcpy.mapping.AddLayer(df, arcpy.mapping.Layer(ruta_lyr), "TOP")
    df.extent = arcpy.Extent(600010, 4200010, 600090, 4200090)
    df.scale = 1000
    arcpy.mapping.ExportToPNG(mxd, png, resolution=96)
    del mxd
    bandas = arcpy.RasterToNumPyArray(png)
    r, g, b = [bandas[i].astype("int32") for i in range(3)]
    del bandas
    color = (abs(r - rgb[0]) < 20) & (abs(g - rgb[1]) < 20) & \
        (abs(b - rgb[2]) < 20)
    fondo = (r > 200) & (g < 60) & (b < 60)
    blanco = (r > 240) & (g > 240) & (b > 240)
    import numpy
    ys, xs = numpy.nonzero(color | fondo)
    cy, cx, k = int(numpy.median(ys)), int(numpy.median(xs)), 75
    zona = lambda m: float(m[cy - k:cy + k, cx - k:cx + k].mean())
    return zona(color), zona(fondo), zona(blanco)


def caso_tramas_densas(fallos):
    """(2quater) Trama `dense5` -> relleno de imagen de 1 bit con el patron de
    Qt: el color del relleno, el fondo TRANSPARENTE (deja ver la capa roja de
    debajo, 0 % de blanco) y la cobertura de Qt, 37,5 %. Antes la capa se
    omitia por `fill style='dense5'`. Y la imagen va DENTRO del .lyr: el
    temporal del emisor ya no existe cuando se dibuja."""
    lyr = _salida(u"tramas_densas.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"tramas_densas.qml"),
                            SHP_POLIGONOS, lyr])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    if not capa.get("ok"):
        fallos.append(u"tramas_densas no convirtio: %r" % capa)
        return
    clases = dict((c["valor"], c["simbolo"])
                  for c in lyr_dump.dump_lyr(lyr)["renderer"]["clases"])
    a = clases[u"A"]
    _igual(fallos, (a.get("tipo"), a.get("fondo"),
                    (a.get("color") or {}).get("rgb")),
           ("PictureFill", "transparente", [31, 120, 180]), u"dense5")
    _igual(fallos, [c.get("tipo") for c in clases[u"B"].get("capas") or []],
           ["SimpleFill", "PictureFill"], u"dense1 bajo el borde")
    solo_a = _salida(u"tramas_densas_A.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"tramas_densas.qml"),
                            SHP_POLIGONOS, solo_a, u"--defquery", u"TIPO = 'A'"])
    _igual(fallos, (rc, (_json_estricto(out, fallos) or {}).get("ok")),
           (0, True), u"tramas_densas con def-query")
    azul, rojo, blanco = _cobertura_sobre_rojo(
        solo_a, (31, 120, 180), _salida(u"tramas_densas.png"))
    if abs(azul - 0.375) > 0.015 or blanco > 0.001 or rojo < 0.5:
        fallos.append(u"dense5 sobre rojo: %.1f %% de trama (Qt 37,5), "
                      u"%.1f %% de rojo, %.1f %% de blanco"
                      % (100 * azul, 100 * rojo, 100 * blanco))


def caso_tilde_posicional(fallos):
    """(3) Nombre y ruta con tilde por el modo posicional: JSON valido y
    exit 0. Antes reventaba con UnicodeDecodeError tras escribir el .lyr."""
    lyr = _salida(u"salida_ñandú.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, "poligono_simple.qml"),
                            SHP_POLIGONOS, lyr, u"--nombre", NOMBRE_TILDE])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        fallos.append(u"stderr del emisor: %s" % err.decode("utf-8", "replace")[:400])
        return
    _igual(fallos, datos.get("ok"), True, u"ok del JSON")
    capas = datos.get("capas") or [{}]
    _igual(fallos, capas[0].get("nombre"), NOMBRE_TILDE, u"nombre en el JSON")
    _igual(fallos, capas[0].get("salida"), lyr, u"ruta de salida en el JSON")
    if not os.path.exists(lyr):
        fallos.append(u"no se escribio %s" % lyr)
        return
    volcado = lyr_dump.dump_lyr(lyr)
    _igual(fallos, volcado.get("nombre"), NOMBRE_TILDE, u"nombre del .lyr")


def caso_tilde_args_json(fallos):
    """(3bis) Igual por --args-json, ademas con un caracter fuera de cp1252
    (Ω), que por la linea de comandos no podria viajar."""
    lyr = _salida(u"salida_ñandú_json.lyr")
    args = _escribir_args("args_tilde.json", {
        "qml": os.path.join(DIR_QML, "poligono_simple.qml"),
        "dato": SHP_POLIGONOS, "salida": lyr, "nombre": NOMBRE_EXOTICO})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        fallos.append(u"stderr del emisor: %s" % err.decode("utf-8", "replace")[:400])
        return
    volcado = lyr_dump.dump_lyr(lyr)
    _igual(fallos, volcado.get("nombre"), NOMBRE_EXOTICO, u"nombre del .lyr")


def caso_raster_alfa0(fallos):
    """(4) Clase paletada con alfa 0 -> simbolo nulo (no opaco)."""
    lyr = _salida(u"raster_alfa0.lyr")
    args = _escribir_args("args_raster.json", {
        "qml": os.path.join(DIR_QML, "raster_paleta_alfa0.qml"),
        "dato": RASTER, "salida": lyr, "nombre": u"Paleta con clase invisible"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    volcado = lyr_dump.dump_lyr(lyr)
    rend = volcado.get("renderer") or {}
    _igual(fallos, rend.get("tipo"), "raster_valores_unicos", u"tipo de renderer")
    # Se indexa por etiqueta: los valores vuelven del renderer raster como
    # numeros (0.0, 1.0...), no como el texto del .qml.
    por_label = dict((c.get("label"), c) for c in rend.get("clases", []))
    for label, nulo_esperado in ((u"cero (invisible)", True), (u"uno", False),
                                 (u"dos", False)):
        clase = por_label.get(label)
        if clase is None:
            fallos.append(u"falta la clase '%s' (hay: %s)"
                          % (label, u", ".join(sorted(por_label))))
            continue
        color = (clase.get("simbolo") or {}).get("color") or {}
        _igual(fallos, bool(color.get("nulo")), nulo_esperado,
               u"color nulo de la clase '%s'" % label)


def caso_regla_desmarcada(fallos):
    """(5) Regla con checkstate="0": ni .lyr propio ni presencia en el ELSE."""
    base = _salida(u"reglas.lyr")
    args = _escribir_args("args_reglas.json", {
        "qml": os.path.join(DIR_QML, "reglas_con_desmarcada.qml"),
        "dato": SHP_LINEAS, "salida": base, "nombre": u"Red hidrografica"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    capas = datos.get("capas") or []
    _igual(fallos, [c.get("nombre") for c in capas], [u"Rios", u"Resto"],
           u"capas emitidas")
    lyr_ramblas = _salida(u"reglas_Ramblas.lyr")
    if os.path.exists(lyr_ramblas):
        fallos.append(u"se emitio la regla desmarcada: %s" % lyr_ramblas)
    lyr_resto = _salida(u"reglas_Resto.lyr")
    if not os.path.exists(lyr_resto):
        fallos.append(u"no se emitio el ELSE: %s" % lyr_resto)
        return
    volcado = lyr_dump.dump_lyr(lyr_resto)
    # El ELSE solo puede negar los filtros de las reglas que SI se dibujan.
    _igual(fallos, volcado.get("defquery"),
           u'NOT ("TIPO" = \'rio\') OR "TIPO" IS NULL',
           u"def-query del ELSE")
    avisos = u" | ".join(a for c in capas for a in c.get("avisos", []))
    for trozo in (u"desmarcada", u"scalemindenom"):
        if trozo not in avisos:
            fallos.append(u"falta el aviso que menciona '%s' (avisos: %s)"
                          % (trozo, avisos))


def caso_dash_dot(fallos):
    """(6) line_style="dash dot" -> esriSLSDashDot."""
    lyr = _salida(u"dash_dot.lyr")
    args = _escribir_args("args_dashdot.json", {
        "qml": os.path.join(DIR_QML, "linea_dash_dot.qml"),
        "dato": SHP_LINEAS, "salida": lyr, "nombre": u"Trazo dash dot"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    volcado = lyr_dump.dump_lyr(lyr)
    simbolo = ((volcado.get("renderer") or {}).get("simbolo")) or {}
    _igual(fallos, simbolo.get("estilo"), "dashdot", u"estilo de la linea")


def caso_geopackage(fallos):
    """(7) Una capa de GeoPackage (`x.gpkg\\main.<capa>`) se emite igual.

    Respalda la decision de soportar GPKG en vez de rechazarlo: arcpy 10.5 SI
    la abre por esa ruta (verificado el 2026-09-20)."""
    lyr = _salida(u"gpkg.lyr")
    args = _escribir_args("args_gpkg.json", {
        "qml": os.path.join(DIR_QML, "poligono_simple.qml"),
        "dato": GPKG_CAPA, "salida": lyr, "nombre": u"Zonas GPKG",
        "defquery": u"TIPO = 'A'"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        fallos.append(u"stderr del emisor: %s" % err.decode("utf-8", "replace")[:400])
        return
    _igual(fallos, datos.get("ok"), True, u"ok del JSON")
    volcado = lyr_dump.dump_lyr(lyr)
    _igual(fallos, volcado.get("defquery"), u"TIPO = 'A'", u"def-query del .lyr")


def caso_angulo_escalas(fallos):
    """(9) Marcador rotado 45 deg + visibilidad por escala -> viajan al .lyr.

    Hasta 2026-09-21 el emisor SABIA trasladar las dos cosas y `lyr_dump`
    volcarlas, pero NINGUN fixture las ejercitaba: cero apariciones de
    `angulo` y `escala_min/max` en los 14 golden del batch y en las salidas
    del camino .qml. Codigo nuevo sin una sola comparacion de punta a punta.

    El .qml lo escribio QGIS 3.44.12 de verdad (`saveNamedStyle`), como todos
    los fixtures desde el 2026-09-24.
    """
    lyr = _salida(u"angulo_escalas.lyr")
    args = _escribir_args("args_angulo.json", {
        "qml": os.path.join(DIR_QML, "punto_angulo_escalas.qml"),
        "dato": SHP_PUNTOS, "salida": lyr, "nombre": u"Hitos rotados"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    volcado = lyr_dump.dump_lyr(lyr)
    # Convencion: son DENOMINADORES. QGIS minScale (limite alejado) ->
    # ArcMap MinimumScale; QGIS maxScale (limite acercado) -> MaximumScale.
    _igual(fallos, volcado.get("escala_min"), 50000.0, u"escala minima")
    _igual(fallos, volcado.get("escala_max"), 1000.0, u"escala maxima")
    renderer = volcado.get("renderer", {})
    clases = renderer.get("clases")
    # Renderer simple: el simbolo cuelga del renderer. Categorizado/graduado:
    # de cada clase.
    simbolo = (clases[0]["simbolo"] if clases else renderer.get("simbolo")) or {}
    # QGIS gira en sentido HORARIO y ArcMap en ANTIHORARIO (render del
    # 2026-09-24): 45 de QGIS son 315 de ArcMap. Hasta ese dia se esperaba 45
    # y el test pasaba porque un cuadrado a 45 se ve igual en los dos sentidos.
    _igual(fallos, simbolo.get("angulo"), 315.0, u"angulo del marcador")
    _igual(fallos, simbolo.get("estilo"), u"cuadrado", u"forma del marcador")


def caso_marcador_glifo(fallos):
    """(12) Triangulo y estrella -> glifo de la fuente ESRI Default Marker.

    SimpleMarkerSymbol de ArcMap solo tiene 5 formas; el triangulo tumbaba 2
    de las 28 capas de un lote real (2026-08-17). Se traducen a
    CharacterMarkerSymbol, y el borde a HALO de un MultiLayerMarkerSymbol
    (IMask no lo expone el de caracter). Verificado por render ArcMap vs QGIS
    el 2026-09-24: forma, giro, borde y tamanyo (~90-105 %).

    Fixture escrito por QGIS 3.44.12 (`tests/generar_fixtures_qgis.py`).
    """
    lyr = _salida(u"glifos.lyr")
    args = _escribir_args("args_glifos.json", {
        "qml": os.path.join(DIR_QML, "puntos_triangulo_estrella.qml"),
        "dato": SHP_PUNTOS, "salida": lyr, "nombre": u"Puntos glifo"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    avisos = u" | ".join(a for c in datos.get("capas") or []
                         for a in c.get("avisos", []))
    if u"ESRI Default Marker" not in avisos:
        fallos.append(u"falta el aviso del glifo (avisos: %s)" % avisos)
    clases = dict((c.get("valor"), c.get("simbolo") or {}) for c in
                  (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get("clases", []))

    hito = clases.get(u"hito") or {}
    _igual(fallos, hito.get("tipo"), u"MultiLayerMarker", u"tipo del triangulo")
    _igual(fallos, (hito.get("halo") or {}).get("color", {}).get("rgb"),
           [0, 0, 0], u"color del halo (borde) del triangulo")
    _igual(fallos, (hito.get("halo") or {}).get("tamanyo_pt"), 1.134,
           u"grosor del halo: 0,4 mm")
    glifo = (hito.get("capas") or [{}])[0]
    _igual(fallos, glifo.get("fuente"), u"ESRI Default Marker", u"fuente")
    _igual(fallos, glifo.get("caracter"), 35, u"glifo del triangulo")
    _igual(fallos, glifo.get("angulo"), 330.0,
           u"giro del triangulo (30 horario en QGIS)")
    _igual(fallos, (glifo.get("color") or {}).get("rgb"), [255, 127, 0],
           u"color del triangulo")

    _igual(fallos, glifo.get("tamanyo_pt"), round(4 * 2.834645669 / 0.615, 3),
           u"tamanyo de fuente del triangulo (4 mm / lado del glifo)")

    estrella = clases.get(u"vertice") or {}
    _igual(fallos, estrella.get("tipo"), u"CharacterMarker",
           u"tipo de la estrella (sin borde: sin multicapa)")
    _igual(fallos, estrella.get("caracter"), 94, u"glifo de la estrella")


def caso_hexagono_equilatero(fallos):
    """(13) Hexagono con giro extra de 30 y equilatero con su factor.

    Lo encontro el verificador el 2026-09-24: el glifo 37 tiene un LADO arriba
    y el hexagono de QGIS un VERTICE, asi que salia girado 30 grados; y el
    equilatero salia un 16-20 % grande. Corregido y medido por render (51x58
    frente a 52x58 px; 49x44 frente a 50x44). Fixture de QGIS 3.44.12.
    """
    lyr = _salida(u"glifos2.lyr")
    args = _escribir_args("args_glifos2.json", {
        "qml": os.path.join(DIR_QML, "puntos_hexagono_equilatero.qml"),
        "dato": SHP_PUNTOS, "salida": lyr, "nombre": u"Puntos glifo 2"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    clases = dict((c.get("valor"), c.get("simbolo") or {}) for c in
                  (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get("clases", []))
    hexa = clases.get(u"hito") or {}
    _igual(fallos, hexa.get("caracter"), 37, u"glifo del hexagono")
    # 30 en sentido QGIS (horario) -> 330 en ArcMap (antihorario).
    _igual(fallos, hexa.get("angulo"), 330.0, u"giro del hexagono")
    equi = clases.get(u"vertice") or {}
    _igual(fallos, equi.get("tamanyo_pt"), round(5 * 2.834645669 / 0.714, 3),
           u"tamanyo de fuente del equilatero")


def caso_categoria_oculta(fallos):
    """(14) Categoria oculta con simbolo sin equivalente: la capa sale.

    Mismo fallo que la regla desmarcada, en el categorizado (y el graduado):
    se parseaban todos los simbolos antes de saltar las clases ocultas.
    Encontrado por el verificador el 2026-09-24. Fixture de QGIS 3.44.12.
    """
    lyr = _salida(u"categoria_oculta.lyr")
    args = _escribir_args("args_cat_oculta.json", {
        "qml": os.path.join(DIR_QML, "categoria_oculta_no_soportada.qml"),
        "dato": SHP_PUNTOS, "salida": lyr, "nombre": u"Con oculta"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    _igual(fallos, datos.get("ok"), True, u"ok del JSON")
    if os.path.exists(lyr):
        clases = (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get("clases", [])
        _igual(fallos, [c.get("valor") for c in clases], [u"hito"],
               u"categorias del .lyr")


def caso_categoria_oculta_con_resto(fallos):
    """(R-03) Categoria oculta + «todos los demas»: QGIS no la dibuja
    (`willRenderFeature`: [True, False] en los dos fixtures). Hasta la v0.5.1
    no se emitia y ArcMap la pintaba con el simbolo por defecto. Ahora va
    como clase con simbolo nulo: `SymbolByFeature` le da ESE simbolo (no el
    del resto) y el volcado lo dice nulo."""
    for qml, dato, color_a, gris in (
            (u"categoria_oculta_con_resto.qml", SHP_POLIGONOS, u"#e41a1c",
             u"#999999"),
            (u"categoria_oculta_con_resto_puntos.qml", SHP_PUNTOS, u"#377eb8",
             u"#999999")):
        lyr = _salida(qml.replace(u".qml", u".lyr"))
        rc, out, err = _lanzar([os.path.join(DIR_QML, qml), dato, lyr])
        datos = _json_estricto(out, fallos)
        if not datos or not datos.get("ok"):
            fallos.append(u"%s: no convirtio: %r / %s" % (qml, datos, err[:300]))
            continue
        colores = _color_por_entidad(lyr)
        _igual(fallos, colores[0], color_a, u"%s: la visible" % qml)
        if colores[1] == gris:
            fallos.append(u"%s: la oculta sale con el simbolo del resto" % qml)
        clases = (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get("clases", [])
        oculta = [c for c in clases if c.get("valor") in (u"B", u"vertice")]
        if len(oculta) != 1:
            fallos.append(u"%s: sin clase para la oculta: %r" % (qml, clases))
        else:
            fallos.extend(u"%s: simbolo de la oculta: %r" % (qml, oculta[0]["simbolo"])
                          for _ in [0] if not _simbolo_invisible(oculta[0]["simbolo"]))


def _simbolo_invisible(volcado):
    """¿El simbolo volcado por lyr_dump no pinta nada? Relleno: color nulo o
    hueco, y contorno nulo. Marcador: color nulo y sin borde."""
    relleno_nulo = (volcado.get("color") or {}).get("nulo") is True \
        or volcado.get("estilo") == u"no"
    contorno = volcado.get("contorno")
    if isinstance(contorno, dict):  # relleno
        return relleno_nulo and contorno.get("estilo") == u"no"
    return relleno_nulo and not contorno  # marcador: True/False


def caso_regla_desmarcada_simbolo_raro(fallos):
    """(10) Una regla DESMARCADA con un simbolo NO soportado no tumba la capa.

    Hasta 2026-09-24 `_capas_desde_reglas` parseaba el simbolo de todas las
    reglas antes de descartar las desmarcadas: un MarkerLine en una regla que
    QGIS ni dibuja hacia saltar `SimbologiaNoSoportada` y se perdia la capa.

    Fixture escrito por QGIS 3.44.12 (`saveNamedStyle`), generado con
    `tests/generar_fixtures_qgis.py`: no esta hecho a mano.
    """
    base = _salida(u"reglas_raro.lyr")
    args = _escribir_args("args_reglas_raro.json", {
        "qml": os.path.join(DIR_QML, "reglas_desmarcada_simbolo_raro.qml"),
        "dato": SHP_LINEAS, "salida": base, "nombre": u"Red hidrografica"})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos)
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        return
    _igual(fallos, datos.get("error"), None, u"error del JSON")
    capas = datos.get("capas") or []
    _igual(fallos, [c.get("nombre") for c in capas], [u"Rios", u"Resto"],
           u"capas emitidas")
    _igual(fallos, [c.get("ok") for c in capas], [True, True], u"ok por capa")
    if os.path.exists(_salida(u"reglas_raro_Ramblas.lyr")):
        fallos.append(u"se emitio la regla desmarcada")


def caso_raster_cortes_aux_gdal(fallos):
    """(16) Clases raster sobre un raster cuyas estadisticas las escribio GDAL
    (sin histograma). Antes: `Update()` del renderer clasificado cascaba con
    «Error no especificado» (la pendiente de 2 GB de Majal Blanco; no era ni el
    tamano ni Drive). Ahora sale, con las etiquetas de QGIS, y sin reescribir
    el sidecar del usuario."""
    import shutil
    carpeta = os.path.join(DIR_OUT, "cortes_aux_gdal")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    os.makedirs(carpeta)
    for ext in (".tif", ".tfw"):
        shutil.copy(RASTER_CORTES[:-4] + ext, carpeta)
    raster = os.path.join(carpeta, "cortes.tif")
    shutil.copy(AUX_GDAL_CORTES, raster + ".aux.xml")
    antes = open(raster + ".aux.xml", "rb").read()

    lyr = _salida(u"raster_cortes_aux_gdal.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"raster_cortes.qml"),
                            raster, lyr])
    datos = _json_estricto(out, fallos)
    capa = ((datos or {}).get("capas") or [{}])[0]
    if not capa.get("ok"):
        fallos.append(u"no convirtio: %r" % capa)
        return
    rend = lyr_dump.dump_lyr(lyr).get("renderer") or {}
    _igual(fallos, [c.get("label") for c in rend.get("clases", [])],
           [u"llano", u"medio", u"fuerte"], u"etiquetas de las clases")
    _igual(fallos, [c.get("corte_superior") for c in rend.get("clases", [])][:2],
           [10.0, 30.0], u"cortes")
    if open(raster + ".aux.xml", "rb").read() != antes:
        fallos.append(u"el .aux.xml del usuario se reescribio")

    # Un fallo de arcpy/ArcObjects dice en que paso ocurrio.
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"raster_cortes.qml"),
                            os.path.join(carpeta, u"no_existe.tif"),
                            _salida(u"raster_cortes_no_existe.lyr")])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    if u"fallo en estadisticas del raster" not in (capa.get("error") or u""):
        fallos.append(u"el error no nombra el paso: %r" % capa.get("error"))


PLANTILLA_MXD = (u"C:\\Program Files (x86)\\ArcGIS\\Desktop10.5\\MapTemplates"
                 u"\\Standard Page Sizes\\ISO (A) Page Sizes\\ISO A3 Landscape.mxd")


def _pixeles_de_color(ruta_lyr, rgb, png, tolerancia=40):
    """Cuantos pixeles de color `rgb` (+-`tolerancia` por canal) salen al
    dibujar el .lyr solo en un mapa estandar, encuadrado en su dato."""
    import arcpy
    mxd = arcpy.mapping.MapDocument(PLANTILLA_MXD)
    df = arcpy.mapping.ListDataFrames(mxd)[0]
    capa = arcpy.mapping.Layer(ruta_lyr)
    arcpy.mapping.AddLayer(df, capa)
    ext = arcpy.Describe(capa.dataSource).extent
    df.extent = arcpy.Extent(ext.XMin - 100, ext.YMin - 100,
                             ext.XMax + 100, ext.YMax + 100)
    arcpy.mapping.ExportToPNG(mxd, png, df, df_export_width=800,
                              df_export_height=400)
    del mxd
    a = arcpy.RasterToNumPyArray(png).astype("int32")
    cerca = ((abs(a[0] - rgb[0]) < tolerancia)
             & (abs(a[1] - rgb[1]) < tolerancia)
             & (abs(a[2] - rgb[2]) < tolerancia))
    return int(cerca.sum())


def caso_alfa_cero(fallos):
    """(v0.5.0) Un color con alfa 0 es INVISIBLE en QGIS; hasta la v0.4.0
    salia opaco en el .lyr y sin aviso. Contorno y linea -> estilo "no";
    relleno de marcador -> color nulo (solo se ve el borde)."""
    casos = ((u"alfa0_contorno", SHP_POLIGONOS),
             (u"alfa0_linea", SHP_LINEAS),
             (u"alfa0_marcador_relleno", SHP_PUNTOS))
    simbolos = {}
    for nombre, dato in casos:
        lyr = _salida(nombre + u".lyr")
        rc, out, err = _lanzar([os.path.join(DIR_QML, nombre + u".qml"),
                                dato, lyr])
        capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
        if not capa.get("ok"):
            fallos.append(u"%s no convirtio: %r / %s" % (nombre, capa, err[:300]))
            continue
        simbolos[nombre] = (lyr_dump.dump_lyr(lyr).get("renderer") or {}) \
            .get("simbolo") or {}
    if u"alfa0_contorno" in simbolos:
        _igual(fallos, (simbolos[u"alfa0_contorno"].get("contorno") or {})
               .get("estilo"), u"no", u"contorno de alfa 0")
    if u"alfa0_linea" in simbolos:
        _igual(fallos, simbolos[u"alfa0_linea"].get("estilo"), u"no",
               u"linea de alfa 0")
    if u"alfa0_marcador_relleno" in simbolos:
        m = simbolos[u"alfa0_marcador_relleno"]
        _igual(fallos, ((m.get("color") or {}).get("nulo"), m.get("contorno")),
               (True, True), u"marcador: relleno nulo y con borde")


def caso_else_dos_campos(fallos):
    """(v0.5.0) ELSE con dos reglas sobre campos distintos, sobre la GDB con
    nulos. Que entidades dibuja cada .lyr en ArcMap (su def-query aplicada):
    tiene que ser lo de QGIS, leido con legendKeysForFeature y comprobado por
    render (ver el generador del fixture). Con el ELSE de la v0.4.0 las
    entidades 3 y 4 salian en su regla Y en el ELSE: ArcMap las pintaba dos
    veces."""
    import arcpy
    base = _salida(u"else_dos_campos.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"reglas_else_dos_campos.qml"),
                            FC_NULOS, base])
    datos = _json_estricto(out, fallos) or {}
    capas = datos.get("capas") or []
    if not capas or not all(c.get("ok") for c in capas):
        fallos.append(u"no convirtio: %r / %s" % (datos, err[:300]))
        return
    por_regla = {}
    for c in capas:
        capa = arcpy.mapping.Layer(c["salida"])
        por_regla[c["nombre"]] = sorted(
            f[0] for f in arcpy.da.SearchCursor(capa, ["OID@"]))
        del capa
    _igual(fallos, por_regla, {u"G uno": [1, 2, 3], u"Rural": [4],
                               u"Resto": [5, 6]},
           u"entidades que dibuja cada .lyr (QGIS: 1-3, 4, 5-6)")


# Regla que QGIS 3.44.15 da a cada entidad de nulos.gdb (legendKeysForFeature,
# ver generar_fixtures_qgis.qml_reglas_else_nulos).
ELSE_NULOS_QGIS = {
    u"reglas_else_nulo_en_regla": {u"Regla 1": [4, 5], u"Resto": [1, 2, 3, 6]},
    u"reglas_else_sin_comillas": {u"Regla 1": [1, 2, 3], u"Resto": [4, 5, 6]},
    u"reglas_else_or_dos_campos": {u"Regla 1": [4, 6], u"Resto": [1, 2, 3, 5]},
}


def caso_else_nulos(fallos):
    """(R-04, R-05) ELSE con nulos en la GDB: una regla ya cierta con el nulo
    (`"G" IS NULL OR ...`), un OR entre dos campos y un campo sin comillas
    (`G = '1'`). Que entidades dibuja cada .lyr (su def-query aplicada) tiene
    que ser lo de QGIS: cada entidad en UN solo .lyr. Con el ELSE de la
    v0.5.1: 4 y 5 en dos .lyr, 4 en dos .lyr, y 4-5 en ninguno."""
    import arcpy
    for nombre, esperado in sorted(ELSE_NULOS_QGIS.items()):
        base = _salida(nombre + u".lyr")
        rc, out, err = _lanzar([os.path.join(DIR_QML, nombre + u".qml"),
                                FC_NULOS, base])
        datos = _json_estricto(out, fallos) or {}
        capas = datos.get("capas") or []
        if not capas or not all(c.get("ok") for c in capas):
            fallos.append(u"%s: no convirtio: %r / %s" % (nombre, datos, err[:300]))
            continue
        por_regla = {}
        for c in capas:
            capa = arcpy.mapping.Layer(c["salida"])
            por_regla[c["nombre"]] = sorted(
                f[0] for f in arcpy.da.SearchCursor(capa, ["OID@"]))
            del capa
        _igual(fallos, por_regla, esperado,
               u"%s: entidades que dibuja cada .lyr" % nombre)


def caso_multicapa_linea_marcador(fallos):
    """(v0.5.0) Linea de dos SimpleLine (casing) -> MultiLayerLineSymbol y
    marcador de dos SimpleMarker -> MultiLayerMarkerSymbol, con la ULTIMA
    capa de QGIS encima (en ArcObjects, la 0). Lo prueba un render: si la
    ancha oscura quedara encima, la fina amarilla no se veria."""
    def color(rgb):
        return {"rgb": list(rgb), "transparencia": 255, "nulo": False}
    lyr = _salida(u"linea_multicapa.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"linea_multicapa.qml"),
                            SHP_LINEAS, lyr])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    if not capa.get("ok"):
        fallos.append(u"linea_multicapa no convirtio: %r / %s" % (capa, err[:300]))
    else:
        simbolo = (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get("simbolo")
        _igual(fallos, simbolo, {"tipo": "MultiLayerLine", "capas": [
            {"tipo": "SimpleLine", "estilo": "solid",
             "color": color((255, 215, 0)), "ancho_pt": 2.835},
            {"tipo": "SimpleLine", "estilo": "solid",
             "color": color((32, 32, 32)), "ancho_pt": 5.669}]},
            u"linea multicapa (la 0 es la de arriba)")
        amarillo = _pixeles_de_color(lyr, (255, 215, 0),
                                     _salida(u"linea_multicapa.png"), 30)
        oscuro = _pixeles_de_color(lyr, (32, 32, 32),
                                   _salida(u"linea_multicapa_2.png"), 30)
        if not (amarillo > 0 and oscuro > 0):
            fallos.append(u"el casing no se dibuja con la fina encima: %d px "
                          u"amarillos, %d oscuros" % (amarillo, oscuro))

    lyr = _salida(u"marcador_multicapa.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"marcador_multicapa.qml"),
                            SHP_PUNTOS, lyr])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    if not capa.get("ok"):
        fallos.append(u"marcador_multicapa no convirtio: %r / %s"
                      % (capa, err[:300]))
        return
    simbolo = (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get("simbolo") or {}
    _igual(fallos, [(c.get("tipo"), c.get("estilo"), (c.get("color") or {})
                     .get("rgb")) for c in simbolo.get("capas", [])],
           [("SimpleMarker", "cuadrado", [255, 255, 255]),
            ("SimpleMarker", "circulo", [228, 26, 28])],
           u"marcador multicapa (el cuadrado blanco arriba)")
    # El fondo del render tambien es blanco: aqui el orden lo prueba el
    # volcado, y el render solo que el multicapa se dibuja.
    if not _pixeles_de_color(lyr, (228, 26, 28), _salida(u"m_multi.png"), 30):
        fallos.append(u"el marcador multicapa no se dibuja")


def caso_etiquetas(fallos):
    """(17) Etiquetas simples -> LabelEngineLayerProperties estandar: campo o
    concatenacion, fuente, tamano, color, halo y escalas. Se comprueba el
    volcado Y que se pintan (pixeles del texto y del halo en un render)."""
    lyr = _salida(u"etiquetas_simples.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"etiquetas_simples.qml"),
                            SHP_POLIGONOS, lyr])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    if not capa.get("ok"):
        fallos.append(u"etiquetas_simples no convirtio: %r" % capa)
        return
    etiquetas = lyr_dump.dump_lyr(lyr).get("etiquetas")
    _igual(fallos, etiquetas, [{
        u"expresion": u"[TIPO]", u"fuente": u"Arial", u"tamano": 10.0,
        u"negrita": True, u"cursiva": True,
        u"color": {u"nulo": False, u"rgb": [18, 52, 86], u"transparencia": 255},
        u"halo": {u"tamano": 2.835, u"color": {u"nulo": False,
                  u"rgb": [255, 255, 0], u"transparencia": 255}},
        u"escala_min": 50000.0, u"escala_max": 1000.0}],
        u"etiquetas en el .lyr")
    if not any(u"Maplex" in a for a in capa.get("avisos") or []):
        fallos.append(u"sin el aviso de Maplex: %r" % capa.get("avisos"))
    # Las escalas de etiqueta dejan fuera el encuadre del render: se pinta
    # una copia sin ellas.
    import arcpy
    sin_escalas = _salida(u"etiquetas_render.lyr")
    capa_map = arcpy.mapping.Layer(lyr)
    capa_map.saveACopy(sin_escalas)
    from emisor import _init_arcobjects, _mods, _nobj, _qi
    _init_arcobjects()
    _, CA = _mods()
    lf = _nobj(CA.LayerFile, CA.ILayerFile)
    lf.Open(sin_escalas)
    ap = _qi(_qi(lf.Layer, CA.IGeoFeatureLayer).AnnotationProperties,
             CA.IAnnotateLayerPropertiesCollection2).Properties[0]
    ap.AnnotationMinimumScale = 0
    ap.AnnotationMaximumScale = 0
    lf.Save()
    lf.Close()
    texto = _pixeles_de_color(sin_escalas, (18, 52, 86),
                              _salida(u"etiquetas_render.png"))
    halo = _pixeles_de_color(sin_escalas, (255, 255, 0),
                             _salida(u"etiquetas_render_halo.png"))
    # Umbral de PRESENCIA, no de tamaño: sin etiquetas sale 0. El núcleo del
    # color exacto de dos letras de 10 pt ronda los 40-60 px y varía entre
    # pasadas (43 el 2026-11-27, con el render correcto a la vista): con 50
    # el caso iba al filo y fallaba sin que hubiera regresión.
    if texto < 20 or halo < 20:
        fallos.append(u"las etiquetas no se pintan: %d px de texto, %d de halo"
                      % (texto, halo))

    lyr = _salida(u"etiquetas_expresion.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"etiquetas_expresion.qml"),
                            FC_NULOS, lyr])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    _igual(fallos, (rc, capa.get("ok")), (0, True), u"etiquetas_expresion")
    etiquetas = lyr_dump.dump_lyr(lyr).get("etiquetas") or [{}]
    _igual(fallos, (etiquetas[0].get("expresion"), etiquetas[0].get("tamano")),
           (u'[G] & " - " & [R]', 8.504), u"etiqueta por concatenacion")

    lyr = _salida(u"etiquetas_no_traducible.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML,
                                         u"etiquetas_no_traducible.qml"),
                            SHP_POLIGONOS, lyr])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    _igual(fallos, capa.get("ok"), True, u"la capa sale aunque la etiqueta no")
    _igual(fallos, lyr_dump.dump_lyr(lyr).get("etiquetas"), None,
           u"sin etiquetas si la expresion no se traduce")

    # (R-17) Modo «Bloqueo»: QGIS no pinta la etiqueta; hasta la v0.7.0 el
    # .lyr si. La sombra y el fondo no viajan, pero la etiqueta sale.
    for nombre, con_etiqueta, textos in (
            (u"etiquetas_bloqueo", False, (u"Bloqueo",)),
            (u"etiquetas_sombra_fondo", True, (u"sombra", u"fondo"))):
        lyr = _salida(nombre + u".lyr")
        rc, out, err = _lanzar([os.path.join(DIR_QML, nombre + u".qml"),
                                SHP_POLIGONOS, lyr])
        capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
        _igual(fallos, (rc, capa.get("ok")), (0, True), nombre)
        _igual(fallos, bool(lyr_dump.dump_lyr(lyr).get("etiquetas")),
               con_etiqueta, u"%s: etiquetas en el .lyr" % nombre)
        for texto in textos:
            if not any(texto in a for a in capa.get("avisos") or []):
                fallos.append(u"%s: falta el aviso de %s" % (nombre, texto))


# Color que QGIS 3.44.12 da al centro de cada celda de rgb.tif (fila, columna)
# con cada fixture, leido del render (2026-09-25).
COLORES_QGIS_RGB = {
    u"raster_rgb_sin_realce": [
        [(0, 128, 0), (128, 0, 128), (255, 128, 0)],
        [(64, 255, 128), (192, 64, 255), (32, 192, 64)],
        [(255, 32, 192), (0, 255, 32), (128, 0, 255)]],
    u"raster_rgb_estirado": [
        [(0, 143, 0), (163, 0, 125), (0, 143, 255)],
        [(163, 255, 51), (255, 65, 199), (81, 221, 13)],
        [(244, 26, 255), (40, 255, 0), (255, 0, 125)]],
    # Sobre rgb16.tif (mismos valores, 16 bits).
    u"raster_rgb16_estirado": [
        [(0, 132, 0), (147, 0, 117), (255, 132, 0)],
        [(51, 255, 117), (243, 36, 255), (3, 228, 21)],
        [(255, 0, 213), (0, 255, 0), (147, 0, 255)]],
}


def caso_etiquetas_degradan(fallos):
    """(v0.5.0) Un fallo de ArcObjects al etiquetar deja la capa SIN etiquetas
    y con aviso; hasta la v0.4.0 la tumbaba entera (ok=False) aunque la
    simbologia estuviera bien. El fallo se fuerza en proceso: no hay un estilo
    de QGIS que haga fallar a ArcObjects de forma reproducible."""
    import emisor
    from _ctypes import COMError
    lyr = _salida(u"etiquetas_degradan.lyr")

    def _revienta(capa_geo, etiquetado):
        raise COMError(-2147467259, u"Error no especificado", (None,) * 5)
    original = emisor._etiquetar
    emisor._etiquetar = _revienta
    try:
        r = emisor.emitir_qml(os.path.join(DIR_QML, u"etiquetas_simples.qml"),
                              SHP_POLIGONOS, lyr)
    finally:
        emisor._etiquetar = original
    capa = (r.get("capas") or [{}])[0]
    _igual(fallos, capa.get("ok"), True, u"la capa sale aunque fallen las etiquetas")
    if not any(u"etiquetas no emitidas" in a for a in capa.get("avisos", [])):
        fallos.append(u"falta el aviso de etiquetas no emitidas: %r"
                      % capa.get("avisos"))
    if os.path.exists(lyr):
        volcado = lyr_dump.dump_lyr(lyr)
        _igual(fallos, volcado.get("etiquetas"), None, u"etiquetas en el .lyr")
        if not (volcado.get("renderer") or {}).get("simbolo"):
            fallos.append(u"el .lyr no lleva la simbologia: %r" % volcado)
    else:
        fallos.append(u"no se escribio el .lyr")


def _lyr_con_simbolo(base, salida, poner):
    """Abre `base`, cambia el simbolo de su SimpleRenderer con
    `poner(simbolo_actual) -> simbolo nuevo` y guarda como `salida`."""
    import emisor
    D, CA = emisor._mods()
    lf = emisor._nobj(CA.LayerFile, CA.ILayerFile)
    lf.Open(base)
    capa = lf.Layer
    rend = emisor._qi_exig(emisor._qi_exig(capa, CA.IGeoFeatureLayer).Renderer,
                           CA.ISimpleRenderer)
    rend.Symbol = emisor._qi_exig(poner(rend.Symbol), D.ISymbol)
    if os.path.exists(salida):
        os.remove(salida)
    nuevo = emisor._nobj(CA.LayerFile, CA.ILayerFile)
    nuevo.New(salida)
    nuevo.ReplaceContents(capa)
    nuevo.Save()
    nuevo.Close()
    lf.Close()


def caso_lyr_dump_lineas(fallos):
    """(v0.5.0) lyr_dump vuelca CartographicLine (con y sin patron) y
    MultiLayerLine, tambien como CONTORNO de un relleno, y marca no-soportado
    lo que no reconoce. Hasta la v0.4.0 un contorno asi salia como
    {"tipo": "POINTER(ILineSymbol)"}: dos contornos distintos se volcaban
    igual y la regresion los daba por buenos. Los simbolos se construyen con
    ArcObjects: son los de las Bases Cartograficas de ArcMap, que QGIS no
    escribe."""
    import emisor
    emisor._init_arcobjects()
    D, CA = emisor._mods()
    base = _salida(u"lineas_base_poligono.lyr")
    r = emisor.emitir_qml(os.path.join(DIR_QML, u"poligono_simple.qml"),
                          SHP_POLIGONOS, base)
    if not (r.get("capas") or [{}])[0].get("ok"):
        fallos.append(u"no se pudo emitir la base: %r" % r)
        return

    def cartografica(rgb, ancho, patron=None):
        cl = emisor._nobj(D.CartographicLineSymbol, D.ICartographicLineSymbol)
        cl.Color = emisor._color(rgb)
        cl.Width = ancho
        if patron:
            plantilla = emisor._nobj(D.Template, D.ITemplate)
            plantilla.Interval = 2.0
            for marca, hueco in patron:
                plantilla.AddPatternElement(marca, hueco)
            emisor._qi_exig(cl, D.ILineProperties).Template = plantilla
        return cl

    def contorno_multicapa(simbolo):
        ml = emisor._nobj(D.MultiLayerLineSymbol, D.IMultiLayerLineSymbol)
        simple = emisor._nobj(D.SimpleLineSymbol, D.ISimpleLineSymbol)
        simple.Color = emisor._color((0, 0, 0))
        simple.Width = 3.0
        # AddLayer inserta en el indice 0: la ultima anyadida queda ARRIBA.
        ml.AddLayer(emisor._qi_exig(simple, D.ILineSymbol))
        ml.AddLayer(emisor._qi_exig(cartografica((200, 200, 200), 2.0),
                                    D.ILineSymbol))
        ml.AddLayer(emisor._qi_exig(cartografica((10, 20, 30), 1.0,
                                                 [(3.0, 1.0)]), D.ILineSymbol))
        emisor._qi_exig(simbolo, D.IFillSymbol).Outline = \
            emisor._qi_exig(ml, D.ILineSymbol)
        return simbolo

    lyr = _salida(u"contorno_cartografico.lyr")
    _lyr_con_simbolo(base, lyr, contorno_multicapa)
    simbolo = (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get("simbolo") or {}

    def color(rgb):
        return {"rgb": list(rgb), "transparencia": 255, "nulo": False}
    _igual(fallos, simbolo.get("contorno"), {
        "tipo": "MultiLayerLine", "capas": [
            {"tipo": "CartographicLine", "color": color((10, 20, 30)),
             "ancho_pt": 1.0, "cap": 0, "join": 0,
             "patron": [[3.0, 1.0]], "intervalo": 2.0},
            {"tipo": "CartographicLine", "color": color((200, 200, 200)),
             "ancho_pt": 2.0, "cap": 0, "join": 0},
            {"tipo": "SimpleLine", "estilo": "solid",
             "color": color((0, 0, 0)), "ancho_pt": 3.0}]},
        u"contorno multicapa con lineas cartograficas")

    def hash_line(simbolo):
        return emisor._nobj(D.HashLineSymbol, D.ILineSymbol)
    lyr = _salida(u"hash_line.lyr")
    _lyr_con_simbolo(base, lyr, hash_line)
    simbolo = (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get("simbolo")
    _igual(fallos, simbolo, {"tipo": "no-soportado", "clase": "HashLine"},
           u"HashLine se identifica como no-soportado")


def _colores_celdas_arcmap(ruta_lyr, png):
    """Color que ArcMap pinta en el centro de cada celda de rgb.tif, situado
    con el world file del PNG (ArcMap ajusta la extension al marco)."""
    import arcpy
    mxd = arcpy.mapping.MapDocument(PLANTILLA_MXD)
    df = arcpy.mapping.ListDataFrames(mxd)[0]
    df.spatialReference = arcpy.SpatialReference(25830)
    arcpy.mapping.AddLayer(df, arcpy.mapping.Layer(ruta_lyr))
    df.extent = arcpy.Extent(600000, 4200000, 600030, 4200030)
    arcpy.mapping.ExportToPNG(mxd, png, df, df_export_width=300,
                              df_export_height=300, world_file=True)
    del mxd
    a = arcpy.RasterToNumPyArray(png)
    tfw = [float(v) for v in open(png[:-4] + ".pgw").read().split()]
    colores = []
    for fila in range(3):
        colores.append([])
        for col in range(3):
            x, y = 600005 + 10 * col, 4200025 - 10 * fila
            px = int(round((x - tfw[4]) / tfw[0]))
            py = int(round((y - tfw[5]) / tfw[3]))
            colores[-1].append(tuple(int(a[b, py, px]) for b in range(3)))
    return colores


# Color que QGIS 3.44.15 da a cada celda de cortes.tif con
# raster_cortes_bajo_minimo.qml (QgsColorRampShader.shade), por filas.
_LLANO, _MEDIO, _FUERTE = (56, 168, 0), (255, 255, 0), (230, 0, 0)
COLORES_QGIS_CORTES_BAJO_MINIMO = [[_LLANO, _MEDIO, _MEDIO],
                                   [_FUERTE, _LLANO, _FUERTE],
                                   [_MEDIO, _LLANO, _FUERTE]]


def caso_raster_cortes_bajo_minimo(fallos):
    """(R-10) Pseudocolor DISCRETE con el primer corte (1,0) por debajo del
    minimo del raster (1,5). Hasta la v0.5.1, Break[0] = minimo > Break[1]:
    cortes no ascendentes y celdas con el color de otra clase. Medido por
    render, celda a celda, contra el color de QGIS. La clase vacia sigue en
    la leyenda, como en QGIS."""
    import shutil
    carpeta = os.path.join(DIR_OUT, "cortes_bajo_minimo")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    os.makedirs(carpeta)
    for ext in (".tif", ".tfw"):
        shutil.copy(RASTER_CORTES[:-4] + ext, carpeta)
    raster = os.path.join(carpeta, "cortes.tif")
    shutil.copy(AUX_GDAL_CORTES, raster + ".aux.xml")
    lyr = _salida(u"raster_cortes_bajo_minimo.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"raster_cortes_bajo_minimo.qml"),
                            raster, lyr])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    if not capa.get("ok"):
        fallos.append(u"no convirtio: %r" % capa)
        return
    rend = lyr_dump.dump_lyr(lyr).get("renderer") or {}
    _igual(fallos, [c.get("label") for c in rend.get("clases", [])],
           [u"vacia", u"llano", u"medio", u"fuerte"], u"clases de la leyenda")
    obtenido = _colores_celdas_arcmap(lyr, _salida(u"cortes_bajo_minimo.png"))
    for fila in range(3):
        for col in range(3):
            esperado = COLORES_QGIS_CORTES_BAJO_MINIMO[fila][col]
            if max(abs(a - b) for a, b in zip(obtenido[fila][col], esperado)) > 8:
                fallos.append(u"celda (%d, %d): QGIS %r, ArcMap %r"
                              % (fila, col, esperado, obtenido[fila][col]))


def _hex_rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


# Color que QGIS 3.44.15 da a cada celda de la BANDA 2 de rgb.tif con cada
# fixture raster_banda2_* (bloque ARGB del renderer), por filas.
COLORES_QGIS_BANDA2 = {
    u"paletted": [[u"#984ea3", u"#e41a1c", u"#984ea3"],
                  [u"#a65628", u"#4daf4a", u"#ff7f00"],
                  [u"#377eb8", u"#a65628", u"#e41a1c"]],
    u"discreto": [[u"#ffff00", u"#38a800", u"#ffff00"],
                  [u"#e60000", u"#ffff00", u"#e60000"],
                  [u"#38a800", u"#e60000", u"#38a800"]],
    u"interpolado": [[u"#80007f", u"#0000ff", u"#80007f"],
                     [u"#ff0000", u"#4000bf", u"#c0003f"],
                     [u"#2000df", u"#ff0000", u"#0000ff"]],
    u"gris": [[u"#808080", u"#000000", u"#808080"],
              [u"#ffffff", u"#404040", u"#c0c0c0"],
              [u"#202020", u"#ffffff", u"#000000"]],
}


def caso_raster_banda2(fallos):
    """(R-02) Paletted, DISCRETE, INTERPOLATED y gris sobre la BANDA 2 de un
    raster de 3 bandas. Hasta la v0.5.1 ArcMap pintaba la banda 1, sin aviso
    (el gris si avisaba). Medido por render, celda a celda, contra QGIS; el
    .lyr apunta a `rgb.tif\\Band_2`, no a un temporal."""
    import arcpy
    for nombre, esperado in sorted(COLORES_QGIS_BANDA2.items()):
        lyr = _salida(u"raster_banda2_%s.lyr" % nombre)
        rc, out, err = _lanzar([os.path.join(DIR_QML, u"raster_banda2_%s.qml"
                                             % nombre), RASTER_RGB, lyr])
        capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
        if not capa.get("ok"):
            fallos.append(u"%s: no convirtio: %r" % (nombre, capa))
            continue
        fuente = arcpy.mapping.Layer(lyr).dataSource
        if not fuente.lower().endswith(u"rgb.tif\\band_2"):
            fallos.append(u"%s: el .lyr apunta a %s" % (nombre, fuente))
        obtenido = _colores_celdas_arcmap(
            lyr, _salida(u"raster_banda2_%s.png" % nombre))
        for fila in range(3):
            for col in range(3):
                e = _hex_rgb(esperado[fila][col])
                if max(abs(a - b) for a, b in zip(obtenido[fila][col], e)) > 8:
                    fallos.append(u"%s celda (%d, %d): QGIS %r, ArcMap %r"
                                  % (nombre, fila, col, e, obtenido[fila][col]))


# Color que QGIS 3.44.15 da a cada celda con cada fixture de estirado (bloque
# ARGB del renderer), por filas. None = celda que 256 niveles no reproducen:
# cae en el tramo 0-10 de 0-1000, que ocupa 2,6 niveles (el 10, amarillo puro
# en QGIS, cae en el nivel 2,55 y sale (199, 199, 56)); se exige el aviso.
COLORES_QGIS_ESTIRADOS = {
    u"raster_estirado_paradas_dentro": (RASTER_ESTIRADO, [
        [u"#0000ff", u"#0000ff", u"#0000ff"],
        [u"#007f80", u"#00ff00", u"#7f8000"],
        [u"#ff0000", u"#ff0000", u"#ff0000"]]),
    u"raster_estirado_desigual": (RASTER_ESTIRADO_DESIGUAL, [
        [u"#0000ff", None, None],
        [None, None, u"#ffe800"],
        [u"#ff8100", u"#ff1a00", u"#ff0000"]]),
}


def caso_raster_estirados(fallos):
    """(R-08, R-09) Estirado con las paradas dentro del rango del raster y con
    tramos muy desiguales. Medido por render, celda a celda, contra QGIS: por
    fuera de las paradas QGIS pinta el color del extremo, y hasta la v0.5.1
    ArcMap estiraba las paradas sobre todo el rango (colores corridos) y el
    `max(2, ...)` por subtramo ensanchaba los tramos finos. Lo que 256
    niveles no pueden dar (el tramo 0-10 de 0-1000) se avisa."""
    for nombre, (raster, esperado) in sorted(COLORES_QGIS_ESTIRADOS.items()):
        lyr = _salida(nombre + u".lyr")
        rc, out, err = _lanzar([os.path.join(DIR_QML, nombre + u".qml"),
                                raster, lyr])
        capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
        if not capa.get("ok"):
            fallos.append(u"%s: no convirtio: %r" % (nombre, capa))
            continue
        obtenido = _colores_celdas_arcmap(lyr, _salida(nombre + u".png"))
        hay_escalon = any(c is None for fila in esperado for c in fila)
        avisa = any(u"niveles" in a for a in capa.get("avisos", []))
        if hay_escalon != avisa:
            fallos.append(u"%s: aviso de tramo escalonado %s esperado: %r"
                          % (nombre, u"" if hay_escalon else u"NO",
                             capa.get("avisos")))
        for fila in range(3):
            for col in range(3):
                if esperado[fila][col] is None:
                    continue
                e = _hex_rgb(esperado[fila][col])
                if max(abs(a - b) for a, b in zip(obtenido[fila][col], e)) > 8:
                    fallos.append(u"%s celda (%d, %d): QGIS %r, ArcMap %r"
                                  % (nombre, fila, col, e, obtenido[fila][col]))


def caso_raster_rgb(fallos):
    """(19) RGB (multibandcolor): bandas (tambien cambiadas), sin realce o
    estirado entre minimo y maximo por banda, en 8 y en 16 bits (ArcMap
    estira distinto segun el tipo). El color de cada celda en ArcMap tiene
    que ser el de QGIS (+-3). Realces mezclados: se rechaza. 16 bits sin
    realce: sale, avisando de que el tramo bajo no se puede reproducir."""
    esperados_volcado = {
        u"raster_rgb_sin_realce": (RASTER_RGB, {
            u"tipo": u"raster_rgb", u"bandas": [1, 2, 3],
            u"estirado": u"ninguno"}),
        u"raster_rgb_estirado": (RASTER_RGB, {
            u"tipo": u"raster_rgb", u"bandas": [3, 2, 1],
            u"estirado": u"minmax",
            u"tramos": [[0.0, 200.0], [10.0, 220.0], [20.0, 240.0]]}),
        u"raster_rgb16_estirado": (RASTER_RGB16, {
            u"tipo": u"raster_rgb", u"bandas": [1, 2, 3],
            u"estirado": u"minmax",
            u"tramos": [[30.0, 200.0], [40.0, 210.0], [50.0, 220.0]]}),
    }
    for nombre, (raster, esperado) in sorted(esperados_volcado.items()):
        lyr = _salida(nombre + u".lyr")
        rc, out, err = _lanzar([os.path.join(DIR_QML, nombre + u".qml"),
                                raster, lyr])
        capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
        if not capa.get("ok"):
            fallos.append(u"%s no convirtio: %r" % (nombre, capa))
            continue
        _igual(fallos, lyr_dump.dump_lyr(lyr).get("renderer"), esperado,
               u"volcado de %s" % nombre)
        obtenidos = _colores_celdas_arcmap(lyr, _salida(nombre + u".png"))
        for fila in range(3):
            for col in range(3):
                q = COLORES_QGIS_RGB[nombre][fila][col]
                am = obtenidos[fila][col]
                if max(abs(q[i] - am[i]) for i in range(3)) > 3:
                    fallos.append(u"%s celda (%d,%d): QGIS %r, ArcMap %r"
                                  % (nombre, fila, col, q, am))
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"raster_rgb_mixto.qml"),
                            RASTER_RGB, _salida(u"raster_rgb_mixto.lyr")])
    # El rechazo llega al parsear el .qml: va a nivel de documento.
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, (datos.get("ok"), datos.get("tipo_error")),
           (False, u"SimbologiaNoSoportada"), u"realces mezclados")

    rc, out, err = _lanzar([os.path.join(DIR_QML,
                                         u"raster_rgb16_sin_realce.qml"),
                            RASTER_RGB16, _salida(u"raster_rgb16_sin.lyr")])
    capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
    _igual(fallos, capa.get("ok"), True, u"16 bits sin realce sale")
    if not any(u"mas oscuros" in a for a in capa.get("avisos") or []):
        fallos.append(u"16 bits sin realce sin aviso: %r" % capa.get("avisos"))


#: Gris que QGIS 3.44.12 pinta en el centro de cada celda (render, impreso por
#: el generador `qml_raster_gris`). ArcMap tiene que dar lo mismo (+-3).
GRISES_QGIS = {
    u"raster_gris": [[0, 61, 137], [225, 32, 184], [96, 4, 255]],
    u"raster_gris_inverso": [[255, 194, 118], [30, 223, 71], [159, 251, 0]],
    u"raster_gris_8bits_sin_realce": [[0, 128, 255], [64, 192, 32],
                                      [255, 0, 128]],
}


def caso_raster_gris(fallos):
    """(v0.5.0) singlebandgray, el renderer por defecto de un raster
    monobanda en QGIS -> estirado negro-blanco de ArcMap. El gris de cada
    celda tiene que ser el de QGIS. El flotante va sobre una COPIA de
    cortes.tif: el emisor le calcula estadisticas y el caso de los cortes
    necesita el original sin ellas."""
    import arcpy
    gris = os.path.join(DIR_DATOS, u"gris.tif")
    if not arcpy.Exists(gris):
        arcpy.CopyRaster_management(RASTER_CORTES, gris)
    for nombre, raster in ((u"raster_gris", gris),
                           (u"raster_gris_inverso", gris),
                           (u"raster_gris_8bits_sin_realce", RASTER_RGB)):
        lyr = _salida(nombre + u".lyr")
        rc, out, err = _lanzar([os.path.join(DIR_QML, nombre + u".qml"),
                                raster, lyr])
        capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
        if not capa.get("ok"):
            fallos.append(u"%s no convirtio: %r / %s" % (nombre, capa, err[:300]))
            continue
        if any(u"rango" in a for a in capa.get("avisos") or []):
            fallos.append(u"%s avisa de un rango distinto: %r"
                          % (nombre, capa.get("avisos")))
        obtenidos = _colores_celdas_arcmap(lyr, _salida(nombre + u".png"))
        for fila in range(3):
            for col in range(3):
                q = GRISES_QGIS[nombre][fila][col]
                am = obtenidos[fila][col]
                # +-4: ArcMap muestrea la rampa con ese error (medido con 16,
                # 32 y 128 subtramos: cambia de sitio, no baja). Con la rampa
                # LabLCh de antes de la v0.5.0 el error llegaba a 29.
                if max(abs(q - v) for v in am) > 4:
                    fallos.append(u"%s celda (%d,%d): QGIS %d, ArcMap %r"
                                  % (nombre, fila, col, q, am))


def caso_categoria_resto_nula(fallos):
    """(13) La categoria NULL de QGIS es "todos los demas valores": en ArcMap
    va al simbolo por defecto. Antes salia como clase "<Null>" y la entidad B
    (sin categoria) no se dibujaba en ArcMap aunque QGIS si la pinta."""
    lyr = _salida(u"categoria_resto_nula.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"categoria_resto_nula.qml"),
                            SHP_POLIGONOS, lyr])
    datos = _json_estricto(out, fallos)
    if not datos or not datos.get("ok"):
        fallos.append(u"no convirtio: %r / %s" % (datos, err[:300]))
        return
    rend = lyr_dump.dump_lyr(lyr).get("renderer") or {}
    _igual(fallos, [c.get("valor") for c in rend.get("clases", [])], [u"A"],
           u"clases (sin una clase <Null>)")
    _igual(fallos, rend.get("usa_default"), True, u"usa el simbolo por defecto")
    _igual(fallos, rend.get("default_label"), u"Todos los demas valores",
           u"etiqueta del simbolo por defecto")
    # poligonos.shp: A, B. QGIS pinta A en rojo y B con la categoria NULL.
    _igual(fallos, _color_por_entidad(lyr), [u"#e41a1c", u"#999999"],
           u"color que ArcMap da a cada entidad")


# Color que QGIS 3.44.12 da a cada entidad de FILAS_NULOS con cada fixture,
# leido con symbolForFeature sobre los mismos datos (2026-09-25). ArcMap tiene
# que dar lo mismo. Con `||` un nulo anula el valor entero, y en el shapefile
# QGIS lee '' como NULL: por eso la fila 2 cambia entre gdb y shp.
_ROJO, _VERDE, _AZUL, _GRIS = u"#e41a1c", u"#4daf4a", u"#377eb8", u"#999999"
COLORES_QGIS_MULTICAMPO = {
    (u"categorizado_multicampo", u"gdb"): [_ROJO, _VERDE, _VERDE, _AZUL, _GRIS, _GRIS],
    (u"categorizado_multicampo", u"shp"): [_ROJO, _VERDE, _VERDE, _AZUL, _GRIS, _GRIS],
    (u"categorizado_multicampo_barras", u"gdb"): [_ROJO, _VERDE, _GRIS, _GRIS, _GRIS, _GRIS],
    (u"categorizado_multicampo_barras", u"shp"): [_ROJO, _GRIS, _GRIS, _GRIS, _GRIS, _GRIS],
}


def caso_categorizado_multicampo(fallos):
    """(14) Categorizado por concat de dos campos -> valores unicos de ArcMap de
    2 campos con separador. Cada entidad tiene que recibir en ArcMap el mismo
    color que en QGIS, tambien las que tienen nulos (geodatabase) o vacios
    (shapefile)."""
    for (qml, tipo), esperado in sorted(COLORES_QGIS_MULTICAMPO.items()):
        dato = FC_NULOS if tipo == u"gdb" else SHP_NULOS
        lyr = _salida(u"%s_%s.lyr" % (qml, tipo))
        rc, out, err = _lanzar([os.path.join(DIR_QML, qml + u".qml"), dato, lyr])
        datos = _json_estricto(out, fallos)
        if not datos or not datos.get("ok"):
            fallos.append(u"%s sobre %s no convirtio: %r / %s"
                          % (qml, tipo, datos, err[:300]))
            continue
        rend = lyr_dump.dump_lyr(lyr).get("renderer") or {}
        _igual(fallos, rend.get("campos"), [u"G", u"R"], u"campos de %s" % qml)
        _igual(fallos, rend.get("separador"), u", ", u"separador de %s" % qml)
        _igual(fallos, _color_por_entidad(lyr), esperado,
               u"color por entidad de %s sobre %s" % (qml, tipo))
        if qml == u"categorizado_multicampo":
            agrupados = sorted((c["valor"], c["referencia"])
                               for c in rend.get("clases", [])
                               if "referencia" in c)
            _igual(fallos, agrupados,
                   [(u" , Rural", u", Rural"), (u"1,  ", u"1, "),
                    (u"1, <Null>", u"1, "), (u"<Null>, Rural", u", Rural")],
                   u"variantes de nulo agrupadas bajo su clase")


# Batch sintetico: el .qgz lo escribio QGIS 3.44.12 con rutas RELATIVAS a los
# datos de `tmp/regresion_qml/` (`tests/generar_fixtures_qgis.py`).
# Color que QGIS 3.44.15 da a cada entidad de VALORES_DECIMALES en la sesion
# en la que se clasifico (symbolForFeature; las categorias son los double de
# «Clasificar»), igual en los cuatro fixtures. OJO: QGIS NO lo conserva al
# recargar su propio .qml en la GDB: guarda «0.3» y «0.666666666666667» con 15
# cifras y compara texto, asi que 0.1 + 0.2 y 2/3 se quedan sin pintar al
# reabrir (en el Float tambien 1e-05). Se toma lo que el usuario ve al
# convertir: todas pintadas.
COLORES_QGIS_DECIMALES = [u"#ff7f00", u"#a65628", u"#4daf4a", u"#984ea3",
                          u"#377eb8", u"#e41a1c"]


def caso_categorizado_decimales(fallos):
    """(R-01) Categorizado sobre un campo con DECIMALES (Double y Float, GDB y
    shapefile). Hasta la v0.5.1 las clases llevaban «1.5» y ArcMap, que
    compone el valor con la coma de es-ES («1,5»), no casaba ninguna: capa
    invisible y sin aviso. Cada clase lleva ahora el valor como lo compone
    ArcMap en esta maquina y, como referencia, con el otro separador."""
    for origen, dato in ((u"gdb", FC_DECIMALES), (u"shp", SHP_DECIMALES)):
        for campo in (u"D", u"F"):
            que = u"%s %s" % (origen, campo)
            lyr = _salida(u"decimales_%s_%s.lyr" % (origen, campo))
            args = _escribir_args("args_decimales.json", {
                "qml": os.path.join(DIR_QML, u"categorizado_decimales_%s_%s.qml"
                                    % (origen, campo)),
                "dato": dato, "salida": lyr})
            if os.path.exists(lyr):
                os.remove(lyr)
            rc, out, err = _lanzar([u"--args-json", args])
            datos = _json_estricto(out, fallos)
            if not datos or not datos.get("ok"):
                fallos.append(u"%s: no convirtio: %r / %s" % (que, datos, err[:300]))
                continue
            _igual(fallos, _color_por_entidad(lyr), COLORES_QGIS_DECIMALES,
                   u"%s: color que ArcMap da a cada entidad" % que)
            clases = (lyr_dump.dump_lyr(lyr).get("renderer") or {}).get(
                "clases", [])
            valores = set(c.get("valor") for c in clases)
            for con_coma, con_punto in ((u"1,5", u"1.5"), (u"-2,75", u"-2.75")):
                if con_coma not in valores or con_punto not in valores:
                    fallos.append(u"%s: faltan las dos grafias de %s: %r"
                                  % (que, con_punto, sorted(valores)))


QGZ_BATCH = os.path.join(RAIZ, "tests", "fixtures", "batch_sintetico.qgz")
DIR_OUT_BATCH = os.path.join(DIR_OUT, "batch")


def caso_batch_sintetico(fallos):
    """(11) Modo --batch de punta a punta, SIN datos externos.

    La regresion contra proyectos reales prueba el batch, pero necesita sus
    datos: sin ellos no hay suite. Este caso caracteriza el
    lote sobre datos sinteticos: 4 capas que salen (categorizado con
    opacidad, def-query por `|subset=`, raster paletado y GeoPackage por
    `|layername=`) y 1 que falla (marcador flecha) SIN tumbar el lote.
    """
    import shutil
    if os.path.isdir(DIR_OUT_BATCH):
        shutil.rmtree(DIR_OUT_BATCH)
    rc, out, err = _lanzar([u"--batch", QGZ_BATCH, DIR_OUT_BATCH])
    datos = _json_estricto(out, fallos)
    # El batch devuelve exit 0 y ok=True aunque falle alguna capa: el
    # fallo va por capa (avisar-y-saltar).
    _igual(fallos, rc, 0, u"codigo de salida")
    if datos is None:
        fallos.append(u"stderr del emisor: %s" % err.decode("utf-8", "replace")[:400])
        return
    _igual(fallos, datos.get("resumen"), {u"ok": 4, u"error": 1, u"total": 5},
           u"resumen del lote")
    por_nombre = dict((c.get("nombre"), c) for c in datos.get("capas") or [])

    hitos = por_nombre.get(u"Hitos flecha") or {}
    _igual(fallos, hitos.get("ok"), False, u"ok de la capa no soportada")
    _igual(fallos, hitos.get("tipo_error"), u"SimbologiaNoSoportada",
           u"tipo de error de la capa no soportada")
    if u"arrow" not in (hitos.get("error") or u""):
        fallos.append(u"el error no nombra la forma: %r" % hitos.get("error"))

    def _volcado(nombre):
        capa = por_nombre.get(nombre) or {}
        if not capa.get("ok"):
            fallos.append(u"la capa '%s' no salio: %r" % (nombre, capa))
            return None
        return lyr_dump.dump_lyr(capa["salida"])

    zonas = _volcado(u"Zonas por tipo")
    if zonas:
        _igual(fallos, zonas.get("transparencia_pct"), 50,
               u"transparencia de 'Zonas por tipo'")
        rend = zonas.get("renderer") or {}
        _igual(fallos, rend.get("tipo"), "valores_unicos",
               u"renderer de 'Zonas por tipo'")
        _igual(fallos, sorted(c.get("valor") for c in rend.get("clases", [])),
               [u"A", u"B"], u"clases de 'Zonas por tipo'")

    rios = _volcado(u"Solo rios")
    if rios:
        _igual(fallos, rios.get("defquery"), u"\"TIPO\" = 'rio'",
               u"def-query de 'Solo rios'")
        simbolo = (rios.get("renderer") or {}).get("simbolo") or {}
        _igual(fallos, simbolo.get("estilo"), "dash", u"trazo de 'Solo rios'")

    paleta = _volcado(u"Paleta")
    if paleta:
        rend = paleta.get("renderer") or {}
        _igual(fallos, rend.get("tipo"), "raster_valores_unicos",
               u"renderer de 'Paleta'")
        _igual(fallos, sorted(c.get("label") for c in rend.get("clases", [])),
               [u"cero", u"dos", u"uno"], u"clases de 'Paleta'")

    _volcado(u"Zonas GPKG")


QGZ_MAYUSCULAS = os.path.join(RAIZ, "tests", "fixtures", "nombres_mayusculas.qgz")


def caso_nombres_mayusculas(fallos):
    """(R-06) «Rios» y «RIOS» en el mismo proyecto: dos .lyr DISTINTOS.
    Windows no distingue mayusculas; hasta la v0.5.1 `_nombre_unico` si, y
    el segundo .lyr pisaba al primero con los dos `ok=True`."""
    import shutil
    salida = os.path.join(DIR_OUT, "mayusculas")
    if os.path.isdir(salida):
        shutil.rmtree(salida)
    rc, out, err = _lanzar([u"--batch", QGZ_MAYUSCULAS, salida])
    datos = _json_estricto(out, fallos)
    if datos is None:
        return
    capas = datos.get("capas") or []
    _igual(fallos, [c.get("ok") for c in capas], [True, True], u"ok de las capas")
    rutas = [c.get("salida") or u"" for c in capas]
    _igual(fallos, len(set(r.lower() for r in rutas)), 2,
           u"ficheros distintos sin mirar mayusculas (%r)" % rutas)
    _igual(fallos, len(os.listdir(salida)), 2, u".lyr en la carpeta")
    estilos = sorted((lyr_dump.dump_lyr(r).get("renderer") or {}).get(
        "simbolo", {}).get("estilo") for r in rutas if os.path.exists(r))
    _igual(fallos, estilos, [u"dash", u"solid"], u"cada .lyr con su simbolo")


# Batch con rutas absolutas a una unidad que no existe (`Q:`); QGIS lo escribio
# con esa unidad montada por `subst` (tests/generar_fixtures_qgis.py).
QGZ_REMAP = os.path.join(RAIZ, "tests", "fixtures", "batch_remap.qgz")
UNIDAD_REMAP = u"Q:"
DIR_OUT_REMAP = os.path.join(DIR_OUT, "remap")


def caso_batch_remap(fallos):
    """(12) --remap: el dato se LEE en el destino y el .lyr queda apuntando a
    la unidad original, que no existe, con un aviso que lo dice. Sin --remap,
    las mismas capas fallan por dato no encontrado."""
    import shutil
    import arcpy
    if os.path.exists(UNIDAD_REMAP + u"\\"):
        fallos.append(u"la unidad %s existe en esta maquina: el caso necesita "
                      u"que no exista" % UNIDAD_REMAP)
        return
    if os.path.isdir(DIR_OUT_REMAP):
        shutil.rmtree(DIR_OUT_REMAP)

    rc, out, err = _lanzar([u"--batch", QGZ_REMAP, DIR_OUT_REMAP + u"_sin"])
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, datos.get("resumen"), {u"ok": 0, u"error": 3, u"total": 3},
           u"resumen sin --remap")

    rc, out, err = _lanzar([u"--batch", QGZ_REMAP, DIR_OUT_REMAP,
                            u"--remap", u"%s=%s" % (UNIDAD_REMAP, DIR_DATOS)])
    _igual(fallos, rc, 0, u"codigo de salida")
    datos = _json_estricto(out, fallos)
    if datos is None:
        fallos.append(u"stderr del emisor: %s"
                      % err.decode("utf-8", "replace")[:400])
        return
    _igual(fallos, datos.get("resumen"), {u"ok": 3, u"error": 0, u"total": 3},
           u"resumen con --remap")
    esperados = {u"Zonas remap": u"Q:\\poligonos.shp",
                 u"Paleta remap": u"Q:\\paleta.tif",
                 u"GPKG remap": u"Q:\\zonas.gpkg\\main.zonas"}
    for capa in datos.get("capas") or []:
        nombre = capa.get("nombre")
        if not capa.get("ok"):
            fallos.append(u"'%s' no salio: %r" % (nombre, capa))
            continue
        fuente = arcpy.mapping.Layer(capa["salida"]).dataSource
        _igual(fallos, fuente.lower(), esperados.get(nombre, u"").lower(),
               u"dataSource del .lyr de '%s'" % nombre)
        _igual(fallos, capa.get("dato"), fuente, u"'dato' del JSON de '%s'"
               % nombre)
        if not any(u"no existe en esta maquina" in a
                   for a in capa.get("avisos") or []):
            fallos.append(u"'%s' no avisa de la unidad inexistente: %r"
                          % (nombre, capa.get("avisos")))
        if nombre == u"Zonas remap":
            rend = lyr_dump.dump_lyr(capa["salida"]).get("renderer") or {}
            _igual(fallos, sorted(c.get("valor") for c in rend.get("clases", [])),
                   [u"A", u"B"], u"el reapuntado conserva las clases")
        if nombre == u"Paleta remap":
            rend = lyr_dump.dump_lyr(capa["salida"]).get("renderer") or {}
            _igual(fallos, sorted(c.get("label") for c in rend.get("clases", [])),
                   [u"cero", u"dos", u"uno"],
                   u"el reapuntado conserva la paleta")

    rc, out, err = _lanzar([u"--remap", u"Q:=C:\\x", SHP_POLIGONOS,
                            SHP_POLIGONOS, _salida(u"remap_no.lyr")])
    if rc == 0:
        fallos.append(u"--remap fuera de --batch deberia rechazarse")


QGZ_WMS = os.path.join(RAIZ, "tests", "fixtures", "batch_wms.qgz")


def caso_batch_wms(fallos):
    """(15) Capas WMS de QGIS -> .lyr de servicio con las subcapas de
    `layers=` encendidas (y nada mas), contra el WMS local de los tests."""
    import shutil
    sys.path.insert(0, os.path.join(RAIZ, "tests"))
    import wms_local
    salida = os.path.join(DIR_OUT, "wms")
    if os.path.isdir(salida):
        shutil.rmtree(salida)
    # Vivo durante todo el caso: al reabrir el .lyr para volcarlo, ArcObjects
    # se vuelve a conectar al servicio.
    servidor = wms_local.arrancar()
    try:
        _caso_batch_wms(fallos, salida, wms_local)
    finally:
        servidor.shutdown()


def _caso_batch_wms(fallos, salida, wms_local):
    rc, out, err = _lanzar([u"--batch", QGZ_WMS, salida])
    datos = _json_estricto(out, fallos)
    if datos is None:
        fallos.append(u"stderr: %s" % err.decode("utf-8", "replace")[:400])
        return
    _igual(fallos, datos.get("resumen"), {u"ok": 4, u"error": 0, u"total": 4},
           u"resumen")
    por_nombre = dict((c.get("nombre"), c) for c in datos.get("capas") or [])
    wmts = por_nombre.get(u"WMTS mapa") or {}
    if not wmts.get("ok"):
        fallos.append(u"el WMTS no salio: %r" % wmts)
    else:
        # La matriz pedida, no la primera del servicio (EPSG:4326).
        _igual(fallos, lyr_dump.dump_lyr(wmts["salida"]).get("wmts"),
               {u"url": wms_local.URL_WMTS, u"capa": u"mapa",
                u"matriz": u"EPSG:25830", u"estilo": u"default",
                u"formato": u"image/png"}, u"WMTS en el .lyr")
    esperadas = {u"WMS dos hojas": [u"textos", u"parcelas"],
                 u"WMS grupo": [u"textos", u"masas", u"parcelas"],
                 u"WMS con una que falta": [u"masas"]}
    for nombre, encendidas in sorted(esperadas.items()):
        capa = por_nombre.get(nombre) or {}
        if not capa.get("ok"):
            fallos.append(u"'%s' no salio: %r" % (nombre, capa))
            continue
        volcado = lyr_dump.dump_lyr(capa["salida"])
        wms = volcado.get("wms") or {}
        # Orden de ArcMap: el inverso de GetCapabilities (arriba lo que se
        # dibuja encima).
        _igual(fallos, wms.get("encendidas"), encendidas,
               u"subcapas encendidas de '%s'" % nombre)
        if wms_local.URL not in (wms.get("url") or u""):
            fallos.append(u"url de '%s': %r" % (nombre, wms.get("url")))
    _igual(fallos, lyr_dump.dump_lyr(
        por_nombre[u"WMS dos hojas"]["salida"]).get("transparencia_pct"), 30,
        u"transparencia de 'WMS dos hojas'")
    avisos = (por_nombre.get(u"WMS con una que falta") or {}).get("avisos") or []
    if not any(u"no_existe" in a for a in avisos):
        fallos.append(u"no avisa de la subcapa que falta: %r" % avisos)


QGZ_WMS_TILDE = os.path.join(RAIZ, "tests", "fixtures", "wms_tilde.qgz")


def caso_wms_tilde(fallos):
    """(R-15) Una subcapa WMS con tilde en el nombre se enciende. Hasta la
    v0.7.0 el nombre llegaba roto y la capa fallaba."""
    sys.path.insert(0, os.path.join(RAIZ, "tests"))
    import wms_local
    servidor = wms_local.arrancar()
    try:
        rc, out, err = _lanzar([u"--batch", QGZ_WMS_TILDE,
                                os.path.join(DIR_OUT, u"wms_tilde")])
        capa = ((_json_estricto(out, fallos) or {}).get("capas") or [{}])[0]
        if not capa.get("ok"):
            fallos.append(u"no salio: %r" % capa)
            return
        _igual(fallos, (lyr_dump.dump_lyr(capa["salida"]).get("wms")
                        or {}).get("encendidas"), [u"L\xedmites"],
               u"subcapa encendida")
    finally:
        servidor.shutdown()


QGZ_XYZ = os.path.join(RAIZ, "tests", "fixtures", "xyz_wmts.qgz")


def caso_xyz_que_es_wmts(fallos):
    """(15bis) Una capa XYZ de QGIS cuya URL es un GetTile de WMTS (KVP) sale
    como .lyr WMTS conectado, con la capa y la matriz de la URL; el XYZ REST y
    el puro siguen fallando, y el lote sigue. Contra el WMTS local."""
    import shutil
    sys.path.insert(0, os.path.join(RAIZ, "tests"))
    import wms_local
    salida = os.path.join(DIR_OUT, "xyz")
    if os.path.isdir(salida):
        shutil.rmtree(salida)
    servidor = wms_local.arrancar()
    try:
        rc, out, err = _lanzar([u"--batch", QGZ_XYZ, salida])
        datos = _json_estricto(out, fallos) or {}
        por_nombre = dict((c.get("nombre"), c) for c in datos.get("capas") or [])
        _igual(fallos, dict((n, c.get("ok")) for n, c in por_nombre.items()),
               {u"XYZ que es WMTS": True, u"WMTS REST como XYZ": False,
                u"OSM": False}, u"capas convertidas")
        capa = por_nombre.get(u"XYZ que es WMTS") or {}
        if capa.get("ok"):
            _igual(fallos, lyr_dump.dump_lyr(capa["salida"]).get("wmts"),
                   {u"url": wms_local.URL_WMTS, u"capa": u"mapa",
                    u"matriz": u"EPSG:25830", u"estilo": u"default",
                    u"formato": u"image/png"}, u"WMTS desde un XYZ")
            if not any(u"GetTile de WMTS" in a for a in capa.get("avisos") or []):
                fallos.append(u"sin el aviso del XYZ: %r" % capa.get("avisos"))
    finally:
        servidor.shutdown()


QGZ_MXD = os.path.join(RAIZ, "tests", "fixtures", "proyecto_mxd.qgz")


def caso_modo_mxd(fallos):
    """(18) --mxd: el .qgz entero a un .mxd con el mismo arbol (grupos
    anidados, orden, visibilidad), SRC y extension; lo que no convierte
    se omite y se lista, el grupo que se queda vacio tambien, y el RGB entra
    con aviso. No sobrescribe."""
    import shutil
    import arcpy
    carpeta = os.path.join(DIR_OUT, "mxd")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    mxd = os.path.join(carpeta, u"proyecto.mxd")
    rc, out, err = _lanzar([u"--mxd", QGZ_MXD, mxd])
    datos = _json_estricto(out, fallos)
    if not datos or not datos.get("ok"):
        fallos.append(u"el modo --mxd fallo: %r / %s"
                      % (datos, err.decode("utf-8", "replace")[:400]))
        return
    _igual(fallos, rc, 0, u"codigo de salida")
    _igual(fallos, datos["verificacion"]["arbol"], [
        u"x Zonas por tipo", u"x Grupo A", u"- Grupo A\\Solo rios",
        u"- Grupo A\\Sub B", u"x Grupo A\\Sub B\\Paleta", u"- RGB"],
        u"arbol del MXD reabierto")
    _igual(fallos, sorted(o["nombre"] for o in datos["omitidas"]),
           [u"Hitos flecha", u"Hitos flecha 2", u"[grupo] Solo fallos"],
           u"omitidas")
    # El RGB se convierte como cualquier capa (desde su .lyr), sin el
    # respaldo de «render por defecto».
    rgb = [c for c in datos["capas"] if c.get("nombre") == u"RGB"]
    if not rgb or not rgb[0].get("en_mxd"):
        fallos.append(u"el RGB no entro convertido: %r" % rgb)
    if any(u"'RGB'" in a for a in datos["avisos"]):
        fallos.append(u"el RGB uso el respaldo: %r" % datos["avisos"])
    _igual(fallos, datos["verificacion"]["rutas_relativas"], True,
           u"rutas relativas")
    _igual(fallos, datos["verificacion"]["rotas"], [], u"fuentes rotas")
    if not os.path.isdir(datos.get("dir_lyr") or u""):
        fallos.append(u"no esta la carpeta de .lyr: %r" % datos.get("dir_lyr"))
    doc = arcpy.mapping.MapDocument(mxd)
    df = arcpy.mapping.ListDataFrames(doc)[0]
    _igual(fallos, df.spatialReference.factoryCode, 25830, u"SRC del marco")
    e = df.extent
    # ArcMap ajusta la extension a la proporcion del marco: debe CONTENER la
    # del proyecto y estar centrada en ella.
    if not (e.XMin <= 599900 + 1 and e.XMax >= 600500 - 1 and
            e.YMin <= 4199900 + 1 and e.YMax >= 4200300 - 1) or \
            abs((e.XMin + e.XMax) / 2 - 600200) > 1:
        fallos.append(u"extension del marco: %s" % e)
    paleta = [c for c in arcpy.mapping.ListLayers(doc) if c.name == u"Paleta"]
    if not paleta or not paleta[0].visible:
        fallos.append(u"'Paleta' deberia estar encendida dentro de 'Sub B'")
    del doc

    # (v0.5.0) Un .lyr por nodo de primer nivel, para llevar los grupos a un
    # ArcMap abierto con add_layer: el grupo entero, con su arbol y sus
    # visibilidades, y sin fuentes rotas desde la carpeta de los .lyr.
    primer_nivel = datos.get("lyr_primer_nivel") or []
    _igual(fallos, [os.path.basename(r) for r in primer_nivel],
           [u"01_Zonas_por_tipo.lyr", u"02_Grupo_A.lyr", u"03_RGB.lyr"],
           u".lyr de primer nivel")
    if len(primer_nivel) == 3:
        grupo = arcpy.mapping.Layer(primer_nivel[1])
        _igual(fallos, grupo.isGroupLayer, True, u"02_Grupo_A es un grupo")
        _igual(fallos, [(u"x " if c.visible else u"- ") + c.longName
                        for c in arcpy.mapping.ListLayers(grupo)], [
            u"x Grupo A", u"- Grupo A\\Solo rios", u"- Grupo A\\Sub B",
            u"x Grupo A\\Sub B\\Paleta"], u"arbol dentro del .lyr de grupo")
        rotas = [c.longName for ruta in primer_nivel
                 for c in arcpy.mapping.ListLayers(arcpy.mapping.Layer(ruta))
                 if not c.isGroupLayer and c.isBroken]
        _igual(fallos, rotas, [], u"fuentes rotas en los .lyr de primer nivel")
        del grupo

    rc, out, err = _lanzar([u"--mxd", QGZ_MXD, mxd])
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, (rc, datos.get("tipo_error")), (2, u"SalidaExiste"),
           u"no sobrescribe un .mxd existente")


QGZ_MXD_REGLA_FALLIDA = os.path.join(RAIZ, "tests", "fixtures",
                                     "mxd_regla_fallida.qgz")


def caso_mxd_regla_fallida(fallos):
    """(R-07) --mxd: una capa por reglas con una regla que no convierte
    (`$area`) entra con la que si, y la que falta va a `omitidas` con su
    motivo. Hasta la v0.5.1, `omitidas: []` y ningun aviso."""
    import shutil
    carpeta = os.path.join(DIR_OUT, "mxd_regla_fallida")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    mxd = os.path.join(carpeta, u"reglas.mxd")
    rc, out, err = _lanzar([u"--mxd", QGZ_MXD_REGLA_FALLIDA, mxd])
    datos = _json_estricto(out, fallos)
    if not datos or not datos.get("ok"):
        fallos.append(u"el modo --mxd fallo: %r / %s"
                      % (datos, err.decode("utf-8", "replace")[:400]))
        return
    _igual(fallos, len(datos["verificacion"]["arbol"]), 1,
           u"capas en el MXD (%r)" % datos["verificacion"]["arbol"])
    omitidas = datos.get("omitidas") or []
    _igual(fallos, [o.get("nombre") for o in omitidas],
           [u"Zonas por reglas › Grandes"], u"omitidas")
    if omitidas and u"000358" not in (omitidas[0].get("motivo") or u"") \
            and u"area" not in (omitidas[0].get("motivo") or u""):
        fallos.append(u"el motivo no dice por que: %r" % omitidas[0])


QGZ_MXD_WMS = os.path.join(RAIZ, "tests", "fixtures", "mxd_wms.qgz")

#: Arbol del MXD reabierto para cada valor de --agrupar-wms (ver el
#: generador `qgz_mxd_wms`). Sin la opcion, el de siempre: una capa por capa.
ARBOL_MXD_WMS = {
    None: [u"x Ortofotos", u"x Ortofotos\\Parcelas", u"- Ortofotos\\Textos",
           u"x Ortofotos\\Zonas", u"- Ortofotos\\Masas", u"x Base",
           u"x Base\\Parcelas al 50", u"- Base\\Masas base",
           u"- Base\\Textos base", u"- Historico", u"x Historico\\Textos hist"],
    u"grupo": [u"x Ortofotos", u"x Ortofotos\\Parcelas (+2 del mismo WMS)",
               u"x Ortofotos\\Zonas", u"x Base", u"x Base\\Parcelas al 50",
               u"- Base\\Masas base (+1 del mismo WMS)", u"- Historico",
               u"x Historico\\Textos hist"],
    u"proyecto": [u"x Ortofotos", u"x Ortofotos\\Parcelas (+5 del mismo WMS)",
                  u"x Ortofotos\\Zonas", u"x Base", u"x Base\\Parcelas al 50"],
}


QGZ_MXD_WMS_HOMONIMOS = os.path.join(RAIZ, "tests", "fixtures",
                                     "mxd_wms_homonimos.qgz")
QGZ_MXD_WMS_APAGADO = os.path.join(RAIZ, "tests", "fixtures",
                                   "mxd_wms_apagado.qgz")


def caso_mxd_agrupar_wms_casos(fallos):
    """(v0.5.0) Los dos fallos de --agrupar-wms de la revision del PR #8:
    dos grupos hermanos homonimos se juntaban en uno ("grupo" cambiaba el
    arbol), y en "proyecto" la capa agrupada caia en un grupo APAGADO aunque
    otro miembro se viera. Arboles esperados en la doc del fixture."""
    import shutil
    sys.path.insert(0, os.path.join(RAIZ, "tests"))
    import wms_local
    carpeta = os.path.join(DIR_OUT, u"mxd_wms_casos")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    servidor = wms_local.arrancar()
    try:
        for qgz, modo, arbol in (
                (QGZ_MXD_WMS_HOMONIMOS, u"grupo",
                 [u"x Ortos", u"x Ortos\\Parcelas A (+1 del mismo WMS)",
                  u"x Ortos", u"x Ortos\\Parcelas B (+1 del mismo WMS)"]),
                (QGZ_MXD_WMS_APAGADO, u"proyecto",
                 [u"x Ortos", u"x Ortos\\Parcelas (+1 del mismo WMS)"])):
            mxd = os.path.join(carpeta, os.path.basename(qgz)[:-4] + u".mxd")
            rc, out, err = _lanzar([u"--mxd", qgz, mxd, u"--agrupar-wms", modo])
            datos = _json_estricto(out, fallos) or {}
            if not datos.get("ok"):
                fallos.append(u"%s: el MXD fallo: %r / %s" % (
                    modo, datos.get("error"),
                    err.decode("utf-8", "replace")[:300]))
                continue
            _igual(fallos, datos["verificacion"]["arbol"], arbol,
                   u"arbol de %s" % os.path.basename(qgz))
    finally:
        servidor.shutdown()


def caso_mxd_agrupar_wms(fallos):
    """(18bis) --agrupar-wms: las capas WMS del mismo servicio, misma opacidad
    y mismas escalas van en UNA capa de ArcMap (cada WMS arrastra el catalogo
    entero y pide su GetCapabilities al abrir el MXD). "grupo" junta solo
    hermanas y el arbol no cambia; "proyecto" las junta todas donde estaba la
    primera. Encendidas: las subcapas de las capas visibles; si no habia
    ninguna, todas y la capa apagada. Sin la opcion, el MXD de siempre."""
    import shutil
    sys.path.insert(0, os.path.join(RAIZ, "tests"))
    import wms_local
    carpeta = os.path.join(DIR_OUT, u"mxd_wms")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    servidor = wms_local.arrancar()
    try:
        for modo in (None, u"grupo", u"proyecto"):
            mxd = os.path.join(carpeta, u"%s.mxd" % (modo or u"sin"))
            argv = [u"--mxd", QGZ_MXD_WMS, mxd]
            if modo:
                argv += [u"--agrupar-wms", modo]
            rc, out, err = _lanzar(argv)
            datos = _json_estricto(out, fallos) or {}
            if not datos.get("ok"):
                fallos.append(u"%s: el MXD fallo: %r / %s" % (
                    modo, datos.get("error"), err.decode("utf-8", "replace")[:300]))
                continue
            _igual(fallos, datos["verificacion"]["arbol"], ARBOL_MXD_WMS[modo],
                   u"arbol con agrupar_wms=%s" % modo)
            if modo is None:
                _igual(fallos, "agrupadas" in datos, False,
                       u"sin la opcion no se agrupa nada")
                continue
            agrupadas = dict((a["nombre"], a) for a in datos["agrupadas"])
            encendidas = dict(
                (n, (lyr_dump.dump_lyr(a["salida"]).get("wms") or {})
                 .get("encendidas")) for n, a in agrupadas.items())
            if modo == u"grupo":
                _igual(fallos, encendidas, {
                    u"Parcelas (+2 del mismo WMS)": [u"parcelas"],
                    # Ninguna estaba encendida: todas, y la capa apagada.
                    u"Masas base (+1 del mismo WMS)": [u"textos", u"masas"]},
                    u"subcapas encendidas (grupo)")
            else:
                _igual(fallos, encendidas, {
                    u"Parcelas (+5 del mismo WMS)": [u"parcelas"]},
                    u"subcapas encendidas (proyecto)")
                _igual(fallos, [o["motivo"] for o in datos["omitidas"]],
                       [u"sus capas WMS van en una capa agrupada de otro "
                        u"grupo"], u"el grupo que se vacia")
            if not any(u"juntas en una" in a for a in datos["avisos"]):
                fallos.append(u"%s: sin el aviso de la agrupacion: %r"
                              % (modo, datos["avisos"]))
        rc, out, err = _lanzar([u"--batch", QGZ_MXD_WMS,
                                os.path.join(carpeta, u"lote"),
                                u"--agrupar-wms", u"grupo"])
        if rc == 0:
            fallos.append(u"--agrupar-wms fuera de --mxd deberia rechazarse")
    finally:
        servidor.shutdown()


def caso_args_json_plugin(fallos):
    """(20) Las dos vias nuevas del plugin por --args-json: una capa WMS viva
    (`servicio` = su `source()`, sin `dato`) y el proyecto entero a .mxd
    (`modo: mxd`) con un nombre de salida que cp1252 no puede llevar (Ω), que
    solo llega bien por el fichero de argumentos. Y los rechazos."""
    import shutil
    sys.path.insert(0, os.path.join(RAIZ, "tests"))
    import wms_local
    fuente = open(os.path.join(DIR_QML, "wms_capa_viva.source.txt"),
                  "rb").read().decode("utf-8").strip()
    lyr = _salida(u"wms_capa_viva.lyr")
    servidor = wms_local.arrancar()
    try:
        args = _escribir_args(u"args_wms.json", {
            u"qml": os.path.join(DIR_QML, u"wms_capa_viva.qml"),
            u"servicio": fuente, u"salida": lyr, u"nombre": u"Catastro Ω"})
        rc, out, err = _lanzar([u"--args-json", args])
        capa = (((_json_estricto(out, fallos) or {}).get("capas")) or [{}])[0]
        if not capa.get("ok"):
            fallos.append(u"capa WMS viva no convirtio: %r / %s"
                          % (capa, err[:300]))
        else:
            volcado = lyr_dump.dump_lyr(lyr)
            _igual(fallos, (volcado.get("nombre"),
                            (volcado.get("wms") or {}).get("encendidas"),
                            volcado.get("transparencia_pct")),
                   (u"Catastro Ω", [u"textos", u"masas"], 40),
                   u"WMS de la capa viva")
    finally:
        servidor.shutdown()

    carpeta = os.path.join(DIR_OUT, u"mxd_args")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    mxd = os.path.join(carpeta, u"proyecto Ω.mxd")
    args = _escribir_args(u"args_mxd.json", {
        u"modo": u"mxd", u"qgz": QGZ_MXD, u"salida": mxd, u"remap": []})
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, (rc, datos.get("ok"), datos.get("salida")), (0, True, mxd),
           u"modo mxd por --args-json")
    if not os.path.isfile(mxd):
        fallos.append(u"no se escribio %s" % mxd)

    for nombre, args, texto in (
            (u"dato y servicio", {u"qml": u"x.qml", u"salida": u"x.lyr",
                                  u"dato": u"a.shp", u"servicio": u"url=x"},
             u"no las dos"),
            (u"modo raro", {u"modo": u"pdf", u"qgz": u"x"}, u"desconocido"),
            (u"mxd sin qgz", {u"modo": u"mxd", u"salida": u"x.mxd"},
             u"qgz"),
            (u"clave de otro modo", {u"modo": u"mxd", u"qgz": u"x.qgz",
                                     u"salida": u"x.mxd", u"dato": u"a"},
             u"dato"),
            (u"agrupar raro", {u"modo": u"mxd", u"qgz": u"x.qgz",
                               u"salida": u"x.mxd", u"agrupar_wms": u"todo"},
             u"agrupar_wms")):
        rc, out, err = _lanzar([u"--args-json",
                                _escribir_args(u"args_malo.json", args)])
        error = ((_json_estricto(out, fallos) or {}).get("error") or u"")
        if rc == 0 or texto not in error:
            fallos.append(u"%s: deberia rechazarse nombrando '%s' (rc %s, %r)"
                          % (nombre, texto, rc, error))


def caso_raster_rgb_transparente(fallos):
    """(R-11) RGB con el negro transparente: hasta la v0.6.0, TypeError y sin
    .lyr. Sale con sus colores y avisando de que ArcMap no oculta el negro."""
    lyr = _salida(u"rgb_transparente.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"raster_rgb_transparente.qml"),
                            RASTER_RGB, lyr])
    datos = _json_estricto(out, fallos) or {}
    capa = (datos.get("capas") or [{}])[0]
    if not capa.get("ok"):
        fallos.append(u"no convirtio: %r" % datos)
        return
    if not any(u"0, 0, 0" in a for a in capa.get("avisos") or []):
        fallos.append(u"sin aviso del color oculto: %r" % capa.get("avisos"))
    _igual(fallos, lyr_dump.dump_lyr(lyr).get("renderer"), {
        u"tipo": u"raster_rgb", u"bandas": [1, 2, 3], u"estirado": u"ninguno"},
        u"renderer")


def caso_marcador_cruz(fallos):
    """(R-12) cross/cross2: solo el trazo. Hasta la v0.6.0 salia la cruz del
    color del relleno (rojo) con halo del trazo (azul). Grosor medido a 300
    dpi contra QGIS 3.44.15 con trazos de 0 / 0,2 / 0,4 / 0,8 mm:
    1 / 3 / 5 / 9 px en QGIS y 1 / 2 / 4 / 10 en ArcMap."""
    lyr = _salida(u"marcador_cruz.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, u"marcador_cruz.qml"),
                            SHP_PUNTOS, lyr])
    _igual(fallos, (rc, (_json_estricto(out, fallos) or {}).get("ok")),
           (0, True), u"conversion")
    clases = dict((c["valor"], c["simbolo"])
                  for c in lyr_dump.dump_lyr(lyr)["renderer"]["clases"])
    azul = {"rgb": [0, 0, 255], "transparencia": 255, "nulo": False}
    _igual(fallos, clases.get(u"hito"), {
        "tipo": "SimpleMarker", "estilo": "cruz", "color": azul,
        "tamanyo_pt": 28.346, "contorno": True, "contorno_color": azul,
        "contorno_pt": 1.134}, u"cruz de 0,8 mm")
    _igual(fallos, clases.get(u"vertice"), {
        "tipo": "SimpleMarker", "estilo": "equis", "color": azul,
        "tamanyo_pt": 28.346, "contorno": False}, u"equis de ancho 0")
    png = _salida(u"marcador_cruz.png")
    azules = _pixeles_de_color(lyr, (0, 0, 255), png)
    rojos = _pixeles_de_color(lyr, (255, 0, 0), png)
    if azules < 100 or rojos:
        fallos.append(u"render: %d px azules y %d rojos (debe haber 0)"
                      % (azules, rojos))


def caso_ancho_cero(fallos):
    """(R-13) Linea y contorno de ancho 0: QGIS los dibuja de 1 px y ArcMap,
    hasta la v0.6.0, nada. Con un ancho minimo ArcMap pinta 1 px (medido a 96
    y a 300 dpi)."""
    for nombre, dato in ((u"linea_ancho_cero", SHP_LINEAS),
                         (u"contorno_ancho_cero", SHP_POLIGONOS)):
        lyr = _salida(nombre + u".lyr")
        rc, out, err = _lanzar([os.path.join(DIR_QML, nombre + u".qml"),
                                dato, lyr])
        _igual(fallos, (rc, (_json_estricto(out, fallos) or {}).get("ok")),
               (0, True), nombre)
        simbolo = lyr_dump.dump_lyr(lyr)["renderer"]["simbolo"]
        _igual(fallos, (simbolo.get("contorno") or simbolo).get("ancho_pt"),
               0.01, u"%s: ancho" % nombre)
        pixeles = _pixeles_de_color(lyr, (0, 0, 255), _salida(nombre + u".png"))
        if pixeles < 100:
            fallos.append(u"%s no se dibuja: %d px" % (nombre, pixeles))


#: Color que QGIS 3.44.15 da a cada entidad de `decimales` con el graduado
#: (impreso por el generador `qml_graduado`). 1.5 cae justo en un corte y va a
#: la clase de abajo; -2.75 queda por debajo del primero y no se dibuja.
COLORES_QGIS_GRADUADO = [u"#fd8d3c", u"#bd0026", u"#ffffb2", u"#fd8d3c",
                         u"#ffffb2", None]


def caso_graduado(fallos):
    """Graduado de punta a punta, en GDB y en shapefile: cortes, etiquetas y
    simbolos en el .lyr, y el color que ArcMap da a cada entidad."""
    for origen, dato in ((u"gdb", FC_DECIMALES), (u"shp", SHP_DECIMALES)):
        lyr = _salida(u"graduado_%s.lyr" % origen)
        rc, out, err = _lanzar([os.path.join(DIR_QML, u"graduado_%s.qml"
                                             % origen), dato, lyr])
        datos = _json_estricto(out, fallos)
        if rc or not datos or not datos.get("ok"):
            fallos.append(u"%s no convirtio: %r / %s" % (origen, datos, err[:300]))
            continue
        rend = lyr_dump.dump_lyr(lyr).get("renderer") or {}
        _igual(fallos, (rend.get("tipo"), rend.get("campo"), rend.get("minimo")),
               ("cortes", u"D", -1.0), u"%s: renderer" % origen)
        _igual(fallos, [(c["corte_superior"], c["label"],
                         c["simbolo"]["color"]["rgb"],
                         c["simbolo"]["contorno_pt"]) for c in rend["clases"]],
               [(0.5, u"-1 a 0.5", [255, 255, 178], 0.567),
                (1.5, u"0.5 a 1.5", [253, 141, 60], 1.134),
                (3.0, u"1.5 a 3", [189, 0, 38], 1.701)], u"%s: clases" % origen)
        _igual(fallos, _color_por_entidad(lyr), COLORES_QGIS_GRADUADO,
               u"%s: color por entidad" % origen)
        # La que queda bajo el primer corte no se dibuja; las demas, si.
        fuera = _salida(u"graduado_%s_fuera.lyr" % origen)
        rc, out, err = _lanzar([os.path.join(DIR_QML, u"graduado_%s.qml"
                                             % origen), dato, fuera,
                                u"--defquery", u"D < -1"])
        _igual(fallos, rc, 0, u"%s: con def-query" % origen)
        negro = [_pixeles_de_color(ruta, (0, 0, 0), _salida(
            u"graduado_%s_%d.png" % (origen, i)), 60)
            for i, ruta in enumerate((lyr, fuera))]
        if not negro[0] or negro[1]:
            fallos.append(u"%s: px de contorno %d (todas) y %d (solo la de "
                          u"fuera; debe ser 0)" % (origen, negro[0], negro[1]))


QGZ_POSTGIS = os.path.join(RAIZ, "tests", "fixtures", "postgis.qgz")


def caso_postgis_sin_contrasena(fallos):
    """(R-21) La contrasena de una capa PostGIS no sale del emisor, ni por
    stdout ni por stderr, en --batch y en --mxd. Hasta la v0.6.0 el error
    DatoNoEncontrado copiaba la URI entera. La otra capa sale igual."""
    import shutil
    carpeta = os.path.join(DIR_OUT, "postgis")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    for argv in ([u"--batch", QGZ_POSTGIS, carpeta],
                 [u"--mxd", QGZ_POSTGIS, os.path.join(carpeta, u"p.mxd")]):
        rc, out, err = _lanzar(argv)
        datos = _json_estricto(out, fallos) or {}
        for trozo in (b"secreta", b"prueba", b"lector"):
            if trozo in out or trozo in err:
                fallos.append(u"%s: la salida lleva '%s'"
                              % (argv[0], trozo.decode("ascii")))
        capas = dict((c.get("nombre"), c) for c in datos.get("capas") or [])
        _igual(fallos, (capas.get(u"Montes PostGIS") or {}).get("ok"), False,
               u"%s: PostGIS" % argv[0])
        if u"postgres" not in ((capas.get(u"Montes PostGIS") or {})
                               .get("error") or u""):
            fallos.append(u"%s: el error no dice que es PostGIS: %r"
                          % (argv[0], capas.get(u"Montes PostGIS")))
        _igual(fallos, (capas.get(u"Rios") or {}).get("ok"), True,
               u"%s: la capa de fichero" % argv[0])


def caso_mxd_fallos_json(fallos):
    """(R-19) --mxd responde SIEMPRE con JSON. Con una plantilla que no existe
    (o que no es un .mxd) se dice antes de convertir nada; con un %TEMP% no
    ASCII funciona. Hasta la v0.6.0, traceback y stdout vacio."""
    import shutil
    carpeta = os.path.join(DIR_OUT, "mxd_fallos")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    temporal = os.path.join(carpeta, u"José")
    os.makedirs(temporal)
    falsa = os.path.join(carpeta, u"falsa.mxd")
    open(falsa, "wb").write(b"no soy un mxd")
    entorno = {"TEMP": _arg_como_windows(temporal),
               "TMP": _arg_como_windows(temporal)}
    for plantilla in (os.path.join(carpeta, u"no_existe.mxd"), falsa):
        rc, out, err = _lanzar([u"--mxd", QGZ_MAYUSCULAS,
                                os.path.join(carpeta, u"a.mxd"),
                                u"--plantilla", plantilla], entorno)
        datos = _json_estricto(out, fallos) or {}
        _igual(fallos, (rc, datos.get("ok"), datos.get("tipo_error")),
               (2, False, u"PlantillaNoValida"), os.path.basename(plantilla))
        if os.path.basename(plantilla) not in (datos.get("error") or u""):
            fallos.append(u"el error no nombra la plantilla: %r"
                          % datos.get("error"))
        _igual(fallos, os.path.isdir(os.path.join(carpeta, u"a_lyr")), False,
               u"no convierte nada antes de mirar la plantilla")
    mxd = os.path.join(carpeta, u"b.mxd")
    rc, out, err = _lanzar([u"--mxd", QGZ_MAYUSCULAS, mxd], entorno)
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, (rc, datos.get("ok"), os.path.isfile(mxd)), (0, True, True),
           u"--mxd con TEMP con tilde (%s)" % err[-300:].decode("utf-8",
                                                                "replace"))
    _igual(fallos, [n for n in os.listdir(temporal) if n.startswith(u"qml2lyr")],
           [], u"temporales sin borrar")


def _plantilla_con_capas(ruta):
    """Escribe una plantilla de DOS marcos con capas propias: en el primero,
    un grupo, un WMS (que en ListLayers sale con todas sus subcapas), una capa
    con la fuente rota y una suelta que se llama como una del proyecto; en el
    segundo, una suelta. Necesita el WMS local en marcha."""
    import arcpy
    carpeta = os.path.dirname(ruta)
    lyr_wms = os.path.join(carpeta, u"wms.lyr")
    fuente = open(os.path.join(DIR_QML, "wms_capa_viva.source.txt"),
                  "rb").read().decode("utf-8").strip()
    _lanzar([u"--args-json", _escribir_args(u"args_wms_plantilla.json", {
        u"qml": os.path.join(DIR_QML, u"wms_capa_viva.qml"),
        u"servicio": fuente, u"salida": lyr_wms, u"nombre": u"WMS base"})])
    import emisor
    emisor._init_arcobjects()
    grupo_vacio = emisor._lyr_grupo_vacio(carpeta)
    efimero = os.path.join(carpeta, u"efimero.shp")
    arcpy.CopyFeatures_management(SHP_PUNTOS, efimero)

    doc = arcpy.mapping.MapDocument(
        PLANTILLA_MXD.split(u"\\Standard Page Sizes")[0] +
        u"\\Traditional Layouts\\LandscapeModernInset.mxd")
    principal, detalle = arcpy.mapping.ListDataFrames(doc)
    grupo = arcpy.mapping.Layer(grupo_vacio)
    grupo.name = u"Base"
    arcpy.mapping.AddLayer(principal, grupo, "BOTTOM")
    grupo = arcpy.mapping.ListLayers(doc, u"Base", principal)[0]
    for marco, dentro, dato, nombre in (
            (principal, grupo, SHP_LINEAS, u"Rios base"),
            (principal, None, None, u"WMS base"),
            (principal, None, efimero, u"Rota base"),
            (principal, None, SHP_POLIGONOS, u"Zonas por tipo"),
            (detalle, None, SHP_POLIGONOS, u"Localizacion")):
        capa = arcpy.mapping.Layer(lyr_wms) if dato is None else \
            arcpy.MakeFeatureLayer_management(dato, nombre).getOutput(0)
        capa.name = nombre
        if dentro is None:
            arcpy.mapping.AddLayer(marco, capa, "BOTTOM")
        else:
            arcpy.mapping.AddLayerToGroup(marco, dentro, capa, "BOTTOM")
    doc.saveACopy(ruta)
    del doc
    arcpy.Delete_management(efimero)


def caso_mxd_plantilla_con_capas(fallos):
    """(R-20) --mxd con una plantilla que ya trae capas: quedan DEBAJO de las
    del proyecto, la verificacion no las confunde (dos marcos, un WMS, una
    fuente rota de la plantilla) y los .lyr de primer nivel son los del
    proyecto. Hasta la v0.7.0 quedaban arriba y `lyr_primer_nivel` escribia
    las de la plantilla y omitia las ultimas del proyecto."""
    import shutil
    import arcpy
    sys.path.insert(0, os.path.join(RAIZ, "tests"))
    import wms_local
    carpeta = os.path.join(DIR_OUT, u"mxd_plantilla")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    os.makedirs(carpeta)
    plantilla = os.path.join(carpeta, u"plantilla.mxd")
    mxd = os.path.join(carpeta, u"proyecto.mxd")
    servidor = wms_local.arrancar()
    try:
        _plantilla_con_capas(plantilla)
        rc, out, err = _lanzar([u"--mxd", QGZ_MXD, mxd,
                                u"--plantilla", plantilla])
        datos = _json_estricto(out, fallos) or {}
        doc = arcpy.mapping.MapDocument(mxd)
        marcos = [[c.name for c in arcpy.mapping.ListLayers(doc, "", df)
                   if u"\\" not in c.longName]
                  for df in arcpy.mapping.ListDataFrames(doc)]
        del doc
    finally:
        servidor.shutdown()
    _igual(fallos, marcos, [
        [u"Zonas por tipo", u"Grupo A", u"RGB",
         u"Base", u"WMS base", u"Rota base", u"Zonas por tipo"],
        [u"Localizacion"]], u"primer nivel de cada marco")
    _igual(fallos, (rc, datos.get("ok"), datos.get("error")), (0, True, None),
           u"--mxd con la plantilla con capas")
    _igual(fallos, [os.path.basename(r) for r in
                    datos.get("lyr_primer_nivel") or []],
           [u"01_Zonas_por_tipo.lyr", u"02_Grupo_A.lyr", u"03_RGB.lyr"],
           u".lyr de primer nivel")
    avisos = u" | ".join(datos.get("avisos") or [])
    for trozo in (u"debajo", u"Rota base"):
        if trozo not in avisos:
            fallos.append(u"ningun aviso dice '%s': %s" % (trozo, avisos))


#: QGIS 3.44.15, `generar_fixtures_qgis.py niveles_simbolo`: color en el cruce
#: de A y B y a 10 px a derecha, izquierda, abajo y arriba.
COLORES_QGIS_NIVELES = [u"#ffdc00", u"#ffdc00", u"#ffdc00", u"#00a0ff",
                        u"#00a0ff"]


def _colores_en_cruce(ruta_lyr, png):
    """Los mismos cinco puntos que mira el generador, en un render de ArcMap a
    96 ppp situado con su world file."""
    import arcpy
    mxd = arcpy.mapping.MapDocument(PLANTILLA_MXD)
    df = arcpy.mapping.ListDataFrames(mxd)[0]
    df.spatialReference = arcpy.SpatialReference(25830)
    arcpy.mapping.AddLayer(df, arcpy.mapping.Layer(ruta_lyr))
    df.extent = arcpy.Extent(600000, 4200000, 600200, 4200100)
    arcpy.mapping.ExportToPNG(mxd, png, df, df_export_width=800,
                              df_export_height=400, world_file=True)
    del mxd
    a = arcpy.RasterToNumPyArray(png)
    tfw = [float(v) for v in open(png[:-4] + ".pgw").read().split()]
    x = int(round((600060 - tfw[4]) / tfw[0]))
    y = int(round((4200050 - tfw[5]) / tfw[3]))
    return [u"#%02x%02x%02x" % tuple(int(a[b, y + dy, x + dx])
                                     for b in range(3))
            for dx, dy in ((0, 0), (10, 0), (-10, 0), (0, 10), (0, -10))]


def caso_niveles_simbolo(fallos):
    """(R-18) Niveles de simbolo de QGIS -> niveles de simbolo de ArcMap: en
    el cruce de dos carreteras no se ve el borde. Hasta la v0.7.0 se perdian
    sin aviso y el borde cortaba el cruce. Comparado por render."""
    lyr = _salida(u"niveles.lyr")
    rc, out, err = _lanzar([os.path.join(DIR_QML, "niveles_simbolo.qml"),
                            SHP_CRUCES, lyr])
    if not (_json_estricto(out, fallos) or {}).get("ok"):
        fallos.append(u"no convirtio: %r" % out[:400])
        return
    _igual(fallos, _colores_en_cruce(lyr, _salida(u"niveles.png")),
           COLORES_QGIS_NIVELES, u"colores en el cruce")
    _igual(fallos, lyr_dump.dump_lyr(lyr).get("niveles_simbolo"), True,
           u"la capa usa niveles")
    lyr = _salida(u"multicapa_sin_niveles.lyr")
    _lanzar([os.path.join(DIR_QML, "linea_multicapa.qml"), SHP_LINEAS, lyr])
    _igual(fallos, lyr_dump.dump_lyr(lyr).get("niveles_simbolo"), None,
           u"sin niveles en QGIS, sin niveles en ArcMap")


def caso_extremos_uniones(fallos):
    """(R-18) Extremo plano y union en inglete en una linea gruesa y en el
    borde de un poligono. La linea simple de ArcMap es siempre redonda (medido
    por render): la redonda de QGIS y la fina salen como siempre."""
    for nombre, dato, esperado in (
            (u"plano", SHP_CRUCES, (u"CartographicLine", 0, 0)),
            (u"redondo", SHP_CRUCES, (u"SimpleLine", None, None)),
            (u"plano_fino", SHP_CRUCES, (u"SimpleLine", None, None)),
            (u"poligono", SHP_POLIGONOS, (u"CartographicLine", 2, 0)),
            (u"poligono_redondo", SHP_POLIGONOS, (u"SimpleLine", None, None))):
        lyr = _salida(u"extremos_%s.lyr" % nombre)
        _lanzar([os.path.join(DIR_QML, "extremos_%s.qml" % nombre), dato, lyr])
        s = lyr_dump.dump_lyr(lyr)["renderer"]["simbolo"]
        s = s.get("contorno", s)
        _igual(fallos, (s.get("tipo"), s.get("cap"), s.get("join")), esperado,
               nombre)


#: QGIS 3.44.15, `generar_fixtures_qgis.py raster_ajuste_color`: color de cada
#: celda de nodata.tif (la del centro es NoData), por filas.
COLORES_QGIS_AJUSTE = {
    u"discreto": [u"#f93cff #f93cff #0527ff", u"#0527ff #00ff00 #05ffff",
                  u"#f93cff #0527ff #05ffff"],
    u"gris": [u"#ffffff #e1e1e1 #a5a5a5", u"#696969 #1eff1e #2d2d2d",
              u"#ffffff #c3c3c3 #555555"],
    u"interpolado": [u"#1956f4 #99adad #f4f456", u"#e3993b #ff00ff #d11919",
                     u"#6284d1 #c9d184 #de7731"],
    u"paletted": [u"#ff4244 #5fa6e0 #75d772", u"#c076cb #ff28ff #ffa728",
                  u"#ce7e50 #ffa9e7 #a8a8a8"],
}


def caso_raster_ajuste_color(fallos):
    """(R-18) Brillo, contraste, gamma, invertir y color de NoData en los
    renderers de una banda, celda a celda contra QGIS. Hasta la v0.7.0 se
    perdian sin aviso."""
    for nombre, filas in sorted(COLORES_QGIS_AJUSTE.items()):
        lyr = _salida(u"ajuste_%s.lyr" % nombre)
        rc, out, err = _lanzar([
            os.path.join(DIR_QML, "raster_ajuste_%s.qml" % nombre),
            RASTER_NODATA, lyr])
        if not (_json_estricto(out, fallos) or {}).get("ok"):
            fallos.append(u"%s no convirtio: %r" % (nombre, out[:400]))
            continue
        obtenido = _colores_celdas_arcmap(lyr, _salida(
            u"ajuste_%s.png" % nombre))
        for f in range(3):
            for c in range(3):
                e = _hex_rgb(filas[f].split()[c])
                if max(abs(a - b) for a, b in zip(obtenido[f][c], e)) > 6:
                    fallos.append(u"%s celda (%d, %d): QGIS %r, ArcMap %r"
                                  % (nombre, f, c, e, obtenido[f][c]))


def caso_mxd_verificacion_fallida(fallos):
    """(R-22) Un .mxd que se guarda pero no pasa la verificacion (o que no se
    deja reabrir) sale con `ok: false` y `mxd_en_disco: true`: el plugin decia
    «No se pudo crear» con el fichero en la carpeta. Se simula: no hay forma
    estable de que ArcMap guarde mal."""
    import shutil
    import arcpy
    import emisor
    carpeta = os.path.join(DIR_OUT, u"mxd_verificacion")
    if os.path.isdir(carpeta):
        shutil.rmtree(carpeta)
    os.makedirs(carpeta)
    abrir = arcpy.mapping.MapDocument

    def no_reabre(ruta):
        if os.path.basename(ruta) == u"b.mxd":
            raise ValueError(u"simulado")
        return abrir(ruta)
    contar = emisor._capas_del_documento
    for nombre, modulo, atributo, falso in (
            (u"a.mxd", emisor, "_capas_del_documento",
             lambda mxd: contar(mxd)[1:]),
            (u"b.mxd", arcpy.mapping, "MapDocument", no_reabre)):
        mxd = os.path.join(carpeta, nombre)
        original = getattr(modulo, atributo)
        setattr(modulo, atributo, falso)
        try:
            rc, out = _main_en_proceso([u"--mxd", QGZ_MAYUSCULAS, mxd])
        finally:
            setattr(modulo, atributo, original)
        datos = _json_estricto(out, fallos) or {}
        _igual(fallos, (rc, datos.get("ok"), datos.get("tipo_error"),
                        datos.get("mxd_en_disco"), os.path.isfile(mxd)),
               (2, False, u"VerificacionFallida", True, True), nombre)
    rc, out, err = _lanzar([u"--mxd", QGZ_MAYUSCULAS,
                            os.path.join(carpeta, u"a.mxd")])
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, (datos.get("tipo_error"), datos.get("mxd_en_disco")),
           (u"SalidaExiste", False), u"el .mxd de otro no es de esta pasada")


def caso_reglas_con_funciones(fallos):
    """(R-16) Reglas con funciones de QGIS. En shapefile y GDB arcpy fallaba
    con ERROR 000358; en GeoPackage era peor: SQLite toma `$area` por un
    parametro vacio y la regla salia `ok` y sin entidades. Lo que solo acepta
    algun formato llega a arcpy, y el error dice que filtro es."""
    for dato, formato in ((SHP_POLIGONOS, u"shp"), (GPKG_CAPA, u"gpkg")):
        rc, out, err = _lanzar([u"--args-json", _escribir_args(
            "args_funciones.json", {
                u"qml": os.path.join(DIR_QML, "reglas_con_funciones.qml"),
                u"dato": dato, u"salida": _salida(u"fun_%s.lyr" % formato)})])
        capas = (_json_estricto(out, fallos) or {}).get("capas") or []
        _igual(fallos, [(c["nombre"], c["ok"]) for c in capas],
               [(u"Minusculas", True), (u"Area", False), (u"Regex", False),
                (u"Ilike", False), (u"Variable", False), (u"Literal", True),
                (u"Resto", False)], formato)
        for c in capas:
            if not c["ok"] and (c.get("tipo_error") != u"SimbologiaNoSoportada"
                                or u"000358" in c["error"]):
                fallos.append(u"%s %s: %r" % (formato, c["nombre"], c))
    rc, out, err = _lanzar([
        os.path.join(DIR_QML, "poligono_simple.qml"), SHP_POLIGONOS,
        _salida(u"coalesce.lyr"), u"--defquery", u"coalesce(\"TIPO\",'') = 'A'"])
    c = ((_json_estricto(out, fallos) or {}).get("capas") or [{}])[0]
    if c.get("ok") or c.get("tipo_error") != u"SimbologiaNoSoportada" or \
            u"no acepta el filtro" not in (c.get("error") or u"") or \
            u"coalesce(" not in c["error"]:
        fallos.append(u"filtro que el shapefile no admite: %r" % c)


def caso_menores_r23(fallos):
    """(R-23) Errores de arcpy sin mojibake, nombre en un .qml por reglas sin
    etiqueta, --mxd con una salida que no es .mxd y args-json con BOM."""
    shp = os.path.join(DIR_QML, "poligono_simple.qml")
    rc, out, err = _lanzar([shp, os.path.join(DIR_DATOS, u"Vías.shp"),
                            _salida(u"r23.lyr")])
    error = (((_json_estricto(out, fallos) or {}).get("capas") or [{}])[0]
             .get("error") or u"")
    if u"Vías.shp" not in error or u"Ã" in error:
        fallos.append(u"error de arcpy con mojibake: %s" % error)

    args = _escribir_args("args_r23.json", {
        u"qml": os.path.join(DIR_QML, "reglas_sin_etiqueta.qml"),
        u"dato": SHP_POLIGONOS, u"salida": _salida(u"r23.lyr"),
        u"nombre": u"Zonas"})
    con_bom = b"\xef\xbb\xbf" + open(args, "rb").read()
    open(args, "wb").write(con_bom)
    rc, out, err = _lanzar([u"--args-json", args])
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, [(c.get("nombre"), os.path.basename(c.get("salida") or u""))
                    for c in datos.get("capas") or []],
           [(u"Zonas", u"r23_Zonas.lyr"), (u"Tipo B", u"r23_Tipo_B.lyr")],
           u"reglas sin etiqueta, args con BOM (%s)" % datos.get("error"))

    carpeta = os.path.join(DIR_OUT, u"r23")
    for salida in (os.path.join(carpeta, u"sin_extension"),
                   os.path.join(carpeta, u"otra.lyr")):
        rc, out, err = _lanzar([u"--mxd", QGZ_MAYUSCULAS, salida])
        datos = _json_estricto(out, fallos) or {}
        if rc != 2 or u".mxd" not in (datos.get("error") or u"") \
                or os.path.basename(salida) not in datos["error"]:
            fallos.append(u"salida no .mxd: %s %s" % (rc, datos.get("error")))
    _igual(fallos, os.path.isdir(carpeta), False,
           u"no convierte nada antes de mirar la salida")


def caso_reglas_no_pisa(fallos):
    """(R-22) Con `sobrescribir: false`, un estilo por reglas no pisa los
    `X_<regla>.lyr` que ya existen: los lista y no convierte nada. El dialogo
    de QGIS solo pregunta por `X.lyr`, que no es ninguno de ellos."""
    base = _salida(u"pisa.lyr")
    previo = _salida(u"pisa_Resto.lyr")
    open(previo, "wb").write(b"del usuario")
    args = {u"qml": os.path.join(DIR_QML, "reglas_con_desmarcada.qml"),
            u"dato": SHP_LINEAS, u"salida": base, u"sobrescribir": False}
    rc, out, err = _lanzar([u"--args-json",
                            _escribir_args("args_pisa.json", args)])
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, (rc, datos.get("tipo_error"), datos.get("existentes"),
                    datos.get("capas")),
           (1, u"SalidaExiste", [previo], []), u"sin permiso para pisar")
    _igual(fallos, (open(previo, "rb").read(),
                    os.path.exists(_salida(u"pisa_Rios.lyr"))),
           (b"del usuario", False), u"no se toca nada")
    args[u"sobrescribir"] = True
    rc, out, err = _lanzar([u"--args-json",
                            _escribir_args("args_pisa.json", args)])
    datos = _json_estricto(out, fallos) or {}
    _igual(fallos, (rc, datos.get("ok"), len(datos.get("capas") or [])),
           (0, True, 2), u"con permiso")
    _igual(fallos, lyr_dump.dump_lyr(previo).get("nombre"), u"Resto",
           u"sustituido")


def _main_en_proceso(argv):
    """emisor._main en ESTE proceso, con el stdout capturado."""
    import StringIO
    import emisor
    antes, sys.stdout = sys.stdout, StringIO.StringIO()
    try:
        rc = emisor._main(argv)
        return rc, sys.stdout.getvalue()
    finally:
        sys.stdout = antes


def caso_version_arcgis(fallos):
    """Solo ArcMap 10.5 (decision del 2026-12-13): sin su clave de registro, o
    con el Python de otra version, el JSON lo dice. Hasta la v0.6.0 era un
    `[Error 2]` sin version. No hay 10.8 donde medir: se simula."""
    import emisor
    args = [os.path.join(DIR_QML, "poligono_simple.qml"), SHP_POLIGONOS,
            _salida(u"version.lyr")]
    casos = ((u"sin ArcGIS 10.5", "_VERSION_ARCGIS", u"10.4"),
             (u"Python de otra version", "_PREFIJO_PYTHON",
              u"C:\\Python27\\ArcGIS10.8"))
    for que, atributo, valor in casos:
        original = getattr(emisor, atributo)
        setattr(emisor, atributo, valor)
        try:
            rc, out = _main_en_proceso(args)
        finally:
            setattr(emisor, atributo, original)
        datos = _json_estricto(out, fallos) or {}
        _igual(fallos, (rc, datos.get("ok"), datos.get("tipo_error")),
               (1, False, u"VersionNoSoportada"), que)
        if u"ArcGIS Desktop" not in (datos.get("error") or u""):
            fallos.append(u"%s: mensaje poco claro: %r" % (que, datos))
    rc, out = _main_en_proceso(args)
    _igual(fallos, (rc, (_json_estricto(out, fallos) or {}).get("ok")),
           (0, True), u"con la 10.5, como siempre")


def caso_parser_sin_arcobjects(fallos):
    """(8) Lo que se puede comprobar sin ArcObjects: campos unicode, mensajes
    neutros y resolucion de rutas multicapa."""
    _igual(fallos, parser_qgis._campo(u'"Año"'), u"Año", u"campo con enye/tilde")
    _igual(fallos, parser_qgis._campo(u"Señal_2"), u"Señal_2", u"campo unicode")
    try:
        parser_qgis._campo(u'"a" || "b"', u"renderer graduado")
        fallos.append(u"una expresion deberia rechazarse")
    except parser_qgis.SimbologiaNoSoportada as e:
        texto = unicode(e)
        if u"graduado" not in texto:
            fallos.append(u"el mensaje no nombra el renderer real: %s" % texto)
        if u"categorizado" in texto:
            fallos.append(u"el mensaje sigue diciendo 'categorizado': %s" % texto)

    _igual(fallos,
           parser_qgis.ruta_dataset(u"C:\\x\\y.gpkg", layername=u"zonas"),
           u"C:\\x\\y.gpkg\\main.zonas", u"ruta de capa de GeoPackage")
    try:
        parser_qgis.ruta_dataset(u"C:\\x\\y.gpkg")
        fallos.append(u"un .gpkg sin layername deberia rechazarse")
    except parser_qgis.SimbologiaNoSoportada as e:
        if u"GeoPackage" not in unicode(e):
            fallos.append(u"mensaje poco claro para el .gpkg: %s" % unicode(e))

    ruta, defquery = parser_qgis._partir_datasource(
        u"C:\\x\\y.gpkg|layername=zonas|subset=\"TIPO\" = 'A'")
    _igual(fallos, ruta, u"C:\\x\\y.gpkg\\main.zonas", u"ruta del datasource")
    _igual(fallos, defquery, u"\"TIPO\" = 'A'", u"subset del datasource")

    # Un `|` DENTRO del subset no puede truncar la def-query (2026-09-21).
    ruta, defquery = parser_qgis._partir_datasource(
        u"C:\\x\\y.shp|subset=\"A\" = 'x|y'")
    _igual(fallos, ruta, u"C:\\x\\y.shp", u"ruta con un | en el subset")
    _igual(fallos, defquery, u"\"A\" = 'x|y'", u"subset con | en un literal")
    ruta, defquery = parser_qgis._partir_datasource(
        u"C:\\x\\y.shp|subset=\"A\" || \"B\" = 'z'")
    _igual(fallos, defquery, u"\"A\" || \"B\" = 'z'",
           u"subset con el concatenador ||")

    # Un token que no conocemos se avisa, no se tira en silencio.
    avisos = []
    parser_qgis._partir_datasource(u"C:\\x\\y.shp|raro=1", avisos)
    if not any(u"raro=1" in a for a in avisos):
        fallos.append(u"un token desconocido del datasource no avisa: %s"
                      % avisos)

    # layername con PUNTO: arcpy no lo abre; el error tiene que decir por que
    # y no dejar que arcpy culpe al dataset (medido el 2026-09-21).
    try:
        parser_qgis.ruta_dataset(u"C:\\x\\y.gpkg", layername=u"tabla_12.1")
        fallos.append(u"un layername con punto deberia rechazarse")
    except parser_qgis.SimbologiaNoSoportada as e:
        texto = unicode(e)
        if u"PUNTO" not in texto or u"tabla_12.1" not in texto:
            fallos.append(u"el mensaje no explica el punto: %s" % texto)

    _igual(fallos, parser_qgis.combinar_defquery(u"a", u"b"), u"(a) AND (b)",
           u"combinacion de def-queries")
    _igual(fallos, parser_qgis.combinar_defquery(u"a", None), u"a",
           u"def-query solo externa")
    _igual(fallos, parser_qgis.combinar_defquery(None, None), None,
           u"sin def-query")


CASOS = [
    ("defquery_args_json", caso_defquery_args_json),
    ("defquery_posicional", caso_defquery_posicional),
    ("opacidad_capa", caso_opacidad_capa),
    ("opacidad_simbolo", caso_opacidad_simbolo),
    ("relleno_puntos", caso_relleno_puntos),
    ("tramas_densas", caso_tramas_densas),
    ("tilde_posicional", caso_tilde_posicional),
    ("tilde_args_json", caso_tilde_args_json),
    ("raster_alfa0", caso_raster_alfa0),
    ("regla_desmarcada", caso_regla_desmarcada),
    ("dash_dot", caso_dash_dot),
    ("geopackage", caso_geopackage),
    ("angulo_escalas", caso_angulo_escalas),
    ("marcador_glifo", caso_marcador_glifo),
    ("hexagono_equilatero", caso_hexagono_equilatero),
    ("categoria_oculta", caso_categoria_oculta),
    ("categoria_oculta_con_resto", caso_categoria_oculta_con_resto),
    ("regla_desmarcada_simbolo_raro", caso_regla_desmarcada_simbolo_raro),
    ("raster_cortes_aux_gdal", caso_raster_cortes_aux_gdal),
    ("raster_cortes_bajo_minimo", caso_raster_cortes_bajo_minimo),
    ("raster_banda2", caso_raster_banda2),
    ("raster_estirados", caso_raster_estirados),
    ("etiquetas", caso_etiquetas),
    ("etiquetas_degradan", caso_etiquetas_degradan),
    ("lyr_dump_lineas", caso_lyr_dump_lineas),
    ("else_dos_campos", caso_else_dos_campos),
    ("else_nulos", caso_else_nulos),
    ("alfa_cero", caso_alfa_cero),
    ("multicapa_linea_marcador", caso_multicapa_linea_marcador),
    ("raster_rgb", caso_raster_rgb),
    ("raster_gris", caso_raster_gris),
    ("categoria_resto_nula", caso_categoria_resto_nula),
    ("categorizado_multicampo", caso_categorizado_multicampo),
    ("categorizado_decimales", caso_categorizado_decimales),
    ("batch_sintetico", caso_batch_sintetico),
    ("batch_remap", caso_batch_remap),
    ("nombres_mayusculas", caso_nombres_mayusculas),
    ("batch_wms", caso_batch_wms),
    ("wms_tilde", caso_wms_tilde),
    ("xyz_que_es_wmts", caso_xyz_que_es_wmts),
    ("modo_mxd", caso_modo_mxd),
    ("mxd_regla_fallida", caso_mxd_regla_fallida),
    ("mxd_agrupar_wms", caso_mxd_agrupar_wms),
    ("mxd_agrupar_wms_casos", caso_mxd_agrupar_wms_casos),
    ("args_json_plugin", caso_args_json_plugin),
    ("raster_rgb_transparente", caso_raster_rgb_transparente),
    ("marcador_cruz", caso_marcador_cruz),
    ("ancho_cero", caso_ancho_cero),
    ("graduado", caso_graduado),
    ("postgis_sin_contrasena", caso_postgis_sin_contrasena),
    ("mxd_fallos_json", caso_mxd_fallos_json),
    ("mxd_plantilla_con_capas", caso_mxd_plantilla_con_capas),
    ("niveles_simbolo", caso_niveles_simbolo),
    ("extremos_uniones", caso_extremos_uniones),
    ("raster_ajuste_color", caso_raster_ajuste_color),
    ("mxd_verificacion_fallida", caso_mxd_verificacion_fallida),
    ("reglas_con_funciones", caso_reglas_con_funciones),
    ("menores_r23", caso_menores_r23),
    ("reglas_no_pisa", caso_reglas_no_pisa),
    ("version_arcgis", caso_version_arcgis),
    ("parser_sin_arcobjects", caso_parser_sin_arcobjects),
]


def main(argv):
    # Salidas limpias: ningun caso puede pasar con un fichero de otra pasada.
    if os.path.isdir(DIR_OUT):
        import shutil
        shutil.rmtree(unicode(DIR_OUT))  # unicode: hay nombres con Ω
    os.makedirs(DIR_OUT)
    casos = CASOS
    if argv:
        casos = [c for c in CASOS if c[0] in argv]
        if not casos:
            print("ningun caso coincide con: %s" % ", ".join(argv))
            return 2
    _preparar_datos()

    malos = []
    for nombre, funcion in casos:
        fallos = []
        try:
            funcion(fallos)
        except Exception as e:
            fallos.append(u"excepcion: %r" % (e,))
        estado = "PASS" if not fallos else "FAIL"
        print("%-5s %s" % (estado, nombre))
        for f in fallos:
            print(("      " + f).encode("utf-8"))
        if fallos:
            malos.append(nombre)

    print("")
    print("TOTAL: %d/%d PASS" % (len(casos) - len(malos), len(casos)))
    return 0 if not malos else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
