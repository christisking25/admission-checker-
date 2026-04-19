"""
data_loader.py — Parses and unifies 4 years of admission data + CUDO official grade band data.

Crowdsourced file formats:
  2025-26  ~/Downloads/data__1_.numbers       → numbers-parser (col 2=uni, 4=prog, 5=dec, 6=avg)
  2024-25  ~/Desktop/data (2024-2025).csv     → same column layout, CSV export
  2023-24  ~/Desktop/Data (2023-2024).csv     → Google Form (uni/prog free-text, Acceptance Average)
  2022-23  ~/Desktop/Date (2022-2023.pdf      → pdfplumber table (col 1=prog, 2=uni, 3=avg%, 7=dec)

CUDO data:
  ~/Desktop/ontario_university_grade_bands.csv
  Council of Ontario Universities grade-band aggregate data, 2005–2022.
  Each row is (university, grade_band_min, grade_band_max, percent_of_students, year, program_category).
  All records are university-wide admitted students ("Overall" program, offers only).
"""

import re
from pathlib import Path
from collections import defaultdict

import pandas as pd
import pdfplumber
from numbers_parser import Document

# ── Year configuration ────────────────────────────────────────────────────────

YEAR_CONFIGS = [
    {
        'year': '2025-26', 'weight': 1.00,
        'path': Path.home() / 'Downloads/data__1_.numbers',
        'format': 'numbers',
    },
    {
        'year': '2024-25', 'weight': 0.65,
        'path': Path.home() / 'Desktop/data (2024-2025).csv',
        'format': 'csv_numbers',
    },
    {
        'year': '2023-24', 'weight': 0.40,
        'path': Path.home() / 'Desktop/Data (2023-2024).csv',
        'format': 'csv_form',
    },
    {
        'year': '2022-23', 'weight': 0.20,
        'path': Path.home() / 'Desktop/Date (2022-2023.pdf',
        'format': 'pdf',
    },
]

YEAR_ORDER = ['2025-26', '2024-25', '2023-24', '2022-23']

# ── CUDO configuration ────────────────────────────────────────────────────────

CUDO_PATH = Path.home() / 'Desktop/ontario_university_grade_bands.csv'

# Midpoint representative average for each grade band
_BAND_MIDPOINTS: dict[tuple[int, int], float] = {
    (0,   69):  67.0,
    (70,  74):  72.0,
    (75,  79):  77.0,
    (80,  84):  82.0,
    (85,  89):  87.0,
    (90,  94):  92.0,
    (95, 100):  96.5,
}

# Year weight schedule for CUDO data (older = less weight)
_CUDO_YEAR_WEIGHTS: dict[int, float] = {
    2022: 0.35, 2021: 0.30, 2020: 0.25, 2019: 0.20,
    2018: 0.15, 2017: 0.12, 2016: 0.10, 2015: 0.08,
    2014: 0.07, 2013: 0.06,
}
_CUDO_DEFAULT_YEAR_WEIGHT = 0.05  # 2012 and earlier

# ── Normalization maps ────────────────────────────────────────────────────────
# Keys: lowercase, stripped. Values: exact canonical display names.

UNIVERSITY_MAP = {
    # Toronto Metropolitan
    "tmu": "Toronto Metropolitan University",
    "ryerson": "Toronto Metropolitan University",
    "toronto metropolitan": "Toronto Metropolitan University",
    "toronto metropolitan university": "Toronto Metropolitan University",
    "toronto metropolitan university (formerly ryerson)": "Toronto Metropolitan University",
    "ryerson university": "Toronto Metropolitan University",

    # UofT St George
    "uoft - sg": "University of Toronto (St. George)",
    "uoft sg": "University of Toronto (St. George)",
    "uoft st george": "University of Toronto (St. George)",
    "utsg": "University of Toronto (St. George)",
    "uoft": "University of Toronto (St. George)",
    "u of t": "University of Toronto (St. George)",
    "university of toronto": "University of Toronto (St. George)",
    "uoft st. george": "University of Toronto (St. George)",
    "u of toronto": "University of Toronto (St. George)",
    "university of toronto - st george": "University of Toronto (St. George)",
    "university of toronto - st. george": "University of Toronto (St. George)",
    "university of toronto st george": "University of Toronto (St. George)",
    "university of toronto st. george": "University of Toronto (St. George)",
    "university of toronto st.g": "University of Toronto (St. George)",

    # UTM
    "utm": "University of Toronto (Mississauga)",
    "uoft mississauga": "University of Toronto (Mississauga)",
    "uoft - mississauga": "University of Toronto (Mississauga)",
    "uoft - ms": "University of Toronto (Mississauga)",
    "mississauga": "University of Toronto (Mississauga)",
    "uoft missisauga": "University of Toronto (Mississauga)",
    "uoft missis sauga": "University of Toronto (Mississauga)",
    "university of toronto mississauga": "University of Toronto (Mississauga)",
    "university of toronto-mississauga": "University of Toronto (Mississauga)",
    "university of toronto - mississauga": "University of Toronto (Mississauga)",

    # UTSC
    "utsc": "University of Toronto (Scarborough)",
    "uoft scarborough": "University of Toronto (Scarborough)",
    "uoft - sc": "University of Toronto (Scarborough)",
    "uoft - scarborough": "University of Toronto (Scarborough)",
    "university of toronto scarborough": "University of Toronto (Scarborough)",
    "university of toronto - scarborough": "University of Toronto (Scarborough)",

    # Ottawa  (including PDF leading-paren artifacts and CUDO French variants)
    "uottawa": "University of Ottawa",
    "ottawa": "University of Ottawa",
    "university of ottawa": "University of Ottawa",
    "unversity of ottawa": "University of Ottawa",
    "ottawa university": "University of Ottawa",
    "u of ottawa": "University of Ottawa",
    "u ottawa": "University of Ottawa",
    ")university of ottawa": "University of Ottawa",
    "ottawa - saint-paul, université": "University of Ottawa",
    "ottawa - saint-paul": "University of Ottawa",
    "université d'ottawa": "University of Ottawa",

    # Queens
    "queen's": "Queen's University",
    "queens": "Queen's University",
    "queens university": "Queen's University",
    "queen's university": "Queen's University",
    "queen s university": "Queen's University",
    "queen's university at kingston": "Queen's University",
    "queens university at kingston": "Queen's University",

    # Waterloo  (including PDF leading-paren artifacts)
    "waterloo": "University of Waterloo",
    "uwaterloo": "University of Waterloo",
    "university of waterloo": "University of Waterloo",
    "uiversity of waterloo": "University of Waterloo",
    "waterloo campus": "University of Waterloo",
    "u of waterloo": "University of Waterloo",
    ")university of waterloo": "University of Waterloo",

    # Western Huron
    "western - huron": "Western University (Huron)",
    "huron": "Western University (Huron)",
    "western huron": "Western University (Huron)",
    "huron university college": "Western University (Huron)",
    "western - huron university college": "Western University (Huron)",

    # Western Kings
    "western - kings": "Western University (King's)",
    "western - king's": "Western University (King's)",
    "kings": "Western University (King's)",
    "western kings": "Western University (King's)",
    "western - kings college": "Western University (King's)",
    "king's university college": "Western University (King's)",
    "kings university college": "Western University (King's)",
    "western - king's university college": "Western University (King's)",

    # Western Brescia (CUDO)
    "western - brescia university college": "Western University (Brescia)",
    "brescia university college": "Western University (Brescia)",
    "brescia": "Western University (Brescia)",

    # Western main (CUDO uses "Western - Main Campus")
    "western": "Western University",
    "western university": "Western University",
    "uwo": "Western University",
    "university of western ontario": "Western University",
    "western - main campus": "Western University",

    # Laurier
    "laurier": "Wilfrid Laurier University",
    "wilfrid laurier": "Wilfrid Laurier University",
    "wlu": "Wilfrid Laurier University",
    "wilfrid laurier university": "Wilfrid Laurier University",

    # McMaster
    "mcmaster": "McMaster University",
    "mac": "McMaster University",
    "mcmaster university": "McMaster University",

    # York
    "york": "York University",
    "york university": "York University",
    "yorku": "York University",

    # Carleton
    "carleton": "Carleton University",
    "carleton university": "Carleton University",
    "carleton university gr. 12 mid": "Carleton University",

    # Guelph
    "guelph": "University of Guelph",
    "university of guelph": "University of Guelph",
    "uofguelph": "University of Guelph",

    # Guelph-Humber (keep separate)
    "guelph-humber": "Guelph-Humber",
    "university of guelph - humber": "Guelph-Humber",
    "university of guelph-humber": "Guelph-Humber",
    "guelph humber": "Guelph-Humber",

    # McGill
    "mcgill": "McGill University",
    "mcgill university": "McGill University",

    # Brock
    "brock": "Brock University",
    "brock university": "Brock University",

    # Ontario Tech
    "ontario tech": "Ontario Tech University",
    "ontariotech": "Ontario Tech University",
    "uoit": "Ontario Tech University",
    "ontario tech university": "Ontario Tech University",
    "university of ontario institute of technology": "Ontario Tech University",

    # Trent
    "trent": "Trent University",
    "trent university": "Trent University",
    "trent peterborough": "Trent University",
    "trent university (both campuses)": "Trent University",

    # UBC
    "ubc": "University of British Columbia",
    "ubcv": "University of British Columbia",
    "university of british columbia": "University of British Columbia",

    # Others
    "ucalgary": "University of Calgary",
    "university of calgary": "University of Calgary",
    "calgary": "University of Calgary",
    "unb": "University of New Brunswick",
    "university of new brunswick": "University of New Brunswick",
    "uvic": "University of Victoria",
    "uvic ": "University of Victoria",
    "university of victoria": "University of Victoria",
    "uofalberta": "University of Alberta",
    "university of alberta": "University of Alberta",
    "alberta": "University of Alberta",
    "dal": "Dalhousie University",
    "dalhousie": "Dalhousie University",
    "dalhousie university": "Dalhousie University",
    "rmc": "Royal Military College of Canada",
    "royal military college": "Royal Military College of Canada",
    "royal military college of canada": "Royal Military College of Canada",
    "windsor": "University of Windsor",
    "university of windsor": "University of Windsor",
    "concordia": "Concordia University",
    "concordia university": "Concordia University",
    "lakehead": "Lakehead University",
    "lakehead university": "Lakehead University",
    "nipissing": "Nipissing University",
    "nipissing university": "Nipissing University",
    "laurentian": "Laurentian University",
    "laurentian university": "Laurentian University",
    "laurentienne": "Laurentian University",
    "acadia": "Acadia University",
    "acadia university": "Acadia University",
    "mount allison": "Mount Allison University",
    "mount allison university": "Mount Allison University",
    "memorial university": "Memorial University",
    "memorial university of newfoundland": "Memorial University",
    "ocad": "OCAD University",
    "ocad university": "OCAD University",
    "sfu": "Simon Fraser University",
    "simon fraser university": "Simon Fraser University",

    # International
    "harvard": "Harvard University",
    "harvard university": "Harvard University",
    "mit": "Massachusetts Institute of Technology (MIT)",
    "massachusetts institute of technology": "Massachusetts Institute of Technology (MIT)",
    "nyu": "New York University",
    "new york university": "New York University",
    "columbia": "Columbia University",
    "columbia university": "Columbia University",
    "brown": "Brown University",
    "brown university": "Brown University",
    "cornell": "Cornell University",
    "cornell university": "Cornell University",
    "arizona state": "Arizona State University",
    "arizona state university": "Arizona State University",
    "boston university": "Boston University",
    "king's college london": "King's College London",
    "kings college london": "King's College London",
    "embry-riddle aeronautical university": "Embry-Riddle Aeronautical University",
}

PROGRAM_MAP = {
    "rotman": "Rotman Commerce",
    "rotman commerce": "Rotman Commerce",
    "bmos": "Management & Organizational Studies (BMOS)",
    "management & organizational studies": "Management & Organizational Studies (BMOS)",
    "management and organizational studies": "Management & Organizational Studies (BMOS)",
    "management & org studies": "Management & Organizational Studies (BMOS)",
    "mgmt & org studies": "Management & Organizational Studies (BMOS)",
    "management and organizational studies (bmos)": "Management & Organizational Studies (BMOS)",
    "management & organizational studies (bmos)": "Management & Organizational Studies (BMOS)",
    "bba": "Business Administration (BBA)",
    "business administration": "Business Administration (BBA)",
    "business admin": "Business Administration (BBA)",
    "honours business administration": "Business Administration (BBA)",
    "business administration (bba)": "Business Administration (BBA)",
    "afm": "Accounting & Financial Management (AFM)",
    "accounting and financial management": "Accounting & Financial Management (AFM)",
    "accounting & financial management": "Accounting & Financial Management (AFM)",
    "accounting and financial mgmt": "Accounting & Financial Management (AFM)",
    "accounting & financial management (afm)": "Accounting & Financial Management (AFM)",
    "cs": "Computer Science",
    "comp sci": "Computer Science",
    "computer science": "Computer Science",
    "comp sci (bsc)": "Computer Science",
    "social sciences": "Social Sciences",
    "social science": "Social Sciences",
    "social sci": "Social Sciences",
    "life sciences": "Life Sciences",
    "life science": "Life Sciences",
    "life sci": "Life Sciences",
    "honours life sciences": "Life Sciences",
    "engineering science": "Engineering Science",
    "eng sci": "Engineering Science",
    "engineering sci": "Engineering Science",
    "computer engineering": "Computer Engineering",
    "comp eng": "Computer Engineering",
    "btm": "Business Technology Management (BTM)",
    "business technology management": "Business Technology Management (BTM)",
    "business tech management": "Business Technology Management (BTM)",
    "business technology mgmt": "Business Technology Management (BTM)",
    "business technology management (btm)": "Business Technology Management (BTM)",
    "mef": "Management Economics & Finance (MEF)",
    "management economics and finance": "Management Economics & Finance (MEF)",
    "management economics & finance": "Management Economics & Finance (MEF)",
    "management economics & finance (co-op option)": "Management Economics & Finance (MEF)",
    "management economics & finance (mef)": "Management Economics & Finance (MEF)",
    "ivey aeo": "Ivey AEO",
    "ivey": "Ivey AEO",
    "ivey hba": "Ivey AEO",
    "ivey aeo ": "Ivey AEO",
    "cs + ivey aeo": "Ivey AEO",
    "bmos and ivey aeo": "Ivey AEO",
    "western bmos +ivey": "Ivey AEO",
    "management and ivey": "Ivey AEO",
    "ibiomed": "iBioMed (McMaster)",
    "ibio med": "iBioMed (McMaster)",
    "ibbiomed": "iBioMed (McMaster)",
    "integrated biomedical engineering and health sciences": "iBioMed (McMaster)",
    "integrated biomedical engineering & health sciences": "iBioMed (McMaster)",
    "integrated biomedical engineering & health sciences (co-op)": "iBioMed (McMaster)",
    "health sciences": "Health Sciences",
    "health science": "Health Sciences",
    "health sci": "Health Sciences",
    "helath science": "Health Sciences",
    "medical sciences": "Medical Sciences",
    "medical science": "Medical Sciences",
    "med sci": "Medical Sciences",
    "schulich bba": "Schulich BBA",
    "schulich": "Schulich BBA",
    "bba (schulich)": "Schulich BBA",
    "bba - schulich": "Schulich BBA",
    "papm": "Public Affairs & Policy Management (PAPM)",
    "public affairs and policy management": "Public Affairs & Policy Management (PAPM)",
    "public affairs & policy management": "Public Affairs & Policy Management (PAPM)",
    "public affairs & policy management (papm)": "Public Affairs & Policy Management (PAPM)",
    "mechanical engineering": "Mechanical Engineering",
    "mech eng": "Mechanical Engineering",
    "mechanical eng": "Mechanical Engineering",
    "civil engineering": "Civil Engineering",
    "civil eng": "Civil Engineering",
    "electrical engineering": "Electrical Engineering",
    "elec eng": "Electrical Engineering",
    "ee": "Electrical Engineering",
    "software engineering": "Software Engineering",
    "soft eng": "Software Engineering",
    "swe": "Software Engineering",
    "kinesiology": "Kinesiology",
    "kin": "Kinesiology",
    "kinesiology and health science": "Kinesiology",
    "kinesiology & health science": "Kinesiology",
    "nursing": "Nursing",
    "bscn": "Nursing",
    "nursing (direct entry)": "Nursing",
    "biochemistry": "Biochemistry",
    "biochem": "Biochemistry",
    "psychology": "Psychology",
    "psych": "Psychology",
    "economics": "Economics",
    "commerce": "Commerce",
    "humanities": "Humanities",
    "political science": "Political Science",
    "poli sci": "Political Science",
    "life sciences (biomedical science)": "Life Sciences",
    "honours science": "Science",
    "general science": "Science",
    "science": "Science",
    "engineering": "Engineering",
    "general engineering": "Engineering",
    "business i": "Business I (McMaster)",
    "business 1": "Business I (McMaster)",
    "hb1": "Business I (McMaster)",
}

# ── OCR garbage detection ─────────────────────────────────────────────────────

def _is_garbled(name: str) -> bool:
    """
    Return True if name contains OCR-scrambled text patterns.
    Splits on BOTH spaces and hyphens so legitimate hyphenated names
    like 'Guelph-Humber' are not falsely flagged.
    """
    words = re.split(r'[\s\-]', name)
    for word in words:
        letters = re.sub(r"[^a-zA-Z]", "", word)
        if len(letters) < 4:
            continue
        if re.match(r'^[Mm][ac]', letters):
            continue
        if re.search(r'[a-z][A-Z]', letters):
            return True
        if re.search(r'^[A-Z]{2}[a-z]', letters):
            return True
    return False


# ── Change tracking (reset each run) ─────────────────────────────────────────

_uni_changes:  list[tuple[str, str]] = []
_prog_changes: list[tuple[str, str]] = []


# ── Normalization functions ───────────────────────────────────────────────────

def normalize_university(raw: str | None) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    if not s or s.lower() in ('nan', 'none', ''):
        return None
    cleaned = s.lower()
    result = UNIVERSITY_MAP.get(cleaned, s)
    if result != s:
        _uni_changes.append((s, result))
    return result


def normalize_program(raw: str | None) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    if not s or s.lower() in ('nan', 'none', ''):
        return None
    cleaned = s.lower()
    result = PROGRAM_MAP.get(cleaned, s)
    if result != s:
        _prog_changes.append((s, result))
    return result


# ── Decision normalization ────────────────────────────────────────────────────

_OFFER_TERMS    = {'offer', 'accepted', 'accept', 'acceptance', 'admitted', 'admit'}
_REJECT_TERMS   = {'rejected', 'rejection', 'reject', 'denied'}
_WAITLIST_TERMS = {'waitlisted', 'waitlist', 'wait list', 'wait listed', 'wait-listed', 'waitlised'}
_DEFER_TERMS    = {'deferred', 'defer', 'deferral', 'deffered'}


def normalize_decision(raw: str | None) -> str | None:
    if not raw:
        return None
    d = str(raw).strip().lower()
    if d in ('nan', 'none', ''):
        return None
    if d in _OFFER_TERMS:    return 'offer'
    if d in _REJECT_TERMS:   return 'rejection'
    if d in _WAITLIST_TERMS: return 'waitlist'
    if d in _DEFER_TERMS:    return 'deferred'
    for t in _OFFER_TERMS:
        if t in d: return 'offer'
    for t in _REJECT_TERMS:
        if t in d: return 'rejection'
    for t in _WAITLIST_TERMS:
        if t in d: return 'waitlist'
    for t in _DEFER_TERMS:
        if t in d: return 'deferred'
    return None


def parse_avg(raw) -> float | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if s.lower() in ('nan', 'none', ''):
        return None
    try:
        v = float(s.replace('%', '').strip())
        return round(v, 2) if 50 <= v <= 100 else None
    except (ValueError, AttributeError):
        pass
    m = re.search(r'\b(\d{2,3}(?:\.\d{1,3})?)\b', s)
    if m:
        try:
            v = float(m.group(1))
            return round(v, 2) if 50 <= v <= 100 else None
        except ValueError:
            pass
    return None


def _strip_uni_prefix(program: str, uni_raw: str) -> str:
    p = program.strip()
    u = str(uni_raw).strip()
    for prefix in [u, u.replace(' University', ''), u.replace(' University', '') + 'U']:
        if p.lower().startswith(prefix.lower()):
            remainder = p[len(prefix):].strip(' -:,')
            if len(remainder) >= 3:
                return remainder
    return p


# ── Individual file parsers ───────────────────────────────────────────────────

def _parse_numbers(cfg: dict, errors: list) -> list[dict]:
    records = []
    year, weight = cfg['year'], cfg['weight']
    try:
        from numbers_parser import Document as _Doc
        doc = _Doc(str(cfg['path']))
        table = doc.sheets[0].tables[0]
        for i, row in enumerate(table.rows()):
            if i == 0:
                continue
            try:
                uni_raw  = row[2].value
                prog_raw = row[4].value or row[3].value
                dec_raw  = row[5].value
                avg_raw  = row[6].value
                if not uni_raw:
                    continue
                uni  = normalize_university(str(uni_raw).strip())
                prog = normalize_program(str(prog_raw or '').strip())
                dec  = normalize_decision(str(dec_raw or '').strip())
                avg  = parse_avg(avg_raw)
                if uni and prog and dec and avg is not None:
                    records.append(dict(university=uni, program=prog, average=avg,
                                        decision=dec, year=year, weight=weight,
                                        source='crowdsourced'))
                elif uni_raw:
                    errors.append(f'[{year}] row {i}: uni={uni!r} prog={prog!r} dec={dec!r} avg={avg}')
            except Exception as exc:
                errors.append(f'[{year}] row {i}: {exc}')
    except Exception as exc:
        errors.append(f'[{year}] file error: {exc}')
    return records


def _parse_csv_numbers_format(cfg: dict, errors: list) -> list[dict]:
    records = []
    year, weight = cfg['year'], cfg['weight']
    try:
        df = pd.read_csv(str(cfg['path']), header=0, dtype=str)
        for i, row in df.iterrows():
            try:
                uni_raw = row.iloc[2]
                if pd.isna(uni_raw) or str(uni_raw).strip().lower() in ('nan', ''):
                    continue
                p4 = row.iloc[4]
                p3 = row.iloc[3]
                prog_raw = p4 if (not pd.isna(p4) and str(p4).strip().lower() not in ('nan', '')) else p3
                dec_raw  = row.iloc[5]
                avg_raw  = row.iloc[6]
                uni  = normalize_university(str(uni_raw).strip())
                prog = normalize_program(str(prog_raw or '').strip())
                dec  = normalize_decision(str(dec_raw or '').strip())
                avg  = parse_avg(avg_raw)
                if uni and prog and dec and avg is not None:
                    records.append(dict(university=uni, program=prog, average=avg,
                                        decision=dec, year=year, weight=weight,
                                        source='crowdsourced'))
                else:
                    errors.append(f'[{year}] row {i}: uni={uni!r} prog={prog!r} dec={dec!r} avg={avg}')
            except Exception as exc:
                errors.append(f'[{year}] row {i}: {exc}')
    except Exception as exc:
        errors.append(f'[{year}] file error: {exc}')
    return records


def _parse_csv_form_format(cfg: dict, errors: list) -> list[dict]:
    records = []
    year, weight = cfg['year'], cfg['weight']
    try:
        df = pd.read_csv(str(cfg['path']), header=0, dtype=str)
        for i, row in df.iterrows():
            try:
                uni_raw  = row.get('What university did you apply to?', None)
                prog_raw = row.get('What program did you apply to?', None)
                dec_raw  = row.get('Were you accepted, rejected, waitlisted or deferred?', None)

                if pd.isna(uni_raw) or str(uni_raw).strip().lower() in ('nan', ''):
                    continue

                avg = None
                for col in ['Acceptance Average', 'Grade 12 Final Average', 'Grade 12 Midterm Average']:
                    v = parse_avg(row.get(col))
                    if v is not None:
                        avg = v
                        break

                uni  = normalize_university(str(uni_raw).strip())
                prog_stripped = _strip_uni_prefix(str(prog_raw or '').strip(), uni_raw)
                prog = normalize_program(prog_stripped)
                dec  = normalize_decision(str(dec_raw or '').strip())

                if uni and prog and len(prog) >= 2 and dec and avg is not None:
                    records.append(dict(university=uni, program=prog, average=avg,
                                        decision=dec, year=year, weight=weight,
                                        source='crowdsourced'))
                else:
                    errors.append(f'[{year}] row {i}: uni={uni!r} prog={str(prog_stripped)[:30]!r} dec={dec!r} avg={avg}')
            except Exception as exc:
                errors.append(f'[{year}] row {i}: {exc}')
    except Exception as exc:
        errors.append(f'[{year}] file error: {exc}')
    return records


def _parse_pdf(cfg: dict, errors: list) -> list[dict]:
    records = []
    year, weight = cfg['year'], cfg['weight']
    try:
        with pdfplumber.open(str(cfg['path'])) as pdf:
            for pg_num, pg in enumerate(pdf.pages, 1):
                tables = pg.extract_tables()
                if not tables:
                    errors.append(f'[{year}] PDF p{pg_num}: no table found')
                    continue
                for row_num, row in enumerate(tables[0][1:], 1):
                    if not row or not any(c for c in row if c):
                        continue
                    try:
                        prog_raw = str(row[1] or '').strip() if len(row) > 1 else ''
                        uni_raw  = str(row[2] or '').strip() if len(row) > 2 else ''
                        avg_raw  = str(row[3] or '').strip() if len(row) > 3 else ''
                        dec_raw  = str(row[7] or '').strip() if len(row) > 7 else ''

                        if not prog_raw and not uni_raw:
                            continue

                        uni  = normalize_university(uni_raw)
                        prog = normalize_program(prog_raw)
                        dec  = normalize_decision(dec_raw)
                        avg  = parse_avg(avg_raw)

                        if uni and prog and len(prog) >= 2 and dec and avg is not None:
                            records.append(dict(university=uni, program=prog, average=avg,
                                                decision=dec, year=year, weight=weight,
                                                source='crowdsourced'))
                        else:
                            errors.append(
                                f'[{year}] PDF p{pg_num} r{row_num}: '
                                f'uni={uni!r} prog={prog_raw[:20]!r} dec={dec!r} avg={avg}'
                            )
                    except Exception as exc:
                        errors.append(f'[{year}] PDF p{pg_num} r{row_num}: {exc}')
    except Exception as exc:
        errors.append(f'[{year}] PDF file error: {exc}')
    return records


_PARSERS = {
    'numbers':     _parse_numbers,
    'csv_numbers': _parse_csv_numbers_format,
    'csv_form':    _parse_csv_form_format,
    'pdf':         _parse_pdf,
}


# ── CUDO loader ───────────────────────────────────────────────────────────────

def load_cudo_data() -> tuple[pd.DataFrame, list[str]]:
    """
    Load the CUDO grade band CSV and convert to weighted synthetic records.
    Each band row becomes one record with weight = (pct/100) × year_weight × 0.5.
    All records: decision='offer', program='Overall (University-Wide)', source='cudo_official'.
    """
    errors: list[str] = []
    empty = pd.DataFrame(columns=['university', 'program', 'average', 'decision',
                                   'year', 'weight', 'source'])

    if not CUDO_PATH.exists():
        errors.append(f'[CUDO] File not found: {CUDO_PATH}')
        return empty, errors

    records: list[dict] = []
    skipped = 0
    try:
        raw = pd.read_csv(str(CUDO_PATH))
        for _, row in raw.iterrows():
            try:
                uni_raw  = str(row['university']).strip()
                band_min = int(row['grade_band_min'])
                band_max = int(row['grade_band_max'])
                pct      = float(row['percent_of_students'])
                yr       = int(row['year'])

                midpoint = _BAND_MIDPOINTS.get((band_min, band_max))
                if midpoint is None:
                    errors.append(f'[CUDO] Unknown band ({band_min}-{band_max}) for {uni_raw}')
                    skipped += 1
                    continue

                uni = normalize_university(uni_raw)
                if not uni:
                    errors.append(f'[CUDO] Unrecognised university: {uni_raw!r}')
                    skipped += 1
                    continue

                year_w  = _CUDO_YEAR_WEIGHTS.get(yr, _CUDO_DEFAULT_YEAR_WEIGHT)
                band_w  = pct / 100.0
                weight  = round(band_w * year_w * 0.5, 6)

                records.append({
                    'university': uni,
                    'program':    'Overall (University-Wide)',
                    'average':    midpoint,
                    'decision':   'offer',
                    'year':       str(yr),
                    'weight':     weight,
                    'source':     'cudo_official',
                })
            except Exception as exc:
                errors.append(f'[CUDO] row error: {exc}')
                skipped += 1

    except Exception as exc:
        errors.append(f'[CUDO] file error: {exc}')
        return empty, errors

    df = pd.DataFrame(records)
    if skipped:
        errors.append(f'[CUDO] {skipped} rows skipped (unknown band or university)')
    return df, errors


# ── Public API ────────────────────────────────────────────────────────────────

def load_all_data(log_path: str = 'parse_errors.log') -> tuple[pd.DataFrame, list[str]]:
    global _uni_changes, _prog_changes
    _uni_changes  = []
    _prog_changes = []

    errors: list[str] = []
    all_records: list[dict] = []

    for cfg in YEAR_CONFIGS:
        parser = _PARSERS[cfg['format']]
        year_errors: list[str] = []
        records = parser(cfg, year_errors)
        all_records.extend(records)
        errors.extend(year_errors)

    df = pd.DataFrame(
        all_records,
        columns=['university', 'program', 'average', 'decision', 'year', 'weight', 'source'],
    )

    # ── Filter out OCR-garbled university names (crowdsourced only) ───────────
    garbled_mask = df['university'].apply(lambda u: bool(u) and _is_garbled(str(u)))
    n_garbled = garbled_mask.sum()
    if n_garbled > 0:
        garbled_names = df.loc[garbled_mask, 'university'].value_counts()
        errors.append(f'[FILTER] Removed {n_garbled} records with garbled university names:')
        for name, count in garbled_names.items():
            errors.append(f'  garbled: {name!r} ×{count}')
        df = df[~garbled_mask].reset_index(drop=True)

    # ── Load and append CUDO data ─────────────────────────────────────────────
    cudo_df, cudo_errors = load_cudo_data()
    errors.extend(cudo_errors)
    if not cudo_df.empty:
        df = pd.concat([df, cudo_df], ignore_index=True)

    with open(log_path, 'w') as fh:
        fh.write(f'Parse errors log — {len(errors)} total\n')
        fh.write('=' * 60 + '\n')
        for e in errors:
            fh.write(e + '\n')

    return df, errors


def print_summary(df: pd.DataFrame, errors: list[str]) -> None:
    W = 66

    crowdsourced = df[df['source'] == 'crowdsourced'] if 'source' in df.columns else df
    cudo         = df[df['source'] == 'cudo_official'] if 'source' in df.columns else pd.DataFrame()

    print('\n' + '═' * W)
    print('  DATA LOAD SUMMARY — Multi-Year Canadian Admission Dataset')
    print('═' * W)

    header = f'  {"Year":<10} {"File":<30} {"Wt":>4}  {"Total":>7} {"Offers":>7} {"Rej":>6} {"Other":>6}'
    print()
    print(header)
    print('  ' + '─' * (W - 2))

    grand = defaultdict(int)
    for cfg in YEAR_CONFIGS:
        yr  = cfg['year']
        sub = crowdsourced[crowdsourced['year'] == yr]
        n   = len(sub)
        off = int((sub['decision'] == 'offer').sum())
        rej = int((sub['decision'] == 'rejection').sum())
        oth = n - off - rej
        grand['n'] += n; grand['off'] += off; grand['rej'] += rej
        fname = Path(cfg['path']).name[:29]
        print(f'  {yr:<10} {fname:<30} {cfg["weight"]:>4.2f}  {n:>7,} {off:>7,} {rej:>6,} {oth:>6,}')

    print('  ' + '─' * (W - 2))
    print(f'  {"TOTAL":<10} {"":<34}  {grand["n"]:>7,} {grand["off"]:>7,} {grand["rej"]:>6,}')

    print(f'\n  Effective weighted record equivalents (normalised to 2025-26):')
    total_eff = 0.0
    for cfg in YEAR_CONFIGS:
        n   = len(crowdsourced[crowdsourced['year'] == cfg['year']])
        eff = n * cfg['weight']
        total_eff += eff
        print(f'    {cfg["year"]}:  {n:>5,} raw × {cfg["weight"]} = {eff:>7,.1f}')
    print(f'    {"─" * 38}')
    print(f'    Total equivalent 2025-26 records: {total_eff:,.1f}')

    # ── Top universities (crowdsourced) ───────────────────────────────────────
    print(f'\n  Top 15 universities across all years:')
    uni_counts = crowdsourced['university'].value_counts().head(15)
    max_c = uni_counts.iloc[0]
    for uni, count in uni_counts.items():
        bar = '█' * int(count / max_c * 28)
        print(f'    {uni:<44} {count:>5,}  {bar}')

    # ── Normalization summary ─────────────────────────────────────────────────
    uni_map: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for raw, canon in _uni_changes:
        uni_map[raw][canon] += 1

    prog_map: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for raw, canon in _prog_changes:
        prog_map[raw][canon] += 1

    print(f'\n  University renames ({len(uni_map)} distinct raw values):')
    for raw in sorted(uni_map, key=lambda r: -sum(uni_map[r].values()))[:30]:
        for canon, cnt in uni_map[raw].items():
            print(f'    {raw!r:<50} → {canon!r}  ×{cnt}')

    if prog_map:
        print(f'\n  Program renames ({len(prog_map)} distinct raw values):')
        for raw in sorted(prog_map, key=lambda r: -sum(prog_map[r].values()))[:30]:
            for canon, cnt in prog_map[raw].items():
                print(f'    {raw!r:<60} → {canon!r}  ×{cnt}')

    # ── Garbled filter report ─────────────────────────────────────────────────
    garbled_lines = [e for e in errors if 'garbled' in e.lower()]
    if garbled_lines:
        print(f'\n  OCR-garbled records removed:')
        for line in garbled_lines[:20]:
            print(f'    {line}')

    # ── Validation: all unique university names appearing 3+ times ────────────
    print(f'\n  Validation — all university names (≥3 records):')
    uni_val = crowdsourced['university'].value_counts()
    flagged = []
    for name, count in uni_val[uni_val >= 3].items():
        flag = ' ⚠ LOOKS GARBLED' if _is_garbled(str(name)) else ''
        print(f'    {name:<46} ×{count:>5}{flag}')
        if flag:
            flagged.append(name)

    if flagged:
        print(f'\n  ⚠ {len(flagged)} name(s) still look garbled — add to UNIVERSITY_MAP:')
        for f in flagged:
            print(f'    {f!r}')

    # ── First 30 dropdown entries ─────────────────────────────────────────────
    all_unis_sorted = sorted(crowdsourced['university'].dropna().unique().tolist())
    print(f'\n  First 30 dropdown entries (visual check):')
    for i, name in enumerate(all_unis_sorted[:30], 1):
        print(f'    {i:>2}. {name}')

    print(f'\n  Parse errors:  {len(errors):,}  (details → parse_errors.log)')
    print('═' * W)

    # ── CUDO summary ─────────────────────────────────────────────────────────
    if not cudo.empty:
        print(f'\n  {"─" * (W - 2)}')
        print(f'  CUDO OFFICIAL DATA SUMMARY (Council of Ontario Universities)')
        print(f'  {"─" * (W - 2)}')
        print(f'  Total synthetic CUDO records: {len(cudo):,}')
        print(f'  Total CUDO weight contributed: {cudo["weight"].sum():.2f}')
        print(f'  Crowdsourced total weight:     {crowdsourced["weight"].sum():.2f}')
        print(f'  Year range in CUDO data:       '
              f'{cudo["year"].astype(int).min()}–{cudo["year"].astype(int).max()}')

        print(f'\n  Records per university (CUDO):')
        cudo_uni_counts = cudo['university'].value_counts()
        cudo_uni_weight = cudo.groupby('university')['weight'].sum().sort_values(ascending=False)
        cs_uni_counts   = crowdsourced['university'].value_counts()
        for uni in cudo_uni_counts.index[:25]:
            n    = cudo_uni_counts[uni]
            w    = cudo_uni_weight.get(uni, 0)
            crow = cs_uni_counts.get(uni, 0)
            print(f'    {uni:<44} ×{n:>3}  wt={w:.3f}  crow={crow}')

        print(f'\n  Top 7 universities where CUDO adds most new relative coverage:')
        coverage_gain = []
        for uni in cudo_uni_counts.index:
            crow_n   = cs_uni_counts.get(uni, 0)
            cudo_w   = float(cudo_uni_weight.get(uni, 0))
            if crow_n < 50:  # meaningful gain for thin crowdsourced data
                coverage_gain.append((cudo_w / max(crow_n, 1), uni, crow_n, cudo_w))
        coverage_gain.sort(reverse=True)
        for ratio, uni, crow_n, cudo_w in coverage_gain[:7]:
            print(f'    {uni:<44} crow={crow_n:>4}  CUDO wt={cudo_w:.3f}')
    print('═' * W + '\n')


# ── Standalone run ────────────────────────────────────────────────────────────

if __name__ == '__main__':
    print('Loading all data sources…')
    df, errs = load_all_data()
    print_summary(df, errs)
