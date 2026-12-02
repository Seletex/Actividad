<?php
/**
 * Informes en Excel, plantilla de actividades pendientes e importación
 * de esa plantilla ya diligenciada.
 */

if (!defined('APP_INICIADA')) {
    http_response_code(403);
    exit('Acceso no permitido');
}

function columnas_detalle()
{
    return array(
        'FECHA', 'FECHA ATENCIÓN', 'USUARIO', 'TIPO DE ACTIVIDAD', 'DEPENDENCIA',
        'SOLICITANTE', 'TIPO DE SOLICITUD', 'MEDIO DE SOLICITUD', 'DESCRIPCIÓN',
        'CUMPLIDO', 'OBSERVACIONES',
    );
}

function anchos_detalle()
{
    return array(20, 14, 14, 55, 24, 22, 20, 18, 50, 10, 40);
}

function filas_detalle($filas)
{
    $salida = array();
    foreach ($filas as $fila) {
        $salida[] = array(
            (string)$fila['fecha'],
            (string)$fila['fecha_atencion'],
            (string)$fila['usuario'],
            (string)$fila['tipo_actividad'],
            (string)$fila['dependencia'],
            (string)$fila['solicitante'],
            (string)$fila['tipo_solicitud'],
            (string)$fila['medio_solicitud'],
            (string)$fila['descripcion'],
            (string)$fila['cumplido'],
            (string)$fila['observaciones'],
        );
    }
    return $salida;
}

function resumen_contrato($contrato, $desde, $hasta, $total)
{
    $filas = array(
        array('INFORME DE ACTIVIDADES', ''),
        array('', ''),
        array('Contrato Nro.', isset($contrato['nro']) ? $contrato['nro'] : ''),
        array('Objeto', isset($contrato['objeto']) ? $contrato['objeto'] : ''),
        array('Nombre', isset($contrato['nombre']) ? $contrato['nombre'] : ''),
        array('Cédula', isset($contrato['cedula']) ? $contrato['cedula'] : ''),
        array('Supervisor', isset($contrato['supervisor']) ? $contrato['supervisor'] : ''),
        array('', ''),
        array('Desde', $desde !== '' ? $desde : 'Sin límite'),
        array('Hasta', $hasta !== '' ? $hasta : 'Sin límite'),
        array('Total de registros', $total),
    );
    return $filas;
}

function tabla_resumen($estadisticas)
{
    $filas = array(array('TIPO DE ACTIVIDAD', 'TOTAL', 'CUMPLIDOS', 'PENDIENTES', '% CUMPLIMIENTO'));
    foreach ($estadisticas['actividades_stats'] as $actividad) {
        $filas[] = array(
            $actividad['actividad'],
            (int)$actividad['total'],
            (int)$actividad['cumplidos'],
            (int)$actividad['pendientes'],
            $actividad['porcentaje'],
        );
    }
    $filas[] = array(
        'TOTAL GENERAL',
        (int)$estadisticas['total_registros'],
        (int)$estadisticas['chart_cumplimiento']['data'][0],
        (int)$estadisticas['chart_cumplimiento']['data'][1],
        $estadisticas['total_registros'] > 0
            ? round(($estadisticas['chart_cumplimiento']['data'][0] / $estadisticas['total_registros']) * 100, 1) . '%'
            : '0%',
    );
    return $filas;
}

/** Genera el archivo Excel de exportación (detallado o informe final). */
function excel_exportacion($filas, $tipo, $contrato, $desde, $hasta)
{
    $filas = ordenar_por_fecha($filas, false);
    $estadisticas = estadisticas($filas);
    $libro = new ExcelEscritor();

    $anchosResumen = array(28, 18, 14, 14, 18);
    $resumen = array_merge(
        resumen_contrato($contrato, $desde, $hasta, count($filas)),
        array(array('', ''), array('RESUMEN POR ACTIVIDAD', '')),
        array(),
        tabla_resumen($estadisticas)
    );

    $detalle = array_merge(
        array(columnas_detalle()),
        filas_detalle($filas)
    );

    if ($tipo === 'final') {
        $libro->agregarHoja('Informe', $resumen, $anchosResumen, false);
        $libro->agregarHoja('Actividades', $detalle, anchos_detalle(), true);
    } else {
        $libro->agregarHoja('Actividades', $detalle, anchos_detalle(), true);
        $libro->agregarHoja('Resumen', $resumen, $anchosResumen, false);
    }

    return $libro->generar();
}

/** Genera el CSV de exportación. */
function csv_exportacion($filas)
{
    $filas = ordenar_por_fecha($filas, false);
    $salida = fopen('php://temp', 'r+');
    fwrite($salida, "\xEF\xBB\xBF");
    fputcsv($salida, columnas_detalle());
    foreach (filas_detalle($filas) as $fila) {
        fputcsv($salida, $fila);
    }
    rewind($salida);
    $contenido = stream_get_contents($salida);
    fclose($salida);
    return $contenido;
}

// ---------------------------------------------------------------------------
// Plantilla de actividades pendientes
// ---------------------------------------------------------------------------

function columnas_pendientes()
{
    return array(
        'CLAVE', 'TIPO DE ACTIVIDAD', 'FECHA', 'FECHA ATENCIÓN', 'CUMPLIDO',
        'DEPENDENCIA', 'SOLICITANTE', 'TIPO DE SOLICITUD', 'MEDIO DE SOLICITUD',
        'DESCRIPCIÓN', 'OBSERVACIONES',
    );
}

function anchos_pendientes()
{
    return array(12, 62, 20, 16, 12, 26, 26, 20, 20, 40, 30);
}

function excel_pendientes($usuario)
{
    $pendientes = actividades_pendientes($usuario);
    $libro = new ExcelEscritor();

    $filas = array(columnas_pendientes());
    if (empty($pendientes)) {
        $fila = array_fill(0, count(columnas_pendientes()), '');
        $fila[1] = 'No tienes actividades asignadas sin registrar. '
            . 'Ponte en contacto con el administrador si esperabas tener alguna.';
        $filas[] = $fila;
    } else {
        foreach ($pendientes as $pendiente) {
            $fila = array_fill(0, count(columnas_pendientes()), '');
            $fila[0] = $pendiente['clave'];
            $fila[1] = $pendiente['actividad'];
            $filas[] = $fila;
        }
    }
    $libro->agregarHoja('ACTIVIDADES', $filas, anchos_pendientes(), true);

    // Hoja auxiliar con las listas, para que el usuario vea las opciones.
    $listas = array(array('UBICACIONES', 'TIPOS DE SOLICITUD', 'MEDIOS DE SOLICITUD', 'ACTIVIDADES'));
    $ubicaciones = db_cargar_lista('ubicacion');
    $tipos = db_cargar_lista('tipo_solicitud');
    $medios = db_cargar_lista('medio_solicitud');
    $actividades = db_cargar_actividades($usuario);
    $maximo = max(count($ubicaciones), count($tipos), count($medios), count($actividades));
    for ($i = 0; $i < $maximo; $i++) {
        $listas[] = array(
            isset($ubicaciones[$i]) ? $ubicaciones[$i] : '',
            isset($tipos[$i]) ? $tipos[$i] : '',
            isset($medios[$i]) ? $medios[$i] : '',
            isset($actividades[$i]) ? $actividades[$i] : '',
        );
    }
    $libro->agregarHoja('LISTAS', $listas, array(30, 24, 24, 60), true);

    return $libro->generar();
}

/**
 * Lee la plantilla diligenciada por el usuario.
 *
 * Solo acepta actividades que estén asignadas a ese usuario; la clave impide
 * que alguien registre una actividad que no le corresponde.
 */
function leer_pendientes_importadas($filas, $usuario)
{
    $validas = array();
    $problemas = array();
    $descartadas = 0;

    if (empty($filas)) {
        return array('validas' => array(), 'problemas' => array('El archivo está vacío'), 'descartadas' => 0);
    }

    $encabezados = array_shift($filas);
    $mapa = mapa_columnas($encabezados);
    if (!isset($mapa['tipo_actividad']) || !isset($mapa['fecha'])) {
        return array(
            'validas' => array(),
            'problemas' => array('El archivo no tiene las columnas TIPO DE ACTIVIDAD y FECHA. Descargue la plantilla de nuevo.'),
            'descartadas' => 0,
        );
    }

    $asignadas = db_cargar_actividades($usuario);
    $claves = array();
    foreach ($asignadas as $actividad) {
        $claves[clave_actividad($usuario, $actividad)] = $actividad;
    }

    foreach ($filas as $numero => $fila) {
        $valor = function ($campo) use ($mapa, $fila) {
            return isset($mapa[$campo], $fila[$mapa[$campo]]) ? trim((string)$fila[$mapa[$campo]]) : '';
        };

        $clave = $valor('clave');
        $textoActividad = $valor('tipo_actividad');
        $fechaTexto = $valor('fecha');
        $atencionTexto = $valor('fecha_atencion');
        $cumplidoTexto = $valor('cumplido');

        if ($clave === '' && $textoActividad === '') {
            continue;
        }
        // Fila que el usuario no tocó: se ignora sin avisar.
        if ($fechaTexto === '' && $atencionTexto === '' && $cumplidoTexto === '') {
            continue;
        }

        $actividadOficial = '';
        if ($clave !== '' && isset($claves[$clave])) {
            $actividadOficial = $claves[$clave];
        } elseif ($clave !== '') {
            $descartadas++;
            $problemas[] = 'Fila ' . ($numero + 2) . ': la clave no corresponde a una actividad asignada a usted';
            continue;
        } else {
            foreach ($asignadas as $candidata) {
                if (actividades_son_similares($textoActividad, $candidata)) {
                    $actividadOficial = $candidata;
                    break;
                }
            }
        }

        if ($actividadOficial === '') {
            $descartadas++;
            $problemas[] = 'Fila ' . ($numero + 2) . ': el texto de la actividad no está entre las asignadas';
            continue;
        }

        $fecha = normalizar_fecha_importada($fechaTexto);
        $fechaAtencion = fecha_valida($atencionTexto);
        if ($fechaAtencion === '' && $fecha !== '') {
            $fechaAtencion = fecha_corta($fecha);
        }
        if ($fecha === '' && $fechaAtencion !== '') {
            $fecha = $fechaAtencion . ' 00:00:00';
        }
        if ($fecha === '' || $fechaAtencion === '') {
            $descartadas++;
            $problemas[] = 'Fila ' . ($numero + 2) . ': falta la fecha de atención';
            continue;
        }

        $cumplido = normalizar_texto($cumplidoTexto);
        $cumplido = (strpos($cumplido, 's') === 0) ? 'Sí' : 'No';

        $validas[] = array(
            'usuario' => $usuario,
            'tipo_actividad' => $actividadOficial,
            'fecha' => $fecha,
            'dependencia' => limpiar_texto($valor('dependencia'), 120),
            'solicitante' => limpiar_texto($valor('solicitante'), 120),
            'tipo_solicitud' => limpiar_texto($valor('tipo_solicitud'), 120),
            'medio_solicitud' => limpiar_texto($valor('medio_solicitud'), 120),
            'descripcion' => limpiar_texto($valor('descripcion'), 2000),
            'cumplido' => $cumplido,
            'fecha_atencion' => $fechaAtencion,
            'observaciones' => limpiar_texto($valor('observaciones'), 1000),
        );
    }

    return array('validas' => $validas, 'problemas' => $problemas, 'descartadas' => $descartadas);
}
