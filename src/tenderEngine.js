import * as pdfjsLib from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

const MISSING_VALUES = new Set(['', 'not specified in document', 'not specified', 'n/a', 'none', 'null', 'undefined']);

function isMissing(val) {
  if (val === null || val === undefined) return true;
  if (Array.isArray(val)) return val.length === 0;
  return MISSING_VALUES.has(String(val).trim().toLowerCase());
}

function ok(val) {
  return !isMissing(val);
}

function classifyTenderLink(url) {
  const u = String(url || '').toLowerCase();
  if (/boq|bill.*quant/.test(u)) return 'BOQ / Item Sheet';
  if (/atc|additional.*term/.test(u)) return 'Buyer ATC Document';
  if (/spec|catalog|datasheet|technical|drawing|pdf/.test(u)) return 'Specification Document';
  if (/gem\.gov\.in/.test(u)) return 'GeM Tender Attachment';
  return 'External Reference Link';
}

/**
 * Extract readable text and embedded hyperlinks from a PDF or plain-text file on the user's device.
 */
export async function extractDocumentTextClient(file, onProgress) {
  if (!file) throw new Error('No file selected.');
  const name = (file.name || '').toLowerCase();
  const isPdf = name.endsWith('.pdf') || file.type === 'application/pdf';

  if (!isPdf) {
    if (onProgress) onProgress(40);
    const text = await file.text();
    const urlMatches = text.match(/https?:\/\/[^\s<>)"'\\]+/gi) || [];
    const seen = new Set();
    const links = [];
    for (const raw of urlMatches) {
      const url = raw.replace(/[.,;)]+$/, '');
      if (/^https?:\/\//i.test(url) && !seen.has(url)) {
        seen.add(url);
        links.push({ url, page: 1, label: classifyTenderLink(url) });
      }
    }
    if (onProgress) onProgress(100);
    return { text, pageCount: 1, links };
  }

  if (onProgress) onProgress(8);
  const buffer = await file.arrayBuffer();
  if (onProgress) onProgress(15);

  const loadingTask = pdfjsLib.getDocument({ data: buffer });
  const pdf = await loadingTask.promise;
  const totalPages = pdf.numPages || 1;
  const pages = [];
  const links = [];
  const seenUrls = new Set();

  const addLink = (rawUrl, pageNum) => {
    const url = String(rawUrl || '').trim().replace(/[.,;)]+$/, '');
    if (!/^https?:\/\//i.test(url) || seenUrls.has(url)) return;
    if (/^(https?:\/\/)?(www\.)?(w3\.org|schemas\.openxmlformats\.org|ns\.adobe\.com)/i.test(url)) return;
    seenUrls.add(url);
    links.push({ url, page: pageNum, label: classifyTenderLink(url) });
  };

  for (let pageNum = 1; pageNum <= totalPages; pageNum++) {
    const page = await pdf.getPage(pageNum);
    const content = await page.getTextContent();
    const rows = [];
    let currentY = null;
    let currentLine = [];

    for (const item of content.items || []) {
      const str = (item.str || '').replace(/\s+/g, ' ');
      if (!str.trim()) continue;
      const y = Array.isArray(item.transform) ? Math.round(item.transform[5]) : 0;
      if (currentY === null || Math.abs(y - currentY) <= 3) {
        currentLine.push(str.trim());
        if (currentY === null) currentY = y;
      } else {
        if (currentLine.length) rows.push(currentLine.join(' '));
        currentLine = [str.trim()];
        currentY = y;
      }
    }
    if (currentLine.length) rows.push(currentLine.join(' '));
    const pageText = rows.join('\n');
    pages.push(pageText);

    // 1. Extract clickable PDF link annotations
    try {
      const annots = await page.getAnnotations();
      for (const ann of annots || []) {
        if (ann && ann.subtype === 'Link' && ann.url) {
          addLink(ann.url, pageNum);
        }
      }
    } catch {
      // Ignore annotation errors on malformed PDFs
    }

    // 2. Also capture plain-text URLs printed on the page
    const textUrls = pageText.match(/https?:\/\/[^\s<>)"'\\]+/gi) || [];
    for (const u of textUrls) {
      addLink(u, pageNum);
    }

    if (onProgress) {
      const pct = 15 + Math.round((pageNum / totalPages) * 85);
      onProgress(Math.min(100, pct));
    }
  }

  return {
    text: pages.map((p, idx) => `[[PAGE:${idx + 1}]]\n${p}`).join('\n\n'),
    pageCount: totalPages,
    links: links.slice(0, 30),
  };
}

/**
 * Strip repetitive GeM bilingual Hindi prefixes, Devanagari characters, and page markers.
 */
export function preprocessTenderText(rawText) {
  if (!rawText) return '';
  let text = String(rawText).replace(/\r\n/g, '\n');
  text = text.replace(/^\s*\[\[PAGE:\d+\]\]\s*$/gm, '');
  text = [...text]
    .map((ch) => {
      const code = ch.charCodeAt(0);
      return code < 32 && ch !== '\n' && ch !== '\r' && ch !== '\t' ? ' ' : ch;
    })
    .join('');

  const cleanedLines = [];
  for (const rawLine of text.split('\n')) {
    const trimmed = rawLine.trim();
    if (!trimmed) continue;
    // On bilingual "Hindi / English" GeM lines, keep only the clean English portion after '/'
    if (trimmed.includes('/') && /[\u0900-\u097F]/.test(trimmed)) {
      const afterSlash = trimmed.split('/').slice(1).join('/').replace(/[\u0900-\u097F]+/g, ' ');
      const eng = afterSlash.replace(/\s+/g, ' ').replace(/^[ :;|,-]+/, '').trim();
      if (eng && /[A-Za-z0-9]/.test(eng)) {
        cleanedLines.push(eng);
      }
      continue;
    }
    const noHindi = trimmed
      .replace(/[\u0900-\u097F]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    if (noHindi && /[A-Za-z0-9]/.test(noHindi)) {
      cleanedLines.push(noHindi);
    }
  }
  return cleanedLines.join('\n').trim();
}

function stripHindiStrict(val) {
  return String(val ?? '')
    .replace(/[\u0900-\u097F]+/g, ' ')
    .replace(/\s+/g, ' ')
    .replace(/^[\s/|:;,.-]+|[\s|:;,-]+$/g, '')
    .trim();
}

function isValidStrict(val, validator) {
  const s = stripHindiStrict(val);
  if (!s || MISSING_VALUES.has(s.toLowerCase())) return false;
  if (/^(and|or|of|to|the|for|in|as|by|with|per|from)$/i.test(s)) return false;
  if (/^(and|of|or|to|with|for)\s+/i.test(s)) return false;
  return validator ? validator(s) : true;
}

function extractStrict(text, patterns, validator) {
  for (const pat of patterns) {
    const m = text.match(pat);
    if (m && m[1]) {
      const cleaned = stripHindiStrict(m[1]);
      if (isValidStrict(cleaned, validator)) {
        return cleaned;
      }
    }
  }
  return '';
}

function extractFirstMatch(text, patterns) {
  return extractStrict(text, patterns, null);
}

function extractAllEmails(text) {
  const matches = text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g) || [];
  return [...new Set(matches)].slice(0, 4).join(', ');
}

export function detectContradictionsAndTraps(sourceText) {
  const alerts = [];

  if (/signature\s+and\s+seal\s+on\s+each\s+page|sign(?:ed)?\s*(?:&|and)\s*seal(?:ed)?\s+every\s+page/i.test(sourceText)) {
    alerts.push({
      level: 'danger',
      title: 'Sign & Seal Every Page of Deliverables',
      text: 'All pages of the specification/deliverables list must carry signature and seal or face rejection.',
      page: 'Buyer ATC',
    });
  }

  if (/non[\s-]*judicial\s*stamp\s*paper/i.test(sourceText)) {
    alerts.push({
      level: 'danger',
      title: 'Non-Judicial Stamp Paper Required',
      text: 'Non-blacklisting declaration must be executed on appropriate non-judicial stamp paper.',
      page: 'Buyer ATC',
    });
  }

  if (/with\s*in\s*24\s*hours/i.test(sourceText)) {
    alerts.push({
      level: 'danger',
      title: '24-Hour Mobilization SLA',
      text: 'Asset/service must be positioned within 24 hours of placing the order.',
      page: 'Buyer ATC',
    });
  }

  if (/same\s+IP\s*(?:address)?/i.test(sourceText)) {
    alerts.push({
      level: 'danger',
      title: 'Same IP Bid Disqualification',
      text: 'Bids submitted from the same IP address are liable for summary rejection.',
      page: 'Buyer ATC',
    });
  }

  if (/Traders\s+are\s+excluded/i.test(sourceText) && /MSE\s*Purchase\s*Preference\s*[:\s]+Yes/i.test(sourceText)) {
    alerts.push({
      level: 'warn',
      title: 'Trader Exclusion on MSE Purchase Preference',
      text: 'MSE L1+15% purchase preference applies to OEMs/manufacturers only; traders and resellers are excluded.',
      page: 'MSE Clause',
    });
  }

  if (/Buyer['’]s\s*Lab\s*will\s*be\s*the\s*Sole\s*Criteria/i.test(sourceText)) {
    alerts.push({
      level: 'warn',
      title: 'Buyer Lab Sole Acceptance Criteria',
      text: 'Material Test Certificate required; Buyer lab test results are sole criteria for acceptance.',
      page: 'Buyer ATC',
    });
  }

  if (/Bid\s*to\s*RA\s*enabled\s*[:\s]+Yes/i.test(sourceText)) {
    const h1Rule = extractFirstMatch(sourceText, [/RA\s*Qualification\s*Rule\s*[:\s]+([^\n]+)/i]) || 'H1 Elimination';
    alerts.push({
      level: 'warn',
      title: `Reverse Auction Enabled (${h1Rule})`,
      text: 'Initial financial quote must survive Round-1 elimination to participate in Reverse Auction.',
      page: 'Bid Details',
    });
  }

  if (/ePBG\s*Required\s*[:\s]+No/i.test(sourceText) && /\b\d+(?:\.\d+)?%\s*(?:PBG|Performance\s+Bank\s+Guarantee|Performance\s+Security)/i.test(sourceText)) {
    alerts.push({
      level: 'warn',
      title: 'ePBG vs ATC PBG Contradiction',
      text: 'Bid Details list ePBG Required as No, but Buyer ATC references a Performance Security / PBG percentage.',
      page: 'Financial / ATC',
    });
  }

  return alerts;
}

/**
 * Pure client-side deterministic script engine extracting all 8 tender sections.
 */
export function analyzeTenderClient(rawText) {
  const sourceText = preprocessTenderText(rawText);

  const tenderId = extractFirstMatch(sourceText, [
    /\b(GEM\/\d{4}\/[A-Z]\/\d+)\b/i,
    /Bid\s*Number\s*[:\s]+([A-Z0-9/\-_]+)/i,
    /Tender\s*(?:ID|No\.?|Number)\s*[:\s]+([A-Z0-9/\-_]+)/i,
  ]);

  const publishingDate = extractFirstMatch(sourceText, [
    /Dated\s*[:\s]+(\d{2}-\d{2}-\d{4})/i,
    /Publishing\s*Date\s*[:\s]+([^\n]+)/i,
  ]);

  const submissionDeadline = extractFirstMatch(sourceText, [
    /Bid\s*End\s*Date\/Time\s*[:\s\n]+(\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}:\d{2})/i,
    /Submission\s*Deadline\s*[:\s]+([^\n]+)/i,
  ]);

  const openingDate = extractFirstMatch(sourceText, [
    /Bid\s*Opening\s*Date\/Time\s*[:\s\n]+(\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}:\d{2})/i,
    /Opening\s*Date\s*[:\s]+([^\n]+)/i,
  ]);

  const bidValidity = extractFirstMatch(sourceText, [
    /Bid\s*Offer\s*Validity(?:\s*\(From\s*End\s*Date\))?\s*[:\s\n]+(\d+\s*\(?Days?\)?)/i,
    /Bid\s*Validity\s*[:\s\n]+(\d+\s*\(?Days?\)?)/i,
  ]);

  const category = extractFirstMatch(sourceText, [
    /Item\s*Category\s*[:\s]+([^\n]+)/i,
    /Category\s*[:\s]+([^\n]+)/i,
  ]);

  const quantity = extractFirstMatch(sourceText, [
    /Total\s*Quantity\s*[:\s]+([^\n]+)/i,
    /Quantity\s*[:\s]+(\d+(?:\.\d+)?(?:\s*[A-Za-z]+)?)/i,
  ]);

  const ministry = extractFirstMatch(sourceText, [/Ministry\/State\s*Name\s*[:\s]+([^\n]+)/i]);
  const dept = extractFirstMatch(sourceText, [/Department\s*Name\s*[:\s]+([^\n]+)/i]);
  const org = extractFirstMatch(sourceText, [/Organisation\s*Name\s*[:\s]+([^\n]+)/i]);
  const authParts = [];
  for (const part of [org, dept, ministry]) {
    if (part && !authParts.some((existing) => existing.toLowerCase() === part.toLowerCase())) {
      authParts.push(part);
    }
  }
  const authority = authParts.join(', ') || extractFirstMatch(sourceText, [/Issuing\s*Authority\s*[:\s]+([^\n]+)/i]);

  const deliveryPeriod = extractFirstMatch(sourceText, [
    /Delivery\s*Period\s*[:\s]+([^\n]+)/i,
    /Delivery\s*Days\s*\n[^\n]*\s(\d+)\s*$/im,
  ]);
  const deliveryAddr = extractStrict(
    sourceText,
    [
      /Delivery\s*Address\s*[:\s]+([^\n]+)/i,
      /Consignees?\/Reporting\s*Officer\s*Address\s*[:\s]+([^\n]+)/i,
    ],
    (s) => !/^(and|of|quantity|delivery\s+days)/i.test(s) && s.length >= 5
  );

  // Strict postal address extraction: reject rupee amounts, quantities, emails, warranty/clause prose
  const badPinCtxRe = /\b(emd|epbg|pbg|amount|estimated|bid\s+value|total\s+quantity|quantity|inr|rs\.?|gmail|@|clause|mediation|arbitration|warranty|bid\s+details|advisory\s+bank|km|kms)\b/i;
  let pinAddress = '';
  for (const line of sourceText.split('\n')) {
    if (badPinCtxRe.test(line)) continue;
    const m = line.match(/([A-Za-z0-9][A-Za-z0-9\s,.\-/()]{4,95}?\b[1-8]\d{5}\b)/);
    if (m && m[1]) {
      let cand = stripHindiStrict(m[1]);
      // Clean table header prefixes like "Consignee Reporting/Officer Address Quantity Delivery Days 1 Name 560065"
      cand = cand.replace(/^.*?Delivery\s+Days\s+\d+\s+/i, '').trim();
      cand = cand.replace(/^.*?Consignee\s+Reporting\/Officer\s+Address\s+Quantity.*?(\d+\s+)?/i, '').trim();
      if (cand.length >= 5 && !badPinCtxRe.test(cand) && /[A-Za-z]{3,}/.test(cand)) {
        pinAddress = cand;
        break;
      }
    }
  }

  const indianState = extractFirstMatch(sourceText, [
    /\b(Andhra\s+Pradesh|Arunachal\s+Pradesh|Assam|Bihar|Chhattisgarh|Goa|Gujarat|Haryana|Himachal\s+Pradesh|Jharkhand|Karnataka|Kerala|Madhya\s+Pradesh|Maharashtra|Manipur|Meghalaya|Mizoram|Nagaland|Odisha|Punjab|Rajasthan|Sikkim|Tamil\s+Nadu|Telangana|Tripura|Uttar\s+Pradesh|Uttarakhand|West\s+Bengal|Delhi|New\s+Delhi|Chandigarh|Puducherry|Jammu\s+and\s+Kashmir|Ladakh)\b/i,
  ]);

  const officeName = extractStrict(
    sourceText,
    [/Office\s*Name\s*[:\s\n]+([^\n]{3,80})/i],
    (s) => !/contact\s+details|grievance|hod|email|warranty|clause|kms|total\s+quantity/i.test(s)
  );
  const explicitLocation = extractStrict(
    sourceText,
    [
      /\bLocation\s*[:\s]+([^\n]{3,80})/i,
      /\bPlace\s+of\s+(?:Delivery|Supply|Service)\s*[:\s]+([^\n]{3,80})/i,
    ],
    (s) => !/warranty|clause|carry-in|on-site|applicable|kms|contact\s+details|email|gmail|estimated|emd|quantity|total/i.test(s)
  );

  // Never use Ministry/Organisation (e.g. "Indian Army") or prose ("and Quantity") as a geographic Location
  const invalidLocRe = /^(ministry|department|indian\s+army|indian\s+navy|indian\s+air\s+force|n\/a|na|india|none|\*|and\s+quantity|reporting\s+officer|consignee|quantity)$/i;
  const cleanLocCandidate = (v) => {
    if (!v) return '';
    const s = stripHindiStrict(v);
    if (!s || s.length < 3 || invalidLocRe.test(s)) return '';
    if (/^(and|of|or|to|with|for|reporting|quantity|shall|in\s+case|contact\s+details)\b/i.test(s)) return '';
    if (/^(ministry\s+of|department\s+of)\b/i.test(s) && !/\b[1-8]\d{5}\b/.test(s)) return '';
    return s;
  };

  const validDeliveryAddr = cleanLocCandidate(deliveryAddr);

  const location =
    cleanLocCandidate(pinAddress) ||
    cleanLocCandidate(explicitLocation) ||
    validDeliveryAddr ||
    cleanLocCandidate(officeName) ||
    cleanLocCandidate(indianState) ||
    'See Consignee section in PDF';

  const contact = extractAllEmails(sourceText) || extractFirstMatch(sourceText, [/Contact\s*Details\s*[:\s]+([^\n]+)/i]);

  const bidType = extractStrict(
    sourceText,
    [/Type\s*of\s*Bid\s*[:\s\n]+(Two\s+Packet\s+Bid|Single\s+Packet\s+Bid)/i],
    null
  );
  const evalMethod = extractStrict(
    sourceText,
    [/Evaluation\s*Method\s*[:\s\n]+([A-Za-z0-9\s-]{5,55})/i],
    (s) => /evaluation/i.test(s)
  );
  const reverseAuction = extractStrict(
    sourceText,
    [/Bid\s*to\s*RA\s*enabled\s*[:\s\n]+(Yes|No)/i],
    (s) => /^(yes|no)$/i.test(s)
  );

  const emd = extractStrict(
    sourceText,
    [
      /EMD\s*Amount\s*[:\s\n]+((?:Rs\.?|INR)?\s*\d[\d,]*(?:\.\d+)?)/i,
      /EMD\s*Required\s*[:\s\n]+(Yes|No|Exempt(?:ed)?)/i,
    ],
    (s) => /^(yes|no|exempt(?:ed)?)$/i.test(s) || /\d/.test(s)
  );
  const epbg = extractStrict(
    sourceText,
    [
      /ePBG\s*Percentage\(?%?\)?\s*[:\s\n]+(\d+(?:\.\d+)?\s*%?)/i,
      /ePBG\s*Required\s*[:\s\n]+(Yes|No|Exempt(?:ed)?)/i,
    ],
    (s) => /^(yes|no|exempt(?:ed)?)$/i.test(s) || /\d/.test(s)
  );
  const estValue = extractStrict(
    sourceText,
    [/Estimated\s*Bid\s*Value\s*[:\s\n]+((?:Rs\.?|INR)?\s*\d[\d,]*(?:\.\d+)?)/i],
    (s) => /\d/.test(s)
  );
  const tenderFee = extractStrict(
    sourceText,
    [
      /Tender\s*Fee\s*[:\s\n]+((?:Rs\.?|INR)?\s*\d[\d,]*(?:\.\d+)?|Exempt(?:ed)?|Nil|Free|No|Yes)/i,
    ],
    (s) => (/^(yes|no|exempt(?:ed)?|nil|free)$/i.test(s) || /\d/.test(s)) && !/as the case may be/i.test(s)
  );
  const paymentTerms = extractStrict(
    sourceText,
    [
      /Payment\s*Terms\s*[:\s\n]+([^\n]{10,160})/i,
      /(\d{1,3}%\s*payment[^\n.]{5,120})/i,
    ],
    (s) => /\d|crac|pfms|eft|days|supply|delivery/i.test(s)
  );

  const experienceReq = extractStrict(
    sourceText,
    [
      /Years\s*of\s*Past\s*Experience\s*Required[^\n\d]*(\d+\s*Year\(?s?\)?)/i,
      /Years\s*of\s*Past\s*Experience\s*Required[^:\n]*[:\s\n]+(\d+\s*Year\(?s?\)?|Exempt(?:ed)?|No|Yes)/i,
    ],
    (s) => !/same\/similar/i.test(s) && (/\d+\s*year/i.test(s) || /^(yes|no|exempt(?:ed)?)$/i.test(s))
  );
  const turnoverReq = extractStrict(
    sourceText,
    [
      /Minimum\s*Average\s*Annual\s*Turnover[^\n]*?(\d[\d,.]*\s*(?:Lakh|Crore|Cr|Lakhs|INR|Rs\.?)?)/i,
      /Minimum\s*Average\s*Annual\s*Turnover[^:\n]*[:\s\n]+([^\n]{2,45})/i,
    ],
    (s) => !/financial\s+years?\)?$/i.test(s) && (/\d/.test(s) || /^(yes|no|not\s+required|exempt)/i.test(s))
  );
  const oemTurnover = extractStrict(
    sourceText,
    [/OEM\s*Average\s*Turnover[^\n]*?(\d[\d,.]*\s*(?:Lakh|Crore|Cr|Lakhs|INR|Rs\.?)(?:\s*\(s\))?)/i],
    (s) => /\d/.test(s)
  );
  const mseRelax = extractStrict(
    sourceText,
    [/MSE\s*Relaxation[^\n]*?[:\s\n]+(Yes\s*\|\s*(?:Complete|Partial)[^\n]{0,30}|Yes|No)/i],
    (s) => /^(yes|no)/i.test(s) && !/^experience/i.test(s)
  );
  const startupRelax = extractStrict(
    sourceText,
    [/Startup\s*Relaxation[^\n]*?[:\s\n]+(Yes\s*\|\s*(?:Complete|Partial)[^\n]{0,30}|Yes|No)/i],
    (s) => /^(yes|no)/i.test(s) && !/^experience/i.test(s)
  );
  const msePref = extractStrict(
    sourceText,
    [/MSE\s*Purchase\s*Preference\s*[:\s\n]+(Yes|No)/i],
    (s) => /^(yes|no)$/i.test(s)
  );
  const miiPref = extractStrict(
    sourceText,
    [/MII\s*Purchase\s*Preference\s*[:\s\n]+(Yes|No)/i],
    (s) => /^(yes|no)$/i.test(s)
  );

  const validDeliveryPeriod = isValidStrict(
    deliveryPeriod,
    (s) => /\d+\s*(?:days?|months?|weeks?)/i.test(s) || /^\d{1,4}$/.test(s)
  )
    ? stripHindiStrict(deliveryPeriod)
    : '';

  const requiredStandards = extractFirstMatch(sourceText, [
    /Required\s*Standards\s*[:\s]+([^\n]+)/i,
    /\b(IS\s*\d{3,5}(?::\d{4})?|ISO\s*\d{4,5})\b/i,
  ]);
  const makeModel = extractStrict(
    sourceText,
    [/Make\s*\/?\s*Model\s*[:\s\n]+([^\n]{3,80})/i],
    (s) => !/except\s+in\s+case\s+of|manufacturer\s*\/\s*dealer/i.test(s)
  );
  const arbitration = extractStrict(sourceText, [/Arbitration\s*(?:Clause)?\s*[:\s\n]+(Yes|No)/i], (s) => /^(yes|no)$/i.test(s));
  const mediation = extractStrict(sourceText, [/Mediation\s*(?:Clause)?\s*[:\s\n]+(Yes|No)/i], (s) => /^(yes|no)$/i.test(s));

  // BOQ / Consignees
  const consigneeMatches = [...sourceText.matchAll(/^\s*(\d{1,3})\s+([A-Za-z][A-Za-z0-9\s,.\-/()]{3,60}?)\s+(\d+(?:\.\d+)?)\s+(\d{1,4})\s*$/gm)];
  const boqRows = [];
  if (ok(category)) {
    const parts = category.split(/[,;]/).map((s) => stripHindiStrict(s)).filter(Boolean).slice(0, 15);
    for (const part of parts) {
      boqRows.push([
        part,
        parts.length === 1 && ok(quantity) ? quantity : '-',
        validDeliveryAddr || location,
        validDeliveryPeriod || '-',
      ]);
    }
  } else if (consigneeMatches.length) {
    for (const m of consigneeMatches.slice(0, 15)) {
      boqRows.push(['Tender Item / Service', m[3].trim(), m[2].trim(), `${m[4].trim()} Days`]);
    }
  }

  // Buyer ATC clauses
  const atcBullets = [];
  const atcPatterns = [
    [/OPTION\s+CLAUSE/i, 'Option Clause: Buyer reserves the right to increase/decrease ordered quantity (typically +/- 25%).'],
    [/with\s*in\s*24\s*hours/i, '24-Hour Mobilization SLA: Asset/service must be positioned within 24 hours of order.'],
    [/same\s+IP\s*(?:address)?/i, 'Same IP Restriction: Bids submitted from the same IP address are liable for rejection.'],
    [/non[\s-]*judicial\s*stamp\s*paper/i, 'Non-Judicial Stamp Paper: Declarations/affidavits must be executed on non-judicial stamp paper.'],
    [/10\s*(?::?00)?\s*am\s*to\s*4\s*(?::?00)?\s*pm/i, 'Delivery/Service Window: Restricted to 10:00 AM to 4:00 PM on working days.'],
    [/Courts?\s+(?:at|of)\s+[A-Za-z]+|Jurisdiction\s*[:-]\s*[^\n]+/i, 'Jurisdiction Clause: Disputes subject to buyer-specified local court jurisdiction.'],
    [/signature\s+and\s+seal\s+on\s+each\s+page|sign(?:ed)?\s*(?:&|and)\s*seal(?:ed)?\s+every\s+page/i, 'Sign & Seal Every Page: All pages of bid/specification documents must be signed and stamped.'],
    [/Buyer['’]s\s*Lab\s*will\s*be\s*the\s*Sole\s*Criteria/i, 'Buyer Lab Sole Criteria: Buyer lab test results govern final material acceptance.'],
    [/Liquidated\s+Damages|\bLD\s+clause\b/i, 'Liquidated Damages: Delay penalties apply per contract schedule.'],
  ];
  for (const [pat, summary] of atcPatterns) {
    if (pat.test(sourceText)) atcBullets.push(summary);
  }

  const rejectionHits = [];
  if (/signature\s+and\s+seal\s+on\s+each\s+page|sign(?:ed)?\s*(?:&|and)\s*seal(?:ed)?\s+every\s+page/i.test(sourceText)) {
    rejectionHits.push('Unsigned/unsealed pages');
  }
  if (/same\s+IP\s*(?:address)?/i.test(sourceText)) {
    rejectionHits.push('Same IP bid submission');
  }

  // Document checklist
  const docRows = [];
  const docPatterns = [
    [/\bPAN\b|\bPAN\s+Card\b/i, 'PAN Card', 'Tax identity verification'],
    [/\bGSTIN\b|\bGST\s+(?:Registration|Certificate)\b/i, 'GSTIN / GST Certificate', 'Tax registration compliance'],
    [/Cancelled\s+Cheque/i, 'Cancelled Cheque', 'Bank account verification for payment'],
    [/EFT\s+Mandate/i, 'EFT Mandate', 'Electronic funds transfer authorization'],
    [/OEM\s+Authori[sz]ation|\bMAF\b/i, 'OEM Authorization (MAF)', 'Manufacturer authorization for bid'],
    [/ISO\s*9001/i, 'ISO 9001 Certificate', 'Quality management system compliance'],
    [/Make\s+in\s+India\s+(?:Certificate|Declaration)|Local\s+Content\s+(?:Certificate|Declaration)/i, 'Make in India (MII) Declaration', 'Local content preference eligibility'],
    [/MSME\s+(?:Certificate|Registration)|Udyam\s+(?:Certificate|Registration)/i, 'MSME / Udyam Certificate', 'MSE relaxation & preference claim'],
    [/Non[\s-]*Blacklisting/i, 'Non-Blacklisting Declaration', 'Bidder eligibility & debarment status'],
    [/Product\s+Data\s*Sheet|Technical\s+Brochure|Catalogue/i, 'Product Data Sheet / Brochure', 'Technical specification verification'],
    [/Audited\s+(?:Financial\s+Statements|Balance\s+Sheet)/i, 'Audited Financial Statements', 'Financial standing verification'],
    [/Turnover\s+Certificate|CA\s+Certificate/i, 'Turnover / CA Certificate', 'Annual turnover eligibility proof'],
    [/Bid\s+Security\s+Declaration/i, 'Bid Security Declaration', 'EMD exemption / bid commitment'],
    [/Material\s+Test\s+Certificate/i, 'Material Test Certificate', 'Lab quality & material compliance'],
  ];
  for (const [pat, docName, purpose] of docPatterns) {
    if (pat.test(sourceText)) {
      docRows.push([docName, 'Mandatory', purpose]);
    }
  }

  const cleanRows = (pairs) =>
    pairs
      .map(([label, value]) => [label, stripHindiStrict(value)])
      .filter(([, v]) => ok(v) && !/^(and|of|or|to|the|for|in|as|by|with|per|from)$/i.test(v))
      .map(([label, value]) => ({ label, value }));

  const sections = [];

  // 1. Go / No-Go Snapshot & Timeline
  const s1Rows = cleanRows([
    ['Bid Number', tenderId],
    ['Issuing Authority', authority],
    ['Project / Category', category],
    ['Location', location],
    ['Bid Mode & Evaluation', [bidType, evalMethod].filter(ok).join(' | ')],
    ['Publishing Date', publishingDate],
    ['Submission Deadline', submissionDeadline],
    ['Opening Date', openingDate],
    ['Bid Validity', bidValidity],
    ['Contact Details', contact],
  ]);
  const highlights = [
    ok(tenderId) ? `Tender ${tenderId}${ok(authority) ? ` issued by ${authority}` : ''}` : null,
    ok(submissionDeadline) ? `Submission closes on ${submissionDeadline}` : null,
    ok(emd) ? `EMD: ${emd}${ok(epbg) ? ` | ePBG: ${epbg}` : ''}` : null,
    ok(msePref) || ok(miiPref) ? `Preferences: ${[ok(msePref) ? `MSE (${msePref})` : '', ok(miiPref) ? `MII (${miiPref})` : ''].filter(Boolean).join(', ')}` : null,
  ].filter(Boolean);

  if (s1Rows.length) {
    sections.push({
      id: 'sec-01',
      title: 'Executive Summary',
      overview: ok(category) ? `Tender for ${category}${ok(quantity) ? ` (Qty: ${quantity})` : ''}.` : null,
      rows: s1Rows,
      bulletsTitle: highlights.length ? 'Key Highlights' : null,
      bullets: highlights,
    });
  }

  // 2. Contradictions, Traps & Red Flags
  const alerts = detectContradictionsAndTraps(sourceText);
  if (alerts.length) {
    sections.push({
      id: 'sec-02',
      title: 'Contradictions, Traps & Red Flags',
      alerts,
    });
  }

  // 3. Unified Schedule / BOQ & Consignee Matrix
  if (boqRows.length) {
    sections.push({
      id: 'sec-03',
      title: 'Unified Schedule / BOQ & Consignee Matrix',
      tableHeaders: ['Item / Service', 'Quantity', 'Consignee / Location', 'Delivery / SLA'],
      tableRows: boqRows,
    });
  } else {
    const s3Rows = cleanRows([
      ['Total Quantity', quantity],
      ['Delivery Address', validDeliveryAddr],
      ['Delivery Period', validDeliveryPeriod],
    ]);
    if (s3Rows.length) {
      sections.push({
        id: 'sec-03',
        title: 'Unified Schedule / BOQ & Consignee Matrix',
        rows: s3Rows,
      });
    }
  }

  // 4. Financials, EMD / PBG & Payment Terms
  const s4Rows = cleanRows([
    ['EMD', emd],
    ['ePBG / Performance Security', epbg],
    ['Estimated Value', estValue],
    ['Tender Fee', tenderFee],
    ['Payment Terms', paymentTerms],
  ]);
  if (s4Rows.length) {
    sections.push({
      id: 'sec-04',
      title: 'Financials, EMD / PBG & Payment Terms',
      rows: s4Rows,
    });
  }

  // 5. Eligibility, Relaxations & Purchase Preferences
  const s5Rows = cleanRows([
    ['Experience Requirements', experienceReq],
    ['Turnover Requirements', turnoverReq],
    ['OEM Average Turnover', oemTurnover],
    ['MSE Relaxation', mseRelax],
    ['Startup Relaxation', startupRelax],
    ['MSE Purchase Preference', msePref],
    ['MII Purchase Preference', miiPref],
  ]);
  if (s5Rows.length) {
    sections.push({
      id: 'sec-05',
      title: 'Eligibility, Relaxations & Purchase Preferences',
      rows: s5Rows,
    });
  }

  // 6. Evaluation, Reverse Auction & Technical Standards
  const s6Rows = cleanRows([
    ['Bid Type', bidType],
    ['Evaluation Method', evalMethod],
    ['Reverse Auction', reverseAuction],
    ['Required Standards', requiredStandards],
    ['Make / Model Restrictions', makeModel],
    ['Arbitration / Mediation', [ok(arbitration) ? `Arbitration: ${arbitration}` : '', ok(mediation) ? `Mediation: ${mediation}` : ''].filter(Boolean).join(' | ')],
  ]);
  if (s6Rows.length) {
    sections.push({
      id: 'sec-06',
      title: 'Evaluation, Reverse Auction & Technical Standards',
      rows: s6Rows,
    });
  }

  // 7. Buyer-Added ATC (Custom Clauses Only)
  const atcRows = cleanRows([
    ['Document Rejection Conditions', rejectionHits.join('; ')],
  ]);
  if (atcBullets.length || atcRows.length) {
    sections.push({
      id: 'sec-07',
      title: 'Buyer-Added ATC (Custom Clauses Only)',
      rows: atcRows,
      bulletsTitle: atcBullets.length ? 'Custom ATC Clauses' : null,
      bullets: atcBullets,
    });
  }

  // 8. Submission Document Checklist
  if (docRows.length) {
    sections.push({
      id: 'sec-08',
      title: 'Submission Document Checklist',
      tableHeaders: ['Document / Certificate', 'Requirement', 'Notes / Purpose'],
      tableRows: docRows,
    });
  }

  return {
    sections,
    report: {
      sections,
      _full_text_context: rawText,
    },
  };
}

const STOPWORDS = new Set([
  'what', 'is', 'the', 'are', 'in', 'this', 'document', 'tender', 'bid', 'for', 'of', 'to', 'and', 'or',
  'a', 'an', 'on', 'with', 'about', 'can', 'how', 'when', 'where', 'who', 'which', 'does', 'do', 'any',
  'there', 'tell', 'me', 'give', 'show', 'details', 'please', 'required', 'require', 'has', 'have',
]);

const QUERY_SYNONYMS = {
  warranty: ['warranty', 'guarantee', 'defect', 'liability', 'replacement'],
  penalty: ['penalty', 'liquidated', 'damages', 'deduction', 'forfeit'],
  ld: ['liquidated', 'damages', 'penalty'],
  prebid: ['pre-bid', 'pre bid', 'clarification', 'representation'],
  meeting: ['pre-bid', 'meeting', 'conference'],
  cancel: ['cancel', 'termination', 'terminate', 'annul'],
  inspection: ['inspection', 'lab', 'test', 'testing', 'criteria', 'sample'],
  insurance: ['insurance', 'indemnity', 'liability'],
  gst: ['gst', 'gstin', 'tax'],
  bank: ['bank', 'epbg', 'pbg', 'guarantee', 'cheque', 'eft'],
  price: ['price', 'rate', 'amount', 'value', 'cost', 'l1'],
  trader: ['trader', 'reseller', 'oem', 'manufacturer', 'excluded'],
  eligible: ['eligibility', 'eligible', 'turnover', 'experience', 'mse', 'startup', 'oem'],
};

function cleanQaLine(line) {
  return String(line || '')
    .replace(/\s+/g, ' ')
    .replace(/^[•\-*]\s*/, '')
    .trim();
}

function normalizeToken(word) {
  const w = String(word || '').toLowerCase().trim();
  if (w.length <= 3) return w;
  if (w.endsWith('ies') && w.length >= 5) return `${w.slice(0, -3)}y`;
  if (w.endsWith('tion') && w.length >= 7) return w.slice(0, -4);
  if (w.endsWith('ment') && w.length >= 7) return w.slice(0, -4);
  if (w.endsWith('ing') && w.length >= 6) return w.slice(0, -3);
  if (w.endsWith('ed') && w.length >= 5) return w.slice(0, -2);
  if (w.endsWith('es') && w.length >= 5 && /(ch|sh|x|s|z)es$/.test(w)) return w.slice(0, -2);
  if (w.endsWith('s') && w.length >= 4 && !w.endsWith('ss')) return w.slice(0, -1);
  return w;
}

function tokenizeQa(text) {
  return String(text || '')
    .toLowerCase()
    .replace(/[^a-z0-9\s/-]/g, ' ')
    .split(/\s+/)
    .map((w) => w.replace(/^[-/]+|[-/]+$/g, ''))
    .filter((w) => w.length >= 2 && !STOPWORDS.has(w))
    .map(normalizeToken);
}

function isFuzzyMatch(a, b) {
  if (!a || !b) return false;
  if (a === b) return true;
  if (Math.min(a.length, b.length) < 5) return false;
  const maxDist = Math.min(a.length, b.length) >= 8 ? 2 : 1;
  if (Math.abs(a.length - b.length) > maxDist) return false;
  // Bounded Levenshtein distance
  const m = a.length;
  const n = b.length;
  let prev = Array.from({ length: n + 1 }, (_, j) => j);
  for (let i = 1; i <= m; i++) {
    const curr = [i];
    let rowMin = i;
    for (let j = 1; j <= n; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      const val = Math.min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost);
      curr[j] = val;
      if (val < rowMin) rowMin = val;
    }
    if (rowMin > maxDist) return false;
    prev = curr;
  }
  return prev[n] <= maxDist;
}

const HEADING_PATTERNS = [
  /^Bid\s+Details$/i,
  /^EMD\s+Detail$/i,
  /^ePBG\s+Detail$/i,
  /^MSE\s+Purchase\s+Preference$/i,
  /^MII\s+Purchase\s+Preference$/i,
  /^Splitting$/i,
  /^Consignees\/Reporting\s+Officer/i,
  /^Buyer\s+Added\s+Bid\s+Specific\s+ATC/i,
  /^Generic$/i,
  /^Scope\s+of\s+Work/i,
  /^Payment\s+Terms/i,
  /^Service\s+Level\s+Agreement/i,
  /^Terms\s+and\s+Conditions/i,
  /^Disclaimer$/i,
];

function detectHeading(line) {
  if (!line || line.length > 70) return null;
  for (const pat of HEADING_PATTERNS) {
    if (pat.test(line)) return line.replace(/:$/, '').trim();
  }
  if (/^[A-Z][A-Za-z0-9\s/&()-]{2,48}:$/.test(line) && line.split(/\s+/).length <= 7) {
    return line.replace(/:$/, '').trim();
  }
  return null;
}

function buildQaChunks(rawText) {
  const lines = String(rawText || '').replace(/\r\n/g, '\n').split(/\n+/);
  const chunks = [];
  let currentPage = null;
  let currentHeading = '';
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i].trim();
    const pageMatch = raw.match(/^\[\[PAGE:(\d+)\]\]$/);
    if (pageMatch) {
      currentPage = Number(pageMatch[1]);
      i += 1;
      continue;
    }

    const line = cleanQaLine(raw);
    if (line.length < 4 || /^GeM\s+Bid\s+Document/i.test(line)) {
      i += 1;
      continue;
    }

    const heading = detectHeading(line);
    if (heading) {
      currentHeading = heading;
      i += 1;
      continue;
    }

    let text = line;
    const nextRaw = (lines[i + 1] || '').trim();
    const nextIsPage = /^\[\[PAGE:\d+\]\]$/.test(nextRaw);
    const nextLine = nextIsPage ? '' : cleanQaLine(nextRaw);

    if (nextLine && !detectHeading(nextLine)) {
      if (line.length <= 55 && !/[.!?]$/.test(line) && nextLine.length <= 140) {
        text = `${line.replace(/:$/, '')}: ${nextLine}`;
        i += 2;
      } else if (line.length < 130 && nextLine.length >= 12 && line.length + nextLine.length <= 320) {
        text = `${line} ${nextLine}`;
        i += 2;
      } else {
        i += 1;
      }
    } else {
      i += 1;
    }

    if (text.length > 340) {
      text = `${text.slice(0, 337).replace(/\s+\S*$/, '')}...`;
    }

    const tokens = tokenizeQa(`${currentHeading} ${text}`);
    const tf = new Map();
    for (const tok of tokens) {
      tf.set(tok, (tf.get(tok) || 0) + 1);
    }

    chunks.push({
      page: currentPage,
      heading: currentHeading,
      text,
      rawLower: text.toLowerCase(),
      headingLower: currentHeading.toLowerCase(),
      tokens,
      uniqueTokens: [...tf.keys()],
      tf,
      len: tokens.length || 1,
    });
  }

  return chunks;
}

function scoreChunksBm25(chunks, baseTokensRaw, baseTokens, expandedTokens) {
  const N = chunks.length;
  if (!N || !expandedTokens.length) return [];

  const avgdl = chunks.reduce((sum, c) => sum + c.len, 0) / N || 1;
  const df = new Map();
  for (const tok of expandedTokens) {
    let count = 0;
    for (const c of chunks) {
      if (c.tf.has(tok)) count += 1;
    }
    df.set(tok, count);
  }

  const k1 = 1.5;
  const b = 0.75;
  const baseSet = new Set(baseTokens);
  const phrase = baseTokensRaw.length >= 2 ? baseTokensRaw.join(' ') : '';
  const scored = [];

  for (const chunk of chunks) {
    let score = 0;
    for (const tok of expandedTokens) {
      const freq = chunk.tf.get(tok) || 0;
      const weight = baseSet.has(tok) ? 1.0 : 0.55;
      if (freq > 0) {
        const docFreq = df.get(tok) || 0;
        const idf = Math.log((N - docFreq + 0.5) / (docFreq + 0.5) + 1);
        const tfNorm = (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * (chunk.len / avgdl)));
        score += idf * tfNorm * weight;
      } else if (baseSet.has(tok) && tok.length >= 5) {
        // Check typo-tolerant fuzzy match only when exact/stem misses
        if (chunk.uniqueTokens.some((ct) => isFuzzyMatch(tok, ct))) {
          score += 1.6;
        }
      }
      if (baseSet.has(tok) && chunk.headingLower.includes(tok)) {
        score += 1.25;
      }
    }

    if (phrase && chunk.rawLower.includes(phrase)) {
      score += 5.0;
    }

    if (score > 0.25) {
      scored.push({ score, chunk });
    }
  }

  scored.sort((a, b2) => b2.score - a.score);
  return scored;
}

/**
 * Pure client-side Q&A script engine using structured slots + heading/page-tagged BM25 + fuzzy search.
 */
export function answerTenderQuestionClient(question, rawText, sections = []) {
  const q = String(question || '').trim();
  if (!q) return 'Please enter a question.';
  const qLower = q.toLowerCase();

  const findSec = (id) => (sections || []).find((s) => s.id === id);

  // 0. Executive Summary / Overview intent
  if (/\b(summary|summarize|overview|what is this tender|what is this bid|explain this|brief|highlight)\b/.test(qLower)) {
    const s1 = findSec('sec-01');
    const s2 = findSec('sec-02');
    const s4 = findSec('sec-04');
    const lines = [];
    if (s1?.overview) lines.push(s1.overview);
    for (const r of s1?.rows || []) {
      if (['Bid Number', 'Issuing Authority', 'Submission Deadline', 'Bid Validity'].includes(r.label)) {
        lines.push(`${r.label}: ${r.value}`);
      }
    }
    for (const r of s4?.rows || []) {
      if (['EMD', 'ePBG / Performance Security', 'Estimated Value'].includes(r.label)) {
        lines.push(`${r.label}: ${r.value}`);
      }
    }
    if (s2?.alerts?.length) {
      lines.push(`Key Red Flags (${s2.alerts.length}): ${s2.alerts.map((a) => a.title).join('; ')}`);
    }
    if (lines.length) return lines.join('\n');
  }

  // 1. Check structured section rows/alerts/tables matching the question topic
  const directMatches = [];
  const topicKeywords = [
    { test: /\b(emd|earnest)\b/, labels: ['EMD'] },
    { test: /\b(epbg|pbg|performance\s*security|bank\s*guarantee)\b/, labels: ['ePBG / Performance Security'] },
    { test: /\b(value|budget|estimated|cost|amount|price|fee)\b/, labels: ['Estimated Value', 'Tender Fee', 'EMD'] },
    { test: /\b(payment|pay|invoice)\b/, labels: ['Payment Terms'] },
    { test: /\b(deadline|end\s*date|last\s*date|submit|submission|closing|date|opening|publish|validity|valid)\b/, labels: ['Publishing Date', 'Submission Deadline', 'Opening Date', 'Bid Validity'] },
    { test: /\b(turnover|revenue|eligib|qualify|who can)\b/, labels: ['Turnover Requirements', 'OEM Average Turnover', 'Experience Requirements', 'MSE Relaxation', 'Startup Relaxation'] },
    { test: /\b(experience|past\s*performance|years)\b/, labels: ['Experience Requirements'] },
    { test: /\b(mse|msme|udyam|trader|reseller)\b/, labels: ['MSE Relaxation', 'MSE Purchase Preference'] },
    { test: /\b(mii|make\s*in\s*india|local\s*content)\b/, labels: ['MII Purchase Preference'] },
    { test: /\b(startup)\b/, labels: ['Startup Relaxation'] },
    { test: /\b(reverse\s*auction|\bra\b|h1|evaluation|packet|bid\s*type)\b/, labels: ['Bid Type', 'Evaluation Method', 'Reverse Auction', 'Bid Mode & Evaluation'] },
    { test: /\b(delivery|consignee|address|location|days|period|sla|where)\b/, labels: ['Location', 'Delivery Address', 'Delivery Period', 'Delivery / SLA'] },
    { test: /\b(quantity|qty|item|boq|category|product|service)\b/, labels: ['Project / Category', 'Total Quantity', 'Item / Service'] },
    { test: /\b(contact|email|phone|authority|ministry|department|buyer)\b/, labels: ['Issuing Authority', 'Contact Details'] },
    { test: /\b(standard|iso|bis|technical|spec|make|model|brand|oem)\b/, labels: ['Required Standards', 'Make / Model Restrictions', 'OEM Average Turnover'] },
    { test: /\b(arbitration|mediation|legal|court|jurisdiction)\b/, labels: ['Arbitration / Mediation'] },
    { test: /\b(atc|clause|rejection|disqualif|trap|risk|red\s*flag|contradiction|warning)\b/, labels: ['Document Rejection Conditions'] },
  ];

  const wantedLabels = new Set();
  for (const t of topicKeywords) {
    if (t.test.test(qLower)) {
      t.labels.forEach((l) => wantedLabels.add(l));
    }
  }

  for (const sec of sections || []) {
    for (const row of sec.rows || []) {
      if (wantedLabels.has(row.label) || qLower.includes(row.label.toLowerCase())) {
        directMatches.push(`${row.label}: ${row.value}`);
      }
    }
    if (/\b(trap|risk|red\s*flag|contradiction|warning|reject|disqualif|trader|eligib|epbg|pbg)\b/.test(qLower) && Array.isArray(sec.alerts)) {
      for (const al of sec.alerts) {
        directMatches.push(`${al.title}: ${al.text}`);
      }
    }
    if (/\b(atc|clause|condition|stamp|ip|option|seal|24\s*hour|jurisdiction|ld|liquidated|lab)\b/.test(qLower) && sec.id === 'sec-07' && Array.isArray(sec.bullets)) {
      for (const b of sec.bullets) {
        directMatches.push(b);
      }
    }
    if (/\b(document|checklist|certificate|upload|paper|pan|gst|iso|maf|udyam)\b/.test(qLower) && sec.id === 'sec-08' && Array.isArray(sec.tableRows)) {
      const docs = sec.tableRows.map((r) => `${r[0]} (${r[1]})`).join(', ');
      if (docs) directMatches.push(`Required Documents: ${docs}`);
    }
    if (/\b(boq|item|schedule|consignee|qty|quantity|deliver)\b/.test(qLower) && sec.id === 'sec-03' && Array.isArray(sec.tableRows)) {
      for (const r of sec.tableRows.slice(0, 6)) {
        directMatches.push(`Item: ${r[0]} | Qty: ${r[1]} | Location: ${r[2]} | Delivery: ${r[3]}`);
      }
    }
  }

  // 2. Heading/page-tagged Okapi BM25 + synonym expansion + fuzzy typo matching
  const baseTokensRaw = qLower
    .replace(/[^a-z0-9\s]/g, ' ')
    .split(/\s+/)
    .filter((w) => w.length >= 2 && !STOPWORDS.has(w));
  const baseTokens = [...new Set(baseTokensRaw.map(normalizeToken))];

  const expandedSet = new Set(baseTokens);
  for (const rawTok of baseTokensRaw) {
    const syns = QUERY_SYNONYMS[rawTok] || QUERY_SYNONYMS[normalizeToken(rawTok)];
    if (syns) {
      syns.forEach((syn) => expandedSet.add(normalizeToken(syn)));
    }
  }
  const expandedTokens = [...expandedSet];

  const chunks = buildQaChunks(rawText);
  const scoredChunks = scoreChunksBm25(chunks, baseTokensRaw, baseTokens, expandedTokens);

  const directLower = directMatches.map((d) => d.toLowerCase()).join(' ');
  const topExcerpts = [];
  const seenExcerpt = new Set();
  for (const { chunk } of scoredChunks) {
    if (topExcerpts.length >= 4) break;
    const key = chunk.text.slice(0, 55).toLowerCase();
    if (!seenExcerpt.has(key) && !directLower.includes(key)) {
      seenExcerpt.add(key);
      const citeParts = [];
      if (chunk.page) citeParts.push(`Page ${chunk.page}`);
      if (chunk.heading) citeParts.push(chunk.heading);
      const prefix = citeParts.length ? `[${citeParts.join(' · ')}] ` : '';
      topExcerpts.push(`${prefix}${chunk.text}`);
    }
  }

  const uniqueDirect = [...new Set(directMatches)];
  if (!uniqueDirect.length && !topExcerpts.length) {
    return 'Not specified in the uploaded document for that query. Try asking about EMD, ePBG, delivery, turnover, ATC clauses, risks, or required documents.';
  }

  const parts = [];
  if (uniqueDirect.length) {
    parts.push(uniqueDirect.slice(0, 8).join('\n'));
  }
  if (topExcerpts.length) {
    parts.push(`Supporting clauses from document:\n- ${topExcerpts.join('\n- ')}`);
  }
  return parts.join('\n\n');
}


const LANGUAGE_CODES = {
  afrikaans: 'af', albanian: 'sq', amharic: 'am', arabic: 'ar', armenian: 'hy', azerbaijani: 'az',
  basque: 'eu', belarusian: 'be', bengali: 'bn', bosnian: 'bs', bulgarian: 'bg', catalan: 'ca',
  cebuano: 'ceb', 'chinese (simplified)': 'zh-CN', 'chinese (traditional)': 'zh-TW', corsican: 'co',
  croatian: 'hr', czech: 'cs', danish: 'da', dutch: 'nl', english: 'en', esperanto: 'eo',
  estonian: 'et', finnish: 'fi', french: 'fr', frisian: 'fy', galician: 'gl', georgian: 'ka',
  german: 'de', greek: 'el', gujarati: 'gu', 'haitian creole': 'ht', hausa: 'ha', hawaiian: 'haw',
  hebrew: 'iw', hindi: 'hi', hmong: 'hmn', hungarian: 'hu', icelandic: 'is', igbo: 'ig',
  indonesian: 'id', irish: 'ga', italian: 'it', japanese: 'ja', javanese: 'jw', kannada: 'kn',
  kazakh: 'kk', khmer: 'km', kinyarwanda: 'rw', korean: 'ko', kurdish: 'ku', kyrgyz: 'ky',
  lao: 'lo', latin: 'la', latvian: 'lv', lithuanian: 'lt', luxembourgish: 'lb', macedonian: 'mk',
  malagasy: 'mg', malay: 'ms', malayalam: 'ml', maltese: 'mt', maori: 'mi', marathi: 'mr',
  mongolian: 'mn', 'myanmar (burmese)': 'my', nepali: 'ne', norwegian: 'no', 'odia (oriya)': 'or',
  pashto: 'ps', persian: 'fa', polish: 'pl', portuguese: 'pt', punjabi: 'pa', romanian: 'ro',
  russian: 'ru', samoan: 'sm', 'scots gaelic': 'gd', serbian: 'sr', sesotho: 'st', shona: 'sn',
  sindhi: 'sd', 'sinhala (sinhalese)': 'si', slovak: 'sk', slovenian: 'sl', somali: 'so',
  spanish: 'es', sundanese: 'su', swahili: 'sw', swedish: 'sv', 'tagalog (filipino)': 'tl',
  tajik: 'tg', tamil: 'ta', tatar: 'tt', telugu: 'te', thai: 'th', turkish: 'tr', turkmen: 'tk',
  ukrainian: 'uk', urdu: 'ur', uyghur: 'ug', uzbek: 'uz', vietnamese: 'vi', welsh: 'cy',
  xhosa: 'xh', yiddish: 'yi', yoruba: 'yo', zulu: 'zu',
};

async function translateBatchClient(strings, targetCode) {
  const results = new Map();
  const SEP = '\n@@@\n';
  let batch = [];
  let batchLen = 0;

  const flush = async (items) => {
    if (!items.length) return;
    const joined = items.join(SEP);
    const url = `https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=${encodeURIComponent(targetCode)}&dt=t&q=${encodeURIComponent(joined)}`;
    const res = await fetch(url);
    if (!res.ok) throw new Error('Client translation service unavailable');
    const data = await res.json();
    const translatedFull = Array.isArray(data?.[0]) ? data[0].map((part) => part?.[0] || '').join('') : '';
    const parts = translatedFull.split(/\s*@@@\s*/);
    if (parts.length === items.length) {
      items.forEach((orig, idx) => results.set(orig, (parts[idx] || orig).trim()));
    } else {
      for (const item of items) {
        const singleUrl = `https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=${encodeURIComponent(targetCode)}&dt=t&q=${encodeURIComponent(item)}`;
        const r = await fetch(singleUrl);
        if (r.ok) {
          const d = await r.json();
          const txt = Array.isArray(d?.[0]) ? d[0].map((p) => p?.[0] || '').join('') : item;
          results.set(item, txt.trim() || item);
        } else {
          results.set(item, item);
        }
      }
    }
  };

  for (const s of strings) {
    if (batchLen + s.length > 1400 && batch.length) {
      await flush(batch);
      batch = [];
      batchLen = 0;
    }
    batch.push(s);
    batchLen += s.length + SEP.length;
  }
  await flush(batch);
  return results;
}

/**
 * Translate all 8 report sections client-side across all 109 supported languages.
 */
export async function translateSectionsClient(sections, targetLang) {
  const code = LANGUAGE_CODES[String(targetLang || '').trim().toLowerCase()] || 'hi';
  if (code === 'en') return sections;

  const uniqueStrings = new Set();
  const collect = (v) => {
    if (typeof v === 'string' && v.trim()) uniqueStrings.add(v.trim());
  };

  for (const sec of sections || []) {
    collect(sec.title);
    collect(sec.overview);
    collect(sec.bulletsTitle);
    (sec.bullets || []).forEach(collect);
    (sec.rows || []).forEach((r) => {
      collect(r.label);
      collect(r.value);
    });
    (sec.alerts || []).forEach((al) => {
      collect(al.title);
      collect(al.text);
      collect(al.page);
    });
    (sec.tableHeaders || []).forEach(collect);
    (sec.tableRows || []).forEach((row) => row.forEach(collect));
  }

  const map = await translateBatchClient([...uniqueStrings], code);
  const tr = (v) => (typeof v === 'string' && v.trim() ? map.get(v.trim()) || v : v);

  return (sections || []).map((sec) => ({
    ...sec,
    title: tr(sec.title),
    overview: tr(sec.overview),
    bulletsTitle: tr(sec.bulletsTitle),
    bullets: (sec.bullets || []).map(tr),
    rows: (sec.rows || []).map((r) => ({ ...r, label: tr(r.label), value: tr(r.value) })),
    alerts: (sec.alerts || []).map((al) => ({ ...al, title: tr(al.title), text: tr(al.text), page: tr(al.page) })),
    tableHeaders: (sec.tableHeaders || []).map(tr),
    tableRows: (sec.tableRows || []).map((row) => row.map(tr)),
  }));
}
