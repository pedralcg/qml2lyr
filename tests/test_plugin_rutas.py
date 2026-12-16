# -*- coding: utf-8 -*-
"""Que el plugin diga claro que solo vale ArcGIS Desktop 10.5 (`rutas.py`).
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

    for f in fallos:
        print("FAIL", f)
    print("TOTAL: %s" % ("PASS" if not fallos else "%d fallos" % len(fallos)))
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
