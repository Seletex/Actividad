"""Pruebas del Informe Final detallado de actividades.

El formato esperado es el del archivo institucional
``INFORME DE ACTIVIDADES - FINAL.xlsx``: una fila por registro, agrupada por
actividad y con subtotales ``ACTIVIDADES: N`` en lugar de una columna de
cantidades.
"""

from datetime import datetime

import openpyxl
import pandas as pd

from export_final_service import generar_informe_final_resumen


CONTRATO = {
    "nro": "CT-2026-99",
    "objeto": "Prestación de servicios de apoyo tecnológico",
    "nombre": "ANA PRUEBA",
    "cedula": "123456789",
    "supervisor": "CARLOS SUPERVISOR",
}

ETIQUETAS_FIRMA = (
    "Fecha de informe:",
    "Elaborado por:",
    "Contratista",
    "Vo Bo:",
    "Supervisor contrato",
)


def _dataframe(actividades, fechas):
    return pd.DataFrame({
        "TIPO DE ACTIVIDAD": actividades,
        "FECHA": fechas,
        "USUARIO": ["admin"] * len(actividades),
    })


def _generar(tmp_path, df, usuario=None):
    salida = tmp_path / "informe_final.xlsx"
    assert generar_informe_final_resumen(
        df, str(salida), contrato_data=CONTRATO, usuario=usuario
    )
    assert salida.exists()
    return openpyxl.load_workbook(salida).active


def _valor(ws, fila, columna=1):
    return str(ws.cell(row=fila, column=columna).value or "").strip()


def _filas_con(ws, predijo):
    return [
        fila for fila in range(1, ws.max_row + 1)
        if predijo(_valor(ws, fila))
    ]


def _etiqueta_en(ws, etiqueta):
    filas = _filas_con(ws, lambda valor: valor.startswith(etiqueta))
    assert filas, f"No se encontró la etiqueta {etiqueta!r}"
    return filas[0]


def test_llena_contrato_y_conserva_firmas(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        ["Soporte Técnico", "Mantenimiento", "Red"],
        [datetime(2026, 1, 5), datetime(2026, 2, 10), datetime(2026, 3, 15)],
    ))

    assert ws["C2"].value == CONTRATO["nro"]
    assert ws["C3"].value.upper() == CONTRATO["objeto"].upper()
    assert ws["C4"].value == CONTRATO["nombre"]
    assert ws["C5"].value == CONTRATO["cedula"]
    assert ws["C6"].value == "5 de Enero de 2026 al 15 de Marzo de 2026"
    assert ws.title == "Informe Marzo 26"

    for etiqueta in ETIQUETAS_FIRMA:
        assert _etiqueta_en(ws, etiqueta) is not None

    fila_elaborado = _etiqueta_en(ws, "Elaborado por:")
    fila_vobo = _etiqueta_en(ws, "Vo Bo:")
    assert ws.cell(row=fila_elaborado, column=2).value == CONTRATO["nombre"]
    assert ws.cell(row=fila_vobo, column=2).value == CONTRATO["supervisor"]

    # El nombre del supervisor solo debe aparecer una vez (en "Vo Bo").
    apariciones = [
        c.coordinate
        for fila in ws.iter_rows()
        for c in fila
        if c.value == CONTRATO["supervisor"]
    ]
    assert len(apariciones) == 1


def test_detalle_una_fila_por_registro_y_subtotales(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        ["1. Soporte Técnico", "1. Soporte Técnico", "2. Mantenimiento"],
        [datetime(2026, 1, 5), datetime(2026, 1, 6), datetime(2026, 1, 7)],
    ))

    subtotales = _filas_con(ws, lambda v: v.startswith("ACTIVIDADES:"))
    totales = _filas_con(ws, lambda v: v.startswith("TOTAL ACTIVIDADES:"))

    assert [ws.cell(row=fila, column=1).value for fila in subtotales] == [
        "ACTIVIDADES: 2",
        "ACTIVIDADES: 1",
    ]
    assert len(totales) == 1
    assert ws.cell(row=totales[0], column=1).value == "TOTAL ACTIVIDADES: 3"

    # Tres filas de detalle: una por cada registro.
    filas_detalle = [
        fila for fila in range(8, totales[0])
        if _valor(ws, fila)
        and not _valor(ws, fila).startswith("ACTIVIDADES:")
    ]
    assert len(filas_detalle) == 3

    # El formato nuevo no debe incluir una columna de cantidad.
    encabezados = {
        str(c.value).upper()
        for fila in ws.iter_rows()
        for c in fila
        if c.value
    }
    assert "CANTIDAD" not in encabezados


def test_agrupa_variantes_y_normaliza_numeral(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        [
            "Soporte Técnico",
            "1. Soporte Tecnico",
            "  SOPORTE   TÉCNICO ",
            "2.\tRed (Internet o carpetas compartidas)",
        ],
        [
            datetime(2026, 1, 5),
            datetime(2026, 1, 6),
            datetime(2026, 1, 7),
            datetime(2026, 1, 8),
        ],
    ))

    subtotales = _filas_con(ws, lambda v: v.startswith("ACTIVIDADES:"))
    valores = [ws.cell(row=fila, column=1).value for fila in subtotales]
    assert valores == ["ACTIVIDADES: 3", "ACTIVIDADES: 1"]

    totales = _filas_con(ws, lambda v: v.startswith("TOTAL ACTIVIDADES:"))
    assert ws.cell(row=totales[0], column=1).value == "TOTAL ACTIVIDADES: 4"

    etiquetas = {
        _valor(ws, fila)
        for fila in range(8, totales[0])
        if _valor(ws, fila) and not _valor(ws, fila).startswith("ACTIVIDADES:")
    }
    assert "1. Soporte Tecnico" in etiquetas
    assert "2. Red (Internet o carpetas compartidas)" in etiquetas


def test_fechas_se_escriben_como_fecha_sin_hora(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        ["Impresora"], [datetime(2026, 5, 1, 8, 30, 15)]
    ))

    celda = ws.cell(row=8, column=2)
    assert celda.value == datetime(2026, 5, 1)
    assert celda.number_format == "dd-mmm-yy"


def test_normaliza_cumplimiento(tmp_path):
    df = pd.DataFrame({
        "TIPO DE ACTIVIDAD": ["1. Impresora"] * 5,
        "FECHA": [datetime(2026, 6, 1)] * 5,
        "CUMPLIDO": ["SI", "Sí, cumplido", "En proceso", "NO", "Pendiente"],
        "USUARIO": ["admin"] * 5,
    })
    ws = _generar(tmp_path, df)

    valores = [
        ws.cell(row=fila, column=7).value
        for fila in range(8, 13)
    ]
    assert valores == ["Sí", "Sí", "En proceso", "No", "No"]


def test_una_sola_actividad_no_pierde_el_bloque_de_firmas(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        ["Solo una actividad"], [datetime(2026, 5, 1)]
    ))

    valores = [
        str(ws.cell(row=fila, column=1).value or "").strip()
        for fila in range(1, ws.max_row + 1)
    ]
    for etiqueta in ETIQUETAS_FIRMA:
        assert any(valor.startswith(etiqueta) for valor in valores)
    assert _valor(ws, ws.max_row) == "Supervisor contrato"


def test_dataframe_vacio_devuelve_false(tmp_path):
    salida = tmp_path / "vacio.xlsx"
    assert not generar_informe_final_resumen(
        pd.DataFrame(), str(salida), contrato_data=CONTRATO
    )


def test_ruta_exportar_genera_el_informe_final(
    cliente, iniciar_sesion, token_csrf, registrar
):
    """Prueba de extremo a extremo: el botón "Informe Final" del sistema."""
    import io

    iniciar_sesion("tester")
    registrar(
        usuario="tester",
        actividad="Soporte Técnico",
        fecha="2026-09-01 08:00:00",
        fecha_atencion="2026-09-10",
    )
    registrar(
        usuario="tester",
        actividad="1. Soporte Tecnico",
        fecha="2026-09-02 08:00:00",
        fecha_atencion="2026-09-11",
    )

    respuesta = cliente.post(
        "/exportar",
        data={
            "formato": "excel",
            "tipo_reporte": "final",
            "fecha_inicio": "",
            "fecha_fin": "",
            "actividad": "Todas",
            "usuario_filtro": "tester",
            "contrato_nro": "CT-E2E-1",
            "contrato_objeto": "Objeto de prueba",
            "contrato_nombre": "PERSONA DE PRUEBA",
            "contrato_cedula": "999",
            "contrato_supervisor": "SUPERVISOR DE PRUEBA",
            "csrf_token": token_csrf(),
        },
    )

    assert respuesta.status_code == 200
    assert respuesta.mimetype == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    ws = openpyxl.load_workbook(io.BytesIO(respuesta.data)).active
    assert ws["C2"].value == "CT-E2E-1"
    assert ws["C3"].value.upper() == "OBJETO DE PRUEBA"
    assert ws["C4"].value == "PERSONA DE PRUEBA"

    # Formato resumen (cantidades): una fila por actividad + total.
    total = _etiqueta_en(ws, "TOTAL ACTIVIDADES")
    assert ws.cell(row=total, column=1).value == "TOTAL ACTIVIDADES"
    # Las dos variantes se agrupan en una sola actividad; cantidad total = 2.
    assert ws.cell(row=total, column=6).value == 2
    encabezados = [str(c.value).strip().upper() for c in ws[7] if c.value]
    assert "CANTIDAD" in encabezados
