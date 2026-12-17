# -*- coding: utf-8 -*-
"""Que el empaquetador y el paso «Empaquetar» del release fallen cuando deben
(R-28). Python 3, solo biblioteca estandar:

    python tests/test_empaquetar.py
"""
import configparser
import contextlib
import importlib.util
import io
import os
import re
import shutil
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "empaquetar", os.path.join(RAIZ, "plugin", "empaquetar.py"))
emp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(emp)


def _error(tag=None):
    """Mensaje con el que aborta empaquetar(), o None si empaqueta."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            emp.empaquetar(tag)
    except SystemExit as e:
        return str(e.code)
    return None


def main():
    fallos = []
    bueno = "v" + emp.version_metadata()
    with tempfile.TemporaryDirectory() as tmp:
        emp.DIR_DIST = os.path.join(tmp, "dist")
        if _error(bueno) is not None:
            fallos.append("el tag bueno no empaqueta: %s" % _error(bueno))
        if "no coincide" not in (_error("v0.0.0") or ""):
            fallos.append("un tag que no casa deberia abortar")
        emp.DIR_SRC = os.path.join(tmp, "src")
        shutil.copytree(os.path.join(RAIZ, "src"), emp.DIR_SRC)
        os.makedirs(os.path.join(emp.DIR_SRC, "emisores"))
        open(os.path.join(emp.DIR_SRC, "emisores", "lyrx.py"), "w").close()
        if "emisores" not in (_error() or ""):
            fallos.append("un subpaquete de src/ se omite en silencio")

    # La version publicada tiene que estar en los dos historiales (R-27): el
    # CHANGELOG y el que ensena el gestor de complementos de QGIS.
    version = emp.version_metadata()
    with open(os.path.join(RAIZ, "CHANGELOG.md"), encoding="utf-8") as f:
        if "\n## [%s] - " % version not in f.read():
            fallos.append("CHANGELOG.md no tiene la version %s" % version)
    cp = configparser.ConfigParser()
    cp.read(os.path.join(emp.DIR_PLUGIN, "metadata.txt"), encoding="utf-8")
    if version not in cp.get("general", "changelog", fallback=""):
        fallos.append("metadata.txt: changelog sin la version %s" % version)

    # Dentro de `echo "...$(cmd)"` el shell pierde el fallo de cmd.
    with open(os.path.join(RAIZ, ".github", "workflows", "release.yml"),
              encoding="utf-8") as f:
        ordenes = [linea for linea in f if not linea.lstrip().startswith("#")]
    if re.search(r"echo\b.*\$\(python", "".join(ordenes)):
        fallos.append("release.yml: empaquetar.py dentro de un echo")

    for f in fallos:
        print("FAIL", f)
    print("TOTAL: %s" % ("PASS" if not fallos else "%d fallos" % len(fallos)))
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
