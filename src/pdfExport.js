import html2canvas from 'html2canvas';
import { jsPDF } from 'jspdf';

const esc = (val) =>
  String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');

const textVal = (val, fallback = 'Not Specified in Document') => {
  if (val === null || val === undefined) return fallback;
  if (Array.isArray(val)) {
    const items = val.map((x) => String(x).trim()).filter(Boolean);
    return items.length ? items.join(', ') : fallback;
  }
  const s = String(val).trim();
  return s || fallback;
};

const kvTable = (pairs) => `
  <table style="width:100%;border-collapse:collapse;margin-bottom:10px;font-size:11.5px;">
    <tbody>
      ${pairs
        .map(
          ([k, v]) => `
        <tr>
          <td style="width:32%;font-weight:600;background:#f8fafc;color:#0f172a;padding:6px 8px;border:1px solid #cbd5e1;vertical-align:top;">${esc(k)}</td>
          <td style="color:#1e293b;padding:6px 8px;border:1px solid #cbd5e1;vertical-align:top;word-break:break-word;">${esc(textVal(v))}</td>
        </tr>`
        )
        .join('')}
    </tbody>
  </table>`;

const bulletHtml = (items) => {
  const list = Array.isArray(items) ? items.map((x) => String(x || '').trim()).filter(Boolean) : [];
  if (!list.length) return '<p style="color:#64748b;font-style:italic;margin:4px 0 8px 0;">Not Specified in Document</p>';
  return `<ul style="margin:4px 0 10px 0;padding-left:18px;font-size:11.5px;color:#1e293b;">${list
    .map((x) => `<li style="margin-bottom:3px;color:#1e293b;">${esc(x)}</li>`)
    .join('')}</ul>`;
};

const dataTable = (columns, rows, emptyFallback = '') => {
  if (!Array.isArray(rows) || !rows.length) return emptyFallback;
  const headerCells = columns
    .map(
      (col) =>
        `<th style="background:#1e293b;color:#ffffff;padding:6px;text-align:left;border:1px solid #cbd5e1;${
          col.width ? `width:${col.width};` : ''
        }">${esc(col.label)}</th>`
    )
    .join('');
  const bodyRows = rows
    .map(
      (row) =>
        `<tr>${columns
          .map(
            (col) =>
              `<td style="padding:6px;border:1px solid #cbd5e1;color:#1e293b;vertical-align:top;word-break:break-word;${
                col.bold ? 'font-weight:700;' : ''
              }">${esc(textVal(row?.[col.key], col.fallback ?? 'Not Specified in Document'))}</td>`
          )
          .join('')}</tr>`
    )
    .join('');
  return `<table style="width:100%;border-collapse:collapse;margin-bottom:8px;font-size:11px;color:#1e293b;">
    <thead><tr>${headerCells}</tr></thead>
    <tbody>${bodyRows}</tbody>
  </table>`;
};

const sectionHeader = (title) =>
  `<h2 style="background:linear-gradient(90deg,#1e3a8a 0%,#0ea5a4 100%);color:#ffffff;font-size:12.5px;font-weight:700;padding:6px 10px;border-radius:4px;margin:0 0 8px 0;">${esc(title)}</h2>`;

function buildSectionElements(data) {
  if (Array.isArray(data)) {
    const blocks = [
      `<div style="margin-bottom:14px;padding-bottom:8px;border-bottom:2px solid #2563eb;">
        <h1 style="margin:0;font-size:20px;color:#0f172a;letter-spacing:0.5px;">BID ANALYZER PRO</h1>
        <p style="margin:3px 0 0 0;font-size:11px;color:#475569;">Tender Analysis Report</p>
      </div>`,
    ];
    for (const sec of data) {
      if (!sec || typeof sec !== 'object') continue;
      let inner = `<h2 style="margin:0 0 8px 0;padding-bottom:6px;border-bottom:1px solid #e2e8f0;font-size:13px;color:#0f172a;">${esc(sec.title || 'Section')}</h2>`;
      if (sec.overview) {
        inner += `<p style="margin:0 0 8px 0;font-size:11.5px;color:#1e293b;">${esc(sec.overview)}</p>`;
      }
      if (Array.isArray(sec.alerts) && sec.alerts.length) {
        inner += sec.alerts
          .map(
            (al) =>
              `<div style="background:${al.level === 'warn' ? '#fffbeb' : '#fef2f2'};border:1px solid ${al.level === 'warn' ? '#fde68a' : '#fecaca'};padding:7px 9px;border-radius:6px;margin-bottom:6px;font-size:11px;color:#0f172a;"><strong>${esc(al.title)}</strong><div>${esc(al.text)}</div></div>`
          )
          .join('');
      }
      if (Array.isArray(sec.rows) && sec.rows.length) {
        inner += kvTable(sec.rows.map((r) => [r.label, r.value]));
      }
      if (Array.isArray(sec.tableRows) && sec.tableRows.length && Array.isArray(sec.tableHeaders)) {
        const cols = sec.tableHeaders.map((h, i) => ({ label: h, key: String(i), bold: i === 0 }));
        const mapped = sec.tableRows.map((cells) => Object.fromEntries(cells.map((c, i) => [String(i), c])));
        inner += dataTable(cols, mapped);
      }
      if (Array.isArray(sec.bullets) && sec.bullets.length) {
        inner += bulletHtml(sec.bullets);
      }
      blocks.push(`<div style="border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;margin-bottom:10px;">${inner}</div>`);
    }
    return blocks;
  }

  const es = data.executive_summary || {};
  const bt = data.basic_tender_information || {};
  const ts = data.technical_specifications || {};
  const fi = data.financial_information || {};
  const el = data.eligibility_criteria || {};
  const checklist = Array.isArray(data.required_documents_checklist) ? data.required_documents_checklist : [];
  const dt = data.important_dates_timeline || {};
  const ev = data.evaluation_selection_process || {};
  const pp = data.purchase_preferences || {};
  const dc = data.delivery_consignee_details || {};
  const atc = data.buyer_added_atc || {};
  const lc = data.legal_compliance_conditions || {};
  const rk = data.risk_analysis || {};
  const br = data.bidder_recommendations || {};
  const refs = Array.isArray(data.original_document_references) ? data.original_document_references : [];

  const blocks = [];

  blocks.push(`
    <div style="text-align:center;margin-bottom:14px;padding-bottom:8px;border-bottom:2px solid #0ea5a4;">
      <h1 style="margin:0;font-size:22px;color:#0f172a;text-transform:uppercase;letter-spacing:1px;">Bid Analysis Report</h1>
      <p style="margin:4px 0 0 0;font-size:11px;color:#475569;">BidAlert Structured Tender Intelligence Report</p>
    </div>`);

  blocks.push(`
    ${sectionHeader('Executive Summary')}
    <div style="background:#f8fafc;border-left:4px solid #0ea5a4;padding:9px 12px;border-radius:4px;margin-bottom:8px;font-size:11.5px;color:#1e293b;">${esc(textVal(es.overview))}</div>
    ${kvTable([
      ['Issuing Authority', es.issuing_authority],
      ['Project', es.project_name],
      ['Location', es.location],
      ['Scope', es.scope],
    ])}
    <div style="font-weight:700;color:#1e3a8a;font-size:11.5px;margin:6px 0 3px 0;">Important Highlights</div>
    ${bulletHtml(es.important_highlights)}
  `);

  blocks.push(`
    ${sectionHeader('Basic Tender Information')}
    ${kvTable([
      ['Tender ID', bt.tender_id],
      ['Publishing Date', bt.publishing_date],
      ['Bid Validity', bt.bid_validity],
      ['Submission Deadline', bt.submission_deadline],
      ['Opening Date', bt.opening_date],
      ['Quantity', bt.quantity],
      ['Category', bt.category],
      ['Submission Method', bt.submission_method],
      ['Contact Details', bt.contact_details],
    ])}
  `);

  const itemSpecs = dataTable(
    [
      { key: 'item_name', label: 'Item' },
      { key: 'quantity', label: 'Qty' },
      { key: 'specifications', label: 'Specifications' },
      { key: 'standards', label: 'Standards' },
    ],
    ts.item_wise_specifications
  );

  blocks.push(`
    ${sectionHeader('Technical Specifications')}
    ${itemSpecs}
    ${kvTable([
      ['Required Standards', ts.required_standards],
      ['Make / Model Restrictions', ts.make_model_restrictions],
      ['Compatibility', ts.compatibility],
      ['Technical Compliance', ts.technical_compliance],
      ['Downloadable Specification References', ts.downloadable_specification_references],
    ])}
  `);

  blocks.push(`
    ${sectionHeader('Financial Information')}
    ${kvTable([
      ['EMD', fi.emd],
      ['ePBG', fi.epbg],
      ['Estimated Value', fi.estimated_value],
      ['Tender Fee', fi.tender_fee],
      ['Payment Terms', fi.payment_terms],
      ['Financial Documents', fi.financial_documents],
      ['Other Financial Conditions', fi.other_financial_conditions],
    ])}
  `);

  blocks.push(`
    ${sectionHeader('Eligibility Criteria')}
    ${kvTable([
      ['Experience Requirements', el.experience_requirements],
      ['Turnover Requirements', el.turnover_requirements],
      ['MSE Relaxation', el.mse_relaxation],
      ['Startup Relaxation', el.startup_relaxation],
      ['OEM Requirements', el.oem_requirements],
      ['Applicable Restrictions', el.applicable_restrictions],
    ])}
  `);

  const chkHtml = dataTable(
    [
      { key: 'document', label: 'Document', width: '32%' },
      { key: 'status', label: 'Status', width: '16%', bold: true, fallback: 'Mandatory' },
      { key: 'purpose', label: 'Purpose' },
    ],
    checklist,
    '<p style="color:#64748b;font-style:italic;">Not Specified in Document</p>'
  );

  blocks.push(`${sectionHeader('Required Documents Checklist')}${chkHtml}`);

  const datePairs = [
    ['Bid Publication', dt.bid_publication],
    ['Pre-Bid Meeting', dt.pre_bid_meeting],
    ['Submission Deadline', dt.submission_deadline],
    ['Opening Date', dt.opening_date],
    ['Bid Validity', dt.bid_validity],
    ['Delivery Deadlines', dt.delivery_deadlines],
    ...(Array.isArray(dt.other_key_dates) ? dt.other_key_dates.map((d) => [d.label || 'Milestone', d.date]) : []),
  ];
  blocks.push(`${sectionHeader('Important Dates & Timeline')}${kvTable(datePairs)}`);

  blocks.push(`
    ${sectionHeader('Evaluation & Selection Process')}
    ${kvTable([
      ['Bid Type', ev.bid_type || ev.two_packet_bid],
      ['Technical Evaluation', ev.technical_evaluation],
      ['Financial Evaluation', ev.financial_evaluation],
      ['Total-Value-Wise Evaluation', ev.total_value_wise_evaluation],
      ['Reverse Auction', ev.reverse_auction],
    ])}
  `);

  blocks.push(`
    ${sectionHeader('Purchase Preferences')}
    ${kvTable([
      ['MSE', pp.mse_preference],
      ['MII', pp.mii_preference],
      ['L1 + 15%', pp.l1_plus_15_rule],
      ['25% Quantity', pp.quantity_split_25_percent],
      ['Applicable Conditions', pp.applicable_conditions],
    ])}
  `);

  const consigneeHtml = dataTable(
    [
      { key: 'consignee', label: 'Consignee' },
      { key: 'address', label: 'Address' },
      { key: 'quantity', label: 'Quantity' },
      { key: 'delivery_period', label: 'Delivery Period' },
    ],
    dc.consignees
  );

  blocks.push(`
    ${sectionHeader('Delivery & Consignee Details')}
    ${kvTable([
      ['Delivery Address', dc.delivery_address],
      ['Total Quantity', dc.total_quantity],
      ['Delivery Period', dc.delivery_period],
    ])}
    ${consigneeHtml}
  `);

  blocks.push(`
    ${sectionHeader('Buyer Added ATC')}
    <div style="font-weight:700;color:#1e3a8a;font-size:11.5px;margin:4px 0;">Buyer-Added Clauses</div>
    ${bulletHtml(atc.buyer_added_clauses)}
    ${kvTable([
      ['Payment Conditions', atc.payment_conditions],
      ['Document Rejection Conditions', atc.document_rejection_conditions],
    ])}
  `);

  blocks.push(`
    ${sectionHeader('Legal & Compliance Conditions')}
    ${kvTable([
      ['Arbitration', lc.arbitration],
      ['Mediation', lc.mediation],
      ['Labour Laws', lc.labour_laws],
      ['GeM GTC', lc.gem_gtc],
      ['Land-Border Restrictions', lc.land_border_restrictions],
    ])}
  `);

  blocks.push(`
    ${sectionHeader('Risk Analysis')}
    ${kvTable([
      ['Missing Specifications', rk.missing_specifications],
      ['Disqualification Risks', rk.disqualification_risks],
      ['Document Gaps', rk.document_gaps],
      ['Delivery Risks', rk.delivery_risks],
      ['Commercial Risks', rk.commercial_risks],
    ])}
  `);

  blocks.push(`
    ${sectionHeader('Bidder Recommendations')}
    ${kvTable([
      ['Eligibility Assessment', br.eligibility_assessment],
      ['Participation Suitability', br.participation_suitability],
    ])}
    <div style="font-weight:700;color:#1e3a8a;font-size:11.5px;margin:6px 0 3px 0;">Action Points</div>
    ${bulletHtml(br.action_points)}
  `);

  const refsHtml = dataTable(
    [
      { key: 'detail', label: 'Extracted Detail', width: '50%' },
      { key: 'page_number', label: 'Page No.', width: '14%', bold: true, fallback: 'N/A' },
      { key: 'source_section', label: 'Source Section' },
    ],
    refs,
    '<p style="color:#64748b;font-style:italic;">Not Specified in Document</p>'
  );

  blocks.push(`${sectionHeader('Original Document References')}${refsHtml}`);
  return blocks;
}

function loadTemplateImage(src) {
  return new Promise((resolve) => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = src;
  });
}

export async function exportReportPdfClient(data) {
  const pdf = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });
  const pageW = 210;
  const pageH = 297;
  const topOffset = 35;
  const bottomMargin = 12;
  const sideMargin = 12;
  const contentWidthMm = pageW - sideMargin * 2;
  const usableHeightMm = pageH - topOffset - bottomMargin;

  const tplImg = await loadTemplateImage('/bidalert-template.png');
  const drawBg = () => {
    if (tplImg) {
      pdf.addImage(tplImg, 'PNG', 0, 0, pageW, pageH);
    }
  };
  drawBg();

  const host = document.createElement('div');
  host.id = 'bidalert-pdf-host';
  host.style.position = 'fixed';
  host.style.left = '-99999px';
  host.style.top = '0';
  host.style.width = '760px';
  host.style.background = '#ffffff';
  host.style.color = '#1e293b';
  host.style.fontFamily = "'Segoe UI', Arial, sans-serif";
  host.style.padding = '4px';
  document.body.appendChild(host);

  let cursorY = topOffset;
  try {
    const blocks = buildSectionElements(data);
    for (const htmlBlock of blocks) {
      host.innerHTML = htmlBlock;
      const canvas = await html2canvas(host, {
        scale: 2,
        backgroundColor: '#ffffff',
        useCORS: true,
        logging: false,
      });

      const imgHeightMm = (canvas.height * contentWidthMm) / canvas.width;
      if (imgHeightMm <= usableHeightMm) {
        if (cursorY + imgHeightMm > pageH - bottomMargin) {
          pdf.addPage();
          drawBg();
          cursorY = topOffset;
        }
        pdf.addImage(canvas.toDataURL('image/png'), 'PNG', sideMargin, cursorY, contentWidthMm, imgHeightMm);
        cursorY += imgHeightMm + 3;
      } else {
        // Slice very tall sections cleanly into page-sized strips
        if (cursorY > topOffset) {
          pdf.addPage();
          drawBg();
          cursorY = topOffset;
        }
        const pxPerMm = canvas.width / contentWidthMm;
        const maxSlicePx = Math.floor(usableHeightMm * pxPerMm);
        let yPx = 0;
        while (yPx < canvas.height) {
          const sliceH = Math.min(maxSlicePx, canvas.height - yPx);
          const sliceCanvas = document.createElement('canvas');
          sliceCanvas.width = canvas.width;
          sliceCanvas.height = sliceH;
          sliceCanvas.getContext('2d').drawImage(canvas, 0, yPx, canvas.width, sliceH, 0, 0, canvas.width, sliceH);
          const sliceMm = (sliceH * contentWidthMm) / canvas.width;
          pdf.addImage(sliceCanvas.toDataURL('image/png'), 'PNG', sideMargin, cursorY, contentWidthMm, sliceMm);
          yPx += sliceH;
          if (yPx < canvas.height) {
            pdf.addPage();
            drawBg();
            cursorY = topOffset;
          } else {
            cursorY += sliceMm + 3;
          }
        }
      }
    }
  } finally {
    host.remove();
  }

  pdf.save('Bid_Analysis_Report.pdf');
}

