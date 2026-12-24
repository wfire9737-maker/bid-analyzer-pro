<?php
declare(strict_types=1);
require_once __DIR__ . '/common.php';

handle_cors();
send_json(['status' => 'ok', 'service' => 'BidAnalyzer Pro PHP API']);

