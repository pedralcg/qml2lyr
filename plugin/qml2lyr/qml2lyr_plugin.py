# -*- coding: utf-8 -*-
"""Plugin qml2lyr: "Guardar estilo como .lyr" sobre la capa activa y
"Exportar proyecto a .mxd" (menu Complementos) sobre el proyecto guardado.

Flujo (ADR-001):
  1. Capa activa -> validar que es de fichero (ogr/gdal) y resolver su dato.
  2. `saveNamedStyle` vuelca el estilo vivo a un .qml temporal.
  3. Dialogo de fichero para elegir la salida .lyr.
  4. Subproceso con el Python 2.7 de ArcGIS -> emisor.py --args-json -> JSON.
  5. Reporte en la UI: exito / error / avisos por capa (avisar y saltar).

La definition query NO viaja en el .qml (es una propiedad del proveedor, no del
estilo): se lee aparte con `subsetString()` y se pasa al emisor. Lo mismo el
origen de una capa WMS/WMTS: va aparte, como `servicio` (su `source()`).

El .mxd sale del proyecto GUARDADO en disco (el motor lee el .qgz): con cambios
sin guardar se ofrece guardar. Tarda (~1 min en un proyecto de 26 capas), asi
que corre en una QgsTask y QGIS no se congela.
"""

import os
import re
import tempfile
import unicodedata

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtCore import QSettings
from qgis.PyQt.QtWidgets import QAction, QFileDialog, QMessageBox, QApplication
from qgis.core import QgsApplication, QgsProject, QgsTask, QgsVectorLayer

from .compat_qt import (boton_mensaje, cursor_espera, nivel_mensaje,
                        tarea_sin_flags, tipos_capa)
from .emisor_runner import ejecutar_mxd, ejecutar_qml, EmisorError
from .informe import MxdFallido, resumen_mxd
from .datos import dato_existe, resolver_dato
from . import rutas
from .settings_dialog import SettingsDialog

PLUGIN_DIR = os.path.dirname(__file__)
MENU = u"qml2lyr"


class Qml2LyrPlugin(object):
    def __init__(self, iface):
        self.iface = iface
        self.action_layer = None
        self.action_settings = None
        self.action_mxd = None
        # Referencia viva a la tarea en curso: si se suelta, Python la recoge
        # y QGIS se queda con un puntero colgando.
        self._tarea = None
        self._mxd_fallido = MxdFallido()

    # ------------------------------------------------------------------ ciclo
    def initGui(self):
        icon = QIcon(os.path.join(PLUGIN_DIR, "icon.svg"))

        # Accion en el menu contextual de cada capa (clic derecho en el panel).
        self.action_layer = QAction(
            icon, u"Guardar estilo como .lyr…", self.iface.mainWindow())
        self.action_layer.triggered.connect(self.run)
        for tipo in tipos_capa():
            self.iface.addCustomActionForLayerType(
                self.action_layer, None, tipo, True)

        # Proyecto entero -> .mxd, en el menu Complementos.
        self.action_mxd = QAction(
            icon, u"Exportar proyecto a .mxd…", self.iface.mainWindow())
        self.action_mxd.triggered.connect(self.exportar_mxd)
        self.iface.addPluginToMenu(MENU, self.action_mxd)

        # Accion de ajustes en el menu Complementos.
        self.action_settings = QAction(
            icon, u"qml2lyr: ajustes…", self.iface.mainWindow())
        self.action_settings.triggered.connect(self.abrir_ajustes)
        self.iface.addPluginToMenu(MENU, self.action_settings)

    def unload(self):
        if self.action_layer is not None:
            self.iface.removeCustomActionForLayerType(self.action_layer)
        if self.action_settings is not None:
            self.iface.removePluginMenu(MENU, self.action_settings)
        if self.action_mxd is not None:
            self.iface.removePluginMenu(MENU, self.action_mxd)

    # ------------------------------------------------------------ datasource
    # Viven en `datos.py`, sin QGIS, para que el CI los pruebe.
    _resolver_dato = staticmethod(resolver_dato)
    _dato_existe = staticmethod(dato_existe)

    # ----------------------------------------------------------------- accion
    def run(self):
        layer = self.iface.activeLayer()
        if layer is None:
            self._warn(u"No hay ninguna capa activa. "
                       u"Haz clic sobre la capa en el panel y vuelve a intentarlo.")
            return

        # Capas de fichero (ogr/gdal) y de servicio WMS/WMTS (proveedor wms,
        # que tambien sirve XYZ: ese lo rechaza el motor diciendo por que).
        # memory / PostGIS / WFS no tienen un dato que arcpy pueda abrir.
        prov = layer.dataProvider().name() if layer.dataProvider() else u""
        if prov not in ("ogr", "gdal", "wms"):
            self._warn(
                u"Solo se convierten capas de fichero (shapefile, GeoTIFF…) y "
                u"WMS/WMTS. Esta capa usa el proveedor «%s», que no se puede "
                u"convertir." % prov)
            return

        servicio = layer.source() if prov == "wms" else None
        ruta_dato = None
        if servicio is None:
            ruta_dato, error = self._resolver_dato(layer.source())
            if error:
                self._error(u"Tipo de dato no soportado", error)
                return
            if not self._dato_existe(ruta_dato):
                self._warn(u"No se encuentra el dato de la capa en disco:\n%s"
                           % ruta_dato)
                return

        # Definition query de la capa VIVA. No esta en el .qml (es propiedad
        # del proveedor, no del estilo) y hasta hoy se perdia entera.
        defquery = None
        if isinstance(layer, QgsVectorLayer):
            defquery = layer.subsetString() or None

        try:
            py27, emisor = rutas.resolver()
        except rutas.RutaNoValida as e:
            self._error(u"qml2lyr no está listo", str(e))
            return

        s = QSettings()
        nombre = layer.name()
        sugerido = self._nombre_fichero(nombre) + u".lyr"
        # En un .gpkg, dirname(ruta_dato) es el propio .gpkg y no una carpeta:
        # el dialogo tiene que abrirse en la carpeta que lo contiene. Una capa
        # de servicio no tiene carpeta: la del proyecto.
        if ruta_dato:
            carpeta_dato = os.path.dirname(ruta_dato)
            if not os.path.isdir(carpeta_dato):
                carpeta_dato = os.path.dirname(carpeta_dato)
        else:
            carpeta_dato = QgsProject.instance().homePath() or \
                os.path.expanduser(u"~")
        ultimo_dir = s.value("qml2lyr/ultimo_dir", carpeta_dato)
        salida, _ = QFileDialog.getSaveFileName(
            self.iface.mainWindow(), u"Guardar .lyr como",
            os.path.join(ultimo_dir, sugerido), u"ArcMap layer (*.lyr)")
        if not salida:
            return
        if not salida.lower().endswith(u".lyr"):
            salida += u".lyr"
        s.setValue("qml2lyr/ultimo_dir", os.path.dirname(salida))

        # Volcar el estilo vivo a un .qml temporal.
        tmp_qml = os.path.join(
            tempfile.gettempdir(), u"qml2lyr_%d.qml" % os.getpid())
        try:
            ret = layer.saveNamedStyle(tmp_qml)
            msg = ret[0] if isinstance(ret, (tuple, list)) and ret else u""
        except Exception as e:
            msg = str(e)
        if not os.path.isfile(tmp_qml):
            self._error(u"No se pudo exportar el estilo",
                        u"QGIS no generó el .qml de la capa.\n\n%s" % msg)
            return

        try:
            data = self._convertir(py27, emisor, tmp_qml, ruta_dato, salida,
                                   nombre, defquery, servicio)
        finally:
            try:
                os.remove(tmp_qml)
            except OSError:
                pass
        if data is not None:
            self._mostrar_resultado(data)

    def _convertir(self, py27, emisor, tmp_qml, ruta_dato, salida, nombre,
                   defquery, servicio, sobrescribir=False):
        """Lanza el emisor -> su JSON, o None si ya se ha dicho todo."""
        # El emisor es sincrono y arrancar ArcObjects tarda varios segundos, asi
        # que el hilo de UI se bloquea. No hay progreso real posible sin mover el
        # emisor a un hilo/QProcess; al menos pintamos el mensaje y ponemos el
        # cursor de espera antes de bloquear.
        self.iface.messageBar().pushMessage(
            MENU, u"Generando .lyr… (ArcMap tarda unos segundos en arrancar)",
            level=nivel_mensaje("Info"), duration=3)
        QApplication.setOverrideCursor(cursor_espera())
        QApplication.processEvents()  # fuerza el repintado del mensaje/cursor
        try:
            data = ejecutar_qml(py27, emisor, tmp_qml, ruta_dato, salida,
                                nombre=nombre, defquery=defquery,
                                servicio=servicio, sobrescribir=sobrescribir)
        except EmisorError as e:
            self._error(u"Error al ejecutar el emisor", str(e))
            return None
        finally:
            QApplication.restoreOverrideCursor()

        existentes = data.get("existentes") or []
        if not existentes or sobrescribir:
            return data
        # Estilo por reglas: sale un .lyr por regla, con nombres que el
        # dialogo de guardar no enseno. No se pisan sin preguntar.
        resp = QMessageBox.question(
            self.iface.mainWindow(), u"qml2lyr",
            u"El estilo es por reglas y sale un .lyr por regla. Ya existen:"
            u"\n\n%s\n\n¿Sustituirlos?"
            % u"\n".join(os.path.basename(r) for r in existentes),
            boton_mensaje("Yes") | boton_mensaje("No"))
        if resp != boton_mensaje("Yes"):
            return None
        return self._convertir(py27, emisor, tmp_qml, ruta_dato, salida,
                               nombre, defquery, servicio, sobrescribir=True)

    # -------------------------------------------------------- proyecto a mxd
    def exportar_mxd(self):
        """El proyecto guardado -> .mxd con el mismo arbol de capas."""
        if self._tarea is not None:
            self._warn(u"Ya hay una exportación a .mxd en marcha.")
            return
        proyecto = QgsProject.instance()
        qgz = proyecto.fileName()
        if not qgz:
            self._warn(u"Guarda el proyecto primero: el .mxd se hace a partir "
                       u"del proyecto guardado en disco.")
            return
        if proyecto.isDirty():
            resp = QMessageBox.question(
                self.iface.mainWindow(), u"qml2lyr",
                u"El proyecto tiene cambios sin guardar y el .mxd se hace a "
                u"partir del fichero en disco.\n\n¿Guardar ahora?",
                boton_mensaje("Save") | boton_mensaje("Ignore")
                | boton_mensaje("Cancel"))
            if resp == boton_mensaje("Cancel"):
                return
            if resp == boton_mensaje("Save") and not proyecto.write():
                self._error(u"No se pudo guardar el proyecto",
                            proyecto.error())
                return

        try:
            py27, emisor = rutas.resolver()
            plantilla = rutas.plantilla_mxd()
        except rutas.RutaNoValida as e:
            self._error(u"qml2lyr no está listo", str(e))
            return

        sugerido = os.path.splitext(qgz)[0] + u".mxd"
        salida, _ = QFileDialog.getSaveFileName(
            self.iface.mainWindow(), u"Exportar proyecto a .mxd", sugerido,
            u"ArcMap (*.mxd)")
        if not salida:
            return
        if not salida.lower().endswith(u".mxd"):
            salida += u".mxd"
        if self._mxd_fallido.es(salida):
            # Reintento sobre el .mxd que dejo una exportacion fallida y que
            # nadie ha tocado: se sustituye (el dialogo ya lo pregunto).
            try:
                os.remove(salida)
            except OSError as e:
                self._error(u"qml2lyr", u"No se puede sustituir %s.\n\nSi "
                            u"está abierto en ArcMap, ciérralo.\n\n%s"
                            % (salida, e))
                return
        if os.path.exists(salida):
            # El dialogo ya pregunto si sobrescribir, pero el motor no
            # sobrescribe a proposito (un .mxd a mano no se pisa): se dice
            # antes de lanzar nada.
            self._error(u"qml2lyr", u"%s ya existe.\n\nqml2lyr no sobrescribe "
                        u"un .mxd: elige otro nombre o borra el existente."
                        % salida)
            return

        remap = rutas.reglas_remap()
        agrupar = rutas.agrupar_wms()
        self._tarea = TareaMxd(py27, emisor, qgz, salida, plantilla, remap,
                               agrupar,
                               self._fin_mxd)
        QgsApplication.taskManager().addTask(self._tarea)
        self.iface.messageBar().pushMessage(
            MENU, u"Exportando el proyecto a %s… (en segundo plano)"
            % os.path.basename(salida), level=nivel_mensaje("Info"),
            duration=5)

    def _fin_mxd(self, data, error):
        self._tarea = None
        if error:
            self._error(u"Error al exportar a .mxd", error)
            return
        self._mxd_fallido.anotar(data)
        titulo, texto, ok = resumen_mxd(data)
        self.iface.messageBar().pushMessage(
            MENU, titulo, level=nivel_mensaje("Success" if ok else "Critical"),
            duration=10)
        if ok:
            QMessageBox.information(self.iface.mainWindow(),
                                    u"qml2lyr: " + titulo, texto)
        else:
            self._error(u"qml2lyr: " + titulo, texto)

    def abrir_ajustes(self):
        dlg = SettingsDialog(self.iface.mainWindow())
        # exec_ en Qt5, exec en Qt6.
        (dlg.exec_ if hasattr(dlg, "exec_") else dlg.exec)()

    # --------------------------------------------------------------- reportes
    def _mostrar_resultado(self, data):
        # Fallo global de parseo del .qml (sin capas).
        if not data.get("capas"):
            self._error(
                u"No se pudo convertir el estilo",
                u"%s\n(%s)" % (data.get("error", u"error desconocido"),
                               data.get("tipo_error", u"")))
            return

        capas = data.get("capas", [])
        oks = [c for c in capas if c.get("ok")]
        fallos = [c for c in capas if not c.get("ok")]

        if oks and not fallos:
            nivel = nivel_mensaje("Success")
            resumen = u"Generado: %s" % u", ".join(
                os.path.basename(c.get("salida", u"")) for c in oks)
        elif oks and fallos:
            nivel = nivel_mensaje("Warning")
            resumen = u"%d capa(s) generada(s), %d con error." % (len(oks), len(fallos))
        else:
            nivel = nivel_mensaje("Critical")
            resumen = u"No se generó ningún .lyr."

        detalle = []
        for c in fallos:
            detalle.append(u"✗ %s: %s" % (c.get("nombre", u"?"), c.get("error", u"")))
        avisos = []
        for c in capas:
            for a in c.get("avisos", []):
                avisos.append(u"• [%s] %s" % (c.get("nombre", u"?"), a))
        # Avisos globales del emisor (p.ej. un temporal que no se pudo borrar).
        for a in data.get("avisos", []):
            avisos.append(u"• %s" % a)
        if avisos:
            detalle.append(u"")
            detalle.append(u"Avisos (degradaciones respecto a QGIS):")
            detalle.extend(avisos)

        self.iface.messageBar().pushMessage(MENU, resumen, level=nivel, duration=8)
        if detalle:
            texto = u"\n".join(detalle)
            if fallos:
                self._error(u"qml2lyr: resultado", texto)
            else:
                QMessageBox.information(self.iface.mainWindow(),
                                        u"qml2lyr: avisos", texto)

    def _warn(self, texto):
        self.iface.messageBar().pushMessage(MENU, texto,
                                            level=nivel_mensaje("Warning"),
                                            duration=7)

    def _error(self, titulo, texto):
        QMessageBox.critical(self.iface.mainWindow(), titulo, texto)

    @staticmethod
    def _nombre_fichero(nombre):
        # Mismo saneado que emisor._nombre_fichero (otro runtime): las tildes
        # se transliteran antes ("Vias", no "V_as").
        plano = "".join(c for c in unicodedata.normalize("NFKD", nombre or "capa")
                        if not unicodedata.combining(c))
        limpio = re.sub(r"[^0-9A-Za-z._-]+", "_", plano).strip("_")
        return limpio or "capa"


class TareaMxd(QgsTask):
    """El subproceso del modo MXD en segundo plano. `al_terminar(data, error)`
    se llama en el hilo principal (desde `finished`), que es donde se puede
    tocar la interfaz.

    Cancelar no corta el subproceso (ArcObjects no tiene por donde): la tarea
    no se ofrece como cancelable."""

    def __init__(self, py27, emisor, qgz, salida, plantilla, remap, agrupar,
                 al_terminar):
        QgsTask.__init__(self, u"qml2lyr: exportar a .mxd", tarea_sin_flags())
        self._args = (py27, emisor, qgz, salida, plantilla, remap, agrupar)
        self._al_terminar = al_terminar
        self._data = None
        self._error = None

    def run(self):
        py27, emisor, qgz, salida, plantilla, remap, agrupar = self._args
        try:
            self._data = ejecutar_mxd(py27, emisor, qgz, salida,
                                      plantilla=plantilla, remap=remap,
                                      agrupar_wms=agrupar)
        except EmisorError as e:
            self._error = str(e)
        except Exception as e:  # nunca callar: se muestra al terminar
            self._error = u"%s: %s" % (type(e).__name__, e)
        return True

    def finished(self, resultado):
        self._al_terminar(self._data, self._error)

