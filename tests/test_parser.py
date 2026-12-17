# -*- coding: utf-8 -*-
"""Tests del PARSER (XML de QGIS -> modelo intermedio) que no necesitan ArcGIS.

`run_regresion_qml.py` prueba la cadena entera hasta el .lyr, pero exige
ArcGIS 10.5 (ArcObjects). Este fichero cubre la mitad que es Python puro y
por eso corre tambien en el CI de GitHub, en Linux: si un cambio rompe la
lectura del XML de QGIS, salta aqui aunque nadie tenga ArcGIS a mano.

Python 2.7, como el emisor (el CI comprueba aparte que el parser importa en py3):

    python2 tests/test_parser.py

Todos los fixtures los escribio QGIS 3.44.12 (`tests/generar_fixtures_qgis.py`):
uno hecho a mano solo probaria lo que suponemos que escribe QGIS.
"""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "src"))

import parser_qgis  # noqa: E402
from modelo import (SimboloMarcador, SimboloMarcadorCaracter,  # noqa: E402
                    SimboloMultiCapa, SimboloRelleno, SimboloRellenoMarcadores,
                    SimboloImagen, SimboloMultiCapaLinea, SimboloMultiCapaMarcador,
                    RendererValoresUnicos, SimbologiaNoSoportada)

DIR_QML = os.path.join(RAIZ, "tests", "fixtures", "qml")
QGZ_BATCH = os.path.join(RAIZ, "tests", "fixtures", "batch_sintetico.qgz")
QGZ_REMAP = os.path.join(RAIZ, "tests", "fixtures", "batch_remap.qgz")
QGZ_WMS = os.path.join(RAIZ, "tests", "fixtures", "batch_wms.qgz")
QGZ_XYZ = os.path.join(RAIZ, "tests", "fixtures", "xyz_wmts.qgz")
MM2PT = 2.834645669


def _qml(nombre):
    return parser_qgis.parse_qml(os.path.join(DIR_QML, nombre))


def _igual(fallos, obtenido, esperado, que):
    if obtenido != esperado:
        fallos.append(u"%s: esperado %r, obtenido %r" % (que, esperado, obtenido))


def _cerca(fallos, obtenido, esperado, que, tol=1e-3):
    if obtenido is None or abs(obtenido - esperado) > tol:
        fallos.append(u"%s: esperado ~%r, obtenido %r" % (que, esperado, obtenido))


def test_regla_desmarcada(fallos):
    """QGIS 3.44.12: la regla con checkstate="0" no sale ni entra en el ELSE."""
    capas = _qml("reglas_con_desmarcada.qml")
    _igual(fallos, [c.nombre for c in capas], [u"Rios", u"Resto"], u"reglas")
    _igual(fallos, capas[1].defquery,
           u'NOT ("TIPO" = \'rio\') OR "TIPO" IS NULL', u"def-query del ELSE")


def test_regla_desmarcada_simbolo_raro(fallos):
    """QGIS 3.44.12: un simbolo no soportado en una regla desmarcada no tumba
    la capa (antes saltaba SimbologiaNoSoportada por un MarkerLine)."""
    capas = _qml("reglas_desmarcada_simbolo_raro.qml")
    _igual(fallos, [c.nombre for c in capas], [u"Rios", u"Resto"], u"reglas")


def test_opacidad(fallos):
    """QGIS 3.44.12: <layerOpacity> se lee tambien por el camino .qml."""
    _igual(fallos, _qml("poligono_opacidad_50.qml")[0].opacidad, 0.5,
           u"opacidad de capa")


def test_opacidad_simbolo(fallos):
    """QGIS 3.44.12: la opacidad de SIMBOLO igual en todas las clases pasa a
    la de capa (multiplicada por la que hubiera); distinta, se avisa."""
    capa = _qml("opacidad_simbolo_unico.qml")[0]
    _cerca(fallos, capa.opacidad, 0.2, u"0,4 de simbolo x 0,5 de capa")
    if not any(u"transparencia de CAPA (80%)" in a for a in capa.avisos):
        fallos.append(u"no avisa de la conversion: %r" % capa.avisos)

    capa = _qml("opacidad_categorias_igual.qml")[0]
    _cerca(fallos, capa.opacidad, 0.5, u"categorias las dos a 0,5")

    capa = _qml("opacidad_categorias_mixta.qml")[0]
    _igual(fallos, capa.opacidad, 1.0, u"opacidades distintas: capa opaca")
    if not any(u"opacidades distintas" in a and u"'Tipo A' 0.4" in a
               for a in capa.avisos):
        fallos.append(u"no avisa de las opacidades distintas: %r"
                      % capa.avisos)
    # La redaccion vieja se leia como falsa (2026-09-21): que no vuelva.
    for nombre in ("opacidad_simbolo_unico.qml", "opacidad_categorias_mixta.qml"):
        if any(u"lo pinta opaco" in a for a in _qml(nombre)[0].avisos):
            fallos.append(u"%s: vuelve la redaccion vieja del aviso" % nombre)


def _rejillas(simbolo):
    capas = simbolo.capas if isinstance(simbolo, SimboloMultiCapa) else [simbolo]
    return sorted((round(c.sep_x_pt, 3), round(c.sep_y_pt, 3),
                   round(c.desfase_x_pt, 3), round(c.desfase_y_pt, 3))
                  for c in capas if isinstance(c, SimboloRellenoMarcadores))


def test_relleno_puntos(fallos):
    """QGIS 3.44.12: PointPatternFill -> 2 rejillas con las filas desplazadas
    y 4 con filas y columnas; el borde (SimpleLine) sigue en el multicapa."""
    capa = _qml("relleno_puntos.qml")[0]
    por_valor = dict((c.valor, c.simbolo) for c in capa.renderer.clases)
    d, m = 2.4 * MM2PT, 1.2 * MM2PT
    _igual(fallos, _rejillas(por_valor[u"A"]),
           sorted([(round(d, 3), round(2 * d, 3), 0.0, 0.0),
                   (round(d, 3), round(2 * d, 3), round(m, 3), round(d, 3))]),
           u"A: filas desplazadas media separacion")
    capas_a = por_valor[u"A"].capas
    if not isinstance(capas_a[-1], SimboloRelleno) or \
            capas_a[-1].contorno.style != u"solid":
        fallos.append(u"A: el borde de encima deberia ser el ultimo: %r"
                      % capas_a)
    marcador = capas_a[0].marcador
    _cerca(fallos, marcador.size_pt, 1.2 * MM2PT, u"tamanyo del marcador")
    _igual(fallos, marcador.rgb, (51, 160, 44), u"color del marcador")

    disp_x, disp_y = 3 * MM2PT, 1.2 * MM2PT
    esperadas = sorted(
        (round(2 * d, 3), round(2 * d, 3),
         round((a * d + b * disp_x) % (2 * d), 3),
         round((b * d + a * disp_y) % (2 * d), 3))
        for a in (0, 1) for b in (0, 1))
    _igual(fallos, _rejillas(por_valor[u"B"]), esperadas,
           u"B: filas y columnas desplazadas")
    for texto in (u"4 rejillas", u"offset 5.4"):
        if not any(texto in a for a in capa.avisos):
            fallos.append(u"falta el aviso '%s': %r" % (texto, capa.avisos))


def _pixeles_bmp_1bit(datos):
    """BMP de 1 bit -> filas de 0/1 (de arriba abajo)."""
    import struct
    inicio = struct.unpack("<I", datos[10:14])[0]
    ancho, alto = struct.unpack("<ii", datos[18:26])
    por_fila = ((ancho + 31) // 32) * 4
    filas = []
    for y in range(alto):
        crudo = datos[inicio + y * por_fila:inicio + (y + 1) * por_fila]
        bits = u"".join(u"{0:08b}".format(ord(b) if isinstance(b, str) else b)
                        for b in crudo)
        filas.append([int(c) for c in bits[:ancho]])
    return list(reversed(filas))


def test_tramas_densas(fallos):
    """QGIS 3.44.12: `denseN` -> relleno de imagen (BMP de 1 bit con el patron
    de Qt) del color del relleno; la cobertura de cada nivel es la de Qt."""
    capa = _qml("tramas_densas.qml")[0]
    por_valor = dict((c.valor, c.simbolo) for c in capa.renderer.clases)
    a = por_valor[u"A"]
    if not isinstance(a, SimboloImagen):
        fallos.append(u"dense5 deberia ser SimboloImagen: %r" % a)
    else:
        _igual(fallos, (a.formato, a.color, a.contorno.style, a.contorno.rgb),
               (u"bmp", (31, 120, 180), u"solid", (31, 120, 180)),
               u"dense5 con su borde")
        pix = _pixeles_bmp_1bit(a.imagen_bytes)
        _igual(fallos, (len(pix), len(pix[0])), (32, 32), u"tesela 32x32")
        _cerca(fallos, sum(map(sum, pix)) / 1024.0, 0.375, u"cobertura dense5")
    b = por_valor[u"B"]
    _igual(fallos, [type(c).__name__ for c in getattr(b, "capas", [])],
           [u"SimboloImagen", u"SimboloRelleno"], u"dense1 bajo un borde")
    # Cobertura de Qt para cada nivel (medida en QGIS a 96 y 300 dpi).
    for n, cob in ((1, 0.9375), (2, 0.875), (3, 0.625), (4, 0.5), (5, 0.375),
                   (6, 0.125), (7, 0.0625)):
        pix = _pixeles_bmp_1bit(parser_qgis._bmp_trama_densa("dense%d" % n))
        _cerca(fallos, sum(map(sum, pix)) / 1024.0, cob,
               u"cobertura de dense%d" % n)
    if not any(u"misma cobertura" in a for a in capa.avisos):
        fallos.append(u"falta el aviso de la trama: %r" % capa.avisos)


def test_angulo_escalas(fallos):
    """QGIS 3.44.12: el modelo guarda el angulo de QGIS (horario); el cambio
    de sentido lo hace el emisor, no el parser."""
    capa = _qml("punto_angulo_escalas.qml")[0]
    _igual(fallos, capa.escala_min, 50000.0, u"escala minima")
    _igual(fallos, capa.escala_max, 1000.0, u"escala maxima")
    simbolo = capa.renderer.simbolo
    if not isinstance(simbolo, SimboloMarcador):
        fallos.append(u"se esperaba SimboloMarcador: %r" % simbolo)
        return
    _igual(fallos, simbolo.angulo, 45.0, u"angulo")
    _igual(fallos, simbolo.forma, u"cuadrado", u"forma")


def test_marcador_glifo(fallos):
    """QGIS 3.44.12: triangulo y estrella -> glifo de ESRI Default Marker."""
    capa = _qml("puntos_triangulo_estrella.qml")[0]
    if not isinstance(capa.renderer, RendererValoresUnicos):
        fallos.append(u"se esperaba categorizado: %r" % capa.renderer)
        return
    por_valor = dict((c.valor, c.simbolo) for c in capa.renderer.clases)
    tri, est = por_valor.get(u"hito"), por_valor.get(u"vertice")
    for s, que in ((tri, u"triangulo"), (est, u"estrella")):
        if not isinstance(s, SimboloMarcadorCaracter):
            fallos.append(u"%s: se esperaba SimboloMarcadorCaracter, es %r"
                          % (que, s))
            return
    _igual(fallos, tri.char_relleno, 35, u"glifo del triangulo")
    _cerca(fallos, tri.size_pt, 4 * MM2PT / 0.615, u"tamanyo de fuente")
    _cerca(fallos, tri.contorno_pt, 0.4 * MM2PT, u"grosor del borde")
    _igual(fallos, tri.contorno_rgb, (0, 0, 0), u"color del borde")
    _igual(fallos, tri.angulo, 30.0, u"angulo")
    _igual(fallos, est.char_relleno, 94, u"glifo de la estrella")
    _igual(fallos, est.contorno_rgb, None, u"estrella sin borde")
    if not any(u"ESRI Default Marker" in a for a in capa.avisos):
        fallos.append(u"falta el aviso del glifo: %r" % capa.avisos)


def test_hexagono_equilatero(fallos):
    """QGIS 3.44.12: el hexagono lleva +30 grados (QGIS lo dibuja con un
    vertice arriba, el glifo 37 con un lado) y el equilatero su propio factor
    de tamanyo. Ambos medidos por render el 2026-09-24."""
    capa = _qml("puntos_hexagono_equilatero.qml")[0]
    por_valor = dict((c.valor, c.simbolo) for c in capa.renderer.clases)
    hexa, equi = por_valor.get(u"hito"), por_valor.get(u"vertice")
    _igual(fallos, getattr(hexa, "char_relleno", None), 37, u"glifo hexagono")
    _igual(fallos, getattr(hexa, "angulo", None), 30.0, u"giro del hexagono")
    _igual(fallos, getattr(equi, "char_relleno", None), 35, u"glifo equilatero")
    _cerca(fallos, getattr(equi, "size_pt", None), 5 * MM2PT / 0.714,
           u"tamanyo de fuente del equilatero")


def test_categoria_oculta_no_soportada(fallos):
    """QGIS 3.44.12: una categoria oculta con un simbolo sin equivalente
    (arrow) no tumba la capa: su simbolo ni se parsea."""
    try:
        capa = _qml("categoria_oculta_no_soportada.qml")[0]
    except SimbologiaNoSoportada as e:
        fallos.append(u"la categoria oculta tumba la capa: %s" % unicode(e))
        return
    _igual(fallos, [c.valor for c in capa.renderer.clases], [u"hito"],
           u"categorias emitidas")


def test_avisos_por_regla(fallos):
    """QGIS 3.44.12: el aviso del simbolo de una regla (la estrella por
    glifo) va solo en el .lyr de esa regla, no en los de las demas."""
    capas = dict((c.nombre, c) for c in _qml("reglas_avisos_por_regla.qml"))
    _igual(fallos, sorted(capas), [u"Hitos", u"Resto"], u"reglas")
    glifo = lambda c: any(u"ESRI Default Marker" in a for a in c.avisos)
    if u"Resto" in capas and not glifo(capas[u"Resto"]):
        fallos.append(u"'Resto' (estrella) deberia avisar del glifo")
    if u"Hitos" in capas and glifo(capas[u"Hitos"]):
        fallos.append(u"'Hitos' (circulo) hereda el aviso de la estrella: %r"
                      % capas[u"Hitos"].avisos)


def test_forma_sin_equivalente(fallos):
    """Una forma sin SimpleMarker ni glifo (arrow) se rechaza con mensaje."""
    import xml.etree.ElementTree as ET
    symbol = ET.fromstring(
        '<symbol type="marker" name="0" alpha="1"><layer class="SimpleMarker" '
        'enabled="1"><Option type="Map">'
        '<Option type="QString" name="name" value="arrow"/>'
        '<Option type="QString" name="color" value="255,0,0,255"/>'
        '<Option type="QString" name="outline_style" value="no"/>'
        '</Option></layer></symbol>')
    try:
        parser_qgis._simbolo_desde_symbol(symbol, [])
        fallos.append(u"arrow deberia rechazarse")
    except SimbologiaNoSoportada as e:
        if u"arrow" not in unicode(e):
            fallos.append(u"el mensaje no nombra la forma: %s" % unicode(e))


def test_batch_qgz(fallos):
    """QGIS 3.44.12: las 5 capas del .qgz sintetico, sin tocar ningun dato."""
    raiz = parser_qgis._raiz_qgs(QGZ_BATCH)
    resultado = {}
    for ml in raiz.iter("maplayer"):
        nombre = ml.findtext("layername")
        try:
            resultado[nombre] = parser_qgis.parse_maplayer(ml)
        except SimbologiaNoSoportada as e:
            resultado[nombre] = e
    _igual(fallos, sorted(resultado), [u"Hitos flecha", u"Paleta",
                                       u"Solo rios", u"Zonas GPKG",
                                       u"Zonas por tipo"], u"capas del .qgz")
    if not isinstance(resultado.get(u"Hitos flecha"), SimbologiaNoSoportada):
        fallos.append(u"'Hitos flecha' deberia fallar: %r"
                      % resultado.get(u"Hitos flecha"))
    # Sin esto, una capa que revienta se saltaba sus comprobaciones y el test
    # pasaba (medido en la revision del 2026-12-09).
    rotas = [n for n in (u"Solo rios", u"Zonas GPKG", u"Zonas por tipo",
                         u"Paleta") if not isinstance(resultado.get(n), list)]
    if rotas:
        fallos.append(u"capas que deberian convertir: %r"
                      % [(n, resultado.get(n)) for n in rotas])
        return
    rios = resultado[u"Solo rios"]
    _igual(fallos, rios[0].defquery, u"\"TIPO\" = 'rio'",
           u"def-query por |subset=")
    _igual(fallos, rios[0].datasource.replace(u"\\", u"/"),
           u"../../tmp/regresion_qml/lineas.shp", u"ruta relativa")
    gpkg = resultado[u"Zonas GPKG"]
    if not gpkg[0].datasource.endswith(u"zonas.gpkg\\main.zonas"):
        fallos.append(u"GeoPackage mal resuelto: %s" % gpkg[0].datasource)
    _igual(fallos, resultado[u"Zonas por tipo"][0].opacidad, 0.5,
           u"opacidad de 'Zonas por tipo'")


def test_datasource_y_campos(fallos):
    """Resolucion de rutas multicapa y nombres de campo unicode."""
    _igual(fallos, parser_qgis._campo(u'"Año"'), u"Año", u"campo con enye")
    ruta, defquery = parser_qgis._partir_datasource(
        u"C:\\x\\y.gpkg|layername=zonas|subset=\"TIPO\" = 'A'")
    _igual(fallos, ruta, u"C:\\x\\y.gpkg\\main.zonas", u"ruta de GeoPackage")
    _igual(fallos, defquery, u"\"TIPO\" = 'A'", u"subset")
    ruta, defquery = parser_qgis._partir_datasource(
        u"C:\\x\\y.shp|subset=\"A\" = 'x|y'")
    _igual(fallos, defquery, u"\"A\" = 'x|y'", u"| dentro de un literal")


def test_categoria_resto_nula(fallos):
    """QGIS 3.44.12: la categoria NULL es "todos los demas" -> simbolo por
    defecto, no una clase "<Null>"."""
    rend = _qml("categoria_resto_nula.qml")[0].renderer
    _igual(fallos, [c.valor for c in rend.clases], [u"A"], u"clases")
    _igual(fallos, rend.default_label, u"Todos los demas valores",
           u"etiqueta del simbolo por defecto")
    if rend.default_simbolo is None:
        fallos.append(u"sin simbolo por defecto")


def test_categorizado_multicampo(fallos):
    """QGIS 3.44.12: concat(coalesce(G,''), ', ', coalesce(R,'')) -> 2 campos
    con separador, y variantes de nulo para las categorias con un vacio."""
    capa = _qml("categorizado_multicampo.qml")[0]
    rend = capa.renderer
    _igual(fallos, rend.campos, [u"G", u"R"], u"campos")
    _igual(fallos, rend.separador, u", ", u"separador")
    _igual(fallos, dict((c.valor, sorted(c.variantes)) for c in rend.clases),
           {u"1, Forestal MUP": [], u"1, ": [u"1,  ", u"1, <Null>"],
            u", Rural": [u" , Rural", u"<Null>, Rural"]}, u"variantes")
    _igual(fallos, rend.default_label, u"Todos los demas valores", u"resto")
    if not any(u"valores unicos de 2 campos" in a for a in capa.avisos):
        fallos.append(u"no avisa de la traduccion: %s" % capa.avisos)

    # Con || sin coalesce el nulo anula el valor: sin variantes.
    rend = _qml("categorizado_multicampo_barras.qml")[0].renderer
    _igual(fallos, rend.campos, [u"G", u"R"], u"campos con ||")
    _igual(fallos, [c.variantes for c in rend.clases], [[], []],
           u"sin variantes con ||")


def test_expresion_multicampo(fallos):
    """Patrones que se traducen y los que siguen siendo una expresion."""
    f = parser_qgis._expresion_multicampo
    _igual(fallos, f(u'concat("A", \' - \', "B", \' - \', "C")'),
           ([u"A", u"B", u"C"], u" - ", [True, True, True]), u"concat de 3")
    _igual(fallos, f(u"coalesce(\"A\",'') || '/' || B"),
           ([u"A", u"B"], u"/", [True, False]), u"|| con un coalesce")
    _igual(fallos, f(u"CONCAT(\"A\", 'it''s', \"B\")"),
           ([u"A", u"B"], u"it's", [True, True]), u"comilla escapada")
    for no in (u'"A"',                                       # un solo campo
               u'concat("A", \', \', "B", \', \', "C", \', \', "D")',  # 4
               u'concat("A", \', \', "B", \' - \', "C")',    # separadores distintos
               u'concat("A", "B")',                          # sin separador
               u'concat("A", \'\', "B")',                    # separador vacio
               u'concat(upper("A"), \', \', "B")',           # funcion
               u'concat(coalesce("A", \'x\'), \', \', "B")',  # coalesce a otra cosa
               u'"A" + \', \' + "B"'):                       # otro operador
        if f(no) is not None:
            fallos.append(u"deberia seguir siendo expresion: %s -> %r"
                          % (no, f(no)))


def test_wms(fallos):
    """QGIS 3.44.12 (fixture contra el WMS local): url, layers= en orden,
    opacidad del rasterrenderer; el WMTS con su capa y su matriz. XYZ se
    rechaza diciendo por que."""
    capas = dict((ml.findtext("layername"), parser_qgis.parse_maplayer(ml)[0])
                 for ml in parser_qgis._raiz_qgs(QGZ_WMS).iter("maplayer")
                 if ml.findtext("layername"))
    dos = capas[u"WMS dos hojas"]
    _igual(fallos, dos.servicio.capas, [u"parcelas", u"textos"], u"layers=")
    _igual(fallos, dos.servicio.url, u"http://127.0.0.1:8765/wms", u"url")
    _igual(fallos, dos.opacidad, 0.7, u"opacidad")
    _igual(fallos, dos.renderer, None, u"sin renderer")

    import xml.etree.ElementTree as ET

    def _capa(datasource):
        ml = ET.Element("maplayer")
        ET.SubElement(ml, "layername").text = u"x"
        ET.SubElement(ml, "provider").text = u"wms"
        ET.SubElement(ml, "datasource").text = datasource
        return ml
    # Datasource literal del WMTS del IGN en un proyecto real (2026-09-25).
    wmts = (u"contextualWMSLegend=0&crs=EPSG:25830&dpiMode=7&featureCount=10&"
            u"format=image/png&layers=MTN&styles=default&tileMatrixSet="
            u"EPSG:25830&url=http://www.ign.es/wmts/mapa-raster")
    ign = parser_qgis.parse_maplayer(_capa(wmts))[0].servicio
    _igual(fallos, (type(ign).__name__, ign.url, ign.capa, ign.matriz,
                    ign.estilo, ign.formato),
           (u"ServicioWMTS", u"http://www.ign.es/wmts/mapa-raster", u"MTN",
            u"EPSG:25830", u"default", u"image/png"), u"WMTS del IGN")
    mapa = capas[u"WMTS mapa"].servicio
    _igual(fallos, (mapa.capa, mapa.matriz), (u"mapa", u"EPSG:25830"),
           u"WMTS del fixture")
    try:
        parser_qgis.parse_maplayer(_capa(
            u"type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png"))
        fallos.append(u"un XYZ deberia rechazarse")
    except SimbologiaNoSoportada as e:
        if u"XYZ" not in unicode(e):
            fallos.append(u"mensaje del XYZ: %s" % e)
    # Estilo no vacio: se avisa.
    capa = parser_qgis.parse_maplayer(_capa(
        u"format=image/png&layers=a&styles=raro&url=http://x/wms"))[0]
    if not any(u"raro" in a for a in capa.avisos):
        fallos.append(u"no avisa del estilo WMS: %s" % capa.avisos)


def test_xyz_que_es_wmts(fallos):
    """QGIS 3.44.12: un XYZ cuya URL es un GetTile de WMTS (forma KVP) sale
    como capa WMTS; uno REST o uno puro se siguen rechazando, el REST con la
    pista de cargarlo en QGIS como WMTS."""
    capas = {}
    for ml in parser_qgis._raiz_qgs(QGZ_XYZ).iter("maplayer"):
        try:
            capas[ml.findtext("layername")] = parser_qgis.parse_maplayer(ml)[0]
        except SimbologiaNoSoportada as e:
            capas[ml.findtext("layername")] = unicode(e)
    s = getattr(capas.get(u"XYZ que es WMTS"), "servicio", None)
    _igual(fallos, (type(s).__name__, getattr(s, "url", None),
                    getattr(s, "capa", None), getattr(s, "matriz", None),
                    getattr(s, "estilo", None), getattr(s, "formato", None)),
           (u"ServicioWMTS", u"http://127.0.0.1:8765/wmts", u"mapa",
            u"EPSG:25830", u"default", u"image/png"), u"GetTile KVP como XYZ")
    rest = capas.get(u"WMTS REST como XYZ")
    if not isinstance(rest, unicode) or u"forma REST" not in rest:
        fallos.append(u"el REST deberia rechazarse con la pista: %r" % rest)
    osm = capas.get(u"OSM")
    if not isinstance(osm, unicode) or u"REST" in osm:
        fallos.append(u"OSM deberia rechazarse sin la pista: %r" % osm)

    # El PNOA del IGN cargado como XYZ: origen literal escrito por QGIS
    # 3.44.12 (2026-10-10). Convertido, el WMTS conecta en ArcMap 10.5. Que
    # pinta queda para el QA a mano: un export standalone de arcpy no dibuja
    # ningun WMTS, tampoco el del IGN de la v0.2.0 (control del mismo dia).
    import xml.etree.ElementTree as ET
    ml = ET.Element("maplayer")
    ET.SubElement(ml, "layername").text = u"PNOA"
    ET.SubElement(ml, "provider").text = u"wms"
    ET.SubElement(ml, "datasource").text = (
        u"type=xyz&url=https://www.ign.es/wmts/pnoa-ma%3Frequest%3DGetTile%26"
        u"service%3DWMTS%26VERSION%3D1.0.0%26Layer%3DOI.OrthoimageCoverage%26"
        u"Style%3Ddefault%26Format%3Dimage/jpeg%26TileMatrixSet%3D"
        u"GoogleMapsCompatible%26TileMatrix%3D%7Bz%7D%26TileRow%3D%7By%7D%26"
        u"TileCol%3D%7Bx%7D&zmax=19&zmin=0")
    s = parser_qgis.parse_maplayer(ml)[0].servicio
    _igual(fallos, (s.url, s.capa, s.matriz, s.estilo, s.formato),
           (u"https://www.ign.es/wmts/pnoa-ma", u"OI.OrthoimageCoverage",
            u"GoogleMapsCompatible", u"default", u"image/jpeg"),
           u"PNOA del IGN como XYZ")


def test_etiquetas(fallos):
    """QGIS 3.44.12: etiqueta simple, por concatenacion y no traducible."""
    e = _qml("etiquetas_simples.qml")[0].etiquetado
    _igual(fallos, (e.expresion, e.fuente, e.tamano_pt, e.color, e.negrita,
                    e.cursiva), (u"[TIPO]", u"Arial", 10.0, (18, 52, 86), True,
                                 True), u"etiqueta simple")
    _cerca(fallos, e.halo[0], MM2PT, u"halo de 1 mm en puntos")
    _igual(fallos, e.halo[1], (255, 255, 0), u"color del halo")
    # En el XML van al reves que en la API: scaleMax es el limite ALEJADO.
    _igual(fallos, (e.escala_min, e.escala_max), (50000.0, 1000.0), u"escalas")

    capa = _qml("etiquetas_expresion.qml")[0]
    _igual(fallos, capa.etiquetado.expresion, u'[G] & " - " & [R]',
           u"concatenacion a VBScript")
    _cerca(fallos, capa.etiquetado.tamano_pt, 3 * MM2PT, u"tamano de 3 mm")
    if not any(u"||" in a for a in capa.avisos):
        fallos.append(u"no avisa del || con nulos: %s" % capa.avisos)

    capa = _qml("etiquetas_no_traducible.qml")[0]
    _igual(fallos, capa.etiquetado, None, u"upper() no se traduce")
    if not any(u"upper" in a for a in capa.avisos):
        fallos.append(u"no avisa de la expresion: %s" % capa.avisos)


def test_raster_rgb(fallos):
    """QGIS 3.44.12: multibandcolor -> bandas, realce y tramos por banda."""
    r = _qml("raster_rgb_sin_realce.qml")[0].renderer
    _igual(fallos, (r.bandas, r.alfa, r.estirado), ((1, 2, 3), None, None),
           u"RGB sin realce")
    r = _qml("raster_rgb_estirado.qml")[0].renderer
    _igual(fallos, (r.bandas, r.estirado),
           ((3, 2, 1), [(0.0, 200.0), (10.0, 220.0), (20.0, 240.0)]),
           u"RGB estirado con bandas cambiadas")
    try:
        _qml("raster_rgb_mixto.qml")
        fallos.append(u"realces mezclados deberian rechazarse")
    except SimbologiaNoSoportada as e:
        if u"distintos por banda" not in unicode(e):
            fallos.append(u"mensaje de realces mezclados: %s" % e)


def test_remap(fallos):
    """Reglas de --remap: prefijo con frontera de separador y sin mayusculas."""
    regla = parser_qgis.parse_remap(u"Z:=L:\\Mi unidad\\Carto\\")
    _igual(fallos, regla, (u"Z:", u"L:\\Mi unidad\\Carto"), u"regla")
    _igual(fallos, parser_qgis.parse_remap(u"z:/=L:/Carto"),
           (u"z:", u"L:\\Carto"), u"regla con barras de QGIS")
    _igual(fallos, parser_qgis.remapear(u"Z:\\LiDAR\\a.tif", [regla]),
           (u"L:\\Mi unidad\\Carto\\LiDAR\\a.tif", regla), u"ruta remapeada")
    _igual(fallos, parser_qgis.remapear(u"z:/LiDAR/a.tif", [regla])[0],
           u"L:\\Mi unidad\\Carto\\LiDAR\\a.tif", u"minusculas y barras /")
    otra = parser_qgis.parse_remap(u"C:\\datos=D:\\datos")
    _igual(fallos, parser_qgis.remapear(u"C:\\datos_viejos\\x.shp", [otra]),
           (u"C:\\datos_viejos\\x.shp", None), u"prefijo sin frontera")
    _igual(fallos, parser_qgis.remapear(u"X:\\a.shp", [regla, otra]),
           (u"X:\\a.shp", None), u"ninguna regla casa")
    for mala in (u"Z:", u"=L:\\x", u"Z:="):
        try:
            parser_qgis.parse_remap(mala)
            fallos.append(u"regla mal formada aceptada: %r" % mala)
        except ValueError:
            pass
    capas = parser_qgis._raiz_qgs(QGZ_REMAP).iter("maplayer")
    fuentes = sorted(parser_qgis.parse_maplayer(ml)[0].datasource
                     for ml in capas)
    _igual(fallos, fuentes, [u"Q:/paleta.tif", u"Q:/poligonos.shp",
                             u"Q:/zonas.gpkg\\main.zonas"],
           u"datasources del fixture de --remap")


def _simbolo(capa):
    return capa.renderer.simbolo


def test_else_dos_campos(fallos):
    """QGIS 3.44.12: dos reglas sobre campos distintos. El ELSE es una
    conjuncion por regla, cada una con el IS NULL de SUS campos; con la
    formula de la v0.4.0 una entidad podia caer en una regla y en el ELSE."""
    capas = _qml("reglas_else_dos_campos.qml")
    _igual(fallos, [c.nombre for c in capas], [u"G uno", u"Rural", u"Resto"],
           u"reglas")
    _igual(fallos, capas[2].defquery,
           u'(NOT ("G" = \'1\') OR "G" IS NULL) AND '
           u'(NOT ("R" = \'Rural\') OR "R" IS NULL)', u"def-query del ELSE")


def test_else_nulos(fallos):
    """QGIS 3.44.15 (R-04, R-05): el ELSE es «ningun filtro es CIERTO»,
    reescrito sin desconocidos. Una regla ya cierta con el nulo no lleva su
    IS NULL; un campo sin comillas si; un OR reparte el IS NULL por campo."""
    for fixture, esperado in (
            ("reglas_else_nulo_en_regla.qml",
             u'(NOT ("G" IS NULL)) AND (NOT ("G" = \'\') OR "G" IS NULL)'),
            ("reglas_else_sin_comillas.qml",
             u'NOT (G = \'1\') OR "G" IS NULL'),
            ("reglas_else_or_dos_campos.qml",
             u'(NOT ("G" = \'9\') OR "G" IS NULL) AND '
             u'(NOT ("R" = \'Rural\') OR "R" IS NULL)')):
        capas = _qml(fixture)
        _igual(fallos, capas[-1].defquery, esperado,
               u"def-query del ELSE de %s" % fixture)
    # Lo que no se sabe analizar: formula de la v0.5.0 y aviso.
    avisos = []
    q = parser_qgis._defquery_else([u'coalesce("A", 0) = 1'], avisos)
    _igual(fallos, q, u'NOT ((coalesce("A", 0) = 1)) OR "A" IS NULL',
           u"respaldo con COALESCE")
    if not any(u"no se puede garantizar" in a for a in avisos):
        fallos.append(u"sin aviso del respaldo: %r" % avisos)
    # Comillas dobles DENTRO de un literal: no son un campo.
    _igual(fallos, parser_qgis._defquery_else([u'"A" = \'di "x"\'']),
           u'NOT ("A" = \'di "x"\') OR "A" IS NULL', u"literal con comillas")


def test_unidad_pixel(fallos):
    """QGIS 3.44.12: tamanyo y borde del marcador en Pixel -> x0,75 pt, con
    aviso. Hasta la v0.4.0 la capa entera fallaba."""
    capa = _qml("unidad_pixel.qml")[0]
    m = _simbolo(capa)
    _cerca(fallos, m.size_pt, 6.0, u"8 px = 6 pt")
    _cerca(fallos, m.contorno_pt, 0.75, u"1 px = 0,75 pt")
    if not any(u"pixeles" in a for a in capa.avisos):
        fallos.append(u"no avisa de la unidad Pixel: %r" % capa.avisos)


def test_relleno_offset(fallos):
    """QGIS 3.44.12: SimpleFill con offset 1,1 mm -> aviso (antes, mudo)."""
    capa = _qml("relleno_offset.qml")[0]
    if not any(u"relleno desplazado" in a for a in capa.avisos):
        fallos.append(u"no avisa del offset del relleno: %r" % capa.avisos)


def test_alfa_cero(fallos):
    """QGIS 3.44.12: un color con alfa 0 es INVISIBLE en QGIS. Hasta la
    v0.4.0 salia opaco y sin aviso en los cinco sitios."""
    s = _simbolo(_qml("alfa0_contorno.qml")[0])
    _igual(fallos, (s.style, s.contorno.style), ("solid", "no"),
           u"contorno alfa 0 -> sin contorno")
    s = _simbolo(_qml("alfa0_trama.qml")[0])
    _igual(fallos, (s.style, s.rgb, s.contorno.style), ("no", None, "solid"),
           u"trama alfa 0 -> hueco con borde")
    s = _simbolo(_qml("alfa0_linea.qml")[0])
    _igual(fallos, s.style, "no", u"linea alfa 0 -> sin linea")
    s = _simbolo(_qml("alfa0_marcador_relleno.qml")[0])
    _igual(fallos, (s.rgb, s.contorno_rgb), (None, (0, 0, 0)),
           u"marcador con relleno alfa 0 -> solo borde")
    s = _simbolo(_qml("alfa0_marcador_entero.qml")[0])
    _igual(fallos, (s.rgb, s.contorno_rgb, s.contorno_pt), (None, None, 0.0),
           u"marcador entero alfa 0 -> invisible")
    capa = _qml("alfa0_tramado.qml")[0]
    s = _simbolo(capa)
    if not isinstance(s, SimboloMultiCapa) or s.capas[0].style != "no":
        fallos.append(u"tramado con raya alfa 0 -> hueco: %r" % (s,))
    if not any(u"raya invisible" in a for a in capa.avisos):
        fallos.append(u"no avisa del tramado invisible: %r" % capa.avisos)


def test_relleno_puntos_marcador_offset(fallos):
    """QGIS 3.44.12: un relleno de puntos con el marcador desplazado sale en
    QGIS recortado (trozos); ArcMap no lo imita: aviso especifico."""
    capa = _qml("relleno_puntos_marcador_offset.qml")[0]
    if not any(u"lo recorta en el borde de su mosaico" in a
               for a in capa.avisos):
        fallos.append(u"sin el aviso del marcador desplazado: %r" % capa.avisos)


def test_raster_gris(fallos):
    """QGIS 3.44.12: singlebandgray -> estirado de dos paradas con el rango
    del contrastEnhancement; WhiteToBlack invierte las paradas; sin realce,
    0-255. Hasta la v0.5.0 se rechazaba."""
    r = _qml("raster_gris.qml")[0].renderer
    _igual(fallos, (r.minimo, r.maximo, [p.rgb for p in r.paradas]),
           (1.5, 45.0, [(0, 0, 0), (255, 255, 255)]), u"negro a blanco")
    r = _qml("raster_gris_inverso.qml")[0].renderer
    _igual(fallos, [p.rgb for p in r.paradas],
           [(255, 255, 255), (0, 0, 0)], u"blanco a negro")
    r = _qml("raster_gris_8bits_sin_realce.qml")[0].renderer
    _igual(fallos, (r.minimo, r.maximo), (0.0, 255.0), u"sin realce: 0-255")


def test_xyz_pnoa_ign(fallos):
    """QGIS 3.44.12: el PNOA del IGN como XYZ sale como WMTS de pnoa-ma con
    el aviso de que ArcMap 10.5 no lo dibuja y la alternativa WMS. Por la
    via del plugin (sin nombre) el aviso dice «la capa», no «'None'»."""
    ruta = os.path.join(RAIZ, "tests", "fixtures", "xyz_pnoa_ign.qgz")
    ml = list(parser_qgis._raiz_qgs(ruta).iter("maplayer"))[0]
    capa = parser_qgis.parse_maplayer(ml)[0]
    _igual(fallos, (capa.servicio.url, capa.servicio.capa),
           (u"https://www.ign.es/wmts/pnoa-ma", u"OI.OrthoimageCoverage"),
           u"WMTS del PNOA")
    if not any(u"NO se dibuja" in a and u"wms-inspire/pnoa-ma" in a
               for a in capa.avisos):
        fallos.append(u"sin el aviso del PNOA: %r" % capa.avisos)
    avisos = []
    parser_qgis.servicio_desde_datasource(ml.findtext("datasource"), None,
                                          avisos)
    if not avisos or not avisos[0].startswith(u"la capa es una capa XYZ"):
        fallos.append(u"aviso sin nombre: %r" % avisos[:1])


def test_multicapa_linea_marcador(fallos):
    """QGIS 3.44.12: linea de dos SimpleLine y marcador de dos SimpleMarker,
    en el orden de dibujo de QGIS (la primera, abajo). Hasta la v0.4.0 se
    rechazaban con `linea con 2 symbol-layers`."""
    s = _simbolo(_qml("linea_multicapa.qml")[0])
    if not isinstance(s, SimboloMultiCapaLinea):
        fallos.append(u"linea: esperado multicapa, obtenido %r" % (s,))
    else:
        _igual(fallos, [(c.rgb, round(c.width_pt, 3)) for c in s.capas],
               [((32, 32, 32), 5.669), ((255, 215, 0), 2.835)],
               u"capas de la linea (ancha oscura abajo)")
    s = _simbolo(_qml("marcador_multicapa.qml")[0])
    if not isinstance(s, SimboloMultiCapaMarcador):
        fallos.append(u"marcador: esperado multicapa, obtenido %r" % (s,))
    else:
        _igual(fallos, [(c.forma, c.rgb) for c in s.capas],
               [("circulo", (228, 26, 28)), ("cuadrado", (255, 255, 255))],
               u"capas del marcador (circulo abajo)")


def test_rgb_transparente(fallos):
    """(R-11) QGIS 3.44.15: RGB con el negro transparente. Hasta la v0.6.0,
    TypeError crudo: la entrada de tres valores no lleva min ni max."""
    capa = _qml("raster_rgb_transparente.qml")[0]
    _igual(fallos, capa.renderer.bandas, (1, 2, 3), u"bandas")
    avisos = [a for a in capa.avisos if u"0, 0, 0" in a]
    _igual(fallos, len(avisos), 1, u"aviso del color oculto (%r)" % capa.avisos)


def test_marcador_cruz(fallos):
    """(R-12) QGIS 3.44.15: cross y cross2 se pintan SOLO con el trazo. El
    contorno de ArcMap engorda la cruz por los dos lados: la mitad del ancho."""
    capa = _qml("marcador_cruz.qml")[0]
    clases = dict((c.valor, c.simbolo) for c in capa.renderer.clases)
    azul = (0, 0, 255)
    cruz, equis = clases[u"hito"], clases[u"vertice"]
    _igual(fallos, (cruz.forma, cruz.rgb, cruz.contorno_rgb),
           ("cruz", azul, azul), u"cruz")
    _cerca(fallos, cruz.contorno_pt, 0.8 * MM2PT / 2, u"medio trazo")
    _igual(fallos, (equis.forma, equis.rgb, equis.contorno_pt),
           ("equis", azul, 0.0), u"equis de trazo 0: 1 px, sin engordar")
    if any(u"SIN borde" in a for a in capa.avisos):
        fallos.append(u"aviso que no aplica a una cruz: %r" % capa.avisos)
    for opciones, que in (({"outline_style": "no"}, u"trazo apagado"),
                          ({"outline_color": "0,0,255,0"}, u"trazo de alfa 0")):
        opts = {"name": "cross", "color": "255,0,0,255", "size": "4",
                "outline_color": "0,0,255,255", "outline_width": "0.4"}
        opts.update(opciones)
        s = parser_qgis._marcador_desde_opts(opts, [])
        _igual(fallos, (s.rgb, s.contorno_rgb), (None, None),
               u"%s: invisible, como en QGIS" % que)


def test_etiquetas_bloqueo_sombra_fondo(fallos):
    """(R-17) QGIS 3.44.15: en modo «Bloqueo» QGIS no pinta la etiqueta, y el
    .lyr tampoco; la sombra y el fondo se pierden y se avisa. Una etiqueta
    normal no lleva ninguno de esos avisos."""
    capa = _qml("etiquetas_bloqueo.qml")[0]
    _igual(fallos, capa.etiquetado, None, u"modo Bloqueo: sin etiquetas")
    if not any(u"Bloqueo" in a for a in capa.avisos):
        fallos.append(u"no avisa del modo Bloqueo: %r" % capa.avisos)
    capa = _qml("etiquetas_sombra_fondo.qml")[0]
    if capa.etiquetado is None:
        fallos.append(u"con sombra y fondo la etiqueta tiene que salir")
    for que in (u"sombra", u"fondo"):
        if not any(que in a for a in capa.avisos):
            fallos.append(u"no avisa de: %s (%r)" % (que, capa.avisos))
    normales = _qml("etiquetas_simples.qml")[0].avisos
    if any(p in a for a in normales
           for p in (u"Bloqueo", u"sombra", u"fondo")):
        fallos.append(u"una etiqueta normal avisa de mas: %r" % normales)


def test_ancho_cero(fallos):
    """(R-13) QGIS 3.44.15: ancho 0 es 1 px. ArcMap no pinta un ancho 0 y
    pinta de 1 px uno minimo."""
    linea = _simbolo(_qml("linea_ancho_cero.qml")[0])
    _igual(fallos, (linea.style, linea.width_pt), ("solid", 0.01), u"linea")
    contorno = _simbolo(_qml("contorno_ancho_cero.qml")[0]).contorno
    _igual(fallos, (contorno.style, contorno.width_pt), ("solid", 0.01),
           u"contorno")


def test_graduado(fallos):
    """QGIS 3.44.15: graduatedSymbol -> cortes, colores y etiquetas."""
    for origen in ("gdb", "shp"):
        r = _qml("graduado_%s.qml" % origen)[0].renderer
        _igual(fallos, (type(r).__name__, r.campo), ("RendererGraduado", u"D"),
               u"renderer")
        _igual(fallos, [(c.inferior, c.superior, c.label, c.simbolo.rgb)
                        for c in r.rangos],
               [(-1.0, 0.5, u"-1 a 0.5", (255, 255, 178)),
                (0.5, 1.5, u"0.5 a 1.5", (253, 141, 60)),
                (1.5, 3.0, u"1.5 a 3", (189, 0, 38))], u"intervalos")


def test_wmts_pnoa_url_qgis(fallos):
    """(R-14) QGIS 3.44.15: el aviso de que ArcMap no dibuja el WMTS pnoa-ma
    salta con la URL que guarda una conexion de QGIS y con http; con otro
    WMTS del IGN, no."""
    ruta = os.path.join(RAIZ, "tests", "fixtures", "wmts_pnoa_url_qgis.qgz")
    avisa = {}
    for ml in parser_qgis._raiz_qgs(ruta).iter("maplayer"):
        if ml.findtext("layername"):
            capa = parser_qgis.parse_maplayer(ml)[0]
            avisa[ml.findtext("layername")] = any(
                u"NO se dibuja" in a for a in capa.avisos)
    _igual(fallos, avisa, {u"PNOA conexion": True, u"PNOA http": True,
                           u"IGN base": False}, u"aviso por capa")


def test_postgis_sin_contrasena(fallos):
    """(R-21) QGIS 3.44.15: una capa PostGIS se rechaza por su proveedor y el
    mensaje no lleva nada de la URI. Y el filtro de credenciales, en las
    formas en que las escriben QGIS y OGR."""
    ruta = os.path.join(RAIZ, "tests", "fixtures", "postgis.qgz")
    ml = [m for m in parser_qgis._raiz_qgs(ruta).iter("maplayer")
          if m.findtext("layername") == u"Montes PostGIS"][0]
    try:
        parser_qgis.parse_maplayer(ml)
        fallos.append(u"una capa PostGIS deberia rechazarse")
    except SimbologiaNoSoportada as e:
        texto = unicode(e)
        if u"postgres" not in texto or u"secreta" in texto \
                or u"prueba" in texto or u"lector" in texto:
            fallos.append(u"mensaje de la capa PostGIS: %s" % texto)
    limpia = getattr(parser_qgis, "sin_credenciales", lambda t: t)
    for texto, esperado in (
            (u"host=h password='a|b\\'c d' key='id'",
             u"host=h password=*** key='id'"),
            (u"PG:host=h password=abc user=u", u"PG:host=h password=*** user=u"),
            (u"password='cortada por un |", u"password=***"),
            (u"url=http://x/wms&password=abc&username=u",
             u"url=http://x/wms&password=***&username=u"),
            (u"http://ana:clave@servidor/wms", u"http://***@servidor/wms"),
            (u"https://t/{z}.png?apikey=abc&x=1",
             u"https://t/{z}.png?apikey=***&x=1"),
            (u"C:\\datos\\password.shp", u"C:\\datos\\password.shp")):
        _igual(fallos, limpia(texto), esperado, u"sin credenciales")


def test_wms_tilde(fallos):
    """(R-15) QGIS 3.44.15: el nombre de una subcapa WMS con tilde. En py2
    `unquote` sobre unicode daba «LÃ\xadmites» y ArcMap no la encontraba."""
    raiz = parser_qgis._raiz_qgs(os.path.join(RAIZ, "tests", "fixtures",
                                              "wms_tilde.qgz"))
    capa = parser_qgis.parse_maplayer(next(raiz.iter("maplayer")))[0]
    _igual(fallos, capa.servicio.capas, [u"L\xedmites"], u"layers=")
    _igual(fallos, dict(parser_qgis._parametros_uri(
        u"a=L%C3%ADm&b=L\xedm&c=L%EDm&d=%41")),
        {u"a": u"L\xedm", u"b": u"L\xedm", u"c": u"L\ufffdm", u"d": u"A"},
        u"con %XX, sin %XX, con un %XX que no es UTF-8 y ASCII")


def test_reglas_con_funciones(fallos):
    """(R-16) QGIS 3.44.15: la regla con algo que arcpy no evalua en ningun
    formato se rechaza diciendo que es, y con ella el ELSE que la niega. Lo
    que va dentro de un literal no cuenta."""
    esperado = {u"Minusculas": None, u"Area": u"$area",
                u"Regex": u"regexp_match()", u"Ilike": u"ILIKE",
                u"Variable": u"@layer_name", u"Literal": None,
                u"Resto": u"'Area'"}
    capas = _qml("reglas_con_funciones.qml")
    _igual(fallos, len(capas), len(esperado), u"reglas")
    for capa in capas:
        trozo = esperado[capa.nombre]
        if (capa.rechazo is None) != (trozo is None) or \
                (trozo or u"") not in (capa.rechazo or u""):
            fallos.append(u"%s: esperado %r, rechazo %r"
                          % (capa.nombre, trozo, capa.rechazo))
    _igual(fallos, [c.rechazo for c in _qml("reglas_funcion_valida.qml")],
           [None, None], u"lower() y su ELSE")
    for filtro, malo in (
            (u"\"N\" ^ 2 > 1", u"^"), (u"\"N\" // 2 = 1", u"//"),
            (u"\"S\" ~ 'a'", u"~"), (u"\"S\" not ilike 'a'", u"ILIKE"),
            (u"Left(\"S\", 2) = 'a'", u"Left()"),
            (u"\"N\" IN (1, 2) AND NOT (\"S\" = 'a')", None),
            (u"CASE WHEN (\"N\") > 4 THEN (1) ELSE (0) END = 1", None),
            (u"COALESCE(\"S\", '') = 'a' OR round(\"N\", 1) / 2 = 1", None)):
        _igual(fallos, parser_qgis._no_evaluable(filtro),
               [malo] if malo else [], filtro)


#: Lo que debe decir el aviso de cada perdida (R-18).
PERDIDAS = {
    "perdidas_vectorial.qml": (
        u"fusion de la capa (Multiplicar)", u"fusion de las entidades (Oscurecer)",
        u"orden de dibujado por campo (TIPO)", u"escala de referencia 1:25000",
        u"efectos de QGIS", u"dropShadow", u"outerGlow", u"diagramas"),
    "marcador_borde_discontinuo.qml": (u"borde 'dash'",),
    "raster_ajuste_rgb.qml": (u"brillo", ),
    "raster_ajuste_saturacion.qml": (u"saturacion",),
    "niveles_simbolo_reglas.qml": (u"niveles de simbolo",),
}


def test_perdidas_avisadas(fallos):
    """(R-18) QGIS 3.44.15: lo que ArcMap no puede reproducir se avisa, y un
    estilo con todo en su valor neutro no se llena de avisos."""
    for nombre, trozos in sorted(PERDIDAS.items()):
        avisos = u" | ".join(a for c in _qml(nombre) for a in c.avisos)
        for trozo in trozos:
            if trozo not in avisos:
                fallos.append(u"%s: ningun aviso dice '%s': %s"
                              % (nombre, trozo, avisos))
    for nombre in ("efecto_neutro.qml", "extremos_redondo.qml",
                   "extremos_plano.qml", "extremos_plano_fino.qml",
                   "extremos_poligono.qml", "niveles_simbolo.qml",
                   "niveles_simbolo_unico.qml", "raster_ajuste_paletted.qml",
                   "raster_ajuste_discreto.qml",
                   "raster_ajuste_interpolado.qml", "raster_ajuste_gris.qml",
                   "linea_dash_dot.qml", "graduado_shp.qml"):
        avisos = [a for c in _qml(nombre) for a in c.avisos]
        if avisos:
            fallos.append(u"%s: no deberia avisar de nada: %s"
                          % (nombre, u" | ".join(avisos)))


def test_niveles_simbolo(fallos):
    """(R-18) Con niveles, cada symbol-layer lleva su puesto en el orden de
    QGIS: primero la pasada, luego la categoria, luego la symbol-layer."""
    capa = _qml("niveles_simbolo.qml")[0]
    _igual(fallos, [[h.nivel for h in c.simbolo.capas]
                    for c in capa.renderer.clases], [[0, 2], [1, 3]],
           u"niveles de B y A (borde, centro)")
    _igual(fallos, capa.niveles, True, u"la capa usa niveles")
    _igual(fallos, _qml("linea_multicapa.qml")[0].niveles, False,
           u"sin symbollevels no hay niveles")


def test_extremos_uniones(fallos):
    """(R-18) Extremo y union, solo si se notan (2 pt) y ArcMap no los pinta
    ya asi: su linea simple es redonda."""
    for nombre, esperado in (("plano", (u"flat", u"miter")),
                             ("redondo", (None, None)),
                             ("plano_fino", (None, None))):
        s = _qml("extremos_%s.qml" % nombre)[0].renderer.simbolo
        _igual(fallos, (s.extremo, s.union), esperado, nombre)
    borde = _qml("extremos_poligono.qml")[0].renderer.simbolo.contorno
    _igual(fallos, borde.union, u"miter", u"borde de poligono")
    # Un borde es cerrado: con la union redonda ya es la linea de ArcMap.
    borde = _qml("extremos_poligono_redondo.qml")[0].renderer.simbolo.contorno
    _igual(fallos, (borde.extremo, borde.union), (None, None),
           u"borde de poligono redondo")


def test_ajuste_color_raster(fallos):
    """(R-18) Brillo, contraste, gamma e invertir pasan a los colores; el de
    NoData, tambien ajustado, viaja aparte. Esperado: render de QGIS."""
    capa = _qml("raster_ajuste_paletted.qml")[0]
    _igual(fallos, [c.simbolo.rgb for c in capa.renderer.clases][:3],
           [(0xff, 0x42, 0x44), (0x5f, 0xa6, 0xe0), (0x75, 0xd7, 0x72)],
           u"paletted con brillo")
    _igual(fallos, capa.renderer.color_nodata, (0xff, 0x28, 0xff), u"NoData")
    capa = _qml("raster_ajuste_discreto.qml")[0]
    _igual(fallos, [c.simbolo.rgb for c in capa.renderer.clases],
           [(0xf9, 0x3c, 0xff), (0x05, 0x27, 0xff), (0x05, 0xff, 0xff)],
           u"discreto con contraste e invertido")
    _igual(fallos, _qml("raster_paleta_alfa0.qml")[0].renderer.color_nodata,
           None, u"sin color de NoData")


TESTS = [(n, f) for n, f in sorted(globals().items())
         if n.startswith("test_") and callable(f)]


def main():
    malos = 0
    for nombre, funcion in TESTS:
        fallos = []
        try:
            funcion(fallos)
        except Exception as e:
            fallos.append(u"excepcion: %r" % (e,))
        print("%-5s %s" % ("PASS" if not fallos else "FAIL", nombre))
        for f in fallos:
            print(("      " + f).encode("utf-8"))
        malos += bool(fallos)
    print("\nTOTAL: %d/%d PASS" % (len(TESTS) - malos, len(TESTS)))
    return 1 if malos else 0


if __name__ == "__main__":
    sys.exit(main())
