# -*- coding: utf-8 -*-
"""Donde estan el Python 2.7 de ArcGIS y el motor (emisor.py).

Sin configurar nada, el plugin funciona solo:
- el motor va DENTRO del plugin (`motor/`, lo copian `empaquetar.py` y
  `deploy.ps1` desde `src/`; no se versiona en `plugin/`);
- el Python 2.7 se lee del registro de ArcGIS 10.5 (`Python10.5\\PythonDir`).

Los ajustes (QSettings `qml2lyr/python27` y `qml2lyr/emisor`) quedan para casos
raros y para desarrollo (apuntar al `src/` del repo). Un ajuste VACIO significa
"automatico". Un ajuste RELLENO que no existe es un error, no un permiso para
caer en silencio a la ruta automatica: el usuario pidio esa ruta por algo.
"""

import os
import re

from qgis.PyQt.QtCore import QSettings

# Solo ArcGIS 10.5: el emisor abre su clave de registro (`Desktop10.5`).
VERSION_ARCGIS = "10.5"
CLAVE_ESRI = r"SOFTWARE\WOW6432Node\ESRI"
CLAVE_PYTHON_ARCGIS = r"SOFTWARE\WOW6432Node\ESRI\Python10.5"
SUBCARPETA_PYTHON = r"ArcGIS10.5\python.exe"
PY27_POR_DEFECTO = r"C:\Python27\ArcGIS10.5\python.exe"

EMISOR_INCLUIDO = os.path.join(os.path.dirname(__file__), "motor", "emisor.py")


class RutaNoValida(Exception):
    """Mensaje listo para enseñar al usuario."""


def detectar_python27():
    """Ruta al python.exe de ArcGIS 10.5, o None si no se encuentra."""
    candidatos = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLAVE_PYTHON_ARCGIS) as k:
            base, _ = winreg.QueryValueEx(k, "PythonDir")
        candidatos.append(os.path.join(base, SUBCARPETA_PYTHON))
    except (ImportError, OSError):
        # Sin winreg (no es Windows) o sin la clave (ArcGIS no instalado, o
        # instalado sin Python): queda la ruta de instalacion por defecto.
        pass
    candidatos.append(PY27_POR_DEFECTO)
    for ruta in candidatos:
        if os.path.isfile(ruta):
            return ruta
    return None


def otras_versiones_arcgis():
    """Versiones de ArcGIS Desktop 10.x instaladas que no son la 10.5."""
    versiones = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLAVE_ESRI) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                m = re.match(r"^Desktop(10\.\d+)$", winreg.EnumKey(k, i))
                if m and m.group(1) != VERSION_ARCGIS:
                    versiones.append(m.group(1))
    except (ImportError, OSError):
        pass  # no es Windows, o no hay nada de ESRI
    return sorted(versiones)


def version_del_python(ruta):
    """`...\\ArcGIS10.8\\python.exe` -> "10.8"; None si la ruta no lo dice."""
    m = re.search(r"ArcGIS(?:x64)?(10\.\d+)", ruta or "")
    return m.group(1) if m else None


def emisor_incluido():
    return EMISOR_INCLUIDO if os.path.isfile(EMISOR_INCLUIDO) else None


def _ajuste(clave):
    valor = QSettings().value(clave, "")
    return (valor or "").strip()


def reglas_remap():
    """Reglas de --remap de los ajustes (`qml2lyr/remap`): una "ORIGEN=DESTINO"
    por linea; las vacias se ignoran. Las valida el motor."""
    texto = QSettings().value("qml2lyr/remap", "") or ""
    return [linea.strip() for linea in texto.splitlines() if linea.strip()]


def plantilla_mxd():
    """Plantilla del modo MXD (`qml2lyr/plantilla`); vacia = la del motor.
    Lanza RutaNoValida si la de los ajustes no existe, antes de elegir la
    salida y de arrancar ArcGIS."""
    plantilla = _ajuste("qml2lyr/plantilla") or None
    if plantilla and not os.path.isfile(plantilla):
        raise RutaNoValida(
            u"La plantilla .mxd de los ajustes no existe:\n%s\n\n"
            u"Corrígela o deja el campo vacío para usar la de ArcGIS."
            % plantilla)
    return plantilla


#: Valores de `qml2lyr/agrupar_wms` (los del motor, `emisor.AGRUPAR_WMS`).
AGRUPAR_WMS = ("grupo", "proyecto")


def agrupar_wms():
    """Modo MXD: juntar en una capa las WMS del mismo servicio
    (`qml2lyr/agrupar_wms`): "grupo", "proyecto" o None (no agrupar, lo de
    siempre). Un valor desconocido cuenta como no agrupar."""
    valor = _ajuste("qml2lyr/agrupar_wms")
    return valor if valor in AGRUPAR_WMS else None


def resolver():
    """(python27, emisor) listos para usar. Lanza RutaNoValida si no hay."""
    py27 = _ajuste("qml2lyr/python27")
    if py27:
        if not os.path.isfile(py27):
            raise RutaNoValida(
                u"El Python de ArcGIS de los ajustes no existe:\n%s\n\n"
                u"Corrígelo o deja el campo vacío para detectarlo solo." % py27)
        version = version_del_python(py27)
        if version and version != VERSION_ARCGIS:
            raise RutaNoValida(
                u"El Python de los ajustes es el de ArcGIS %s:\n%s\n\n"
                u"qml2lyr solo funciona con ArcGIS Desktop %s."
                % (version, py27, VERSION_ARCGIS))
    else:
        py27 = detectar_python27()
        otras = otras_versiones_arcgis() if not py27 else []
        if otras:
            raise RutaNoValida(
                u"En este equipo está instalado ArcGIS Desktop %s, y qml2lyr "
                u"solo funciona con la versión %s."
                % (u", ".join(otras), VERSION_ARCGIS))
        if not py27:
            raise RutaNoValida(
                u"No se encuentra el Python 2.7 de ArcGIS 10.5.\n\n"
                u"qml2lyr necesita ArcGIS Desktop 10.5 instalado en este equipo. "
                u"Si lo está en una ruta no estándar, indica su python.exe en "
                u"«Complementos → qml2lyr → ajustes».")

    emisor = _ajuste("qml2lyr/emisor")
    if emisor:
        if not os.path.isfile(emisor):
            raise RutaNoValida(
                u"El emisor.py de los ajustes no existe:\n%s\n\n"
                u"Corrígelo o deja el campo vacío para usar el motor incluido." % emisor)
    else:
        emisor = emisor_incluido()
        if not emisor:
            raise RutaNoValida(
                u"Falta el motor dentro del plugin:\n%s\n\n"
                u"Reinstala qml2lyr desde el .zip del release. Si lo copiaste a "
                u"mano desde el repositorio, usa plugin\\deploy.ps1, que copia "
                u"también el motor." % EMISOR_INCLUIDO)
    return py27, emisor
