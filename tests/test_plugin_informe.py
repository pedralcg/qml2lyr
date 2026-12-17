# -*- coding: utf-8 -*-
"""Tests del informe que el plugin ensena tras «Exportar proyecto a .mxd».

Python 3 y sin QGIS (lo corre el CI en el trabajo `plugin (py3)`):

    python tests/test_plugin_informe.py

El dict de entrada tiene la forma del JSON del motor en modo --mxd
(`emisor.emitir_mxd`); lo que se prueba es que el usuario vea lo que importa:
que el MXD salio y comprobado, que capas no entraron y por que, y los avisos.
"""
import importlib.util
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "informe", os.path.join(RAIZ, "plugin", "qml2lyr", "informe.py"))
informe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(informe)


def test_mxd_ok(fallos):
    titulo, texto, ok = informe.resumen_mxd({
        "ok": True, "salida": "C:\\x\\proyecto Ω.mxd", "dir_lyr": "C:\\x\\p_lyr",
        "verificacion": {"capas": 25, "grupos": 7, "rotas": ["a", "b"]},
        "omitidas": [{"nombre": "Finca", "motivo": "GeometryGenerator"}],
        "avisos": ["global"],
        "capas": [{"ok": True, "nombre": "LIC", "avisos": ["Maplex"]},
                  {"ok": False, "nombre": "Finca", "avisos": ["no sale"]}]})
    if not ok or "proyecto Ω.mxd" not in titulo:
        fallos.append("titulo/ok: %r %r" % (titulo, ok))
    for esperado in ("25 capas y 7 grupos", "✗ Finca: GeometryGenerator",
                     "rotas en esta máquina", ": 2", "• global",
                     "• [LIC] Maplex", "C:\\x\\p_lyr"):
        if esperado not in texto:
            fallos.append("falta %r en el informe" % esperado)
    if "no sale" in texto:
        fallos.append("los avisos de una capa omitida ya van en su motivo")


def test_mxd_error(fallos):
    titulo, texto, ok = informe.resumen_mxd({
        "ok": False, "error": "C:\\x.mxd ya existe", "tipo_error": "SalidaExiste",
        "omitidas": [], "capas": []})
    if ok or "No se pudo" not in titulo:
        fallos.append("titulo/ok del error: %r %r" % (titulo, ok))
    if "ya existe" not in texto or "SalidaExiste" not in texto:
        fallos.append("el error no se ve: %r" % texto)


def test_mxd_en_disco_sin_verificar(fallos):
    """(R-22) El .mxd esta en la carpeta aunque no pase la comprobacion."""
    titulo, texto, ok = informe.resumen_mxd({
        "ok": False, "salida": "C:\\x\\p.mxd", "mxd_en_disco": True,
        "error": "fuentes rotas al reabrir: LIC",
        "tipo_error": "VerificacionFallida", "omitidas": [], "capas": []})
    if ok or "No se pudo" in titulo or "p.mxd" not in titulo:
        fallos.append("titulo/ok: %r %r" % (titulo, ok))
    for esperado in ("C:\\x\\p.mxd", "fuentes rotas al reabrir: LIC",
                     "se sustituye"):
        if esperado not in texto:
            fallos.append("falta %r: %r" % (esperado, texto))


def test_reintento(fallos):
    """(R-22) Solo se sustituye el .mxd fallido que dejo el plugin, y solo si
    nadie lo ha tocado desde entonces."""
    with tempfile.TemporaryDirectory() as d:
        mxd, otro = os.path.join(d, "p.mxd"), os.path.join(d, "o.mxd")
        for ruta in (mxd, otro):
            with open(ruta, "wb") as f:
                f.write(b"x")
        fallido = informe.MxdFallido()
        if fallido.es(mxd):
            fallos.append("sin fallo previo no hay nada que sustituir")
        fallido.anotar({"ok": True, "salida": mxd, "mxd_en_disco": True})
        if fallido.es(mxd):
            fallos.append("un .mxd bueno no se sustituye")
        fallido.anotar({"ok": False, "salida": mxd, "mxd_en_disco": False})
        if fallido.es(mxd):
            fallos.append("un .mxd que ya estaba no se sustituye")
        fallido.anotar({"ok": False, "salida": mxd, "mxd_en_disco": True})
        if not fallido.es(mxd.upper() if os.name == "nt" else mxd):
            fallos.append("el fallido deberia poder sustituirse")
        if fallido.es(otro):
            fallos.append("otro .mxd no se sustituye")
        with open(mxd, "ab") as f:
            f.write(b"guardado en ArcMap")
        if fallido.es(mxd):
            fallos.append("si alguien lo ha guardado despues, no se sustituye")
        os.remove(mxd)
        if fallido.es(mxd):
            fallos.append("ya no existe")


TESTS = [(n, f) for n, f in sorted(globals().items())
         if n.startswith("test_") and callable(f)]


def main():
    malos = 0
    for nombre, funcion in TESTS:
        fallos = []
        try:
            funcion(fallos)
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
