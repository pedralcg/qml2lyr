# -*- coding: utf-8 -*-
"""`rutas.py`: que el plugin diga claro que solo vale ArcGIS Desktop 10.5, que
motor y que Python usa, y como lee los ajustes.
Python 3 y sin QGIS: `QSettings` se sustituye por un diccionario.

    python tests/test_plugin_rutas.py
"""
import importlib.util
import os
import sys
import tempfile
import types

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AJUSTES = {}


class QSettings:
    def value(self, clave, defecto=None):
        return AJUSTES.get(clave, defecto)


for nombre in ("qgis", "qgis.PyQt", "qgis.PyQt.QtCore"):
    sys.modules[nombre] = types.ModuleType(nombre)
sys.modules["qgis.PyQt.QtCore"].QSettings = QSettings
_spec = importlib.util.spec_from_file_location(
    "rutas", os.path.join(RAIZ, "plugin", "qml2lyr", "rutas.py"))
rutas = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rutas)


def _error():
    """Mensaje de rutas.resolver(), o None si resuelve."""
    try:
        rutas.resolver()
    except rutas.RutaNoValida as e:
        return str(e)
    return None


def _ajustes_de_rutas(fallos):
    """Vacio = automatico. Relleno y que no existe = error que lo nombra, no
    un permiso para caer en silencio a la ruta automatica."""
    with tempfile.TemporaryDirectory() as tmp:
        py27, incluido, propio = [os.path.join(tmp, n) for n in (
            "python.exe", "emisor.py", "mi_emisor.py")]
        for ruta in (py27, incluido, propio):
            open(ruta, "wb").close()
        falta = os.path.join(tmp, "no_existe")
        rutas.detectar_python27 = lambda: py27
        for ajustes, motor, esperado in (
                ({}, incluido, (py27, incluido)),
                ({"emisor": propio}, incluido, (py27, propio)),
                ({"emisor": "  "}, incluido, (py27, incluido)),
                ({"emisor": propio}, falta, (py27, propio)),
                ({"python27": propio}, incluido, (propio, incluido)),
                ({"emisor": falta}, incluido, falta),
                ({"python27": falta}, incluido, falta),
                ({}, falta, "Falta el motor")):
            AJUSTES.clear()
            AJUSTES.update({"qml2lyr/" + k: v for k, v in ajustes.items()})
            rutas.EMISOR_INCLUIDO = motor
            if isinstance(esperado, tuple):
                obtenido = rutas.resolver() if _error() is None else _error()
                bien = obtenido == esperado
            else:
                obtenido = _error()
                bien = esperado in (obtenido or "")
            if not bien:
                fallos.append("%r con motor %r: %r, esperado %r" % (
                    ajustes, motor, obtenido, esperado))
    AJUSTES.clear()


def _ajustes_de_mxd(fallos):
    for clave, valor, funcion, esperado in (
            ("remap", None, rutas.reglas_remap, []),
            ("remap", "Z:=L:\\Carto\n\n  Q:=M: \r\n", rutas.reglas_remap,
             ["Z:=L:\\Carto", "Q:=M:"]),
            ("agrupar_wms", None, rutas.agrupar_wms, None),
            ("agrupar_wms", "grupo", rutas.agrupar_wms, "grupo"),
            ("agrupar_wms", "proyecto", rutas.agrupar_wms, "proyecto"),
            ("agrupar_wms", "todo", rutas.agrupar_wms, None),
            ("plantilla", None, rutas.plantilla_mxd, None),
            ("plantilla", " ", rutas.plantilla_mxd, None),
            ("plantilla", __file__, rutas.plantilla_mxd, __file__)):
        AJUSTES.clear()
        AJUSTES["qml2lyr/" + clave] = valor
        if funcion() != esperado:
            fallos.append("%s=%r: %r, esperado %r" % (
                clave, valor, funcion(), esperado))
    AJUSTES["qml2lyr/plantilla"] = "C:\\no\\existe.mxd"
    try:
        rutas.plantilla_mxd()
        fallos.append("una plantilla que no existe deberia rechazarse")
    except rutas.RutaNoValida as e:
        if "existe.mxd" not in str(e):
            fallos.append("no nombra la plantilla: %s" % e)
    AJUSTES.clear()


def main():
    fallos = []

    def comprobar(que, texto, trozos):
        if texto is None or not all(t in texto for t in trozos):
            fallos.append("%s: %r" % (que, texto))

    with tempfile.TemporaryDirectory() as tmp:
        # Python de ArcGIS 10.8 puesto a mano en los ajustes.
        carpeta = os.path.join(tmp, "Python27", "ArcGIS10.8")
        os.makedirs(carpeta)
        ajeno = os.path.join(carpeta, "python.exe")
        open(ajeno, "wb").close()
        AJUSTES["qml2lyr/python27"] = ajeno
        comprobar("Python de la 10.8", _error(), ("10.8", "solo", "10.5"))
        AJUSTES.clear()

    # Sin la 10.5: con otra version instalada y sin ninguna.
    rutas.detectar_python27 = lambda: None
    rutas.otras_versiones_arcgis = lambda: ["10.8"]
    comprobar("instalada la 10.8", _error(), ("10.8", "solo", "10.5"))
    rutas.otras_versiones_arcgis = lambda: []
    comprobar("sin ArcGIS", _error(), ("ArcGIS Desktop 10.5 instalado",))

    for ruta, version in ((r"C:\Python27\ArcGIS10.5\python.exe", "10.5"),
                          (r"D:\py\ArcGISx6410.7\python.exe", "10.7"),
                          (r"C:\Python27\python.exe", None)):
        if rutas.version_del_python(ruta) != version:
            fallos.append("version de %s: %r" % (
                ruta, rutas.version_del_python(ruta)))

    _ajustes_de_rutas(fallos)
    _ajustes_de_mxd(fallos)
    for f in fallos:
        print("FAIL", f)
    print("TOTAL: %s" % ("PASS" if not fallos else "%d fallos" % len(fallos)))
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
