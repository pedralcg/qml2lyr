# -*- coding: utf-8 -*-
"""Del `source()` de una capa de QGIS a la ruta que arcpy sabe abrir.

Sin imports de QGIS a proposito: asi lo prueba el CI en Python puro
(`tests/test_plugin_datos.py`). Es el gemelo de `parser_qgis.ruta_dataset`
(el camino `--batch`/`--mxd` del motor): son dos porque son dos runtimes
(py3 de QGIS y py2.7 de ArcGIS). **Lo que se cambie en uno va en el otro.**
"""

import os
import re
import unicodedata

#: Conexiones a base de datos que OGR abre como si fueran una ruta.
_RE_BASE_DE_DATOS = re.compile(u"(?i)^(PG|MySQL|MSSQL|OCI|ODBC|MongoDB):")


def resolver_dato(source):
    """`layer.source()` -> (ruta que arcpy sabe abrir, error legible).

    El `source` de OGR lleva la ruta y, tras `|`, tokens del proveedor:
    `subset=` (la definition query) y `layername=` (la capa dentro de un
    contenedor multicapa). Antes se hacia `source.split("|")[0]` y se
    tiraban los dos: la def-query se perdia (viaja ahora por
    `subsetString()`) y un GeoPackage acababa dando un error criptico de
    arcpy sobre un .gpkg que no puede abrir.

    GeoPackage SI se soporta: arcpy 10.5 abre `ruta.gpkg\\main.<capa>`
    (verificado el 2026-09-20 con MakeFeatureLayer y con una emision
    completa a .lyr). Con un PUNTO en el nombre de la tabla, no: arcpy lo
    toma por el separador de esquema y culpa al dataset (medido el
    2026-09-21). El motor ya lo avisaba en batch; el plugin lo dejaba pasar
    y el usuario veia el ERROR 000732 de arcpy.
    """
    if _RE_BASE_DE_DATOS.match(source):
        # Sin ensenar el origen: lleva la contrasena.
        return None, (
            u"El origen de esta capa es una conexión a base de datos (%s), no "
            u"un fichero que ArcMap pueda abrir por su ruta.\n\nExpórtala a "
            u"shapefile o GeoPackage." % source.split(u":")[0])
    trozos = source.split(u"|")
    ruta = trozos[0]
    layername = None
    for trozo in trozos[1:]:
        if trozo.startswith(u"layername="):
            layername = trozo[len(u"layername="):]
    ext = os.path.splitext(ruta)[1].lower()
    if ext == u".gpkg":
        if not layername:
            return None, (
                u"Esta capa es un GeoPackage pero su origen no dice qué "
                u"capa de dentro usar:\n%s\n\nVuelve a añadirla en QGIS "
                u"eligiéndola en el selector de capas del GeoPackage, o "
                u"expórtala a shapefile." % ruta)
        if u"." in layername:
            return None, (
                u"La capa «%s» del GeoPackage\n%s\nlleva un PUNTO en el "
                u"nombre y ArcMap 10.5 no sabe abrirla: toma el punto por el "
                u"separador entre esquema y tabla.\n\nRenombra la tabla "
                u"dentro del GeoPackage sin puntos, o expórtala a shapefile."
                % (layername, ruta))
        return u"%s\\main.%s" % (ruta, layername), None
    if layername:
        return None, (
            u"Capa multicapa «%s» dentro de:\n%s\n\nSolo se convierten "
            u"shapefile, ráster de fichero y GeoPackage. Expórtala a "
            u"shapefile." % (layername, ruta))
    return ruta, None


#: Nombres que Windows reserva para dispositivos, con o sin extension.
_RE_RESERVADO = re.compile(
    u"(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\\.|$)")


def nombre_fichero(nombre):
    """Nombre de capa -> nombre de fichero seguro.

    Las tildes se transliteran antes de sanear ("Vias", no "V_as") y un nombre
    reservado de Windows lleva un `_` delante: `CON.lyr` no se puede crear.
    Gemela de `parser_qgis.nombre_fichero` (el motor): cambiar las dos.
    """
    plano = u"".join(c for c in unicodedata.normalize("NFKD", nombre or u"capa")
                     if not unicodedata.combining(c))
    limpio = re.sub(u"[^0-9A-Za-z._-]+", u"_", plano).strip(u"_") or u"capa"
    return u"_" + limpio if _RE_RESERVADO.match(limpio) else limpio


def dato_existe(ruta):
    """Un .gpkg resuelto (`x.gpkg\\main.capa`) no es un fichero del
    sistema: lo que tiene que existir es el contenedor."""
    if os.path.exists(ruta):
        return True
    # La ruta resuelta lleva `\` aunque se pruebe fuera de Windows.
    contenedor = ruta.rsplit(u"\\", 1)[0] if u"\\" in ruta else \
        os.path.dirname(ruta)
    return (os.path.splitext(contenedor)[1].lower() == u".gpkg"
            and os.path.exists(contenedor))
