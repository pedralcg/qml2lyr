# -*- coding: utf-8 -*-
"""Tests de `plugin/qml2lyr/datos.py`: del `source()` de la capa a la ruta
que arcpy abre. Python 3 y sin QGIS (lo corre el CI en `plugin (py3)`):

    python tests/test_plugin_datos.py

El plugin y el motor resuelven el dato por separado (dos runtimes). Aqui se
comprueba, caso a caso, que los dos aceptan y rechazan lo mismo: la guarda del
punto en el nombre de tabla de un GeoPackage estuvo solo en el motor hasta la
v0.6.0 (el plugin dejaba pasar la capa y el usuario veia el ERROR 000732 de
arcpy).
"""
import importlib.util
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "datos", os.path.join(RAIZ, "plugin", "qml2lyr", "datos.py"))
datos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(datos)
sys.path.insert(0, os.path.join(RAIZ, "src"))
import parser_qgis  # noqa: E402  (importa en py3: lo comprueba el CI)

# (source de QGIS, ruta esperada o None si se rechaza)
CASOS = [
    (u"C:\\d\\rios.shp", u"C:\\d\\rios.shp"),
    (u"C:\\d\\rios.shp|subset=\"A\" = 1", u"C:\\d\\rios.shp"),
    (u"C:\\d\\rios.shp|layerid=0", u"C:\\d\\rios.shp"),
    (u"C:\\d\\x.gpkg|layername=montes", u"C:\\d\\x.gpkg\\main.montes"),
    (u"C:\\d\\x.gpkg|layername=montes|subset=\"A\" = 1",
     u"C:\\d\\x.gpkg\\main.montes"),
    (u"C:\\d\\x.gpkg|layername=t12_2_Art12Polygons_12.1", None),
    (u"C:\\d\\x.gpkg", None),
    (u"C:\\d\\x.sqlite|layername=montes", None),
    (u"PG:host=h user=u password=secreta", None),
]


def _motor(source):
    """Lo mismo que hace el motor con el datasource de un .qgz."""
    ruta, layername = source.split(u"|")[0], None
    for trozo in source.split(u"|")[1:]:
        if trozo.startswith(u"layername="):
            layername = trozo[len(u"layername="):]
    try:
        return parser_qgis.ruta_dataset(ruta, layername)
    except parser_qgis.SimbologiaNoSoportada:
        return None


def test_resolver(fallos):
    for source, esperado in CASOS:
        ruta, error = datos.resolver_dato(source)
        if ruta != esperado:
            fallos.append("plugin %r -> %r, esperado %r" % (source, ruta, esperado))
        if (ruta is None) != bool(error):
            fallos.append("plugin %r: ruta y error a la vez o ninguno" % source)
        motor = _motor(source)
        if motor != esperado:
            fallos.append("motor %r -> %r, esperado %r" % (source, motor, esperado))


def test_punto_dice_que_hacer(fallos):
    _, error = datos.resolver_dato(
        u"C:\\d\\x.gpkg|layername=t12_2_Art12Polygons_12.1")
    for esperado in (u"PUNTO", u"t12_2_Art12Polygons_12.1", u"Renombra"):
        if esperado not in (error or u""):
            fallos.append("el error del punto no dice %r: %r" % (esperado, error))


def test_dato_existe(fallos):
    with tempfile.TemporaryDirectory() as d:
        gpkg = os.path.join(d, u"x.gpkg")
        open(gpkg, "wb").close()
        shp = os.path.join(d, u"rios.shp")
        open(shp, "wb").close()
        for ruta, esperado in ((shp, True),
                               (os.path.join(d, u"no.shp"), False),
                               (gpkg + u"\\main.montes", True),
                               (os.path.join(d, u"no.gpkg") + u"\\main.m", False)):
            if datos.dato_existe(ruta) != esperado:
                fallos.append("dato_existe(%r) != %r" % (ruta, esperado))


if __name__ == "__main__":
    fallos = []
    pruebas = [test_resolver, test_punto_dice_que_hacer, test_dato_existe]
    for t in pruebas:
        t(fallos)
    for f in fallos:
        print("FALLO:", f)
    print("%d/%d tests, %d fallos" % (len(pruebas), len(pruebas), len(fallos)))
    sys.exit(1 if fallos else 0)
