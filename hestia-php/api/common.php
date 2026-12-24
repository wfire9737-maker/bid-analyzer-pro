<?php
declare(strict_types=1);
ini_set('display_errors', '0');

function handle_cors(): void {
    header('Access-Control-Allow-Origin: *');
    header('Access-Control-Allow-Methods: GET, POST, OPTIONS');
    header('Access-Control-Allow-Headers: Content-Type, X-API-Key');
    if (($_SERVER['REQUEST_METHOD'] ?? '') === 'OPTIONS') {
        http_response_code(200);
        exit;
    }
}

function send_json(array $payload, int $status = 200): void {
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($payload, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

function send_error(string $message, int $status = 500): void {
    send_json(['detail' => $message], $status);
}

function read_json_body(): array {
    $raw = file_get_contents('php://input');
    if ($raw === false || trim($raw) === '') {
        return [];
    }
    $decoded = json_decode($raw, true);
    return is_array($decoded) ? $decoded : [];
}

function resolve_api_key(): string {
    $headerKey = trim((string)($_SERVER['HTTP_X_API_KEY'] ?? ''));
    if ($headerKey !== '') {
        return $headerKey;
    }

    $cfgPath = __DIR__ . '/config.php';
    if (is_file($cfgPath)) {
        $cfg = require $cfgPath;
        if (is_array($cfg)) {
            $k = trim((string)($cfg['GEMINI_API_KEY'] ?? ''));
            if ($k !== '' && $k !== 'YOUR_GEMINI_API_KEY_HERE' && $k !== 'your_gemini_api_key_here') {
                return $k;
            }
        }
    }

    $envFile = dirname(__DIR__) . '/.env';
    if (is_file($envFile)) {
        $lines = @file($envFile, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        if (is_array($lines)) {
            foreach ($lines as $line) {
                if (preg_match('/^\s*GEMINI_API_KEY\s*=\s*(.+)$/', $line, $m)) {
                    $val = trim($m[1], " \t\r\n\"'");
                    if ($val !== '' && $val !== 'your_gemini_api_key_here') {
                        return $val;
                    }
                }
            }
        }
    }

    $envKey = trim((string)getenv('GEMINI_API_KEY'));
    if ($envKey !== '') {
        return $envKey;
    }

    send_error('Gemini API Key missing. Set GEMINI_API_KEY in api/config.php.', 400);
    return '';
}

function gemini_http_json(string $url, array $headers, string $body, int $timeout = 90): array {
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_POST => true,
        CURLOPT_HTTPHEADER => $headers,
        CURLOPT_POSTFIELDS => $body,
        CURLOPT_TIMEOUT => $timeout,
        CURLOPT_CONNECTTIMEOUT => 15,
    ]);
    $response = curl_exec($ch);
    $httpCode = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $curlErr = curl_error($ch);

    if ($response === false) {
        return ['ok' => false, 'code' => 0, 'error' => "Network error: $curlErr", 'data' => null];
    }
    $decoded = json_decode($response, true);
    if ($httpCode < 200 || $httpCode >= 300) {
        $msg = is_array($decoded) && isset($decoded['error']['message'])
            ? (string)$decoded['error']['message']
            : substr($response, 0, 400);
        return ['ok' => false, 'code' => $httpCode, 'error' => "HTTP $httpCode: $msg", 'data' => $decoded];
    }
    return ['ok' => true, 'code' => $httpCode, 'error' => '', 'data' => $decoded];
}

function gemini_generate_with_fallback(array $parts, string $apiKey, bool $jsonMode = true): string {
    $models = [
        'gemini-2.5-flash',
        'gemini-3-flash-preview',
        'gemini-3.1-flash-lite',
        'gemini-flash-lite-latest',
    ];

    $baseConfig = [
        'temperature' => 0.1,
        'maxOutputTokens' => 8192,
    ];
    if ($jsonMode) {
        $baseConfig['responseMimeType'] = 'application/json';
    }

    $lastError = 'No Gemini model succeeded.';
    foreach ($models as $model) {
        $genConfig = $baseConfig;
        if (str_starts_with($model, 'gemini-2.5-flash')) {
            // Disabling hidden thinking cuts structured extraction latency ~3x without hurting accuracy.
            $genConfig['thinkingConfig'] = ['thinkingBudget' => 0];
        }
        $payload = json_encode([
            'contents' => [['parts' => $parts]],
            'generationConfig' => $genConfig,
        ], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);

        $url = "https://generativelanguage.googleapis.com/v1beta/models/{$model}:generateContent";
        $res = gemini_http_json(
            $url,
            ['Content-Type: application/json', "x-goog-api-key: $apiKey"],
            $payload,
            55
        );
        if ($res['ok'] && is_array($res['data'])) {
            $text = $res['data']['candidates'][0]['content']['parts'][0]['text'] ?? null;
            if (is_string($text) && trim($text) !== '') {
                return $text;
            }
            $lastError = "Empty response from $model";
            continue;
        }
        $lastError = $res['error'];
        $code = (int)$res['code'];
        if ($code === 429 || $code === 404 || $code === 503) {
            continue;
        }
        throw new RuntimeException($lastError);
    }

    throw new RuntimeException($lastError);
}

function clean_and_parse_json(string $text): array {
    $clean = trim($text);
    if (str_starts_with($clean, '```')) {
        $clean = preg_replace('/^```(?:json)?\s*/i', '', $clean) ?? $clean;
        $clean = preg_replace('/\s*```$/', '', $clean) ?? $clean;
    }
    $decoded = json_decode($clean, true);
    if (!is_array($decoded)) {
        $start = strpos($clean, '{');
        $end = strrpos($clean, '}');
        if ($start !== false && $end !== false && $end > $start) {
            $decoded = json_decode(substr($clean, $start, $end - $start + 1), true);
        }
    }
    if (!is_array($decoded)) {
        throw new RuntimeException('Failed to parse JSON output from AI model.');
    }
    return $decoded;
}

function as_str(mixed $val, string $default = 'Not Specified in Document'): string {
    if ($val === null) {
        return $default;
    }
    if (is_string($val)) {
        $s = trim($val);
        return $s !== '' ? $s : $default;
    }
    if (is_array($val)) {
        $parts = [];
        foreach ($val as $k => $v) {
            if ($v === null) {
                continue;
            }
            $sv = is_scalar($v) ? trim((string)$v) : json_encode($v, JSON_UNESCAPED_UNICODE);
            if ($sv !== '' && $sv !== false) {
                $parts[] = is_string($k) ? "$k: $sv" : $sv;
            }
        }
        return $parts ? implode('; ', $parts) : $default;
    }
    return (string)$val;
}

function as_str_list(mixed $val): array {
    if (!$val) {
        return [];
    }
    if (is_array($val)) {
        $out = [];
        foreach ($val as $item) {
            $s = as_str($item, '');
            if ($s !== '') {
                $out[] = $s;
            }
        }
        return $out;
    }
    $s = trim((string)$val);
    return $s !== '' ? [$s] : [];
}

function as_dict(mixed $val): array {
    return is_array($val) ? $val : [];
}

function normalize_analysis_data(array $raw): array {
    $es = as_dict($raw['executive_summary'] ?? null);
    $bt = as_dict($raw['basic_tender_information'] ?? null);
    $ts = as_dict($raw['technical_specifications'] ?? null);
    $fi = as_dict($raw['financial_information'] ?? null);
    $el = as_dict($raw['eligibility_criteria'] ?? null);
    $dt = as_dict($raw['important_dates_timeline'] ?? null);
    $ev = as_dict($raw['evaluation_selection_process'] ?? null);
    $pp = as_dict($raw['purchase_preferences'] ?? null);
    $dc = as_dict($raw['delivery_consignee_details'] ?? null);
    $atc = as_dict($raw['buyer_added_atc'] ?? null);
    $lc = as_dict($raw['legal_compliance_conditions'] ?? null);
    $rk = as_dict($raw['risk_analysis'] ?? null);
    $br = as_dict($raw['bidder_recommendations'] ?? null);

    $itemSpecs = [];
    if (is_array($ts['item_wise_specifications'] ?? null)) {
        foreach ($ts['item_wise_specifications'] as $it) {
            if (is_array($it)) {
                $itemSpecs[] = [
                    'item_name' => as_str($it['item_name'] ?? null, 'Item'),
                    'quantity' => as_str($it['quantity'] ?? null),
                    'specifications' => as_str($it['specifications'] ?? null),
                    'standards' => as_str($it['standards'] ?? null),
                ];
            } elseif ($it !== null && trim((string)$it) !== '') {
                $itemSpecs[] = [
                    'item_name' => 'Item',
                    'quantity' => 'Not Specified in Document',
                    'specifications' => trim((string)$it),
                    'standards' => 'Not Specified in Document',
                ];
            }
        }
    }

    $checklist = [];
    if (is_array($raw['required_documents_checklist'] ?? null)) {
        foreach ($raw['required_documents_checklist'] as $doc) {
            if (is_array($doc)) {
                $checklist[] = [
                    'document' => as_str($doc['document'] ?? null, 'Document'),
                    'status' => as_str($doc['status'] ?? null, 'Mandatory'),
                    'purpose' => as_str($doc['purpose'] ?? null),
                ];
            } elseif ($doc !== null && trim((string)$doc) !== '') {
                $checklist[] = [
                    'document' => trim((string)$doc),
                    'status' => 'Mandatory',
                    'purpose' => 'Required for bid submission',
                ];
            }
        }
    }

    $otherDates = [];
    if (is_array($dt['other_key_dates'] ?? null)) {
        foreach ($dt['other_key_dates'] as $od) {
            if (is_array($od)) {
                $otherDates[] = [
                    'label' => as_str($od['label'] ?? null, 'Milestone'),
                    'date' => as_str($od['date'] ?? null),
                ];
            }
        }
    }

    $consignees = [];
    if (is_array($dc['consignees'] ?? null)) {
        foreach ($dc['consignees'] as $c) {
            if (is_array($c)) {
                $consignees[] = [
                    'consignee' => as_str($c['consignee'] ?? ($c['consignee_name'] ?? null), 'Consignee'),
                    'address' => as_str($c['address'] ?? null),
                    'quantity' => as_str($c['quantity'] ?? null),
                    'delivery_period' => as_str($c['delivery_period'] ?? null),
                ];
            }
        }
    }

    $docRefs = [];
    if (is_array($raw['original_document_references'] ?? null)) {
        foreach ($raw['original_document_references'] as $r) {
            if (is_array($r)) {
                $docRefs[] = [
                    'detail' => as_str($r['detail'] ?? null, 'Detail'),
                    'page_number' => as_str($r['page_number'] ?? null, 'Not Specified'),
                    'source_section' => as_str($r['source_section'] ?? null),
                ];
            }
        }
    }

    return [
        'executive_summary' => [
            'overview' => as_str($es['overview'] ?? ($raw['Executive_Summary'] ?? null)),
            'issuing_authority' => as_str($es['issuing_authority'] ?? null),
            'project_name' => as_str($es['project_name'] ?? null),
            'location' => as_str($es['location'] ?? null),
            'scope' => as_str($es['scope'] ?? null),
            'important_highlights' => as_str_list($es['important_highlights'] ?? null),
        ],
        'basic_tender_information' => [
            'tender_id' => as_str($bt['tender_id'] ?? null),
            'publishing_date' => as_str($bt['publishing_date'] ?? null),
            'bid_validity' => as_str($bt['bid_validity'] ?? null),
            'submission_deadline' => as_str($bt['submission_deadline'] ?? null),
            'opening_date' => as_str($bt['opening_date'] ?? null),
            'quantity' => as_str($bt['quantity'] ?? null),
            'category' => as_str($bt['category'] ?? null),
            'submission_method' => as_str($bt['submission_method'] ?? null),
            'contact_details' => as_str($bt['contact_details'] ?? null),
        ],
        'technical_specifications' => [
            'item_wise_specifications' => $itemSpecs,
            'required_standards' => as_str($ts['required_standards'] ?? null),
            'make_model_restrictions' => as_str($ts['make_model_restrictions'] ?? null),
            'compatibility' => as_str($ts['compatibility'] ?? null),
            'technical_compliance' => as_str($ts['technical_compliance'] ?? null),
            'downloadable_specification_references' => as_str($ts['downloadable_specification_references'] ?? null),
        ],
        'financial_information' => [
            'emd' => as_str($fi['emd'] ?? null),
            'epbg' => as_str($fi['epbg'] ?? null),
            'estimated_value' => as_str($fi['estimated_value'] ?? null),
            'tender_fee' => as_str($fi['tender_fee'] ?? null),
            'payment_terms' => as_str($fi['payment_terms'] ?? null),
            'financial_documents' => as_str_list($fi['financial_documents'] ?? null),
            'other_financial_conditions' => as_str($fi['other_financial_conditions'] ?? null),
        ],
        'eligibility_criteria' => [
            'experience_requirements' => as_str($el['experience_requirements'] ?? null),
            'turnover_requirements' => as_str($el['turnover_requirements'] ?? null),
            'mse_relaxation' => as_str($el['mse_relaxation'] ?? null),
            'startup_relaxation' => as_str($el['startup_relaxation'] ?? null),
            'oem_requirements' => as_str($el['oem_requirements'] ?? null),
            'applicable_restrictions' => as_str($el['applicable_restrictions'] ?? null),
        ],
        'required_documents_checklist' => $checklist,
        'important_dates_timeline' => [
            'bid_publication' => as_str($dt['bid_publication'] ?? null),
            'pre_bid_meeting' => as_str($dt['pre_bid_meeting'] ?? null),
            'submission_deadline' => as_str($dt['submission_deadline'] ?? null),
            'opening_date' => as_str($dt['opening_date'] ?? null),
            'bid_validity' => as_str($dt['bid_validity'] ?? null),
            'delivery_deadlines' => as_str($dt['delivery_deadlines'] ?? null),
            'other_key_dates' => $otherDates,
        ],
        'evaluation_selection_process' => [
            'bid_type' => as_str($ev['bid_type'] ?? ($ev['two_packet_bid'] ?? null)),
            'technical_evaluation' => as_str($ev['technical_evaluation'] ?? null),
            'financial_evaluation' => as_str($ev['financial_evaluation'] ?? null),
            'total_value_wise_evaluation' => as_str($ev['total_value_wise_evaluation'] ?? null),
            'reverse_auction' => as_str($ev['reverse_auction'] ?? null),
        ],
        'purchase_preferences' => [
            'mse_preference' => as_str($pp['mse_preference'] ?? null),
            'mii_preference' => as_str($pp['mii_preference'] ?? null),
            'l1_plus_15_rule' => as_str($pp['l1_plus_15_rule'] ?? null),
            'quantity_split_25_percent' => as_str($pp['quantity_split_25_percent'] ?? null),
            'applicable_conditions' => as_str($pp['applicable_conditions'] ?? null),
        ],
        'delivery_consignee_details' => [
            'delivery_address' => as_str($dc['delivery_address'] ?? null),
            'consignees' => $consignees,
            'total_quantity' => as_str($dc['total_quantity'] ?? null),
            'delivery_period' => as_str($dc['delivery_period'] ?? null),
        ],
        'buyer_added_atc' => [
            'buyer_added_clauses' => as_str_list($atc['buyer_added_clauses'] ?? null),
            'payment_conditions' => as_str($atc['payment_conditions'] ?? null),
            'document_rejection_conditions' => as_str($atc['document_rejection_conditions'] ?? null),
        ],
        'legal_compliance_conditions' => [
            'arbitration' => as_str($lc['arbitration'] ?? null),
            'mediation' => as_str($lc['mediation'] ?? null),
            'labour_laws' => as_str($lc['labour_laws'] ?? null),
            'gem_gtc' => as_str($lc['gem_gtc'] ?? null),
            'land_border_restrictions' => as_str($lc['land_border_restrictions'] ?? null),
        ],
        'risk_analysis' => [
            'missing_specifications' => as_str($rk['missing_specifications'] ?? null),
            'disqualification_risks' => as_str($rk['disqualification_risks'] ?? null),
            'document_gaps' => as_str($rk['document_gaps'] ?? null),
            'delivery_risks' => as_str($rk['delivery_risks'] ?? null),
            'commercial_risks' => as_str($rk['commercial_risks'] ?? null),
        ],
        'bidder_recommendations' => [
            'eligibility_assessment' => as_str($br['eligibility_assessment'] ?? null),
            'participation_suitability' => as_str($br['participation_suitability'] ?? null),
            'action_points' => as_str_list($br['action_points'] ?? null),
        ],
        'original_document_references' => $docRefs,
    ];
}

function build_bidalert_analysis_prompt(): string {
    return <<<'PROMPT'
You are a senior BidAlert Tender Analyst AI specialized in Government, GeM, PSU, and Enterprise procurement tenders.
Read the ENTIRE tender document carefully (including NIT, GCC, SCC, BoQ, Technical Specifications, Buyer Added ATC, and Annexures) and produce a complete 15-section Bid Analysis Report in STRICT JSON.

CRITICAL RULES:
1. NO GUESSING: Extract only facts explicitly present in the document (except Risk Analysis and Bidder Recommendations, which must be strictly grounded in the extracted facts).
2. REFERENCE RESOLUTION: If a clause says "Refer to ATC / Annexure / Clause X", search the whole document and extract the actual requirement.
3. MISSING VALUES: If a specific field is genuinely absent from the document, write "Not Specified in Document". Never omit required JSON keys.
4. NORMALIZATION: Dates in DD-MM-YYYY (with HH:mm if present); preserve original currency symbols (INR / Rs / ₹ / $ / %).
5. PAGE REFERENCES: Provide accurate page numbers ("Page N") and source sections in `original_document_references`.
6. CONCISENESS: Keep string values crisp and factual (1-2 sentences or key values only); cap `original_document_references` at 15 key citations and `item_wise_specifications` / checklists to the essential items.
7. OUTPUT ONLY VALID RAW JSON matching the exact schema below (no markdown fences, no commentary).

REQUIRED JSON SCHEMA:
{
  "executive_summary": {
    "overview": "3-5 sentence overview of what is being procured, tender model, and commercial significance",
    "issuing_authority": "Buying organization / ministry / department",
    "project_name": "Title of tender / work / goods",
    "location": "City / State / Consignee region",
    "scope": "Concise summary of core scope of work & deliverables",
    "important_highlights": ["Key highlight 1", "Key highlight 2", "Key highlight 3"]
  },
  "basic_tender_information": {
    "tender_id": "Bid / Tender Reference Number",
    "publishing_date": "DD-MM-YYYY",
    "bid_validity": "Bid offer validity days",
    "submission_deadline": "DD-MM-YYYY HH:mm",
    "opening_date": "DD-MM-YYYY HH:mm",
    "quantity": "Total quantity & unit",
    "category": "Item / Service category",
    "submission_method": "Online / GeM / eProcurement portal details",
    "contact_details": "Buyer officer name / phone / email / address"
  },
  "technical_specifications": {
    "item_wise_specifications": [
      {
        "item_name": "Item or schedule title",
        "quantity": "Quantity & unit",
        "specifications": "Key technical parameters",
        "standards": "Required standards / certifications"
      }
    ],
    "required_standards": "IS / ISO / IEC / BIS / RDSO / other standards required",
    "make_model_restrictions": "Approved brands/makes/OEM constraints or Not Specified in Document",
    "compatibility": "Compatibility, integration, or interoperability requirements",
    "technical_compliance": "Compliance statement, type tests, inspection, warranty/AMC requirements",
    "downloadable_specification_references": "Referenced ATC PDFs, specification documents, drawings, or URLs/filenames"
  },
  "financial_information": {
    "emd": "EMD amount, submission mode, and exemption rules",
    "epbg": "ePBG percentage, validity duration, and submission deadline",
    "estimated_value": "Estimated bid value with currency or Not Disclosed",
    "tender_fee": "Tender/Document fee or Exempted/Not Applicable",
    "payment_terms": "Payment milestone percentages, invoicing & release timeline",
    "financial_documents": ["Audited balance sheets", "Turnover certificate / CA certificate", "EMD / exemption proof"],
    "other_financial_conditions": "LD/penalty, price variation, taxes/GST, security deposit, other financial terms"
  },
  "eligibility_criteria": {
    "experience_requirements": "Years of experience, similar work & past performance criteria",
    "turnover_requirements": "Minimum average annual turnover (bidder & OEM if applicable) and financial years",
    "mse_relaxation": "MSE exemption/relaxation for experience, turnover, and EMD",
    "startup_relaxation": "Startup exemption/relaxation for experience, turnover, and EMD",
    "oem_requirements": "OEM authorization (MAF), OEM turnover, service center, local content",
    "applicable_restrictions": "Debarment/blacklisting, JV/consortium rules, geographical or other restrictions"
  },
  "required_documents_checklist": [
    {
      "document": "Document or certificate name",
      "status": "Mandatory or Conditional",
      "purpose": "Purpose / qualifying condition"
    }
  ],
  "important_dates_timeline": {
    "bid_publication": "DD-MM-YYYY HH:mm",
    "pre_bid_meeting": "DD-MM-YYYY HH:mm or Not Applicable",
    "submission_deadline": "DD-MM-YYYY HH:mm",
    "opening_date": "DD-MM-YYYY HH:mm",
    "bid_validity": "Validity days / end date",
    "delivery_deadlines": "Delivery / completion schedule from PO/contract",
    "other_key_dates": [
      {"label": "Clarification / RA / Inspection date", "date": "DD-MM-YYYY or rule"}
    ]
  },
  "evaluation_selection_process": {
    "bid_type": "Single Packet Bid or Two Packet Bid (state strictly based on the document)",
    "technical_evaluation": "Technical evaluation methodology, QCBS/scoring, sample/demo requirements",
    "financial_evaluation": "Price bid evaluation method & L1 selection basis",
    "total_value_wise_evaluation": "Total-value-wise vs item-wise / group-wise evaluation",
    "reverse_auction": "Reverse Auction applicability, H1 elimination, and RA rules"
  },
  "purchase_preferences": {
    "mse_preference": "MSE purchase preference applicability and price band rules",
    "mii_preference": "Make in India (MII) Class-I / Class-II preference and minimum local content %",
    "l1_plus_15_rule": "L1 + 15% matching opportunity rules for MSE/MII",
    "quantity_split_25_percent": "25% (or split) quantity reservation conditions",
    "applicable_conditions": "Sub-division, splitting feasibility, and preference priority rules"
  },
  "delivery_consignee_details": {
    "delivery_address": "Primary delivery location(s)",
    "consignees": [
      {
        "consignee": "Consignee / Reporting Officer / Office",
        "address": "Full consignee address",
        "quantity": "Assigned quantity",
        "delivery_period": "Delivery days / timeline"
      }
    ],
    "total_quantity": "Total delivery quantity",
    "delivery_period": "Overall delivery & installation timeline"
  },
  "buyer_added_atc": {
    "buyer_added_clauses": ["Key buyer-added ATC clause 1", "Key buyer-added ATC clause 2"],
    "payment_conditions": "Specific ATC payment / milestone / deduction conditions",
    "document_rejection_conditions": "Specific ATC conditions leading to technical/bid rejection"
  },
  "legal_compliance_conditions": {
    "arbitration": "Arbitration clause, seat/venue, appointing authority",
    "mediation": "Mediation / pre-arbitration dispute resolution terms",
    "labour_laws": "EPF, ESI, Minimum Wages, Contract Labour compliance terms",
    "gem_gtc": "Applicable GeM GTC / GFR / standard public procurement clauses",
    "land_border_restrictions": "GFR Rule 144(xi) land-border sharing restrictions & undertaking requirements"
  },
  "risk_analysis": {
    "missing_specifications": "Unclear, incomplete, or missing technical specifications/drawings",
    "disqualification_risks": "Critical disqualification triggers (mandatory docs, MAF, declarations)",
    "document_gaps": "Potential documentation or certification bottlenecks",
    "delivery_risks": "Aggressive delivery timelines, LD penalties, site readiness risks",
    "commercial_risks": "Payment delays, ePBG lock-in, fixed-price exposure, warranty/SLA risks"
  },
  "bidder_recommendations": {
    "eligibility_assessment": "Summary of eligibility thresholds a bidder must verify",
    "participation_suitability": "Suitability assessment (Recommended / Conditional / High Risk) with reason",
    "action_points": ["Immediate action step 1", "Immediate action step 2", "Immediate action step 3"]
  },
  "original_document_references": [
    {
      "detail": "Extracted item/clause summary (cover key facts across sections)",
      "page_number": "Page N",
      "source_section": "Section / Table / Clause heading"
    }
  ]
}
PROMPT;
}

