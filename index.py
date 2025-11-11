# index.py — Streamlit + Typesense
# Mobile-first UI, AC-scoped search, multi-word AND, Arabic-name variants fallback,
# one-click WhatsApp (logs + auto-open via components.html), cards-only fields (Elector, Rel, Relative, House).
# ASCII-only source.

import os, re, csv, json, urllib.parse, datetime as dt
from pathlib import Path
from typing import List, Tuple, Dict

import requests
from requests.exceptions import HTTPError
import streamlit as st
import streamlit.components.v1 as components  # <-- needed to execute JS

# ---------------- Env / Typesense ----------------
TYPESENSE_HOST = os.environ.get("TYPESENSE_HOST", "").rstrip("/")
TYPESENSE_KEY  = os.environ.get("TYPESENSE_SEARCH_KEY", "")
TYPESENSE_COLLECTION = (os.environ.get("TYPESENSE_COLLECTION", "voters") or "voters").strip()
assert TYPESENSE_HOST and TYPESENSE_KEY, "Please set TYPESENSE_HOST and TYPESENSE_SEARCH_KEY env vars."

# ---------------- Files / Logs -------------------
APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
LOGS_DIR = APP_DIR / "logs"
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

GLOBAL_LOG = LOGS_DIR / "searches.csv"
ACCEPTED_LOG = LOGS_DIR / "accepted.csv"

RELATION_LABELS = {"F":"Father","M":"Mother","W":"Wife","H":"Husband","O":"Other","S":"Son","D":"Daughter","B":"Brother","U":"Uncle"}

# ---------------- Page / CSS (mobile-first) -----------------
st.set_page_config(page_title="Goa Electoral Roll Search", layout="centered")

css = (
    "<style>"
    "body, .stApp {background:#0e1117;}"
    ".sticky-footer{position:fixed;bottom:0;left:0;right:0;padding:10px 16px;background:#0e1117;color:#a1a1a1;"
    "border-top:1px solid #2a2a2a;text-align:center;font-size:12px;}"
    ".search-card{background:#111418;border:1px solid #222;border-radius:12px;padding:12px;margin:8px 0;}"
    ".hit-card{background:#111418;border:1px solid #222;border-radius:12px;padding:12px;margin:12px 0;}"
    ".hit-title{font-weight:700;font-size:16px;margin-bottom:4px;}"
    ".hit-line{color:#c9c9c9;font-size:13px;margin:2px 0;}"
    "mark{background:#333333;color:#fff;border-radius:4px;padding:0 3px;}"
    ".actions{display:flex;justify-content:flex-end;margin-top:8px;}"
    "@media (max-width:680px){.actions{justify-content:stretch;}}"
    ".pager{display:flex;gap:8px;justify-content:center;margin:12px 0 64px;}"
    ".pager .stButton>button{min-width:120px;}"
    "</style>"
)
st.markdown(css, unsafe_allow_html=True)

# ---------------- Utilities ---------------------
def _ensure_csv_header(path: Path, header: List[str]) -> None:
    if not path.exists():
        with path.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(header)

def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D+", "", raw or "")
    if not digits: return ""
    if len(digits) == 10: return "+91" + digits
    if digits.startswith("91") and len(digits) == 12: return "+" + digits
    if digits.startswith("0") and len(digits) == 11: return "+91" + digits[1:]
    if digits.startswith("+"): return digits
    return "+" + digits

def log_search(active_label: str, phone: str, quick: str, adv_name: str, adv_house: str, adv_relative: str, found: int) -> None:
    _ensure_csv_header(GLOBAL_LOG, ["ts","label","phone","quick","name","house","relative","found"])
    with GLOBAL_LOG.open("a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([dt.datetime.now().isoformat(timespec="seconds"), active_label, phone, quick, adv_name, adv_house, adv_relative, found])

def log_accepted(record: dict, phone: str) -> None:
    _ensure_csv_header(ACCEPTED_LOG, ["ts","phone","id_card","elector_name","house_no","relation","relative_name"])
    with ACCEPTED_LOG.open("a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            dt.datetime.now().isoformat(timespec="seconds"),
            phone,
            record.get("id_card",""),
            record.get("elector_name",""),
            record.get("house_no",""),
            record.get("relation",""),
            record.get("relative_name",""),
        ])

def ts_get(params: dict, collection: str) -> dict:
    url = f"{TYPESENSE_HOST}/collections/{collection}/documents/search"
    hdr = {"X-TYPESENSE-API-KEY": TYPESENSE_KEY, "Accept": "application/json"}
    r = requests.get(url, headers=hdr, params=params, timeout=20)
    try:
        r.raise_for_status()
    except HTTPError:
        st.error("Typesense error {c} for:\n{u}\n\n{b}".format(c=r.status_code, u=url, b=r.text[:1000]))
        raise
    return r.json()

# ---------------- AC dropdown loader ----------------
def load_ac_list() -> List[Tuple[int, str]]:
    path = DATA_DIR / "2002 AC Goa - Assembly Constituencies.txt"
    if not path.exists(): raise FileNotFoundError("Missing ./data/2002 AC Goa - Assembly Constituencies.txt")
    ac_items: List[Tuple[int, str]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.lower().startswith("2002 ac goa"): continue
            if "-" in line:
                num_str, name = line.split("-", 1)
                num_str, name = num_str.strip(), name.strip()
                if num_str.isdigit(): ac_items.append((int(num_str), name))
    ac_items.sort(key=lambda x: x[0])
    return ac_items

AC_LIST = load_ac_list()
AC_LABELS = [f"{ac:02d} - {name}" for ac, name in AC_LIST]
AC_INDEX_BY_NUM = {ac: i for i, (ac, _) in enumerate(AC_LIST)}

# ---------------- Name variant helpers ----------------
_ARABIC_EQUIV: Dict[str, List[str]] = {
    "shaikh":["sheikh","shaik","sheik","shek","shykh"],
        "sheikh":["shaikh","shaik","sheik","shek","shykh"],
        "mohammed":["muhammad","mohammad","mohamed","muhammed"],
        "mohammad":["muhammad","mohammed","mohamed","muhammed"],
        "muhammad":["mohammad","mohammed","mohamed","muhammed"],
        "yousuf":["yusuf","yousif","yousef","youssef"],
        "yusuf":["yousuf","yousif","yousef","youssef"],
        "hussain":["husain","hussein","husein"],
        "husain":["hussain","hussein","husein"],
        "hussein":["hussain","husain","husein"],
        "husein":["hussain","husain","hussein"],
        "rahman":["rehman"], "ibrahim":["ebrahim"], "ayesha":["aisha","aysha"],
        "d'souza":["dsouza","de souza","desouza","de-souza"],
        "d'silva":["dsilva","de silva","da silva","desilva"],
        "d'mello":["dmello","de mello","de-mello","demello"],
        "d'costa":["dcosta","da costa","de costa","dacosta","decosta"],
        "d'cruz":["dcruz","da cruz","de cruz","dacruz","decruz"],
        "fernandes":["fernandez","fernandis","fernandese"],
        "rodrigues":["rodriguez","rodriguesh"],
        "pereira":["pereyra","periera","perera"],
        "noronha":["norona"], "carvalho":["carvallo","carvalo"],
        "gomes":["gomesh","gomis"], "albuquerque":["alburquerque","albuquerqe"],
        "mascarenhas":["maskarenhas","mascaranhas","maskarenes"],
        "sequeira":["siqueira","sequira"], "correia":["correa","corea"],
        "dias":["diaz","diasz"], "telles":["teles","telis"],
        "agustin":["agostin","agostinho","augustin"],
        "joao":["joão"], "inacio":["inácio"], "sebastiao":["sebastião"],
        "antonio":["antónio","antônio"], "francisco":["françisco"], "jose":["josé"],
        "prakash":["parkash"], "santosh":["santhosh"], "shankar":["sankar"],
        "vivek":["viveck"], "ganesh":["ganeshh"],
}

def tokenize(s: str) -> List[str]:
    return [t.lower() for t in re.findall(r"[A-Za-z0-9]+", s or "") if t]

def expand_token_variants(tok: str) -> List[str]:
    if tok in _ARABIC_EQUIV:
        return _ARABIC_EQUIV[tok]
    v = {tok}
    v.add(re.sub(r"ph", "f", tok))
    v.add(re.sub(r"f", "ph", tok))
    v.add(re.sub(r"([nrltd])es$", r"\1ez", tok))
    v.add(re.sub(r"([nrltd])ez$", r"\1es", tok))
    v.add(re.sub(r"^x", "z", tok))
    v.add(re.sub(r"^z", "x", tok))
    return [x for x in v if x]

def build_q_and_controls(quick: str, adv_name: str, adv_rel: str, mode: str):
    raw = (quick or "")
    if mode == "advanced":
        raw = " ".join([w for w in [adv_name or "", adv_rel or "", quick or ""] if w.strip()])
    toks = tokenize(raw)
    if len(toks) == 0:
        return "*", 0, [], []
    if len(toks) == 1:
        vars1 = expand_token_variants(toks[0])
        return " ".join(vars1), 1, toks, [vars1]
    per_tok_vars = [expand_token_variants(t) for t in toks]
    return " ".join(toks), len(toks), toks, per_tok_vars

# ---------------- Typesense Search (with variant fallback) ----------------
def ts_search(pdf_name: str, q: str, token_count: int, adv_house: str, exact: bool, page: int, per_page: int) -> dict:
    query_by = "elector_name,relative_name"
    filters = [f'pdf:={json.dumps(pdf_name)}']
    if adv_house:
        filters.append(f"house_no:={json.dumps(adv_house)}" if exact else f"house_no:{json.dumps(adv_house)}")
    params = {
        "q": q,
        "query_by": query_by,
        "query_by_weights": "2,1",
        "page": page,
        "per_page": per_page,
        "prefix": "true" if not exact else "false",
        "num_typos": 2,
        "min_len_1typo": 3,
        "min_len_2typo": 5,
        "prioritize_exact_match": "true",
        "search_cutoff_ms": 4000,
        "highlight_full_fields": query_by,
        "highlight_affix_num_tokens": 16,
        "exhaustive_search": "false",
        "sort_by": "_text_match:desc,page:asc,line_index:asc",
        "filter_by": " && ".join(filters),
        "drop_tokens_threshold": 0 if token_count >= 2 else 1,
        "typo_tokens_threshold": min(2, max(1, token_count)) if token_count else 1,
        "token_order": "unordered",
    }
    return ts_get(params, TYPESENSE_COLLECTION)

def typesense_search_with_fallback(pdf_name: str, quick: str, mode: str,
                                   adv_name: str, adv_rel: str, adv_house: str,
                                   exact: bool, page: int, per_page: int) -> dict:
    q, token_count, orig_toks, per_tok_vars = build_q_and_controls(quick, adv_name, adv_rel, mode)
    data = ts_search(pdf_name, q, token_count, adv_house if mode=="advanced" else "", exact, page, per_page)
    if page == 1 and token_count >= 2:
        hits = data.get("hits", [])
        if len(hits) < per_page:
            softened = []
            for i, tok in enumerate(orig_toks):
                vars_i = per_tok_vars[i] if i < len(per_tok_vars) else [tok]
                choice = vars_i[0] if vars_i else tok
                if choice == tok and len(vars_i) > 1:
                    choice = vars_i[1]
                softened.append(choice)
            q2 = " ".join(softened)
            data2 = ts_search(pdf_name, q2, token_count, adv_house if mode=="advanced" else "", exact, page, per_page)
            seen = set()
            merged = []
            for h in hits + data2.get("hits", []):
                doc = (h or {}).get("document", {})
                uid = doc.get("id") or f"{doc.get('pdf','')}-{doc.get('page','')}-{doc.get('line_index','')}"
                if uid not in seen:
                    seen.add(uid)
                    merged.append(h)
            data["hits"] = merged[:per_page]
    return data

# ---------------- Highlights + UI helpers ----------------
def _highlight_value(highlights, field: str, fallback: str) -> str:
    if not highlights: return fallback
    if isinstance(highlights, list):
        for item in highlights:
            try:
                if item.get("field") == field:
                    return item.get("value", fallback)
            except AttributeError:
                continue
        return fallback
    if isinstance(highlights, dict):
        node = highlights.get(field)
        if isinstance(node, dict): return node.get("value", fallback)
        if isinstance(node, list) and node:
            first = node[0]
            if isinstance(first, dict): return first.get("value", fallback)
        node2 = highlights.get("highlight") if "highlight" in highlights else None
        if isinstance(node2, dict):
            inner = node2.get(field)
            if isinstance(inner, dict): return inner.get("value", fallback)
            if isinstance(inner, list) and inner:
                first = inner[0]
                if isinstance(first, dict): return first.get("value", fallback)
    return fallback

def hit_card_html(rec: dict, highlights) -> str:
    title = _highlight_value(highlights, "elector_name", rec.get("elector_name", ""))
    rel_code = rec.get("relation","")
    rel = RELATION_LABELS.get(rel_code, rel_code)
    rel_line = _highlight_value(highlights, "relative_name", rec.get("relative_name",""))
    house = rec.get("house_no","")
    html = (
        "<div class='hit-card'>"
        + "<div class='hit-title'>" + title + "</div>"
        + "<div class='hit-line'><b>Rel:</b> " + rel + "</div>"
        + "<div class='hit-line'><b>Relative:</b> " + rel_line + "</div>"
        + "<div class='hit-line'><b>House:</b> " + house + "</div>"
        + "</div>"
    )
    return html

def make_key(rec: dict, index: int) -> str:
    base = rec.get("id_card") or rec.get("id") or rec.get("sr_no") or (rec.get("elector_name","") + "_" + rec.get("house_no",""))
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", str(base or "x"))
    return f"{index:04d}_{base}"

def build_wa_text(rec: dict, ac_name: str, ac_no: int) -> str:
    elector = rec.get("elector_name","")
    rel_code = rec.get("relation","")
    rel_full = RELATION_LABELS.get(rel_code, rel_code)
    rel_name = rec.get("relative_name","")
    srno = rec.get("sr_no","")
    part_no = rec.get("part_no") or rec.get("part") or ""
    lines = [
        "Details of the Elector in Electoral Roll of the last SIR in 2002:",
        f"Elector Name: {elector}",
        f"Relative's Name: {rel_name}",
        f"Relationship: {rel_full}",
        "State Name: Goa",
        f"AC Name: {ac_name}",
        f"AC No: {ac_no}",
        f"Part No: {part_no or '—'}",
        f"Sr. No.: {srno}",
    ]
    return "\n".join(lines)

def open_wa(url: str) -> None:
    # Use components.html to execute JS. This runs within the click handler context,
    # so most mobile browsers allow opening a new tab.
    components.html(f"<script>window.open('{url}', '_blank');</script>", height=0, width=0)

# ---------------- Session Defaults ----------------
defaults = {
    "quick_query": "",
    "adv_name": "", "adv_house": "", "adv_relative": "",
    "exact_words": False,
    "page_size": 25, "page_index": 1,
    "phone": "",
    "active_query": None,
    "total_found": 0,
    "matches": [],
    "view_mode": "Cards",
}
for k, v in defaults.items():
    if k not in st.session_state: st.session_state[k] = v

# ---------------- Search Panel (top) ----------------
with st.container():
    st.markdown("<div class='search-card'><b>Search</b></div>", unsafe_allow_html=True)
    default_ac = 15
    default_index = AC_INDEX_BY_NUM.get(default_ac, 0)
    ac_label = st.selectbox("Assembly Constituency (AC)", options=AC_LABELS, index=default_index)
    sel_num = int(ac_label.split("-", 1)[0])
    sel_name = ac_label.split("-", 1)[1].strip()
    pdf_name = f"S05A{sel_num:02d}.pdf"
    st.caption(f"Searching only in: {pdf_name} ({sel_name})")

    st.text_input("Quick search (name: words must all match)", key="quick_query", placeholder="e.g. mohamad hussain")
    with st.expander("Advanced filters"):
        st.text_input("Elector name", key="adv_name")
        st.text_input("House number", key="adv_house")
        st.text_input("Relative name", key="adv_relative")
        st.checkbox("Exact words only (filters)", key="exact_words")

    c1, c2, c3 = st.columns([2,2,2])
    with c1:
        st.selectbox("Per page", options=[10, 25, 50, 100],
                     index=[10, 25, 50, 100].index(st.session_state.page_size) if st.session_state.page_size in [10, 25, 50, 100] else 1,
                     key="page_size")
    with c2:
        st.text_input("WhatsApp number (for sending)", key="phone", placeholder="e.g. 9876543210")
    with c3:
        st.radio("View", ["Cards", "Table"], horizontal=True, key="view_mode")

    run = st.button("Search", use_container_width=True)

# ---------------- Execute search on "run" ---------
if run:
    quick = (st.session_state.quick_query or "").strip()
    advn  = (st.session_state.adv_name or "").strip()
    advr  = (st.session_state.adv_relative or "").strip()
    advh  = (st.session_state.adv_house or "").strip()
    exact = bool(st.session_state.exact_words)
    per_page = int(st.session_state.page_size)

    mode = "advanced" if (advn or advr or advh or exact) else "global"

    data = typesense_search_with_fallback(
        pdf_name=pdf_name, quick=quick, mode=mode,
        adv_name=advn, adv_rel=advr, adv_house=advh,
        exact=exact, page=1, per_page=per_page
    )
    hits  = data.get("hits", [])
    found = int(data.get("found", len(hits)))

    st.session_state.page_index = 1
    st.session_state.total_found = found
    st.session_state.active_query = {
        "mode": mode, "pdf_name": pdf_name, "quick": quick,
        "adv_name": advn, "adv_rel": advr, "adv_house": advh,
        "exact": exact, "per_page": per_page,
    }
    st.session_state.matches = hits
    log_search("default", normalize_phone(st.session_state.phone), quick, advn, advh, advr, len(hits))

# ---------------- Per-page change handling --------
if st.session_state.active_query:
    aq = st.session_state.active_query
    if int(st.session_state.page_size) != int(aq.get("per_page", st.session_state.page_size)):
        aq["per_page"] = int(st.session_state.page_size)
        st.session_state.page_index = 1
        data = typesense_search_with_fallback(
            pdf_name=aq["pdf_name"], quick=aq["quick"], mode=aq["mode"],
            adv_name=aq["adv_name"], adv_rel=aq["adv_rel"], adv_house=aq["adv_house"],
            exact=aq["exact"], page=1, per_page=aq["per_page"]
        )
        st.session_state.total_found = int(data.get("found", len(data.get("hits", []))))
        st.session_state.matches = data.get("hits", [])

# ---------------- Render results ------------------
matches: List[dict] = []
page = int(st.session_state.page_index)
total = int(st.session_state.total_found or 0)
per_page = int(st.session_state.active_query["per_page"]) if st.session_state.active_query else int(st.session_state.page_size)

if st.session_state.get("active_query"):
    if not st.session_state.get("matches") or page != 1:
        aq = st.session_state.active_query
        data = typesense_search_with_fallback(
            pdf_name=aq["pdf_name"], quick=aq["quick"], mode=aq["mode"],
            adv_name=aq["adv_name"], adv_rel=aq["adv_rel"], adv_house=aq["adv_house"],
            exact=aq["exact"], page=page, per_page=per_page
        )
        st.session_state.matches = data.get("hits", [])
        st.session_state.total_found = int(data.get("found", st.session_state.total_found))
    matches = st.session_state.matches or []

total_pages = max(1, (total + per_page - 1) // per_page) if (total and per_page) else 1

if matches:
    st.write("Page {0} / {1} • {2} results".format(page, total_pages, total))

    phone = normalize_phone(st.session_state.phone)

    if st.session_state.view_mode == "Table":
        st.write("**Elector | Rel | Relative | House**")
        for idx, hit in enumerate(matches):
            rec = hit.get("document", {})
            rel = RELATION_LABELS.get(rec.get("relation",""), rec.get("relation",""))
            cols = st.columns([5,2,5,3,3])  # elector | rel | relative | house | action
            cols[0].markdown(rec.get("elector_name",""))
            cols[1].markdown(rel)
            cols[2].markdown(rec.get("relative_name",""))
            cols[3].markdown(rec.get("house_no",""))
            with cols[4]:
                k = make_key(rec, idx)
                label = "Send on WhatsApp" if phone else "Enter number to send on WhatsApp"
                if st.button(label, key=f"wa_tbl_{k}", use_container_width=True, disabled=not bool(phone)):
                    log_accepted(rec, phone)
                    msg = build_wa_text(rec, ac_name=sel_name, ac_no=sel_num)
                    wa_txt = urllib.parse.quote(msg)
                    wa_url = "https://wa.me/{0}/?text={1}".format(phone.replace("+",""), wa_txt)
                    open_wa(wa_url)  # <-- open new tab
    else:
        for idx, hit in enumerate(matches):
            rec = hit.get("document", {})
            highlights = hit.get("highlights") or hit.get("highlight") or {}
            st.markdown(hit_card_html(rec, highlights), unsafe_allow_html=True)
            k = make_key(rec, idx)
            label = "Send on WhatsApp" if phone else "Enter number to send on WhatsApp"
            if st.button(label, key=f"wa_card_{k}", use_container_width=True, disabled=not bool(phone)):
                log_accepted(rec, phone)
                msg = build_wa_text(rec, ac_name=sel_name, ac_no=sel_num)
                wa_txt = urllib.parse.quote(msg)
                wa_url = "https://wa.me/{0}/?text={1}".format(phone.replace("+",""), wa_txt)
                open_wa(wa_url)  # <-- open new tab
else:
    if st.session_state.get("active_query"):
        st.info("No results for this page. Try different filters.")

# ---------------- Pagination Controls (centered, mobile-friendly) -------------
if st.session_state.get("active_query") and total_pages > 1:
    pcols = st.columns(2)
    with pcols[0]:
        if st.button("< Prev", disabled=(page <= 1), use_container_width=True, key=f"prev_{page}"):
            st.session_state.page_index = page - 1
            st.session_state.matches = []
            st.rerun()
    with pcols[1]:
        if st.button("Next >", disabled=(page >= total_pages), use_container_width=True, key=f"next_{page}"):
            st.session_state.page_index = page + 1
            st.session_state.matches = []
            st.rerun()

# ---------------- Footer --------------------------
st.markdown("<div class='sticky-footer'>(c) 2025 - Community search tool.</div>", unsafe_allow_html=True)
