<?php
/**
 * Gestión de Tickets / Mesa de Ayuda
 * Permite radicar tickets públicos, consultarlos, gestionarlos por los técnicos
 * y convertirlos automáticamente en actividades oficiales multi-técnico.
 */

if (!defined('APP_INICIADA')) {
    http_response_code(403);
    exit('Acceso no permitido');
}

/**
 * Genera un código de radicado único y legible.
 * Ejemplo: TK-202611-0145
 */
function ticket_generar_radicado()
{
    $prefijo = 'TK-' . date('Ym') . '-';
    $aleatorio = str_pad((string)mt_rand(1, 9999), 4, '0', STR_PAD_LEFT);
    $radicado = $prefijo . $aleatorio;

    // Verificar unicidad
    $intento = 0;
    while (db_uno("SELECT id FROM tickets WHERE radicado = ?", array($radicado)) && $intento < 10) {
        $aleatorio = str_pad((string)mt_rand(1, 9999), 4, '0', STR_PAD_LEFT);
        $radicado = $prefijo . $aleatorio;
        $intento++;
    }

    return $radicado;
}

/**
 * Registra un nuevo ticket desde el portal público.
 */
function ticket_crear($datos)
{
    $radicado = ticket_generar_radicado();
    $ahora = date('Y-m-d H:i:s');

    $prioridadesValidas = array('Baja', 'Media', 'Alta', 'Alta interna - Hacienda', 'Alta interna - Despacho Alcaldesa', 'Alta interna - Reunión');
    $prioridad = isset($datos['prioridad']) && in_array($datos['prioridad'], $prioridadesValidas, true)
        ? $datos['prioridad']
        : 'Media';

    $campos = array(
        'radicado'        => $radicado,
        'dependencia'     => recortar(limpiar_texto(isset($datos['dependencia']) ? $datos['dependencia'] : ''), 150),
        'solicitante'     => recortar(limpiar_texto(isset($datos['solicitante']) ? $datos['solicitante'] : ''), 150),
        'correo'          => recortar(limpiar_texto(isset($datos['correo']) ? $datos['correo'] : ''), 150),
        'telefono'        => recortar(limpiar_texto(isset($datos['telefono']) ? $datos['telefono'] : ''), 50),
        'tipo_solicitud'  => recortar(limpiar_texto(isset($datos['tipo_solicitud']) ? $datos['tipo_solicitud'] : ''), 150),
        'prioridad'       => $prioridad,
        'descripcion'     => limpiar_texto(isset($datos['descripcion']) ? $datos['descripcion'] : '', 2000),
        'estado'          => 'Pendiente',
        'fecha_creacion'  => $ahora,
    );

    $id = db_insertar('tickets', $campos);
    $campos['id'] = $id;

    // Notificación automática a Telegram si está configurado
    ticket_notificar_telegram_nuevo($campos);
    ticket_notificar_correo_nuevo($campos);

    return $campos;
}

/**
 * Busca un ticket por su código de radicado.
 */
function ticket_obtener_por_radicado($radicado)
{
    $radicado = trim(strtoupper((string)$radicado));
    if ($radicado === '') {
        return null;
    }
    return db_uno("SELECT * FROM tickets WHERE UPPER(radicado) = ?", array($radicado));
}

/**
 * Busca un ticket por ID numérico.
 */
function ticket_obtener_por_id($id)
{
    return db_uno("SELECT * FROM tickets WHERE id = ?", array((int)$id));
}

/**
 * Conteo de tickets pendientes de atención (para el badge del menú).
 */
function ticket_conteo_pendientes()
{
    try {
        $fila = db_uno("SELECT COUNT(*) AS c FROM tickets WHERE estado IN ('Pendiente', 'En proceso')");
        return $fila ? (int)$fila['c'] : 0;
    } catch (Exception $e) {
        return 0;
    }
}

/**
 * Lista los tickets con filtros opcionales.
 */
function ticket_listar($estado = '', $limite = 100)
{
    $sql = "SELECT * FROM tickets";
    $params = array();

    if ($estado !== '' && $estado !== 'Todos') {
        $sql .= " WHERE estado = ?";
        $params[] = $estado;
    }

    $sql .= " ORDER BY CASE estado WHEN 'Pendiente' THEN 1 WHEN 'En proceso' THEN 2 ELSE 3 END, fecha_creacion DESC LIMIT " . (int)$limite;

    try {
        return db_todo($sql, $params);
    } catch (Exception $e) {
        return array();
    }
}

/**
 * Asigna un ticket a un técnico y lo pone 'En proceso'.
 */
function ticket_tomar($id, $tecnico)
{
    $ticket = ticket_obtener_por_id($id);
    if (!$ticket) {
        return false;
    }

    $ahora = date('Y-m-d H:i:s');
    db_ejecutar(
        "UPDATE tickets SET estado = 'En proceso', tecnico_asignado = ?, fecha_atencion = COALESCE(fecha_atencion, ?) WHERE id = ?",
        array($tecnico, $ahora, (int)$id)
    );

    db_auditar($tecnico, 'TICKET_TOMAR', 'Tomó el ticket ' . $ticket['radicado'], ip_cliente());
    return true;
}

/**
 * Resuelve un ticket y genera las actividades oficiales para todos los técnicos participantes.
 *
 * @param int    $id
 * @param string $tecnicoPrincipal
 * @param array  $datos {
 *     solucion: string,
 *     tipo_actividad: string,
 *     colaboradores: array(string)
 * }
 */
function ticket_resolver($id, $tecnicoPrincipal, $datos)
{
    $ticket = ticket_obtener_por_id($id);
    if (!$ticket) {
        return array(false, 'Ticket no encontrado');
    }

    $solucion = trim((string)(isset($datos['solucion']) ? $datos['solucion'] : ''));
    if ($solucion === '') {
        return array(false, 'Debe especificar el detalle de la solución brindada');
    }

    $tipoActividad = trim((string)(isset($datos['tipo_actividad']) ? $datos['tipo_actividad'] : ''));
    $colaboradores = isset($datos['colaboradores']) && is_array($datos['colaboradores'])
        ? array_values(array_unique(array_filter(array_map('trim', $datos['colaboradores']))))
        : array();

    // Eliminar al principal de colaboradores si vino marcado para no duplicar
    $colaboradores = array_values(array_diff($colaboradores, array($tecnicoPrincipal)));

    $todosTecnicos = array_merge(array($tecnicoPrincipal), $colaboradores);

    $ahora = date('Y-m-d H:i:s');
    $fechaActividad = isset($datos['fecha_actividad']) && preg_match('/^\d{4}-\d{2}-\d{2}$/', $datos['fecha_actividad'])
        ? $datos['fecha_actividad']
        : date('Y-m-d');

    // Construir observación oficial completa para el informe contractual:
    // Incluye ubicación, lo que se solicitó, la solución técnica y quiénes participaron.
    $obsBase = "Ubicación: " . $ticket['dependencia'] . " | Solicitud: " . $ticket['descripcion'] . " | Solución: " . $solucion;
    if (!empty($colaboradores)) {
        $obsBase .= " | Técnicos participantes: " . implode(', ', $todosTecnicos);
    }

    // Insertar actividad oficial en tabla `registros` para CADA técnico participante
    $actividadesCreadas = array();
    foreach ($todosTecnicos as $tec) {
        // Si el técnico tiene actividades personales configuradas y no se pasó una explícita, buscar la primera
        $actividadFinal = $tipoActividad;
        if ($actividadFinal === '') {
            $actsPersonal = db_cargar_actividades($tec);
            $actividadFinal = !empty($actsPersonal) ? $actsPersonal[0] : 'Soporte técnico y mantenimiento';
        }

        $regId = db_insertar('registros', array(
            'usuario'         => $tec,
            'tipo_actividad'  => $actividadFinal,
            'fecha'           => $fechaActividad . ' ' . date('H:i:s'),
            'dependencia'     => $ticket['dependencia'],
            'solicitante'     => $ticket['solicitante'],
            'tipo_solicitud'  => $ticket['tipo_solicitud'],
            'medio_solicitud' => 'Mesa de Ayuda Web',
            'descripcion'     => $ticket['descripcion'],
            'cumplido'        => 'Sí',
            'fecha_atencion'  => $fechaActividad,
            'observaciones'   => $obsBase,
            'sync_uid'        => bin2hex(random_bytes(16)),
            'updated_at'      => $ahora,
            'borrado'         => 0,
            'busqueda'        => normalizar_texto(
                $tec . ' ' . $actividadFinal . ' ' . $ticket['dependencia'] . ' ' .
                $ticket['solicitante'] . ' ' . $ticket['tipo_solicitud'] . ' ' .
                $ticket['descripcion'] . ' ' . $obsBase
            ),
        ));

        if ($regId) {
            $actividadesCreadas[] = $regId;
        }
    }

    // Actualizar el ticket
    db_ejecutar(
        "UPDATE tickets SET
            estado = 'Resuelto',
            tecnico_asignado = ?,
            tecnicos_colaboradores = ?,
            solucion = ?,
            fecha_cierre = ?,
            actividades_ids = ?
         WHERE id = ?",
        array(
            $tecnicoPrincipal,
            json_encode($colaboradores, JSON_UNESCAPED_UNICODE),
            $solucion,
            $ahora,
            implode(',', $actividadesCreadas),
            (int)$id
        )
    );

    db_auditar(
        $tecnicoPrincipal,
        'TICKET_RESOLVER',
        'Ticket ' . $ticket['radicado'] . ' resuelto. Actividades generadas: ' . count($actividadesCreadas),
        ip_cliente()
    );

    // Notificar cierre en Telegram si aplica
    ticket_notificar_telegram_resuelto($ticket, $tecnicoPrincipal, $todosTecnicos, $solucion);
    ticket_notificar_correo_resuelto($ticket, $solucion, $todosTecnicos);

    return array(true, 'Ticket resuelto y ' . count($actividadesCreadas) . ' actividad(es) oficial(es) registrada(s).');
}

// ---------------------------------------------------------------------------
// Notificaciones (Telegram Bot)
// ---------------------------------------------------------------------------

function ticket_telegram_config()
{
    global $CONFIG;
    if (isset($CONFIG['telegram']) && !empty($CONFIG['telegram']['token']) && !empty($CONFIG['telegram']['chat_id'])) {
        return $CONFIG['telegram'];
    }
    return null;
}

function ticket_enviar_telegram($mensaje)
{
    $cfg = ticket_telegram_config();
    if (!$cfg) {
        return false;
    }

    $url = "https://api.telegram.org/bot" . urlencode($cfg['token']) . "/sendMessage";
    $postCampos = array(
        'chat_id'                  => $cfg['chat_id'],
        'text'                     => $mensaje,
        'parse_mode'               => 'HTML',
        'disable_web_page_preview' => false,
    );

    // Intentar con cURL primero
    if (function_exists('curl_init')) {
        $ch = curl_init($url);
        curl_setopt($ch, CURLOPT_POST, true);
        curl_setopt($ch, CURLOPT_POSTFIELDS, http_build_query($postCampos));
        curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
        curl_setopt($ch, CURLOPT_TIMEOUT, 6);
        curl_setopt($ch, CURLOPT_SSL_VERIFYPEER, false);
        $res = curl_exec($ch);
        curl_close($ch);
        if ($res !== false) {
            return true;
        }
    }

    // Fallback con file_get_contents
    $context = stream_context_create(array(
        'http' => array(
            'method'  => 'POST',
            'header'  => "Content-Type: application/x-www-form-urlencoded\r\n",
            'content' => http_build_query($postCampos),
            'timeout' => 6,
        ),
        'ssl' => array(
            'verify_peer' => false,
            'verify_peer_name' => false,
        )
    ));

    try {
        @file_get_contents($url, false, $context);
        return true;
    } catch (Exception $e) {
        return false;
    }
}

function ticket_notificar_telegram_nuevo($ticket)
{
    $iconoPrioridad = ($ticket['prioridad'] === 'Urgente' || $ticket['prioridad'] === 'Alta') ? '🚨' : '📩';
    $msg = "{$iconoPrioridad} <b>NUEVA SOLICITUD DE SOPORTE</b>\n";
    $msg .= "━━━━━━━━━━━━━━━━━━━━\n";
    $msg .= "📋 <b>Radicado:</b> <code>{$ticket['radicado']}</code>\n";
    $msg .= "🏢 <b>Dependencia:</b> " . htmlspecialchars($ticket['dependencia']) . "\n";
    $msg .= "👤 <b>Solicitante:</b> " . htmlspecialchars($ticket['solicitante']) . "\n";
    $msg .= "⚙️ <b>Tipo:</b> " . htmlspecialchars($ticket['tipo_solicitud']) . "\n";
    $msg .= "⚡ <b>Prioridad:</b> " . htmlspecialchars($ticket['prioridad']) . "\n";
    if (!empty($ticket['telefono'])) {
        $msg .= "📞 <b>Teléfono:</b> " . htmlspecialchars($ticket['telefono']) . "\n";
    }
    $msg .= "📝 <b>Detalle:</b>\n<i>" . htmlspecialchars(recortar($ticket['descripcion'], 200)) . "</i>\n";
    $msg .= "━━━━━━━━━━━━━━━━━━━━\n";
    $msg .= "👉 <a href=\"http://actividades.260mb.net/index.php?ruta=tickets\">Ver y atender en el sistema</a>";

    ticket_enviar_telegram($msg);
}

function ticket_notificar_telegram_resuelto($ticket, $tecnico, $todos, $solucion)
{
    $msg = "✅ <b>TICKET SOLUCIONADO</b>\n";
    $msg .= "━━━━━━━━━━━━━━━━━━━━\n";
    $msg .= "📋 <b>Radicado:</b> <code>{$ticket['radicado']}</code>\n";
    $msg .= "🏢 <b>Dependencia:</b> " . htmlspecialchars($ticket['dependencia']) . "\n";
    $msg .= "👤 <b>Solicitante:</b> " . htmlspecialchars($ticket['solicitante']) . "\n";
    $msg .= "🛠️ <b>Atendido por:</b> " . implode(', ', $todos) . "\n";
    $msg .= "💡 <b>Solución:</b>\n<i>" . htmlspecialchars(recortar($solucion, 250)) . "</i>\n";
    $msg .= "━━━━━━━━━━━━━━━━━━━━\n";
    $msg .= "📁 <i>Actividades oficiales creadas e imputadas automáticamente en el informe.</i>";

    ticket_enviar_telegram($msg);
}


// ---------------------------------------------------------------------------
// Notificaciones por Correo Electrónico (Brevo API v3)
// ---------------------------------------------------------------------------

function ticket_brevo_config()
{
    global $CONFIG;
    if (isset($CONFIG['brevo']) && !empty($CONFIG['brevo']['api_key']) && !empty($CONFIG['brevo']['remitente'])) {
        return $CONFIG['brevo'];
    }
    return null;
}

function ticket_enviar_correo_brevo($paraEmail, $paraNombre, $asunto, $cuerpoHtml)
{
    $cfg = ticket_brevo_config();
    if (!$cfg) {
        return false;
    }

    $paraEmail = trim((string)$paraEmail);
    if ($paraEmail === '' || !filter_var($paraEmail, FILTER_VALIDATE_EMAIL)) {
        return false;
    }

    $url = "https://api.brevo.com/v3/smtp/email";
    $payload = array(
        'sender' => array(
            'name'  => isset($cfg['nombre_rem']) ? $cfg['nombre_rem'] : 'Soporte TI',
            'email' => $cfg['remitente'],
        ),
        'to' => array(
            array(
                'email' => $paraEmail,
                'name'  => !empty($paraNombre) ? $paraNombre : $paraEmail,
            )
        ),
        'subject'     => $asunto,
        'htmlContent' => $cuerpoHtml,
    );

    $jsonData = json_encode($payload);

    // Intentar con cURL
    if (function_exists('curl_init')) {
        $ch = curl_init($url);
        curl_setopt($ch, CURLOPT_POST, true);
        curl_setopt($ch, CURLOPT_POSTFIELDS, $jsonData);
        curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
        curl_setopt($ch, CURLOPT_TIMEOUT, 8);
        curl_setopt($ch, CURLOPT_SSL_VERIFYPEER, false);
        curl_setopt($ch, CURLOPT_HTTPHEADER, array(
            'accept: application/json',
            'api-key: ' . $cfg['api_key'],
            'content-type: application/json',
        ));
        $res = curl_exec($ch);
        curl_close($ch);
        return $res !== false;
    }

    // Fallback con stream_context
    $context = stream_context_create(array(
        'http' => array(
            'method'  => 'POST',
            'header'  => "Content-Type: application/json\r\n" .
                         "Accept: application/json\r\n" .
                         "api-key: " . $cfg['api_key'] . "\r\n",
            'content' => $jsonData,
            'timeout' => 8,
        ),
        'ssl' => array(
            'verify_peer' => false,
            'verify_peer_name' => false,
        )
    ));

    try {
        @file_get_contents($url, false, $context);
        return true;
    } catch (Exception $e) {
        return false;
    }
}

function ticket_notificar_correo_nuevo($ticket)
{
    if (empty($ticket['correo'])) {
        return;
    }

    $radicado = htmlspecialchars($ticket['radicado']);
    $solicitante = htmlspecialchars($ticket['solicitante']);
    $dependencia = htmlspecialchars($ticket['dependencia']);
    $tipo = htmlspecialchars($ticket['tipo_solicitud']);
    $prioridad = htmlspecialchars($ticket['prioridad']);
    $descripcion = nl2br(htmlspecialchars($ticket['descripcion']));
    $fecha = htmlspecialchars($ticket['fecha_creacion']);
    $enlaceConsulta = "http://actividades.260mb.net/ticket.php?radicado=" . urlencode($ticket['radicado']);

    $asunto = "📋 Radicado {$ticket['radicado']} - Solicitud de Soporte Técnico Recibida";

    $html = <<<HTML
<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Notificación de Soporte TI</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f0f2f5; font-family: 'Segoe UI', Helvetica, Arial, sans-serif; -webkit-font-smoothing: antialiased;">
<table border="0" cellpadding="0" cellspacing="0" width="100%" style="background-color: #f0f2f5; padding: 25px 10px;">
    <tr>
        <td align="center">
            <!-- Contenedor Principal -->
            <table border="0" cellpadding="0" cellspacing="0" width="100%" style="max-width: 620px; background-color: #ffffff; border-radius: 14px; overflow: hidden; box-shadow: 0 8px 25px rgba(0,0,0,0.07); border: 1px solid #e2e8f0;">
                
                <!-- Encabezado Institucional -->
                <tr>
                    <td style="background: linear-gradient(135deg, #0f2b46 0%, #1e4b75 100%); padding: 32px 30px; text-align: center;">
                        <span style="display: inline-block; background-color: rgba(255,255,255,0.15); color: #ffffff; padding: 4px 14px; border-radius: 20px; font-size: 11px; font-weight: 700; letter-spacing: 1px; text-transform: uppercase; margin-bottom: 8px;">Área de Tecnologías de la Información</span>
                        <h1 style="color: #ffffff; margin: 0; font-size: 24px; font-weight: 700; letter-spacing: -0.5px;">Mesa de Ayuda & Soporte TI</h1>
                        <p style="color: #cbd5e1; margin: 6px 0 0 0; font-size: 14px;">Alcaldía de La Ceja - Antioquia</p>
                    </td>
                </tr>

                <!-- Cuerpo del Correo -->
                <tr>
                    <td style="padding: 35px 35px 25px 35px;">
                        
                        <!-- Saludo y Presentación -->
                        <p style="margin: 0 0 16px 0; font-size: 16px; color: #1e293b; line-height: 1.5;">
                            Estimado(a) <strong>{$solicitante}</strong>,
                        </p>
                        <p style="margin: 0 0 24px 0; font-size: 14px; color: #475569; line-height: 1.6;">
                            Le confirmamos que su requerimiento de soporte técnico ha sido registrado exitosamente en el sistema de gestión de incidentes. A continuación, se detallan los datos de su solicitud:
                        </p>

                        <!-- Tarjeta de Radicado Destacado -->
                        <table border="0" cellpadding="0" cellspacing="0" width="100%" style="background: #f8fafc; border: 2px dashed #3b82f6; border-radius: 10px; margin-bottom: 25px;">
                            <tr>
                                <td style="padding: 18px; text-align: center;">
                                    <span style="font-size: 11px; font-weight: 700; color: #64748b; text-transform: uppercase; letter-spacing: 1.2px; display: block; margin-bottom: 4px;">Número de Radicado Oficial</span>
                                    <span style="font-size: 26px; font-weight: 800; color: #1e40af; font-family: 'Courier New', Courier, monospace; letter-spacing: 1px;">{$radicado}</span>
                                    <span style="display: block; font-size: 12px; color: #64748b; margin-top: 5px;">Conserve este código para consultar el avance de su caso.</span>
                                </td>
                            </tr>
                        </table>

                        <!-- Ficha Técnica del Ticket -->
                        <table border="0" cellpadding="0" cellspacing="0" width="100%" style="border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 25px; border-collapse: separate; overflow: hidden;">
                            <tr style="background-color: #f1f5f9;">
                                <td colspan="2" style="padding: 10px 16px; font-size: 12px; font-weight: 700; color: #334155; text-transform: uppercase; letter-spacing: 0.5px;">
                                    📋 Datos del Requerimiento
                                </td>
                            </tr>
                            <tr>
                                <td style="padding: 10px 16px; font-size: 13px; color: #64748b; width: 35%; border-bottom: 1px solid #f1f5f9;">Dependencia / Área:</td>
                                <td style="padding: 10px 16px; font-size: 13px; color: #0f172a; font-weight: 600; border-bottom: 1px solid #f1f5f9;">{$dependencia}</td>
                            </tr>
                            <tr>
                                <td style="padding: 10px 16px; font-size: 13px; color: #64748b; border-bottom: 1px solid #f1f5f9;">Tipo de Solicitud:</td>
                                <td style="padding: 10px 16px; font-size: 13px; color: #0f172a; border-bottom: 1px solid #f1f5f9;">{$tipo}</td>
                            </tr>
                            <tr>
                                <td style="padding: 10px 16px; font-size: 13px; color: #64748b; border-bottom: 1px solid #f1f5f9;">Prioridad:</td>
                                <td style="padding: 10px 16px; font-size: 13px; color: #0f172a; border-bottom: 1px solid #f1f5f9;">{$prioridad}</td>
                            </tr>
                            <tr>
                                <td style="padding: 10px 16px; font-size: 13px; color: #64748b; border-bottom: 1px solid #f1f5f9;">Fecha y Hora:</td>
                                <td style="padding: 10px 16px; font-size: 13px; color: #0f172a; border-bottom: 1px solid #f1f5f9;">{$fecha}</td>
                            </tr>
                            <tr>
                                <td style="padding: 10px 16px; font-size: 13px; color: #64748b; vertical-align: top;">Descripción de la Falla:</td>
                                <td style="padding: 10px 16px; font-size: 13px; color: #0f172a; line-height: 1.5;">{$descripcion}</td>
                            </tr>
                        </table>

                        <!-- Botón de Consulta -->
                        <table border="0" cellpadding="0" cellspacing="0" width="100%" style="margin: 25px 0 10px 0;">
                            <tr>
                                <td align="center">
                                    <a href="{$enlaceConsulta}" target="_blank" style="display: inline-block; background: linear-gradient(135deg, #1d4ed8 0%, #2563eb 100%); color: #ffffff; text-decoration: none; font-size: 14px; font-weight: 700; padding: 13px 28px; border-radius: 8px; box-shadow: 0 4px 12px rgba(37,99,235,0.3);">
                                        🔍 Consultar Estado en Línea
                                    </a>
                                </td>
                            </tr>
                        </table>

                    </td>
                </tr>

                <!-- Pie Institucional -->
                <tr>
                    <td style="background-color: #f8fafc; padding: 22px 30px; border-top: 1px solid #e2e8f0; text-align: center; color: #94a3b8; font-size: 12px; line-height: 1.5;">
                        <strong style="color: #475569;">Alcaldía de La Ceja - Antioquia</strong><br>
                        Área de Tecnologías de la Información y las Comunicaciones (TIC)<br>
                        Canal Oficial: <a href="mailto:sistemasoporte@laceja-antioquia.gov.co" style="color: #2563eb; text-decoration: none;">sistemasoporte@laceja-antioquia.gov.co</a><br>
                        <span style="font-size: 11px; color: #cbd5e1; display: inline-block; margin-top: 6px;">Este es un mensaje automático de notificación; por favor no responda directamente a esta dirección.</span>
                    </td>
                </tr>

            </table>
        </td>
    </tr>
</table>
</body>
</html>
HTML;

    ticket_enviar_correo_brevo($ticket['correo'], $ticket['solicitante'], $asunto, $html);
}

function ticket_notificar_correo_resuelto($ticket, $solucion, $todosTecnicos)
{
    if (empty($ticket['correo'])) {
        return;
    }

    $radicado = htmlspecialchars($ticket['radicado']);
    $solicitante = htmlspecialchars($ticket['solicitante']);
    $dependencia = htmlspecialchars($ticket['dependencia']);
    $solucionHtml = nl2br(htmlspecialchars($solucion));
    $tecnicoPrincipal = htmlspecialchars($todosTecnicos[0]);
    $colaboradores = array_slice($todosTecnicos, 1);
    $fechaCierre = date('Y-m-d H:i');
    $enlaceConsulta = "http://actividades.260mb.net/ticket.php?radicado=" . urlencode($ticket['radicado']);

    $colabsHtml = '';
    if (!empty($colaboradores)) {
        $colabsHtml = '<tr><td style="padding: 10px 16px; font-size: 13px; color: #64748b; border-bottom: 1px solid #f1f5f9;">Técnico(s) Colaborador(es):</td><td style="padding: 10px 16px; font-size: 13px; color: #0f172a; font-weight: 600; border-bottom: 1px solid #f1f5f9;">' . htmlspecialchars(implode(', ', $colaboradores)) . '</td></tr>';
    }

    $asunto = "✅ Ticket {$ticket['radicado']} Resuelto - Mesa de Ayuda Soporte TI";

    $html = <<<HTML
<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Incidente Solucionado - Soporte TI</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f0f2f5; font-family: 'Segoe UI', Helvetica, Arial, sans-serif; -webkit-font-smoothing: antialiased;">
<table border="0" cellpadding="0" cellspacing="0" width="100%" style="background-color: #f0f2f5; padding: 25px 10px;">
    <tr>
        <td align="center">
            <!-- Contenedor Principal -->
            <table border="0" cellpadding="0" cellspacing="0" width="100%" style="max-width: 620px; background-color: #ffffff; border-radius: 14px; overflow: hidden; box-shadow: 0 8px 25px rgba(0,0,0,0.07); border: 1px solid #e2e8f0;">
                
                <!-- Encabezado de Éxito -->
                <tr>
                    <td style="background: linear-gradient(135deg, #065f46 0%, #047857 100%); padding: 32px 30px; text-align: center;">
                        <span style="display: inline-block; background-color: rgba(255,255,255,0.2); color: #ffffff; padding: 4px 14px; border-radius: 20px; font-size: 11px; font-weight: 700; letter-spacing: 1px; text-transform: uppercase; margin-bottom: 8px;">Caso Cerrado Exitosamente</span>
                        <h1 style="color: #ffffff; margin: 0; font-size: 24px; font-weight: 700; letter-spacing: -0.5px;">Incidente Solucionado</h1>
                        <p style="color: #a7f3d0; margin: 6px 0 0 0; font-size: 14px;">Mesa de Ayuda - Alcaldía de La Ceja</p>
                    </td>
                </tr>

                <!-- Cuerpo del Correo -->
                <tr>
                    <td style="padding: 35px 35px 25px 35px;">
                        
                        <!-- Saludo y Notificación -->
                        <p style="margin: 0 0 16px 0; font-size: 16px; color: #1e293b; line-height: 1.5;">
                            Estimado(a) <strong>{$solicitante}</strong>,
                        </p>
                        <p style="margin: 0 0 24px 0; font-size: 14px; color: #475569; line-height: 1.6;">
                            Nos complace informarle que su solicitud de soporte técnico con radicado <strong style="color: #065f46; font-family: monospace; font-size: 15px;">{$radicado}</strong> ha sido <strong>atendida y resuelta con éxito</strong> por el equipo de Sistemas.
                        </p>

                        <!-- BLOQUE 1: SOLUCIÓN BRINDADA -->
                        <div style="background-color: #f0fdf4; border: 1px solid #bbf7d0; border-left: 5px solid #10b981; border-radius: 8px; padding: 18px 20px; margin-bottom: 24px;">
                            <span style="display: block; font-size: 11px; font-weight: 700; color: #047857; text-transform: uppercase; letter-spacing: 1px; margin-bottom: 6px;">
                                🛠️ Solución Aplicada al Incidente
                            </span>
                            <div style="font-size: 14px; color: #14532d; line-height: 1.6;">
                                {$solucionHtml}
                            </div>
                        </div>

                        <!-- BLOQUE 2: QUIÉN RESOLVIÓ EL INCIDENTE (EQUIPO TÉCNICO) -->
                        <table border="0" cellpadding="0" cellspacing="0" width="100%" style="border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 25px; border-collapse: separate; overflow: hidden;">
                            <tr style="background-color: #f8fafc;">
                                <td colspan="2" style="padding: 10px 16px; font-size: 12px; font-weight: 700; color: #334155; text-transform: uppercase; letter-spacing: 0.5px;">
                                    👤 Personal Técnico que Atendió el Requerimiento
                                </td>
                            </tr>
                            <tr>
                                <td style="padding: 10px 16px; font-size: 13px; color: #64748b; width: 40%; border-bottom: 1px solid #f1f5f9;">Técnico Responsable:</td>
                                <td style="padding: 10px 16px; font-size: 13px; color: #0f172a; font-weight: 700; border-bottom: 1px solid #f1f5f9;">
                                    <span style="display: inline-block; background-color: #e0f2fe; color: #0369a1; padding: 2px 8px; border-radius: 4px;">{$tecnicoPrincipal}</span>
                                </td>
                            </tr>
                            {$colabsHtml}
                            <tr>
                                <td style="padding: 10px 16px; font-size: 13px; color: #64748b; border-bottom: 1px solid #f1f5f9;">Dependencia Atendida:</td>
                                <td style="padding: 10px 16px; font-size: 13px; color: #0f172a; border-bottom: 1px solid #f1f5f9;">{$dependencia}</td>
                            </tr>
                            <tr>
                                <td style="padding: 10px 16px; font-size: 13px; color: #64748b;">Fecha y Hora de Cierre:</td>
                                <td style="padding: 10px 16px; font-size: 13px; color: #0f172a;">{$fechaCierre}</td>
                            </tr>
                        </table>

                        <!-- Botón de Ver Registro Oficial -->
                        <table border="0" cellpadding="0" cellspacing="0" width="100%" style="margin: 25px 0 10px 0;">
                            <tr>
                                <td align="center">
                                    <a href="{$enlaceConsulta}" target="_blank" style="display: inline-block; background: linear-gradient(135deg, #059669 0%, #10b981 100%); color: #ffffff; text-decoration: none; font-size: 14px; font-weight: 700; padding: 13px 28px; border-radius: 8px; box-shadow: 0 4px 12px rgba(16,185,129,0.3);">
                                        📄 Ver Constancia Oficial del Caso
                                    </a>
                                </td>
                            </tr>
                        </table>

                    </td>
                </tr>

                <!-- Pie Institucional -->
                <tr>
                    <td style="background-color: #f8fafc; padding: 22px 30px; border-top: 1px solid #e2e8f0; text-align: center; color: #94a3b8; font-size: 12px; line-height: 1.5;">
                        <strong style="color: #475569;">Alcaldía de La Ceja - Antioquia</strong><br>
                        Área de Tecnologías de la Información y las Comunicaciones (TIC)<br>
                        Contacto: <a href="mailto:sistemasoporte@laceja-antioquia.gov.co" style="color: #059669; text-decoration: none;">sistemasoporte@laceja-antioquia.gov.co</a><br>
                        <span style="font-size: 11px; color: #cbd5e1; display: inline-block; margin-top: 6px;">Gracias por hacer uso de los canales formales de soporte técnico.</span>
                    </td>
                </tr>

            </table>
        </td>
    </tr>
</table>
</body>
</html>
HTML;

    ticket_enviar_correo_brevo($ticket['correo'], $ticket['solicitante'], $asunto, $html);
}
