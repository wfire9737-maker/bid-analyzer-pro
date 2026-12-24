<?php
declare(strict_types=1);
require_once __DIR__ . '/common.php';

handle_cors();

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    send_error('Method not allowed', 405);
}

function resolve_lang_code(string $targetLang): string {
    static $map = [
        'afrikaans' => 'af', 'albanian' => 'sq', 'amharic' => 'am', 'arabic' => 'ar',
        'armenian' => 'hy', 'azerbaijani' => 'az', 'basque' => 'eu', 'belarusian' => 'be',
        'bengali' => 'bn', 'bosnian' => 'bs', 'bulgarian' => 'bg', 'catalan' => 'ca',
        'cebuano' => 'ceb', 'chinese (simplified)' => 'zh-CN', 'chinese (traditional)' => 'zh-TW',
        'corsican' => 'co', 'croatian' => 'hr', 'czech' => 'cs', 'danish' => 'da',
        'dutch' => 'nl', 'english' => 'en', 'esperanto' => 'eo', 'estonian' => 'et',
        'finnish' => 'fi', 'french' => 'fr', 'frisian' => 'fy', 'galician' => 'gl',
        'georgian' => 'ka', 'german' => 'de', 'greek' => 'el', 'gujarati' => 'gu',
        'haitian creole' => 'ht', 'hausa' => 'ha', 'hawaiian' => 'haw', 'hebrew' => 'iw',
        'hindi' => 'hi', 'hmong' => 'hmn', 'hungarian' => 'hu', 'icelandic' => 'is',
        'igbo' => 'ig', 'indonesian' => 'id', 'irish' => 'ga', 'italian' => 'it',
        'japanese' => 'ja', 'javanese' => 'jw', 'kannada' => 'kn', 'kazakh' => 'kk',
        'khmer' => 'km', 'kinyarwanda' => 'rw', 'korean' => 'ko', 'kurdish' => 'ku',
        'kyrgyz' => 'ky', 'lao' => 'lo', 'latin' => 'la', 'latvian' => 'lv',
        'lithuanian' => 'lt', 'luxembourgish' => 'lb', 'macedonian' => 'mk', 'malagasy' => 'mg',
        'malay' => 'ms', 'malayalam' => 'ml', 'maltese' => 'mt', 'maori' => 'mi',
        'marathi' => 'mr', 'mongolian' => 'mn', 'myanmar (burmese)' => 'my', 'nepali' => 'ne',
        'norwegian' => 'no', 'odia (oriya)' => 'or', 'pashto' => 'ps', 'persian' => 'fa',
        'polish' => 'pl', 'portuguese' => 'pt', 'punjabi' => 'pa', 'romanian' => 'ro',
        'russian' => 'ru', 'samoan' => 'sm', 'scots gaelic' => 'gd', 'serbian' => 'sr',
        'sesotho' => 'st', 'shona' => 'sn', 'sindhi' => 'sd', 'sinhala (sinhalese)' => 'si',
        'slovak' => 'sk', 'slovenian' => 'sl', 'somali' => 'so', 'spanish' => 'es',
        'sundanese' => 'su', 'swahili' => 'sw', 'swedish' => 'sv', 'tagalog (filipino)' => 'tl',
        'tajik' => 'tg', 'tamil' => 'ta', 'tatar' => 'tt', 'telugu' => 'te',
        'thai' => 'th', 'turkish' => 'tr', 'turkmen' => 'tk', 'ukrainian' => 'uk',
        'urdu' => 'ur', 'uyghur' => 'ug', 'uzbek' => 'uz', 'vietnamese' => 'vi',
        'welsh' => 'cy', 'xhosa' => 'xh', 'yiddish' => 'yi', 'yoruba' => 'yo',
        'zulu' => 'zu',
    ];
    $key = strtolower(trim($targetLang));
    return $map[$key] ?? $key;
}

function gtx_translate(string $text, string $targetCode): string {
    $ch = curl_init('https://translate.googleapis.com/translate_a/single');
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_POST => true,
        CURLOPT_HTTPHEADER => [
            'User-Agent: Mozilla/5.0',
            'Content-Type: application/x-www-form-urlencoded;charset=UTF-8',
        ],
        CURLOPT_POSTFIELDS => http_build_query([
            'client' => 'gtx',
            'sl' => 'auto',
            'tl' => $targetCode,
            'dt' => 't',
            'q' => $text,
        ]),
        CURLOPT_TIMEOUT => 25,
        CURLOPT_CONNECTTIMEOUT => 10,
    ]);
    $raw = curl_exec($ch);
    $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $err = curl_error($ch);

    if ($raw === false || $code < 200 || $code >= 300) {
        throw new RuntimeException($raw === false ? "GTX curl error: $err" : "GTX HTTP $code");
    }
    $decoded = json_decode($raw, true);
    if (!is_array($decoded) || !is_array($decoded[0] ?? null)) {
        return $text;
    }
    $out = '';
    foreach ($decoded[0] as $seg) {
        if (is_array($seg) && isset($seg[0])) {
            $out .= (string)$seg[0];
        }
    }
    return $out !== '' ? $out : $text;
}

function chunk_texts_by_budget(array $texts, int $maxItems = 25, int $maxChars = 3000): array {
    $batches = [];
    $current = [];
    $chars = 0;
    foreach ($texts as $t) {
        $len = strlen($t);
        if ($current && (count($current) >= $maxItems || ($chars + $len) > $maxChars)) {
            $batches[] = $current;
            $current = [];
            $chars = 0;
        }
        $current[] = $t;
        $chars += $len;
    }
    if ($current) {
        $batches[] = $current;
    }
    return $batches;
}

function collect_unique_strings(mixed $node, array &$out, array &$seen): void {
    if (is_array($node)) {
        foreach ($node as $k => $v) {
            if (is_string($k) && str_starts_with($k, '_')) {
                continue;
            }
            collect_unique_strings($v, $out, $seen);
        }
    } elseif (is_string($node) && trim($node) !== '') {
        $t = substr($node, 0, 4500);
        if (!isset($seen[$t])) {
            $seen[$t] = true;
            $out[] = $t;
        }
    }
}

function rebuild_translated(mixed $node, array $translations): mixed {
    if (is_array($node)) {
        $out = [];
        foreach ($node as $k => $v) {
            $out[$k] = (is_string($k) && str_starts_with($k, '_'))
                ? $v
                : rebuild_translated($v, $translations);
        }
        return $out;
    }
    if (is_string($node) && trim($node) !== '') {
        $key = substr($node, 0, 4500);
        return $translations[$key] ?? $node;
    }
    return $node;
}

try {
    $body = read_json_body();
    $inputData = $body['data'] ?? null;
    $targetLang = trim((string)($body['target_lang'] ?? 'Hindi'));

    if (!$inputData || !is_array($inputData)) {
        send_json(['translated_data' => null]);
    }

    $unique = [];
    $seen = [];
    collect_unique_strings($inputData, $unique, $seen);
    if (!$unique) {
        send_json(['translated_data' => $inputData]);
    }

    $code = resolve_lang_code($targetLang);
    $translations = [];
    $sep = "\n[998877]\n";

    try {
        $batches = chunk_texts_by_budget($unique, 25, 3000);
        foreach ($batches as $chunk) {
            if (count($chunk) === 1) {
                $translations[$chunk[0]] = gtx_translate($chunk[0], $code);
                continue;
            }
            $joined = implode($sep, $chunk);
            $translatedJoined = gtx_translate($joined, $code);
            $parts = array_map('trim', preg_split('/\[\s*998877\s*\]/', $translatedJoined) ?: []);
            if (count($parts) === count($chunk)) {
                foreach ($chunk as $i => $orig) {
                    $translations[$orig] = $parts[$i] !== '' ? $parts[$i] : $orig;
                }
            } else {
                foreach ($chunk as $orig) {
                    $translations[$orig] = gtx_translate($orig, $code);
                }
            }
        }
    } catch (Throwable $gtxErr) {
        // Fallback to Gemini JSON batching if GTX is unreachable
        $apiKey = resolve_api_key();
        $batches = chunk_texts_by_budget($unique, 25, 3000);
        foreach ($batches as $chunk) {
            $indexed = [];
            foreach ($chunk as $i => $val) {
                $indexed[(string)$i] = $val;
            }
            $prompt = "Translate every string value in the following JSON object into {$targetLang}. "
                . "Preserve all JSON keys exactly as strings (\"0\", \"1\", ...). Return ONLY a valid JSON object.\n\n"
                . json_encode($indexed, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
            $resp = gemini_generate_with_fallback([['text' => $prompt]], $apiKey, true);
            $parsed = clean_and_parse_json($resp);
            foreach ($chunk as $i => $orig) {
                $v = $parsed[(string)$i] ?? null;
                $translations[$orig] = ($v !== null && trim((string)$v) !== '') ? trim((string)$v) : $orig;
            }
        }
    }

    send_json(['translated_data' => rebuild_translated($inputData, $translations)]);
} catch (Throwable $e) {
    send_error('Translation service failed: ' . $e->getMessage(), 502);
}

