<?php
/**
 * Conexión y acceso a los datos.
 *
 * Funciona con MySQL (hosting) y con SQLite (pruebas en un equipo). Todas las
 * consultas usan parámetros, nunca texto concatenado con datos del usuario.
 */

if (!defined('APP_INICIADA')) {
    http_response_code(403);
    exit('Acceso no permitido');
}

function db()
{
    static $pdo = null;
    if ($pdo instanceof PDO) {
        return $pdo;
    }

    global $CONFIG;
    $c = $CONFIG['db'];

    try {
        if ($c['driver'] === 'sqlite') {
            $ruta = $c['sqlite'];
            $carpeta = dirname($ruta);
            if (!is_dir($carpeta)) {
                @mkdir($carpeta, 0775, true);
            }
            $pdo = new PDO('sqlite:' . $ruta);
            $pdo->exec('PRAGMA journal_mode = WAL');
            $pdo->exec('PRAGMA busy_timeout = 5000');
        } else {
            $dsn = sprintf(
                'mysql:host=%s;port=%s;dbname=%s;charset=utf8mb4',
                $c['host'],
                $c['port'],
                $c['name']
            );
            $pdo = new PDO($dsn, $c['user'], $c['pass']);
        }
        $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
        $pdo->setAttribute(PDO::ATTR_DEFAULT_FETCH_MODE, PDO::FETCH_ASSOC);
        if (defined('PDO::ATTR_EMULATE_PREPARES')) {
            $pdo->setAttribute(PDO::ATTR_EMULATE_PREPARES, false);
        }
    } catch (PDOException $error) {
        throw new RuntimeException('No se pudo conectar con la base de datos: ' . $error->getMessage());
    }

    return $pdo;
}

function db_es_mysql()
{
    global $CONFIG;
    return $CONFIG['db']['driver'] !== 'sqlite';
}

function db_todo($sql, $parametros = array())
{
    $sentencia = db()->prepare($sql);
    $sentencia->execute($parametros);
    return $sentencia->fetchAll();
}

function db_uno($sql, $parametros = array())
{
    $sentencia = db()->prepare($sql);
    $sentencia->execute($parametros);
    $fila = $sentencia->fetch();
    return $fila === false ? null : $fila;
}

function db_ejecutar($sql, $parametros = array())
{
    $sentencia = db()->prepare($sql);
    $sentencia->execute($parametros);
    return $sentencia->rowCount();
}

function db_insertar($tabla, $datos)
{
    $columnas = array_keys($datos);
    $marcas = array_fill(0, count($columnas), '?');
    $sql = 'INSERT INTO `' . $tabla . '` (`' . implode('`, `', $columnas) . '`) VALUES ('
        . implode(', ', $marcas) . ')';
    db_ejecutar($sql, array_values($datos));
    return (int)db()->lastInsertId();
}

// ---------------------------------------------------------------------------
// Esquema
// ---------------------------------------------------------------------------

function db_tablas()
{
    if (db_es_mysql()) {
        return array(
            "CREATE TABLE IF NOT EXISTS usuarios (
                username VARCHAR(50) NOT NULL PRIMARY KEY,
                password_hash VARCHAR(128) DEFAULT NULL,
                password_salt VARCHAR(64) DEFAULT NULL,
                debe_cambiar_contrasena TINYINT(1) NOT NULL DEFAULT 0,
                revision_sesion INT NOT NULL DEFAULT 0
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS registros (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                usuario VARCHAR(50) DEFAULT NULL,
                tipo_actividad TEXT,
                fecha DATETIME DEFAULT NULL,
                dependencia VARCHAR(150) DEFAULT NULL,
                solicitante VARCHAR(150) DEFAULT NULL,
                tipo_solicitud VARCHAR(150) DEFAULT NULL,
                medio_solicitud VARCHAR(150) DEFAULT NULL,
                descripcion TEXT,
                cumplido VARCHAR(10) DEFAULT NULL,
                fecha_atencion VARCHAR(10) DEFAULT NULL,
                observaciones TEXT,
                sync_uid VARCHAR(64) DEFAULT NULL,
                updated_at VARCHAR(30) DEFAULT NULL,
                borrado TINYINT(1) NOT NULL DEFAULT 0,
                busqueda MEDIUMTEXT,
                KEY idx_registros_usuario (usuario),
                KEY idx_registros_fecha (fecha),
                KEY idx_registros_borrado (borrado)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS listas_globales (
                tipo VARCHAR(40) NOT NULL,
                valor TEXT NOT NULL,
                KEY idx_lista_tipo (tipo)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS actividades_personales (
                username VARCHAR(50) NOT NULL,
                actividad TEXT NOT NULL,
                KEY idx_personal_username (username)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS configuracion_usuario (
                username VARCHAR(50) NOT NULL,
                clave VARCHAR(60) NOT NULL,
                valor MEDIUMTEXT,
                PRIMARY KEY (username, clave)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS bitacora (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                usuario VARCHAR(50) DEFAULT NULL,
                accion VARCHAR(60) DEFAULT NULL,
                detalle TEXT,
                ip VARCHAR(64) DEFAULT NULL,
                fecha VARCHAR(30) DEFAULT NULL,
                KEY idx_bitacora_fecha (fecha)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS sesiones (
                token VARCHAR(80) NOT NULL PRIMARY KEY,
                usuario VARCHAR(50) DEFAULT NULL,
                revision INT NOT NULL DEFAULT 0,
                creado VARCHAR(30) DEFAULT NULL,
                visto VARCHAR(30) DEFAULT NULL,
                ip VARCHAR(64) DEFAULT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS intentos_login (
                ip VARCHAR(64) NOT NULL PRIMARY KEY,
                fallos INT NOT NULL DEFAULT 0,
                ultimo INT NOT NULL DEFAULT 0
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS tickets (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                radicado VARCHAR(30) NOT NULL UNIQUE,
                dependencia VARCHAR(150) NOT NULL,
                solicitante VARCHAR(150) NOT NULL,
                correo VARCHAR(150) DEFAULT NULL,
                telefono VARCHAR(50) DEFAULT NULL,
                tipo_solicitud VARCHAR(150) NOT NULL,
                prioridad VARCHAR(20) NOT NULL DEFAULT 'Media',
                descripcion TEXT NOT NULL,
                estado VARCHAR(30) NOT NULL DEFAULT 'Pendiente',
                tecnico_asignado VARCHAR(50) DEFAULT NULL,
                tecnicos_colaboradores TEXT,
                solucion TEXT,
                fecha_creacion DATETIME NOT NULL,
                fecha_atencion DATETIME DEFAULT NULL,
                fecha_cierre DATETIME DEFAULT NULL,
                actividades_ids VARCHAR(255) DEFAULT NULL,
                KEY idx_tickets_radicado (radicado),
                KEY idx_tickets_estado (estado),
                KEY idx_tickets_fecha (fecha_creacion)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",

            "CREATE TABLE IF NOT EXISTS sincronizacion (
                id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                tipo VARCHAR(20) NOT NULL,
                iniciado VARCHAR(30) DEFAULT NULL,
                terminado VARCHAR(30) DEFAULT NULL,
                estado VARCHAR(20) DEFAULT NULL,
                detalle MEDIUMTEXT,
                KEY idx_sincronizacion_fecha (iniciado)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci",
        );
    }

    return array(
        "CREATE TABLE IF NOT EXISTS usuarios (
            username TEXT PRIMARY KEY,
            password_hash TEXT,
            password_salt TEXT,
            debe_cambiar_contrasena INTEGER NOT NULL DEFAULT 0,
            revision_sesion INTEGER NOT NULL DEFAULT 0
        )",
        "CREATE TABLE IF NOT EXISTS registros (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario TEXT,
            tipo_actividad TEXT,
            fecha TEXT,
            dependencia TEXT,
            solicitante TEXT,
            tipo_solicitud TEXT,
            medio_solicitud TEXT,
            descripcion TEXT,
            cumplido TEXT,
            fecha_atencion TEXT,
            observaciones TEXT,
            sync_uid TEXT,
            updated_at TEXT,
            borrado INTEGER NOT NULL DEFAULT 0,
            busqueda TEXT
        )",
        "CREATE TABLE IF NOT EXISTS listas_globales (
            tipo TEXT NOT NULL,
            valor TEXT NOT NULL,
            UNIQUE (tipo, valor)
        )",
        "CREATE TABLE IF NOT EXISTS actividades_personales (
            username TEXT NOT NULL,
            actividad TEXT NOT NULL,
            UNIQUE (username, actividad)
        )",
        "CREATE TABLE IF NOT EXISTS configuracion_usuario (
            username TEXT NOT NULL,
            clave TEXT NOT NULL,
            valor TEXT,
            PRIMARY KEY (username, clave)
        )",
        "CREATE TABLE IF NOT EXISTS bitacora (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario TEXT,
            accion TEXT,
            detalle TEXT,
            ip TEXT,
            fecha TEXT
        )",
        "CREATE TABLE IF NOT EXISTS sesiones (
            token TEXT PRIMARY KEY,
            usuario TEXT,
            revision INTEGER DEFAULT 0,
            creado TEXT,
            visto TEXT,
            ip TEXT
        )",
        "CREATE TABLE IF NOT EXISTS intentos_login (
            ip TEXT PRIMARY KEY,
            fallos INTEGER NOT NULL DEFAULT 0,
            ultimo INTEGER NOT NULL DEFAULT 0
        )",
        "CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            radicado TEXT NOT NULL UNIQUE,
            dependencia TEXT NOT NULL,
            solicitante TEXT NOT NULL,
            correo TEXT,
            telefono TEXT,
            tipo_solicitud TEXT NOT NULL,
            prioridad TEXT NOT NULL DEFAULT 'Media',
            descripcion TEXT NOT NULL,
            estado TEXT NOT NULL DEFAULT 'Pendiente',
            tecnico_asignado TEXT,
            tecnicos_colaboradores TEXT,
            solucion TEXT,
            fecha_creacion TEXT NOT NULL,
            fecha_atencion TEXT,
            fecha_cierre TEXT,
            actividades_ids TEXT
        )",
        "CREATE TABLE IF NOT EXISTS sincronizacion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT,
            iniciado TEXT,
            terminado TEXT,
            estado TEXT,
            detalle TEXT
        )",
    );
}

function db_instalar_esquema()
{
    foreach (db_tablas() as $sql) {
        db()->exec($sql);
    }
    if (!db_es_mysql()) {
        db()->exec('CREATE INDEX IF NOT EXISTS idx_registros_usuario ON registros (usuario)');
        db()->exec('CREATE INDEX IF NOT EXISTS idx_registros_fecha ON registros (fecha)');
    }
}

function db_esta_instalada()
{
    try {
        $fila = db_uno("SELECT COUNT(*) AS c FROM usuarios");
        return $fila !== null;
    } catch (Exception $error) {
        return false;
    }
}

/** Catálogos iniciales para una instalación nueva. */
function db_catalogos_iniciales()
{
    return array(
        'ubicacion' => array(
            'CATASTRO', 'CENTRO DEL CUIDADO', 'CENTRO DÍA', 'COMUNICACIONES',
            'CONCEJO MUNICIPAL', 'CONTABILIDAD', 'CONTRATACION', 'CONTROL DISCIPLINARIO',
            'CONTROL INTERNO', 'CULTURA', 'Corregimiento San Jose', 'DEPARTAMENTO GENERAL',
            'DEPARTAMENTO JURIDICO', 'DESARROLLO COMUNITARIO', 'DESARROLLO ECONOMICO',
            'EDUCACION Y CULTURA', 'EDUCACIÓN', 'EJECUCIONES FISCALES', 'FAMILIA',
            'GESTION HUMANA', 'GESTIÓN PREDIAL', 'GOBIERNO', 'HACIENDA', 'IMPUESTOS',
            'INFRAESTRUCTURA', 'Ingresos', 'MOVILIDAD', 'Medio Ambiente', 'NOMINA',
            'OFICINA DE SISTEMAS', 'Oficina de Calidad', 'PARQUE EDUCATIVO', 'PERSONERÍA',
            'PLANEACIÓN', 'PLAZA DE MERCADO', 'PRESUPUESTO', 'PROTECCION SOCIAL',
            'PROYECCIÓN SOCIAL', 'RADIO CAPIRO', 'REGISTRADURIA', 'SAIMYR',
            'SEGURIDAD Y SALUD EN EL TRABAJO', 'SIGIN Y GINAT', 'SIJIN', 'SISBEN',
            'TEATRO', 'TESORERIA', 'TODOS LOS USUARIOS ADMINISTRACION', 'UAI', 'VIVIENDA',
        ),
        'tipo_solicitud' => array(
            'Capacitación', 'Configuración', 'Consulta', 'Escáner', 'Hardware',
            'Impresoras', 'Instalación', 'Mantenimiento', 'Otro', 'Red/Conectividad',
            'Reparación', 'Revisión', 'Software', 'Soporte Técnico',
        ),
        'medio_solicitud' => array(
            'E-MAIL', 'Email', 'INTRANET', 'LLAMADA TELEFONICA', 'Otro', 'Presencial',
            'Sistema Web', 'Teléfono', 'VERBAL', 'WhatsApp',
        ),
        'actividad' => array(
            'Asesoría técnica', 'Configuración de red', 'Instalación de software',
            'Mantenimiento preventivo', 'Reparación de equipo', 'Soporte técnico',
        ),
    );
}

function db_sembrar_catalogos()
{
    foreach (db_catalogos_iniciales() as $tipo => $valores) {
        foreach ($valores as $valor) {
            db_guardar_lista($tipo, $valor);
        }
    }
}

// ---------------------------------------------------------------------------
// Registros
// ---------------------------------------------------------------------------

function db_cargar_registros($usuario = null)
{
    $sql = "SELECT * FROM registros WHERE COALESCE(borrado, 0) = 0";
    $parametros = array();
    if ($usuario !== null && $usuario !== '') {
        $sql .= " AND usuario = ?";
        $parametros[] = $usuario;
    }
    $sql .= " ORDER BY fecha DESC, id DESC";
    return db_todo($sql, $parametros);
}

function db_cargar_registro($id)
{
    return db_uno("SELECT * FROM registros WHERE id = ?", array((int)$id));
}

function db_guardar_registro($datos)
{
    $fecha = isset($datos['fecha']) && $datos['fecha'] !== '' ? $datos['fecha'] : ahora();
    $registro = array(
        'usuario' => isset($datos['usuario']) ? $datos['usuario'] : '',
        'tipo_actividad' => isset($datos['tipo_actividad']) ? $datos['tipo_actividad'] : '',
        'fecha' => $fecha,
        'dependencia' => isset($datos['dependencia']) ? $datos['dependencia'] : '',
        'solicitante' => isset($datos['solicitante']) ? $datos['solicitante'] : '',
        'tipo_solicitud' => isset($datos['tipo_solicitud']) ? $datos['tipo_solicitud'] : '',
        'medio_solicitud' => isset($datos['medio_solicitud']) ? $datos['medio_solicitud'] : '',
        'descripcion' => isset($datos['descripcion']) ? $datos['descripcion'] : '',
        'cumplido' => isset($datos['cumplido']) ? $datos['cumplido'] : 'Sí',
        'fecha_atencion' => isset($datos['fecha_atencion']) ? $datos['fecha_atencion'] : '',
        'observaciones' => isset($datos['observaciones']) ? $datos['observaciones'] : '',
        'sync_uid' => bin2hex(random_bytes(16)),
        'updated_at' => ahora(),
        'borrado' => 0,
    );
    $registro['busqueda'] = texto_busqueda(array(
        $registro['usuario'], $registro['tipo_actividad'], $registro['fecha'],
        $registro['dependencia'], $registro['solicitante'], $registro['tipo_solicitud'],
        $registro['medio_solicitud'], $registro['descripcion'], $registro['cumplido'],
        $registro['fecha_atencion'], $registro['observaciones'],
    ));
    return db_insertar('registros', $registro);
}

function db_actualizar_registro($id, $datos, $usuario_actual)
{
    $actual = db_cargar_registro($id);
    if (!$actual) {
        return false;
    }
    if ($usuario_actual !== 'admin' && $actual['usuario'] !== $usuario_actual) {
        return false;
    }

    $permitidos = array(
        'usuario', 'tipo_actividad', 'fecha', 'dependencia', 'solicitante',
        'tipo_solicitud', 'medio_solicitud', 'descripcion', 'cumplido',
        'fecha_atencion', 'observaciones',
    );
    $cambios = array();
    foreach ($permitidos as $columna) {
        if (array_key_exists($columna, $datos)) {
            $cambios[$columna] = $datos[$columna];
        }
    }
    if (empty($cambios)) {
        return false;
    }

    $completo = array_merge($actual, $cambios);
    $cambios['busqueda'] = texto_busqueda(array(
        $completo['usuario'], $completo['tipo_actividad'], $completo['fecha'],
        $completo['dependencia'], $completo['solicitante'], $completo['tipo_solicitud'],
        $completo['medio_solicitud'], $completo['descripcion'], $completo['cumplido'],
        $completo['fecha_atencion'], $completo['observaciones'],
    ));
    $cambios['updated_at'] = ahora();

    $asignaciones = array();
    foreach (array_keys($cambios) as $columna) {
        $asignaciones[] = '`' . $columna . '` = ?';
    }
    $parametros = array_values($cambios);
    $parametros[] = (int)$id;

    db_ejecutar(
        'UPDATE registros SET ' . implode(', ', $asignaciones) . ' WHERE id = ?',
        $parametros
    );
    return true;
}

function db_eliminar_registro($id, $usuario_actual)
{
    $actual = db_cargar_registro($id);
    if (!$actual) {
        return false;
    }
    if ($usuario_actual !== 'admin' && $actual['usuario'] !== $usuario_actual) {
        return false;
    }
    db_ejecutar(
        'UPDATE registros SET borrado = 1, updated_at = ? WHERE id = ?',
        array(ahora(), (int)$id)
    );
    return true;
}

// ---------------------------------------------------------------------------
// Catálogos
// ---------------------------------------------------------------------------

function db_cargar_lista($tipo)
{
    $filas = db_todo(
        "SELECT valor FROM listas_globales WHERE tipo = ? ORDER BY valor",
        array($tipo)
    );
    $valores = array();
    foreach ($filas as $fila) {
        $valores[] = $fila['valor'];
    }
    return $valores;
}

function db_guardar_lista($tipo, $valor)
{
    $tipo = trim((string)$tipo);
    $valor = trim((string)$valor);
    if ($tipo === '' || $valor === '') {
        return false;
    }
    // Se comprueba antes de insertar para no depender de una clave UNIQUE,
    // que en MySQL no admite textos largos en el índice.
    if (db_uno(
        "SELECT 1 AS existe FROM listas_globales WHERE tipo = ? AND valor = ?",
        array($tipo, $valor)
    )) {
        return false;
    }
    db_ejecutar(
        "INSERT INTO listas_globales (tipo, valor) VALUES (?, ?)",
        array($tipo, $valor)
    );
    return true;
}

function db_borrar_lista($tipo, $valor)
{
    return db_ejecutar(
        "DELETE FROM listas_globales WHERE tipo = ? AND valor = ?",
        array($tipo, $valor)
    ) > 0;
}

function db_cargar_usuarios()
{
    $filas = db_todo("SELECT username FROM usuarios ORDER BY username");
    $usuarios = array();
    foreach ($filas as $fila) {
        $usuarios[] = $fila['username'];
    }
    return $usuarios;
}

function db_cargar_actividades($usuario)
{
    $filas = db_todo(
        "SELECT actividad FROM actividades_personales WHERE username = ? ORDER BY actividad",
        array($usuario)
    );
    $actividades = array();
    foreach ($filas as $fila) {
        $actividades[] = $fila['actividad'];
    }
    return array_values(array_unique($actividades));
}

function db_guardar_actividad_personal($usuario, $actividad)
{
    $usuario = trim((string)$usuario);
    $actividad = trim((string)$actividad);
    if ($usuario === '' || $actividad === '') {
        return false;
    }
    // Mismo motivo que en los catálogos: el texto puede superar los 255
    // caracteres y en MySQL no se puede indexar completo.
    if (db_uno(
        "SELECT 1 AS existe FROM actividades_personales WHERE username = ? AND actividad = ?",
        array($usuario, $actividad)
    )) {
        return false;
    }
    db_ejecutar(
        "INSERT INTO actividades_personales (username, actividad) VALUES (?, ?)",
        array($usuario, $actividad)
    );
    return true;
}

function db_borrar_actividad_personal($usuario, $actividad)
{
    return db_ejecutar(
        "DELETE FROM actividades_personales WHERE username = ? AND actividad = ?",
        array($usuario, $actividad)
    ) > 0;
}

// ---------------------------------------------------------------------------
// Configuración por usuario (datos del contrato, preferencias)
// ---------------------------------------------------------------------------

function db_config_usuario($usuario)
{
    $filas = db_todo(
        "SELECT clave, valor FROM configuracion_usuario WHERE username = ?",
        array($usuario)
    );
    $config = array();
    foreach ($filas as $fila) {
        $decodificado = json_decode($fila['valor'], true);
        $config[$fila['clave']] = ($decodificado === null && $fila['valor'] !== 'null')
            ? $fila['valor']
            : $decodificado;
    }
    return $config;
}

function db_guardar_config_usuario($usuario, $clave, $valor)
{
    $texto = json_encode($valor, JSON_UNESCAPED_UNICODE);
    if (db_es_mysql()) {
        db_ejecutar(
            "INSERT INTO configuracion_usuario (username, clave, valor) VALUES (?, ?, ?)
             ON DUPLICATE KEY UPDATE valor = VALUES(valor)",
            array($usuario, $clave, $texto)
        );
    } else {
        db_ejecutar(
            "INSERT INTO configuracion_usuario (username, clave, valor) VALUES (?, ?, ?)
             ON CONFLICT(username, clave) DO UPDATE SET valor = excluded.valor",
            array($usuario, $clave, $texto)
        );
    }
}

function db_datos_contrato($usuario)
{
    $config = db_config_usuario($usuario);
    if (isset($config['datos_contrato']) && is_array($config['datos_contrato'])) {
        return $config['datos_contrato'];
    }
    return array();
}

// ---------------------------------------------------------------------------
// Auditoría y sesiones
// ---------------------------------------------------------------------------

function db_auditar($usuario, $accion, $detalle, $ip)
{
    try {
        db_insertar('bitacora', array(
            'usuario' => recortar((string)$usuario, 50),
            'accion' => recortar((string)$accion, 60),
            'detalle' => recortar((string)$detalle, 1000),
            'ip' => $ip,
            'fecha' => ahora(),
        ));
    } catch (Exception $error) {
        // La auditoría no debe tumbar la operación principal.
    }
}

function db_bitacora($limite = 300)
{
    $limite = (int)$limite;
    return db_todo("SELECT * FROM bitacora ORDER BY id DESC LIMIT " . $limite);
}

function db_limpiar_bitacora($dias = 90)
{
    $corte = date('Y-m-d H:i:s', time() - ((int)$dias * 86400));
    return db_ejecutar("DELETE FROM bitacora WHERE fecha < ?", array($corte));
}
