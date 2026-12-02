<?php
/**
 * Sesiones, contraseñas, CSRF, bloqueo por intentos y permisos.
 */

if (!defined('APP_INICIADA')) {
    http_response_code(403);
    exit('Acceso no permitido');
}

define('PBKDF2_ITERACIONES', 260000);
define('NOMBRE_SESION', 'ACT_SESSID');

function iniciar_sesion()
{
    if (session_status() === PHP_SESSION_ACTIVE) {
        return;
    }
    $seguro = (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off')
        || (isset($_SERVER['HTTP_X_FORWARDED_PROTO']) && $_SERVER['HTTP_X_FORWARDED_PROTO'] === 'https');

    session_name(NOMBRE_SESION);
    session_set_cookie_params(array(
        'lifetime' => 0,
        'path' => '/',
        'domain' => '',
        'secure' => $seguro,
        'httponly' => true,
        'samesite' => 'Lax',
    ));
    session_start();
}

function cabeceras_seguridad()
{
    header('X-Frame-Options: SAMEORIGIN');
    header('X-Content-Type-Options: nosniff');
    header('Referrer-Policy: same-origin');
    header('X-XSS-Protection: 1; mode=block');
}

// ---------------------------------------------------------------------------
// CSRF
// ---------------------------------------------------------------------------

function csrf_token()
{
    if (empty($_SESSION['csrf_token'])) {
        $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
    }
    return $_SESSION['csrf_token'];
}

function csrf_campo()
{
    return '<input type="hidden" name="csrf_token" value="' . e(csrf_token()) . '">';
}

function csrf_ok()
{
    if (empty($_SESSION['csrf_token'])) {
        return false;
    }
    $enviado = '';
    if (isset($_POST['csrf_token'])) {
        $enviado = (string)$_POST['csrf_token'];
    } elseif (isset($_SERVER['HTTP_X_CSRFTOKEN'])) {
        $enviado = (string)$_SERVER['HTTP_X_CSRFTOKEN'];
    }
    return $enviado !== '' && hash_equals($_SESSION['csrf_token'], $enviado);
}

// ---------------------------------------------------------------------------
// Contraseñas (mismo algoritmo que la versión en Python)
// ---------------------------------------------------------------------------

function hash_contrasena($contrasena, $salt = null)
{
    if ($salt === null || $salt === '') {
        $salt = bin2hex(random_bytes(16));
    }
    if (!preg_match('/^[0-9a-f]+$/i', $salt) || strlen($salt) % 2 !== 0) {
        $salt = bin2hex(random_bytes(16));
    }
    $digest = hash_pbkdf2('sha256', $contrasena, hex2bin($salt), PBKDF2_ITERACIONES, 0);
    return array($digest, $salt);
}

function verificar_contrasena($contrasena, $hash_guardado, $salt)
{
    if (!$hash_guardado || !$salt) {
        return false;
    }
    $resultado = hash_contrasena($contrasena, $salt);
    return hash_equals((string)$hash_guardado, (string)$resultado[0]);
}

function usuario_tiene_contrasena($usuario)
{
    $fila = db_uno(
        "SELECT password_hash FROM usuarios WHERE username = ?",
        array($usuario)
    );
    return $fila !== null && !empty($fila['password_hash']);
}

function validar_politica_contrasena($contrasena, $usuario = null)
{
    if ($contrasena === null || $contrasena === '') {
        return array(false, 'La contraseña es obligatoria');
    }
    if (largo($contrasena) < 8) {
        return array(false, 'La contraseña debe tener al menos 8 caracteres');
    }
    if (largo($contrasena) > 128) {
        return array(false, 'La contraseña no puede superar 128 caracteres');
    }
    if (!preg_match('/[A-ZÁÉÍÓÚÜÑ]/u', $contrasena)) {
        return array(false, 'La contraseña debe incluir al menos una letra mayúscula');
    }
    if (!preg_match('/[a-záéíóúüñ]/u', $contrasena)) {
        return array(false, 'La contraseña debe incluir al menos una letra minúscula');
    }
    if (!preg_match('/[0-9]/', $contrasena)) {
        return array(false, 'La contraseña debe incluir al menos un número');
    }
    if ($usuario !== null && minusculas(texto($contrasena)) === minusculas(texto($usuario))) {
        return array(false, 'La contraseña no puede ser igual al nombre de usuario');
    }
    return array(true, '');
}

function establecer_contrasena($usuario, $nueva, $limpiar_cambio = true)
{
    list($okPolitica, $msgPolitica) = validar_politica_contrasena($nueva, $usuario);
    if (!$okPolitica) {
        return array(false, $msgPolitica);
    }
    $resultado = hash_contrasena($nueva);
    $cambios = array(
        'password_hash' => $resultado[0],
        'password_salt' => $resultado[1],
    );
    if ($limpiar_cambio) {
        $cambios['debe_cambiar_contrasena'] = 0;
    }
    $asignaciones = array();
    foreach (array_keys($cambios) as $columna) {
        $asignaciones[] = '`' . $columna . '` = ?';
    }
    $parametros = array_values($cambios);
    $parametros[] = $usuario;
    $afectadas = db_ejecutar(
        'UPDATE usuarios SET ' . implode(', ', $asignaciones) . ' WHERE username = ?',
        $parametros
    );
    return array($afectadas > 0, 'Contraseña actualizada correctamente');
}

// ---------------------------------------------------------------------------
// Intentos fallidos
// ---------------------------------------------------------------------------

function login_bloqueado($ip)
{
    global $CONFIG;
    $fila = db_uno("SELECT fallos, ultimo FROM intentos_login WHERE ip = ?", array($ip));
    if (!$fila) {
        return false;
    }
    $limite = time() - ((int)$CONFIG['minutos_bloqueo'] * 60);
    return ((int)$fila['fallos'] >= (int)$CONFIG['max_intentos_login'])
        && ((int)$fila['ultimo'] > $limite);
}

function registrar_intento_fallido($ip)
{
    $fila = db_uno("SELECT fallos FROM intentos_login WHERE ip = ?", array($ip));
    $fallos = $fila ? ((int)$fila['fallos'] + 1) : 1;
    if (db_es_mysql()) {
        db_ejecutar(
            "INSERT INTO intentos_login (ip, fallos, ultimo) VALUES (?, ?, ?)
             ON DUPLICATE KEY UPDATE fallos = VALUES(fallos), ultimo = VALUES(ultimo)",
            array($ip, $fallos, time())
        );
    } else {
        db_ejecutar(
            "INSERT INTO intentos_login (ip, fallos, ultimo) VALUES (?, ?, ?)
             ON CONFLICT(ip) DO UPDATE SET fallos = excluded.fallos, ultimo = excluded.ultimo",
            array($ip, $fallos, time())
        );
    }
}

function registrar_intento_exitoso($ip)
{
    try {
        db_ejecutar("DELETE FROM intentos_login WHERE ip = ?", array($ip));
    } catch (Exception $error) {
        // Sin importancia.
    }
}

// ---------------------------------------------------------------------------
// Sesión de usuario
// ---------------------------------------------------------------------------

function usuario_actual()
{
    return isset($_SESSION['usuario']) ? $_SESSION['usuario'] : null;
}

function es_admin()
{
    return usuario_actual() === 'admin';
}

function validar_sesion()
{
    $usuario = usuario_actual();
    if (!$usuario) {
        return;
    }
    $token = isset($_SESSION['sesion_token']) ? (string)$_SESSION['sesion_token'] : '';
    if ($token === '') {
        cerrar_sesion(false);
        return;
    }

    $fila = db_uno(
        "SELECT s.revision AS revision_sesion_guardada, u.revision_sesion AS revision_usuario
         FROM sesiones s JOIN usuarios u ON u.username = s.usuario
         WHERE s.token = ? AND s.usuario = ?",
        array($token, $usuario)
    );

    if (!$fila || (int)$fila['revision_sesion_guardada'] !== (int)$fila['revision_usuario']) {
        cerrar_sesion(false);
        return;
    }

    db_ejecutar("UPDATE sesiones SET visto = ? WHERE token = ?", array(ahora(), $token));
}

function crear_sesion_usuario($usuario, $ip)
{
    session_regenerate_id(true);
    $token = bin2hex(random_bytes(32));
    $revision = db_uno(
        "SELECT revision_sesion FROM usuarios WHERE username = ?",
        array($usuario)
    );
    $_SESSION['usuario'] = $usuario;
    $_SESSION['sesion_token'] = $token;
    $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
    db_insertar('sesiones', array(
        'token' => $token,
        'usuario' => $usuario,
        'revision' => $revision ? (int)$revision['revision_sesion'] : 0,
        'creado' => ahora(),
        'visto' => ahora(),
        'ip' => $ip,
    ));
}

function cerrar_sesion($con_auditoria = true)
{
    $usuario = usuario_actual();
    $token = isset($_SESSION['sesion_token']) ? $_SESSION['sesion_token'] : '';
    if ($con_auditoria && $usuario) {
        db_auditar($usuario, 'LOGOUT', 'Cierre de sesión', ip_cliente());
    }
    if ($token !== '') {
        try {
            db_ejecutar("DELETE FROM sesiones WHERE token = ?", array($token));
        } catch (Exception $error) {
            // Sin importancia.
        }
    }
    $_SESSION = array();
    if (ini_get('session.use_cookies')) {
        $parametros = session_get_cookie_params();
        setcookie(session_name(), '', time() - 42000, $parametros['path'], $parametros['domain'], $parametros['secure'], $parametros['httponly']);
    }
    session_destroy();
}

function revocar_sesiones_usuario($usuario)
{
    db_ejecutar("DELETE FROM sesiones WHERE usuario = ?", array($usuario));
    db_ejecutar(
        "UPDATE usuarios SET revision_sesion = COALESCE(revision_sesion, 0) + 1 WHERE username = ?",
        array($usuario)
    );
}

function revocar_sesion_token($token)
{
    return db_ejecutar("DELETE FROM sesiones WHERE token = ?", array($token)) > 0;
}

function sesiones_activas($usuario = null)
{
    if ($usuario === null) {
        return db_todo(
            "SELECT s.*, u.username AS cuenta FROM sesiones s
             LEFT JOIN usuarios u ON u.username = s.usuario
             ORDER BY s.visto DESC"
        );
    }
    return db_todo(
        "SELECT s.*, u.username AS cuenta FROM sesiones s
         LEFT JOIN usuarios u ON u.username = s.usuario
         WHERE s.usuario = ? ORDER BY s.visto DESC",
        array($usuario)
    );
}

// ---------------------------------------------------------------------------
// Crear usuarios
// ---------------------------------------------------------------------------

function crear_usuario($username, $contrasena = '', $debe_cambiar = 0)
{
    $username = trim($username);
    if ($username === '' || largo($username) > 50) {
        return array(false, 'Nombre de usuario inválido');
    }
    if (!preg_match('/^[A-Za-z0-9ÁÉÍÓÚáéíóúÑñ._-]+$/u', $username)) {
        return array(false, 'El usuario solo puede tener letras, números, punto, guion y guion bajo');
    }
    $existe = db_uno("SELECT username FROM usuarios WHERE username = ?", array($username));
    if ($existe) {
        return array(false, 'Ese usuario ya existe');
    }

    $hash = '';
    $salt = '';
    if ($contrasena !== '') {
        $resultado = hash_contrasena($contrasena);
        $hash = $resultado[0];
        $salt = $resultado[1];
    }

    db_insertar('usuarios', array(
        'username' => $username,
        'password_hash' => $hash,
        'password_salt' => $salt,
        'debe_cambiar_contrasena' => $debe_cambiar ? 1 : 0,
        'revision_sesion' => 0,
    ));
    return array(true, 'Usuario creado');
}

function eliminar_usuario($username)
{
    if ($username === 'admin') {
        return array(false, 'El administrador no se puede eliminar');
    }
    $existe = db_uno("SELECT username FROM usuarios WHERE username = ?", array($username));
    if (!$existe) {
        return array(false, 'Ese usuario no existe');
    }
    db_ejecutar("DELETE FROM sesiones WHERE usuario = ?", array($username));
    db_ejecutar("DELETE FROM usuarios WHERE username = ?", array($username));
    db_ejecutar("DELETE FROM actividades_personales WHERE username = ?", array($username));
    return array(true, 'Usuario eliminado');
}

// ---------------------------------------------------------------------------
// Permisos
// ---------------------------------------------------------------------------

function requiere_login()
{
    if (!usuario_actual()) {
        redirigir('inicio', array('error' => 'Inicie sesión para continuar'));
    }
}

function requiere_admin()
{
    requiere_login();
    if (!es_admin()) {
        redirigir('gestion', array('error' => 'Acceso denegado'));
    }
}

function requiere_cambio_hecho()
{
    if (!empty($_SESSION['debe_cambiar'])) {
        redirigir('cambiar_contrasena', array('aviso' => 1));
    }
}
