import base64
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

import pdfplumber
from deep_translator import GoogleTranslator
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.requests import Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from html2image import Html2Image
from PIL import Image, ImageOps
from starlette.background import BackgroundTask

# 1. Setup & Config
BASE_DIR = Path(__file__).resolve().parent
DIST_DIR = BASE_DIR / "dist"
load_dotenv(BASE_DIR / ".env")

app = FastAPI()


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    print(f"Validation Error: {exc}")
    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(exc.errors()), "body": str(exc)},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    print(f"Incoming Request: {request.method} {request.url.path}")
    response = await call_next(request)
    print(f"Response Status: {response.status_code}")
    return response


OLLAMA_BASE_URL = (os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434").strip().rstrip("/")
OLLAMA_MODEL = (os.getenv("OLLAMA_MODEL") or "qwen2.5:1.5b-instruct").strip() or "qwen2.5:1.5b-instruct"
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT") or "180")
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX") or "6144")
OLLAMA_NUM_PREDICT = int(os.getenv("OLLAMA_NUM_PREDICT") or "2048")
OLLAMA_MAX_TEXT_CHARS = int(os.getenv("OLLAMA_MAX_TEXT_CHARS") or "8000")

if (DIST_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(DIST_DIR / "assets")), name="assets")

_SUPPORTED_LANGS_CACHE: Optional[dict[str, str]] = None

LANGUAGE_ALIASES = {
    "chinese (simplified)": "zh-CN",
    "chinese (traditional)": "zh-TW",
    "myanmar (burmese)": "my",
    "odia (oriya)": "or",
    "sinhala (sinhalese)": "si",
    "tagalog (filipino)": "tl",
    "hebrew": "iw",
}


def cleanup_files(*paths: str) -> None:
    """Best-effort deletion of temporary files."""
    for path in paths:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "BidAnalyzer Pro API",
        "llm_provider": "ollama",
        "model": OLLAMA_MODEL,
    }


# 2. Text Extraction (page-numbered so Section 15 can cite exact page numbers)
def extract_text_from_file_path(file_path: str, max_pages: int = 120) -> Optional[str]:
    """Extract text with explicit page markers from PDF or plain text files."""
    try:
        if file_path.lower().endswith(".txt"):
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            return f"=== PAGE 1 ===\n{content}" if content.strip() else None

        try:
            import fitz  # PyMuPDF extracts page text ~10x faster than pdfplumber when available

            with fitz.open(file_path) as doc:
                if len(doc) > 0:
                    chunks = []
                    for i, page in enumerate(doc[:max_pages], start=1):
                        text = (page.get_text() or "").strip()
                        if text:
                            chunks.append(f"=== PAGE {i} ===\n{text}")
                    if chunks:
                        return "\n\n".join(chunks)
        except Exception:
            pass

        chunks = []
        with pdfplumber.open(file_path) as pdf:
            if not pdf.pages:
                return None
            for i, page in enumerate(pdf.pages[:max_pages], start=1):
                text = (page.extract_text() or "").strip()
                if text:
                    chunks.append(f"=== PAGE {i} ===\n{text}")
        return "\n\n".join(chunks) if chunks else None
    except Exception as e:
        print(f"Extraction Error: {e}")
        return None


# 3. Unified 15-Section BidAlert Prompt & Normalization
def build_bidalert_analysis_prompt() -> str:
    """Build a flat KEY: value prompt ordered by the 8 report sections for sequential streaming."""
    return """Extract tender details from the text above using these KEY: value lines in order (1 short line per key, no paragraphs).
Only output keys found in the text. Use " | " for lists.

TENDER_ID:
AUTHORITY:
PROJECT:
LOCATION:
CATEGORY:
PUB_DATE:
DEADLINE:
OPEN_DATE:
VALIDITY:
CONTACT:
HIGHLIGHTS:
OVERVIEW:
QUANTITY:
ITEMS:
DELIVERY_ADDR:
DELIVERY_PERIOD:
EMD:
EPBG:
EST_VALUE:
TENDER_FEE:
PAYMENT:
FIN_OTHER:
EXPERIENCE:
TURNOVER:
MSE_RELAX:
STARTUP_RELAX:
OEM_REQ:
MSE_PREF:
MII_PREF:
RESTRICTIONS:
BID_TYPE:
EVALUATION:
REVERSE_AUCTION:
STANDARDS:
BRANDS:
TECH_COMPLIANCE:
LEGAL:
ATC_CLAUSES:
REJECTION_TERMS:
DOCS:
FIN_DOCS:"""


def clean_and_parse_json(text: str) -> dict[str, Any]:
    """Parse LLM response into a JSON object, tolerating stray fences or wrappers."""
    clean = (text or "").strip()
    if clean.startswith("```"):
        clean = re.sub(r"^```(?:json)?\s*", "", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\s*```$", "", clean)
    try:
        parsed = json.loads(clean)
    except json.JSONDecodeError:
        start = clean.find("{")
        end = clean.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        parsed = json.loads(clean[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Model response JSON root must be an object.")
    return parsed


def _as_str(val: Any, default: str = "Not Specified in Document") -> str:
    if val is None:
        return default
    if isinstance(val, str):
        stripped = val.strip()
        return stripped if stripped else default
    if isinstance(val, list):
        items = [str(x).strip() for x in val if x is not None and str(x).strip()]
        return ", ".join(items) if items else default
    if isinstance(val, dict):
        parts = [f"{k}: {v}" for k, v in val.items() if v is not None and str(v).strip()]
        return "; ".join(parts) if parts else default
    return str(val)


def _as_str_list(val: Any) -> list[str]:
    if not val:
        return []
    if isinstance(val, list):
        out = []
        for item in val:
            if isinstance(item, dict):
                out.append("; ".join(f"{k}: {v}" for k, v in item.items() if v is not None))
            elif item is not None and str(item).strip():
                out.append(str(item).strip())
        return out
    if isinstance(val, str) and val.strip():
        return [val.strip()]
    return [str(val)]


def _as_dict(val: Any) -> dict[str, Any]:
    return val if isinstance(val, dict) else {}


def _as_obj_list(val: Any) -> list[dict[str, Any]]:
    if not isinstance(val, list):
        return []
    return [item for item in val if isinstance(item, dict)]


def normalize_analysis_data(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize both the 15-section BidAlert schema and legacy flat payloads into a consistent structure."""
    if not isinstance(raw, dict):
        raw = {}

    is_legacy = "executive_summary" not in raw and ("Executive_Summary" in raw or "Tender_Reference" in raw)

    if is_legacy:
        old_elig = _as_dict(raw.get("Eligibility"))
        old_dates = _as_dict(raw.get("Important_Dates"))
        other_dates = [
            {"label": str(k), "date": _as_str(v)}
            for k, v in old_dates.items()
            if k not in ("Bid_Submission_Deadline", "Bid_Opening_Date", "Pre_Bid_Meeting")
        ]
        legacy_docs = _as_str_list(raw.get("Required_Documents"))
        normalized = {
            "executive_summary": {
                "overview": _as_str(raw.get("Executive_Summary")),
                "issuing_authority": _as_str(raw.get("Issuing_Authority")),
                "project_name": _as_str(raw.get("Project_Name")),
                "location": _as_str(raw.get("Location")),
                "scope": _as_str(raw.get("Scope_of_Work")),
                "important_highlights": [],
            },
            "basic_tender_information": {
                "tender_id": _as_str(raw.get("Tender_Reference")),
                "publishing_date": "Not Specified in Document",
                "bid_validity": "Not Specified in Document",
                "submission_deadline": _as_str(old_dates.get("Bid_Submission_Deadline") or raw.get("Bid_Submission_Deadline")),
                "opening_date": _as_str(old_dates.get("Bid_Opening_Date") or raw.get("Bid_Opening_Date")),
                "quantity": "Not Specified in Document",
                "category": "Not Specified in Document",
                "submission_method": _as_str(raw.get("Submission_Method")),
                "contact_details": _as_str(raw.get("Contact_Details")),
            },
            "technical_specifications": {
                "item_wise_specifications": [],
                "required_standards": _as_str(raw.get("Technical_Specifications")),
                "make_model_restrictions": "Not Specified in Document",
                "compatibility": "Not Specified in Document",
                "technical_compliance": "Not Specified in Document",
                "downloadable_specification_references": "Not Specified in Document",
            },
            "financial_information": {
                "emd": _as_str(raw.get("EMD_Amount")),
                "epbg": "Not Specified in Document",
                "estimated_value": _as_str(raw.get("Estimated_Value")),
                "tender_fee": _as_str(raw.get("Tender_Fee")),
                "payment_terms": _as_str(raw.get("Payment_Terms")),
                "financial_documents": [],
                "other_financial_conditions": "Not Specified in Document",
            },
            "eligibility_criteria": {
                "experience_requirements": _as_str(old_elig.get("Experience_Required") or raw.get("Experience_Required")),
                "turnover_requirements": _as_str(old_elig.get("Min_Turnover") or raw.get("Min_Turnover")),
                "mse_relaxation": "Not Specified in Document",
                "startup_relaxation": "Not Specified in Document",
                "oem_requirements": "Not Specified in Document",
                "applicable_restrictions": _as_str(old_elig.get("Other_Eligibility_Criteria")),
            },
            "required_documents_checklist": [
                {"document": d, "status": "Mandatory", "purpose": "Required tender submission"} for d in legacy_docs
            ],
            "important_dates_timeline": {
                "bid_publication": "Not Specified in Document",
                "pre_bid_meeting": _as_str(old_dates.get("Pre_Bid_Meeting") or raw.get("Pre_Bid_Meeting_Date")),
                "submission_deadline": _as_str(old_dates.get("Bid_Submission_Deadline") or raw.get("Bid_Submission_Deadline")),
                "opening_date": _as_str(old_dates.get("Bid_Opening_Date") or raw.get("Bid_Opening_Date")),
                "bid_validity": "Not Specified in Document",
                "delivery_deadlines": _as_str(raw.get("Contract_Period")),
                "other_key_dates": other_dates,
            },
            "evaluation_selection_process": {
                "bid_type": "Not Specified in Document",
                "technical_evaluation": "Not Specified in Document",
                "financial_evaluation": "Not Specified in Document",
                "total_value_wise_evaluation": "Not Specified in Document",
                "reverse_auction": "Not Specified in Document",
            },
            "purchase_preferences": {
                "mse_preference": "Not Specified in Document",
                "mii_preference": "Not Specified in Document",
                "l1_plus_15_rule": "Not Specified in Document",
                "quantity_split_25_percent": "Not Specified in Document",
                "applicable_conditions": "Not Specified in Document",
            },
            "delivery_consignee_details": {
                "delivery_address": _as_str(raw.get("Location")),
                "consignees": [],
                "total_quantity": "Not Specified in Document",
                "delivery_period": _as_str(raw.get("Contract_Period")),
            },
            "buyer_added_atc": {
                "buyer_added_clauses": [],
                "payment_conditions": _as_str(raw.get("Payment_Terms")),
                "document_rejection_conditions": "Not Specified in Document",
            },
            "legal_compliance_conditions": {
                "arbitration": "Not Specified in Document",
                "mediation": "Not Specified in Document",
                "labour_laws": "Not Specified in Document",
                "gem_gtc": "Not Specified in Document",
                "land_border_restrictions": "Not Specified in Document",
            },
            "risk_analysis": {
                "missing_specifications": "Not Specified in Document",
                "disqualification_risks": "Not Specified in Document",
                "document_gaps": "Not Specified in Document",
                "delivery_risks": "Not Specified in Document",
                "commercial_risks": "Not Specified in Document",
            },
            "bidder_recommendations": {
                "eligibility_assessment": "Not Specified in Document",
                "participation_suitability": "Not Specified in Document",
                "action_points": [],
            },
            "original_document_references": [],
        }
    else:
        es = _as_dict(raw.get("executive_summary"))
        bt = _as_dict(raw.get("basic_tender_information"))
        ts = _as_dict(raw.get("technical_specifications"))
        fi = _as_dict(raw.get("financial_information"))
        el = _as_dict(raw.get("eligibility_criteria"))
        dt = _as_dict(raw.get("important_dates_timeline"))
        ev = _as_dict(raw.get("evaluation_selection_process"))
        pp = _as_dict(raw.get("purchase_preferences"))
        dc = _as_dict(raw.get("delivery_consignee_details"))
        atc = _as_dict(raw.get("buyer_added_atc"))
        lc = _as_dict(raw.get("legal_compliance_conditions"))
        rk = _as_dict(raw.get("risk_analysis"))
        br = _as_dict(raw.get("bidder_recommendations"))

        raw_items = ts.get("item_wise_specifications")
        item_specs = []
        if isinstance(raw_items, list):
            for it in raw_items:
                if isinstance(it, dict):
                    item_specs.append({
                        "item_name": _as_str(it.get("item_name"), "Item"),
                        "quantity": _as_str(it.get("quantity")),
                        "specifications": _as_str(it.get("specifications")),
                        "standards": _as_str(it.get("standards")),
                    })
                elif it is not None and str(it).strip():
                    item_specs.append({
                        "item_name": "Item",
                        "quantity": "Not Specified in Document",
                        "specifications": str(it).strip(),
                        "standards": "Not Specified in Document",
                    })

        raw_checklist = raw.get("required_documents_checklist")
        checklist = []
        if isinstance(raw_checklist, list):
            for doc in raw_checklist:
                if isinstance(doc, dict):
                    checklist.append({
                        "document": _as_str(doc.get("document"), "Document"),
                        "status": _as_str(doc.get("status"), "Mandatory"),
                        "purpose": _as_str(doc.get("purpose")),
                    })
                elif doc is not None and str(doc).strip():
                    checklist.append({
                        "document": str(doc).strip(),
                        "status": "Mandatory",
                        "purpose": "Required for bid submission",
                    })

        other_dates = [
            {"label": _as_str(d.get("label"), "Milestone"), "date": _as_str(d.get("date"))}
            for d in _as_obj_list(dt.get("other_key_dates"))
        ]

        consignees = [
            {
                "consignee": _as_str(c.get("consignee") or c.get("consignee_name"), "Consignee"),
                "address": _as_str(c.get("address")),
                "quantity": _as_str(c.get("quantity")),
                "delivery_period": _as_str(c.get("delivery_period")),
            }
            for c in _as_obj_list(dc.get("consignees"))
        ]

        doc_refs = [
            {
                "detail": _as_str(r.get("detail"), "Detail"),
                "page_number": _as_str(r.get("page_number"), "Not Specified"),
                "source_section": _as_str(r.get("source_section")),
            }
            for r in _as_obj_list(raw.get("original_document_references"))
        ]

        normalized = {
            "executive_summary": {
                "overview": _as_str(es.get("overview") or raw.get("Executive_Summary")),
                "issuing_authority": _as_str(es.get("issuing_authority")),
                "project_name": _as_str(es.get("project_name")),
                "location": _as_str(es.get("location")),
                "scope": _as_str(es.get("scope")),
                "important_highlights": _as_str_list(es.get("important_highlights")),
            },
            "basic_tender_information": {
                "tender_id": _as_str(bt.get("tender_id")),
                "publishing_date": _as_str(bt.get("publishing_date")),
                "bid_validity": _as_str(bt.get("bid_validity")),
                "submission_deadline": _as_str(bt.get("submission_deadline")),
                "opening_date": _as_str(bt.get("opening_date")),
                "quantity": _as_str(bt.get("quantity")),
                "category": _as_str(bt.get("category")),
                "submission_method": _as_str(bt.get("submission_method")),
                "contact_details": _as_str(bt.get("contact_details")),
            },
            "technical_specifications": {
                "item_wise_specifications": item_specs,
                "required_standards": _as_str(ts.get("required_standards")),
                "make_model_restrictions": _as_str(ts.get("make_model_restrictions")),
                "compatibility": _as_str(ts.get("compatibility")),
                "technical_compliance": _as_str(ts.get("technical_compliance")),
                "downloadable_specification_references": _as_str(ts.get("downloadable_specification_references")),
            },
            "financial_information": {
                "emd": _as_str(fi.get("emd")),
                "epbg": _as_str(fi.get("epbg")),
                "estimated_value": _as_str(fi.get("estimated_value")),
                "tender_fee": _as_str(fi.get("tender_fee")),
                "payment_terms": _as_str(fi.get("payment_terms")),
                "financial_documents": _as_str_list(fi.get("financial_documents")),
                "other_financial_conditions": _as_str(fi.get("other_financial_conditions")),
            },
            "eligibility_criteria": {
                "experience_requirements": _as_str(el.get("experience_requirements")),
                "turnover_requirements": _as_str(el.get("turnover_requirements")),
                "mse_relaxation": _as_str(el.get("mse_relaxation")),
                "startup_relaxation": _as_str(el.get("startup_relaxation")),
                "oem_requirements": _as_str(el.get("oem_requirements")),
                "applicable_restrictions": _as_str(el.get("applicable_restrictions")),
            },
            "required_documents_checklist": checklist,
            "important_dates_timeline": {
                "bid_publication": _as_str(dt.get("bid_publication")),
                "pre_bid_meeting": _as_str(dt.get("pre_bid_meeting")),
                "submission_deadline": _as_str(dt.get("submission_deadline")),
                "opening_date": _as_str(dt.get("opening_date")),
                "bid_validity": _as_str(dt.get("bid_validity")),
                "delivery_deadlines": _as_str(dt.get("delivery_deadlines")),
                "other_key_dates": other_dates,
            },
            "evaluation_selection_process": {
                "bid_type": _as_str(ev.get("bid_type") or ev.get("two_packet_bid")),
                "technical_evaluation": _as_str(ev.get("technical_evaluation")),
                "financial_evaluation": _as_str(ev.get("financial_evaluation")),
                "total_value_wise_evaluation": _as_str(ev.get("total_value_wise_evaluation")),
                "reverse_auction": _as_str(ev.get("reverse_auction")),
            },
            "purchase_preferences": {
                "mse_preference": _as_str(pp.get("mse_preference")),
                "mii_preference": _as_str(pp.get("mii_preference")),
                "l1_plus_15_rule": _as_str(pp.get("l1_plus_15_rule")),
                "quantity_split_25_percent": _as_str(pp.get("quantity_split_25_percent")),
                "applicable_conditions": _as_str(pp.get("applicable_conditions")),
            },
            "delivery_consignee_details": {
                "delivery_address": _as_str(dc.get("delivery_address")),
                "consignees": consignees,
                "total_quantity": _as_str(dc.get("total_quantity")),
                "delivery_period": _as_str(dc.get("delivery_period")),
            },
            "buyer_added_atc": {
                "buyer_added_clauses": _as_str_list(atc.get("buyer_added_clauses")),
                "payment_conditions": _as_str(atc.get("payment_conditions")),
                "document_rejection_conditions": _as_str(atc.get("document_rejection_conditions")),
            },
            "legal_compliance_conditions": {
                "arbitration": _as_str(lc.get("arbitration")),
                "mediation": _as_str(lc.get("mediation")),
                "labour_laws": _as_str(lc.get("labour_laws")),
                "gem_gtc": _as_str(lc.get("gem_gtc")),
                "land_border_restrictions": _as_str(lc.get("land_border_restrictions")),
            },
            "risk_analysis": {
                "missing_specifications": _as_str(rk.get("missing_specifications")),
                "disqualification_risks": _as_str(rk.get("disqualification_risks")),
                "document_gaps": _as_str(rk.get("document_gaps")),
                "delivery_risks": _as_str(rk.get("delivery_risks")),
                "commercial_risks": _as_str(rk.get("commercial_risks")),
            },
            "bidder_recommendations": {
                "eligibility_assessment": _as_str(br.get("eligibility_assessment")),
                "participation_suitability": _as_str(br.get("participation_suitability")),
                "action_points": _as_str_list(br.get("action_points")),
            },
            "original_document_references": doc_refs,
        }

    return normalized


def ollama_generate(prompt: str, json_mode: bool = False, temperature: float = 0.1) -> str:
    """Call local Ollama /api/chat endpoint and return the assistant message content."""
    payload_dict: dict[str, Any] = {
        "model": OLLAMA_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {
            "temperature": temperature,
            "num_ctx": OLLAMA_NUM_CTX,
            "num_predict": OLLAMA_NUM_PREDICT,
        },
    }
    if json_mode:
        payload_dict["format"] = "json"

    payload = json.dumps(payload_dict).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_BASE_URL}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        parsed_url = urllib.parse.urlparse(OLLAMA_BASE_URL)
        if parsed_url.hostname in ("localhost", "127.0.0.1", "::1"):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            resp_ctx = opener.open(req, timeout=OLLAMA_TIMEOUT)
        else:
            resp_ctx = urllib.request.urlopen(req, timeout=OLLAMA_TIMEOUT)
        with resp_ctx as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = (data.get("message") or {}).get("content") or data.get("response") or ""
        if not content.strip():
            raise RuntimeError(f"Ollama returned an empty response for model '{OLLAMA_MODEL}'.")
        return content
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        if e.code == 404:
            raise HTTPException(
                status_code=502,
                detail=f"Ollama model '{OLLAMA_MODEL}' not found. Run: ollama pull {OLLAMA_MODEL}",
            ) from e
        raise HTTPException(
            status_code=502,
            detail=f"Ollama HTTP {e.code} {e.reason}: {err_body}",
        ) from e
    except urllib.error.URLError as e:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Could not connect to Ollama at {OLLAMA_BASE_URL} ({e.reason}). "
                "Make sure Ollama is running (e.g. `ollama serve`)."
            ),
        ) from e


def _split_pipe_list(val: str) -> list[str]:
    if not val or val.strip().lower() in ("not specified in document", "not specified", "n/a", "none"):
        return []
    return [x.strip() for x in val.split("|") if x.strip() and x.strip().lower() not in ("not specified in document", "n/a")]


def parse_kv_analysis_text(text: str, log: bool = True) -> dict[str, Any]:
    """Parse flat KEY: value LLM output into the 15-section BidAlert dictionary."""
    kv: dict[str, str] = {}
    current_key: Optional[str] = None

    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("```"):
            continue
        cleaned = re.sub(r"^[-*•\s]+", "", line).replace("**", "")
        m = re.match(r"^([A-Z][A-Z0-9_]{1,30})\s*:\s*(.*)$", cleaned)
        if m:
            current_key = m.group(1).upper()
            kv[current_key] = m.group(2).strip()
        elif current_key:
            kv[current_key] = f"{kv[current_key]} {cleaned}".strip()

    aliases = {
        "BID_NUMBER": "TENDER_ID",
        "BID_NO": "TENDER_ID",
        "TENDER_NO": "TENDER_ID",
        "ORGANISATION": "AUTHORITY",
        "ORGANIZATION": "AUTHORITY",
        "ISSUING_AUTHORITY": "AUTHORITY",
        "EMD_AMOUNT": "EMD",
        "DELIVERY": "DELIVERY_PERIOD",
        "DELIVERY_DAYS": "DELIVERY_PERIOD",
        "SUBMISSION_DEADLINE": "DEADLINE",
        "OPENING_DATE": "OPEN_DATE",
    }
    for alias, target in aliases.items():
        if alias in kv and not kv.get(target):
            kv[target] = kv[alias]

    def g(key: str, default: str = "Not Specified in Document") -> str:
        val = (kv.get(key) or "").strip()
        if not val or (val.startswith("[") and val.endswith("]")):
            return default
        return val

    if log:
        print(f"Ollama KV matched {len(kv)} keys: {list(kv.keys())[:10]}", flush=True)
        if not kv:
            print(f"Ollama raw output (no keys matched): {(text or '')[:300]}", flush=True)

    items = []
    for item_str in _split_pipe_list(kv.get("ITEMS", "")):
        parts = [p.strip() for p in item_str.split(" - ", 2)]
        items.append({
            "item_name": parts[0],
            "quantity": parts[1] if len(parts) > 1 else g("QUANTITY"),
            "specifications": parts[2] if len(parts) > 2 else item_str,
            "standards": g("STANDARDS"),
        })

    docs = [
        {"document": d, "status": "Mandatory", "purpose": "Required per tender"}
        for d in _split_pipe_list(kv.get("DOCS", ""))
    ]

    refs = []
    for ref_str in _split_pipe_list(kv.get("REFERENCES", "")):
        m_page = re.match(r"^(Page\s*\d+)\s*[:\-]\s*(.+)$", ref_str, flags=re.IGNORECASE)
        if m_page:
            refs.append({"detail": m_page.group(2).strip(), "page_number": m_page.group(1).strip(), "source_section": "Tender Document"})
        else:
            refs.append({"detail": ref_str, "page_number": "Not Specified", "source_section": "Tender Document"})

    consignees = []
    addr = g("DELIVERY_ADDR")
    if addr != "Not Specified in Document":
        consignees.append({
            "consignee": addr,
            "address": addr,
            "quantity": g("QUANTITY"),
            "delivery_period": g("DELIVERY_PERIOD"),
        })

    return {
        "executive_summary": {
            "overview": g("OVERVIEW"),
            "issuing_authority": g("AUTHORITY"),
            "project_name": g("PROJECT"),
            "location": g("LOCATION"),
            "scope": g("SCOPE"),
            "important_highlights": _split_pipe_list(kv.get("HIGHLIGHTS", "")),
        },
        "basic_tender_information": {
            "tender_id": g("TENDER_ID"),
            "publishing_date": g("PUB_DATE"),
            "bid_validity": g("VALIDITY"),
            "submission_deadline": g("DEADLINE"),
            "opening_date": g("OPEN_DATE"),
            "quantity": g("QUANTITY"),
            "category": g("CATEGORY"),
            "submission_method": g("SUBMISSION"),
            "contact_details": g("CONTACT"),
        },
        "technical_specifications": {
            "item_wise_specifications": items,
            "required_standards": g("STANDARDS"),
            "make_model_restrictions": g("BRANDS"),
            "compatibility": "Not Specified in Document",
            "technical_compliance": g("TECH_COMPLIANCE"),
            "downloadable_specification_references": "Not Specified in Document",
        },
        "financial_information": {
            "emd": g("EMD"),
            "epbg": g("EPBG"),
            "estimated_value": g("EST_VALUE"),
            "tender_fee": g("TENDER_FEE"),
            "payment_terms": g("PAYMENT"),
            "financial_documents": _split_pipe_list(kv.get("FIN_DOCS", "")),
            "other_financial_conditions": g("FIN_OTHER"),
        },
        "eligibility_criteria": {
            "experience_requirements": g("EXPERIENCE"),
            "turnover_requirements": g("TURNOVER"),
            "mse_relaxation": g("MSE_RELAX"),
            "startup_relaxation": g("STARTUP_RELAX"),
            "oem_requirements": g("OEM_REQ"),
            "applicable_restrictions": g("RESTRICTIONS"),
        },
        "required_documents_checklist": docs,
        "important_dates_timeline": {
            "bid_publication": g("PUB_DATE"),
            "pre_bid_meeting": g("PRE_BID"),
            "submission_deadline": g("DEADLINE"),
            "opening_date": g("OPEN_DATE"),
            "bid_validity": g("VALIDITY"),
            "delivery_deadlines": g("DELIVERY_PERIOD"),
            "other_key_dates": [],
        },
        "evaluation_selection_process": {
            "bid_type": g("BID_TYPE"),
            "technical_evaluation": g("EVALUATION"),
            "financial_evaluation": g("EVALUATION"),
            "total_value_wise_evaluation": g("EVALUATION"),
            "reverse_auction": g("REVERSE_AUCTION"),
        },
        "purchase_preferences": {
            "mse_preference": g("MSE_PREF"),
            "mii_preference": g("MII_PREF"),
            "l1_plus_15_rule": g("MSE_PREF"),
            "quantity_split_25_percent": g("MSE_PREF"),
            "applicable_conditions": "Not Specified in Document",
        },
        "delivery_consignee_details": {
            "delivery_address": addr,
            "consignees": consignees,
            "total_quantity": g("QUANTITY"),
            "delivery_period": g("DELIVERY_PERIOD"),
        },
        "buyer_added_atc": {
            "buyer_added_clauses": _split_pipe_list(kv.get("ATC_CLAUSES", "")),
            "payment_conditions": g("PAYMENT"),
            "document_rejection_conditions": g("REJECTION_TERMS"),
        },
        "legal_compliance_conditions": {
            "arbitration": g("LEGAL"),
            "mediation": "Not Specified in Document",
            "labour_laws": g("LEGAL"),
            "gem_gtc": g("LEGAL"),
            "land_border_restrictions": g("LEGAL"),
        },
        "risk_analysis": {
            "missing_specifications": g("RISKS"),
            "disqualification_risks": g("REJECTION_TERMS") if kv.get("REJECTION_TERMS") else g("RISKS"),
            "document_gaps": g("RISKS"),
            "delivery_risks": g("RISKS"),
            "commercial_risks": g("RISKS"),
        },
        "bidder_recommendations": {
            "eligibility_assessment": f"Experience: {g('EXPERIENCE')} | Turnover: {g('TURNOVER')}",
            "participation_suitability": g("SUITABILITY"),
            "action_points": _split_pipe_list(kv.get("ACTION_POINTS", "")),
        },
        "original_document_references": refs,
    }


def ollama_generate_stream(prompt: str, temperature: float = 0.1):
    """Stream text chunks from local Ollama /api/chat endpoint."""
    payload_dict: dict[str, Any] = {
        "model": OLLAMA_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "options": {
            "temperature": temperature,
            "num_ctx": OLLAMA_NUM_CTX,
            "num_predict": OLLAMA_NUM_PREDICT,
        },
    }
    payload = json.dumps(payload_dict).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_BASE_URL}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        parsed_url = urllib.parse.urlparse(OLLAMA_BASE_URL)
        if parsed_url.hostname in ("localhost", "127.0.0.1", "::1"):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            resp_ctx = opener.open(req, timeout=OLLAMA_TIMEOUT)
        else:
            resp_ctx = urllib.request.urlopen(req, timeout=OLLAMA_TIMEOUT)
        with resp_ctx as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if not line:
                    continue
                chunk_obj = json.loads(line)
                piece = (chunk_obj.get("message") or {}).get("content") or chunk_obj.get("response") or ""
                if piece:
                    yield piece
                if chunk_obj.get("done"):
                    break
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        if e.code == 404:
            raise RuntimeError(f"Ollama model '{OLLAMA_MODEL}' not found. Run: ollama pull {OLLAMA_MODEL}") from e
        raise RuntimeError(f"Ollama HTTP {e.code} {e.reason}: {err_body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"Could not connect to Ollama at {OLLAMA_BASE_URL} ({e.reason}). Make sure Ollama is running."
        ) from e


def _extract_first_match(text: str, patterns: list[str]) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE | re.MULTILINE)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" :-\t")
            if val and val.lower() not in ("not specified", "n/a", "none", "-"):
                return val[:250]
    return None


def apply_regex_fallbacks(report: dict[str, Any], source_text: str) -> dict[str, Any]:
    """Fill any missing fields using deterministic regex patterns for GeM/CPP/eProcurement tenders."""
    if not source_text:
        return report

    def is_missing(val: Any) -> bool:
        return not val or str(val).strip().lower() in ("not specified in document", "not specified", "n/a", "")

    es = report["executive_summary"]
    bt = report["basic_tender_information"]
    fi = report["financial_information"]
    el = report["eligibility_criteria"]
    dt = report["important_dates_timeline"]
    ev = report["evaluation_selection_process"]
    pp = report["purchase_preferences"]
    dc = report["delivery_consignee_details"]
    lc = report["legal_compliance_conditions"]

    if is_missing(bt["tender_id"]):
        bt["tender_id"] = _extract_first_match(source_text, [
            r"(?:Bid\s*Number|Tender\s*(?:Ref(?:erence)?\s*(?:No|Number)?|ID))\s*[:\n\s]+([A-Z0-9/\-_]+)",
            r"(GEM/\d{4}/[A-Z]/\d+)",
        ]) or bt["tender_id"]

    if is_missing(es["issuing_authority"]):
        es["issuing_authority"] = _extract_first_match(source_text, [
            r"(?:Organisation\s*Name|Organization\s*Name|Issuing\s*Authority|Buyer\s*Organisation)\s*[:\s]+([^\n]+)",
            r"(?:Ministry/State\s*Name)\s*[:\s]+([^\n]+)",
            r"(?:Department\s*Name)\s*[:\s]+([^\n]+)",
        ]) or es["issuing_authority"]

    if is_missing(bt["publishing_date"]):
        bt["publishing_date"] = _extract_first_match(source_text, [
            r"(?:Dated|Publish(?:ing|ed)\s*Date)\s*[:\s]+(\d{2}-\d{2}-\d{4}[^\n]*)",
        ]) or bt["publishing_date"]
    if is_missing(dt["bid_publication"]) and not is_missing(bt["publishing_date"]):
        dt["bid_publication"] = bt["publishing_date"]

    if is_missing(bt["submission_deadline"]):
        bt["submission_deadline"] = _extract_first_match(source_text, [
            r"(?:Bid\s*End\s*Date/Time|Submission\s*(?:Deadline|End\s*Date))\s*[:\n\s]+(\d{2}-\d{2}-\d{4}[^\n]*)",
        ]) or bt["submission_deadline"]
    if is_missing(dt["submission_deadline"]) and not is_missing(bt["submission_deadline"]):
        dt["submission_deadline"] = bt["submission_deadline"]

    if is_missing(bt["opening_date"]):
        bt["opening_date"] = _extract_first_match(source_text, [
            r"(?:Bid\s*Opening\s*Date/Time|Opening\s*Date)\s*[:\n\s]+(\d{2}-\d{2}-\d{4}[^\n]*)",
        ]) or bt["opening_date"]
    if is_missing(dt["opening_date"]) and not is_missing(bt["opening_date"]):
        dt["opening_date"] = bt["opening_date"]

    if is_missing(bt["bid_validity"]):
        bt["bid_validity"] = _extract_first_match(source_text, [
            r"(?:Bid\s*Offer\s*Validity(?:\s*\([^)]*\))?|Bid\s*Validity)\s*[:\n\s]+([^\n]+)",
        ]) or bt["bid_validity"]
    if is_missing(dt["bid_validity"]) and not is_missing(bt["bid_validity"]):
        dt["bid_validity"] = bt["bid_validity"]

    if is_missing(bt["quantity"]):
        bt["quantity"] = _extract_first_match(source_text, [
            r"Total\s*Quantity\s*[:\s]+([^\n]+)",
        ]) or bt["quantity"]
    if is_missing(dc["total_quantity"]) and not is_missing(bt["quantity"]):
        dc["total_quantity"] = bt["quantity"]

    if is_missing(bt["category"]):
        bt["category"] = _extract_first_match(source_text, [
            r"Item\s*Category\s*[:\s]+([^\n]+)",
        ]) or bt["category"]
    if is_missing(es["project_name"]) and not is_missing(bt["category"]):
        es["project_name"] = bt["category"]

    if is_missing(bt["submission_method"]) and re.search(r"GeM|Government\s*e[\s\-]*Marketplace", source_text, re.IGNORECASE):
        bt["submission_method"] = "Online via GeM (Government e-Marketplace)"

    if is_missing(bt["contact_details"]):
        emails = sorted(set(re.findall(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", source_text)))
        if emails:
            bt["contact_details"] = ", ".join(emails[:4])

    if is_missing(fi["emd"]):
        fi["emd"] = _extract_first_match(source_text, [
            r"EMD\s*Detail[\s\S]{0,120}?Required\s*[:\s]+(Yes|No|Exempted[^\n]*)",
            r"(?:EMD\s*Amount|Earnest\s*Money\s*Deposit)\s*[:\s]+([^\n]+)",
        ]) or fi["emd"]

    if is_missing(fi["epbg"]):
        fi["epbg"] = _extract_first_match(source_text, [
            r"ePBG\s*Detail[\s\S]{0,120}?Required\s*[:\s]+(Yes|No|Exempted[^\n]*)",
            r"(?:ePBG\s*Percentage(?:\(%\))?|Performance\s*Security)\s*[:\s]+([^\n]+)",
        ]) or fi["epbg"]

    if is_missing(fi["estimated_value"]):
        est_match = _extract_first_match(source_text, [
            r"(?:Estimated\s*(?:Bid\s*)?Value)\s*[:\s]+([\d,]+(?:\.\d+)?(?:\s*(?:INR|Rs|Lakh|Crore|%|/-))?)",
        ])
        if est_match and "indicated above" not in est_match.lower():
            fi["estimated_value"] = est_match

    if is_missing(fi["payment_terms"]):
        fi["payment_terms"] = _extract_first_match(source_text, [
            r"Payment\s*Timelines\s*\n([^\n]+(?:\n[^\n]+){0,2})",
            r"PAYMENT\s*TERMS\s*:\s*([^\n]+(?:\n[^\n]+){0,2})",
        ]) or fi["payment_terms"]

    if is_missing(el["turnover_requirements"]):
        el["turnover_requirements"] = _extract_first_match(source_text, [
            r"Minimum\s*Average\s*Annual\s*Turnover[^\n:]*[:\s]+([^\n]+)",
        ]) or el["turnover_requirements"]

    if is_missing(el["experience_requirements"]):
        el["experience_requirements"] = _extract_first_match(source_text, [
            r"Years\s*of\s*Past\s*Experience[^\n:]*[:\s]+([^\n]+)",
        ]) or el["experience_requirements"]

    if is_missing(el["mse_relaxation"]):
        el["mse_relaxation"] = _extract_first_match(source_text, [
            r"MSE\s*Relaxation\s*for\s*Years\s*of\s*Experience\s*and\s*Turnover\s*[:\n\s]+(Yes|No[^\n]*)",
            r"MSE\s*Exemption\s*for\s*Years\s*of\s*Experience\s*and\s*Turnover\s*[:\n\s]+(Yes|No[^\n]*)",
        ]) or el["mse_relaxation"]

    if is_missing(el["startup_relaxation"]):
        el["startup_relaxation"] = _extract_first_match(source_text, [
            r"Startup\s*Relaxation\s*for\s*Years\s*of\s*Experience\s*and\s*Turnover\s*[:\n\s]+(Yes|No[^\n]*)",
            r"Startup\s*Exemption\s*for\s*Years\s*of\s*Experience\s*and\s*Turnover\s*[:\n\s]+(Yes|No[^\n]*)",
        ]) or el["startup_relaxation"]

    if is_missing(ev["bid_type"]):
        ev["bid_type"] = _extract_first_match(source_text, [
            r"Type\s*of\s*Bid\s*[:\s]+([^\n]+)",
        ]) or ev["bid_type"]

    if is_missing(ev["total_value_wise_evaluation"]):
        ev["total_value_wise_evaluation"] = _extract_first_match(source_text, [
            r"Evaluation\s*Method\s*[:\s]+([^\n]+)",
        ]) or ev["total_value_wise_evaluation"]

    if is_missing(ev["reverse_auction"]):
        ev["reverse_auction"] = _extract_first_match(source_text, [
            r"Bid\s*to\s*RA\s*enabled\s*[:\s]+(Yes|No[^\n]*)",
        ]) or ev["reverse_auction"]

    if is_missing(pp["mii_preference"]):
        pp["mii_preference"] = _extract_first_match(source_text, [
            r"MII\s*Purchase\s*Preference\s*[:\s]+(Yes|No[^\n]*)",
        ]) or pp["mii_preference"]

    if is_missing(pp["mse_preference"]):
        pp["mse_preference"] = _extract_first_match(source_text, [
            r"MSE\s*Purchase\s*Preference\s*[:\s]+(Yes|No[^\n]*)",
        ]) or pp["mse_preference"]

    if is_missing(lc["arbitration"]):
        lc["arbitration"] = _extract_first_match(source_text, [
            r"Arbitration\s*Clause\s*[:\s]+(Yes|No[^\n]*)",
        ]) or lc["arbitration"]

    if is_missing(lc["mediation"]):
        lc["mediation"] = _extract_first_match(source_text, [
            r"Mediation\s*Clause\s*[:\s]+(Yes|No[^\n]*)",
        ]) or lc["mediation"]

    if is_missing(dc["delivery_period"]):
        dc["delivery_period"] = _extract_first_match(source_text, [
            r"Delivery\s*Period\s*[:\s]+([^\n]+)",
            r"Delivery\s*Days\s*\n[^\n]*\s(\d+)\s*$",
        ]) or dc["delivery_period"]
    if is_missing(dt["delivery_deadlines"]) and not is_missing(dc["delivery_period"]):
        dt["delivery_deadlines"] = dc["delivery_period"]

    extract_deterministic_boq_atc_checklist(report, source_text)
    return report


def extract_deterministic_boq_atc_checklist(report: dict[str, Any], source_text: str) -> None:
    """Deterministically extract BOQ items, key Buyer ATC clauses, and common required documents."""
    bt = report["basic_tender_information"]
    ts = report["technical_specifications"]
    dc = report["delivery_consignee_details"]
    atc = report["buyer_added_atc"]

    def is_missing(val: Any) -> bool:
        return not val or str(val).strip().lower() in ("not specified in document", "not specified", "n/a", "none", "")

    # 1. BOQ / Item-wise specifications & Consignee fallback
    items = ts.get("item_wise_specifications") or []
    if not isinstance(items, list):
        items = []

    if not items:
        consignee_rows = re.findall(
            r"(?m)^\s*(\d{1,3})\s+([A-Za-z][A-Za-z0-9\s,.\-/()]{3,60}?)\s+(\d+(?:\.\d+)?)\s+(\d{1,4})\s*$",
            source_text,
        )
        if consignee_rows and not dc.get("consignees"):
            dc["consignees"] = [
                {"consignee": row[1].strip(), "quantity": row[2].strip(), "delivery_days": row[3].strip()}
                for row in consignee_rows[:20]
            ]

        raw_cat = bt.get("category") or report.get("executive_summary", {}).get("project_name")
        if not is_missing(raw_cat):
            parts = [p.strip() for p in re.split(r"[,;]", str(raw_cat)) if p.strip()]
            qty_default = bt.get("quantity") if len(parts) == 1 and not is_missing(bt.get("quantity")) else "-"
            items = [{"item_name": p, "quantity": qty_default} for p in parts[:15]]
            ts["item_wise_specifications"] = items

    # 2. Key Custom Buyer ATC Clauses
    existing_clauses = atc.get("buyer_added_clauses") or []
    if not isinstance(existing_clauses, list):
        existing_clauses = [str(existing_clauses)]
    clauses_lower = {str(c).strip().lower() for c in existing_clauses if str(c).strip()}

    atc_patterns = [
        (r"OPTION\s+CLAUSE", "Option Clause: Buyer reserves the right to increase/decrease ordered quantity (typically +/- 25%)."),
        (r"with\s*in\s*24\s*hours", "24-Hour Mobilization SLA: Asset/service must be positioned within 24 hours of order."),
        (r"same\s+IP\s*(?:address)?", "Same IP Restriction: Bids submitted from the same IP address are liable for rejection."),
        (r"non[\s\-]*judicial\s*stamp\s*paper", "Non-Judicial Stamp Paper: Declarations/affidavits must be executed on non-judicial stamp paper."),
        (r"10\s*(?::?00)?\s*am\s*to\s*4\s*(?::?00)?\s*pm", "Delivery/Service Window: Restricted to 10:00 AM to 4:00 PM on working days."),
        (r"Courts?\s+(?:at|of)\s+[A-Za-z]+|Jurisdiction\s*[:\-]\s*[^\n]+", "Jurisdiction Clause: Disputes subject to buyer-specified local court jurisdiction."),
        (r"signature\s+and\s+seal\s+on\s+each\s+page|sign(?:ed)?\s*(?:&|and)\s*seal(?:ed)?\s+every\s+page", "Sign & Seal Every Page: All pages of bid/specification documents must be signed and stamped."),
        (r"Buyer['’]s\s*Lab\s*will\s*be\s*the\s*Sole\s*Criteria", "Buyer Lab Sole Criteria: Buyer lab test results govern final material acceptance."),
        (r"Liquidated\s+Damages|\bLD\s+clause\b", "Liquidated Damages: Delay penalties apply per contract schedule."),
    ]
    for pattern, summary in atc_patterns:
        if re.search(pattern, source_text, re.IGNORECASE):
            if summary.lower() not in clauses_lower and not any(summary.split(":")[0].lower() in c for c in clauses_lower):
                existing_clauses.append(summary)
                clauses_lower.add(summary.lower())
    atc["buyer_added_clauses"] = existing_clauses

    if is_missing(atc.get("document_rejection_conditions")):
        rejection_hits = []
        if re.search(r"signature\s+and\s+seal\s+on\s+each\s+page|sign(?:ed)?\s*(?:&|and)\s*seal(?:ed)?\s+every\s+page", source_text, re.IGNORECASE):
            rejection_hits.append("Unsigned/unsealed pages")
        if re.search(r"same\s+IP\s*(?:address)?", source_text, re.IGNORECASE):
            rejection_hits.append("Same IP bid submission")
        if rejection_hits:
            atc["document_rejection_conditions"] = "; ".join(rejection_hits)

    # 3. Common Required Document Checklist
    checklist = report.get("required_documents_checklist") or []
    if not isinstance(checklist, list):
        checklist = []
    seen_docs = {
        str(d.get("document")).strip().lower()
        for d in checklist
        if isinstance(d, dict) and d.get("document")
    }

    doc_patterns = [
        (r"\bPAN\b|\bPAN\s+Card\b", "PAN Card", "Tax identity verification"),
        (r"\bGSTIN\b|\bGST\s+(?:Registration|Certificate)\b", "GSTIN / GST Certificate", "Tax registration compliance"),
        (r"Cancelled\s+Cheque", "Cancelled Cheque", "Bank account verification for payment"),
        (r"EFT\s+Mandate", "EFT Mandate", "Electronic funds transfer authorization"),
        (r"OEM\s+Authori[sz]ation|\bMAF\b", "OEM Authorization (MAF)", "Manufacturer authorization for bid"),
        (r"ISO\s*9001", "ISO 9001 Certificate", "Quality management system compliance"),
        (r"Make\s+in\s+India\s+(?:Certificate|Declaration)|Local\s+Content\s+(?:Certificate|Declaration)", "Make in India (MII) Declaration", "Local content preference eligibility"),
        (r"MSME\s+(?:Certificate|Registration)|Udyam\s+(?:Certificate|Registration)", "MSME / Udyam Certificate", "MSE relaxation & preference claim"),
        (r"Non[\s\-]*Blacklisting", "Non-Blacklisting Declaration", "Bidder eligibility & debarment status"),
        (r"Product\s+Data\s*Sheet|Technical\s+Brochure|Catalogue", "Product Data Sheet / Brochure", "Technical specification verification"),
        (r"Audited\s+(?:Financial\s+Statements|Balance\s+Sheet)", "Audited Financial Statements", "Financial standing verification"),
        (r"Turnover\s+Certificate|CA\s+Certificate", "Turnover / CA Certificate", "Annual turnover eligibility proof"),
        (r"Bid\s+Security\s+Declaration", "Bid Security Declaration", "EMD exemption / bid commitment"),
        (r"Material\s+Test\s+Certificate", "Material Test Certificate", "Lab quality & material compliance"),
    ]
    for pattern, doc_name, purpose in doc_patterns:
        if re.search(pattern, source_text, re.IGNORECASE):
            if doc_name.lower() not in seen_docs and not any(doc_name.split()[0].lower() in s for s in seen_docs):
                checklist.append({"document": doc_name, "status": "Mandatory", "purpose": purpose})
                seen_docs.add(doc_name.lower())
    report["required_documents_checklist"] = checklist


def preprocess_tender_text(text: str, max_chars: int = OLLAMA_MAX_TEXT_CHARS) -> str:
    """Strip GeM boilerplate (GeMARPTS, Disclaimers 1-14, Labour Codes, repeated View File blocks) and keep Head + ATC Tail."""
    if not text:
        return ""
    cleaned = text
    # Strip GeMARPTS search dump block
    cleaned = re.sub(
        r"GeMARPTS[\s\S]{0,6000}?(?=(?:Relevant\s*Categories|BOQ\s*Title|MSE\s*Relaxation|Bid\s*Details))",
        "\n",
        cleaned,
        flags=re.IGNORECASE,
    )
    # Strip GeM 14-point Disclaimer & Four Labour Codes boilerplate
    cleaned = re.sub(
        r"(?:अस्वीकरण/|Disclaimer\s*\nThe Additional Terms and Conditions[\s\S]*?)(?=---\s*(?:धन्यवाद/)?Thank You\s*---|$)",
        "\n[Standard GeM Disclaimer & Labour Codes boilerplate omitted]\n",
        cleaned,
        flags=re.IGNORECASE,
    )
    # Collapse repeated View File / Advisory boilerplate
    cleaned = re.sub(r"Specification Document\s+View File\s*\n?", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"BOQ Detail Document\s+View File\s*\n?", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"Advisory-Please refer attached BOQ document[^\n]*\n?", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    if len(cleaned) <= max_chars:
        return cleaned
    # Keep Head (Pages 1-4) + Tail (Buyer Added ATC pages) so tail traps are never amputated
    head_len = int(max_chars * 0.55)
    tail_len = max_chars - head_len - 40
    return cleaned[:head_len] + "\n\n[...middle repetitive tables omitted...]\n\n" + cleaned[-tail_len:]


def detect_contradictions_and_traps(source_text: str) -> list[dict[str, str]]:
    """Scan full tender text for Page 2 vs ATC contradictions and high-risk disqualification traps."""
    alerts: list[dict[str, str]] = []
    if not source_text:
        return alerts

    epbg_no = bool(re.search(r"ePBG\s*Detail[\s\S]{0,80}?Required\s*[:\s]+No", source_text, re.IGNORECASE))
    atc_pbg = re.search(r"(?:Performance\s*(?:Bank\s*)?Guarantee|PBG)[^\n.]{0,120}?(\d+(?:\.\d+)?\s*%[^\n.]{0,100})", source_text, re.IGNORECASE)
    if epbg_no and atc_pbg:
        alerts.append({
            "level": "danger",
            "title": "Hidden PBG Override (Page 2 ePBG: No vs. ATC)",
            "text": f"Portal summary lists ePBG as No, but Buyer ATC requires: {atc_pbg.group(0).strip()}",
            "page": "Header vs ATC",
        })

    if re.search(r"same\s*I\.?P\.?\s*address", source_text, re.IGNORECASE):
        alerts.append({
            "level": "danger",
            "title": "Same IP Address = Rejection & Action",
            "text": "Multiple bids from the same IP address will be rejected with punitive action.",
            "page": "Buyer ATC",
        })

    if re.search(r"signature\s+and\s+seal\s+on\s+each\s+page|sign(?:ed)?\s*(?:&|and)\s*seal(?:ed)?\s+every\s+page", source_text, re.IGNORECASE):
        alerts.append({
            "level": "danger",
            "title": "Sign & Seal Every Page of Deliverables",
            "text": "All pages of the specification/deliverables list must carry signature and seal or face rejection.",
            "page": "Buyer ATC",
        })

    if re.search(r"nonjudicial\s*stamp\s*paper|non[\s\-]*judicial\s*stamp\s*paper", source_text, re.IGNORECASE):
        alerts.append({
            "level": "danger",
            "title": "Non-Judicial Stamp Paper Required",
            "text": "Non-blacklisting declaration must be executed on appropriate non-judicial stamp paper.",
            "page": "Buyer ATC",
        })

    if re.search(r"with\s*in\s*24\s*hours", source_text, re.IGNORECASE):
        alerts.append({
            "level": "danger",
            "title": "24-Hour Mobilization SLA",
            "text": "Asset/trailer must be positioned within 24 hours of placing the order.",
            "page": "Buyer ATC",
        })

    if re.search(r"Traders\s+are\s+excluded", source_text, re.IGNORECASE) and re.search(r"MSE\s*Purchase\s*Preference\s*[:\s]+Yes", source_text, re.IGNORECASE):
        alerts.append({
            "level": "warn",
            "title": "Trader Exclusion on MSE Purchase Preference",
            "text": "MSE L1+15% purchase preference applies to OEMs/manufacturers only; traders and resellers are excluded.",
            "page": "MSE Clause",
        })

    if re.search(r"Buyer['’]s\s*Lab\s*will\s*be\s*the\s*Sole\s*Criteria", source_text, re.IGNORECASE):
        alerts.append({
            "level": "warn",
            "title": "Buyer Lab Sole Acceptance Criteria",
            "text": "Material Test Certificate required; Buyer lab test results are sole criteria for acceptance.",
            "page": "Buyer ATC",
        })

    if re.search(r"Bid\s*to\s*RA\s*enabled\s*[:\s]+Yes", source_text, re.IGNORECASE):
        h1_rule = _extract_first_match(source_text, [r"RA\s*Qualification\s*Rule\s*[:\s]+([^\n]+)"]) or "H1 Elimination"
        alerts.append({
            "level": "warn",
            "title": f"Reverse Auction Enabled ({h1_rule})",
            "text": "Initial financial quote must survive Round-1 elimination to participate in Reverse Auction.",
            "page": "Bid Details",
        })

    return alerts


def build_8section_payload(report: dict[str, Any], source_text: str) -> list[dict[str, Any]]:
    """Transform normalized 15-section data + deterministic scans into the clean 8-section UI payload."""
    def ok(val: Any) -> bool:
        if val is None:
            return False
        s = str(val).strip()
        return bool(s) and s.lower() not in ("not specified in document", "not specified", "n/a", "none")

    es = report.get("executive_summary", {})
    bt = report.get("basic_tender_information", {})
    ts = report.get("technical_specifications", {})
    fi = report.get("financial_information", {})
    el = report.get("eligibility_criteria", {})
    dt = report.get("important_dates_timeline", {})
    ev = report.get("evaluation_selection_process", {})
    pp = report.get("purchase_preferences", {})
    dc = report.get("delivery_consignee_details", {})
    atc = report.get("buyer_added_atc", {})
    lc = report.get("legal_compliance_conditions", {})
    checklist = report.get("required_documents_checklist", [])

    def clean_rows(pairs: list[tuple[str, Any]]) -> list[dict[str, str]]:
        return [{"label": k, "value": str(v).strip()} for k, v in pairs if ok(v)]

    sections: list[dict[str, Any]] = []

    # 1. Go / No-Go Snapshot & Timeline
    s1_rows = clean_rows([
        ("Bid Number", bt.get("tender_id")),
        ("Issuing Authority", es.get("issuing_authority")),
        ("Project / Category", bt.get("category") or es.get("project_name")),
        ("Location", es.get("location")),
        ("Bid Mode & Evaluation", " | ".join([x for x in [ev.get("bid_type"), ev.get("total_value_wise_evaluation")] if ok(x)])),
        ("Publishing Date", bt.get("publishing_date")),
        ("Submission Deadline", bt.get("submission_deadline")),
        ("Opening Date", bt.get("opening_date")),
        ("Bid Validity", bt.get("bid_validity")),
        ("Contact Details", bt.get("contact_details")),
    ])
    if ok(es.get("overview")) or s1_rows:
        sections.append({
            "id": "sec-01",
            "title": "Go / No-Go Snapshot & Timeline",
            "overview": str(es.get("overview")).strip() if ok(es.get("overview")) else None,
            "rows": s1_rows,
            "bulletsTitle": "Key Highlights" if es.get("important_highlights") else None,
            "bullets": [str(x).strip() for x in (es.get("important_highlights") or []) if ok(x)],
        })

    # 2. Contradictions, Traps & Red Flags
    alerts = detect_contradictions_and_traps(source_text)
    if alerts:
        sections.append({
            "id": "sec-02",
            "title": "Contradictions, Traps & Red Flags",
            "alerts": alerts,
        })

    # 3. Unified Schedule / BOQ & Consignee Matrix
    items = ts.get("item_wise_specifications") or []
    consignees = dc.get("consignees") or []
    boq_rows: list[list[str]] = []
    for it in items:
        if isinstance(it, dict) and ok(it.get("item_name")):
            boq_rows.append([
                str(it.get("item_name")).strip(),
                str(it.get("quantity") or bt.get("quantity") or "-").strip(),
                str(dc.get("delivery_address") or es.get("location") or "-").strip(),
                str(dc.get("delivery_period") or dt.get("delivery_deadlines") or "-").strip(),
            ])
    if boq_rows:
        sections.append({
            "id": "sec-03",
            "title": "Unified Schedule / BOQ & Consignee Matrix",
            "tableHeaders": ["Item / Service", "Quantity", "Consignee / Location", "Delivery / SLA"],
            "tableRows": boq_rows,
        })
    else:
        s3_rows = clean_rows([
            ("Total Quantity", dc.get("total_quantity") or bt.get("quantity")),
            ("Delivery Address", dc.get("delivery_address")),
            ("Delivery Period", dc.get("delivery_period") or dt.get("delivery_deadlines")),
            ("Consignees", ", ".join([str(c.get("consignee") or c.get("address")) for c in consignees if isinstance(c, dict) and ok(c.get("consignee") or c.get("address"))])),
        ])
        if s3_rows:
            sections.append({
                "id": "sec-03",
                "title": "Unified Schedule / BOQ & Consignee Matrix",
                "rows": s3_rows,
            })

    # 4. Financials, EMD / PBG & Payment Terms
    s4_rows = clean_rows([
        ("EMD", fi.get("emd")),
        ("ePBG / Performance Security", fi.get("epbg")),
        ("Estimated Value", fi.get("estimated_value")),
        ("Tender Fee", fi.get("tender_fee")),
        ("Payment Terms", fi.get("payment_terms")),
        ("Other Financial Conditions", fi.get("other_financial_conditions")),
    ])
    if s4_rows:
        sections.append({
            "id": "sec-04",
            "title": "Financials, EMD / PBG & Payment Terms",
            "rows": s4_rows,
        })

    # 5. Eligibility, Relaxations & Purchase Preferences
    s5_rows = clean_rows([
        ("Experience Requirements", el.get("experience_requirements")),
        ("Turnover Requirements", el.get("turnover_requirements")),
        ("MSE Relaxation", el.get("mse_relaxation")),
        ("Startup Relaxation", el.get("startup_relaxation")),
        ("OEM Requirements", el.get("oem_requirements")),
        ("MSE Purchase Preference", pp.get("mse_preference")),
        ("MII Purchase Preference", pp.get("mii_preference")),
        ("Applicable Restrictions", el.get("applicable_restrictions")),
    ])
    if s5_rows:
        sections.append({
            "id": "sec-05",
            "title": "Eligibility, Relaxations & Purchase Preferences",
            "rows": s5_rows,
        })

    # 6. Evaluation, Reverse Auction & Technical Standards
    s6_rows = clean_rows([
        ("Bid Type", ev.get("bid_type")),
        ("Evaluation Method", ev.get("total_value_wise_evaluation") or ev.get("financial_evaluation")),
        ("Reverse Auction", ev.get("reverse_auction")),
        ("Required Standards", ts.get("required_standards")),
        ("Make / Model Restrictions", ts.get("make_model_restrictions")),
        ("Technical Compliance", ts.get("technical_compliance")),
        ("Arbitration / Mediation", " | ".join([x for x in [f"Arbitration: {lc.get('arbitration')}" if ok(lc.get("arbitration")) else "", f"Mediation: {lc.get('mediation')}" if ok(lc.get("mediation")) else ""] if x])),
    ])
    if s6_rows:
        sections.append({
            "id": "sec-06",
            "title": "Evaluation, Reverse Auction & Technical Standards",
            "rows": s6_rows,
        })

    # 7. Buyer-Added ATC (Custom Clauses Only)
    atc_bullets = [str(x).strip() for x in (atc.get("buyer_added_clauses") or []) if ok(x)]
    atc_rows = clean_rows([
        ("Payment Conditions", atc.get("payment_conditions")),
        ("Document Rejection Conditions", atc.get("document_rejection_conditions")),
    ])
    if atc_bullets or atc_rows:
        sections.append({
            "id": "sec-07",
            "title": "Buyer-Added ATC (Custom Clauses Only)",
            "rows": atc_rows,
            "bulletsTitle": "Custom ATC Clauses" if atc_bullets else None,
            "bullets": atc_bullets,
        })

    # 8. Submission Document Checklist
    doc_rows: list[list[str]] = []
    for d in checklist:
        if isinstance(d, dict) and ok(d.get("document")):
            doc_rows.append([
                str(d.get("document")).strip(),
                str(d.get("status") or "Mandatory").strip(),
                str(d.get("purpose") or "Required per tender").strip(),
            ])
    if doc_rows:
        sections.append({
            "id": "sec-08",
            "title": "Submission Document Checklist",
            "tableHeaders": ["Document / Certificate", "Requirement", "Notes / Purpose"],
            "tableRows": doc_rows,
        })

    return sections


def generate_structured_analysis(prompt_text: str) -> dict[str, Any]:
    """Run Ollama generation using flat KEY: value output and map to the 15-section payload."""
    response_text = ollama_generate(prompt_text, json_mode=False, temperature=0.1)
    parsed = parse_kv_analysis_text(response_text)
    print(f"Ollama KV parsed (len={len(response_text)})", flush=True)
    return normalize_analysis_data(parsed)


def analyze_with_ollama_text(text: str) -> dict[str, Any]:
    prompt = build_bidalert_analysis_prompt()
    safe_text = preprocess_tender_text(text, OLLAMA_MAX_TEXT_CHARS)
    report = generate_structured_analysis(f"TENDER DOCUMENT TEXT:\n{safe_text}\n\n{prompt}")
    report = apply_regex_fallbacks(report, text)
    report["sections"] = build_8section_payload(report, text)
    return report


# 4. API Routes
@app.post("/api/extract-text")
def extract_document_text(file: UploadFile = File(...)):
    """Convert an uploaded PDF or TXT file into page-numbered plain text."""
    safe_name = os.path.basename(file.filename or "document.pdf")
    ext = os.path.splitext(safe_name)[1] or ".pdf"
    temp_path = os.path.join(tempfile.gettempdir(), f"bidanalyzer_extract_{uuid.uuid4().hex}{ext}")
    try:
        with open(temp_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        content_text = extract_text_from_file_path(temp_path)
        if not content_text or len(content_text.strip()) <= 50:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Could not extract readable text from this document (it may be scanned or image-only). "
                    "Please upload a text-based PDF or .txt file."
                ),
            )
        return {
            "filename": safe_name,
            "char_count": len(content_text),
            "text": content_text,
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"Text Extraction Failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cleanup_files(temp_path)


@app.post("/api/analyze-text")
def analyze_raw_text(data: dict):
    """Analyze pre-extracted plain text using deterministic script engine (no LLM)."""
    text = (data.get("text") or "").strip()
    if len(text) <= 50:
        raise HTTPException(status_code=400, detail="Extracted text is empty or too short to analyze.")
    try:
        analysis_result = apply_regex_fallbacks(normalize_analysis_data({}), text)
        analysis_result["sections"] = build_8section_payload(analysis_result, text)
        analysis_result["_full_text_context"] = text
        return analysis_result
    except HTTPException:
        raise
    except Exception as e:
        print(f"Text Analysis Failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/analyze-text-stream")
def analyze_raw_text_stream(data: dict):
    """Stream partial 15-section report updates as Ollama generates each line."""
    text = (data.get("text") or "").strip()
    if len(text) <= 50:
        raise HTTPException(status_code=400, detail="Extracted text is empty or too short to analyze.")

    prompt = build_bidalert_analysis_prompt()
    safe_text = preprocess_tender_text(text, OLLAMA_MAX_TEXT_CHARS)
    full_prompt = f"TENDER DOCUMENT TEXT:\n{safe_text}\n\n{prompt}"

    key_to_stage = {
        "TENDER_ID": 1, "AUTHORITY": 1, "PROJECT": 1, "LOCATION": 1, "CATEGORY": 1,
        "PUB_DATE": 1, "DEADLINE": 1, "OPEN_DATE": 1, "VALIDITY": 1, "CONTACT": 1,
        "HIGHLIGHTS": 1, "OVERVIEW": 1,
        "QUANTITY": 3, "ITEMS": 3, "DELIVERY_ADDR": 3, "DELIVERY_PERIOD": 3,
        "EMD": 4, "EPBG": 4, "EST_VALUE": 4, "TENDER_FEE": 4, "PAYMENT": 4, "FIN_OTHER": 4,
        "EXPERIENCE": 5, "TURNOVER": 5, "MSE_RELAX": 5, "STARTUP_RELAX": 5,
        "OEM_REQ": 5, "MSE_PREF": 5, "MII_PREF": 5, "RESTRICTIONS": 5,
        "BID_TYPE": 6, "EVALUATION": 6, "REVERSE_AUCTION": 6, "STANDARDS": 6,
        "BRANDS": 6, "TECH_COMPLIANCE": 6, "LEGAL": 6,
        "ATC_CLAUSES": 7, "REJECTION_TERMS": 7,
        "DOCS": 8, "FIN_DOCS": 8,
    }
    stage_for_id = {f"sec-0{i}": i for i in range(1, 9)}

    def event_stream():
        try:
            final_report = apply_regex_fallbacks(normalize_analysis_data({}), text)
            final_sections = build_8section_payload(final_report, text)
            for sec in final_sections:
                yield json.dumps({"type": "section", "section": sec}, ensure_ascii=False) + "\n"

            final_report["sections"] = final_sections
            final_report["_full_text_context"] = text
            yield json.dumps({"type": "done", "data": final_report, "sections": final_sections}, ensure_ascii=False) + "\n"
        except Exception as e:
            print(f"Streaming Analysis Failed: {e}", flush=True)
            yield json.dumps({"type": "error", "detail": str(e)}, ensure_ascii=False) + "\n"

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@app.post("/api/analyze")
def analyze_document(
    file: UploadFile = File(...),
):
    print(f"Analyzing file: {file.filename}", flush=True)

    safe_name = os.path.basename(file.filename or "document.pdf")
    ext = os.path.splitext(safe_name)[1] or ".pdf"
    temp_path = os.path.join(tempfile.gettempdir(), f"bidanalyzer_{uuid.uuid4().hex}{ext}")

    try:
        with open(temp_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        content_text = extract_text_from_file_path(temp_path)
        if not content_text or len(content_text.strip()) <= 50:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Could not extract readable text from this document (it may be scanned or image-only). "
                    "Please upload a text-based PDF or .txt file."
                ),
            )

        analysis_result = apply_regex_fallbacks(normalize_analysis_data({}), content_text)
        analysis_result["sections"] = build_8section_payload(analysis_result, content_text)
        analysis_result["_full_text_context"] = content_text
        return analysis_result
    except HTTPException:
        raise
    except Exception as e:
        print(f"Analysis Failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        cleanup_files(temp_path)


def answer_question_deterministic(question: str, context_text: str) -> str:
    """Answer tender questions deterministically without any LLM."""
    q_lower = question.lower()
    stopwords = {
        "what", "is", "the", "are", "in", "this", "document", "tender", "bid", "for", "of",
        "to", "and", "or", "a", "an", "on", "with", "about", "can", "how", "when", "where",
        "who", "which", "does", "do", "any", "there", "tell", "me", "give", "show", "details",
    }
    tokens = [w for w in re.findall(r"[a-z0-9]{2,}", q_lower) if w not in stopwords]
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in context_text.splitlines() if len(ln.strip()) >= 12]
    scored = []
    for i, ln in enumerate(lines):
        ln_low = ln.lower()
        score = sum(3 if len(t) >= 5 else 2 for t in tokens if t in ln_low)
        if len(tokens) >= 2 and " ".join(tokens) in ln_low:
            score += 6
        if score > 0:
            snippet = " ".join(lines[i : min(len(lines), i + 2)])[:260]
            scored.append((score, snippet))
    scored.sort(key=lambda x: x[0], reverse=True)
    seen = set()
    excerpts = []
    for _, snip in scored:
        key = snip[:60].lower()
        if key not in seen:
            seen.add(key)
            excerpts.append(snip)
        if len(excerpts) >= 3:
            break
    if not excerpts:
        return "Not specified in the uploaded document for that query."
    return "Document excerpts:\n- " + "\n- ".join(excerpts)


@app.post("/api/inspect-link")
def inspect_linked_document(data: dict):
    """Safely fetch a public URL embedded in a tender PDF (spec/BOQ/ATC) and extract readable text."""
    import ipaddress
    import socket
    from urllib.parse import urlparse

    url = (data.get("url") or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail="Only valid http/https URLs are supported.")

    # SSRF protection: resolve hostname and block private/loopback/link-local/reserved IPs
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise HTTPException(status_code=400, detail="Blocked private or internal host.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Could not resolve target host.")

    max_bytes = 8 * 1024 * 1024  # 8 MB limit
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; BidAnalyzerPro/1.0)"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            raw_bytes = resp.read(max_bytes + 1)
            if len(raw_bytes) > max_bytes:
                raise HTTPException(status_code=413, detail="Linked file exceeds 8 MB safety limit.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not fetch linked file: {e}")

    extracted_text = ""
    page_count = 1
    is_pdf = "application/pdf" in content_type or url.lower().split("?")[0].endswith(".pdf") or raw_bytes[:5] == b"%PDF-"

    if is_pdf:
        try:
            import fitz  # PyMuPDF

            doc = fitz.open(stream=raw_bytes, filetype="pdf")
            try:
                page_count = len(doc)
                chunks = []
                for i in range(min(page_count, 25)):
                    txt = (doc[i].get_text("text") or "").strip()
                    if txt:
                        chunks.append(f"[[PAGE:{i + 1}]]\n{txt}")
                extracted_text = "\n\n".join(chunks)
            finally:
                doc.close()
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"Failed to read linked PDF: {e}")
    else:
        decoded = raw_bytes.decode("utf-8", errors="ignore")
        if "<html" in decoded.lower() or "text/html" in content_type:
            decoded = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", decoded, flags=re.IGNORECASE | re.DOTALL)
            decoded = re.sub(r"<[^>]+>", " ", decoded)
        extracted_text = re.sub(r"\s+", " ", decoded).strip()

    cleaned = extracted_text.strip()
    if not cleaned:
        raise HTTPException(status_code=422, detail="No readable text found inside the linked file (it may be scanned or require login).")

    return {
        "url": url,
        "content_type": "pdf" if is_pdf else (content_type or "text"),
        "page_count": page_count,
        "extracted_chars": len(cleaned),
        "preview_text": cleaned[:2200],
        "full_text": cleaned[:20000],
    }


@app.post("/api/ask")
def ask_question(data: dict):
    try:
        question = (data.get("question") or "").strip()
        context = data.get("context")
        summary_context = (data.get("summary_context") or "").strip()

        if not question or not (context or summary_context):
            raise HTTPException(status_code=400, detail="Missing question or context")

        combined_context = (
            f"[[PAGE:0]]\nReport Summary:\n{summary_context}\n\n{context}"
            if summary_context
            else str(context)
        )

        try:
            from qa_model.qa_infer import answer_with_extractive_qa

            result = answer_with_extractive_qa(question, combined_context)
            return result
        except Exception as qa_err:
            print(f"Extractive QA unavailable, using deterministic fallback: {qa_err}", flush=True)
            answer = answer_question_deterministic(question, combined_context)
            return {"answer": answer, "model": "deterministic-fallback"}
    except HTTPException:
        raise
    except Exception as e:
        print(f"Q&A Failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# 5. Translation Helpers & Route
def resolve_language_code(target_lang: str) -> str:
    """Resolve human-readable language names from the UI dropdown to deep-translator codes."""
    global _SUPPORTED_LANGS_CACHE
    raw = (target_lang or "hi").strip()
    lowered = raw.lower()
    if lowered in LANGUAGE_ALIASES:
        return LANGUAGE_ALIASES[lowered]

    if _SUPPORTED_LANGS_CACHE is None:
        try:
            _SUPPORTED_LANGS_CACHE = GoogleTranslator().get_supported_languages(as_dict=True)
        except Exception:
            _SUPPORTED_LANGS_CACHE = {}

    if lowered in _SUPPORTED_LANGS_CACHE:
        return _SUPPORTED_LANGS_CACHE[lowered]
    if lowered in _SUPPORTED_LANGS_CACHE.values():
        return lowered
    return lowered


def _chunk_texts_by_budget(texts: list[str], max_items: int = 30, max_chars: int = 3500) -> list[list[str]]:
    """Split strings into bounded batches so LLM JSON output never truncates on Indic/long texts."""
    batches: list[list[str]] = []
    current: list[str] = []
    current_chars = 0

    for text in texts:
        text_len = len(text)
        if current and (len(current) >= max_items or current_chars + text_len > max_chars):
            batches.append(current)
            current = []
            current_chars = 0
        current.append(text)
        current_chars += text_len

    if current:
        batches.append(current)
    return batches


def _gtx_translate_text(text: str, target_code: str) -> str:
    """Translate a single string or packed payload via Google Translate gtx endpoint (no LLM call)."""
    body = urllib.parse.urlencode({
        "client": "gtx",
        "sl": "auto",
        "tl": target_code,
        "dt": "t",
        "q": text,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://translate.googleapis.com/translate_a/single",
        data=body,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if not payload or not isinstance(payload[0], list):
        return text
    return "".join(seg[0] for seg in payload[0] if seg and seg[0]) or text


def _translate_strings_with_gtx(texts: list[str], target_code: str) -> dict[str, str]:
    """Translate strings quickly in delimiter-packed gtx POST batches with per-item fallback on split mismatch."""
    marker = "998877"
    sep = f"\n[{marker}]\n"
    batches = _chunk_texts_by_budget(texts, max_items=25, max_chars=3000)
    translations: dict[str, str] = {}

    def _translate_chunk(chunk: list[str]) -> dict[str, str]:
        if len(chunk) == 1:
            return {chunk[0]: _gtx_translate_text(chunk[0], target_code)}
        joined = sep.join(chunk)
        translated_joined = _gtx_translate_text(joined, target_code)
        parts = [p.strip() for p in re.split(r"\[\s*998877\s*\]", translated_joined)]
        if len(parts) == len(chunk):
            return {orig: (part or orig) for orig, part in zip(chunk, parts)}
        # Retry individually only if delimiter count differed
        out: dict[str, str] = {}
        for orig in chunk:
            out[orig] = _gtx_translate_text(orig, target_code)
        return out

    with ThreadPoolExecutor(max_workers=min(3, len(batches))) as executor:
        for batch_result in executor.map(_translate_chunk, batches):
            translations.update(batch_result)

    return translations


def _translate_strings_with_ollama(texts: list[str], target_lang: str) -> dict[str, str]:
    """Secondary fallback: translate unique strings via local Ollama JSON mode."""
    batches = _chunk_texts_by_budget(texts, max_items=30, max_chars=3500)

    def _translate_batch(chunk: list[str]) -> dict[str, str]:
        indexed = {str(i): val for i, val in enumerate(chunk)}
        prompt = (
            f"Translate every string value in the following JSON object into {target_lang}. "
            "Preserve all JSON keys exactly as strings (\"0\", \"1\", ...). "
            "Keep tender reference IDs, dates, numbers, URLs, emails, and standard acronyms "
            "(GeM, EMD, ePBG, MSE, MII, ATC, OEM, L1, GFR) clear and accurate. "
            "Return ONLY a valid JSON object with the exact same keys.\n\n"
            + json.dumps(indexed, ensure_ascii=False)
        )
        response_text = ollama_generate(prompt, json_mode=True, temperature=0.1)
        parsed = clean_and_parse_json(response_text)
        out: dict[str, str] = {}
        for i, orig in enumerate(chunk):
            translated_val = parsed.get(str(i))
            out[orig] = (
                str(translated_val).strip()
                if translated_val is not None and str(translated_val).strip()
                else orig
            )
        return out

    translations: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=min(2, len(batches))) as executor:
        for batch_result in executor.map(_translate_batch, batches):
            translations.update(batch_result)

    return translations


def translate_report_payload(data: Any, target_lang: str) -> Any:
    """Translate report string values via packed gtx batches, with Ollama fallback."""
    unique_texts: list[str] = []
    seen: set[str] = set()

    def collect(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if str(k).startswith("_"):
                    continue
                collect(v)
        elif isinstance(node, list):
            for item in node:
                collect(item)
        elif isinstance(node, str) and node.strip():
            text = node[:4500]
            if text not in seen:
                seen.add(text)
                unique_texts.append(text)

    collect(data)
    if not unique_texts:
        return data

    print(f"Translating {len(unique_texts)} unique strings -> {target_lang}")
    translations: Optional[dict[str, str]] = None
    last_error: Optional[Exception] = None

    code = resolve_language_code(target_lang)
    try:
        translations = _translate_strings_with_gtx(unique_texts, code)
    except Exception as e:
        print(f"GTX translation failed, trying Ollama fallback: {e}")
        last_error = e

    if translations is None:
        try:
            translations = _translate_strings_with_ollama(unique_texts, target_lang)
        except Exception as e:
            print(f"Ollama fallback translation failed: {e}")
            last_error = e

    if translations is None:
        raise HTTPException(
            status_code=502,
            detail=f"Translation service failed: {last_error}",
        )

    def rebuild(node: Any) -> Any:
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                out[k] = v if str(k).startswith("_") else rebuild(v)
            return out
        if isinstance(node, list):
            return [rebuild(item) for item in node]
        if isinstance(node, str) and node.strip():
            return translations.get(node[:4500], node)
        return node

    return rebuild(data)


@app.post("/api/translate")
def translate_text(data: dict):
    try:
        input_data = data.get("data")
        target_lang = (data.get("target_lang") or "Hindi").strip()
        if not input_data:
            return {"translated_data": None}

        translated_data = translate_report_payload(input_data, target_lang)
        return {"translated_data": translated_data}
    except HTTPException:
        raise
    except Exception as e:
        print(f"Translation Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# 6. HTML & PDF Report Rendering (15-Section BidAlert Structure)
def get_base64_image(image_path: str) -> str:
    try:
        with open(image_path, "rb") as img_file:
            return base64.b64encode(img_file.read()).decode("utf-8")
    except Exception:
        return ""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _kv_rows(pairs: list[tuple[str, Any]]) -> str:
    rows = []
    for label, value in pairs:
        if isinstance(value, list):
            text = ", ".join(str(x) for x in value if x is not None and str(x).strip()) or "Not Specified in Document"
        else:
            text = str(value).strip() if value is not None and str(value).strip() else "Not Specified in Document"
        rows.append(f"<tr><td class='lbl'>{_esc(label)}</td><td>{_esc(text)}</td></tr>")
    return "\n".join(rows)


def _bullet_list(items: list[str], empty_msg: str = "Not Specified in Document") -> str:
    cleaned = [str(x).strip() for x in items if x is not None and str(x).strip()]
    if not cleaned:
        return f"<p class='muted'>{_esc(empty_msg)}</p>"
    lis = "".join(f"<li>{_esc(item)}</li>" for item in cleaned)
    return f"<ul class='bullet-list'>{lis}</ul>"


def generate_8section_html(sections: list[dict[str, Any]], file_name: str = "") -> str:
    """Render the clean 8-section Swiss-style PDF report HTML (omitting unspecified fields)."""
    logo_b64 = get_base64_image(str(BASE_DIR / "public" / "logo.png"))
    logo_img = (
        f'<img src="data:image/png;base64,{logo_b64}" alt="Logo" style="width:32px;height:32px;border-radius:6px;object-fit:cover;" />'
        if logo_b64 else ""
    )
    subtitle = f"Source: {_esc(file_name)}" if file_name else "Bid Analyzer Pro Report"

    blocks: list[str] = []
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        title = _esc(sec.get("title") or "Section")
        inner: list[str] = []

        if sec.get("overview"):
            inner.append(f'<p style="margin:0 0 10px 0;color:#1e293b;font-size:12px;line-height:1.5;">{_esc(sec.get("overview"))}</p>')

        alerts = sec.get("alerts") or []
        if alerts:
            alert_html = []
            for al in alerts:
                is_warn = al.get("level") == "warn"
                bg = "#fffbeb" if is_warn else "#fef2f2"
                bd = "#fde68a" if is_warn else "#fecaca"
                fg = "#78350f" if is_warn else "#7f1d1d"
                pg = f' <span style="background:#e2e8f0;color:#334155;padding:1px 5px;border-radius:4px;font-size:10px;">{_esc(al.get("page"))}</span>' if al.get("page") else ""
                alert_html.append(
                    f'<div style="background:{bg};border:1px solid {bd};color:{fg};border-radius:6px;padding:8px 10px;margin-bottom:6px;font-size:11.5px;">'
                    f'<div style="font-weight:700;margin-bottom:2px;">{_esc(al.get("title"))}{pg}</div>'
                    f'<div>{_esc(al.get("text"))}</div></div>'
                )
            inner.append("".join(alert_html))

        rows = sec.get("rows") or []
        if rows:
            trs = "".join(
                f'<tr><td style="width:32%;font-weight:600;background:#f8fafc;color:#0f172a;padding:6px 8px;border:1px solid #e2e8f0;">{_esc(r.get("label"))}</td>'
                f'<td style="color:#1e293b;padding:6px 8px;border:1px solid #e2e8f0;">{_esc(r.get("value"))}'
                + (f' <span style="background:#e2e8f0;color:#334155;padding:1px 5px;border-radius:4px;font-size:10px;">{_esc(r.get("page"))}</span>' if r.get("page") else "")
                + "</td></tr>"
                for r in rows if isinstance(r, dict)
            )
            inner.append(f'<table style="width:100%;border-collapse:collapse;margin-bottom:8px;font-size:11.5px;"><tbody>{trs}</tbody></table>')

        table_headers = sec.get("tableHeaders") or []
        table_rows = sec.get("tableRows") or []
        if table_headers and table_rows:
            ths = "".join(
                f'<th style="background:#f1f5f9;color:#475569;padding:6px 8px;text-align:left;border:1px solid #e2e8f0;font-size:10.5px;text-transform:uppercase;">{_esc(h)}</th>'
                for h in table_headers
            )
            ttrs = "".join(
                "<tr>" + "".join(
                    f'<td style="padding:6px 8px;border:1px solid #e2e8f0;color:#1e293b;{"font-weight:600;" if idx == 0 else ""}">{_esc(c)}</td>'
                    for idx, c in enumerate(cells)
                ) + "</tr>"
                for cells in table_rows
            )
            inner.append(f'<table style="width:100%;border-collapse:collapse;margin-bottom:8px;font-size:11px;"><thead><tr>{ths}</tr></thead><tbody>{ttrs}</tbody></table>')

        bullets = sec.get("bullets") or []
        if bullets:
            btitle = f'<div style="font-size:10.5px;font-weight:700;color:#475569;text-transform:uppercase;margin:6px 0 4px 0;">{_esc(sec.get("bulletsTitle"))}</div>' if sec.get("bulletsTitle") else ""
            lis = "".join(f'<li style="margin-bottom:3px;">{_esc(b)}</li>' for b in bullets)
            inner.append(f'{btitle}<ul style="margin:0;padding-left:18px;font-size:11.5px;color:#1e293b;">{lis}</ul>')

        if inner:
            blocks.append(
                f'<div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:12px 14px;margin-bottom:12px;page-break-inside:avoid;">'
                f'<h2 style="margin:0 0 8px 0;padding-bottom:6px;border-bottom:1px solid #e2e8f0;font-size:13.5px;color:#0f172a;">{title}</h2>'
                + "".join(inner)
                + "</div>"
            )

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: A4; margin: 14mm; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; color: #0f172a; background: #ffffff; margin: 0; padding: 0; }}
</style>
</head>
<body>
  <div style="display:flex;align-items:center;justify-content:space-between;padding-bottom:10px;margin-bottom:14px;border-bottom:2px solid #2563eb;">
    <div style="display:flex;align-items:center;gap:10px;">
      {logo_img}
      <div>
        <div style="font-size:17px;font-weight:700;color:#0f172a;">BID ANALYZER PRO</div>
        <div style="font-size:11px;color:#475569;">{subtitle}</div>
      </div>
    </div>
    <div style="font-size:10.5px;color:#64748b;">Tender Analysis Report</div>
  </div>
  {"".join(blocks)}
</body>
</html>"""


def generate_formatted_html(raw_data: dict[str, Any]) -> str:
    """Render the complete 15-section BidAlert HTML report with Bidalert template background."""
    data = normalize_analysis_data(raw_data)
    bg_base64 = get_base64_image(str(BASE_DIR / "Bidalert template.png"))
    bg_img_html = (
        f'<img class="page-bg" src="data:image/png;base64,{bg_base64}" alt="" />'
        if bg_base64
        else ""
    )

    es = data["executive_summary"]
    bt = data["basic_tender_information"]
    ts = data["technical_specifications"]
    fi = data["financial_information"]
    el = data["eligibility_criteria"]
    checklist = data["required_documents_checklist"]
    dt = data["important_dates_timeline"]
    ev = data["evaluation_selection_process"]
    pp = data["purchase_preferences"]
    dc = data["delivery_consignee_details"]
    atc = data["buyer_added_atc"]
    lc = data["legal_compliance_conditions"]
    rk = data["risk_analysis"]
    br = data["bidder_recommendations"]
    refs = data["original_document_references"]

    # Section 03 Item-wise table
    if ts["item_wise_specifications"]:
        item_rows = "".join(
            f"<tr><td>{_esc(i.get('item_name'))}</td><td>{_esc(i.get('quantity'))}</td>"
            f"<td>{_esc(i.get('specifications'))}</td><td>{_esc(i.get('standards'))}</td></tr>"
            for i in ts["item_wise_specifications"]
        )
        item_table = f"""
        <table class="data-table">
            <thead><tr><th style="width:22%">Item</th><th style="width:14%">Qty</th><th style="width:42%">Specifications</th><th style="width:22%">Standards</th></tr></thead>
            <tbody>{item_rows}</tbody>
        </table>"""
    else:
        item_table = ""

    # Section 06 Checklist table
    if checklist:
        chk_rows = "".join(
            f"<tr><td>{_esc(c.get('document'))}</td>"
            f"<td><span class='badge {'badge-cond' if 'cond' in str(c.get('status', '')).lower() else 'badge-mand'}'>{_esc(c.get('status'))}</span></td>"
            f"<td>{_esc(c.get('purpose'))}</td></tr>"
            for c in checklist
        )
        checklist_html = f"""
        <table class="data-table">
            <thead><tr><th style="width:32%">Document</th><th style="width:16%">Status</th><th style="width:52%">Purpose</th></tr></thead>
            <tbody>{chk_rows}</tbody>
        </table>"""
    else:
        checklist_html = "<p class='muted'>Not Specified in Document</p>"

    # Section 07 Important Dates
    date_pairs: list[tuple[str, Any]] = [
        ("Bid Publication", dt["bid_publication"]),
        ("Pre-Bid Meeting", dt["pre_bid_meeting"]),
        ("Submission Deadline", dt["submission_deadline"]),
        ("Opening Date", dt["opening_date"]),
        ("Bid Validity", dt["bid_validity"]),
        ("Delivery Deadlines", dt["delivery_deadlines"]),
    ]
    for od in dt["other_key_dates"]:
        date_pairs.append((od.get("label", "Milestone"), od.get("date", "")))

    # Section 10 Consignees table
    if dc["consignees"]:
        con_rows = "".join(
            f"<tr><td>{_esc(c.get('consignee'))}</td><td>{_esc(c.get('address'))}</td>"
            f"<td>{_esc(c.get('quantity'))}</td><td>{_esc(c.get('delivery_period'))}</td></tr>"
            for c in dc["consignees"]
        )
        consignee_table = f"""
        <table class="data-table">
            <thead><tr><th style="width:24%">Consignee</th><th style="width:42%">Address</th><th style="width:16%">Quantity</th><th style="width:18%">Delivery Period</th></tr></thead>
            <tbody>{con_rows}</tbody>
        </table>"""
    else:
        consignee_table = ""

    # Section 15 References table
    if refs:
        ref_rows = "".join(
            f"<tr><td>{_esc(r.get('detail'))}</td><td>{_esc(r.get('page_number'))}</td><td>{_esc(r.get('source_section'))}</td></tr>"
            for r in refs
        )
        refs_html = f"""
        <table class="data-table">
            <thead><tr><th style="width:50%">Extracted Detail</th><th style="width:14%">Page No.</th><th style="width:36%">Source Section</th></tr></thead>
            <tbody>{ref_rows}</tbody>
        </table>"""
    else:
        refs_html = "<p class='muted'>Not Specified in Document</p>"

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: A4; margin: 0; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 0;
    font-family: 'Segoe UI', 'Noto Sans', Arial, sans-serif;
    color: #1e293b;
    background: #ffffff;
    font-size: 11px;
    line-height: 1.45;
  }}
  .page-bg {{
    position: fixed;
    top: 0;
    left: 0;
    width: 210mm;
    height: 297mm;
    z-index: -1;
    pointer-events: none;
  }}
  table.print-layout {{
    width: 100%;
    border-collapse: collapse;
  }}
  thead.page-spacer td {{ height: 36mm; }}
  tfoot.page-spacer td {{ height: 14mm; }}
  .report-body {{ padding: 0 14mm; }}

  .title-banner {{
    text-align: center;
    margin-bottom: 14px;
    padding-bottom: 8px;
    border-bottom: 2px solid #0ea5a4;
  }}
  .title-banner h1 {{
    margin: 0;
    font-size: 22px;
    letter-spacing: 1px;
    color: #0f172a;
    text-transform: uppercase;
  }}
  .title-banner .sub {{
    margin: 4px 0 0 0;
    font-size: 11px;
    color: #475569;
  }}

  .section {{
    margin-bottom: 14px;
  }}
  .section-title {{
    background: linear-gradient(90deg, #1e3a8a 0%, #0ea5a4 100%);
    color: #ffffff;
    font-size: 12px;
    font-weight: 700;
    padding: 6px 10px;
    border-radius: 4px;
    margin: 0 0 8px 0;
    page-break-after: avoid;
    break-after: avoid;
  }}
  .summary-box {{
    background: rgba(248, 250, 252, 0.94);
    border-left: 4px solid #0ea5a4;
    padding: 9px 12px;
    border-radius: 4px;
    margin-bottom: 8px;
  }}
  .summary-box p {{ margin: 0; }}
  .sub-heading {{
    font-weight: 700;
    color: #1e3a8a;
    margin: 8px 0 4px 0;
    font-size: 11px;
    page-break-after: avoid;
    break-after: avoid;
  }}
  .bullet-list {{
    margin: 4px 0 8px 0;
    padding-left: 18px;
  }}
  .bullet-list li {{
    margin-bottom: 3px;
  }}
  .muted {{
    color: #64748b;
    font-style: italic;
    margin: 4px 0;
  }}

  table.data-table {{
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 8px;
    background: rgba(255, 255, 255, 0.94);
  }}
  table.data-table th {{
    background: #1e293b;
    color: #ffffff;
    text-align: left;
    padding: 6px 8px;
    font-size: 10.5px;
    border: 1px solid #cbd5e1;
  }}
  table.data-table td {{
    padding: 6px 8px;
    border: 1px solid #cbd5e1;
    vertical-align: top;
    word-break: break-word;
  }}
  table.data-table tr {{
    page-break-inside: avoid;
    break-inside: avoid;
  }}
  table.data-table td.lbl {{
    width: 32%;
    font-weight: 600;
    background: #f8fafc;
    color: #0f172a;
  }}
  .badge {{
    display: inline-block;
    padding: 2px 6px;
    border-radius: 3px;
    font-size: 9.5px;
    font-weight: 700;
  }}
  .badge-mand {{ background: #fee2e2; color: #991b1b; }}
  .badge-cond {{ background: #fef3c7; color: #92400e; }}
</style>
</head>
<body>
  {bg_img_html}
  <table class="print-layout">
    <thead class="page-spacer"><tr><td></td></tr></thead>
    <tfoot class="page-spacer"><tr><td></td></tr></tfoot>
    <tbody>
      <tr>
        <td class="report-body">
          <div class="title-banner">
            <h1>Bid Analysis Report</h1>
            <p class="sub">BidAlert Structured Tender Intelligence Report</p>
          </div>

          <div class="section">
            <h2 class="section-title">Executive Summary</h2>
            <div class="summary-box"><p>{_esc(es['overview'])}</p></div>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Issuing Authority", es["issuing_authority"]),
                  ("Project", es["project_name"]),
                  ("Location", es["location"]),
                  ("Scope", es["scope"]),
              ])}
            </tbody></table>
            <div class="sub-heading">Important Highlights</div>
            {_bullet_list(es["important_highlights"])}
          </div>

          <div class="section">
            <h2 class="section-title">Basic Tender Information</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Tender ID", bt["tender_id"]),
                  ("Publishing Date", bt["publishing_date"]),
                  ("Bid Validity", bt["bid_validity"]),
                  ("Submission Deadline", bt["submission_deadline"]),
                  ("Opening Date", bt["opening_date"]),
                  ("Quantity", bt["quantity"]),
                  ("Category", bt["category"]),
                  ("Submission Method", bt["submission_method"]),
                  ("Contact Details", bt["contact_details"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Technical Specifications</h2>
            {item_table}
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Required Standards", ts["required_standards"]),
                  ("Make / Model Restrictions", ts["make_model_restrictions"]),
                  ("Compatibility", ts["compatibility"]),
                  ("Technical Compliance", ts["technical_compliance"]),
                  ("Downloadable Specification References", ts["downloadable_specification_references"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Financial Information</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("EMD", fi["emd"]),
                  ("ePBG", fi["epbg"]),
                  ("Estimated Value", fi["estimated_value"]),
                  ("Tender Fee", fi["tender_fee"]),
                  ("Payment Terms", fi["payment_terms"]),
                  ("Financial Documents", fi["financial_documents"]),
                  ("Other Financial Conditions", fi["other_financial_conditions"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Eligibility Criteria</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Experience Requirements", el["experience_requirements"]),
                  ("Turnover Requirements", el["turnover_requirements"]),
                  ("MSE Relaxation", el["mse_relaxation"]),
                  ("Startup Relaxation", el["startup_relaxation"]),
                  ("OEM Requirements", el["oem_requirements"]),
                  ("Applicable Restrictions", el["applicable_restrictions"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Required Documents Checklist</h2>
            {checklist_html}
          </div>

          <div class="section">
            <h2 class="section-title">Important Dates &amp; Timeline</h2>
            <table class="data-table"><tbody>
              {_kv_rows(date_pairs)}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Evaluation &amp; Selection Process</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Bid Type", ev.get("bid_type") or ev.get("two_packet_bid")),
                  ("Technical Evaluation", ev["technical_evaluation"]),
                  ("Financial Evaluation", ev["financial_evaluation"]),
                  ("Total-Value-Wise Evaluation", ev["total_value_wise_evaluation"]),
                  ("Reverse Auction", ev["reverse_auction"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Purchase Preferences</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("MSE", pp["mse_preference"]),
                  ("MII", pp["mii_preference"]),
                  ("L1 + 15%", pp["l1_plus_15_rule"]),
                  ("25% Quantity", pp["quantity_split_25_percent"]),
                  ("Applicable Conditions", pp["applicable_conditions"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Delivery &amp; Consignee Details</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Delivery Address", dc["delivery_address"]),
                  ("Total Quantity", dc["total_quantity"]),
                  ("Delivery Period", dc["delivery_period"]),
              ])}
            </tbody></table>
            {consignee_table}
          </div>

          <div class="section">
            <h2 class="section-title">Buyer Added ATC</h2>
            <div class="sub-heading">Buyer-Added Clauses</div>
            {_bullet_list(atc["buyer_added_clauses"])}
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Payment Conditions", atc["payment_conditions"]),
                  ("Document Rejection Conditions", atc["document_rejection_conditions"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Legal &amp; Compliance Conditions</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Arbitration", lc["arbitration"]),
                  ("Mediation", lc["mediation"]),
                  ("Labour Laws", lc["labour_laws"]),
                  ("GeM GTC", lc["gem_gtc"]),
                  ("Land-Border Restrictions", lc["land_border_restrictions"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Risk Analysis</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Missing Specifications", rk["missing_specifications"]),
                  ("Disqualification Risks", rk["disqualification_risks"]),
                  ("Document Gaps", rk["document_gaps"]),
                  ("Delivery Risks", rk["delivery_risks"]),
                  ("Commercial Risks", rk["commercial_risks"]),
              ])}
            </tbody></table>
          </div>

          <div class="section">
            <h2 class="section-title">Bidder Recommendations</h2>
            <table class="data-table"><tbody>
              {_kv_rows([
                  ("Eligibility Assessment", br["eligibility_assessment"]),
                  ("Participation Suitability", br["participation_suitability"]),
              ])}
            </tbody></table>
            <div class="sub-heading">Action Points</div>
            {_bullet_list(br["action_points"])}
          </div>

          <div class="section">
            <h2 class="section-title">Original Document References</h2>
            {refs_html}
          </div>
        </td>
      </tr>
    </tbody>
  </table>
</body>
</html>"""


def find_browser_binary() -> Optional[str]:
    env_bin = os.getenv("CHROME_BIN")
    if env_bin and os.path.exists(env_bin):
        return env_bin
    for cmd in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        found = shutil.which(cmd)
        if found:
            return found
    for path in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ):
        if os.path.exists(path):
            return path
    return None


def _render_pdf_via_chrome(html_content: str, output_pdf: str) -> bool:
    browser = find_browser_binary()
    if not browser:
        return False
    html_path = output_pdf.replace(".pdf", ".html")
    try:
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html_content)
        uri = Path(html_path).resolve().as_uri()
        result = subprocess.run(
            [
                browser,
                "--headless=new",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-dev-shm-usage",
                "--no-pdf-header-footer",
                f"--print-to-pdf={output_pdf}",
                uri,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return result.returncode == 0 and os.path.exists(output_pdf) and os.path.getsize(output_pdf) > 0
    except Exception as e:
        print(f"Chrome print-to-pdf failed, falling back to Html2Image: {e}")
        return False
    finally:
        cleanup_files(html_path)


def _render_pdf_via_html2image(html_content: str, output_pdf: str, temp_dir: str) -> None:
    stamp = uuid.uuid4().hex
    output_png = f"Report_{stamp}.png"
    png_path = os.path.join(temp_dir, output_png)
    try:
        hti = Html2Image(
            output_path=temp_dir,
            temp_path=temp_dir,
            size=(1240, 14032),
            custom_flags=["--no-sandbox", "--disable-gpu", "--headless", "--disable-dev-shm-usage"],
        )
        hti.screenshot(html_str=html_content, save_as=output_png)
        if not os.path.exists(png_path):
            raise HTTPException(status_code=500, detail="HTML render failed: PNG snapshot not created.")

        image = Image.open(png_path)
        if image.mode == "RGBA":
            image = image.convert("RGB")

        a4_width, a4_height = 1240, 1754
        _, img_height = image.size
        pages = []
        current_y = 0

        while current_y < img_height:
            limit_y = min(current_y + a4_height, img_height)
            if limit_y == img_height:
                page = image.crop((0, current_y, a4_width, limit_y))
                if ImageOps.invert(page.convert("L")).getbbox():
                    pdf_page = Image.new("RGB", (a4_width, a4_height), (255, 255, 255))
                    pdf_page.paste(page, (0, 0))
                    pages.append(pdf_page)
                break

            found_cut = -1
            scan_end = max(current_y + 100, limit_y - 600)
            for test_y in range(limit_y, scan_end, -2):
                first_pixel = None
                is_uniform = True
                for x in range(200, 1040, 20):
                    b = sum(image.getpixel((x, test_y)))
                    if first_pixel is None:
                        first_pixel = b
                    if abs(b - first_pixel) > 40:
                        is_uniform = False
                        break
                if is_uniform:
                    found_cut = test_y
                    if first_pixel is not None and first_pixel > 650:
                        break

            cut_y = found_cut if found_cut != -1 else limit_y
            page = image.crop((0, current_y, a4_width, cut_y))
            if ImageOps.invert(page.convert("L")).getbbox():
                pdf_page = Image.new("RGB", (a4_width, a4_height), (255, 255, 255))
                pdf_page.paste(page, (0, 0))
                pages.append(pdf_page)
            current_y = cut_y

        if not pages:
            raise HTTPException(status_code=500, detail="PDF conversion failed: No pages generated.")

        pages[0].save(output_pdf, "PDF", resolution=100.0, save_all=True, append_images=pages[1:])
    finally:
        cleanup_files(png_path)


@app.post("/api/generate-pdf")
def generate_pdf(data: dict):
    try:
        report_data = data.get("data")
        if not report_data:
            raise HTTPException(status_code=400, detail="No data provided for report generation")

        file_name = str(data.get("fileName") or "").strip()
        if isinstance(report_data, list):
            html_content = generate_8section_html(report_data, file_name)
        elif isinstance(report_data, dict) and isinstance(report_data.get("sections"), list):
            html_content = generate_8section_html(report_data["sections"], file_name)
        else:
            html_content = generate_formatted_html(report_data)
        temp_dir = tempfile.gettempdir()
        os.makedirs(temp_dir, exist_ok=True)
        output_pdf = os.path.join(temp_dir, f"Bid_Analysis_Report_{uuid.uuid4().hex}.pdf")

        if not _render_pdf_via_chrome(html_content, output_pdf):
            _render_pdf_via_html2image(html_content, output_pdf, temp_dir)

        if not os.path.exists(output_pdf):
            raise HTTPException(status_code=500, detail="PDF conversion failed.")

        return FileResponse(
            output_pdf,
            media_type="application/pdf",
            filename="Bid_Analysis_Report.pdf",
            background=BackgroundTask(cleanup_files, output_pdf),
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"PDF Gen Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# Catch-all route for compiled frontend assets (must remain last)
@app.get("/{rest_of_path:path}")
def catch_all(rest_of_path: str):
    if rest_of_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API route not found")
    if DIST_DIR.is_dir():
        dist_root = DIST_DIR.resolve()
        if rest_of_path:
            candidate = (dist_root / rest_of_path).resolve()
            if candidate.is_relative_to(dist_root) and candidate.is_file():
                return FileResponse(str(candidate))
        index_file = dist_root / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file))
    return {"error": "Frontend not found"}


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", 8000))
    print(f"Starting Backend Server on Port {port}...")
    uvicorn.run(app, host="0.0.0.0", port=port)
