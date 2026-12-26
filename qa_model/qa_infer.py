"""Encoder-only Extractive QA inference engine for tender documents.
Uses fine-tuned model in qa_model/model_out/ when available, else deepset/minilm-uncased-squad2.
NOT a generative LLM: strictly returns verbatim spans from the document with confidence & page.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

import torch
from transformers import AutoModelForQuestionAnswering, AutoTokenizer

BASE_DIR = Path(__file__).resolve().parent
LOCAL_MODEL_DIR = BASE_DIR / "model_out"
DEFAULT_BASE_MODEL = "deepset/minilm-uncased-squad2"

_LOCK = threading.Lock()
_TOKENIZER = None
_MODEL = None
_LOADED_NAME = ""

_STOPWORDS = {
    "what", "is", "the", "are", "in", "this", "document", "tender", "bid", "for", "of", "to",
    "and", "or", "a", "an", "on", "with", "about", "can", "how", "when", "where", "who", "which",
    "does", "do", "any", "there", "tell", "me", "give", "show", "details", "please", "gem",
}

_QA_SYNONYMS = {
    "estimation": ["estimated", "estimate", "value", "amount", "budget", "cost", "worth", "price"],
    "estimate": ["estimated", "estimation", "value", "amount", "budget", "cost", "worth", "price"],
    "estimated": ["estimation", "estimate", "value", "amount", "budget", "cost", "price"],
    "value": ["estimated", "amount", "price", "cost", "budget", "worth"],
    "cost": ["estimated", "value", "amount", "price", "fee"],
    "budget": ["estimated", "value", "amount", "cost"],
    "emd": ["earnest", "money", "deposit", "emd"],
    "epbg": ["pbg", "performance", "bank", "guarantee", "security"],
    "pbg": ["epbg", "performance", "bank", "guarantee", "security"],
    "deadline": ["end", "date", "closing", "submission", "last"],
    "validity": ["valid", "offer", "days"],
    "turnover": ["revenue", "annual", "minimum", "average"],
    "experience": ["past", "years", "similar", "service"],
    "delivery": ["days", "period", "consignee", "schedule", "dispatch"],
    "penalty": ["liquidated", "damages", "deduction", "delay", "ld"],
    "warranty": ["guarantee", "defect", "liability", "months"],
    "trader": ["reseller", "excluded", "oem", "manufacturer", "mse"],
    "prebid": ["pre-bid", "meeting", "clarification"],
    "documents": ["certificate", "upload", "checklist", "pan", "gst", "maf", "iso"],
    "document": ["certificate", "upload", "checklist", "pan", "gst", "maf", "iso"],
}


def clean_bilingual_for_qa(text: str) -> str:
    """Strip broken Devanagari/Hindi prefixes from GeM bilingual PDF lines so English MiniLM reads cleanly."""
    cleaned_lines = []
    for line in str(text or "").replace("\r\n", "\n").splitlines():
        raw = line.strip()
        if not raw:
            continue
        # On bilingual "Hindi garbage / English label" lines, keep the clean English side after '/'
        if "/" in raw and re.search(r"[\u0900-\u097F]", raw):
            parts = raw.split("/")
            english_tail = "/".join(parts[1:]).strip()
            # Drop any leftover Devanagari fragments in the tail
            english_tail = re.sub(r"[\u0900-\u097F]+", " ", english_tail)
            english_tail = re.sub(r"\s+", " ", english_tail).strip(" :;-|")
            if english_tail and re.search(r"[A-Za-z0-9]", english_tail):
                cleaned_lines.append(english_tail)
            continue
        no_hindi = re.sub(r"[\u0900-\u097F]+", " ", raw)
        no_hindi = re.sub(r"[:;|]\s*[0-9A-Za-z]{0,2}[;:]", " ", no_hindi)
        no_hindi = re.sub(r"\s+", " ", no_hindi).strip()
        if no_hindi and re.search(r"[A-Za-z0-9]", no_hindi):
            cleaned_lines.append(no_hindi)
    return "\n".join(cleaned_lines)


def get_model_path() -> str:
    if (LOCAL_MODEL_DIR / "config.json").exists():
        return str(LOCAL_MODEL_DIR)
    return DEFAULT_BASE_MODEL


def load_qa_model() -> tuple[Any, Any, str]:
    global _TOKENIZER, _MODEL, _LOADED_NAME
    if _MODEL is not None and _TOKENIZER is not None:
        return _TOKENIZER, _MODEL, _LOADED_NAME

    with _LOCK:
        if _MODEL is not None and _TOKENIZER is not None:
            return _TOKENIZER, _MODEL, _LOADED_NAME
        model_path = get_model_path()
        tokenizer = AutoTokenizer.from_pretrained(model_path)
        model = AutoModelForQuestionAnswering.from_pretrained(model_path)
        model.eval()
        _TOKENIZER = tokenizer
        _MODEL = model
        _LOADED_NAME = "fine-tuned" if model_path == str(LOCAL_MODEL_DIR) else DEFAULT_BASE_MODEL
        return _TOKENIZER, _MODEL, _LOADED_NAME


def split_into_page_windows(raw_text: str, window_chars: int = 900, overlap: int = 200) -> list[dict[str, Any]]:
    text = str(raw_text or "").replace("\r\n", "\n")
    parts = re.split(r"(^\s*\[\[PAGE:(\d+)\]\]\s*$)", text, flags=re.MULTILINE)
    pages: list[tuple[int | None, str]] = []
    if len(parts) == 1:
        pages.append((None, parts[0].strip()))
    else:
        idx = 1
        while idx < len(parts):
            page_num = int(parts[idx + 1])
            page_body = parts[idx + 2].strip() if idx + 2 < len(parts) else ""
            if page_body:
                pages.append((page_num, page_body))
            idx += 3

    windows: list[dict[str, Any]] = []
    step = max(200, window_chars - overlap)
    for page_num, body in pages:
        clean = clean_bilingual_for_qa(body)
        if not clean:
            continue
        if len(clean) <= window_chars:
            windows.append({"page": page_num, "text": clean})
            continue
        pos = 0
        while pos < len(clean):
            chunk = clean[pos : pos + window_chars].strip()
            if chunk:
                windows.append({"page": page_num, "text": chunk})
            if pos + window_chars >= len(clean):
                break
            pos += step
    return windows


def _stem_simple(word: str) -> str:
    w = word.lower()
    for suf in ("ation", "ment", "ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def rank_windows(question: str, windows: list[dict[str, Any]], top_k: int = 6) -> list[tuple[float, dict[str, Any]]]:
    raw_tokens = [w for w in re.findall(r"[a-z0-9]{2,}", question.lower()) if w not in _STOPWORDS]
    if not raw_tokens:
        return [(0.0, w) for w in windows[:top_k]]

    expanded: list[tuple[str, float]] = []
    seen = set()
    for tok in raw_tokens:
        for variant, wt in [(tok, 3.0), (_stem_simple(tok), 2.2)]:
            if variant and variant not in seen:
                seen.add(variant)
                expanded.append((variant, wt))
        for syn in _QA_SYNONYMS.get(tok, []):
            if syn not in seen:
                seen.add(syn)
                expanded.append((syn, 2.0))

    scored = []
    for win in windows:
        low = win["text"].lower()
        score = 0.0
        for tok, wt in expanded:
            if tok in low:
                score += wt + (0.5 if len(tok) >= 6 else 0.0)
        if len(raw_tokens) >= 2 and " ".join(raw_tokens) in low:
            score += 4.5
        scored.append((score, win))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top_k]


_LEAKED_LABEL_RE = re.compile(
    r"\s+(?:Department(?:\s+Name)?|Organisation(?:\s+Name)?|Office(?:\s+Name)?|Contact\s+details\s+of|"
    r"Financial\s+Document\s+Indicating|MSE\s+Relaxation|Startup\s+Relaxation|"
    r"Bid\s+End\s+Date|Bid\s+Opening\s+Date|Estimated\s+Bid\s+Value|EMD\s+Amount|ePBG\s+Required)\b.*$",
    flags=re.IGNORECASE,
)


def _clean_extracted_span(span_text: str) -> str:
    txt = re.sub(r"\s+", " ", str(span_text or "")).strip(" :;,|-")
    txt = _LEAKED_LABEL_RE.sub("", txt).strip(" :;,|-")
    return txt


def answer_with_extractive_qa(question: str, raw_text: str, max_length: int = 384) -> dict[str, Any]:
    tokenizer, model, model_name = load_qa_model()
    windows = split_into_page_windows(raw_text)
    if not windows:
        return {
            "answer": "No readable document text provided.",
            "score": 0.0,
            "page": None,
            "model": model_name,
        }

    candidates = rank_windows(question, windows, top_k=6)
    best: dict[str, Any] = {"answer": "", "score": -1e9, "page": None, "snippet": ""}

    with torch.no_grad():
        for ret_score, win in candidates:
            inputs = tokenizer(
                question,
                win["text"],
                truncation="only_second",
                max_length=max_length,
                return_offsets_mapping=True,
                return_tensors="pt",
            )
            offsets = inputs.pop("offset_mapping")[0].tolist()
            out = model(**inputs)
            start_logits = out.start_logits[0]
            end_logits = out.end_logits[0]

            # Mask CLS (index 0) score to compare against null answer
            null_score = float((start_logits[0] + end_logits[0]).item())

            top_s = torch.topk(start_logits[1:], k=min(5, start_logits.size(0) - 1)).indices + 1
            top_e = torch.topk(end_logits[1:], k=min(5, end_logits.size(0) - 1)).indices + 1

            win_best_score = -1e9
            win_best_span = (0, 0)
            for s in top_s.tolist():
                for e in top_e.tolist():
                    if e < s or (e - s) > 48:
                        continue
                    sc = float((start_logits[s] + end_logits[e]).item()) - null_score
                    if sc > win_best_score:
                        win_best_score = sc
                        win_best_span = (s, e)

            combined_score = win_best_score + (ret_score * 1.4)
            if win_best_span[0] > 0 and combined_score > best["score"]:
                char_start = offsets[win_best_span[0]][0]
                char_end = offsets[win_best_span[1]][1]
                if char_end > char_start:
                    raw_span = win["text"][char_start:char_end]
                else:
                    raw_span = tokenizer.decode(
                        inputs["input_ids"][0][win_best_span[0] : win_best_span[1] + 1],
                        skip_special_tokens=True,
                    )
                ans = _clean_extracted_span(raw_span)
                if ans:
                    # Center snippet cleanly around the answer line
                    win_lines = [ln.strip() for ln in win["text"].splitlines() if ln.strip()]
                    ans_norm = re.sub(r"\s+", "", ans.lower())
                    hit_idx = next(
                        (i for i, ln in enumerate(win_lines) if ans_norm[:12] and ans_norm[:12] in re.sub(r"\s+", "", ln.lower())),
                        0,
                    )
                    lo = max(0, hit_idx - 1)
                    hi = min(len(win_lines), hit_idx + 2)
                    clean_snippet = " | ".join(win_lines[lo:hi])[:260]
                    best = {
                        "answer": ans,
                        "score": combined_score,
                        "raw_qa_score": win_best_score,
                        "ret_score": ret_score,
                        "page": win["page"],
                        "snippet": clean_snippet,
                    }

    if not best["answer"] or best.get("raw_qa_score", best["score"]) < -1.0:
        return {
            "answer": "Not found clearly in the uploaded document for that question.",
            "score": round(max(0.0, best["score"]), 3),
            "page": best["page"],
            "model": model_name,
        }

    # Normalize raw QA margin to 0..1 sigmoid confidence for display
    conf = float(torch.sigmoid(torch.tensor(best.get("raw_qa_score", best["score"]) / 4.0)).item())
    cite = f" (Page {best['page']})" if best["page"] else ""
    return {
        "answer": f"{best['answer']}{cite}",
        "raw_answer": best["answer"],
        "confidence": round(conf, 3),
        "page": best["page"],
        "snippet": best["snippet"],
        "model": model_name,
    }
