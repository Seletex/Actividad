"""Pruebas del Informe Final (resumen de actividades en Excel).

Cubren los defectos detectados al verificar el reporte:
- el objeto y el supervisor se confundían con el número de contrato;
- el bloque de firmas se perdía al insertar las filas de la tabla;
- las variantes de una misma actividad aparecían en filas separadas.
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


def test_llena_contrato_y_conserva_firmas(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        ["Soporte Técnico", "Mantenimiento", "Red"],
        [datetime(2026, 1, 5), datetime(2026, 2, 10), datetime(2026, 3, 15)],
    ))

    assert ws["C2"].value == CONTRATO["nro"]
    assert ws["C3"].value.upper() == CONTRATO["objeto"].upper()
    assert ws["C4"].value == CONTRATO["nombre"]
    assert ws["C5"].value == CONTRATO["cedula"]
    assert ws["C6"].value == "05/01/2026 al 15/03/2026"

    # La tabla no debe sobrescribir la fecha de informe ni las firmas.
    etiquetas = {
        str(ws.cell(row=fila, column=1).value).strip(): fila
        for fila in range(1, ws.max_row + 1)
        if ws.cell(row=fila, column=1).value
    }
    assert "Fecha de informe:" in etiquetas
    assert "Elaborado por:" in etiquetas
    assert "Vo Bo:" in etiquetas
    assert "Supervisor contrato" in etiquetas

    fila_elaborado = etiquetas["Elaborado por:"]
    fila_vobo = etiquetas["Vo Bo:"]
    fila_supervisor = etiquetas["Supervisor contrato"]
    assert ws.cell(row=fila_elaborado, column=2).value == CONTRATO["nombre"]
    assert ws.cell(row=fila_vobo, column=2).value == CONTRATO["supervisor"]
    assert ws.cell(row=fila_supervisor, column=2).value is None

    # El nombre del supervisor solo debe aparecer una vez (en "Vo Bo"),
    # no repetido en la zona de firma.
    apariciones = [
        c.coordinate
        for fila in ws.iter_rows()
        for c in fila
        if c.value == CONTRATO["supervisor"]
    ]
    assert len(apariciones) == 1


def test_total_y_una_fila_por_actividad(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        ["Soporte Técnico", "Soporte Técnico", "Mantenimiento"],
        [datetime(2026, 1, 5), datetime(2026, 1, 6), datetime(2026, 1, 7)],
    ))

    total_fila = None
    for fila in range(8, ws.max_row + 1):
        if str(ws.cell(row=fila, column=1).value or "").startswith("TOTAL GENERAL"):
            total_fila = fila
            break
    assert total_fila is not None
    assert ws.cell(row=total_fila, column=8).value == 3

    filas_actividad = [
        fila for fila in range(8, total_fila)
        if ws.cell(row=fila, column=1).value
    ]
    assert len(filas_actividad) == 2
    assert ws.cell(row=8, column=8).value == 2


def test_agrupa_variantes_de_la_misma_actividad(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        ["Soporte Técnico", "1. Soporte Tecnico", "  SOPORTE   TÉCNICO ", "Red"],
        [datetime(2026, 1, 5), datetime(2026, 1, 6), datetime(2026, 1, 7), datetime(2026, 1, 8)],
    ))

    resumen = {}
    for fila in range(8, ws.max_row + 1):
        actividad = ws.cell(row=fila, column=1).value
        cantidad = ws.cell(row=fila, column=8).value
        if actividad and str(actividad).startswith("TOTAL GENERAL"):
            break
        if actividad:
            resumen[str(actividad)] = cantidad

    assert len(resumen) == 2
    assert sum(resumen.values()) == 4
    assert max(resumen.values()) == 3


def test_una_sola_actividad_no_pierde_el_bloque_de_firmas(tmp_path):
    ws = _generar(tmp_path, _dataframe(
        ["Solo una actividad"], [datetime(2026, 5, 1)]
    ))

    valores = [
        str(ws.cell(row=fila, column=1).value or "").strip()
        for fila in range(1, ws.max_row + 1)
    ]
    assert "Fecha de informe:" in valores
    assert "Elaborado por:" in valores
    assert "Vo Bo:" in valores
    assert "Supervisor contrato" in valores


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

    total = None
    for fila in range(8, ws.max_row + 1):
        if str(ws.cell(row=fila, column=1).value or "").startswith("TOTAL GENERAL"):
            total = ws.cell(row=fila, column=8).value
            break
    assert total == 2

