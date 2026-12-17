# -*- coding: utf-8 -*-
"""Genera con QGIS DE VERDAD los fixtures que el test lee.

Un fixture escrito a mano prueba el parser contra lo que SUPONEMOS que escribe
QGIS, no contra lo que escribe: si QGIS escribiera otra cosa, el test pasaria
igual sin probar nada. Por eso estos fixtures los escribe PyQGIS
(`saveNamedStyle` y `QgsProject.write`) y se versionan tal cual salen.

Se corre con el Python de QGIS (py3), NO con el py2.7 de ArcGIS:

    & "C:\\Program Files\\QGIS 3.44.12\\bin\\python-qgis-ltr.bat" tests\\generar_fixtures_qgis.py

(el .bat ignora `-c`: hay que pasarle el fichero). Necesita los datos
sinteticos de `tmp/regresion_qml/`, que fabrica con arcpy
`run_regresion_qml.py`: correr ese primero una vez.

Sin argumentos regenera TODOS. Con nombres, solo esos:

    ... generar_fixtures_qgis.py poligono_simple linea_dash_dot

QGIS cambia UUID, fecha y algun color aleatorio en cada pasada: regenerar un
fixture que no se queria tocar ensucia el diff. Nombres validos: las claves de
`GENERADORES` (el nombre del fichero sin extension). `--listar` los muestra.
"""
import os
import sys

from qgis.core import (
    QgsApplication, QgsCategorizedSymbolRenderer, QgsFillSymbol,
    QgsLineSymbol, QgsMarkerLineSymbolLayer, QgsMarkerSymbol,
    QgsPalettedRasterRenderer, QgsProject, QgsRasterLayer,
    QgsRendererCategory, QgsRuleBasedRenderer, QgsSimpleLineSymbolLayer,
    QgsVectorLayer)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR_DATOS = os.path.join(RAIZ, "tmp", "regresion_qml")
DIR_FIX = os.path.join(RAIZ, "tests", "fixtures")


def _vectorial(nombre_fichero, nombre_capa, subset=None):
    ruta = os.path.join(DIR_DATOS, nombre_fichero)
    capa = QgsVectorLayer(ruta, nombre_capa, "ogr")
    if not capa.isValid():
        sys.exit("capa no valida: %s (corre antes run_regresion_qml.py)" % ruta)
    if subset:
        capa.setSubsetString(subset)
    return capa


def _linea(color, estilo="solid", ancho=0.6):
    sl = QgsSimpleLineSymbolLayer(QColor(color), ancho)
    sl.setPenStyle({"solid": Qt.SolidLine, "dash": Qt.DashLine,
                    "dash dot": Qt.DashDotLine}[estilo])
    return QgsLineSymbol([sl])


def _relleno(color, ancho_borde):
    return QgsFillSymbol.createSimple(
        {"color": color, "outline_color": "#000000",
         "outline_width": str(ancho_borde), "style": "solid"})


def qml_poligono_simple():
    """Camino del PLUGIN, caso base: relleno solido sin opacidad de capa.
    Sirve para probar la def-query y los textos con tilde, que NO viajan
    dentro del .qml."""
    capa = _vectorial("poligonos.shp", "Zonas")
    capa.renderer().setSymbol(_relleno("#c81e1e", 0.5))
    _guardar_qml(capa, "poligono_simple.qml")


def qml_poligono_opacidad_50():
    """Opacidad de CAPA al 50%: `<layerOpacity>` cuelga de la raiz <qgis>
    igual que del <maplayer> de un .qgz. Hasta 2026-09-20 `parse_qml` no lo
    leia y la transparencia se perdia entera por la via del plugin."""
    capa = _vectorial("poligonos.shp", "Opaca a medias")
    capa.renderer().setSymbol(_relleno("#1e78c8", 0.26))
    capa.setOpacity(0.5)
    _guardar_qml(capa, "poligono_opacidad_50.qml")


def _con_opacidad(simbolo, opacidad):
    simbolo.setOpacity(opacidad)
    return simbolo


def qml_opacidad_simbolo():
    """Opacidad de SIMBOLO (`alpha` del <symbol>), no de capa. Si es la misma
    en todas las clases se emite como transparencia de capa (multiplicada por
    la de capa que ya hubiera); si difiere, se avisa. Tres casos:

    - simbolo unico a 0,4 con la capa a 0,5 -> transparencia 1 - 0,2 = 80 %
    - categorias A y B las dos a 0,5          -> transparencia 50 %
    - categorias A a 0,4 y B opaca            -> sin transparencia, aviso
    """
    capa = _vectorial("poligonos.shp", "Opacidad de simbolo")
    capa.renderer().setSymbol(_con_opacidad(_relleno("#1e78c8", 0.26), 0.4))
    capa.setOpacity(0.5)
    _guardar_qml(capa, "opacidad_simbolo_unico.qml")

    capa = _vectorial("poligonos.shp", "Opacidad igual")
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("A", _con_opacidad(_relleno("#e41a1c", 0.26), 0.5),
                            "Tipo A"),
        QgsRendererCategory("B", _con_opacidad(_relleno("#377eb8", 0.26), 0.5),
                            "Tipo B")]))
    _guardar_qml(capa, "opacidad_categorias_igual.qml")

    capa = _vectorial("poligonos.shp", "Opacidad mixta")
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("A", _con_opacidad(_relleno("#e41a1c", 0.26), 0.4),
                            "Tipo A"),
        QgsRendererCategory("B", _relleno("#377eb8", 0.26), "Tipo B")]))
    _guardar_qml(capa, "opacidad_categorias_mixta.qml")


def _relleno_puntos(color, tam, dx, dy, disp_x=0.0, disp_y=0.0, off_x=0.0,
                    con_borde=True):
    from qgis.core import QgsPointPatternFillSymbolLayer
    marcador = QgsMarkerSymbol.createSimple(
        {"name": "circle", "color": color, "size": str(tam),
         "outline_color": "#000000", "outline_width": "0.2"})
    ppf = QgsPointPatternFillSymbolLayer()
    ppf.setSubSymbol(marcador)
    ppf.setDistanceX(dx)
    ppf.setDistanceY(dy)
    ppf.setDisplacementX(disp_x)
    ppf.setDisplacementY(disp_y)
    ppf.setOffsetX(off_x)
    capas = [ppf]
    if con_borde:
        capas.append(QgsSimpleLineSymbolLayer(QColor("#33a02c"), 0.26))
    return QgsFillSymbol(capas)


def qml_relleno_puntos():
    """PointPatternFill, imitando los dos casos reales que se perdian:
    A con las filas alternas desplazadas media separacion y borde (un
    SimpleLine detras, como 'Montes'), B con filas Y columnas desplazadas y
    un offset del patron (como 'Red de Corredores')."""
    capa = _vectorial("poligonos.shp", "Relleno de puntos")
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("A", _relleno_puntos(
            "#33a02c", 1.2, 2.4, 2.4, disp_x=1.2), "Filas desplazadas"),
        QgsRendererCategory("B", _relleno_puntos(
            "#1f78b4", 0.6, 2.4, 2.4, disp_x=3, disp_y=1.2, off_x=5.4,
            con_borde=False), "Filas y columnas")]))
    _guardar_qml(capa, "relleno_puntos.qml")


def qml_tramas_densas():
    """Tramas `denseN`, como los casos reales que se perdian: A `dense5` con
    borde del mismo color (Humedales), B `dense1` debajo de un relleno
    transparente con borde (el simbolo de dos capas del DPMT)."""
    from qgis.core import QgsSimpleFillSymbolLayer
    denso5 = QgsFillSymbol.createSimple(
        {"style": "dense5", "color": "#1f78b4", "outline_color": "#1f78b4",
         "outline_width": "0.86"})
    denso1 = QgsSimpleFillSymbolLayer(QColor("#2ca05f"), Qt.Dense1Pattern,
                                      QColor("#1f78b4"), Qt.SolidLine, 0.86)
    borde = QgsSimpleFillSymbolLayer(QColor(31, 120, 180, 0), Qt.SolidPattern,
                                     QColor("#1f78b4"), Qt.SolidLine, 0.66)
    capa = _vectorial("poligonos.shp", "Tramas densas")
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("A", denso5, "Humedal"),
        QgsRendererCategory("B", QgsFillSymbol([denso1, borde]), "DPMT")]))
    _guardar_qml(capa, "tramas_densas.qml")


def qml_linea_dash_dot():
    """Trazo `dash dot`: QGIS escribe el estilo con ESPACIOS. Ancho 0,4 mm
    (1,13 pt), por debajo del umbral en el que ArcMap dibuja el patron
    continuo, para que el test mire el estilo y no el aviso."""
    capa = _vectorial("lineas.shp", "Trazo dash dot")
    capa.renderer().setSymbol(_linea("#0000ff", "dash dot", 0.4))
    _guardar_qml(capa, "linea_dash_dot.qml")


def qml_raster_paleta_alfa0():
    """Raster paletado con una clase de ALFA 0, invisible en QGIS. Hasta
    2026-09-20 salia OPACA y sin aviso; ArcMap la reproduce con simbolo nulo."""
    capa = QgsRasterLayer(os.path.join(DIR_DATOS, "paleta.tif"), "Paleta")
    if not capa.isValid():
        sys.exit("raster no valido (corre antes run_regresion_qml.py)")
    invisible = QColor("#ff0000")
    invisible.setAlpha(0)
    clases = [QgsPalettedRasterRenderer.Class(0, invisible, "cero (invisible)"),
              QgsPalettedRasterRenderer.Class(1, QColor("#00ff00"), "uno"),
              QgsPalettedRasterRenderer.Class(2, QColor("#0000ff"), "dos")]
    capa.setRenderer(QgsPalettedRasterRenderer(capa.dataProvider(), 1, clases))
    _guardar_qml(capa, "raster_paleta_alfa0.qml")


def qml_punto_angulo_escalas():
    """Marcador cuadrado rotado 45 grados + visibilidad por escala de la capa
    (1:1000 acercado, 1:50000 alejado). OJO al probar el giro: un cuadrado a
    45 se ve igual en los dos sentidos; el sentido lo prueban los glifos."""
    capa = _vectorial("puntos.shp", "Hitos rotados")
    capa.renderer().setSymbol(QgsMarkerSymbol.createSimple(
        {"name": "square", "color": "#0078c8", "size": "4",
         "outline_color": "#000000", "outline_width": "0.4", "angle": "45"}))
    capa.setScaleBasedVisibility(True)
    capa.setMinimumScale(50000)
    capa.setMaximumScale(1000)
    _guardar_qml(capa, "punto_angulo_escalas.qml")


def qml_reglas_con_desmarcada():
    """RuleRenderer con una regla DESMARCADA: QGIS no la dibuja, asi que ni
    sale su .lyr ni entra su filtro en el ELSE. El ELSE lleva ademas limites
    de escala, que ArcMap no admite por clase y se ignoran con aviso."""
    capa = _vectorial("lineas.shp", "Red hidrografica")
    raiz = QgsRuleBasedRenderer.Rule(None)
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        _linea("#ff0000", ancho=1), 0, 0, "\"TIPO\" = 'rio'", "Rios"))
    ramblas = QgsRuleBasedRenderer.Rule(
        _linea("#0000ff", ancho=1), 0, 0, "\"TIPO\" = 'rambla'", "Ramblas")
    ramblas.setActive(False)
    raiz.appendChild(ramblas)
    # Rule(simbolo, maximumScale, minimumScale, ...): 1:1000 es el limite
    # acercado y 1:50000 el alejado.
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        _linea("#008000", ancho=1), 1000, 50000, "ELSE", "Resto"))
    capa.setRenderer(QgsRuleBasedRenderer(raiz))
    _guardar_qml(capa, "reglas_con_desmarcada.qml")


def qml_regla_desmarcada_simbolo_raro():
    capa = _vectorial("lineas.shp", "Red hidrografica")
    raiz = QgsRuleBasedRenderer.Rule(None)

    rios = QgsRuleBasedRenderer.Rule(_linea("#ff0000"), 0, 0,
                                     "\"TIPO\" = 'rio'", "Rios")
    raiz.appendChild(rios)

    # Linea con un MarkerLine: el emisor no lo soporta. Pero la regla esta
    # DESMARCADA, asi que QGIS no la dibuja y no debe tumbar la capa.
    raro = QgsLineSymbol([QgsMarkerLineSymbolLayer()])
    ramblas = QgsRuleBasedRenderer.Rule(raro, 0, 0,
                                        "\"TIPO\" = 'rambla'", "Ramblas")
    ramblas.setActive(False)
    raiz.appendChild(ramblas)

    resto = QgsRuleBasedRenderer.Rule(_linea("#008000"), 0, 0, "ELSE", "Resto")
    raiz.appendChild(resto)

    capa.setRenderer(QgsRuleBasedRenderer(raiz))
    salida = os.path.join(DIR_FIX, "qml", "reglas_desmarcada_simbolo_raro.qml")
    msg, ok = capa.saveNamedStyle(salida)
    if not ok:
        sys.exit("saveNamedStyle fallo: %s" % msg)
    print("escrito", salida)


def qml_marcadores_glifo():
    """Formas que ArcMap solo dibuja con glifo: triangulo con borde y
    rotado (un caso real, 2026-08-17) y estrella sin borde."""
    capa = _vectorial("puntos.shp", "Puntos glifo")
    triangulo = QgsMarkerSymbol.createSimple(
        {"name": "triangle", "color": "#ff7f00", "size": "4",
         "outline_color": "#000000", "outline_width": "0.4", "angle": "30"})
    estrella = QgsMarkerSymbol.createSimple(
        {"name": "star", "color": "#377eb8", "size": "5",
         "outline_style": "no"})
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("hito", triangulo, "Hito"),
        QgsRendererCategory("vertice", estrella, "Vertice")]))
    salida = os.path.join(DIR_FIX, "qml", "puntos_triangulo_estrella.qml")
    msg, ok = capa.saveNamedStyle(salida)
    if not ok:
        sys.exit("saveNamedStyle fallo: %s" % msg)
    print("escrito", salida)


def qml_hexagono_equilatero():
    """Glifos con giro extra (hexagono) y factor propio (equilatero)."""
    capa = _vectorial("puntos.shp", "Puntos glifo 2")
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("hito", QgsMarkerSymbol.createSimple(
            {"name": "hexagon", "color": "#4daf4a", "size": "5",
             "outline_style": "no"}), "Hexagono"),
        QgsRendererCategory("vertice", QgsMarkerSymbol.createSimple(
            {"name": "equilateral_triangle", "color": "#984ea3", "size": "5",
             "outline_style": "no"}), "Equilatero")]))
    _guardar_qml(capa, "puntos_hexagono_equilatero.qml")


def qml_categoria_oculta_no_soportada():
    """Categoria OCULTA (render=false) con un simbolo sin equivalente: no
    debe tumbar la capa, igual que una regla desmarcada."""
    capa = _vectorial("puntos.shp", "Puntos con oculta")
    oculta = QgsRendererCategory("vertice", QgsMarkerSymbol.createSimple(
        {"name": "arrow", "color": "#e41a1c", "size": "3"}), "Vertice")
    oculta.setRenderState(False)
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("hito", QgsMarkerSymbol.createSimple(
            {"name": "circle", "color": "#377eb8", "size": "3"}), "Hito"),
        oculta]))
    _guardar_qml(capa, "categoria_oculta_no_soportada.qml")


def qml_categoria_oculta_con_resto():
    """Categoria OCULTA + «todos los demas» (R-03). QGIS no dibuja la oculta;
    hasta la v0.5.1 ArcMap la mandaba al simbolo por defecto y la pintaba.
    Poligonos (A roja, B oculta) y puntos (hito azul, vertice oculto con una
    flecha, sin equivalente: su simbolo no debe parsearse). Imprime si QGIS
    dibuja cada entidad (willRenderFeature)."""
    from qgis.core import QgsRenderContext
    poligonos = _vectorial("poligonos.shp", "Oculta con resto")
    oculta = QgsRendererCategory("B", _relleno("#377eb8", 0.26), "Tipo B")
    oculta.setRenderState(False)
    poligonos.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("A", _relleno("#e41a1c", 0.26), "Tipo A"), oculta,
        QgsRendererCategory(None, _relleno("#999999", 0.26),
                            "Todos los demas valores")]))
    _guardar_qml(poligonos, "categoria_oculta_con_resto.qml")
    puntos = _vectorial("puntos.shp", "Oculta con resto")
    oculta = QgsRendererCategory("vertice", QgsMarkerSymbol.createSimple(
        {"name": "arrow", "color": "#e41a1c", "size": "3"}), "Vertice")
    oculta.setRenderState(False)
    puntos.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("hito", QgsMarkerSymbol.createSimple(
            {"name": "circle", "color": "#377eb8", "size": "3"}), "Hito"),
        oculta,
        QgsRendererCategory(None, QgsMarkerSymbol.createSimple(
            {"name": "circle", "color": "#999999", "size": "3"}), "Resto")]))
    _guardar_qml(puntos, "categoria_oculta_con_resto_puntos.qml")
    for capa in (poligonos, puntos):
        ctx = QgsRenderContext()
        rend = capa.renderer().clone()
        rend.startRender(ctx, capa.fields())
        print("   QGIS dibuja:", [rend.willRenderFeature(f, ctx)
                                  for f in capa.getFeatures()])
        rend.stopRender(ctx)


def qml_reglas_avisos_por_regla():
    """Dos reglas: solo la de la estrella genera aviso (glifo). Ese aviso no
    debe aparecer en el .lyr de la otra regla."""
    capa = _vectorial("puntos.shp", "Puntos por reglas")
    raiz = QgsRuleBasedRenderer.Rule(None)
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        QgsMarkerSymbol.createSimple({"name": "circle", "color": "#377eb8",
                                      "size": "3", "outline_style": "no"}),
        0, 0, "\"TIPO\" = 'hito'", "Hitos"))
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        QgsMarkerSymbol.createSimple({"name": "star", "color": "#e41a1c",
                                      "size": "4", "outline_style": "no"}),
        0, 0, "ELSE", "Resto"))
    capa.setRenderer(QgsRuleBasedRenderer(raiz))
    _guardar_qml(capa, "reglas_avisos_por_regla.qml")


def qml_categoria_resto_nula():
    """Categoria A + la categoria NULL que QGIS usa como "todos los demas
    valores" (QgsRendererCategory con valor nulo). B no tiene categoria: en
    QGIS cae en la NULL, asi que tiene que dibujarse tambien en ArcMap."""
    capa = _vectorial("poligonos.shp", "Resto nulo")
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("A", _relleno("#e41a1c", 0.26), "Tipo A"),
        QgsRendererCategory(None, _relleno("#999999", 0.26),
                            "Todos los demas valores")]))
    _guardar_qml(capa, "categoria_resto_nula.qml")


def _categorizado_nulos(expresion, categorias, nombre_fichero):
    capa = QgsVectorLayer(os.path.join(DIR_DATOS, "nulos.gdb")
                          + "|layername=cuadros", "Nulos", "ogr")
    if not capa.isValid():
        sys.exit("nulos.gdb no valida (corre antes run_regresion_qml.py)")
    capa.setRenderer(QgsCategorizedSymbolRenderer(expresion, [
        QgsRendererCategory(valor, _relleno(color, 0.26), etiqueta)
        for valor, color, etiqueta in categorias]))
    _guardar_qml(capa, nombre_fichero)


def qml_categorizado_multicampo():
    """concat(coalesce(G,''), ', ', coalesce(R,'')): QGIS convierte los nulos
    en '' dentro del valor. Categorias con un componente vacio."""
    _categorizado_nulos(
        "concat(coalesce(\"G\",''), ', ', coalesce(\"R\",''))",
        [("1, Forestal MUP", "#e41a1c", "1, Forestal MUP"),
         ("1, ", "#4daf4a", "Grupo 1 sin red"),
         (", Rural", "#377eb8", "Rural sin grupo"),
         (None, "#999999", "Todos los demas valores")],
        "categorizado_multicampo.qml")


def qml_categorizado_multicampo_barras():
    """"G" || ', ' || "R" sin coalesce: un nulo anula el valor entero y la
    entidad cae en "todos los demas"."""
    _categorizado_nulos(
        "\"G\" || ', ' || \"R\"",
        [("1, Forestal MUP", "#e41a1c", "1, Forestal MUP"),
         ("1, ", "#4daf4a", "Grupo 1 sin red"),
         (None, "#999999", "Todos los demas valores")],
        "categorizado_multicampo_barras.qml")


def qml_raster_cortes():
    """Pseudocolor DISCRETO (clases) sobre un raster flotante, y el .aux.xml
    que GDAL deja al pedir estadisticas aproximadas (sin histograma): la
    combinacion que tumbaba la emision con la pendiente de Majal Blanco."""
    import shutil
    from osgeo import gdal
    from qgis.core import (QgsColorRampShader, QgsRasterShader,
                           QgsSingleBandPseudoColorRenderer)
    ruta = os.path.join(DIR_DATOS, "cortes.tif")
    aux = ruta + ".aux.xml"
    if os.path.exists(aux):
        os.remove(aux)
    capa = QgsRasterLayer(ruta, "Cortes")
    if not capa.isValid():
        sys.exit("cortes.tif no valido (corre antes run_regresion_qml.py)")
    rampa = QgsColorRampShader(0, 45, None, QgsColorRampShader.Discrete)
    rampa.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(10, QColor("#38a800"), "llano"),
        QgsColorRampShader.ColorRampItem(30, QColor("#ffff00"), "medio"),
        QgsColorRampShader.ColorRampItem(float("inf"), QColor("#e60000"),
                                         "fuerte")])
    sombreado = QgsRasterShader()
    sombreado.setRasterShaderFunction(rampa)
    capa.setRenderer(QgsSingleBandPseudoColorRenderer(
        capa.dataProvider(), 1, sombreado))
    _guardar_qml(capa, "raster_cortes.qml")
    del capa
    # El sidecar lo escribe GDAL, no la mano: estadisticas aproximadas, que es
    # lo que deja QGIS (STATISTICS_APPROXIMATE=YES, sin histograma).
    ds = gdal.Open(ruta)
    ds.GetRasterBand(1).ComputeStatistics(True)
    ds = None
    destino = os.path.join(DIR_FIX, "aux_gdal")
    if not os.path.isdir(destino):
        os.makedirs(destino)
    shutil.move(aux, os.path.join(destino, "cortes.tif.aux.xml"))
    print("escrito", os.path.join(destino, "cortes.tif.aux.xml"))


def qml_raster_cortes_bajo_minimo():
    """Pseudocolor DISCRETO con el PRIMER corte (1,0) por debajo del minimo
    del raster (1,5): la clase no tiene celdas. Hasta la v0.5.1 el emisor
    ponia Break[0] = minimo > Break[1] y los cortes no ascendian: una celda
    salia con el color de otra clase (R-10). Imprime el color que QGIS da a
    cada celda (shade), en el orden de las filas del raster."""
    from qgis.core import (QgsColorRampShader, QgsRasterShader,
                           QgsSingleBandPseudoColorRenderer)
    capa = QgsRasterLayer(os.path.join(DIR_DATOS, "cortes.tif"), "Cortes")
    if not capa.isValid():
        sys.exit("cortes.tif no valido (corre antes run_regresion_qml.py)")
    rampa = QgsColorRampShader(0, 45, None, QgsColorRampShader.Discrete)
    rampa.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(1.0, QColor("#0000ff"), "vacia"),
        QgsColorRampShader.ColorRampItem(10, QColor("#38a800"), "llano"),
        QgsColorRampShader.ColorRampItem(30, QColor("#ffff00"), "medio"),
        QgsColorRampShader.ColorRampItem(float("inf"), QColor("#e60000"),
                                         "fuerte")])
    sombreado = QgsRasterShader()
    sombreado.setRasterShaderFunction(rampa)
    capa.setRenderer(QgsSingleBandPseudoColorRenderer(
        capa.dataProvider(), 1, sombreado))
    _guardar_qml(capa, "raster_cortes_bajo_minimo.qml")
    bloque = capa.dataProvider().block(1, capa.extent(), 3, 3)
    for fila in range(3):
        colores = []
        for col in range(3):
            ok, r, g, b, a = rampa.shade(bloque.value(fila, col))
            colores.append("#%02x%02x%02x" % (r, g, b) if ok else None)
        print("   QGIS fila", fila, colores)


def qml_raster_banda2():
    """Los cuatro renderers de UNA banda (paletted, DISCRETE, INTERPOLATED y
    gris) sobre la BANDA 2 de rgb.tif, cuyas bandas tienen valores
    distintos. Hasta la v0.5.1 ArcMap pintaba la banda 1, sin aviso (R-02).
    Imprime el color que QGIS da a cada celda (el bloque ARGB del renderer),
    por filas: es la tabla esperada de la regresion."""
    from qgis.core import (QgsColorRampShader, QgsContrastEnhancement,
                           QgsRasterShader, QgsSingleBandGrayRenderer,
                           QgsSingleBandPseudoColorRenderer)
    ruta = os.path.join(DIR_DATOS, "rgb.tif")

    def capa():
        c = QgsRasterLayer(ruta, "Banda 2")
        if not c.isValid():
            sys.exit("rgb.tif no valido (corre antes run_regresion_qml.py)")
        return c

    def pseudocolor(tipo, items):
        c = capa()
        rampa = QgsColorRampShader(0, 255, None, tipo)
        rampa.setColorRampItemList([
            QgsColorRampShader.ColorRampItem(v, QColor(col), et)
            for v, col, et in items])
        sombreado = QgsRasterShader()
        sombreado.setRasterShaderFunction(rampa)
        r = QgsSingleBandPseudoColorRenderer(c.dataProvider(), 2, sombreado)
        r.setClassificationMin(0)
        r.setClassificationMax(255)
        c.setRenderer(r)
        return c

    paleta = capa()
    paleta.setRenderer(QgsPalettedRasterRenderer(paleta.dataProvider(), 2, [
        QgsPalettedRasterRenderer.Class(v, QColor(col), str(v)) for v, col in
        ((0, "#e41a1c"), (32, "#377eb8"), (64, "#4daf4a"), (128, "#984ea3"),
         (192, "#ff7f00"), (255, "#a65628"))]))
    discreto = pseudocolor(QgsColorRampShader.Discrete, [
        (50, "#38a800", "bajo"), (150, "#ffff00", "medio"),
        (float("inf"), "#e60000", "alto")])
    interpolado = pseudocolor(QgsColorRampShader.Interpolated, [
        (0, "#0000ff", "0"), (255, "#ff0000", "255")])
    gris = capa()
    rg = QgsSingleBandGrayRenderer(gris.dataProvider(), 2)
    realce = QgsContrastEnhancement(gris.dataProvider().dataType(2))
    realce.setContrastEnhancementAlgorithm(
        QgsContrastEnhancement.StretchToMinimumMaximum)
    realce.setMinimumValue(0)
    realce.setMaximumValue(255)
    rg.setContrastEnhancement(realce)
    gris.setRenderer(rg)
    for c, nombre in ((paleta, "paletted"), (discreto, "discreto"),
                      (interpolado, "interpolado"), (gris, "gris")):
        _guardar_qml(c, "raster_banda2_%s.qml" % nombre)
        bloque = c.renderer().block(1, c.extent(), 3, 3)
        print("   QGIS %s:" % nombre, [[
            QColor.fromRgba(bloque.color(f, col)).name()
            for col in range(3)] for f in range(3)])


def qml_raster_estirados():
    """Pseudocolor INTERPOLATED en los dos casos de la revision (R-08, R-09):

    - `raster_estirado_paradas_dentro`: paradas 20 azul, 50 verde, 80 rojo
      con la clasificacion en 0..100 y el raster de 0 a 100. Fuera de las
      paradas QGIS pinta el color del extremo; ArcMap estiraba la rampa
      20..80 sobre 0..100 y corria los colores.
    - `raster_estirado_desigual`: paradas 0 azul, 10 amarillo, 1000 rojo
      sobre un raster de 0 a 1000. El `max(2, ...)` por subtramo ensanchaba
      el tramo fino.

    Imprime el color que QGIS da a cada celda (bloque ARGB del renderer), por
    filas: es la tabla esperada (la revision lo habia deducido, no medido)."""
    from qgis.core import (QgsColorRampShader, QgsRasterShader,
                           QgsSingleBandPseudoColorRenderer)
    for nombre, raster, cmin, cmax, items in (
            ("raster_estirado_paradas_dentro", "estirado.tif", 0, 100,
             [(20, "#0000ff"), (50, "#00ff00"), (80, "#ff0000")]),
            ("raster_estirado_desigual", "estirado_desigual.tif", 0, 1000,
             [(0, "#0000ff"), (10, "#ffff00"), (1000, "#ff0000")])):
        capa = QgsRasterLayer(os.path.join(DIR_DATOS, raster), nombre)
        if not capa.isValid():
            sys.exit("%s no valido (corre antes run_regresion_qml.py)" % raster)
        rampa = QgsColorRampShader(cmin, cmax, None,
                                   QgsColorRampShader.Interpolated)
        rampa.setColorRampItemList([
            QgsColorRampShader.ColorRampItem(v, QColor(c), str(v))
            for v, c in items])
        sombreado = QgsRasterShader()
        sombreado.setRasterShaderFunction(rampa)
        r = QgsSingleBandPseudoColorRenderer(capa.dataProvider(), 1, sombreado)
        r.setClassificationMin(cmin)
        r.setClassificationMax(cmax)
        capa.setRenderer(r)
        _guardar_qml(capa, nombre + ".qml")
        bloque = capa.renderer().block(1, capa.extent(), 3, 3)
        print("   QGIS %s:" % nombre, [[
            QColor.fromRgba(bloque.color(f, col)).name()
            for col in range(3)] for f in range(3)])


def _etiquetar(capa, campo, es_expresion, tamano, unidad, color, negrita=False,
               cursiva=False, halo=None, escalas=None):
    from qgis.core import (Qgis, QgsPalLayerSettings, QgsTextBufferSettings,
                           QgsTextFormat, QgsVectorLayerSimpleLabeling)
    from qgis.PyQt.QtGui import QFont
    ajustes = QgsPalLayerSettings()
    ajustes.fieldName = campo
    ajustes.isExpression = es_expresion
    formato = QgsTextFormat()
    fuente = QFont("Arial")
    fuente.setBold(negrita)
    fuente.setItalic(cursiva)
    formato.setFont(fuente)
    formato.setSize(tamano)
    formato.setSizeUnit(unidad)
    formato.setColor(QColor(color))
    if halo:
        buffer = QgsTextBufferSettings()
        buffer.setEnabled(True)
        buffer.setSize(halo[0])
        buffer.setSizeUnit(Qgis.RenderUnit.Millimeters)
        buffer.setColor(QColor(halo[1]))
        formato.setBuffer(buffer)
    ajustes.setFormat(formato)
    if escalas:
        # API: minimumScale = limite ALEJADO. En el XML sale como scaleMax.
        ajustes.scaleVisibility = True
        ajustes.minimumScale, ajustes.maximumScale = escalas
    capa.setLabeling(QgsVectorLayerSimpleLabeling(ajustes))
    capa.setLabelsEnabled(True)


def qml_etiquetas_simples():
    """Campo, Arial negrita y cursiva de 10 pt, color, halo de 1 mm y escalas."""
    from qgis.core import Qgis
    capa = _vectorial("poligonos.shp", "Etiquetas simples")
    _etiquetar(capa, "TIPO", False, 10, Qgis.RenderUnit.Points, "#123456",
               negrita=True, cursiva=True, halo=(1, "#ffff00"),
               escalas=(50000, 1000))
    _guardar_qml(capa, "etiquetas_simples.qml")


def qml_etiquetas_expresion():
    """Concatenacion con || y tamano en mm (sin halo)."""
    from qgis.core import Qgis
    capa = QgsVectorLayer(os.path.join(DIR_DATOS, "nulos.gdb")
                          + "|layername=cuadros", "Etiquetas expresion", "ogr")
    if not capa.isValid():
        sys.exit("nulos.gdb no valida (corre antes run_regresion_qml.py)")
    _etiquetar(capa, "\"G\" || ' - ' || \"R\"", True, 3,
               Qgis.RenderUnit.Millimeters, "#e41a1c")
    _guardar_qml(capa, "etiquetas_expresion.qml")


def qml_etiquetas_no_traducible():
    """Expresion que ArcMap no sabe evaluar: la capa sale, sin etiquetas."""
    from qgis.core import Qgis
    capa = _vectorial("poligonos.shp", "Etiquetas upper")
    _etiquetar(capa, "upper(\"TIPO\")", True, 10, Qgis.RenderUnit.Points,
               "#000000")
    _guardar_qml(capa, "etiquetas_no_traducible.qml")


def qml_etiquetas_bloqueo_sombra_fondo():
    """(R-17) Modo «Bloqueo» (`drawLabels="0"`: QGIS no pinta la etiqueta, solo
    reserva su sitio) y, en otro estilo, etiqueta con sombra y fondo."""
    from qgis.core import (Qgis, QgsTextBackgroundSettings,
                           QgsTextShadowSettings, QgsVectorLayerSimpleLabeling)
    capa = _vectorial("poligonos.shp", "Etiquetas en bloqueo")
    _etiquetar(capa, "TIPO", False, 10, Qgis.RenderUnit.Points, "#123456")
    ajustes = capa.labeling().settings()
    ajustes.drawLabels = False
    capa.setLabeling(QgsVectorLayerSimpleLabeling(ajustes))
    _guardar_qml(capa, "etiquetas_bloqueo.qml")

    capa = _vectorial("poligonos.shp", "Etiquetas con sombra y fondo")
    _etiquetar(capa, "TIPO", False, 10, Qgis.RenderUnit.Points, "#123456")
    ajustes = capa.labeling().settings()
    formato = ajustes.format()
    sombra = QgsTextShadowSettings()
    sombra.setEnabled(True)
    formato.setShadow(sombra)
    fondo = QgsTextBackgroundSettings()
    fondo.setEnabled(True)
    formato.setBackground(fondo)
    ajustes.setFormat(formato)
    capa.setLabeling(QgsVectorLayerSimpleLabeling(ajustes))
    _guardar_qml(capa, "etiquetas_sombra_fondo.qml")


def _rgb(nombre_fichero, bandas, realces, raster="rgb.tif"):
    """RGB sobre rgb.tif (8 bits) o rgb16.tif (16 bits). `realces`: por
    banda, None (sin realce) o (algoritmo, minimo, maximo)."""
    from qgis.core import QgsContrastEnhancement, QgsMultiBandColorRenderer
    capa = QgsRasterLayer(os.path.join(DIR_DATOS, raster), "RGB")
    if not capa.isValid():
        sys.exit("%s no valido (corre antes run_regresion_qml.py)" % raster)
    render = QgsMultiBandColorRenderer(capa.dataProvider(), *bandas)
    fijar = (render.setRedContrastEnhancement,
             render.setGreenContrastEnhancement,
             render.setBlueContrastEnhancement)
    for fija, banda, realce in zip(fijar, bandas, realces):
        if realce is None:
            continue
        algoritmo, minimo, maximo = realce
        ce = QgsContrastEnhancement(capa.dataProvider().dataType(banda))
        ce.setContrastEnhancementAlgorithm(getattr(
            QgsContrastEnhancement, algoritmo))
        ce.setMinimumValue(minimo)
        ce.setMaximumValue(maximo)
        fija(ce)
    capa.setRenderer(render)
    _guardar_qml(capa, nombre_fichero)


def qml_raster_rgb():
    _rgb("raster_rgb_sin_realce.qml", (1, 2, 3), (None, None, None))
    # Bandas cambiadas (3-2-1) y estirado con minimo/maximo propios por banda.
    _rgb("raster_rgb_estirado.qml", (3, 2, 1), (
        ("StretchToMinimumMaximum", 0, 200),
        ("StretchToMinimumMaximum", 10, 220),
        ("StretchToMinimumMaximum", 20, 240)))
    # Sin realce en una banda y estirado en las otras: no se traduce.
    _rgb("raster_rgb_mixto.qml", (1, 2, 3), (
        None, ("StretchToMinimumMaximum", 10, 220),
        ("StretchToMinimumMaximum", 20, 240)))
    # 16 bits: estirado interior (ArcMap lo reproduce compensando su 5%) y
    # sin realce (el tramo 0-255 no se puede empezar en 0: se avisa).
    _rgb("raster_rgb16_estirado.qml", (1, 2, 3), (
        ("StretchToMinimumMaximum", 30, 200),
        ("StretchToMinimumMaximum", 40, 210),
        ("StretchToMinimumMaximum", 50, 220)), raster="rgb16.tif")
    _rgb("raster_rgb16_sin_realce.qml", (1, 2, 3), (None, None, None),
         raster="rgb16.tif")


def qml_reglas_else_dos_campos():
    """Dos reglas sobre CAMPOS DISTINTOS y un ELSE, sobre la GDB con nulos.
    Una entidad con G nulo que casa con la regla de R no puede caer tambien en
    el ELSE (hasta la v0.4.0 ArcMap la dibujaba dos veces). Imprime la regla
    que QGIS da a cada entidad: es la tabla esperada de la regresion."""
    capa = QgsVectorLayer(os.path.join(DIR_DATOS, "nulos.gdb")
                          + "|layername=cuadros", "Else dos campos", "ogr")
    if not capa.isValid():
        sys.exit("nulos.gdb no valida (corre antes run_regresion_qml.py)")
    raiz = QgsRuleBasedRenderer.Rule(None)
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        _relleno("#e41a1c", 0.26), 0, 0, "\"G\" = '1'", "G uno"))
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        _relleno("#377eb8", 0.26), 0, 0, "\"R\" = 'Rural'", "Rural"))
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        _relleno("#999999", 0.26), 0, 0, "ELSE", "Resto"))
    capa.setRenderer(QgsRuleBasedRenderer(raiz))
    _guardar_qml(capa, "reglas_else_dos_campos.qml")
    # OJO: symbolsForFeature NO aplica la logica del ELSE (lo devuelve en
    # todas las entidades); legendKeysForFeature si, y coincide con el render.
    from qgis.core import QgsRenderContext
    ctx = QgsRenderContext()
    rend = capa.renderer().clone()
    rend.startRender(ctx, capa.fields())
    etiquetas = {i.ruleKey(): i.label() for i in rend.legendSymbolItems()}
    for f in capa.getFeatures():
        print("   QGIS entidad", f.id(), sorted(
            etiquetas[k] for k in rend.legendKeysForFeature(f, ctx)
            if k in etiquetas))
    rend.stopRender(ctx)


PALETA_DECIMALES = ["#e41a1c", "#377eb8", "#4daf4a", "#984ea3", "#ff7f00",
                    "#a65628"]


def qml_categorizado_decimales():
    """Categorizado sobre campos con DECIMALES (Double y Float), en GDB y en
    shapefile, con las categorias que crea «Clasificar» de QGIS (sus valores
    unicos). Hasta la v0.5.1 el emisor pasaba «1.5» a ArcMap, que compone el
    valor con la coma del sistema (es-ES: «1,5») y no casaba: clases
    invisibles. Imprime el color que QGIS da a cada entidad (symbolForFeature):
    es la tabla esperada de la regresion."""
    from qgis.core import QgsRenderContext
    for origen, uri in (
            ("gdb", os.path.join(DIR_DATOS, "decimales.gdb")
             + "|layername=decimales"),
            ("shp", os.path.join(DIR_DATOS, "decimales.shp"))):
        for campo in ("D", "F"):
            capa = QgsVectorLayer(uri, "Decimales %s" % campo, "ogr")
            if not capa.isValid():
                sys.exit("%s no valida (corre antes run_regresion_qml.py)" % uri)
            valores = sorted(capa.uniqueValues(capa.fields().indexOf(campo)))
            capa.setRenderer(QgsCategorizedSymbolRenderer(campo, [
                QgsRendererCategory(v, QgsMarkerSymbol.createSimple(
                    {"name": "circle", "color": PALETA_DECIMALES[i],
                     "size": "3"}), str(v))
                for i, v in enumerate(valores)]))
            nombre = "categorizado_decimales_%s_%s.qml" % (origen, campo)
            _guardar_qml(capa, nombre)
            # Lo que ve el usuario: una capa que CARGA el .qml guardado (los
            # valores ya son el texto del XML, no los double de la sesion).
            capa = QgsVectorLayer(uri, "Decimales %s" % campo, "ogr")
            capa.loadNamedStyle(os.path.join(DIR_FIX, "qml", nombre))
            ctx = QgsRenderContext()
            rend = capa.renderer().clone()
            rend.startRender(ctx, capa.fields())
            colores = []
            for f in capa.getFeatures():
                s = rend.symbolForFeature(f, ctx)
                colores.append(s.color().name() if s else None)
            print("   QGIS %s %s:" % (origen, campo), colores)
            rend.stopRender(ctx)


#: Reglas + ELSE sobre la GDB con nulos (R-04 y R-05): nombre -> filtros.
#: Hasta la v0.5.1 el ELSE llevaba el IS NULL de los campos entre comillas:
#: con una regla ya cierta con el nulo (o un OR entre dos campos) la entidad
#: salia en su regla Y en el ELSE, y con un campo sin comillas los nulos no
#: salian en ningun .lyr.
REGLAS_ELSE_NULOS = {
    "reglas_else_nulo_en_regla": ["\"G\" IS NULL OR \"G\" = ''"],
    "reglas_else_sin_comillas": ["G = '1'"],
    "reglas_else_or_dos_campos": ["\"G\" = '9' OR \"R\" = 'Rural'"],
}


def qml_reglas_else_nulos():
    """Un fixture por defecto de REGLAS_ELSE_NULOS. Imprime la regla que QGIS
    da a cada entidad (legendKeysForFeature): la tabla de la regresion."""
    from qgis.core import QgsRenderContext
    for nombre, filtros in sorted(REGLAS_ELSE_NULOS.items()):
        capa = QgsVectorLayer(os.path.join(DIR_DATOS, "nulos.gdb")
                              + "|layername=cuadros", "Else nulos", "ogr")
        if not capa.isValid():
            sys.exit("nulos.gdb no valida (corre antes run_regresion_qml.py)")
        raiz = QgsRuleBasedRenderer.Rule(None)
        for i, filtro in enumerate(filtros):
            raiz.appendChild(QgsRuleBasedRenderer.Rule(
                _relleno("#e41a1c", 0.26), 0, 0, filtro, "Regla %d" % (i + 1)))
        raiz.appendChild(QgsRuleBasedRenderer.Rule(
            _relleno("#999999", 0.26), 0, 0, "ELSE", "Resto"))
        capa.setRenderer(QgsRuleBasedRenderer(raiz))
        _guardar_qml(capa, nombre + ".qml")
        ctx = QgsRenderContext()
        rend = capa.renderer().clone()
        rend.startRender(ctx, capa.fields())
        etiquetas = {i.ruleKey(): i.label() for i in rend.legendSymbolItems()}
        por_regla = {}
        for f in capa.getFeatures():
            for k in rend.legendKeysForFeature(f, ctx):
                if k in etiquetas:
                    por_regla.setdefault(etiquetas[k], []).append(f.id())
        rend.stopRender(ctx)
        print("   QGIS", nombre, sorted(por_regla.items()))


def qml_unidad_pixel():
    """Marcador con tamanyo y borde en PIXELES (estilos pensados para
    pantalla). Hasta la v0.4.0 la capa entera fallaba por la unidad."""
    capa = _vectorial("puntos.shp", "Pixel")
    capa.renderer().setSymbol(QgsMarkerSymbol.createSimple(
        {"name": "circle", "color": "#0078c8", "size": "8", "size_unit": "Pixel",
         "outline_color": "#000000", "outline_width": "1",
         "outline_width_unit": "Pixel"}))
    _guardar_qml(capa, "unidad_pixel.qml")


def qml_relleno_offset():
    """SimpleFill desplazado (efecto sombra): ArcMap lo dibuja centrado, y
    hasta la v0.4.0 se perdia sin aviso."""
    capa = _vectorial("poligonos.shp", "Relleno desplazado")
    capa.renderer().setSymbol(QgsFillSymbol.createSimple(
        {"color": "#c81e1e", "outline_color": "#000000", "outline_width": "0.26",
         "style": "solid", "offset": "1,1", "offset_unit": "MM"}))
    _guardar_qml(capa, "relleno_offset.qml")


def qml_alfa_cero():
    """Colores vectoriales con ALFA 0 (invisibles en QGIS) en cada sitio donde
    hasta la v0.4.0 salian opacos y sin aviso: contorno de relleno, trama Qt,
    linea, relleno de marcador, marcador entero y raya de un tramado."""
    from qgis.core import QgsLinePatternFillSymbolLayer
    capa = _vectorial("poligonos.shp", "Contorno invisible")
    capa.renderer().setSymbol(QgsFillSymbol.createSimple(
        {"color": "#c81e1e", "outline_color": "0,0,0,0", "outline_width": "0.5",
         "style": "solid"}))
    _guardar_qml(capa, "alfa0_contorno.qml")

    capa = _vectorial("poligonos.shp", "Trama invisible")
    capa.renderer().setSymbol(QgsFillSymbol.createSimple(
        {"color": "200,30,30,0", "outline_color": "#000000",
         "outline_width": "0.5", "style": "b_diagonal"}))
    _guardar_qml(capa, "alfa0_trama.qml")

    capa = _vectorial("lineas.shp", "Linea invisible")
    capa.renderer().setSymbol(_linea(QColor(0, 0, 255, 0), ancho=1))
    _guardar_qml(capa, "alfa0_linea.qml")

    capa = _vectorial("puntos.shp", "Marcador hueco")
    capa.renderer().setSymbol(QgsMarkerSymbol.createSimple(
        {"name": "circle", "color": "0,120,200,0", "size": "4",
         "outline_color": "#000000", "outline_width": "0.4"}))
    _guardar_qml(capa, "alfa0_marcador_relleno.qml")

    capa = _vectorial("puntos.shp", "Marcador invisible")
    capa.renderer().setSymbol(QgsMarkerSymbol.createSimple(
        {"name": "circle", "color": "0,120,200,0", "size": "4",
         "outline_color": "0,0,0,0", "outline_width": "0.4"}))
    _guardar_qml(capa, "alfa0_marcador_entero.qml")

    capa = _vectorial("poligonos.shp", "Tramado invisible")
    lpf = QgsLinePatternFillSymbolLayer()
    lpf.setSubSymbol(_linea(QColor(0, 0, 0, 0), ancho=0.3))
    lpf.setDistance(2)
    lpf.setLineAngle(45)
    capa.renderer().setSymbol(QgsFillSymbol(
        [lpf, QgsSimpleLineSymbolLayer(QColor("#33a02c"), 0.26)]))
    _guardar_qml(capa, "alfa0_tramado.qml")


def qml_multicapa_linea_marcador():
    """Casing de carretera: linea ancha oscura debajo y fina clara encima
    (el caso mas comun de los proyectos reales, rechazado hasta la v0.4.0
    con `linea con 2 symbol-layers`). Y un marcador de dos capas: circulo
    grande rojo debajo y cuadrado pequenyo blanco encima."""
    capa = _vectorial("lineas.shp", "Carretera con casing")
    abajo = QgsSimpleLineSymbolLayer(QColor("#202020"), 2.0)
    arriba = QgsSimpleLineSymbolLayer(QColor("#ffd700"), 1.0)
    capa.renderer().setSymbol(QgsLineSymbol([abajo, arriba]))
    _guardar_qml(capa, "linea_multicapa.qml")

    from qgis.core import QgsSimpleMarkerSymbolLayer, Qgis
    capa = _vectorial("puntos.shp", "Marcador multicapa")
    circulo = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Circle, 6)
    circulo.setColor(QColor("#e41a1c"))
    circulo.setStrokeColor(QColor("#000000"))
    circulo.setStrokeWidth(0.3)
    cuadrado = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Square, 2.5)
    cuadrado.setColor(QColor("#ffffff"))
    cuadrado.setStrokeStyle(Qt.NoPen)
    capa.renderer().setSymbol(QgsMarkerSymbol([circulo, cuadrado]))
    _guardar_qml(capa, "marcador_multicapa.qml")


def qml_relleno_puntos_marcador_offset():
    """Relleno de puntos con el MARCADOR desplazado 7 mm (como la capa real
    «Red de Corredores»): QGIS recorta el marcador en el borde de su mosaico
    y dibuja trozos; ArcMap no puede imitarlo y se avisa."""
    from qgis.core import QgsPointPatternFillSymbolLayer
    capa = _vectorial("poligonos.shp", "Corredores")
    marcador = QgsMarkerSymbol.createSimple(
        {"name": "circle", "color": "#33a02c", "size": "0.6",
         "outline_color": "#33a02c", "outline_width": "0.8", "offset": "7,0"})
    ppf = QgsPointPatternFillSymbolLayer()
    ppf.setSubSymbol(marcador)
    ppf.setDistanceX(2.4)
    ppf.setDistanceY(2.4)
    capa.renderer().setSymbol(QgsFillSymbol([ppf]))
    _guardar_qml(capa, "relleno_puntos_marcador_offset.qml")


def _gris(nombre_fichero, raster, gradiente, algoritmo, minimo=None,
          maximo=None):
    """singlebandgray (banda 1) sobre un raster de tmp/regresion_qml.
    Imprime el gris que QGIS pinta en el centro de cada celda (3x3, render
    a 300 px): es la tabla esperada de la regresion."""
    from qgis.core import (QgsContrastEnhancement, QgsSingleBandGrayRenderer,
                           QgsMapSettings, QgsMapRendererParallelJob,
                           QgsRectangle)
    from qgis.PyQt.QtCore import QSize
    capa = QgsRasterLayer(os.path.join(DIR_DATOS, raster), "Gris")
    if not capa.isValid():
        sys.exit("%s no valido (corre antes run_regresion_qml.py)" % raster)
    render = QgsSingleBandGrayRenderer(capa.dataProvider(), 1)
    render.setGradient(getattr(QgsSingleBandGrayRenderer, gradiente))
    ce = QgsContrastEnhancement(capa.dataProvider().dataType(1))
    ce.setContrastEnhancementAlgorithm(getattr(QgsContrastEnhancement,
                                               algoritmo))
    if minimo is not None:
        ce.setMinimumValue(minimo)
        ce.setMaximumValue(maximo)
    render.setContrastEnhancement(ce)
    capa.setRenderer(render)
    _guardar_qml(capa, nombre_fichero)
    ms = QgsMapSettings()
    ms.setLayers([capa])
    ms.setDestinationCrs(capa.crs())
    ms.setOutputSize(QSize(300, 300))
    ms.setExtent(QgsRectangle(600000, 4200000, 600030, 4200030))
    job = QgsMapRendererParallelJob(ms)
    job.start()
    job.waitForFinished()
    img = job.renderedImage()
    print("   QGIS gris por celda:", [[QColor(img.pixel(50 + 100 * c,
                                                       50 + 100 * f)).red()
                                       for c in range(3)] for f in range(3)])


def qml_raster_gris():
    """singlebandgray, el renderer por defecto de un raster monobanda (MDT,
    pendientes). Flotante con estirado min-max negro->blanco y blanco->negro,
    y 8 bits sin realce."""
    _gris("raster_gris.qml", "cortes.tif", "BlackToWhite",
          "StretchToMinimumMaximum", 1.5, 45.0)
    _gris("raster_gris_inverso.qml", "cortes.tif", "WhiteToBlack",
          "StretchToMinimumMaximum", 1.5, 45.0)
    _gris("raster_gris_8bits_sin_realce.qml", "rgb.tif", "BlackToWhite",
          "NoEnhancement")


def qgz_xyz_pnoa_ign():
    """El PNOA del IGN cargado como XYZ, como circula (GetTile KVP de
    pnoa-ma): ArcMap 10.5 conecta el WMTS pero no lo dibuja (medido el
    2026-11-27), y el conversor tiene que decirlo. XYZ no se conecta al
    crearlo: no hace falta red."""
    proyecto = QgsProject.instance()
    proyecto.clear()
    url = ("https://www.ign.es/wmts/pnoa-ma?request=GetTile%26service=WMTS"
           "%26VERSION=1.0.0%26Layer=OI.OrthoimageCoverage%26Style=default"
           "%26Format=image/jpeg%26TileMatrixSet=GoogleMapsCompatible"
           "%26TileMatrix={z}%26TileRow={y}%26TileCol={x}")
    capa = QgsRasterLayer("type=xyz&url=" + url + "&zmax=20&zmin=0",
                          "PNOA IGN", "wms")
    if not capa.isValid():
        sys.exit("capa XYZ no valida")
    proyecto.addMapLayer(capa)
    salida = os.path.join(DIR_FIX, "xyz_pnoa_ign.qgz")
    if not proyecto.write(salida):
        sys.exit("QgsProject.write fallo: %s" % proyecto.error())
    proyecto.clear()
    print("escrito", salida)


def _guardar_qml(capa, nombre):
    salida = os.path.join(DIR_FIX, "qml", nombre)
    msg, ok = capa.saveNamedStyle(salida)
    if not ok:
        sys.exit("saveNamedStyle fallo: %s" % msg)
    print("escrito", salida)


def qgz_batch_sintetico():
    proyecto = QgsProject.instance()
    proyecto.clear()

    # 1. Poligonos categorizados + opacidad de capa.
    zonas = _vectorial("poligonos.shp", "Zonas por tipo")
    cats = []
    for valor, color in (("A", "#e41a1c"), ("B", "#377eb8")):
        simbolo = QgsFillSymbol.createSimple(
            {"color": color, "outline_color": "#000000",
             "outline_width": "0.26"})
        cats.append(QgsRendererCategory(valor, simbolo, "Tipo %s" % valor))
    zonas.setRenderer(QgsCategorizedSymbolRenderer("TIPO", cats))
    zonas.setOpacity(0.5)

    # 2. Lineas con def-query (viaja en el datasource, `|subset=`).
    rios = _vectorial("lineas.shp", "Solo rios", subset="\"TIPO\" = 'rio'")
    rios.renderer().setSymbol(_linea("#0000ff", "dash"))

    # 3. Puntos con marcador FLECHA: sin equivalente en ArcMap (ni forma
    #    simple ni glifo verificado). Debe fallar ESTA capa y el lote seguir.
    hitos = _vectorial("puntos.shp", "Hitos flecha")
    hitos.renderer().setSymbol(QgsMarkerSymbol.createSimple(
        {"name": "arrow", "color": "#ff7f00", "size": "3"}))

    # 4. Raster paletado.
    paleta = QgsRasterLayer(os.path.join(DIR_DATOS, "paleta.tif"), "Paleta")
    if not paleta.isValid():
        sys.exit("raster no valido (corre antes run_regresion_qml.py)")
    clases = [QgsPalettedRasterRenderer.Class(v, QColor(c), et) for v, c, et in
              ((0, "#ffffcc", "cero"), (1, "#41b6c4", "uno"),
               (2, "#253494", "dos"))]
    paleta.setRenderer(QgsPalettedRasterRenderer(
        paleta.dataProvider(), 1, clases))

    # 5. Capa de GeoPackage (datasource con `|layername=`).
    gpkg = QgsVectorLayer(os.path.join(DIR_DATOS, "zonas.gpkg")
                          + "|layername=zonas", "Zonas GPKG", "ogr")
    if not gpkg.isValid():
        sys.exit("GeoPackage no valido (corre antes run_regresion_qml.py)")

    for capa in (zonas, rios, hitos, paleta, gpkg):
        proyecto.addMapLayer(capa)

    salida = os.path.join(DIR_FIX, "batch_sintetico.qgz")
    # Rutas RELATIVAS (lo normal en QGIS): el batch las resuelve contra la
    # carpeta del .qgz, y asi el fixture vale en cualquier clon del repo.
    proyecto.writeEntryBool("Paths", "/Absolute", False)
    # Sin el usuario del sistema en los metadatos del fixture versionado.
    metadatos = proyecto.metadata()
    metadatos.setAuthor("qml2lyr tests")
    proyecto.setMetadata(metadatos)
    if not proyecto.write(salida):
        sys.exit("QgsProject.write fallo: %s" % proyecto.error())
    print("escrito", salida)


def qgz_nombres_mayusculas():
    """Dos capas que solo difieren en MAYUSCULAS («Rios» y «RIOS»), con
    simbolos distintos. Windows no distingue mayusculas en los nombres de
    fichero: hasta la v0.5.1 el batch daba dos `ok=True` y UN solo .lyr (el
    segundo pisaba al primero), y en --mxd las dos capas apuntaban a el."""
    proyecto = QgsProject.instance()
    proyecto.clear()
    rios = _vectorial("lineas.shp", "Rios")
    rios.renderer().setSymbol(_linea("#0000ff"))
    rios_mayus = _vectorial("lineas.shp", "RIOS")
    rios_mayus.renderer().setSymbol(_linea("#ff0000", "dash"))
    for capa in (rios, rios_mayus):
        proyecto.addMapLayer(capa)
    salida = os.path.join(DIR_FIX, "nombres_mayusculas.qgz")
    proyecto.writeEntryBool("Paths", "/Absolute", False)
    metadatos = proyecto.metadata()
    metadatos.setAuthor("qml2lyr tests")
    proyecto.setMetadata(metadatos)
    if not proyecto.write(salida):
        sys.exit("QgsProject.write fallo: %s" % proyecto.error())
    print("escrito", salida)


#: Unidad que el fixture de --remap tiene escrita y que NO debe existir al
#: correr la regresion (el caso de uso: un proyecto con rutas `Z:` convertido
#: donde esa unidad no esta montada). La regresion la importa de aqui.
UNIDAD_REMAP = "Q:"


def qgz_batch_remap():
    """Proyecto con rutas ABSOLUTAS a una unidad que luego no existe.

    Para que las rutas las escriba QGIS y no una sustitucion de texto, la
    unidad se crea de verdad con `subst` sobre los datos sinteticos mientras
    QGIS carga las capas y guarda, y se quita al terminar."""
    import subprocess
    if os.path.exists(UNIDAD_REMAP + "\\"):
        sys.exit("la unidad %s ya existe: el fixture necesita una libre"
                 % UNIDAD_REMAP)
    subprocess.check_call(["subst", UNIDAD_REMAP, DIR_DATOS])
    try:
        proyecto = QgsProject.instance()
        proyecto.clear()
        zonas = QgsVectorLayer(UNIDAD_REMAP + "/poligonos.shp",
                               "Zonas remap", "ogr")
        cats = [QgsRendererCategory(v, QgsFillSymbol.createSimple(
            {"color": c, "outline_color": "#000000"}), "Tipo %s" % v)
            for v, c in (("A", "#e41a1c"), ("B", "#377eb8"))]
        zonas.setRenderer(QgsCategorizedSymbolRenderer("TIPO", cats))
        paleta = QgsRasterLayer(UNIDAD_REMAP + "/paleta.tif", "Paleta remap")
        clases = [QgsPalettedRasterRenderer.Class(v, QColor(c), et)
                  for v, c, et in ((0, "#ffffcc", "cero"), (1, "#41b6c4", "uno"),
                                   (2, "#253494", "dos"))]
        if paleta.isValid():
            paleta.setRenderer(QgsPalettedRasterRenderer(
                paleta.dataProvider(), 1, clases))
        gpkg = QgsVectorLayer(UNIDAD_REMAP + "/zonas.gpkg|layername=zonas",
                              "GPKG remap", "ogr")
        for capa in (zonas, paleta, gpkg):
            if not capa.isValid():
                sys.exit("capa no valida en %s: %s (corre antes "
                         "run_regresion_qml.py)" % (UNIDAD_REMAP, capa.name()))
            proyecto.addMapLayer(capa)
        proyecto.writeEntryBool("Paths", "/Absolute", True)
        metadatos = proyecto.metadata()
        metadatos.setAuthor("qml2lyr tests")
        proyecto.setMetadata(metadatos)
        salida = os.path.join(DIR_FIX, "batch_remap.qgz")
        if not proyecto.write(salida):
            sys.exit("QgsProject.write fallo: %s" % proyecto.error())
        proyecto.clear()
        print("escrito", salida)
    finally:
        subprocess.call(["subst", UNIDAD_REMAP, "/D"])


def qgz_batch_wms():
    """Capas WMS contra el servidor local de `wms_local.py` (sin red externa):
    QGIS se conecta de verdad y escribe el datasource tal como lo guarda."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wms_local
    servidor = wms_local.arrancar()
    try:
        proyecto = QgsProject.instance()
        proyecto.clear()
        casos = (("WMS dos hojas", ["parcelas", "textos"], 0.7),
                 ("WMS grupo", ["catastro"], 1.0),
                 ("WMS con una que falta", ["masas", "no_existe"], 1.0))
        for nombre, capas, opacidad in casos:
            uri = "crs=EPSG:25830&format=image/png&%s&%s&url=%s" % (
                "&".join("layers=" + c for c in capas),
                "&".join("styles" for _ in capas), wms_local.URL)
            capa = QgsRasterLayer(uri, nombre, "wms")
            if not capa.isValid():
                sys.exit("capa WMS no valida: %s" % capa.error().summary())
            capa.renderer().setOpacity(opacidad)
            proyecto.addMapLayer(capa)
        # WMTS pidiendo la matriz EPSG:25830, que NO es la primera del
        # servicio (ArcObjects se queda con la primera si no se fija).
        wmts = QgsRasterLayer(
            "crs=EPSG:25830&format=image/png&layers=mapa&styles=default&"
            "tileMatrixSet=EPSG:25830&url=" + wms_local.URL_WMTS,
            "WMTS mapa", "wms")
        if not wmts.isValid():
            sys.exit("capa WMTS no valida: %s" % wmts.error().summary())
        proyecto.addMapLayer(wmts)
        metadatos = proyecto.metadata()
        metadatos.setAuthor("qml2lyr tests")
        proyecto.setMetadata(metadatos)
        salida = os.path.join(DIR_FIX, "batch_wms.qgz")
        if not proyecto.write(salida):
            sys.exit("QgsProject.write fallo: %s" % proyecto.error())
        proyecto.clear()
        print("escrito", salida)
    finally:
        servidor.shutdown()


def qml_reglas_con_funciones():
    """Reglas con funciones y operadores de QGIS que arcpy no evalua, junto a
    una que si (`lower`), y un ELSE que las niega (R-16)."""
    for nombre, filtros in (
            ("reglas_con_funciones", [
                ("Minusculas", "lower(\"TIPO\") = 'a'"),
                ("Area", "$area > 100"),
                ("Regex", "regexp_match(\"TIPO\", '^A')"),
                ("Ilike", "\"TIPO\" ILIKE 'a%'"),
                ("Variable", "@layer_name = 'Zonas'"),
                ("Literal", "\"TIPO\" = '$area ILIKE left(x) @y'"),
                ("Resto", "ELSE")]),
            ("reglas_funcion_valida", [
                ("Minusculas", "lower(\"TIPO\") = 'a'"), ("Resto", "ELSE")])):
        capa = _vectorial("poligonos.shp", "Zonas")
        raiz = QgsRuleBasedRenderer.Rule(None)
        for etiqueta, filtro in filtros:
            raiz.appendChild(QgsRuleBasedRenderer.Rule(
                _relleno("#e41a1c", 0.26), 0, 0, filtro, etiqueta))
        capa.setRenderer(QgsRuleBasedRenderer(raiz))
        _guardar_qml(capa, nombre + ".qml")


def qml_reglas_sin_etiqueta():
    """Dos reglas, una SIN etiqueta: su .lyr se llama como la capa. Hasta la
    v0.7.0 salia `<base>_sin_nombre.lyr`, con ese nombre en ArcMap (R-23)."""
    capa = _vectorial("poligonos.shp", "Zonas")
    raiz = QgsRuleBasedRenderer.Rule(None)
    for filtro, etiqueta, color in (("\"TIPO\" = 'A'", "", "#e41a1c"),
                                    ("\"TIPO\" = 'B'", "Tipo B", "#377eb8")):
        raiz.appendChild(QgsRuleBasedRenderer.Rule(
            _relleno(color, 0.26), 0, 0, filtro, etiqueta))
    capa.setRenderer(QgsRuleBasedRenderer(raiz))
    _guardar_qml(capa, "reglas_sin_etiqueta.qml")


def qgz_wms_tilde():
    """Una capa WMS cuyo NOMBRE lleva tilde («Límites»). Hasta la v0.7.0 el
    parser lo leia mal en py2 y el .lyr salia sin ella (R-15)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wms_local
    servidor = wms_local.arrancar()
    try:
        proyecto = QgsProject.instance()
        proyecto.clear()
        capa = QgsRasterLayer(
            "crs=EPSG:25830&format=image/png&layers=L%C3%ADmites&styles&url="
            + wms_local.URL, "WMS con tilde", "wms")
        if not capa.isValid():
            sys.exit("capa WMS no valida: %s" % capa.error().summary())
        proyecto.addMapLayer(capa)
        metadatos = proyecto.metadata()
        metadatos.setAuthor("qml2lyr tests")
        proyecto.setMetadata(metadatos)
        salida = os.path.join(DIR_FIX, "wms_tilde.qgz")
        if not proyecto.write(salida):
            sys.exit("QgsProject.write fallo: %s" % proyecto.error())
        print("escrito", salida, capa.source())
        proyecto.clear()
    finally:
        servidor.shutdown()


def qgz_proyecto_mxd():
    """Proyecto para el modo --mxd: grupos anidados, capas apagadas, una capa
    que no convierte (flecha), un grupo que se queda vacio y un raster RGB.

        x Zonas por tipo
        x Grupo A
            - Solo rios
            - Sub B
                x Paleta
        x Hitos flecha          <- no convierte: se omite
        x Solo fallos           <- su unica capa no convierte: grupo omitido
            x Hitos flecha 2
        - RGB                   <- raster RGB: entra con el render por defecto
    """
    from qgis.core import QgsCoordinateReferenceSystem, QgsReferencedRectangle
    from qgis.core import QgsRectangle
    proyecto = QgsProject.instance()
    proyecto.clear()
    proyecto.setCrs(QgsCoordinateReferenceSystem("EPSG:25830"))
    proyecto.setTitle("Proyecto de prueba del modo MXD")

    zonas = _vectorial("poligonos.shp", "Zonas por tipo")
    zonas.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("A", _relleno("#e41a1c", 0.26), "Tipo A"),
        QgsRendererCategory("B", _relleno("#377eb8", 0.26), "Tipo B")]))
    rios = _vectorial("lineas.shp", "Solo rios", subset="\"TIPO\" = 'rio'")
    rios.renderer().setSymbol(_linea("#0000ff"))
    paleta = QgsRasterLayer(os.path.join(DIR_DATOS, "paleta.tif"), "Paleta")
    paleta.setRenderer(QgsPalettedRasterRenderer(paleta.dataProvider(), 1, [
        QgsPalettedRasterRenderer.Class(v, QColor(c), et) for v, c, et in
        ((0, "#ffffcc", "cero"), (1, "#41b6c4", "uno"), (2, "#253494", "dos"))]))
    flechas = []
    for nombre in ("Hitos flecha", "Hitos flecha 2"):
        hitos = _vectorial("puntos.shp", nombre)
        hitos.renderer().setSymbol(QgsMarkerSymbol.createSimple(
            {"name": "arrow", "color": "#ff7f00", "size": "3"}))
        flechas.append(hitos)
    rgb = QgsRasterLayer(os.path.join(DIR_DATOS, "rgb.tif"), "RGB")
    for capa in [zonas, rios, paleta, rgb] + flechas:
        if not capa.isValid():
            sys.exit("capa no valida: %s (corre antes run_regresion_qml.py)"
                     % capa.name())
        proyecto.addMapLayer(capa, False)

    raiz = proyecto.layerTreeRoot()
    raiz.addLayer(zonas)
    grupo_a = raiz.addGroup("Grupo A")
    grupo_a.addLayer(rios).setItemVisibilityChecked(False)
    sub_b = grupo_a.addGroup("Sub B")
    sub_b.setItemVisibilityChecked(False)
    sub_b.addLayer(paleta)
    raiz.addLayer(flechas[0])
    raiz.addGroup("Solo fallos").addLayer(flechas[1])
    raiz.addLayer(rgb).setItemVisibilityChecked(False)

    proyecto.viewSettings().setDefaultViewExtent(QgsReferencedRectangle(
        QgsRectangle(599900, 4199900, 600500, 4200300), proyecto.crs()))
    proyecto.writeEntryBool("Paths", "/Absolute", False)
    metadatos = proyecto.metadata()
    metadatos.setAuthor("qml2lyr tests")
    proyecto.setMetadata(metadatos)
    salida = os.path.join(DIR_FIX, "proyecto_mxd.qgz")
    if not proyecto.write(salida):
        sys.exit("QgsProject.write fallo: %s" % proyecto.error())
    proyecto.clear()
    print("escrito", salida)


def qgz_mxd_regla_fallida():
    """--mxd con una capa POR REGLAS en la que una regla convierte y la otra
    no (`$area`, funcion de QGIS que ArcMap no evalua). Hasta la v0.5.1 la
    capa entraba en el MXD solo con la primera, `ok=True`, `omitidas: []` y
    sin aviso (R-07)."""
    from qgis.core import QgsCoordinateReferenceSystem
    proyecto = QgsProject.instance()
    proyecto.clear()
    proyecto.setCrs(QgsCoordinateReferenceSystem("EPSG:25830"))
    capa = _vectorial("poligonos.shp", "Zonas por reglas")
    raiz = QgsRuleBasedRenderer.Rule(None)
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        _relleno("#e41a1c", 0.26), 0, 0, "\"TIPO\" = 'A'", "Tipo A"))
    raiz.appendChild(QgsRuleBasedRenderer.Rule(
        _relleno("#377eb8", 0.26), 0, 0, "$area > 100", "Grandes"))
    capa.setRenderer(QgsRuleBasedRenderer(raiz))
    proyecto.addMapLayer(capa)
    proyecto.writeEntryBool("Paths", "/Absolute", False)
    metadatos = proyecto.metadata()
    metadatos.setAuthor("qml2lyr tests")
    proyecto.setMetadata(metadatos)
    salida = os.path.join(DIR_FIX, "mxd_regla_fallida.qgz")
    if not proyecto.write(salida):
        sys.exit("QgsProject.write fallo: %s" % proyecto.error())
    proyecto.clear()
    print("escrito", salida)


def qgz_mxd_wms():
    """Proyecto para --mxd con --agrupar-wms, contra el WMS local:

        x Ortofotos
            x Parcelas          [parcelas]
            - Textos            [textos]
            x Zonas             <- vectorial en medio
            - Masas             [masas]
        x Base
            x Parcelas al 50    [parcelas], opacidad 0,5: no se junta
            - Masas base        [masas]
            - Textos base       [textos]   <- con Masas base: todas apagadas
        - Historico
            x Textos hist       [textos]   <- grupo apagado
    """
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wms_local
    from qgis.core import QgsCoordinateReferenceSystem
    servidor = wms_local.arrancar()
    try:
        proyecto = QgsProject.instance()
        proyecto.clear()
        proyecto.setCrs(QgsCoordinateReferenceSystem("EPSG:25830"))

        def wms(nombre, capa_wms, opacidad=1.0):
            capa = QgsRasterLayer(
                "crs=EPSG:25830&format=image/png&layers=%s&styles&url=%s"
                % (capa_wms, wms_local.URL), nombre, "wms")
            if not capa.isValid():
                sys.exit("capa WMS no valida: %s" % capa.error().summary())
            capa.renderer().setOpacity(opacidad)
            proyecto.addMapLayer(capa, False)
            return capa

        zonas = _vectorial("poligonos.shp", "Zonas")
        zonas.renderer().setSymbol(_relleno("#e41a1c", 0.26))
        proyecto.addMapLayer(zonas, False)
        raiz = proyecto.layerTreeRoot()
        orto = raiz.addGroup("Ortofotos")
        orto.addLayer(wms("Parcelas", "parcelas"))
        orto.addLayer(wms("Textos", "textos")).setItemVisibilityChecked(False)
        orto.addLayer(zonas)
        orto.addLayer(wms("Masas", "masas")).setItemVisibilityChecked(False)
        base = raiz.addGroup("Base")
        base.addLayer(wms("Parcelas al 50", "parcelas", 0.5))
        base.addLayer(wms("Masas base", "masas")).setItemVisibilityChecked(False)
        base.addLayer(wms("Textos base", "textos")).setItemVisibilityChecked(
            False)
        hist = raiz.addGroup("Historico")
        hist.setItemVisibilityChecked(False)
        hist.addLayer(wms("Textos hist", "textos"))

        proyecto.writeEntryBool("Paths", "/Absolute", False)
        metadatos = proyecto.metadata()
        metadatos.setAuthor("qml2lyr tests")
        proyecto.setMetadata(metadatos)
        salida = os.path.join(DIR_FIX, "mxd_wms.qgz")
        if not proyecto.write(salida):
            sys.exit("QgsProject.write fallo: %s" % proyecto.error())
        proyecto.clear()
        print("escrito", salida)
    finally:
        servidor.shutdown()


def qgz_mxd_wms_casos():
    """Dos casos de --agrupar-wms que la revision del PR #8 encontro mal:

    mxd_wms_homonimos.qgz ("grupo"): dos grupos HERMANOS con el mismo nombre,
    cada uno con dos WMS del mismo servicio. Son dos grupos: dos capas
    agrupadas, cada una en el suyo.

        x Ortos
            x Parcelas A   [parcelas]
            x Textos A     [textos]
        x Ortos
            x Parcelas B   [parcelas]
            x Textos B     [textos]

    mxd_wms_apagado.qgz ("proyecto"): el primer WMS del arbol esta en un grupo
    APAGADO y el segundo, del mismo servicio, se ve. La capa agrupada tiene
    que ir donde se ve, no dentro del grupo apagado.

        - Fondo
            x Masas fondo  [masas]
        x Ortos
            x Parcelas     [parcelas]
    """
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wms_local
    from qgis.core import QgsCoordinateReferenceSystem
    servidor = wms_local.arrancar()
    try:
        proyecto = QgsProject.instance()

        def wms(nombre, capa_wms):
            capa = QgsRasterLayer(
                "crs=EPSG:25830&format=image/png&layers=%s&styles&url=%s"
                % (capa_wms, wms_local.URL), nombre, "wms")
            if not capa.isValid():
                sys.exit("capa WMS no valida: %s" % capa.error().summary())
            proyecto.addMapLayer(capa, False)
            return capa

        def guardar(nombre):
            proyecto.writeEntryBool("Paths", "/Absolute", False)
            salida = os.path.join(DIR_FIX, nombre)
            if not proyecto.write(salida):
                sys.exit("QgsProject.write fallo: %s" % proyecto.error())
            print("escrito", salida)

        proyecto.clear()
        proyecto.setCrs(QgsCoordinateReferenceSystem("EPSG:25830"))
        raiz = proyecto.layerTreeRoot()
        for sufijo in ("A", "B"):
            grupo = raiz.addGroup("Ortos")
            grupo.addLayer(wms("Parcelas " + sufijo, "parcelas"))
            grupo.addLayer(wms("Textos " + sufijo, "textos"))
        guardar("mxd_wms_homonimos.qgz")

        proyecto.clear()
        proyecto.setCrs(QgsCoordinateReferenceSystem("EPSG:25830"))
        raiz = proyecto.layerTreeRoot()
        fondo = raiz.addGroup("Fondo")
        fondo.setItemVisibilityChecked(False)
        fondo.addLayer(wms("Masas fondo", "masas"))
        raiz.addGroup("Ortos").addLayer(wms("Parcelas", "parcelas"))
        guardar("mxd_wms_apagado.qgz")
        proyecto.clear()
    finally:
        servidor.shutdown()


def qgz_xyz_wmts():
    """Capas XYZ, escritas por QGIS sin conectarse (XYZ no lee nada al crear
    la capa): un GetTile KVP contra el WMTS local, un WMTS en forma REST (la
    de EOX) y un XYZ puro (OSM). Solo servicios locales o que no se llegan a
    pedir: la regresion no depende de la red. El PNOA del IGN cargado como
    XYZ esta en `tests/test_parser.py`, con el origen tal como lo escribio
    QGIS 3.44.12."""
    from urllib.parse import quote
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wms_local
    proyecto = QgsProject.instance()
    proyecto.clear()
    casos = (
        ("XYZ que es WMTS", wms_local.URL_WMTS + "?SERVICE=WMTS&REQUEST="
         "GetTile&VERSION=1.0.0&LAYER=mapa&STYLE=default&FORMAT=image/png&"
         "TILEMATRIXSET=EPSG:25830&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}"),
        ("WMTS REST como XYZ", "http://a.tiles.maps.eox.at/wmts/1.0.0/"
         "s2cloudless_3857/default/GoogleMapsCompatible/{z}/{y}/{x}.jpg"),
        ("OSM", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"))
    for nombre, url in casos:
        capa = QgsRasterLayer("type=xyz&url=%s&zmax=19&zmin=0"
                              % quote(url, safe=":/"), nombre, "wms")
        if not capa.isValid():
            sys.exit("capa XYZ no valida: %s" % nombre)
        proyecto.addMapLayer(capa)
    metadatos = proyecto.metadata()
    metadatos.setAuthor("qml2lyr tests")
    proyecto.setMetadata(metadatos)
    salida = os.path.join(DIR_FIX, "xyz_wmts.qgz")
    if not proyecto.write(salida):
        sys.exit("QgsProject.write fallo: %s" % proyecto.error())
    proyecto.clear()
    print("escrito", salida)


def qml_wms_capa_viva():
    """Capa WMS viva, como la ve el plugin: su .qml (`saveNamedStyle`, que no
    lleva el origen) y su `layer.source()`, que el plugin pasa aparte."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wms_local
    servidor = wms_local.arrancar()
    try:
        capa = QgsRasterLayer(
            "crs=EPSG:25830&format=image/png&layers=masas&layers=textos&"
            "styles&styles&url=" + wms_local.URL, "WMS viva", "wms")
        if not capa.isValid():
            sys.exit("capa WMS no valida: %s" % capa.error().summary())
        capa.renderer().setOpacity(0.6)
        _guardar_qml(capa, "wms_capa_viva.qml")
        ruta = os.path.join(DIR_FIX, "qml", "wms_capa_viva.source.txt")
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(capa.source())
        print("escrito", ruta)
    finally:
        servidor.shutdown()


def qml_raster_rgb_transparente():
    """RGB con el negro (0, 0, 0) transparente al 100 %, lo habitual para
    quitar el marco de una ortofoto (R-11). La lista de tres valores comparte
    etiqueta (`pixelListEntry`) con la de un valor, pero no lleva min/max."""
    from qgis.core import QgsMultiBandColorRenderer, QgsRasterTransparency
    capa = QgsRasterLayer(os.path.join(DIR_DATOS, "rgb.tif"), "RGB")
    if not capa.isValid():
        sys.exit("rgb.tif no valido (corre antes run_regresion_qml.py)")
    render = QgsMultiBandColorRenderer(capa.dataProvider(), 1, 2, 3)
    transparencia = QgsRasterTransparency()
    transparencia.setTransparentThreeValuePixelList(
        [QgsRasterTransparency.TransparentThreeValuePixel(0, 0, 0, 0.0)])
    render.setRasterTransparency(transparencia)
    capa.setRenderer(render)
    _guardar_qml(capa, "raster_rgb_transparente.qml")


def qml_marcador_cruz():
    """`cross` y `cross2`: QGIS los pinta SOLO con el trazo; el color de
    relleno (rojo, aqui) no sale (R-12). Uno con trazo de 0,8 mm y otro de
    ancho 0, que QGIS dibuja de 1 px."""
    capa = _vectorial("puntos.shp", "Cruces")
    capa.setRenderer(QgsCategorizedSymbolRenderer("TIPO", [
        QgsRendererCategory("hito", QgsMarkerSymbol.createSimple(
            {"name": "cross", "color": "#ff0000", "size": "10",
             "outline_color": "#0000ff", "outline_width": "0.8"}), "Cruz"),
        QgsRendererCategory("vertice", QgsMarkerSymbol.createSimple(
            {"name": "cross2", "color": "#ff0000", "size": "10",
             "outline_color": "#0000ff", "outline_width": "0"}), "Equis")]))
    _guardar_qml(capa, "marcador_cruz.qml")


def qml_ancho_cero():
    """Linea y contorno de ancho 0: QGIS los dibuja de 1 px (R-13)."""
    capa = _vectorial("lineas.shp", "Linea fina")
    capa.renderer().setSymbol(_linea("#0000ff", ancho=0))
    _guardar_qml(capa, "linea_ancho_cero.qml")
    capa = _vectorial("poligonos.shp", "Contorno fino")
    capa.renderer().setSymbol(QgsFillSymbol.createSimple(
        {"style": "no", "outline_color": "#0000ff", "outline_width": "0"}))
    _guardar_qml(capa, "contorno_ancho_cero.qml")


#: Cortes del graduado: -2.75 queda por debajo del primero (QGIS no lo
#: dibuja) y 1.5 cae justo en un corte (QGIS: la primera clase que casa).
CORTES_GRADUADO = ((-1, 0.5, "#ffffb2", 0.2), (0.5, 1.5, "#fd8d3c", 0.4),
                   (1.5, 3, "#bd0026", 0.6))


def qml_graduado():
    """Graduado sobre un campo Double, en GDB y en shapefile. Imprime el color
    que QGIS da a cada entidad: es la tabla esperada de la regresion."""
    from qgis.core import (QgsGraduatedSymbolRenderer, QgsRendererRange,
                           QgsRenderContext)
    for origen, uri in (
            ("gdb", os.path.join(DIR_DATOS, "decimales.gdb")
             + "|layername=decimales"),
            ("shp", os.path.join(DIR_DATOS, "decimales.shp"))):
        capa = QgsVectorLayer(uri, "Graduado", "ogr")
        if not capa.isValid():
            sys.exit("%s no valida (corre antes run_regresion_qml.py)" % uri)
        capa.setRenderer(QgsGraduatedSymbolRenderer("D", [
            QgsRendererRange(inf, sup, QgsMarkerSymbol.createSimple(
                {"name": "circle", "color": color, "size": "3",
                 "outline_color": "#000000", "outline_width": str(ancho)}),
                "%g a %g" % (inf, sup))
            for inf, sup, color, ancho in CORTES_GRADUADO]))
        _guardar_qml(capa, "graduado_%s.qml" % origen)
        ctx = QgsRenderContext()
        rend = capa.renderer().clone()
        rend.startRender(ctx, capa.fields())
        colores = []
        for f in capa.getFeatures():
            simbolo = rend.symbolForFeature(f, ctx)
            colores.append(simbolo.color().name() if simbolo else None)
        rend.stopRender(ctx)
        print("   QGIS graduado %s:" % origen, colores)


def qgz_postgis():
    """Capa PostGIS con usuario y contrasena en la URI (R-21) junto a una de
    fichero. El servidor no existe: la capa queda rota, pero QGIS escribe la
    URI tal cual, que es lo que importa. La contrasena lleva un `|` y una
    comilla a proposito: por ahi parte el datasource de OGR."""
    from qgis.core import QgsDataProvider
    proyecto = QgsProject.instance()
    proyecto.clear()
    montes = _vectorial("poligonos.shp", "Montes PostGIS")
    montes.renderer().setSymbol(_relleno("#1e78c8", 0.26))
    montes.setDataSource(
        "dbname='gis' host=127.0.0.1 port=9 user='lector' "
        "password='secreta|de\\'prueba' sslmode=disable key='id' srid=25830 "
        "type=Polygon table=\"public\".\"montes\" (geom)",
        "Montes PostGIS", "postgres", QgsDataProvider.ProviderOptions())
    rios = _vectorial("lineas.shp", "Rios")
    rios.renderer().setSymbol(_linea("#0000ff"))
    for capa in (montes, rios):
        proyecto.addMapLayer(capa)
    proyecto.writeEntryBool("Paths", "/Absolute", False)
    metadatos = proyecto.metadata()
    metadatos.setAuthor("qml2lyr tests")
    proyecto.setMetadata(metadatos)
    salida = os.path.join(DIR_FIX, "postgis.qgz")
    if not proyecto.write(salida):
        sys.exit("QgsProject.write fallo: %s" % proyecto.error())
    print("escrito", salida)
    for capa in (montes, rios):
        print("  ", capa.name(), capa.providerType())
    proyecto.clear()


def qgz_wmts_pnoa_url_qgis():
    """El WMTS `pnoa-ma` del IGN con la URL que guarda una conexion de QGIS
    (la del GetCapabilities, que `encodedUri` codifica) y con http (R-14). El
    aviso de que ArcMap no lo dibuja no saltaba con ninguna de las dos."""
    from qgis.core import QgsDataSourceUri
    proyecto = QgsProject.instance()
    proyecto.clear()
    for nombre, url in (
            ("PNOA conexion", "https://www.ign.es/wmts/pnoa-ma?"
             "request=GetCapabilities&service=WMTS"),
            ("PNOA http", "http://www.ign.es/wmts/pnoa-ma"),
            ("IGN base", "https://www.ign.es/wmts/ign-base?"
             "request=GetCapabilities&service=WMTS")):
        uri = QgsDataSourceUri()
        for clave, valor in (
                ("url", url), ("contextualWMSLegend", "0"),
                ("crs", "EPSG:3857"), ("format", "image/jpeg"),
                ("layers", "IGNBaseTodo" if "base" in url
                 else "OI.OrthoimageCoverage"),
                ("styles", "default"),
                ("tileMatrixSet", "GoogleMapsCompatible")):
            uri.setParam(clave, valor)
        # Vale aunque no haya red: lo que se prueba es el origen escrito.
        proyecto.addMapLayer(QgsRasterLayer(
            bytes(uri.encodedUri()).decode("utf-8"), nombre, "wms"))
    metadatos = proyecto.metadata()
    metadatos.setAuthor("qml2lyr tests")
    proyecto.setMetadata(metadatos)
    salida = os.path.join(DIR_FIX, "wmts_pnoa_url_qgis.qgz")
    if not proyecto.write(salida):
        sys.exit("QgsProject.write fallo: %s" % proyecto.error())
    proyecto.clear()
    print("escrito", salida)


def _pintar(capa, ancho, alto, extension):
    """Imagen de la capa a 96 ppp y sin suavizado -> QImage."""
    from qgis.core import QgsMapRendererSequentialJob, QgsMapSettings
    from qgis.PyQt.QtCore import QSize
    ajustes = QgsMapSettings()
    ajustes.setLayers([capa])
    ajustes.setDestinationCrs(capa.crs())
    ajustes.setOutputSize(QSize(ancho, alto))
    ajustes.setOutputDpi(96)
    ajustes.setFlag(QgsMapSettings.Antialiasing, False)
    ajustes.setBackgroundColor(QColor("white"))
    ajustes.setExtent(extension)
    trabajo = QgsMapRendererSequentialJob(ajustes)
    trabajo.start()
    trabajo.waitForFinished()
    return trabajo.renderedImage()


def _linea_casing(borde, centro, ancho_mm):
    """Dos SimpleLine superpuestas; la de arriba, en la pasada 1."""
    abajo = QgsSimpleLineSymbolLayer(QColor(borde), ancho_mm)
    arriba = QgsSimpleLineSymbolLayer(QColor(centro), ancho_mm * 0.6)
    arriba.setRenderingPass(1)
    return QgsLineSymbol([abajo, arriba])


def qml_niveles_simbolo():
    """Carreteras con casing y NIVELES DE SIMBOLO: en los cruces no se ve el
    borde. Las categorias van B, A: con niveles, el orden lo ponen la pasada y
    la categoria, no las entidades. Imprime el color de QGIS en el cruce de A
    y B y a 10 px a cada lado (donde iria el borde), y lo mismo sin niveles.
    Ademas, por reglas (en ArcMap, un .lyr por regla)."""
    from qgis.core import QgsRectangle, QgsSingleSymbolRenderer
    capa = _vectorial("cruces.shp", "Cruces")
    cats = [QgsRendererCategory(v, _linea_casing("#000000", c, 7), v)
            for v, c in (("B", "#00a0ff"), ("A", "#ffdc00"))]
    for niveles in (False, True):
        rend = QgsCategorizedSymbolRenderer("TIPO", cats)
        rend.setUsingSymbolLevels(niveles)
        capa.setRenderer(rend)
        img = _pintar(capa, 800, 400,
                      QgsRectangle(600000, 4200000, 600200, 4200100))
        print("   QGIS niveles=%s:" % niveles, [
            img.pixelColor(240 + dx, 200 + dy).name()
            for dx, dy in ((0, 0), (10, 0), (-10, 0), (0, 10), (0, -10))])
    _guardar_qml(capa, "niveles_simbolo.qml")
    rend = QgsSingleSymbolRenderer(_linea_casing("#000000", "#ffdc00", 7))
    rend.setUsingSymbolLevels(True)
    capa.setRenderer(rend)
    _guardar_qml(capa, "niveles_simbolo_unico.qml")
    raiz = QgsRuleBasedRenderer.Rule(None)
    for v, c in (("B", "#00a0ff"), ("A", "#ffdc00")):
        raiz.appendChild(QgsRuleBasedRenderer.Rule(
            _linea_casing("#000000", c, 7), filterExp="\"TIPO\" = '%s'" % v,
            label=v))
    rend = QgsRuleBasedRenderer(raiz)
    rend.setUsingSymbolLevels(True)
    capa.setRenderer(rend)
    _guardar_qml(capa, "niveles_simbolo_reglas.qml")


def qml_extremos_uniones():
    """Linea de 5 mm con extremo plano y union en inglete, la misma redonda
    (lo que ya hace ArcMap), la plana de 0,3 mm (no se nota) y un poligono con
    el borde de 2 mm en inglete y otro redondo."""
    capa = _vectorial("cruces.shp", "Cruces")
    for nombre, ancho, extremo, union in (
            ("plano", 5, Qt.FlatCap, Qt.MiterJoin),
            ("redondo", 5, Qt.RoundCap, Qt.RoundJoin),
            ("plano_fino", 0.3, Qt.FlatCap, Qt.MiterJoin)):
        sl = QgsSimpleLineSymbolLayer(QColor("#c80000"), ancho)
        sl.setPenCapStyle(extremo)
        sl.setPenJoinStyle(union)
        capa.renderer().setSymbol(QgsLineSymbol([sl]))
        _guardar_qml(capa, "extremos_%s.qml" % nombre)
    zonas = _vectorial("poligonos.shp", "Zonas")
    for nombre, union in (("poligono", Qt.MiterJoin),
                          ("poligono_redondo", Qt.RoundJoin)):
        simbolo = _relleno("#ffffcc", 2)
        simbolo.symbolLayer(0).setPenJoinStyle(union)
        zonas.renderer().setSymbol(simbolo)
        _guardar_qml(zonas, "extremos_%s.qml" % nombre)


def qml_perdidas_vectorial():
    """Lo que ArcMap no tiene: modo de fusion de la capa y de las entidades,
    orden de dibujado por campo, escala de referencia, efectos (en el renderer
    y en una symbol-layer), diagramas y el borde discontinuo de un marcador."""
    from qgis.core import (
        QgsDiagramLayerSettings, QgsDiagramSettings, QgsDropShadowEffect,
        QgsDrawSourceEffect, QgsEffectStack, QgsFeatureRequest,
        QgsOuterGlowEffect, QgsPieDiagram, QgsSingleCategoryDiagramRenderer)
    from qgis.PyQt.QtGui import QPainter
    capa = _vectorial("poligonos.shp", "Zonas")
    capa.renderer().setSymbol(_relleno("#ffffcc", 0.26))
    capa.setBlendMode(QPainter.CompositionMode_Multiply)
    capa.setFeatureBlendMode(QPainter.CompositionMode_Darken)
    rend = capa.renderer()
    rend.setOrderBy(QgsFeatureRequest.OrderBy([
        QgsFeatureRequest.OrderByClause("TIPO", False)]))
    rend.setOrderByEnabled(True)
    rend.setReferenceScale(25000)

    def pila(efecto):
        p = QgsEffectStack()
        for e in (efecto, QgsDrawSourceEffect()):
            e.setEnabled(True)
            p.appendEffect(e)
        p.setEnabled(True)
        return p
    rend.setPaintEffect(pila(QgsDropShadowEffect()))
    rend.symbol().symbolLayer(0).setPaintEffect(pila(QgsOuterGlowEffect()))
    ajustes = QgsDiagramSettings()
    ajustes.categoryAttributes = ['"TIPO"']
    ajustes.categoryColors = [QColor("#ff0000")]
    ajustes.categoryLabels = ["t"]
    diagrama = QgsSingleCategoryDiagramRenderer()
    diagrama.setDiagram(QgsPieDiagram())
    diagrama.setDiagramSettings(ajustes)
    capa.setDiagramRenderer(diagrama)
    capa.setDiagramLayerSettings(QgsDiagramLayerSettings())
    _guardar_qml(capa, "perdidas_vectorial.qml")

    # Una pila de efectos encendida que solo dibuja el original no cambia nada.
    capa = _vectorial("poligonos.shp", "Zonas")
    neutra = QgsEffectStack()
    neutra.appendEffect(QgsDrawSourceEffect())
    neutra.setEnabled(True)
    capa.renderer().setPaintEffect(neutra)
    _guardar_qml(capa, "efecto_neutro.qml")

    puntos = _vectorial("puntos.shp", "Hitos")
    puntos.renderer().setSymbol(QgsMarkerSymbol.createSimple({
        "name": "circle", "color": "#ff7f00", "size": "6",
        "outline_color": "#000000", "outline_width": "0.6",
        "outline_style": "dash"}))
    _guardar_qml(puntos, "marcador_borde_discontinuo.qml")


def qml_raster_ajuste_color():
    """Brillo, contraste, gamma, invertir y color de NoData en los renderers
    de una banda; y lo que no se traduce: los mismos ajustes en un RGB y la
    saturacion. Imprime el color de QGIS en cada celda, por filas."""
    from qgis.core import (QgsColorRampShader, QgsMultiBandColorRenderer,
                           QgsRasterShader, QgsSingleBandGrayRenderer,
                           QgsSingleBandPseudoColorRenderer)

    def capa(fichero="nodata.tif"):
        c = QgsRasterLayer(os.path.join(DIR_DATOS, fichero), "Ajuste")
        if not c.isValid():
            sys.exit("%s no valido (corre antes run_regresion_qml.py)"
                     % fichero)
        return c

    def pseudocolor(c, tipo, items):
        rampa = QgsColorRampShader(0, 240, None, tipo)
        rampa.setColorRampItemList([
            QgsColorRampShader.ColorRampItem(v, QColor(col), str(v))
            for v, col in items])
        sombreado = QgsRasterShader()
        sombreado.setRasterShaderFunction(rampa)
        r = QgsSingleBandPseudoColorRenderer(c.dataProvider(), 1, sombreado)
        r.setClassificationMin(0)
        r.setClassificationMax(240)
        return r

    def ajustar(c, brillo, contraste, gamma, invertir):
        filtro = c.brightnessFilter()
        filtro.setBrightness(brillo)
        filtro.setContrast(contraste)
        filtro.setGamma(gamma)
        c.hueSaturationFilter().setInvertColors(invertir)

    valores = (0, 60, 120, 180, 240, 30, 90, 200)
    colores = ("#e41a1c", "#377eb8", "#4daf4a", "#984ea3", "#ff7f00",
               "#a65628", "#f781bf", "#808080")
    casos = {}
    for nombre in ("paletted", "discreto", "interpolado", "gris"):
        c = capa()
        if nombre == "paletted":
            r = QgsPalettedRasterRenderer(c.dataProvider(), 1, [
                QgsPalettedRasterRenderer.Class(v, QColor(col), str(v))
                for v, col in zip(valores, colores)])
        elif nombre == "discreto":
            r = pseudocolor(c, QgsColorRampShader.Discrete, [
                (80, "#38a800"), (190, "#c8b400"), (float("inf"), "#c80000")])
        elif nombre == "interpolado":
            r = pseudocolor(c, QgsColorRampShader.Interpolated, [
                (0, "#2040c0"), (120, "#c0c040"), (240, "#a02020")])
        else:
            r = QgsSingleBandGrayRenderer(c.dataProvider(), 1)
        r.setNodataColor(QColor("#ff00ff"))
        c.setRenderer(r)
        casos[nombre] = c
    ajustar(casos["paletted"], 40, 0, 1.0, False)
    ajustar(casos["discreto"], 0, 30, 1.0, True)
    ajustar(casos["interpolado"], 20, 20, 1.4, False)
    ajustar(casos["gris"], -30, 0, 1.0, True)
    for nombre, c in sorted(casos.items()):
        _guardar_qml(c, "raster_ajuste_%s.qml" % nombre)
        img = _pintar(c, 3, 3, c.extent())
        print("   QGIS %s:" % nombre, [[img.pixelColor(x, y).name()
                                        for x in range(3)] for y in range(3)])

    c = capa("rgb.tif")
    c.setRenderer(QgsMultiBandColorRenderer(c.dataProvider(), 1, 2, 3))
    ajustar(c, 40, 0, 1.0, False)
    _guardar_qml(c, "raster_ajuste_rgb.qml")
    c = casos["gris"]
    ajustar(c, 0, 0, 1.0, False)
    c.hueSaturationFilter().setSaturation(50)
    _guardar_qml(c, "raster_ajuste_saturacion.qml")


# Nombre del fichero (sin extension) -> generador.
GENERADORES = {
    "poligono_simple": qml_poligono_simple,
    "poligono_opacidad_50": qml_poligono_opacidad_50,
    "opacidad_simbolo": qml_opacidad_simbolo,
    "relleno_puntos": qml_relleno_puntos,
    "tramas_densas": qml_tramas_densas,
    "linea_dash_dot": qml_linea_dash_dot,
    "raster_paleta_alfa0": qml_raster_paleta_alfa0,
    "punto_angulo_escalas": qml_punto_angulo_escalas,
    "reglas_con_desmarcada": qml_reglas_con_desmarcada,
    "reglas_desmarcada_simbolo_raro": qml_regla_desmarcada_simbolo_raro,
    "puntos_triangulo_estrella": qml_marcadores_glifo,
    "puntos_hexagono_equilatero": qml_hexagono_equilatero,
    "categoria_oculta_no_soportada": qml_categoria_oculta_no_soportada,
    "reglas_avisos_por_regla": qml_reglas_avisos_por_regla,
    "categoria_oculta_con_resto": qml_categoria_oculta_con_resto,
    "categoria_resto_nula": qml_categoria_resto_nula,
    "categorizado_multicampo": qml_categorizado_multicampo,
    "categorizado_multicampo_barras": qml_categorizado_multicampo_barras,
    "raster_cortes": qml_raster_cortes,
    "raster_cortes_bajo_minimo": qml_raster_cortes_bajo_minimo,
    "raster_banda2": qml_raster_banda2,
    "raster_estirados": qml_raster_estirados,
    "raster_rgb": qml_raster_rgb,
    "etiquetas_simples": qml_etiquetas_simples,
    "etiquetas_expresion": qml_etiquetas_expresion,
    "etiquetas_no_traducible": qml_etiquetas_no_traducible,
    "etiquetas_bloqueo_sombra_fondo": qml_etiquetas_bloqueo_sombra_fondo,
    "batch_sintetico": qgz_batch_sintetico,
    "batch_remap": qgz_batch_remap,
    "nombres_mayusculas": qgz_nombres_mayusculas,
    "batch_wms": qgz_batch_wms,
    "wms_tilde": qgz_wms_tilde,
    "reglas_con_funciones": qml_reglas_con_funciones,
    "reglas_sin_etiqueta": qml_reglas_sin_etiqueta,
    "proyecto_mxd": qgz_proyecto_mxd,
    "mxd_wms": qgz_mxd_wms,
    "mxd_regla_fallida": qgz_mxd_regla_fallida,
    "xyz_wmts": qgz_xyz_wmts,
    "wms_capa_viva": qml_wms_capa_viva,
    "reglas_else_dos_campos": qml_reglas_else_dos_campos,
    "reglas_else_nulos": qml_reglas_else_nulos,
    "categorizado_decimales": qml_categorizado_decimales,
    "unidad_pixel": qml_unidad_pixel,
    "relleno_offset": qml_relleno_offset,
    "alfa_cero": qml_alfa_cero,
    "mxd_wms_casos": qgz_mxd_wms_casos,
    "multicapa_linea_marcador": qml_multicapa_linea_marcador,
    "relleno_puntos_marcador_offset": qml_relleno_puntos_marcador_offset,
    "raster_gris": qml_raster_gris,
    "xyz_pnoa_ign": qgz_xyz_pnoa_ign,
    "raster_rgb_transparente": qml_raster_rgb_transparente,
    "marcador_cruz": qml_marcador_cruz,
    "ancho_cero": qml_ancho_cero,
    "graduado": qml_graduado,
    "postgis": qgz_postgis,
    "wmts_pnoa_url_qgis": qgz_wmts_pnoa_url_qgis,
    "niveles_simbolo": qml_niveles_simbolo,
    "extremos_uniones": qml_extremos_uniones,
    "perdidas_vectorial": qml_perdidas_vectorial,
    "raster_ajuste_color": qml_raster_ajuste_color,
}


def main():
    pedidos = sys.argv[1:]
    if "--listar" in pedidos:
        print("\n".join(sorted(GENERADORES)))
        return
    desconocidos = [p for p in pedidos if p not in GENERADORES]
    if desconocidos:
        sys.exit("fixture desconocido: %s (usa --listar)" % ", ".join(desconocidos))

    QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", ""), True)
    app = QgsApplication([], False)
    app.initQgis()
    try:
        print("QGIS", QgsApplication.version() if hasattr(
            QgsApplication, "version") else "")
        for nombre in pedidos or list(GENERADORES):
            GENERADORES[nombre]()
    finally:
        app.exitQgis()


if __name__ == "__main__":
    main()
