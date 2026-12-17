# -*- coding: utf-8 -*-
"""Textos del informe que el plugin ensena al usuario, sin Qt ni QGIS: asi se
prueban en el CI (tests/test_plugin_informe.py) sin tener QGIS instalado."""

import os


class MxdFallido(object):
    """El ultimo .mxd que el plugin dejo en disco sin pasar la comprobacion.

    El motor no sobrescribe un .mxd, asi que reintentar con el mismo nombre
    chocaba con el que el propio plugin acababa de dejar. Ese si se puede
    sustituir, pero solo si nadie lo ha guardado despues (tamano y fecha)."""

    def __init__(self):
        self._ruta = self._huella = None

    @staticmethod
    def _huella_de(ruta):
        try:
            st = os.stat(ruta)
        except OSError:
            return None
        return st.st_size, st.st_mtime_ns

    def anotar(self, data):
        """Con el JSON de cada exportacion. `mxd_en_disco` solo es cierto si
        el fichero lo escribio esa pasada."""
        self._ruta = self._huella = None
        if not data.get("ok") and data.get("mxd_en_disco"):
            self._ruta = os.path.normcase(os.path.abspath(data["salida"]))
            self._huella = self._huella_de(data["salida"])

    def es(self, ruta):
        return (self._huella is not None
                and os.path.normcase(os.path.abspath(ruta)) == self._ruta
                and self._huella_de(ruta) == self._huella)


def resumen_mxd(data):
    """JSON del modo MXD -> (titulo, texto, ok). Sin Qt: se puede probar."""
    ok = bool(data.get("ok"))
    salida = data.get("salida", u"")
    verif = data.get("verificacion") or {}
    lineas = []
    if ok:
        titulo = u"MXD creado: %s" % os.path.basename(salida)
        lineas.append(u"%s\n%d capas y %d grupos, comprobado reabriéndolo."
                      % (salida, verif.get("capas", 0), verif.get("grupos", 0)))
    elif data.get("mxd_en_disco"):
        # Se guardo, pero algo no cuadra al reabrirlo: el fichero esta ahi.
        titulo = u"MXD creado con problemas: %s" % os.path.basename(salida)
        lineas.append(
            u"%s\nse ha guardado, pero no pasa la comprobación:\n%s\n(%s)\n\n"
            u"Puedes abrirlo en ArcMap para revisarlo. Si vuelves a exportar "
            u"con el mismo nombre sin haberlo modificado, se sustituye."
            % (salida, data.get("error", u"error desconocido"),
               data.get("tipo_error", u"")))
    else:
        titulo = u"No se pudo crear el MXD"
        lineas.append(u"%s\n(%s)" % (data.get("error", u"error desconocido"),
                                      data.get("tipo_error", u"")))
    if data.get("dir_lyr"):
        lineas.append(u"Los .lyr de cada capa: %s" % data["dir_lyr"])
    omitidas = data.get("omitidas") or []
    if omitidas:
        lineas.append(u"")
        lineas.append(u"No entran en el MXD (%d):" % len(omitidas))
        lineas.extend(u"✗ %s: %s" % (o.get("nombre"), o.get("motivo"))
                      for o in omitidas)
    rotas = verif.get("rotas") or []
    if rotas:
        lineas.append(u"")
        lineas.append(u"Fuentes que ArcMap verá rotas en esta máquina (su "
                      u"unidad no existe aquí o es un origen de remap): %d"
                      % len(rotas))
    avisos = [u"• %s" % a for a in data.get("avisos") or []]
    for capa in data.get("capas") or []:
        if capa.get("ok"):
            avisos.extend(u"• [%s] %s" % (capa.get("nombre", u"?"), a)
                          for a in capa.get("avisos") or [])
    if avisos:
        lineas.append(u"")
        lineas.append(u"Avisos (degradaciones respecto a QGIS):")
        lineas.extend(avisos)
    return titulo, u"\n".join(lineas), ok
