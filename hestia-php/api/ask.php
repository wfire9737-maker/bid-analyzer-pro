<?php
declare(strict_types=1);
require_once __DIR__ . '/common.php';

handle_cors();

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    send_error('Method not allowed', 405);
}

try {
    $body = read_json_body();
    $question = trim((string)($body['question'] ?? ''));
    $context = $body['context'] ?? '';
    $contextStr = is_string($context) ? $context : (string)json_encode($context, JSON_UNESCAPED_UNICODE);

    if ($question === '' || trim($contextStr) === '') {
        send_error('Missing question or context', 400);
    }

    $apiKey = resolve_api_key();
    $truncated = substr($contextStr, 0, 150000);

    $prompt = "You are a helpful expert assistant for a tender/bid document.\n\n"
        . "CONTEXT (Extracted Tender Report / Document Content):\n{$truncated}\n\n"
        . "Question: {$question}\n\n"
        . "Answer the question concisely and accurately based strictly on the provided context, citing page numbers if available. If the answer is not in the context, state that clearly.";

    $answer = gemini_generate_with_fallback([['text' => $prompt]], $apiKey, false);
    send_json(['answer' => $answer]);
} catch (Throwable $e) {
    send_error($e->getMessage(), 500);
}

