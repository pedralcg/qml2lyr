# -*- coding: utf-8 -*-
"""Tests de `plugin/qml2lyr/emisor_runner.py`: el puente entre el Python 3 de
QGIS y el 2.7 de ArcGIS. Python 3, sin QGIS ni ArcGIS (lo corre el CI):

    python tests/test_plugin_runner.py

El subproceso se sustituye por una funcion que apunta con que se le llama y
lee el fichero de argumentos, que el plugin borra al terminar.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "emisor_runner", os.path.join(RAIZ, "plugin", "qml2lyr",
                                  "emisor_runner.py"))
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)


class Proceso:
    """Sustituto de `subprocess.run`: guarda la llamada y responde `salida`
    (bytes) o lanza `error`."""

    def __init__(self, salida=b"{}", stderr=b"", codigo=0, error=None):
        self.respuesta = subprocess.CompletedProcess([], codigo, salida, stderr)
        self.error = error
        self.cmd = self.args = self.env = self.timeout = None

    def __call__(self, cmd, env=None, timeout=None, **resto):
        self.cmd, self.env, self.timeout = cmd, env, timeout
        with open(cmd[3], "rb") as f:
            self.args = json.loads(f.read().decode("utf-8"))
        if self.error:
            raise self.error
        return self.respuesta


def _con(proceso, funcion):
    """Ejecuta `funcion` con el subproceso sustituido -> (resultado, mensaje
    del EmisorError o None)."""
    original, runner.subprocess.run = runner.subprocess.run, proceso
    try:
        return funcion(), None
    except runner.EmisorError as e:
        return None, str(e)
    finally:
        runner.subprocess.run = original


def _rutas(carpeta):
    """Un python.exe y un emisor.py que existen (vacios)."""
    rutas = [os.path.join(carpeta, n) for n in ("python.exe", "emisor.py")]
    for ruta in rutas:
        open(ruta, "wb").close()
    return rutas


def test_argumentos(fallos, carpeta):
    """Texto no cp1252 y def-query con comillas, por fichero UTF-8 que se
    borra; `sobrescribir` va siempre, y `dato` y `servicio` no van juntos."""
    py27, emisor = _rutas(carpeta)
    p = Proceso(b'{"ok": true}', b"aviso", 0)
    data, error = _con(p, lambda: runner.ejecutar_qml(
        py27, emisor, "e.qml", "C:\\d\\Vías Ω.shp", "s.lyr", nombre="Vías Ω",
        defquery="\"TIPO\" = 'Año'"))
    if error or data != {"ok": True, "_returncode": 0, "_stderr": "aviso"}:
        fallos.append("respuesta: %r %r" % (data, error))
    if p.args != {"qml": "e.qml", "salida": "s.lyr", "sobrescribir": False,
                  "dato": "C:\\d\\Vías Ω.shp", "nombre": "Vías Ω",
                  "defquery": "\"TIPO\" = 'Año'"}:
        fallos.append("argumentos: %r" % p.args)
    if p.cmd[:3] != [py27, emisor, "--args-json"] or \
            p.timeout != runner.TIMEOUT_S:
        fallos.append("llamada: %r %r" % (p.cmd, p.timeout))
    if os.path.exists(p.cmd[3]):
        fallos.append("no se borra el fichero de argumentos")
    _con(p, lambda: runner.ejecutar_qml(py27, emisor, "e.qml", None, "s.lyr",
                                        servicio="url=x", sobrescribir=True))
    if p.args != {"qml": "e.qml", "salida": "s.lyr", "sobrescribir": True,
                  "servicio": "url=x"}:
        fallos.append("argumentos de un servicio: %r" % p.args)


def test_argumentos_mxd(fallos, carpeta):
    """El motor rechaza las claves que no conoce: las opciones sin valor no
    se mandan."""
    py27, emisor = _rutas(carpeta)
    p = Proceso()
    _con(p, lambda: runner.ejecutar_mxd(py27, emisor, "p.qgz", "p.mxd"))
    if p.args != {"modo": "mxd", "qgz": "p.qgz", "salida": "p.mxd"}:
        fallos.append("minimo: %r" % p.args)
    _con(p, lambda: runner.ejecutar_mxd(
        py27, emisor, "p.qgz", "p.mxd", plantilla="t.mxd", remap=["Z:=L:"],
        agrupar_wms="grupo"))
    if p.args != {"modo": "mxd", "qgz": "p.qgz", "salida": "p.mxd",
                  "plantilla": "t.mxd", "remap": ["Z:=L:"],
                  "agrupar_wms": "grupo"} or \
            p.timeout != runner.TIMEOUT_MXD_S:
        fallos.append("completo: %r %r" % (p.args, p.timeout))


def test_entorno(fallos, carpeta):
    """El Python 3 de QGIS no se cuela en el 2.7: hasta que se limpio el
    entorno, moria con un SyntaxError en `site.py`."""
    py27, emisor = _rutas(carpeta)
    sucias = ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONNOUSERSITE")
    antes = {k: os.environ.get(k) for k in sucias}
    p = Proceso()
    try:
        os.environ.update({k: "C:\\QGIS\\Python312" for k in sucias})
        _con(p, lambda: runner.ejecutar_mxd(py27, emisor, "p.qgz", "p.mxd"))
    finally:
        for k, v in antes.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
    if {k: p.env.get(k) for k in sucias} != {
            "PYTHONHOME": carpeta, "PYTHONPATH": None, "PYTHONSTARTUP": None,
            "PYTHONNOUSERSITE": None}:
        fallos.append("entorno: %r" % {k: p.env.get(k) for k in sucias})
    if p.env.get("PATH") != os.environ.get("PATH"):
        fallos.append("el resto del entorno tiene que llegar igual")


def test_errores(fallos, carpeta):
    """Todo fallo del subproceso es un EmisorError que dice que ha pasado, y
    el fichero de argumentos se borra igual."""
    py27, emisor = _rutas(carpeta)
    for que, p, trozos in (
            ("no es JSON", Proceso(b"", b"Traceback: SyntaxError", 1),
             ("JSON", "SyntaxError", "1")),
            ("tarda demasiado", Proceso(error=subprocess.TimeoutExpired(
                "x", 1)), ("no respondió", str(runner.TIMEOUT_MXD_S))),
            ("no arranca", Proceso(error=OSError("acceso denegado")),
             ("No se pudo lanzar", "acceso denegado"))):
        data, error = _con(p, lambda: runner.ejecutar_mxd(
            py27, emisor, "p.qgz", "p.mxd"))
        if data is not None or not all(t in (error or "") for t in trozos):
            fallos.append("%s: %r %r" % (que, data, error))
        if os.path.exists(p.cmd[3]):
            fallos.append("%s: no se borra el fichero de argumentos" % que)


def test_rutas_que_no_existen(fallos, carpeta):
    """Se dice cual falta, sin lanzar nada."""
    py27, emisor = _rutas(carpeta)
    falta = os.path.join(carpeta, "no_existe.exe")
    for a, b in ((falta, emisor), (py27, falta), (None, emisor), (py27, "")):
        p = Proceso()
        _, error = _con(p, lambda: runner.ejecutar_mxd(a, b, "p.qgz", "p.mxd"))
        if "No se encuentra" not in (error or "") or p.cmd is not None:
            fallos.append("%r, %r: %r" % (a, b, error))


TESTS = [(n, f) for n, f in sorted(globals().items())
         if n.startswith("test_") and callable(f)]


def main():
    malos = 0
    for nombre, funcion in TESTS:
        fallos = []
        try:
            with tempfile.TemporaryDirectory() as carpeta:
                funcion(fallos, carpeta)
        except Exception as e:
            fallos.append("excepcion: %r" % (e,))
        print("%-5s %s" % ("PASS" if not fallos else "FAIL", nombre))
        for f in fallos:
            print("      " + f)
        malos += bool(fallos)
    print("\nTOTAL: %d/%d PASS" % (len(TESTS) - malos, len(TESTS)))
    return 1 if malos else 0


if __name__ == "__main__":
    sys.exit(main())
