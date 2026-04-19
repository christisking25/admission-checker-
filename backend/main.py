"""
main.py — FastAPI backend for the multi-year admission checker.

Data sources:
  _crowdsourced_df  — individual self-reported records (all years)
  _df               — combined: crowdsourced + CUDO official aggregate data

CUDO data is used for:
  A) Overall standing percentile — much larger, more representative baseline
  B) School-level standing when crowdsourced records < 20 for that university

CUDO data is NOT used for:
  - Program-level standings (CUDO has no program breakdown)
  - ML model training (aggregate data would distort individual-level predictions)
  - Probability curves (program-specific)
"""

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import numpy as np
import pandas as pd
from fuzzywuzzy import process as fuzz_proc
from sklearn.linear_model import LogisticRegression
from sklearn.isotonic import IsotonicRegression
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import roc_auc_score
from scipy.stats import gaussian_kde

from data_loader import (
    load_all_data, print_summary,
    YEAR_CONFIGS, YEAR_ORDER,
    normalize_program, normalize_university,
)

app = FastAPI(title='Admission Checker API — Multi-Year')

app.add_middleware(
    CORSMiddleware,
    allow_origins=['http://localhost:3000', 'http://localhost:5173'],
    allow_methods=['*'],
    allow_headers=['*'],
)

BANDWIDTH = 3.0
MIN_SAMPLE = 5
OFFER_SET = {'offer'}
REJECT_SET = {'rejection'}
FUZZY_THRESHOLD_SAME = 80   # 2024-25 (same format)
FUZZY_THRESHOLD_OLDER = 62  # 2023-24 and 2022-23

# Both sources combined
_df: pd.DataFrame = pd.DataFrame()
# Crowdsourced only (used for ML training, KDE, program lookups)
_crowdsourced_df: pd.DataFrame = pd.DataFrame()

# ── ML model state ────────────────────────────────────────────────────────────

_lr_model:    LogisticRegression | None = None
_ir_model:    IsotonicRegression | None = None
_le_program:  LabelEncoder | None = None
_le_univ:     LabelEncoder | None = None
_program_stats: dict = {}   # (university, program) → stats dict


def _encode_safe(encoder: LabelEncoder | None, value: str) -> int:
    if encoder is None:
        return 0
    try:
        return int(encoder.transform([value])[0])
    except ValueError:
        return 0


def train_models(df: pd.DataFrame) -> None:
    """Train on crowdsourced data only — CUDO aggregate records excluded."""
    global _lr_model, _ir_model, _le_program, _le_univ, _program_stats

    decisive = df[df['decision'].isin(OFFER_SET | REJECT_SET)].copy()
    if len(decisive) < 10:
        print('  [ML] Not enough decisive records — skipping model training')
        return

    _le_program = LabelEncoder()
    _le_univ    = LabelEncoder()
    decisive['prog_enc'] = _le_program.fit_transform(decisive['program'].fillna(''))
    decisive['univ_enc'] = _le_univ.fit_transform(decisive['university'].fillna(''))

    X = decisive[['average', 'weight', 'prog_enc', 'univ_enc']].values.astype(float)
    y = decisive['decision'].isin(OFFER_SET).astype(int).values
    w = decisive['weight'].values

    lr = LogisticRegression(max_iter=1000, C=1.0, random_state=42)
    lr.fit(X, y, sample_weight=w)

    raw_probs = lr.predict_proba(X)[:, 1]
    ir = IsotonicRegression(out_of_bounds='clip')
    ir.fit(raw_probs, y, sample_weight=w)

    _lr_model = lr
    _ir_model = ir

    try:
        calibrated = ir.predict(raw_probs)
        auc = roc_auc_score(y, calibrated, sample_weight=w)
        print(f'  [ML] Logistic Regression AUC-ROC (calibrated, weighted): {auc:.4f}')
    except Exception as e:
        print(f'  [ML] AUC-ROC: {e}')

    # Precompute per-program stats for similarity fallback
    _program_stats = {}
    for (univ, prog), grp in decisive.groupby(['university', 'program']):
        offers = grp[grp['decision'].isin(OFFER_SET)]
        total  = len(grp)
        if total == 0:
            continue
        _program_stats[(univ, prog)] = {
            'median_admit_avg': float(offers['average'].median()) if not offers.empty else 0.0,
            'acceptance_rate':  float(len(offers) / total),
            'sample_size':      float(total),
        }

    print(f'  [ML] Cached stats for {len(_program_stats)} program/university combos')


def logistic_prob(user_avg: float, school: str, program: str,
                  year_weight: float = 1.0) -> float | None:
    if _lr_model is None or _ir_model is None:
        return None
    prog_enc = _encode_safe(_le_program, program)
    univ_enc = _encode_safe(_le_univ, school)
    X    = np.array([[user_avg, year_weight, prog_enc, univ_enc]], dtype=float)
    raw  = float(_lr_model.predict_proba(X)[0, 1])
    return float(_ir_model.predict([raw])[0])


def _kde_estimate(offer_avgs: np.ndarray, reject_avgs: np.ndarray,
                  x: float) -> float | None:
    """P(offer | average=x) via Bayes KDE."""
    if len(offer_avgs) < 2:
        return None
    if np.std(offer_avgs) < 1e-6:
        return None
    n_off = len(offer_avgs)
    n_rej = len(reject_avgs)
    n_tot = n_off + n_rej
    p_off_prior = n_off / n_tot
    p_rej_prior = n_rej / n_tot if n_rej > 0 else 0.0

    try:
        kde_off = gaussian_kde(offer_avgs, bw_method='scott')
        f_off   = float(kde_off(x)[0]) * p_off_prior
    except Exception:
        return None

    f_rej = 0.0
    if len(reject_avgs) >= 2 and np.std(reject_avgs) >= 1e-6:
        try:
            kde_rej = gaussian_kde(reject_avgs, bw_method='scott')
            f_rej   = float(kde_rej(x)[0]) * p_rej_prior
        except Exception:
            f_rej = 0.0

    denom = f_off + f_rej
    return f_off / denom if denom > 1e-10 else None


def kde_prob(user_avg: float, sub: pd.DataFrame,
             school: str) -> tuple[float | None, bool]:
    """Returns (probability 0-1, used_university_fallback). Uses crowdsourced data only."""
    off_avgs = sub[sub['decision'].isin(OFFER_SET)]['average'].values
    rej_avgs = sub[sub['decision'].isin(REJECT_SET)]['average'].values

    if len(off_avgs) >= 5:
        p = _kde_estimate(off_avgs, rej_avgs, user_avg)
        if p is not None:
            return p, False

    # University-wide fallback — crowdsourced only (not CUDO aggregate)
    univ_df  = _crowdsourced_df[_crowdsourced_df['university'] == school]
    off_u    = univ_df[univ_df['decision'].isin(OFFER_SET)]['average'].values
    rej_u    = univ_df[univ_df['decision'].isin(REJECT_SET)]['average'].values
    p        = _kde_estimate(off_u, rej_u, user_avg)
    return p, True


def wilson_ci(p_frac: float, n: float) -> dict:
    """95% Wilson Score CI on probability fraction [0,1]. Returns % values."""
    if n < 1:
        return {'low': 0.0, 'high': 100.0}
    z     = 1.96
    z2    = z * z
    denom = 1.0 + z2 / n
    ctr   = (p_frac + z2 / (2 * n)) / denom
    margin = (z / denom) * np.sqrt(p_frac * (1 - p_frac) / n + z2 / (4 * n * n))
    low  = round(max(0.0, (ctr - margin) * 100), 1)
    high = round(min(100.0, (ctr + margin) * 100), 1)
    return {'low': low, 'high': high}


def find_similar_programs(school: str, program: str,
                           sub: pd.DataFrame, n: int = 3) -> list[tuple[str, str]]:
    """Cosine similarity on [median_admit_avg, acceptance_rate×100, sample_size]."""
    if not _program_stats:
        return []
    dec_sub = sub[sub['decision'].isin(OFFER_SET | REJECT_SET)]
    off_sub = dec_sub[dec_sub['decision'].isin(OFFER_SET)]
    if dec_sub.empty:
        return []

    tv = np.array([
        float(off_sub['average'].median()) if not off_sub.empty else 0.0,
        float(len(off_sub) / len(dec_sub)) * 100,
        float(len(dec_sub)),
    ])
    tv_norm = np.linalg.norm(tv)
    if tv_norm < 1e-9:
        return []

    sims = []
    for (u, p), stats in _program_stats.items():
        if u == school and p == program:
            continue
        sv = np.array([stats['median_admit_avg'],
                       stats['acceptance_rate'] * 100,
                       stats['sample_size']])
        sv_norm = np.linalg.norm(sv)
        if sv_norm < 1e-9:
            continue
        sims.append((float(np.dot(tv, sv) / (tv_norm * sv_norm)), u, p))

    sims.sort(reverse=True)
    return [(u, p) for _, u, p in sims[:n]]


def compute_ensemble(existing_p: float | None,
                     lr_p:       float | None,
                     kde_p:      float | None) -> float | None:
    """Weighted ensemble: existing×0.25 + LR×0.40 + KDE×0.35."""
    parts: list[tuple[float, float]] = []
    if existing_p is not None:
        parts.append((0.25, existing_p / 100.0))
    if lr_p is not None:
        parts.append((0.40, lr_p))
    if kde_p is not None:
        parts.append((0.35, kde_p))
    if not parts:
        return None
    total_w = sum(w for w, _ in parts)
    return round(sum(w * v for w, v in parts) / total_w * 100, 1)


# ── Weighted statistics helpers ───────────────────────────────────────────────

def weighted_pct_of(values: np.ndarray, weights: np.ndarray, x: float) -> float:
    """
    Fraction (0-100) of the weighted population at or below x.
    Handles both uniform crowdsourced weights and CUDO band weights correctly.
    """
    if len(values) == 0:
        return 50.0
    total_w = float(weights.sum())
    if total_w <= 0:
        return float(np.mean(values <= x) * 100)
    return float(weights[values <= x].sum() / total_w * 100)


def weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    """Weighted median."""
    if len(values) == 0:
        return 0.0
    idx = np.argsort(values)
    sv  = values[idx]
    sw  = weights[idx]
    cw  = np.cumsum(sw)
    total = float(cw[-1])
    if total <= 0:
        return float(np.median(values))
    mid_idx = int(np.searchsorted(cw, total * 0.5))
    return float(sv[min(mid_idx, len(sv) - 1)])


# ── Startup ───────────────────────────────────────────────────────────────────

@app.on_event('startup')
async def startup_event():
    global _df, _crowdsourced_df
    df, errors = load_all_data(log_path='parse_errors.log')
    print_summary(df, errors)
    _df = df
    # Separate crowdsourced for ML training and KDE (do not contaminate with aggregate)
    _crowdsourced_df = df[df['source'] == 'crowdsourced'].copy() \
        if 'source' in df.columns else df.copy()
    train_models(_crowdsourced_df)


# ── Stats helpers ─────────────────────────────────────────────────────────────

def weighted_kernel_prob(user_avg: float, sub: pd.DataFrame,
                          bandwidth: float = BANDWIDTH) -> float | None:
    """Gaussian kernel × year-weight probability estimate."""
    decisive = sub[sub['decision'].isin(OFFER_SET | REJECT_SET)]
    if len(decisive) < 2:
        return None
    avgs    = decisive['average'].values
    labels  = (decisive['decision'] == 'offer').astype(float).values
    yr_w    = decisive['weight'].values
    kern_w  = np.exp(-0.5 * ((avgs - user_avg) / bandwidth) ** 2)
    combined = yr_w * kern_w
    total   = combined.sum()
    if total < 1e-9:
        return None
    return float(np.dot(combined, labels) / total)


def weighted_offer_pct(user_avg: float, sub: pd.DataFrame) -> float:
    """Percentile of user_avg in the weighted offer pool."""
    offers = sub[sub['decision'].isin(OFFER_SET)]
    if offers.empty:
        return 0.0
    arr = offers['average'].values
    return float(np.mean(arr <= user_avg) * 100)


def compute_trend(sub: pd.DataFrame) -> dict:
    """Year-over-year trend in median offer average."""
    medians: dict[str, float] = {}
    for yr in YEAR_ORDER:
        off = sub[(sub['year'] == yr) & sub['decision'].isin(OFFER_SET)]['average']
        if len(off) >= 3:
            medians[yr] = float(off.median())

    available = [y for y in YEAR_ORDER if y in medians]
    if len(available) < 2:
        return {'direction': 'stable', 'delta': 0.0,
                'description': 'Not enough multi-year data'}

    latest, prev = medians[available[0]], medians[available[1]]
    delta = round(latest - prev, 2)
    if delta > 0.5:
        return {'direction': 'harder', 'delta': delta,
                'description': f'↑ {delta:+.1f} pts harder vs {available[1]}'}
    if delta < -0.5:
        return {'direction': 'easier', 'delta': delta,
                'description': f'↓ {delta:+.1f} pts easier vs {available[1]}'}
    return {'direction': 'stable', 'delta': delta,
            'description': f'→ Stable ({delta:+.1f} pts vs {available[1]})'}


def get_program_records(school: str, program: str) -> pd.DataFrame:
    """
    Return crowdsourced records for school+program across all years.
    CUDO records have YEAR_ORDER-incompatible year strings and program='Overall'
    so they are naturally excluded here.
    """
    school_df = _crowdsourced_df[_crowdsourced_df['university'] == school]
    if school_df.empty:
        return pd.DataFrame()

    parts: list[pd.DataFrame] = []
    for cfg in YEAR_CONFIGS:
        yr   = cfg['year']
        yr_df = school_df[school_df['year'] == yr]
        if yr_df.empty:
            continue

        programs = yr_df['program'].unique().tolist()

        if yr in ('2025-26', '2024-25'):
            exact = yr_df[yr_df['program'] == program]
            if not exact.empty:
                parts.append(exact)
                continue
            threshold = FUZZY_THRESHOLD_SAME
        else:
            threshold = FUZZY_THRESHOLD_OLDER

        result = fuzz_proc.extractOne(program, programs, score_cutoff=threshold)
        if result:
            parts.append(yr_df[yr_df['program'] == result[0]])

    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def year_breakdown(sub: pd.DataFrame, school: str = '') -> list[dict]:
    """
    Per-year breakdown of crowdsourced records, plus a CUDO summary row if available
    for the given school.
    """
    rows = []
    for yr in YEAR_ORDER:
        y = sub[sub['year'] == yr]
        if y.empty:
            continue
        off = y[y['decision'].isin(OFFER_SET)]
        rej = y[y['decision'].isin(REJECT_SET)]
        rows.append({
            'year':             yr,
            'n_total':          int(len(y)),
            'n_offers':         int(len(off)),
            'n_rejections':     int(len(rej)),
            'weight':           float(next(c['weight'] for c in YEAR_CONFIGS if c['year'] == yr)),
            'median_offer_avg': round(float(off['average'].median()), 2) if not off.empty else None,
            'source':           'crowdsourced',
        })

    # Append CUDO summary row for this school (if any)
    if school and 'source' in _df.columns:
        cudo_school = _df[(_df['university'] == school) & (_df['source'] == 'cudo_official')]
        if not cudo_school.empty:
            total_weight = float(cudo_school['weight'].sum())
            yr_min = cudo_school['year'].astype(int).min()
            yr_max = cudo_school['year'].astype(int).max()
            rows.append({
                'year':             f'CUDO {yr_min}–{yr_max}',
                'n_total':          int(len(cudo_school)),
                'n_offers':         int(len(cudo_school)),
                'n_rejections':     0,
                'weight':           round(total_weight, 3),
                'median_offer_avg': None,
                'source':           'cudo_official',
            })

    return rows


# ── API endpoints ─────────────────────────────────────────────────────────────

@app.get('/api/schools')
async def get_schools():
    # Only list schools present in crowdsourced data (not CUDO-only schools)
    schools = sorted(_crowdsourced_df['university'].dropna().unique().tolist())
    return {'schools': schools}


@app.get('/api/programs')
async def get_programs(school: str = Query(...)):
    for yr in YEAR_ORDER:
        progs = sorted(
            _crowdsourced_df[(_crowdsourced_df['university'] == school) &
                              (_crowdsourced_df['year'] == yr)]['program']
            .dropna().unique().tolist()
        )
        if progs:
            return {'programs': progs}
    return {'programs': []}


class CheckRequest(BaseModel):
    school:  str
    program: str
    average: float


@app.post('/api/check')
async def check(req: CheckRequest):
    school  = normalize_university(req.school)  or req.school
    program = normalize_program(req.program)    or req.program

    # Program records — crowdsourced only (CUDO has no program breakdown)
    sub = get_program_records(school, program)
    if sub.empty:
        return {'error': f'No data found for {school} — {program}'}

    offer_sub = sub[sub['decision'].isin(OFFER_SET)]
    if offer_sub.empty:
        return {'error': 'No offer records found for this program.'}

    offer_avgs  = offer_sub['average'].values
    decisive    = sub[sub['decision'].isin(OFFER_SET | REJECT_SET)]
    reject_avgs = sub[sub['decision'].isin(REJECT_SET)]['average'].values

    offer_floor  = float(np.min(offer_avgs))
    offer_max    = float(np.max(offer_avgs))
    offer_median = float(np.median(offer_avgs))
    offer_mean   = float(np.mean(offer_avgs))
    offer_p25    = float(np.percentile(offer_avgs, 25))
    offer_p75    = float(np.percentile(offer_avgs, 75))

    user_offer_pct = weighted_offer_pct(req.average, sub)
    user_all_pct   = float(np.mean(decisive['average'].values <= req.average) * 100) \
                     if not decisive.empty else user_offer_pct

    has_good  = len(decisive) >= MIN_SAMPLE
    probability = None
    if has_good:
        p = weighted_kernel_prob(req.average, sub)
        probability = round(p * 100, 1) if p is not None else None

    # ── Standing percentiles ──────────────────────────────────────────────────
    #
    # PURPOSE A — OVERALL: full pool (crowdsourced + CUDO) with weighted percentile.
    # This gives a much larger, more representative baseline than crowdsourced alone.
    #
    dec_all      = _df[_df['decision'].isin(OFFER_SET | REJECT_SET)]
    all_avgs     = dec_all['average'].dropna().values
    all_weights  = dec_all.loc[dec_all['average'].notna(), 'weight'].fillna(1.0).values

    # PURPOSE B — SCHOOL: supplement with CUDO if crowdsourced records < 20.
    school_crow  = _crowdsourced_df[
        (_crowdsourced_df['university'] == school) &
        _crowdsourced_df['decision'].isin(OFFER_SET | REJECT_SET)
    ]
    cudo_used_for_school = len(school_crow) < 20
    if cudo_used_for_school:
        school_dec = _df[
            (_df['university'] == school) &
            _df['decision'].isin(OFFER_SET | REJECT_SET)
        ]
    else:
        school_dec = school_crow

    school_avgs    = school_dec['average'].dropna().values
    school_weights = school_dec.loc[school_dec['average'].notna(), 'weight'].fillna(1.0).values

    # PROGRAM: crowdsourced-only decisive records
    program_avgs = decisive['average'].dropna().values \
                   if not decisive.empty else offer_avgs

    overall_pct  = weighted_pct_of(all_avgs,    all_weights,    req.average)
    school_pct   = weighted_pct_of(school_avgs, school_weights, req.average)
    program_pct  = float(np.mean(program_avgs <= req.average) * 100) \
                   if len(program_avgs) > 0 else user_offer_pct

    overall_median = weighted_median(all_avgs,    all_weights)    if len(all_avgs)    > 0 else 0.0
    school_median  = weighted_median(school_avgs, school_weights) if len(school_avgs) > 0 else 0.0

    # Rank from top among offers (1 = highest average)
    user_offer_rank = int(np.sum(offer_avgs > req.average)) + 1

    # ── Probability / standing curve for What-If slider ───────────────────────
    prob_curve = []
    for avg_val in np.arange(50.0, 100.5, 0.5):
        avg_val  = round(float(avg_val), 1)
        p_kernel = weighted_kernel_prob(avg_val, sub) if has_good else None
        off_pct  = float(np.mean(offer_avgs   <= avg_val) * 100)
        # Overall percentile uses full weighted pool (CUDO-calibrated)
        p_ov_pct = weighted_pct_of(all_avgs, all_weights, avg_val)
        p_pr_pct = float(np.mean(program_avgs <= avg_val) * 100) \
                   if len(program_avgs) > 0 else off_pct

        prob_curve.append({
            'average':             avg_val,
            'probability':         round(p_kernel * 100, 1) if p_kernel is not None else None,
            'offer_percentile':    round(off_pct),
            'overall_percentile':  round(p_ov_pct, 1),
            'program_percentile':  round(p_pr_pct, 1),
        })

    # Histogram — all years combined, each integer bin
    lo = max(50, int(min(float(np.min(decisive['average'])) if not decisive.empty else offer_floor,
                         req.average)) - 2)
    hi = min(100, int(max(float(np.max(decisive['average'])) if not decisive.empty else offer_max,
                          req.average)) + 2)

    histogram = []
    for b in range(lo, hi + 1):
        n_off = int(((decisive['decision'].isin(OFFER_SET)) &
                     (decisive['average'] >= b) & (decisive['average'] < b + 1)).sum())
        n_rej = int(((decisive['decision'].isin(REJECT_SET)) &
                     (decisive['average'] >= b) & (decisive['average'] < b + 1)).sum())
        histogram.append({'bin': b, 'label': str(b), 'offers': n_off, 'rejections': n_rej})

    # 5 nearest offers
    nearest_raw = (
        offer_sub.assign(dist=lambda d: (d['average'] - req.average).abs())
        .sort_values('dist').head(5)
        [['average', 'decision', 'year']]
        .to_dict('records')
    )

    return {
        'n_total':               int(len(sub)),
        'n_offers':              int(len(offer_sub)),
        'n_rejections':          int(len(reject_avgs)),
        'offer_floor':           round(offer_floor, 2),
        'offer_max':             round(offer_max, 2),
        'offer_median':          round(offer_median, 2),
        'offer_mean':            round(offer_mean, 2),
        'offer_p25':             round(offer_p25, 2),
        'offer_p75':             round(offer_p75, 2),
        'user_offer_percentile': round(user_offer_pct),
        'user_offer_rank':       user_offer_rank,
        'user_all_percentile':   round(user_all_pct),
        'overall_percentile':    round(overall_pct, 1),
        'overall_median':        round(overall_median, 2),
        'school_percentile':     round(school_pct, 1),
        'school_median':         round(school_median, 2),
        'program_percentile':    round(program_pct, 1),
        'probability':           probability,
        'probability_curve':     prob_curve,
        'histogram':             histogram,
        'nearest_admits':        nearest_raw,
        'year_breakdown':        year_breakdown(sub, school),
        'trend':                 compute_trend(sub),
        'data_warning':          len(reject_avgs) < 3,
        'cudo_used_for_school':  cudo_used_for_school,
    }
