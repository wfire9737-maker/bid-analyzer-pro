<?php
declare(strict_types=1);
require_once __DIR__ . '/common.php';

handle_cors();

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    send_error('Method not allowed', 405);
}

function extract_pdf_text_with_pdftotext(string $pdfPath, int $maxPages = 120): ?string {
    $disabled = array_map('trim', explode(',', (string)ini_get('disable_functions')));
    if (!function_exists('proc_open') || in_array('proc_open', $disabled, true)) {
        return null;
    }

    $candidates = ['/usr/bin/pdftotext', '/usr/local/bin/pdftotext', 'pdftotext'];
    $bin = null;
    foreach ($candidates as $cand) {
        if ($cand === 'pdftotext' || @is_executable($cand)) {
            $bin = $cand;
            break;
        }
    }
    if ($bin === null) {
        return null;
    }

    $descriptors = [
        0 => ['pipe', 'r'],
        1 => ['pipe', 'w'],
        2 => ['pipe', 'w'],
    ];
    $proc = @proc_open([$bin, '-f', '1', '-l', (string)$maxPages, $pdfPath, '-'], $descriptors, $pipes);
    if (!is_resource($proc)) {
        return null;
    }

    @fclose($pipes[0]);
    $stdout = stream_get_contents($pipes[1]);
    @fclose($pipes[1]);
    @fclose($pipes[2]);
    $exitCode = proc_close($proc);

    if ($exitCode !== 0 || !is_string($stdout) || strlen(trim($stdout)) <= 50) {
        return null;
    }

    $pages = explode("\f", $stdout);
    $chunks = [];
    foreach ($pages as $idx => $pageText) {
        $trimmed = trim($pageText);
        if ($trimmed !== '') {
            $chunks[] = '=== PAGE ' . ($idx + 1) . " ===\n" . $trimmed;
        }
    }
    if (!$chunks) {
        return null;
    }
    return substr(implode("\n\n", $chunks), 0, 180000);
}

try {
    $apiKey = resolve_api_key();

    if (!isset($_FILES['file']) || !is_array($_FILES['file'])) {
        send_error('No file uploaded.', 422);
    }

    $upload = $_FILES['file'];
    if (($upload['error'] ?? UPLOAD_ERR_NO_FILE) !== UPLOAD_ERR_OK) {
        send_error('File upload failed with error code: ' . (int) ($upload['error'] ?? -1), 400);
    }

    $tmpPath = (string) ($upload['tmp_name'] ?? '');
    $origName = (string) ($upload['name'] ?? 'document.pdf');
    $size = (int) ($upload['size'] ?? 0);

    if ($tmpPath === '' || !is_uploaded_file($tmpPath) || $size <= 0) {
        send_error('Uploaded file is empty or invalid.', 400);
    }

    $ext = strtolower(pathinfo($origName, PATHINFO_EXTENSION));
    $prompt = build_bidalert_analysis_prompt();

    if ($ext === 'txt') {
        $rawText = file_get_contents($tmpPath);
        if ($rawText === false || trim($rawText) === '') {
            send_error('Uploaded text file is empty.', 400);
        }
        $safeText = substr($rawText, 0, 180000);
        $parts = [
            ['text' => $prompt],
            ['text' => "\n\n=== PAGE 1 ===\n" . $safeText],
        ];
        $responseText = gemini_generate_with_fallback($parts, $apiKey, true);
        $normalized = normalize_analysis_data(clean_and_parse_json($responseText));
        $normalized['_full_text_context'] = "=== PAGE 1 ===\n" . $safeText;
        send_json($normalized);
    }

    $extractedText = extract_pdf_text_with_pdftotext($tmpPath);
    if ($extractedText !== null) {
        $parts = [
            ['text' => $prompt],
            ['text' => "\n\nDOCUMENT TEXT:\n" . $extractedText],
        ];
        $responseText = gemini_generate_with_fallback($parts, $apiKey, true);
        $normalized = normalize_analysis_data(clean_and_parse_json($responseText));
        $normalized['_full_text_context'] = $extractedText;
        send_json($normalized);
    }

    if ($size > 18 * 1024 * 1024) {
        send_error('PDF exceeds 18MB inline limit for PHP mode. Please upload a PDF under 18MB.', 413);
    }

    $bytes = file_get_contents($tmpPath);
    if ($bytes === false) {
        send_error('Failed to read uploaded PDF.', 500);
    }

    $parts = [
        ['inline_data' => ['mime_type' => 'application/pdf', 'data' => base64_encode($bytes)]],
        ['text' => $prompt],
    ];
    $responseText = gemini_generate_with_fallback($parts, $apiKey, true);
    $normalized = normalize_analysis_data(clean_and_parse_json($responseText));
    $normalized['_full_text_context'] = json_encode($normalized, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    send_json($normalized);
} catch (Throwable $e) {
    send_error($e->getMessage(), 500);
}

