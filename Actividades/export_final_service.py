"""Generación del Informe Final de actividades.

El informe reproduce el formato del archivo institucional
``INFORME DE ACTIVIDADES - FINAL.xlsx``:

- cabecera con los datos del contrato;
- una fila por cada actividad registrada (no un resumen de cantidades);
- el texto de la actividad conserva su numeral (1., 2., 3. ...);
- un subtotal ``ACTIVIDADES: N`` al terminar cada grupo de actividad;
- un ``TOTAL ACTIVIDADES: N`` al final;
- bloque de firmas (fecha de informe, contratista, Vo Bo y supervisor).

Se usa la plantilla ``INFORME DE ACTIVIDADES - copia.xlsx`` para conservar
el diseño institucional (logos, anchos, combinaciones y bordes).
"""

import os
import re
import unicodedata
from collections import Counter
from datetime import datetime

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, Side

from config import TEMPLATE_EXCEL, logger
from export_service import _neutralizar_formula
from utils import medir_tiempo


MESES_ES = [
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
]

COLUMNAS_DETALLE = [
    "TIPO DE ACTIVIDAD",
    "FECHA",
    "DEPENDENCIA",
    "SOLICITANTE",
    "TIPO DE SOLICITUD",
    "MEDIO DE SOLICITUD",
    "CUMPLIDO",
    "FECHA ATENCIÓN",
    "OBSERVACIONES",
]

# Anchos tomados del archivo institucional final.
ANCHOS_COLUMNAS = {
    "A": 37.86,
    "B": 9.86,
    "C": 12.14,
    "D": 15.43,
    "E": 14.71,
    "F": 15.14,
    "G": 10.86,
    "H": 11.71,
    "I": 62.0,
}

_BORDE_FINO = Border(
    left=Side(style="thin", color="FF000000"),
    right=Side(style="thin", color="FF000000"),
    top=Side(style="thin", color="FF000000"),
    bottom=Side(style="thin", color="FF000000"),
)


def _texto(valor):
    """Convierte un valor de la base en texto limpio de una sola línea."""
    if valor is None:
        return ""
    try:
        if pd.isna(valor):
            return ""
    except (TypeError, ValueError):
        pass
    texto = str(valor).replace("\t", " ").replace("\r", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", texto).strip()


def _clave_actividad(valor):
    """Clave para agrupar variantes de una misma actividad.

    Ignora el numeral inicial, mayúsculas, tildes y espacios repetidos.
    """
    texto = _texto(valor).lower()
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"^\s*\d+\s*[\.\)\-]\s*", "", texto)
    return re.sub(r"\s+", " ", texto).strip()


def _numeral_actividad(valor):
    """Número del numeral inicial de la actividad (1., 2., 3. ...)."""
    coincidencia = re.match(r"^\s*(\d+)\s*[\.\)\-]", _texto(valor))
    return int(coincidencia.group(1)) if coincidencia else 9999


def _etiqueta_actividad(valor):
    """Texto de la actividad con el numeral normalizado (``1. Texto``)."""
    texto = _texto(valor)
    texto = re.sub(r"^(\d+)\s*[\.\)\-]\s*", r"\1. ", texto)
    return texto


def _normalizar_cumplido(valor):
    """Unifica el cumplimiento en ``Sí``, ``No`` o ``En proceso``."""
    texto = _texto(valor)
    clave = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    if "proceso" in clave:
        return "En proceso"
    if clave in {"si", "s", "cumplido", "cumplida", "resuelto", "resuelta", "ok"}:
        return "Sí"
    if re.match(r"^si\b", clave):
        return "Sí"
    if clave in {"no", "n", "pendiente", "sin cumplir", "no cumplido", "no cumplida"}:
        return "No"
    if re.match(r"^no\b", clave):
        return "No"
    return texto or "No"


def _fecha_excel(valor):
    """Devuelve una fecha de Excel (sin hora) o el texto si no se puede leer."""
    if valor is None:
        return None
    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(valor, str) and not valor.strip():
        return None
    # Las fechas ISO (2026-09-01) no deben interpretarse con día primero; las
    # fechas colombianas (05/01/2026) sí.
    if isinstance(valor, str) and re.match(r"^\s*\d{4}-\d{2}-\d{2}", valor):
        fecha = pd.to_datetime(valor, errors="coerce")
    else:
        fecha = pd.to_datetime(valor, errors="coerce", dayfirst=True)
    if pd.isna(fecha):
        return _texto(valor)
    return fecha.normalize().to_pydatetime()


def _serie_fechas(serie):
    """Convierte una columna de fechas sin mezclar formatos ISO y colombianos."""
    try:
        if pd.api.types.is_datetime64_any_dtype(serie):
            return pd.to_datetime(serie, errors="coerce")
        muestra = serie.dropna().astype(str)
        if not muestra.empty and muestra.str.match(r"^\s*\d{4}-\d{2}-\d{2}").all():
            return pd.to_datetime(serie, errors="coerce")
        return pd.to_datetime(serie, errors="coerce", dayfirst=True)
    except (TypeError, ValueError):
        return pd.Series(pd.NaT, index=serie.index)


def _columna_fecha(df):
    for columna in ("_FECHA_FILTRO", "FECHA ATENCIÓN", "FECHA"):
        if columna in df.columns:
            return columna
    return None


def _rango_fechas_largo(df):
    """Rango en el formato ``22 de Noviembre de 2025 al 22 de Diciembre de 2025``."""
    columna = _columna_fecha(df)
    if not columna or df.empty:
        return "N/A"
    fechas = _serie_fechas(df[columna]).dropna()
    if fechas.empty:
        return "N/A"

    def _fecha_larga(fecha):
        return f"{fecha.day} de {MESES_ES[fecha.month - 1]} de {fecha.year}"

    minima = fechas.min().date()
    maxima = fechas.max().date()
    if minima == maxima:
        return _fecha_larga(minima)
    return f"{_fecha_larga(minima)} al {_fecha_larga(maxima)}"


def _mes_informe(df):
    """Mes y año que se escriben en ``Fecha de informe``."""
    columna = _columna_fecha(df)
    if columna:
        fechas = _serie_fechas(df[columna]).dropna()
        if not fechas.empty:
            fecha = fechas.max()
            return f"{MESES_ES[fecha.month - 1]} {fecha.year}"
    hoy = datetime.now()
    return f"{MESES_ES[hoy.month - 1]} {hoy.year}"


def _titulo_hoja(df):
    """Nombre de la hoja como en el archivo modelo: ``Informe Noviembre 25``."""
    columna = _columna_fecha(df)
    if columna:
        fechas = _serie_fechas(df[columna]).dropna()
        if not fechas.empty:
            fecha = fechas.max()
            return f"Informe {MESES_ES[fecha.month - 1]} {fecha.year % 100:02d}"
    hoy = datetime.now()
    return f"Informe {MESES_ES[hoy.month - 1]} {hoy.year % 100:02d}"


def _etiqueta_grupo(subconjunto):
    """Elige la etiqueta más representativa del grupo, conservando el numeral."""
    etiquetas = [e for e in subconjunto["_ACT_ETIQUETA"].tolist() if e]
    if not etiquetas:
        return ""
    conteo = Counter(etiquetas)

    def _prioridad(etiqueta):
        tiene_numeral = 1 if re.match(r"^\d+\.\s", etiqueta) else 0
        return (tiene_numeral, conteo[etiqueta], -len(etiqueta))

    return max(conteo, key=_prioridad)


def _cargar_plantilla():
    """Carga la plantilla institucional y devuelve el libro abierto."""
    rutas = [
        TEMPLATE_EXCEL,
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "INFORME DE ACTIVIDADES - copia.xlsx"),
        os.path.join(os.getcwd(), "INFORME DE ACTIVIDADES - copia.xlsx"),
    ]
    for ruta in rutas:
        if ruta and os.path.exists(ruta):
            return openpyxl.load_workbook(ruta)
    raise FileNotFoundError("No se encontró la plantilla del informe de actividades")


def _escribir_encabezado(ws, df, contrato_data):
    """Completa los datos del contrato en las filas 2 a 6."""
    contrato = contrato_data or {}

    def _valor(clave):
        return _neutralizar_formula(_texto(contrato.get(clave)).upper())

    ws["C2"] = _valor("nro")
    ws["C3"] = _valor("objeto")
    ws["C4"] = _valor("nombre")
    ws["C5"] = _neutralizar_formula(_texto(contrato.get("cedula")))
    ws["C6"] = _rango_fechas_largo(df)

    # La cédula se conserva como texto para no perder ceros iniciales.
    ws["C5"].number_format = "@"


def _preparar_filas(df):
    """Normaliza el DataFrame y devuelve los grupos en orden contractual."""
    trabajo = df.copy()
    total = len(trabajo)

    if "TIPO DE ACTIVIDAD" in trabajo.columns:
        actividades = trabajo["TIPO DE ACTIVIDAD"]
    else:
        actividades = pd.Series([""] * total, index=trabajo.index)
    trabajo["_ACT_CLAVE"] = actividades.map(_clave_actividad)
    trabajo["_ACT_NUM"] = actividades.map(_numeral_actividad)
    trabajo["_ACT_ETIQUETA"] = actividades.map(_etiqueta_actividad)

    columna_fecha = _columna_fecha(trabajo)
    if columna_fecha:
        trabajo["_FECHA_DT"] = _serie_fechas(trabajo[columna_fecha])
    else:
        trabajo["_FECHA_DT"] = pd.NaT
    trabajo["_ORDEN"] = pd.to_numeric(
        trabajo["ID"] if "ID" in trabajo.columns else pd.Series([0] * total, index=trabajo.index),
        errors="coerce",
    ).fillna(0)

    trabajo = trabajo.sort_values(
        by=["_ACT_NUM", "_ACT_CLAVE", "_FECHA_DT", "_ORDEN"],
        na_position="last",
        kind="stable",
    )

    grupos = []
    for clave, subconjunto in trabajo.groupby("_ACT_CLAVE", sort=False):
        if not clave:
            continue
        subconjunto = subconjunto.sort_values(
            by=["_FECHA_DT", "_ORDEN"], na_position="last", kind="stable"
        )
        grupos.append((clave, subconjunto))
    return grupos


def _estilo_dato(celda, columna):
    """Aplica el estilo de las filas de detalle del archivo institucional."""
    celda.border = _BORDE_FINO
    celda.font = Font(name="Calibri", size=11)
    if columna == 1:
        celda.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    else:
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _estilo_fila_resumen(celda, columna, total=False):
    celda.border = _BORDE_FINO
    celda.font = Font(
        name="Arial" if total else "Calibri",
        size=10,
        bold=(total or columna == 1),
    )
    celda.alignment = Alignment(
        horizontal="center" if total else ("left" if columna == 1 else "center"),
        vertical="center",
        wrap_text=True,
    )


@medir_tiempo
def generar_informe_final_resumen(df, output_path, contrato_data=None, usuario=None):
    """Genera el Informe Final detallado de actividades.

    ``df`` debe traer las columnas de :data:`COLUMNAS_DETALLE` (las mismas que
    entrega ``cargar_registros``). El resultado se guarda en ``output_path``.
    """
    try:
        logger.info(f"Generando Informe Final detallado. Registros iniciales: {len(df)}")

        if df is None or df.empty:
            logger.warning("Generar Informe Final: DataFrame vacío")
            return False

        # --- FILTRO POR USUARIO ---
        if usuario and "USUARIO" in df.columns:
            df = df[df["USUARIO"] == usuario].copy()
            logger.info(f"Reporte Final: Filtrado para usuario '{usuario}'. Registros: {len(df)}")

        if df.empty:
            logger.warning(f"Reporte Final: No hay registros para el usuario '{usuario}'.")
            return False

        grupos = _preparar_filas(df)
        if not grupos:
            logger.warning("Reporte Final: no hay actividades válidas para el informe.")
            return False

        total_registros = sum(len(subconjunto) for _, subconjunto in grupos)
        cantidad_grupos = len(grupos)

        wb = _cargar_plantilla()
        ws = wb.active

        # Datos del contrato en la cabecera.
        _escribir_encabezado(ws, df, contrato_data)

        # --- PRESERVAR EL BLOQUE DE FIRMAS ---
        fila_firma = 9
        for fila in range(8, min(ws.max_row, 30) + 1):
            valor = _texto(ws.cell(row=fila, column=1).value)
            if "fecha de informe" in valor.lower():
                fila_firma = fila
                break

        firmas_merges = []
        firmas_alturas = {}
        for rango in list(ws.merged_cells.ranges):
            if rango.min_row >= fila_firma:
                firmas_merges.append(
                    (rango.min_row, rango.min_col, rango.max_row, rango.max_col)
                )
                try:
                    ws.unmerge_cells(str(rango))
                except Exception:
                    pass
        for fila in range(fila_firma, min(ws.max_row, fila_firma + 5) + 1):
            altura = ws.row_dimensions[fila].height
            if altura is not None:
                firmas_alturas[fila] = altura

        # --- INSERTAR FILAS ---
        # Una fila por registro + una fila de subtotal por grupo. La fila 8
        # original de la plantilla queda disponible para el TOTAL ACTIVIDADES.
        filas_insertar = total_registros + cantidad_grupos
        ws.insert_rows(8, amount=filas_insertar)

        # Reubicar las combinaciones y alturas del bloque de firmas.
        for min_row, min_col, max_row, max_col in firmas_merges:
            try:
                ws.merge_cells(
                    start_row=min_row + filas_insertar,
                    start_column=min_col,
                    end_row=max_row + filas_insertar,
                    end_column=max_col,
                )
            except Exception:
                pass
        for fila, altura in firmas_alturas.items():
            ws.row_dimensions[fila + filas_insertar].height = altura

        # --- ESCRIBIR DETALLE Y SUBTOTALES ---
        fila_actual = 8
        for _, subconjunto in grupos:
            etiqueta = _etiqueta_grupo(subconjunto)
            for _, registro in subconjunto.iterrows():
                valores = [
                    etiqueta,
                    _fecha_excel(registro.get("FECHA")),
                    _texto(registro.get("DEPENDENCIA")),
                    _texto(registro.get("SOLICITANTE")),
                    _texto(registro.get("TIPO DE SOLICITUD")),
                    _texto(registro.get("MEDIO DE SOLICITUD")),
                    _normalizar_cumplido(registro.get("CUMPLIDO")),
                    _fecha_excel(registro.get("FECHA ATENCIÓN")),
                    _texto(registro.get("OBSERVACIONES")),
                ]
                for columna, valor in enumerate(valores, start=1):
                    celda = ws.cell(row=fila_actual, column=columna)
                    if columna in (2, 8):
                        celda.value = valor
                        celda.number_format = "dd-mmm-yy"
                    else:
                        celda.value = _neutralizar_formula(valor)
                        if columna == 7:
                            celda.number_format = "@"
                    _estilo_dato(celda, columna)
                ws.row_dimensions[fila_actual].height = 120
                fila_actual += 1

            # Subtotal del grupo.
            for columna in range(1, 10):
                celda = ws.cell(row=fila_actual, column=columna)
                _estilo_fila_resumen(celda, columna)
            ws.cell(row=fila_actual, column=1, value=f"ACTIVIDADES: {len(subconjunto)}")
            ws.row_dimensions[fila_actual].height = 18
            fila_actual += 1

        # --- TOTAL GENERAL ---
        try:
            ws.merge_cells(
                start_row=fila_actual, start_column=1, end_row=fila_actual, end_column=2
            )
        except Exception:
            pass
        for columna in range(1, 10):
            celda = ws.cell(row=fila_actual, column=columna)
            _estilo_fila_resumen(celda, columna, total=True)
        ws.cell(
            row=fila_actual, column=1, value=f"TOTAL ACTIVIDADES: {total_registros}"
        )
        ws.row_dimensions[fila_actual].height = 25.5

        # --- BLOQUE DE FIRMAS ---
        fila_firmas = fila_firma + filas_insertar
        datos_firma = [
            ("Fecha de informe:  ", _mes_informe(df)),
            ("Elaborado por:     ", _texto((contrato_data or {}).get("nombre")).upper()),
            ("Contratista", ""),
            ("Vo Bo:", _texto((contrato_data or {}).get("supervisor")).upper()),
            ("Supervisor contrato", ""),
        ]
        for desplazamiento, (etiqueta, valor) in enumerate(datos_firma):
            fila = fila_firmas + desplazamiento
            for columna in range(1, 10):
                celda = ws.cell(row=fila, column=columna)
                celda.border = _BORDE_FINO
                celda.font = Font(name="Arial", size=10, bold=True)
                celda.alignment = Alignment(
                    horizontal="left", vertical="top", wrap_text=True
                )
            ws.cell(row=fila, column=1, value=etiqueta)
            ws.cell(row=fila, column=2, value=valor)
            ws.row_dimensions[fila].height = 30

        # La plantilla conserva filas vacías con formato después de las firmas.
        # Se eliminan para que el informe termine en el bloque de firmas.
        ultima_fila = fila_firmas + len(datos_firma) - 1
        for fila in range(ws.max_row, ultima_fila, -1):
            if any(
                ws.cell(row=fila, column=columna).value not in (None, "")
                for columna in range(1, ws.max_column + 1)
            ):
                ultima_fila = fila
                break
        if ws.max_row > ultima_fila:
            ws.delete_rows(ultima_fila + 1, ws.max_row - ultima_fila)

        # Nombre de la hoja como en el archivo modelo.
        ws.title = _titulo_hoja(df)[:31]

        # Anchos del archivo institucional.
        for columna, ancho in ANCHOS_COLUMNAS.items():
            ws.column_dimensions[columna].width = ancho

        wb.save(output_path)
        logger.info(
            f"Informe Final generado: {total_registros} registros, "
            f"{cantidad_grupos} grupos de actividad."
        )
        return True
    except Exception as e:
        logger.exception(f"Error generando informe final: {e}")
        return False


def _estilo_resumen_encabezado(celda):
    celda.border = _BORDE_FINO
    celda.font = Font(name="Calibri", size=14, bold=False)
    celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _estilo_resumen_dato(celda, columna):
    celda.border = _BORDE_FINO
    celda.font = Font(name="Calibri", size=14, bold=(columna == 6))
    celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _estilo_resumen_total(celda, columna):
    celda.border = _BORDE_FINO
    celda.font = Font(name="Calibri", size=14, bold=(columna == 6))
    celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


@medir_tiempo
def generar_informe_final_cantidades(df, output_path, contrato_data=None, usuario=None):
    """Genera el Informe Final resumido: cada actividad y cuántas veces se hizo.

    Formato tipo "Resumido 25": una fila por tipo de actividad con la columna
    CANTIDAD y un TOTAL ACTIVIDADES al final.
    """
    try:
        logger.info(f"Generando Informe Final por cantidades. Registros iniciales: {len(df)}")

        if df is None or df.empty:
            logger.warning("Generar Informe Final cantidades: DataFrame vacío")
            return False

        if usuario and "USUARIO" in df.columns:
            df = df[df["USUARIO"] == usuario].copy()
            logger.info(f"Reporte Final cantidades: Filtrado para usuario '{usuario}'. Registros: {len(df)}")

        if df.empty:
            logger.warning(f"Reporte Final cantidades: No hay registros para el usuario '{usuario}'.")
            return False

        grupos = _preparar_filas(df)
        if not grupos:
            logger.warning("Reporte Final cantidades: no hay actividades válidas para el informe.")
            return False

        totales = [(_etiqueta_grupo(subconjunto), len(subconjunto)) for _, subconjunto in grupos]
        total_registros = sum(cantidad for _, cantidad in totales)

        wb = _cargar_plantilla()
        ws = wb.active
        _escribir_encabezado(ws, df, contrato_data)

        # Ubicar bloque de firmas.
        fila_firma = 9
        for fila in range(8, min(ws.max_row, 30) + 1):
            if "fecha de informe" in _texto(ws.cell(row=fila, column=1).value).lower():
                fila_firma = fila
                break

        firmas_merges = []
        firmas_alturas = {}
        for rango in list(ws.merged_cells.ranges):
            if rango.min_row >= fila_firma:
                firmas_merges.append((rango.min_row, rango.min_col, rango.max_row, rango.max_col))
                try:
                    ws.unmerge_cells(str(rango))
                except Exception:
                    pass
        for fila in range(fila_firma, min(ws.max_row, fila_firma + 5) + 1):
            altura = ws.row_dimensions[fila].height
            if altura is not None:
                firmas_alturas[fila] = altura

        # Una fila por actividad + una fila de total. La fila 8 de la plantilla
        # queda para la primera actividad.
        filas_necesarias = len(totales) + 1
        filas_extra = max(0, filas_necesarias - 1)
        if filas_extra:
            ws.insert_rows(8, amount=filas_extra)

        desplazamiento = filas_extra
        for min_row, min_col, max_row, max_col in firmas_merges:
            try:
                ws.merge_cells(start_row=min_row + desplazamiento, start_column=min_col,
                               end_row=max_row + desplazamiento, end_column=max_col)
            except Exception:
                pass
        for fila, altura in firmas_alturas.items():
            ws.row_dimensions[fila + desplazamiento].height = altura

        # Encabezado resumido.
        for rango in list(ws.merged_cells.ranges):
            if rango.min_row == 7 and rango.max_row == 7:
                try:
                    ws.unmerge_cells(str(rango))
                except Exception:
                    pass
        for col in range(1, 11):
            celda = ws.cell(row=7, column=col)
            celda.value = None
            _estilo_resumen_encabezado(celda)
        ws.cell(row=7, column=1, value="TIPO DE ACTIVIDAD")
        ws.cell(row=7, column=6, value="CANTIDAD")
        ws.merge_cells(start_row=7, start_column=1, end_row=7, end_column=5)
        ws.merge_cells(start_row=7, start_column=6, end_row=7, end_column=10)
        for col in range(1, 11):
            _estilo_resumen_encabezado(ws.cell(row=7, column=col))
        ws.row_dimensions[7].height = 18.75

        # Filas de actividades.
        fila_actual = 8
        for etiqueta, cantidad in totales:
            for rango in list(ws.merged_cells.ranges):
                if rango.min_row == fila_actual and rango.max_row == fila_actual:
                    try:
                        ws.unmerge_cells(str(rango))
                    except Exception:
                        pass
            ws.cell(row=fila_actual, column=1, value=_neutralizar_formula(etiqueta))
            ws.cell(row=fila_actual, column=6, value=cantidad)
            ws.merge_cells(start_row=fila_actual, start_column=1, end_row=fila_actual, end_column=5)
            ws.merge_cells(start_row=fila_actual, start_column=6, end_row=fila_actual, end_column=10)
            for col in range(1, 11):
                _estilo_resumen_dato(ws.cell(row=fila_actual, column=col), col)
            ws.row_dimensions[fila_actual].height = 18.75
            fila_actual += 1

        # Total.
        for rango in list(ws.merged_cells.ranges):
            if rango.min_row == fila_actual and rango.max_row == fila_actual:
                try:
                    ws.unmerge_cells(str(rango))
                except Exception:
                    pass
        ws.cell(row=fila_actual, column=1, value="TOTAL ACTIVIDADES")
        ws.cell(row=fila_actual, column=6, value=total_registros)
        ws.merge_cells(start_row=fila_actual, start_column=1, end_row=fila_actual, end_column=5)
        ws.merge_cells(start_row=fila_actual, start_column=6, end_row=fila_actual, end_column=10)
        for col in range(1, 11):
            _estilo_resumen_total(ws.cell(row=fila_actual, column=col), col)
        ws.row_dimensions[fila_actual].height = 18.75

        # Firmas.
        fila_firmas = fila_firma + desplazamiento
        datos_firma = [
            ("Fecha de informe:  ", _mes_informe(df)),
            ("Elaborado por:     ", _texto((contrato_data or {}).get("nombre")).upper()),
            ("Contratista", ""),
            ("Vo Bo:", _texto((contrato_data or {}).get("supervisor")).upper()),
            ("Supervisor contrato", ""),
        ]
        for i, (etiqueta, valor) in enumerate(datos_firma):
            fila = fila_firmas + i
            for col in range(1, 11):
                celda = ws.cell(row=fila, column=col)
                celda.border = _BORDE_FINO
                celda.font = Font(name="Arial", size=10, bold=True)
                celda.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            ws.cell(row=fila, column=1, value=etiqueta)
            ws.cell(row=fila, column=2, value=valor)
            ws.row_dimensions[fila].height = 30

        ultima_fila = fila_firmas + len(datos_firma) - 1
        for fila in range(ws.max_row, ultima_fila, -1):
            if any(ws.cell(row=fila, column=col).value not in (None, "") for col in range(1, ws.max_column + 1)):
                ultima_fila = fila
                break
        if ws.max_row > ultima_fila:
            ws.delete_rows(ultima_fila + 1, ws.max_row - ultima_fila)

        ws.title = _titulo_hoja(df)[:31]
        for columna, ancho in ANCHOS_COLUMNAS.items():
            ws.column_dimensions[columna].width = ancho
        ws.column_dimensions["A"].width = 37.86
        ws.column_dimensions["F"].width = 13.0
        ws.column_dimensions["G"].width = 13.0
        ws.column_dimensions["H"].width = 4.57
        ws.column_dimensions["I"].width = 6.14
        ws.column_dimensions["J"].width = 8.0

        wb.save(output_path)
        logger.info(
            f"Informe Final cantidades generado: {total_registros} registros, {len(totales)} actividades."
        )
        return True
    except Exception as e:
        logger.exception(f"Error generando informe final por cantidades: {e}")
        return False
