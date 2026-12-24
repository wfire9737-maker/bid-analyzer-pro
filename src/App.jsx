import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronDown,
  Download,
  FileText,
  Globe,
  Loader2,
  Menu,
  Search,
  Send,
  ShieldAlert,
  SlidersHorizontal,
  Upload,
  X,
} from 'lucide-react';
import { exportReportPdfClient } from './pdfExport';
import {
  analyzeTenderClient,
  answerTenderQuestionClient,
  extractDocumentTextClient,
  translateSectionsClient,
} from './tenderEngine';
import './index.css';

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ||
  (import.meta.env.PROD ? '/api' : 'http://localhost:8000/api');
const API_EXT = import.meta.env.VITE_API_EXT || '';
const USE_CLIENT_PDF = import.meta.env.VITE_CLIENT_PDF !== 'false';

const LANGUAGES = [
  'Afrikaans', 'Albanian', 'Amharic', 'Arabic', 'Armenian', 'Azerbaijani', 'Basque', 'Belarusian', 'Bengali', 'Bosnian',
  'Bulgarian', 'Catalan', 'Cebuano', 'Chinese (Simplified)', 'Chinese (Traditional)', 'Corsican', 'Croatian', 'Czech', 'Danish', 'Dutch',
  'English', 'Esperanto', 'Estonian', 'Finnish', 'French', 'Frisian', 'Galician', 'Georgian', 'German', 'Greek',
  'Gujarati', 'Haitian Creole', 'Hausa', 'Hawaiian', 'Hebrew', 'Hindi', 'Hmong', 'Hungarian', 'Icelandic', 'Igbo',
  'Indonesian', 'Irish', 'Italian', 'Japanese', 'Javanese', 'Kannada', 'Kazakh', 'Khmer', 'Kinyarwanda', 'Korean',
  'Kurdish', 'Kyrgyz', 'Lao', 'Latin', 'Latvian', 'Lithuanian', 'Luxembourgish', 'Macedonian', 'Malagasy', 'Malay',
  'Malayalam', 'Maltese', 'Maori', 'Marathi', 'Mongolian', 'Myanmar (Burmese)', 'Nepali', 'Norwegian', 'Odia (Oriya)',
  'Pashto', 'Persian', 'Polish', 'Portuguese', 'Punjabi', 'Romanian', 'Russian', 'Samoan', 'Scots Gaelic', 'Serbian',
  'Sesotho', 'Shona', 'Sindhi', 'Sinhala (Sinhalese)', 'Slovak', 'Slovenian', 'Somali', 'Spanish', 'Sundanese', 'Swahili',
  'Swedish', 'Tagalog (Filipino)', 'Tajik', 'Tamil', 'Tatar', 'Telugu', 'Thai', 'Turkish', 'Turkmen', 'Ukrainian',
  'Urdu', 'Uyghur', 'Uzbek', 'Vietnamese', 'Welsh', 'Xhosa', 'Yiddish', 'Yoruba', 'Zulu',
];

function ScrollReveal({ children, className = '', delay = 0 }) {
  const ref = useRef(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setVisible(true);
            observer.unobserve(entry.target);
          }
        }
      },
      { threshold: 0.08, rootMargin: '0px 0px -24px 0px' }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      ref={ref}
      className={`ba-reveal ${visible ? 'is-visible' : ''} ${className}`}
      style={{ transitionDelay: `${delay}ms` }}
    >
      {children}
    </div>
  );
}

function SearchableLanguageSelect({ value, onChange }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const containerRef = useRef(null);
  const searchInputRef = useRef(null);
  const listId = useId();

  useEffect(() => {
    const onDocClick = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  useEffect(() => {
    if (open && searchInputRef.current) {
      searchInputRef.current.focus();
    }
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return LANGUAGES;
    return LANGUAGES.filter((lang) => lang.toLowerCase().includes(q));
  }, [query]);

  return (
    <div className="ba-lang-wrap" ref={containerRef}>
      <button
        type="button"
        className="ba-lang-trigger"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((v) => !v)}
      >
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.45rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          <Globe size={14} />
          {value}
        </span>
        <ChevronDown size={14} />
      </button>

      {open && (
        <div className="ba-lang-popover" id={listId}>
          <div className="ba-lang-search-row">
            <Search size={14} color="#94a3b8" />
            <input
              ref={searchInputRef}
              type="text"
              className="ba-lang-search"
              placeholder="Search language..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="ba-lang-options" role="listbox" aria-label="Languages">
            {filtered.length === 0 ? (
              <div className="ba-lang-empty">No matching language</div>
            ) : (
              filtered.map((lang) => (
                <button
                  key={lang}
                  type="button"
                  role="option"
                  aria-selected={lang === value}
                  className={`ba-lang-option ${lang === value ? 'is-selected' : ''}`}
                  onClick={() => {
                    onChange(lang);
                    setOpen(false);
                    setQuery('');
                  }}
                >
                  <span>{lang}</span>
                  {lang === value && <Check size={14} />}
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function PrivacyPolicyView({ onBack }) {
  return (
    <ScrollReveal className="ba-legal-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.5rem' }}>
        <h1>Privacy Policy</h1>
        <button type="button" className="ba-btn ba-btn-outline" onClick={onBack}>
          <ArrowLeft size={14} /> Return to Workspace
        </button>
      </div>
      <p>Effective Date: 2026-01-01 | Bid Analyzer Pro</p>
      <h2>1. Document Processing &amp; Data Handling</h2>
      <p>Uploaded tender PDFs and text documents are extracted and analyzed directly in your browser on your device. Document contents are not stored in permanent databases or used for model training.</p>
      <h2>2. Translation &amp; Export</h2>
      <p>When you request translation into another language, only the structured report text is translated. PDF exports are generated directly in your browser.</p>
      <h2>3. Server Logs &amp; Security</h2>
      <p>Standard HTTP request metadata (timestamp, status code, and endpoint path) may be logged transiently for operational reliability and abuse prevention. No tender file contents are written to public logs.</p>
      <h2>4. Contact</h2>
      <p>For privacy inquiries, data deletion requests, or compliance questions, contact the Bid Analyzer Pro site administrator via your connected domain contact channel.</p>
    </ScrollReveal>
  );
}

function TermsConditionsView({ onBack }) {
  return (
    <ScrollReveal className="ba-legal-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.5rem' }}>
        <h1>Terms &amp; Conditions</h1>
        <button type="button" className="ba-btn ba-btn-outline" onClick={onBack}>
          <ArrowLeft size={14} /> Return to Workspace
        </button>
      </div>
      <p>Effective Date: 2026-01-01 | Bid Analyzer Pro</p>
      <h2>1. Purpose of Service</h2>
      <p>Bid Analyzer Pro provides structured extraction, clause flagging, translation, and Q&amp;A assistance for public procurement and tender documents. All outputs are informational aids and do not replace legal, financial, or procurement verification.</p>
      <h2>2. Bidder Verification Responsibility</h2>
      <p>Bidders remain solely responsible for verifying all dates, EMD/ePBG amounts, BOQ quantities, technical specifications, and Buyer ATC clauses against the official tender portal document prior to bid submission.</p>
      <h2>3. Acceptable Use</h2>
      <p>You may upload only documents you are authorized to inspect. Automated scraping, denial-of-service attempts, or unauthorized redistribution of the platform interface is prohibited.</p>
      <h2>4. Limitation of Liability</h2>
      <p>The service is provided on an as-is basis without warranties of completeness or fitness for a particular bid outcome. In no event shall Bid Analyzer Pro be liable for missed deadlines, disqualified bids, or consequential commercial losses.</p>
    </ScrollReveal>
  );
}

export default function App() {
  const [pageView, setPageView] = useState('workspace');
  const [phase, setPhase] = useState('idle'); // 'idle' | 'uploading' | 'analyzing' | 'done'
  const [uploadProgress, setUploadProgress] = useState(0);
  const [fileName, setFileName] = useState('');
  const [error, setError] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [scrollProgress, setScrollProgress] = useState(0);

  const [sections, setSections] = useState([]);
  const [originalSections, setOriginalSections] = useState([]);
  const [reportData, setReportData] = useState(null);
  const [originalReportData, setOriginalReportData] = useState(null);
  const [selectedSectionId, setSelectedSectionId] = useState('all');

  const [language, setLanguage] = useState('English');
  const [translating, setTranslating] = useState(false);
  const [translateNotice, setTranslateNotice] = useState(null);
  const [downloadingPdf, setDownloadingPdf] = useState(false);

  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const [qaHistory, setQaHistory] = useState([]);

  const fileInputRef = useRef(null);
  const statusLabelId = useId();

  useEffect(() => {
    const onScroll = () => {
      const doc = document.documentElement;
      const maxScroll = doc.scrollHeight - window.innerHeight;
      if (maxScroll <= 0) {
        setScrollProgress(0);
      } else {
        setScrollProgress(Math.min(1, Math.max(0, window.scrollY / maxScroll)));
      }
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener('scroll', onScroll);
  }, [sections, phase, pageView]);

  const handleFileUpload = async (file) => {
    if (!file) return;
    setPageView('workspace');
    setMobileMenuOpen(false);
    setFileName(file.name);
    setSelectedSectionId('all');
    setSections([]);
    setOriginalSections([]);
    setReportData(null);
    setOriginalReportData(null);
    setQaHistory([]);
    setTranslateNotice(null);
    setError(null);
    setUploadProgress(5);
    setPhase('uploading');

    try {
      const extracted = await extractDocumentTextClient(file, setUploadProgress);
      const rawText = (extracted.text || '').trim();
      if (!rawText) {
        throw new Error('No readable text could be extracted from this document.');
      }

      setPhase('analyzing');
      const { sections: extractedSections, report } = analyzeTenderClient(rawText);
      for (const sec of extractedSections) {
        setSections((prev) => [...prev, sec]);
        await new Promise((resolve) => setTimeout(resolve, 65));
      }

      setOriginalSections(extractedSections);
      setReportData(report);
      setOriginalReportData(report);
      setPhase('done');
    } catch (e) {
      setError(e.message || 'Failed to process document');
      setPhase('idle');
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (!isDragging) setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    const droppedFile = e.dataTransfer?.files?.[0];
    if (droppedFile) {
      handleFileUpload(droppedFile);
    }
  };

  const handleBack = () => {
    setMobileMenuOpen(false);
    if (pageView !== 'workspace') {
      setPageView('workspace');
      return;
    }
    if (selectedSectionId !== 'all') {
      setSelectedSectionId('all');
      return;
    }
    setPhase('idle');
    setUploadProgress(0);
    setFileName('');
    setSections([]);
    setOriginalSections([]);
    setReportData(null);
    setOriginalReportData(null);
    setQaHistory([]);
    setError(null);
    setTranslateNotice(null);
  };

  const handleTranslate = async () => {
    if (!sections.length) return;
    if (language === 'English' && originalSections.length) {
      setSections(originalSections);
      if (originalReportData) setReportData(originalReportData);
      setTranslateNotice({ type: 'ok', text: 'Restored English report' });
      return;
    }

    setTranslating(true);
    setTranslateNotice(null);
    const sourceSections = originalSections.length ? originalSections : sections;
    try {
      const res = await fetch(`${API_BASE_URL}/translate${API_EXT}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ data: sourceSections, target_lang: language }),
      });
      const result = await res.json();
      if (!res.ok) throw new Error(result.detail || 'Backend translation failed');
      if (Array.isArray(result.translated_data)) {
        setSections(result.translated_data);
        setTranslateNotice({ type: 'ok', text: `Translated to ${language}` });
        return;
      }
      throw new Error('Unexpected translation response');
    } catch {
      try {
        const clientTranslated = await translateSectionsClient(sourceSections, language);
        setSections(clientTranslated);
        setTranslateNotice({ type: 'ok', text: `Translated to ${language}` });
      } catch (err) {
        setTranslateNotice({ type: 'err', text: err.message || 'Translation failed' });
      }
    } finally {
      setTranslating(false);
    }
  };

  const handleDownloadPdf = async () => {
    if (!sections.length && !reportData) return;
    setDownloadingPdf(true);
    try {
      const exportPayload = sections.length ? sections : reportData;

      if (USE_CLIENT_PDF) {
        await exportReportPdfClient(exportPayload);
        return;
      }

      const res = await fetch(`${API_BASE_URL}/generate-pdf`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ data: exportPayload, fileName }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'PDF generation failed');
      }
      const blob = await res.blob();
      const baseName = fileName ? fileName.replace(/\.[^.]+$/, '') : 'Bid_Analysis_Report';
      const downloadName = `${baseName}_Report.pdf`;

      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = downloadName;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      setError(e.message);
    } finally {
      setDownloadingPdf(false);
    }
  };

  const askWithPrompt = (promptText) => {
    const q = (promptText ?? question).trim();
    if (!q || asking || !reportData) return;
    if (!promptText) setQuestion('');
    setAsking(true);
    try {
      const answer = answerTenderQuestionClient(q, reportData._full_text_context || '', sections);
      setQaHistory((prev) => [...prev, { q, a: answer }]);
    } catch {
      setQaHistory((prev) => [...prev, { q, a: 'Unable to answer from document text.' }]);
    } finally {
      setAsking(false);
    }
  };

  const handleAsk = () => askWithPrompt();

  const visibleSections = sections;

  const displayedSections = useMemo(() => {
    if (selectedSectionId === 'all') return visibleSections;
    return visibleSections.filter((s) => s.id === selectedSectionId);
  }, [visibleSections, selectedSectionId]);

  return (
    <div className="ba-shell">
      <div className="ba-scroll-track" aria-hidden="true">
        <div className="ba-scroll-bar" style={{ transform: `scaleX(${scrollProgress})` }} />
      </div>

      <header className="ba-mobile-topbar">
        <div className="ba-mobile-brand">
          <img src="./logo.png?v=2" alt="Bid Analyzer Pro logo" className="ba-mobile-logo" />
          <span>Bid Analyser Pro</span>
        </div>
        <button
          type="button"
          className="ba-mobile-menu-btn"
          onClick={() => setMobileMenuOpen((v) => !v)}
          aria-expanded={mobileMenuOpen}
        >
          <Menu size={16} /> Controls
        </button>
      </header>

      {mobileMenuOpen && (
        <div className="ba-sidebar-backdrop" onClick={() => setMobileMenuOpen(false)} />
      )}

      <aside className={`ba-sidebar ${mobileMenuOpen ? 'open' : ''}`} aria-label="Workspace controls">
        <div className="ba-sidebar-top">
          <div className="ba-sidebar-head-row">
            <div className="ba-sidebar-title">
              <SlidersHorizontal size={15} /> Controls
            </div>
            <button
              type="button"
              className="ba-sidebar-close"
              onClick={() => setMobileMenuOpen(false)}
              aria-label="Close controls"
            >
              <X size={16} />
            </button>
          </div>
          <div className="ba-brand-row">
            <img src="./logo.png?v=2" alt="Bid Analyzer Pro logo" className="ba-brand-logo" />
            <p className="ba-brand-name">BID ANALYZER PRO</p>
          </div>
        </div>

        <div className="ba-side-block">
          <span className="ba-side-heading">Upload Document</span>
          <button
            type="button"
            className="ba-side-btn ba-side-btn-accent"
            onClick={() => fileInputRef.current?.click()}
            disabled={phase === 'uploading' || phase === 'analyzing'}
          >
            <Upload size={14} /> Choose File
          </button>
        </div>

        <div className="ba-side-block">
          <span className="ba-side-heading">Quick Actions</span>
          <button type="button" className="ba-back-btn" onClick={handleBack}>
            <ArrowLeft size={14} /> {selectedSectionId !== 'all' ? 'All Sections' : 'Clear Analysis'}
          </button>
        </div>

        <div className="ba-side-block">
          <span className="ba-side-heading">Translate &amp; Export</span>
          <SearchableLanguageSelect value={language} onChange={setLanguage} />
          {sections.length > 0 && phase === 'done' && (
            <div className="ba-side-actions">
              <button
                type="button"
                className="ba-side-btn ba-side-btn-accent"
                disabled={translating}
                onClick={handleTranslate}
              >
                {translating ? 'Translating...' : `Translate (${language})`}
              </button>
              <button
                type="button"
                className="ba-side-btn"
                disabled={downloadingPdf}
                onClick={handleDownloadPdf}
              >
                <Download size={14} /> {downloadingPdf ? 'Generating PDF...' : 'Export PDF'}
              </button>
              {translateNotice && (
                <div className={`ba-side-notice ${translateNotice.type === 'err' ? 'is-err' : ''}`}>
                  {translateNotice.text}
                </div>
              )}
            </div>
          )}
        </div>

        <div className="ba-sidebar-bottom">
          <div className="ba-legal-links">
            <button type="button" className="ba-legal-link" onClick={() => { setPageView('privacy'); setMobileMenuOpen(false); }}>
              Privacy Policy
            </button>
            <button type="button" className="ba-legal-link" onClick={() => { setPageView('terms'); setMobileMenuOpen(false); }}>
              Terms &amp; Conditions
            </button>
          </div>
        </div>
      </aside>

      <main className="ba-main">
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.txt"
          style={{ display: 'none' }}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) handleFileUpload(f);
            e.target.value = '';
          }}
        />

        {pageView === 'privacy' ? (
          <PrivacyPolicyView onBack={() => setPageView('workspace')} />
        ) : pageView === 'terms' ? (
          <TermsConditionsView onBack={() => setPageView('workspace')} />
        ) : (
          <>
            <header className="ba-hero ba-intro-stagger-1">
              <div className="ba-hero-motion" aria-hidden="true">
                <div className="ba-hero-grid" />
                <div className="ba-hero-beam" />
              </div>
              <div className="ba-hero-content">
                <div className="ba-hero-brand">
                  <img src="./logo.png?v=2" alt="Bid Analyzer Pro logo" className="ba-hero-logo" />
                  <div>
                    <h1>Bid Analyser Pro</h1>
                    <p>BidAlert Tender Intelligence &amp; Q&amp;A System (Client-Side Script Engine)</p>
                  </div>
                </div>
              </div>
            </header>

            {phase !== 'done' && (
              <div className="ba-upload-wrapper ba-intro-stagger-2">
                <section
                  className={`ba-upload-card ${isDragging ? 'is-dragging' : ''}`}
                  aria-label="Document upload"
                  onDragEnter={handleDragOver}
                  onDragOver={handleDragOver}
                  onDragLeave={handleDragLeave}
                  onDrop={handleDrop}
                >
                  <div className="ba-upload-head">
                    <FileText size={20} className="ba-upload-title-icon" />
                    <h2>Upload Your Bid Document</h2>
                  </div>
                  <p className="ba-upload-sub">
                    Drag and drop a PDF or TXT tender document to extract all 8 BidAlert sections on your device
                  </p>

                  {phase === 'idle' ? (
                    <div
                      className={`ba-dropzone ${isDragging ? 'is-dragging' : ''}`}
                      role="button"
                      tabIndex={0}
                      onClick={() => fileInputRef.current?.click()}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') fileInputRef.current?.click();
                      }}
                    >
                      <div className="ba-dropzone-icon-wrap">
                        <Upload size={34} className="ba-dropzone-icon" />
                      </div>
                      <div className="ba-dropzone-title">
                        {isDragging ? 'Drop your document here' : 'Click to Choose a File or Drag & Drop'}
                      </div>
                      <div className="ba-dropzone-hint">
                        Supported formats: PDF, TXT | Runs locally on your phone or browser
                      </div>
                    </div>
                  ) : (
                    <div className="ba-progress-box">
                      {phase === 'uploading' ? (
                        <>
                          <div className="ba-progress-meta">
                            <span id={statusLabelId}>Reading {fileName || 'document'}...</span>
                            <span>{uploadProgress}%</span>
                          </div>
                          <progress
                            className="ba-progress-native"
                            value={uploadProgress}
                            max="100"
                            aria-labelledby={statusLabelId}
                          />
                        </>
                      ) : (
                        <div className="ba-analyzing-row">
                          <Loader2 size={18} className="ba-spin" />
                          <span>Analyzing tender sections...</span>
                        </div>
                      )}
                    </div>
                  )}

                  {error && <div className="ba-error-banner">{error}</div>}
                </section>
              </div>
            )}

            {phase === 'done' && fileName && (
              <div className="ba-active-file-bar">
                <span>Loaded: <strong>{fileName}</strong></span>
                <button type="button" className="ba-btn ba-btn-outline" onClick={() => fileInputRef.current?.click()}>
                  <Upload size={14} /> Upload Another
                </button>
              </div>
            )}

            {sections.length === 0 && phase === 'idle' && (
              <div className="ba-features-grid">
                <ScrollReveal className="ba-feature-card" delay={60}>
                  <div className="ba-feature-head">
                    <FileText size={18} />
                    <h3>8-Section BidAlert Coverage</h3>
                  </div>
                  <ul className="ba-feature-list">
                    <li><CheckCircle2 size={15} /> Technical Specs, Financials &amp; Eligibility</li>
                    <li><CheckCircle2 size={15} /> Buyer Added ATC, Preferences &amp; Legal Terms</li>
                    <li><CheckCircle2 size={15} /> Document Checklist &amp; Consignee Matrix</li>
                  </ul>
                </ScrollReveal>

                <ScrollReveal className="ba-feature-card" delay={160}>
                  <div className="ba-feature-head">
                    <ShieldAlert size={18} />
                    <h3>Script Risk &amp; Bid Readiness</h3>
                  </div>
                  <ul className="ba-feature-list">
                    <li><CheckCircle2 size={15} /> Contradictions, Traps &amp; Red Flag Detection</li>
                    <li><CheckCircle2 size={15} /> Multi-Language Translation &amp; Branded PDF</li>
                    <li><CheckCircle2 size={15} /> Instant Full-Document Q&amp;A Assistant</li>
                  </ul>
                </ScrollReveal>
              </div>
            )}

            {visibleSections.length > 0 && (
              <div className="ba-report-top">
                <h2 className="ba-report-title">Bid Analysis Report</h2>
                <nav className="ba-report-nav" aria-label="Report sections">
                  <button
                    type="button"
                    className={`ba-report-tab ${selectedSectionId === 'all' ? 'is-active' : ''}`}
                    onClick={() => setSelectedSectionId('all')}
                  >
                    All Sections ({visibleSections.length})
                  </button>
                  {visibleSections.map((sec) => (
                    <button
                      key={sec.id}
                      type="button"
                      className={`ba-report-tab ${selectedSectionId === sec.id ? 'is-active' : ''}`}
                      onClick={() => setSelectedSectionId(sec.id)}
                    >
                      {sec.title}
                    </button>
                  ))}
                </nav>
              </div>
            )}

            {displayedSections.map((sec, sIdx) => (
              <ScrollReveal key={sec.id} delay={sIdx * 45}>
                <section id={sec.id} className="ba-section-card">
                  <div className="ba-section-header">
                    <h2>{sec.title}</h2>
                  </div>

                  {sec.overview && <p className="ba-overview">{sec.overview}</p>}

                  {Array.isArray(sec.alerts) && sec.alerts.length > 0 && (
                    <div className="ba-alerts-list">
                      {sec.alerts.map((al, idx) => (
                        <div key={idx} className={`ba-alert ${al.level === 'warn' ? 'is-warn' : ''}`}>
                          <AlertTriangle size={17} style={{ flexShrink: 0, marginTop: '2px' }} />
                          <div>
                            <div className="ba-alert-title">
                              {al.title}
                              {al.page && <span className="ba-page-badge">{al.page}</span>}
                            </div>
                            <div className="ba-alert-text">{al.text}</div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {Array.isArray(sec.rows) && sec.rows.length > 0 && (
                    <table className="ba-table">
                      <thead>
                        <tr>
                          <th style={{ width: '32%' }}>Field</th>
                          <th>Details</th>
                        </tr>
                      </thead>
                      <tbody>
                        {sec.rows.map((row) => (
                          <tr key={row.label} className="ba-row-appear">
                            <td className="ba-row-field">{row.label}</td>
                            <td className="ba-row-val">{row.value}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}

                  {Array.isArray(sec.tableRows) && sec.tableRows.length > 0 && sec.tableHeaders && (
                    <table className="ba-table">
                      <thead>
                        <tr>
                          {sec.tableHeaders.map((h) => (
                            <th key={h}>{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {sec.tableRows.map((cells, idx) => (
                          <tr key={idx} className="ba-row-appear">
                            {cells.map((cell, cIdx) => (
                              <td key={cIdx} className={cIdx === 0 ? 'ba-row-field' : 'ba-row-val'}>
                                {cell}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}

                  {Array.isArray(sec.bullets) && sec.bullets.length > 0 && (
                    <div className="ba-bullets-wrap">
                      {sec.bulletsTitle && <div className="ba-bullets-title">{sec.bulletsTitle}</div>}
                      <ul className="ba-bullets">
                        {sec.bullets.map((bullet, idx) => (
                          <li key={idx} className="ba-row-appear">
                            {bullet}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </section>
              </ScrollReveal>
            ))}

            {phase === 'done' && reportData && (
              <ScrollReveal delay={80}>
                <section className="ba-qa-panel" aria-label="Document questions">
                  <h3>Ask Questions About the Document</h3>
                  <div className="ba-qa-chips">
                    {[
                      'Summarize this tender',
                      'What is the EMD and ePBG?',
                      'Who is eligible to apply?',
                      'What documents are required?',
                      'What are the risks and traps?',
                      'What is the delivery period and BOQ?',
                    ].map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        className="ba-qa-chip"
                        onClick={() => askWithPrompt(preset)}
                      >
                        {preset}
                      </button>
                    ))}
                  </div>
                  {qaHistory.length > 0 && (
                    <div className="ba-qa-list">
                      {qaHistory.map((item, idx) => (
                        <div key={idx} className="ba-qa-item">
                          <div><strong>Q:</strong> {item.q}</div>
                          <div style={{ marginTop: '0.25rem', color: '#334155', whiteSpace: 'pre-line' }}>
                            <strong>A:</strong> {item.a}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="ba-qa-form">
                    <input
                      type="text"
                      className="ba-qa-input"
                      placeholder="Ask about EMD, PBG, delivery period, ATC clauses..."
                      value={question}
                      onChange={(e) => setQuestion(e.target.value)}
                      onKeyDown={(e) => e.key === 'Enter' && handleAsk()}
                    />
                    <button
                      type="button"
                      className="ba-btn ba-btn-primary"
                      disabled={asking || !question.trim()}
                      onClick={handleAsk}
                    >
                      <Send size={15} /> {asking ? 'Asking...' : 'Ask'}
                    </button>
                  </div>
                </section>
              </ScrollReveal>
            )}
          </>
        )}

        <footer className="ba-footer">
          <span>Bid Analyzer Pro. Client-side tender intelligence.</span>
          <div className="ba-footer-links">
            <button type="button" className="ba-footer-link" onClick={() => setPageView('privacy')}>
              Privacy Policy
            </button>
            <button type="button" className="ba-footer-link" onClick={() => setPageView('terms')}>
              Terms &amp; Conditions
            </button>
          </div>
        </footer>
      </main>
    </div>
  );
}
