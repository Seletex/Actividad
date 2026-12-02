<?php
/**
 * Lectura y escritura de archivos Excel (.xlsx) sin librerías externas.
 *
 * El hosting solo permite subir archivos por FTP y no siempre tiene Composer,
 * así que el libro se arma a mano con la extensión ZipArchive, que viene
 * incluida en PHP.
 */

if (!defined('APP_INICIADA')) {
    http_response_code(403);
    exit('Acceso no permitido');
}

class ExcelEscritor
{
    private $hojas = array();

    /**
     * Agrega una hoja.
     *
     * @param string $nombre   Nombre visible en Excel.
     * @param array  $filas    Lista de filas; cada fila es una lista de valores.
     * @param array  $anchos   Ancho de cada columna (mismo orden que las celdas).
     * @param bool   $encabezado Si la primera fila es encabezado.
     */
    public function agregarHoja($nombre, $filas, $anchos = array(), $encabezado = true)
    {
        $this->hojas[] = array(
            'nombre' => $this->nombreValido($nombre),
            'filas' => array_values($filas),
            'anchos' => array_values($anchos),
            'encabezado' => (bool)$encabezado,
        );
    }

    public function generar()
    {
        if (empty($this->hojas)) {
            $this->agregarHoja('Hoja1', array(array('Sin datos')));
        }
        if (!class_exists('ZipArchive')) {
            throw new RuntimeException('La extensión Zip de PHP no está activa en el servidor.');
        }

        $temporal = tempnam(sys_get_temp_dir(), 'xlsx');
        $zip = new ZipArchive();
        if ($zip->open($temporal, ZipArchive::OVERWRITE) !== true) {
            throw new RuntimeException('No se pudo crear el archivo Excel.');
        }

        $zip->addFromString('[Content_Types].xml', $this->contentTypes());
        $zip->addFromString('_rels/.rels', $this->relsRaiz());
        $zip->addFromString('xl/workbook.xml', $this->workbook());
        $zip->addFromString('xl/_rels/workbook.xml.rels', $this->workbookRels());
        $zip->addFromString('xl/styles.xml', $this->estilos());

        foreach ($this->hojas as $indice => $hoja) {
            $zip->addFromString(
                'xl/worksheets/sheet' . ($indice + 1) . '.xml',
                $this->hojaXml($hoja)
            );
        }

        $zip->close();
        $contenido = file_get_contents($temporal);
        @unlink($temporal);
        return $contenido;
    }

    private function nombreValido($nombre)
    {
        $nombre = preg_replace('/[\[\]\:\*\?\/\\\\]/u', ' ', (string)$nombre);
        $nombre = trim($nombre);
        if ($nombre === '') {
            $nombre = 'Hoja';
        }
        return recortar($nombre, 31);
    }

    private function xml($texto)
    {
        return htmlspecialchars((string)$texto, ENT_QUOTES | ENT_XML1, 'UTF-8');
    }

    private function letraColumna($numero)
    {
        $letra = '';
        $numero = (int)$numero;
        while ($numero > 0) {
            $resto = ($numero - 1) % 26;
            $letra = chr(65 + $resto) . $letra;
            $numero = (int)(($numero - $resto - 1) / 26);
        }
        return $letra;
    }

    private function contentTypes()
    {
        $xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            . '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            . '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            . '<Default Extension="xml" ContentType="application/xml"/>'
            . '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            . '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>';
        foreach ($this->hojas as $indice => $hoja) {
            $xml .= '<Override PartName="/xl/worksheets/sheet' . ($indice + 1)
                . '.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>';
        }
        return $xml . '</Types>';
    }

    private function relsRaiz()
    {
        return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            . '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            . '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            . '</Relationships>';
    }

    private function workbook()
    {
        $xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            . '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
            . ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>';
        foreach ($this->hojas as $indice => $hoja) {
            $xml .= '<sheet name="' . $this->xml($hoja['nombre']) . '" sheetId="' . ($indice + 1)
                . '" r:id="rId' . ($indice + 1) . '"/>';
        }
        return $xml . '</sheets></workbook>';
    }

    private function workbookRels()
    {
        $xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            . '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">';
        foreach ($this->hojas as $indice => $hoja) {
            $xml .= '<Relationship Id="rId' . ($indice + 1)
                . '" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"'
                . ' Target="worksheets/sheet' . ($indice + 1) . '.xml"/>';
        }
        $xml .= '<Relationship Id="rId' . (count($this->hojas) + 1)
            . '" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>';
        return $xml . '</Relationships>';
    }

    private function estilos()
    {
        return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            . '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            . '<fonts count="3">'
            . '<font><sz val="11"/><name val="Calibri"/></font>'
            . '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
            . '<font><b/><sz val="14"/><color rgb="FF4F46E5"/><name val="Calibri"/></font>'
            . '</fonts>'
            . '<fills count="3">'
            . '<fill><patternFill patternType="none"/></fill>'
            . '<fill><patternFill patternType="gray125"/></fill>'
            . '<fill><patternFill patternType="solid"><fgColor rgb="FF4F46E5"/><bgColor indexed="64"/></patternFill></fill>'
            . '</fills>'
            . '<borders count="2">'
            . '<border><left/><right/><top/><bottom/><diagonal/></border>'
            . '<border><left style="thin"><color rgb="FFD1D5DB"/></left><right style="thin"><color rgb="FFD1D5DB"/></right>'
            . '<top style="thin"><color rgb="FFD1D5DB"/></top><bottom style="thin"><color rgb="FFD1D5DB"/></bottom><diagonal/></border>'
            . '</borders>'
            . '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            . '<cellXfs count="4">'
            . '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
            . '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
            . '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            . '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment horizontal="right"/></xf>'
            . '</cellXfs>'
            . '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            . '</styleSheet>';
    }

    private function hojaXml($hoja)
    {
        $filas = $hoja['filas'];
        $anchos = $hoja['anchos'];

        $maxColumnas = 1;
        foreach ($filas as $fila) {
            $maxColumnas = max($maxColumnas, count((array)$fila));
        }
        $maxFilas = count($filas) > 0 ? count($filas) : 1;

        $xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            . '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            . '<dimension ref="A1:' . $this->letraColumna($maxColumnas) . $maxFilas . '"/>'
            . '<sheetViews><sheetView workbookViewId="0">'
            . '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            . '</sheetView></sheetViews>';

        if (!empty($anchos)) {
            $xml .= '<cols>';
            foreach ($anchos as $indice => $ancho) {
                $xml .= '<col min="' . ($indice + 1) . '" max="' . ($indice + 1)
                    . '" width="' . (float)$ancho . '" customWidth="1"/>';
            }
            $xml .= '</cols>';
        }

        $xml .= '<sheetData>';
        foreach ($filas as $numeroFila => $fila) {
            $r = $numeroFila + 1;
            $estilo = ($hoja['encabezado'] && $r === 1) ? 1 : 0;
            $xml .= '<row r="' . $r . '">';
            $columna = 0;
            foreach ((array)$fila as $valor) {
                $columna++;
                $ref = $this->letraColumna($columna) . $r;
                if ($valor === null || $valor === '') {
                    $xml .= '<c r="' . $ref . '" s="' . $estilo . '"/>';
                    continue;
                }
                if (is_int($valor) || is_float($valor)) {
                    $xml .= '<c r="' . $ref . '" s="' . $estilo . '"><v>'
                        . str_replace(',', '.', (string)$valor) . '</v></c>';
                    continue;
                }
                $xml .= '<c r="' . $ref . '" s="' . $estilo . '" t="inlineStr"><is><t xml:space="preserve">'
                    . $this->xml($valor) . '</t></is></c>';
            }
            $xml .= '</row>';
        }
        $xml .= '</sheetData></worksheet>';
        return $xml;
    }
}

class ExcelLector
{
    /** Lee la primera hoja de un .xlsx y devuelve una lista de filas. */
    public static function leer($ruta)
    {
        if (!class_exists('ZipArchive')) {
            throw new RuntimeException('La extensión Zip de PHP no está activa en el servidor.');
        }
        $zip = new ZipArchive();
        if ($zip->open($ruta) !== true) {
            throw new RuntimeException('No se pudo abrir el archivo Excel.');
        }

        $hoja = self::rutaPrimeraHoja($zip);
        $xmlHoja = $zip->getFromName($hoja);
        if ($xmlHoja === false) {
            $zip->close();
            throw new RuntimeException('El archivo no tiene una hoja de cálculo válida.');
        }

        $compartidos = array();
        $xmlCompartidos = $zip->getFromName('xl/sharedStrings.xml');
        if ($xmlCompartidos !== false) {
            $compartidos = self::leerCompartidos($xmlCompartidos);
        }
        $zip->close();

        return self::leerHoja($xmlHoja, $compartidos);
    }

    private static function rutaPrimeraHoja($zip)
    {
        $workbook = $zip->getFromName('xl/workbook.xml');
        $rels = $zip->getFromName('xl/_rels/workbook.xml.rels');
        $destino = 'worksheets/sheet1.xml';

        if ($workbook !== false && $rels !== false) {
            $xmlWorkbook = @simplexml_load_string($workbook);
            $xmlRels = @simplexml_load_string($rels);
            if ($xmlWorkbook && $xmlRels && isset($xmlWorkbook->sheets->sheet[0])) {
                $hoja = $xmlWorkbook->sheets->sheet[0];
                $atributos = $hoja->attributes('http://schemas.openxmlformats.org/officeDocument/2006/relationships');
                $id = isset($atributos['id']) ? (string)$atributos['id'] : '';
                if ($id !== '') {
                    foreach ($xmlRels->Relationship as $rel) {
                        $relId = (string)$rel['Id'];
                        if ($relId === $id) {
                            $destino = ltrim((string)$rel['Target'], '/');
                            if (strpos($destino, 'xl/') !== 0) {
                                $destino = 'xl/' . $destino;
                            }
                        }
                    }
                }
            }
        }
        return $destino;
    }

    private static function leerCompartidos($xml)
    {
        $lista = array();
        $documento = @simplexml_load_string($xml);
        if (!$documento) {
            return $lista;
        }
        foreach ($documento->si as $item) {
            $texto = '';
            if (isset($item->t)) {
                $texto = (string)$item->t;
            } elseif (isset($item->r)) {
                foreach ($item->r as $parte) {
                    $texto .= (string)$parte->t;
                }
            }
            $lista[] = $texto;
        }
        return $lista;
    }

    private static function leerHoja($xml, $compartidos)
    {
        $filas = array();
        $documento = @simplexml_load_string($xml);
        if (!$documento || !isset($documento->sheetData)) {
            return $filas;
        }

        foreach ($documento->sheetData->row as $fila) {
            $valores = array();
            foreach ($fila->c as $celda) {
                $indice = self::indiceColumna((string)$celda['r']);
                $tipo = isset($celda['t']) ? (string)$celda['t'] : '';
                $valor = '';

                if ($tipo === 's') {
                    $posicion = (int)$celda->v;
                    $valor = isset($compartidos[$posicion]) ? $compartidos[$posicion] : '';
                } elseif ($tipo === 'inlineStr') {
                    if (isset($celda->is->t)) {
                        $valor = (string)$celda->is->t;
                    } elseif (isset($celda->is->r)) {
                        foreach ($celda->is->r as $parte) {
                            $valor .= (string)$parte->t;
                        }
                    }
                } elseif ($tipo === 'str') {
                    $valor = (string)$celda->v;
                } elseif ($tipo === 'b') {
                    $valor = ((string)$celda->v === '1') ? '1' : '0';
                } else {
                    $valor = isset($celda->v) ? (string)$celda->v : '';
                    if ($valor !== '' && is_numeric($valor)) {
                        $numero = (float)$valor;
                        // Las fechas de Excel son números cercanos a 45000.
                        if ($numero > 20000 && $numero < 90000) {
                            $valor = self::numeroAFecha($numero);
                        } elseif (floor($numero) == $numero) {
                            $valor = (string)(int)$numero;
                        }
                    }
                }

                while (count($valores) < $indice) {
                    $valores[] = '';
                }
                $valores[$indice] = trim($valor);
            }
            $filas[] = $valores;
        }
        return $filas;
    }

    private static function indiceColumna($referencia)
    {
        if (!preg_match('/^([A-Z]+)/', strtoupper($referencia), $partes)) {
            return 0;
        }
        $letras = $partes[1];
        $numero = 0;
        for ($i = 0; $i < strlen($letras); $i++) {
            $numero = ($numero * 26) + (ord($letras[$i]) - 64);
        }
        return $numero - 1;
    }

    private static function numeroAFecha($numero)
    {
        $segundos = (int)round(($numero - 25569) * 86400);
        $conHora = (($numero - floor($numero)) > 0.00001);
        return gmdate($conHora ? 'Y-m-d H:i:s' : 'Y-m-d', $segundos);
    }
}

/** Fuerza la descarga de un archivo binario. */
function enviar_descarga($contenido, $nombre, $tipoMime)
{
    if (ob_get_level()) {
        @ob_end_clean();
    }
    header('Content-Type: ' . $tipoMime);
    header('Content-Disposition: attachment; filename="' . str_replace('"', '', $nombre) . '"');
    header('Content-Length: ' . strlen($contenido));
    header('Cache-Control: no-store, no-cache, must-revalidate');
    echo $contenido;
    exit;
}
