<?php
/**
 * Operaciones sobre los datos: búsqueda, filtros, estadísticas, pendientes,
 * importación de Excel y respaldos.
 */

if (!defined('APP_INICIADA')) {
    http_response_code(403);
    exit('Acceso no permitido');
}

/**
 * Filtra registros por texto, fechas y estado.
 *
 * La búsqueda es insensible a mayúsculas y tildes y exige que aparezcan todas
 * las palabras, sin importar en qué columna estén.
 */
function filtrar_registros($filas, $busqueda = '', $desde = '', $hasta = '', $estado = 'Todos')
{
    $terminos = preg_split('/\s+/u', normalizar_texto($busqueda), -1, PREG_SPLIT_NO_EMPTY);
    $resultado = array();

    foreach ($filas as $fila) {
        $fecha = fecha_corta(isset($fila['fecha_atencion']) && $fila['fecha_atencion'] !== ''
            ? $fila['fecha_atencion']
            : (isset($fila['fecha']) ? $fila['fecha'] : ''));

        if ($desde !== '' && $fecha !== '' && $fecha < $desde) {
            continue;
        }
        if ($hasta !== '' && $fecha !== '' && $fecha > $hasta) {
            continue;
        }
        if ($estado !== 'Todos' && (string)$fila['cumplido'] !== $estado) {
            continue;
        }

        if (!empty($terminos)) {
            $contenido = isset($fila['busqueda']) && $fila['busqueda'] !== ''
                ? $fila['busqueda']
                : texto_busqueda(array(
                    $fila['usuario'], $fila['tipo_actividad'], $fila['fecha'],
                    $fila['dependencia'], $fila['solicitante'], $fila['tipo_solicitud'],
                    $fila['medio_solicitud'], $fila['descripcion'], $fila['cumplido'],
                    $fila['fecha_atencion'], $fila['observaciones'],
                ));
            $encontrado = true;
            foreach ($terminos as $termino) {
                if (strpos($contenido, $termino) === false) {
                    $encontrado = false;
                    break;
                }
            }
            if (!$encontrado) {
                continue;
            }
        }

        $resultado[] = $fila;
    }

    return $resultado;
}

function ordenar_por_fecha($filas, $descendente = true)
{
    usort($filas, function ($a, $b) use ($descendente) {
        $fa = (string)$a['fecha'] . '|' . $a['id'];
        $fb = (string)$b['fecha'] . '|' . $b['id'];
        if ($fa === $fb) {
            return 0;
        }
        if ($descendente) {
            return ($fa < $fb) ? 1 : -1;
        }
        return ($fa < $fb) ? -1 : 1;
    });
    return $filas;
}

// ---------------------------------------------------------------------------
// Estadísticas
// ---------------------------------------------------------------------------

function estadisticas($filas)
{
    $total = count($filas);
    $fechas = array();
    $porUsuario = array();
    $porActividad = array();
    $porMes = array();
    $cumplidos = 0;
    $pendientes = 0;

    foreach ($filas as $fila) {
        $fecha = fecha_corta(isset($fila['fecha']) ? $fila['fecha'] : '');
        if ($fecha !== '') {
            $fechas[] = $fecha;
        }

        $usuario = (string)$fila['usuario'];
        if (!isset($porUsuario[$usuario])) {
            $porUsuario[$usuario] = array('usuario' => $usuario, 'total' => 0, 'si' => 0, 'ultima' => '');
        }
        $porUsuario[$usuario]['total']++;
        if ((string)$fila['cumplido'] === 'Sí') {
            $porUsuario[$usuario]['si']++;
        }
        if ($fecha > $porUsuario[$usuario]['ultima']) {
            $porUsuario[$usuario]['ultima'] = $fecha;
        }

        $actividad = trim((string)$fila['tipo_actividad']);
        if ($actividad !== '') {
            if (!isset($porActividad[$actividad])) {
                $porActividad[$actividad] = array('total' => 0, 'cumplidos' => 0, 'pendientes' => 0);
            }
            $porActividad[$actividad]['total']++;
            if ((string)$fila['cumplido'] === 'Sí') {
                $porActividad[$actividad]['cumplidos']++;
            } else {
                $porActividad[$actividad]['pendientes']++;
            }
        }

        if ((string)$fila['cumplido'] === 'Sí') {
            $cumplidos++;
        } else {
            $pendientes++;
        }

        $mes = substr($fecha, 0, 7);
        if ($mes !== '') {
            if (!isset($porMes[$mes])) {
                $porMes[$mes] = 0;
            }
            $porMes[$mes]++;
        }
    }

    $usuarios = array_values($porUsuario);
    usort($usuarios, function ($a, $b) {
        return $b['total'] - $a['total'];
    });
    foreach ($usuarios as $indice => $usuario) {
        $usuarios[$indice]['cumplimiento'] = $usuario['total'] > 0
            ? round(($usuario['si'] / $usuario['total']) * 100, 1) . '%'
            : '0%';
    }

    $actividades = array();
    foreach ($porActividad as $nombre => $datos) {
        $datos['actividad'] = $nombre;
        $datos['porcentaje'] = $datos['total'] > 0
            ? round(($datos['cumplidos'] / $datos['total']) * 100, 1) . '%'
            : '0%';
        $actividades[] = $datos;
    }
    usort($actividades, function ($a, $b) {
        return $b['total'] - $a['total'];
    });

    ksort($porMes);
    $etiquetasMes = array();
    $datosMes = array();
    foreach ($porMes as $mes => $cantidad) {
        $etiquetasMes[] = $mes;
        $datosMes[] = $cantidad;
    }

    $top = array_slice($actividades, 0, 8);
    $etiquetasActividad = array();
    $datosActividad = array();
    foreach ($top as $item) {
        $texto = $item['actividad'];
        if (largo($texto) > 45) {
            $texto = recortar($texto, 42) . '...';
        }
        $etiquetasActividad[] = $texto;
        $datosActividad[] = $item['total'];
    }

    return array(
        'total_registros' => $total,
        'total_tipos_actividad' => count($porActividad),
        'fecha_min' => empty($fechas) ? '' : min($fechas),
        'fecha_max' => empty($fechas) ? '' : max($fechas),
        'usuarios' => $usuarios,
        'actividades_stats' => $actividades,
        'chart_actividades' => array('labels' => $etiquetasActividad, 'data' => $datosActividad),
        'chart_cumplimiento' => array('labels' => array('Cumplido', 'Pendiente'), 'data' => array($cumplidos, $pendientes)),
        'chart_linea' => array('labels' => $etiquetasMes, 'data' => $datosMes),
    );
}

// ---------------------------------------------------------------------------
// Actividades pendientes (las asignadas que aún no tienen registro)
// ---------------------------------------------------------------------------

function actividades_son_similares($primera, $segunda, $umbral = 0.90)
{
    $a = normalizar_texto($primera);
    $b = normalizar_texto($segunda);
    if ($a === '' || $b === '') {
        return false;
    }
    if ($a === $b) {
        return true;
    }
    similar_text($a, $b, $porcentaje);
    return ($porcentaje / 100) >= $umbral;
}

function clave_actividad($usuario, $actividad)
{
    return substr(hash('sha256', $usuario . '|' . normalizar_texto($actividad)), 0, 12);
}

function actividades_pendientes($usuario)
{
    if (!$usuario || $usuario === 'admin') {
        return array();
    }
    $asignadas = db_cargar_actividades($usuario);
    if (empty($asignadas)) {
        return array();
    }

    $registradas = array();
    foreach (db_cargar_registros($usuario) as $fila) {
        $texto = trim((string)$fila['tipo_actividad']);
        if ($texto !== '') {
            $registradas[] = $texto;
        }
    }

    $grupos = array();
    foreach ($asignadas as $actividad) {
        $agregada = false;
        foreach ($grupos as $indice => $grupo) {
            if (actividades_son_similares($actividad, $grupo[0])) {
                $grupos[$indice][] = $actividad;
                $agregada = true;
                break;
            }
        }
        if (!$agregada) {
            $grupos[] = array($actividad);
        }
    }

    $pendientes = array();
    foreach ($grupos as $grupo) {
        $yaEsta = false;
        foreach ($grupo as $asignada) {
            foreach ($registradas as $registrada) {
                if (actividades_son_similares($asignada, $registrada)) {
                    $yaEsta = true;
                    break 2;
                }
            }
        }
        if ($yaEsta) {
            continue;
        }
        $pendientes[] = array(
            'clave' => clave_actividad($usuario, $grupo[0]),
            'actividad' => $grupo[0],
            'variantes' => count($grupo),
        );
    }
    return $pendientes;
}

// ---------------------------------------------------------------------------
// Importación de Excel
// ---------------------------------------------------------------------------

function normalizar_encabezado($texto)
{
    $texto = normalizar_texto($texto);
    $texto = str_replace(array('_', '-', '.'), ' ', $texto);
    return trim(preg_replace('/\s+/', ' ', $texto));
}

function mapa_columnas($encabezados)
{
    $alias = array(
        'usuario' => 'usuario',
        'tipo de actividad' => 'tipo_actividad',
        'tipo actividad' => 'tipo_actividad',
        'tipo_actividad' => 'tipo_actividad',
        'fecha' => 'fecha',
        'fecha atencion' => 'fecha_atencion',
        'fecha_atencion' => 'fecha_atencion',
        'cumplido' => 'cumplido',
        'dependencia' => 'dependencia',
        'solicitante' => 'solicitante',
        'tipo de solicitud' => 'tipo_solicitud',
        'tipo solicitud' => 'tipo_solicitud',
        'tipo_solicitud' => 'tipo_solicitud',
        'medio de solicitud' => 'medio_solicitud',
        'medio solicitud' => 'medio_solicitud',
        'medio_solicitud' => 'medio_solicitud',
        'descripcion' => 'descripcion',
        'observaciones' => 'observaciones',
        'clave' => 'clave',
    );

    $mapa = array();
    foreach ($encabezados as $indice => $encabezado) {
        $normalizado = normalizar_encabezado($encabezado);
        if (isset($alias[$normalizado])) {
            $mapa[$alias[$normalizado]] = $indice;
        }
    }
    return $mapa;
}

function normalizar_fecha_importada($valor)
{
    $valor = trim((string)$valor);
    if ($valor === '') {
        return '';
    }
    if (preg_match('/^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?$/', $valor)) {
        $valor = str_replace('T', ' ', $valor);
        if (strlen($valor) === 10) {
            return $valor . ' 00:00:00';
        }
        if (strlen($valor) === 16) {
            return $valor . ':00';
        }
        return substr($valor, 0, 19);
    }
    if (preg_match('/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/', $valor, $partes)) {
        return sprintf('%04d-%02d-%02d 00:00:00', $partes[3], $partes[2], $partes[1]);
    }
    $marca = strtotime($valor);
    if ($marca !== false) {
        return date('Y-m-d H:i:s', $marca);
    }
    return '';
}

/**
 * Convierte las filas del Excel en registros listos para guardar.
 *
 * Devuelve array('validas' => [...], 'problemas' => [...], 'descartadas' => n).
 */
function leer_filas_importacion($filas, $usuario_fijo = null)
{
    $validas = array();
    $problemas = array();
    $descartadas = 0;

    if (empty($filas)) {
        return array('validas' => array(), 'problemas' => array('El archivo está vacío'), 'descartadas' => 0);
    }

    $encabezados = array_shift($filas);
    $mapa = mapa_columnas($encabezados);
    if (!isset($mapa['tipo_actividad'])) {
        return array(
            'validas' => array(),
            'problemas' => array('El Excel no tiene la columna TIPO DE ACTIVIDAD'),
            'descartadas' => 0,
        );
    }

    foreach ($filas as $numero => $fila) {
        $valor = function ($campo) use ($mapa, $fila) {
            return isset($mapa[$campo], $fila[$mapa[$campo]]) ? trim((string)$fila[$mapa[$campo]]) : '';
        };

        $actividad = limpiar_texto($valor('tipo_actividad'), 2000);
        if ($actividad === '') {
            $descartadas++;
            continue;
        }

        $usuario = $usuario_fijo !== null ? $usuario_fijo : limpiar_texto($valor('usuario'), 50);
        if ($usuario === '') {
            $descartadas++;
            $problemas[] = 'Fila ' . ($numero + 2) . ': falta el usuario';
            continue;
        }

        $fecha = normalizar_fecha_importada($valor('fecha'));
        $fechaAtencion = fecha_valida($valor('fecha_atencion'));
        if ($fecha === '' && $fechaAtencion !== '') {
            $fecha = $fechaAtencion . ' 00:00:00';
        }
        if ($fecha === '') {
            $fecha = ahora();
        }
        if ($fechaAtencion === '') {
            $fechaAtencion = fecha_corta($fecha);
        }

        $cumplido = normalizar_texto($valor('cumplido'));
        $cumplido = (strpos($cumplido, 's') === 0) ? 'Sí' : 'No';

        $validas[] = array(
            'usuario' => $usuario,
            'tipo_actividad' => $actividad,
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

/** Guarda las actividades de un usuario evitando repetir las que ya tiene. */
function guardar_actividades_importadas($usuario, $registros)
{
    $registradas = array();
    foreach (db_cargar_registros($usuario) as $fila) {
        $registradas[normalizar_texto($fila['tipo_actividad'])] = true;
    }

    $guardados = 0;
    foreach ($registros as $registro) {
        $clave = normalizar_texto($registro['tipo_actividad']);
        if (isset($registradas[$clave])) {
            continue;
        }
        $registro['usuario'] = $usuario;
        db_guardar_registro($registro);
        $registradas[$clave] = true;
        $guardados++;
    }
    return $guardados;
}

// ---------------------------------------------------------------------------
// Respaldo
// ---------------------------------------------------------------------------

function tablas_respaldo()
{
    return array(
        'usuarios', 'registros', 'listas_globales', 'actividades_personales',
        'configuracion_usuario', 'bitacora',
    );
}

function valor_sql($valor)
{
    if ($valor === null) {
        return 'NULL';
    }
    if (is_int($valor) || is_float($valor)) {
        return (string)$valor;
    }
    return db()->quote((string)$valor);
}

function respaldo_sql()
{
    $sql = "-- Respaldo de la aplicación de actividades\n";
    $sql .= "-- Generado: " . ahora() . "\n";
    $sql .= "SET NAMES utf8mb4;\n";
    $sql .= "SET FOREIGN_KEY_CHECKS = 0;\n\n";

    foreach (tablas_respaldo() as $tabla) {
        $filas = db_todo("SELECT * FROM `" . $tabla . "`");
        $sql .= "\n-- Tabla " . $tabla . " (" . count($filas) . " filas)\n";
        $sql .= "DELETE FROM `" . $tabla . "`;\n";

        foreach ($filas as $fila) {
            $columnas = array_keys($fila);
            $valores = array();
            foreach ($fila as $valor) {
                $valores[] = valor_sql($valor);
            }
            $sql .= "INSERT INTO `" . $tabla . "` (`" . implode('`, `', $columnas)
                . "`) VALUES (" . implode(', ', $valores) . ");\n";
        }
    }

    $sql .= "\nSET FOREIGN_KEY_CHECKS = 1;\n";
    return $sql;
}

function respaldo_csv_registros()
{
    $salida = fopen('php://temp', 'r+');
    fwrite($salida, "\xEF\xBB\xBF");
    fputcsv($salida, array(
        'ID', 'USUARIO', 'TIPO DE ACTIVIDAD', 'FECHA', 'DEPENDENCIA', 'SOLICITANTE',
        'TIPO DE SOLICITUD', 'MEDIO DE SOLICITUD', 'DESCRIPCIÓN', 'CUMPLIDO',
        'FECHA ATENCIÓN', 'OBSERVACIONES',
    ));
    foreach (db_cargar_registros() as $fila) {
        fputcsv($salida, array(
            $fila['id'], $fila['usuario'], $fila['tipo_actividad'], $fila['fecha'],
            $fila['dependencia'], $fila['solicitante'], $fila['tipo_solicitud'],
            $fila['medio_solicitud'], $fila['descripcion'], $fila['cumplido'],
            $fila['fecha_atencion'], $fila['observaciones'],
        ));
    }
    rewind($salida);
    $contenido = stream_get_contents($salida);
    fclose($salida);
    return $contenido;
}

function respaldo_zip()
{
    if (!class_exists('ZipArchive')) {
        throw new RuntimeException('La extensión Zip de PHP no está activa en el servidor.');
    }
    $temporal = tempnam(sys_get_temp_dir(), 'respaldo');
    $zip = new ZipArchive();
    if ($zip->open($temporal, ZipArchive::OVERWRITE) !== true) {
        throw new RuntimeException('No se pudo crear el respaldo.');
    }

    $zip->addFromString('base_completa.sql', respaldo_sql());
    $zip->addFromString('registros.csv', respaldo_csv_registros());

    $registros = db_cargar_registros();
    $resumen = "Respaldo de la aplicación de actividades\n";
    $resumen .= "Fecha: " . ahora() . "\n";
    $resumen .= "Registros activos: " . count($registros) . "\n";
    $resumen .= "Usuarios: " . count(db_cargar_usuarios()) . "\n";
    $resumen .= "\nContenido:\n";
    $resumen .= "  base_completa.sql  -> para restaurar con phpMyAdmin\n";
    $resumen .= "  registros.csv      -> actividades en texto plano\n";
    $zip->addFromString('LEEME.txt', $resumen);

    $zip->close();
    $contenido = file_get_contents($temporal);
    @unlink($temporal);
    return $contenido;
}
