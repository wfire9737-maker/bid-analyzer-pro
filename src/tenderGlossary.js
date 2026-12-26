/**
 * Plain-English Tender Dictionary & Category Explainer
 * Built directly from the 20-beginner + 100-persona tender surveys.
 */

export const TENDER_GLOSSARY = [
  {
    keys: ['reverse auction', 'h1 elimination', 'h1', 'ra qualification', 'ra rule'],
    title: 'Reverse Auction (RA) & H1 Elimination',
    plain:
      'In a normal auction, prices go UP to the highest bidder. In a Reverse Auction, sellers compete by lowering their price to win. "H1 Elimination" means the highest-priced bidder (H1) from Round 1 is knocked out and cannot join the live price-cutting round.',
    tip: 'Quote a realistic initial price so you are not knocked out in Round 1, and know your minimum profit margin before the live auction starts.',
  },
  {
    keys: ['epbg vs atc', 'pbg contradiction', 'epbg', 'pbg', 'performance bank guarantee', 'performance security', 'security deposit'],
    title: 'ePBG / PBG (Performance Security)',
    plain:
      'A Performance Bank Guarantee (PBG or electronic ePBG) is money or a bank guarantee locked up only if you win the tender, to prove you will deliver properly. It is returned after your contract or warranty ends.',
    tip: 'If Bid Details say "ePBG: No" but Buyer ATC mentions a PBG percentage, assume the stricter ATC clause may apply and verify with the buyer before bidding.',
  },
  {
    keys: ['emd', 'earnest money', 'bid security declaration', 'bsd'],
    title: 'EMD (Earnest Money Deposit) & Bid Security Declaration',
    plain:
      'EMD is a refundable deposit you pay when applying to prove you are a serious bidder (if you win and refuse the order, you can lose it). A Bid Security Declaration (BSD) is a signed promise instead of cash EMD, allowed when exempted (commonly for MSEs/Startups).',
    tip: 'Check if you have a valid Udyam/MSE or Startup certificate before paying cash EMD.',
  },
  {
    keys: ['trader exclusion', 'traders are excluded', 'reseller', 'middleman', 'mse preference'],
    title: 'Trader Exclusion on MSE Purchase Preference',
    plain:
      'Many government tenders give small businesses (MSEs) a pricing preference (usually within L1 + 15%), but ONLY if they actually manufacture the product or directly provide the service. Traders and resellers who buy from wholesalers and resell are excluded from this preference.',
    tip: 'If you are a trader/reseller, you may still be allowed to bid unless barred, but you cannot claim the MSE price-match advantage.',
  },
  {
    keys: ['two packet', 'two-packet', 'single packet', 'packet bid'],
    title: 'Two Packet Bid vs Single Packet Bid',
    plain:
      'In a Two Packet Bid, your documents/technical proof (Packet 1) are checked first. Only bidders who pass get their price quote (Packet 2) opened. In a Single Packet Bid, both technical details and price are opened together.',
    tip: 'In Two Packet Bids, never put your price inside the technical document or you will be disqualified.',
  },
  {
    keys: ['liquidated damages', 'ld clause', 'late delivery penalty', 'late penalty', 'penalty'],
    title: 'Liquidated Damages (LD / Late-Delivery Penalty)',
    plain:
      'Liquidated Damages are an automatic fee deducted from your payment if you deliver late or miss a service deadline. Standard GeM tenders often charge 0.5% per week of delay, capped around 10% of the delayed item value.',
    tip: 'If the buyer delays site handover or approvals, request an Extension of Time (EOT) in writing on the portal before the deadline passes.',
  },
  {
    keys: ['same ip', 'ip address'],
    title: 'Same IP Address Disqualification',
    plain:
      'An IP address is your internet connection ID. If two different bidder accounts submit bids using the same Wi-Fi, office router, or hotspot, the buyer may assume both are controlled by the same person and reject both bids.',
    tip: 'Submit only one bidder account per internet connection.',
  },
  {
    keys: ['oem authorization', 'maf', 'manufacturer authorization', 'oem'],
    title: 'OEM & Manufacturer Authorization (MAF)',
    plain:
      'OEM (Original Equipment Manufacturer) is the actual company that makes the product. A MAF (Manufacturer Authorization Form) is a signed letter from that manufacturer confirming you are authorized to sell and support their product for this specific tender.',
    tip: 'If you buy from wholesalers instead of the manufacturer, ask for the MAF early because missing it causes instant rejection.',
  },
  {
    keys: ['non-judicial', 'stamp paper', 'affidavit', 'non-blacklisting'],
    title: 'Non-Judicial Stamp Paper & Non-Blacklisting Affidavit',
    plain:
      'A Non-Blacklisting Affidavit is a legal promise stating your company has not been banned by any government department. "Non-Judicial Stamp Paper" (e.g., Rs. 50 or Rs. 100) is official government revenue paper bought from a stamp vendor or notary.',
    tip: 'Make sure the affidavit date, bidder name, and notary seal match the tender requirement.',
  },
  {
    keys: ['option clause', '25%', 'quantity variation'],
    title: 'Option Clause (+/- 25% Quantity)',
    plain:
      'The buyer reserves the right to increase or decrease your order quantity by up to 25% at the same agreed unit price while placing the order or during the contract.',
    tip: 'Only quote a price and delivery commitment you can still fulfill if the order grows by 25%.',
  },
  {
    keys: ['24 hour', '24-hour', 'mobilization', 'sla', 'service level'],
    title: 'SLA & 24-Hour Mobilization',
    plain:
      'An SLA (Service Level Agreement) is a promised response or delivery speed. "24-hour mobilization" means you must position your vehicle, staff, or equipment within 24 hours of receiving the order.',
    tip: 'Confirm you actually have standby vehicles/staff ready before bidding on strict SLA clauses.',
  },
  {
    keys: ['eft mandate', 'cancelled cheque'],
    title: 'EFT Mandate & Cancelled Cheque',
    plain:
      'An EFT (Electronic Funds Transfer) Mandate is a bank-verified form giving your bank account and IFSC details so the government can pay you online. A Cancelled Cheque is a blank cheque with "CANCELLED" written across it to prove your account number and name (it is not the same as a passbook).',
    tip: 'Get the EFT Mandate stamped/signed by your bank if the tender requires bank verification.',
  },
  {
    keys: ['boq', 'bill of quantities', 'consignee', 'schedule'],
    title: 'BOQ, Schedule & Consignee',
    plain:
      'BOQ (Bill of Quantities) is the exact shopping list of items, specs, and quantities you must price. A Schedule is a group of items evaluated together. A Consignee is the exact person, store, or office where you must deliver the goods.',
    tip: 'Check every consignee address separately before pricing because shipping costs vary by city.',
  },
  {
    keys: ['buyer atc', 'atc', 'gem gtc', 'gtc'],
    title: 'Buyer ATC vs GeM GTC',
    plain:
      'GeM GTC (General Terms and Conditions) are the standard rulebook for all GeM orders. Buyer ATC (Additional Terms and Conditions) are extra custom rules written by the specific buyer — and custom ATC rules often add strict penalties, extra certificates, or special rejection rules.',
    tip: 'Always read Buyer ATC carefully because special rejection rules usually hide there.',
  },
  {
    keys: ['mse', 'msme', 'udyam', 'startup relaxation', 'mii', 'make in india'],
    title: 'MSE/Udyam, Startup Relaxation & Make in India (MII)',
    plain:
      'MSE/MSME (proven by an Udyam certificate) and DPIIT-recognized Startups often get exemptions from prior experience and turnover rules. MII (Make in India) gives preference to goods made mostly in India (Class-I/Class-II local content).',
    tip: 'Upload your valid Udyam or DPIIT certificate along with the required self-declaration to claim relaxations.',
  },
  {
    keys: ['arbitration', 'mediation', 'jurisdiction', 'court'],
    title: 'Arbitration, Mediation & Court Jurisdiction',
    plain:
      'Mediation and Arbitration are ways to solve contract disputes outside regular courts. Jurisdiction names which city’s court handles any legal case if a dispute happens.',
    tip: 'If jurisdiction is in a faraway city, legal disputes will cost more time and travel.',
  },
  {
    keys: ['material test certificate', 'mtc', "buyer's lab", 'buyers lab', 'iso 9001'],
    title: 'Material Test Certificate (MTC), Buyer Lab & ISO 9001',
    plain:
      'An MTC is a lab report proving the quality/composition of your supplied batch. "Buyer’s Lab Sole Criteria" means the buyer’s own lab test decides if your goods are accepted or rejected. ISO 9001 is a standard quality-management certificate for your business.',
    tip: 'Keep batch test reports ready before dispatch so goods are not rejected at delivery.',
  },
  {
    keys: ['what is a tender', 'what is tender', 'what is a bid', 'what is gem', 'bidder', 'procurement'],
    title: 'Tender, Bid, Bidder & GeM Basics',
    plain:
      'A Tender is a government notice asking businesses to offer prices to supply goods or services. A Bid is your formal offer (documents + price). You are the Bidder. GeM (Government e-Marketplace) is India’s official online portal where government offices publish and award tenders.',
    tip: 'Focus on 4 questions first: Am I eligible? How much money is locked (EMD/ePBG)? What documents are mandatory? When is the deadline?',
  },
  {
    keys: ['definitely win', 'will i win', 'guarantee win', 'how to win', 'submit my bid', 'where to submit', 'where do i upload'],
    title: 'Submitting Your Bid & Winning',
    plain:
      'Bid Analyzer Pro only helps you read and check the tender PDF — you must upload and submit your actual bid on the official GeM portal (gem.gov.in). Submitting documents does not guarantee a win; the buyer picks the lowest price among bidders who pass all document and technical checks.',
    tip: 'Double-check every mandatory certificate before uploading on GeM so you are not rejected before prices are opened.',
  },
  {
    keys: ['money upfront', 'how much money', 'refund', 'refunded', 'pay to enter', 'cost to apply'],
    title: 'Upfront Money & Refunds',
    plain:
      'On GeM, there is usually no fee just to apply. You only lock up money if EMD (application deposit) is required — and EMD is refunded if you do not win. A Performance Guarantee (ePBG/PBG) is only required AFTER you win the contract.',
    tip: 'Check if you qualify for an MSE/Udyam or Startup exemption before arranging cash EMD.',
  },
  {
    keys: ['multi-schedule', 'multiple schedules', 'per schedule', 'separate maf', 'separate emd', 'one maf'],
    title: 'Multi-Schedule BOQ Rules (MAF, EMD & LD)',
    plain:
      'In multi-schedule tenders, each schedule can be awarded separately. Unless the Buyer ATC explicitly allows one combined letter, upload schedule-wise OEM Authorizations (MAF) referencing the bid number and confirm whether EMD and Liquidated Damages apply per schedule or to the total contract.',
    tip: 'Read the schedule-level notes in Buyer ATC carefully so a missing schedule document does not disqualify your entire bid.',
  },
  {
    keys: ['limited tender', 'pac tender', 'proprietary article', 'proprietary'],
    title: 'Limited / PAC (Proprietary Article Certificate) Tender',
    plain:
      'A PAC or Limited tender restricts participation to specific approved makes/OEMs or invited vendors because the buyer certified that only that product/brand meets the operational need.',
    tip: 'If you are not the named OEM or its authorized distributor with a bid-specific MAF, do not bid without first checking eligibility with the buyer.',
  },
  {
    keys: ['nabl', 'third-party lab', 'third party lab', 'batch-wise', 'batch report'],
    title: 'NABL Third-Party Testing vs Manufacturer MTC',
    plain:
      'An NABL-accredited lab report is an independent third-party test certificate, which costs more and takes longer than a manufacturer’s own batch Material Test Certificate (MTC). Some tenders require NABL for every lot/schedule, while others accept an OEM batch report.',
    tip: 'Verify whether the specification asks for NABL specifically before pricing — lab fees should be built into your unit rate.',
  },
  {
    keys: ['cure period', 'technical clarification', 'representation', 'minor delay'],
    title: 'Cure Period & Technical Clarifications',
    plain:
      'GeM tenders usually grant a short Technical Clarification window (commonly 2 days) to answer buyer queries on missing/unclear documents — but buyers are NOT required to grant a cure period for major omissions like missing signatures, stamp paper affidavits, or late delivery breaches.',
    tip: 'Monitor GeM notifications daily after bid opening so you never miss the short clarification window.',
  },
  {
    keys: ['gst on epbg', 'forfeiture', 'itc', 'input tax credit'],
    title: 'GST & ITC on ePBG / LD Forfeiture',
    plain:
      'EMD and ePBG deposits themselves are refundable security deposits (not taxable supplies), so GST is normally not charged when lodging them. Tax treatment of forfeited amounts or Liquidated Damages depends on current GST rules and contract terms.',
    tip: 'Always confirm GST invoice and forfeiture accounting with your Chartered Accountant (CA) before executing high-value contracts.',
  },
];

/**
 * Returns a plain-English glossary explanation if the user asks what a term means.
 */
export function matchTenderGlossary(qLow) {
  const isDefinitionQuery =
    /\b(what is|what's|what does|mean|meaning|explain|define|difference between|tell me about|how does .* work|confused by|understand)\b/.test(
      qLow
    ) || qLow.trim().split(/\s+/).length <= 3;

  if (!isDefinitionQuery) return null;

  if (/\b(all terms|every word|every term|glossary|dictionary|simple english)\b/.test(qLow)) {
    return (
      'Plain-English Guide to Key Tender Terms:\n\n' +
      TENDER_GLOSSARY.slice(0, 10)
        .map((g) => `- ${g.title}: ${g.plain}`)
        .join('\n')
    );
  }

  for (const entry of TENDER_GLOSSARY) {
    if (entry.keys.some((k) => qLow.includes(k))) {
      return `${entry.title}\n${entry.plain}\n\nPractical tip: ${entry.tip}`;
    }
  }
  return null;
}

/**
 * Find the best matching plain-English glossary note for any question + extracted answer.
 */
export function findGlossaryContext(question, answerText = '') {
  const combined = `${question || ''} ${answerText || ''}`.toLowerCase();
  for (const entry of TENDER_GLOSSARY) {
    if (entry.keys.some((k) => combined.includes(k))) {
      return entry;
    }
  }
  return null;
}

/**
 * Wrap a raw MiniLM extractive QA result in a sharp, professional procurement-advisor response.
 * Zero hallucination: the factual span comes verbatim from the tender; advisory context comes from TENDER_GLOSSARY.
 */
export function formatChatStyleQaResponse(question, qaData) {
  const rawAnswer = String(qaData?.raw_answer || '').trim();
  const fallbackAnswer = String(qaData?.answer || '').trim();
  const page = qaData?.page || null;
  const snippet = String(qaData?.snippet || '').trim();
  const confidence = typeof qaData?.confidence === 'number' ? qaData.confidence : 0;

  if (!rawAnswer) {
    return (
      fallbackAnswer ||
      'No conclusive clause was found for that query in the uploaded tender document. Consider checking the official GeM tender PDF or rephrasing with the specific clause term (e.g., EMD, ePBG, delivery schedule, liquidated damages, warranty, or stamp paper).'
    );
  }

  const qLow = String(question || '').toLowerCase();
  const pageRef = page ? ` (Page ${page})` : '';
  const cleanedSpan = rawAnswer.replace(/[.,;:\s]+$/, '').trim();
  const displaySpan =
    cleanedSpan && !/^(GEM\/|Rs\.|INR|IS\s|ISO\s)/i.test(cleanedSpan)
      ? cleanedSpan.charAt(0).toUpperCase() + cleanedSpan.slice(1)
      : cleanedSpan;

  const blocks = [
    `Executive Finding${pageRef}\nThe tender specifies: ${displaySpan}.`,
  ];

  // Smart context classification for a tailored, executive tone
  const glossaryNote = findGlossaryContext(question, rawAnswer);
  if (glossaryNote) {
    const contextLabel = /\b(emd|epbg|pbg|payment|turnover|fee|gst|budget|cost|value)\b/.test(qLow)
      ? 'Financial Impact'
      : /\b(penalty|liquidated|reject|disqualif|ip|stamp|forfeit|risk|late|delay|cure)\b/.test(qLow)
        ? 'Risk & Compliance Impact'
        : 'Procurement Context';
    blocks.push(`${contextLabel}\n${glossaryNote.plain}`);
    blocks.push(`Recommended Next Step\n${glossaryNote.tip}`);
  } else {
    blocks.push(
      'Recommended Next Step\nVerify this requirement against the signed Buyer ATC and official GeM tender notice prior to bid submission.'
    );
  }

  if (snippet && confidence >= 0.45) {
    const cleanSnippet = snippet.replace(/\s+/g, ' ').trim();
    blocks.push(`Source Reference${pageRef}\n"${cleanSnippet}"`);
  }

  return blocks.join('\n\n');
}
