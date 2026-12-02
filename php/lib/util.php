<?php
/**
 * Utilidades generales: texto, fechas, enlaces, mensajes y opciones.
 */

if (!defined('APP_INICIADA')) {
    http_response_code(403);
    exit('Acceso no permitido');
}

/** Escapa texto para mostrarlo en HTML. */
function e($valor)
{
    return htmlspecialchars((string)$valor, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

/** Limpia un texto de entrada (sin etiquetas HTML, sin nulos, recortado). */
function limpiar_texto($valor, $max = 500)
{
    if (is_array($valor) || is_object($valor)) {
        return '';
    }
    $texto = (string)$valor;
    $texto = preg_replace('/<[^>]*>/u', '', $texto);
    $texto = str_replace("\0", '', $texto);
    $texto = trim($texto);
    return recortar($texto, $max);
}

function recortar($texto, $max)
{
    if (function_exists('mb_substr')) {
        return mb_substr($texto, 0, $max, 'UTF-8');
    }
    return substr($texto, 0, $max);
}

function largo($texto)
{
    if (function_exists('mb_strlen')) {
        return mb_strlen($texto, 'UTF-8');
    }
    return strlen($texto);
}

function minusculas($texto)
{
    if (function_exists('mb_strtolower')) {
        return mb_strtolower($texto, 'UTF-8');
    }
    return strtolower($texto);
}

function valor_post($clave, $max = 500)
{
    return isset($_POST[$clave]) ? limpiar_texto($_POST[$clave], $max) : '';
}

function valor_get($clave, $max = 500)
{
    return isset($_GET[$clave]) ? limpiar_texto($_GET[$clave], $max) : '';
}

/** Minúsculas, sin tildes y con los espacios colapsados. */
function normalizar_texto($valor)
{
    $texto = (string)$valor;
    $texto = str_replace(array("\r\n", "\r"), "\n", $texto);
    $texto = preg_replace('/\s+/u', ' ', $texto);
    $texto = trim($texto);
    $texto = minusculas($texto);

    $mapa = array(
        'á' => 'a', 'à' => 'a', 'ä' => 'a', 'â' => 'a', 'ã' => 'a', 'å' => 'a',
        'é' => 'e', 'è' => 'e', 'ë' => 'e', 'ê' => 'e',
        'í' => 'i', 'ì' => 'i', 'ï' => 'i', 'î' => 'i',
        'ó' => 'o', 'ò' => 'o', 'ö' => 'o', 'ô' => 'o', 'õ' => 'o',
        'ú' => 'u', 'ù' => 'u', 'ü' => 'u', 'û' => 'u',
        'ñ' => 'n', 'ç' => 'c', 'ý' => 'y', 'ÿ' => 'y',
        'æ' => 'ae', 'œ' => 'oe', 'ø' => 'o', 'ß' => 'ss',
    );
    return strtr($texto, $mapa);
}

/** Texto que se guarda para que el buscador encuentre sin tildes ni mayúsculas. */
function texto_busqueda($partes)
{
    $trozos = array();
    foreach ($partes as $parte) {
        $trozos[] = normalizar_texto($parte);
    }
    return trim(implode(' ', $trozos));
}

/** Devuelve YYYY-MM-DD si la fecha es válida; si no, cadena vacía. */
function fecha_valida($valor)
{
    $valor = substr(trim((string)$valor), 0, 10);
    if (!preg_match('/^(\d{4})-(\d{2})-(\d{2})$/', $valor, $partes)) {
        return '';
    }
    if (!checkdate((int)$partes[2], (int)$partes[3], (int)$partes[1])) {
        return '';
    }
    return $valor;
}

function hora_actual()
{
    return date('H:i:s');
}

function ahora()
{
    return date('Y-m-d H:i:s');
}

function hoy()
{
    return date('Y-m-d');
}

/** Fecha legible para mostrar (sin la hora). */
function fecha_corta($valor)
{
    $texto = trim((string)$valor);
    if ($texto === '') {
        return '';
    }
    return substr($texto, 0, 10);
}

function ip_cliente()
{
    $ip = isset($_SERVER['REMOTE_ADDR']) ? $_SERVER['REMOTE_ADDR'] : '';
    return recortar(trim($ip), 64);
}

/** Arma una dirección interna de la aplicación. */
function url($ruta = 'inicio', $parametros = array())
{
    $base = 'index.php?ruta=' . rawurlencode($ruta);
    if (!empty($parametros)) {
        $base .= '&' . http_build_query($parametros);
    }
    return $base;
}

function redirigir($ruta = 'inicio', $parametros = array())
{
    header('Location: ' . url($ruta, $parametros));
    exit;
}

/** Mensajes de resultado que llegan por la dirección (success, error, msg). */
function mensajes_de_url()
{
    $mensajes = array();

    if (isset($_GET['success']) && $_GET['success'] !== '') {
        $success = (string)$_GET['success'];
        $texto = '';
        if (strpos($success, 'importados_') === 0) {
            $total = (int)substr($success, strlen('importados_'));
            $texto = 'Importación completada: ' . $total . ' registro(s) nuevo(s) agregados.';
        } elseif (strpos($success, 'reemplazados_') === 0) {
            $total = (int)substr($success, strlen('reemplazados_'));
            $texto = 'Reemplazo completado: la tabla quedó con ' . $total . ' registro(s).';
        } elseif (strpos($success, 'subidas_') === 0) {
            $total = (int)substr($success, strlen('subidas_'));
            $texto = 'Se guardaron ' . $total . ' actividades.';
        } elseif ($success === '1') {
            $texto = 'Registro guardado';
        } else {
            $texto = 'Registro actualizado correctamente';
        }
        $mensajes[] = array('tipo' => 'success', 'texto' => $texto);
    }

    if (isset($_GET['deleted'])) {
        $mensajes[] = array('tipo' => 'info', 'texto' => 'Registro eliminado');
    }

    if (isset($_GET['msg']) && $_GET['msg'] !== '') {
        $mensajes[] = array('tipo' => 'success', 'texto' => (string)$_GET['msg']);
    }

    if (isset($_GET['error']) && $_GET['error'] !== '') {
        $mensajes[] = array('tipo' => 'danger', 'texto' => (string)$_GET['error']);
    }

    return $mensajes;
}

/** Opciones de un <select>, conservando un valor que ya no esté en la lista. */
function opciones_select($items, $seleccionado = '', $truncar = false)
{
    $items = array_values(array_unique(array_map('strval', (array)$items)));
    if ($seleccionado !== '' && !in_array((string)$seleccionado, $items, true)) {
        $items[] = (string)$seleccionado;
    }

    $html = '';
    foreach ($items as $item) {
        $valor = (string)$item;
        $visible = $valor;
        if ($truncar && largo($visible) > 80) {
            $visible = recortar($visible, 77) . '...';
        }
        $marcado = ((string)$seleccionado === $valor) ? ' selected' : '';
        $html .= '<option value="' . e($valor) . '" title="' . e($valor) . '"' . $marcado . '>'
            . e($visible) . '</option>';
    }
    return $html;
}

/** JSON seguro para meter dentro de una página HTML. */
function json_html($datos)
{
    return json_encode(
        $datos,
        JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT
    );
}

function pagina_actual()
{
    $pagina = isset($_GET['pagina']) ? (int)$_GET['pagina'] : 1;
    return $pagina > 0 ? $pagina : 1;
}
