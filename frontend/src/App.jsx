import { useState, useEffect, useRef } from 'react'
import {
  ComposedChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, ReferenceLine, Legend,
} from 'recharts'

const API = 'http://localhost:8000'

/* ── helpers ───────────────────────────────────────────────── */
function ordinal(n) {
  n = Math.round(n)
  if (n < 1) return 'Below Pool'
  const s = { 1:'st', 2:'nd', 3:'rd' }
  const v = n % 100
  return n + (s[v % 10] && ![11,12,13].includes(v) ? s[v % 10] : 'th')
}

function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)) }

// Fix "Top 0%": floor at 1, display "<1%" when result is 1
function topLabel(percentile) {
  const top = Math.max(1, 100 - percentile)
  return top === 1 ? 'Top <1%' : `Top ${top.toFixed(0)}%`
}

function getProbColor(p) {
  if (p === null) return { text:'text-slate-400', ring:'ring-slate-600', glow:'', label:'–' }
  if (p >= 70)   return { text:'text-emerald-400', ring:'ring-emerald-500', glow:'shadow-emerald-500/30', label:'Strong' }
  if (p >= 40)   return { text:'text-amber-400',   ring:'ring-amber-500',   glow:'shadow-amber-500/30',   label:'Competitive' }
  return           { text:'text-rose-400',    ring:'ring-rose-500',    glow:'shadow-rose-500/30',    label:'Challenging' }
}

/* ── Info Tooltip ──────────────────────────────────────────── */
function InfoTooltip({ text }) {
  const [show, setShow] = useState(false)
  const wrapRef = useRef(null)

  // Tap-outside-to-close (mobile)
  useEffect(() => {
    if (!show) return
    const handler = e => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setShow(false)
    }
    document.addEventListener('mousedown', handler)
    document.addEventListener('touchstart', handler)
    return () => {
      document.removeEventListener('mousedown', handler)
      document.removeEventListener('touchstart', handler)
    }
  }, [show])

  return (
    <span ref={wrapRef} className="relative inline-flex items-center">
      <button
        type="button"
        onMouseEnter={() => setShow(true)}
        onMouseLeave={() => setShow(false)}
        onFocus={() => setShow(true)}
        onBlur={() => setShow(false)}
        onClick={() => setShow(s => !s)}
        className="ml-1 text-slate-600 hover:text-slate-300 transition-colors leading-none align-middle"
        aria-label="More info"
      >
        ⓘ
      </button>
      {show && (
        <span className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 w-52
          bg-slate-900 border border-slate-700 text-white text-xs rounded-lg px-3 py-2
          shadow-xl z-50 pointer-events-none leading-snug text-left normal-case tracking-normal font-normal">
          {text}
          <span className="absolute top-full left-1/2 -translate-x-1/2
            border-4 border-transparent border-t-slate-700" />
        </span>
      )}
    </span>
  )
}

/* ── Combobox ──────────────────────────────────────────────── */
function Combobox({ options, value, onChange, placeholder, disabled, onEnter, resetKey }) {
  const [query, setQuery]   = useState(value || '')
  const [open, setOpen]     = useState(false)
  const containerRef        = useRef(null)

  useEffect(() => { setQuery(value || '') }, [value])

  // Force-clear internal query when parent resets (e.g. Clear All)
  useEffect(() => {
    if (resetKey !== undefined) setQuery('')
  }, [resetKey])

  const filtered = query
    ? options.filter(o => o.toLowerCase().includes(query.toLowerCase()))
    : options

  return (
    <div ref={containerRef} className="relative">
      <input
        className={[
          'w-full rounded-xl px-4 py-3 text-sm text-slate-100 placeholder-slate-500',
          'bg-slate-800/80 border outline-none transition-all duration-150',
          disabled
            ? 'border-slate-700 opacity-40 cursor-not-allowed'
            : 'border-slate-700 hover:border-slate-500 focus:border-blue-500 focus:bg-slate-800',
        ].join(' ')}
        value={query}
        onChange={e => { setQuery(e.target.value); onChange(''); setOpen(true) }}
        onKeyDown={e => {
          if (e.key === 'Enter') {
            if (open && filtered.length > 0) {
              onChange(filtered[0]); setQuery(filtered[0]); setOpen(false)
            } else {
              setOpen(false)
              onEnter?.()
            }
          } else if (e.key === 'Escape') {
            setOpen(false)
          }
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 180)}
        placeholder={placeholder}
        disabled={disabled}
      />
      {open && filtered.length > 0 && (
        <ul className="absolute z-50 w-full mt-1.5 bg-slate-800 border border-slate-600/80
          rounded-xl shadow-2xl shadow-black/50 max-h-60 overflow-y-auto divide-y divide-slate-700/40">
          {filtered.slice(0, 40).map(opt => (
            <li
              key={opt}
              onMouseDown={() => { onChange(opt); setQuery(opt); setOpen(false) }}
              className={[
                'px-4 py-2.5 text-sm cursor-pointer transition-colors',
                opt === value
                  ? 'bg-blue-600/30 text-blue-300'
                  : 'text-slate-200 hover:bg-slate-700/70',
              ].join(' ')}
            >
              {opt}
            </li>
          ))}
        </ul>
      )}
      {/* Empty state */}
      {open && filtered.length === 0 && query.length > 0 && (
        <div className="absolute z-50 w-full mt-1.5 bg-slate-800 border border-slate-600/80
          rounded-xl shadow-2xl px-4 py-3 text-sm text-slate-500">
          No results found
        </div>
      )}
    </div>
  )
}

/* ── Grade Inputs ──────────────────────────────────────────── */
function GradeInputs({ grades, onChange, onEnter, onReset }) {
  const [errors, setErrors] = useState(Array(6).fill(null))

  const validate = (val) => {
    if (val === '') return { clamped: '', error: null }
    const n = parseFloat(val)
    if (isNaN(n)) return { clamped: val, error: null }
    if (n < 50)  return { clamped: 50,  error: 'Minimum grade is 50%' }
    if (n > 100) return { clamped: 100, error: 'Maximum grade is 100%' }
    return { clamped: val, error: null }
  }

  // onChange: update value freely, only show error — never clamp mid-type
  const handleChangeAt = (i, raw) => {
    const nextG = [...grades]; nextG[i] = raw
    onChange(nextG)
    const n = parseFloat(raw)
    const nextE = [...errors]
    if (raw !== '' && !isNaN(n) && (n < 50 || n > 100)) {
      nextE[i] = n < 50 ? 'Minimum grade is 50%' : 'Maximum grade is 100%'
    } else {
      nextE[i] = null
    }
    setErrors(nextE)
  }

  // onBlur: now we clamp and lock in the value
  const handleBlurAt = (i, raw) => {
    const { clamped, error } = validate(raw)
    const nextG = [...grades]; nextG[i] = clamped
    const nextE = [...errors]; nextE[i] = error
    onChange(nextG)
    setErrors(nextE)
    if (error) {
      setTimeout(() => setErrors(prev => { const e=[...prev]; e[i]=null; return e }), 2500)
    }
  }

  const filled = grades.filter(g => g !== '' && !isNaN(parseFloat(g)))
  // Allow 4–6 grades
  const avg    = filled.length >= 4
    ? (filled.reduce((s, g) => s + parseFloat(g), 0) / filled.length)
    : null

  return (
    <div>
      <div className="flex items-center justify-between mb-1">
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-widest">
          Your Top 6 Grades
        </p>
        <button
          type="button"
          onClick={onReset}
          className="text-xs text-slate-600 hover:text-slate-400 transition-colors
            px-2.5 py-1 rounded-lg border border-slate-700/50 hover:border-slate-600"
        >
          Clear all
        </button>
      </div>
      <p className="text-[11px] text-slate-500 mb-3">
        Enter 4–6 course grades (50–100). At least 4 required.
      </p>

      {/* 6 cols on ≥480px, 3 cols on smaller screens */}
      <div className="grid grid-cols-3 min-[480px]:grid-cols-6 gap-2">
        {grades.map((g, i) => (
          <div key={i} className="relative">
            <input
              type="number"
              min="50" max="100" step="0.1"
              value={g}
              onChange={e => handleChangeAt(i, e.target.value)}
              onBlur={e  => handleBlurAt(i, e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') onEnter?.() }}
              placeholder="e.g. 91"
              aria-label={`Grade ${i + 1}`}
              className="w-full text-center rounded-xl bg-slate-800/80 border border-slate-700
                text-slate-100 text-base font-semibold placeholder-slate-600
                hover:border-slate-500 focus:border-blue-500 focus:bg-slate-800 outline-none
                transition-all duration-150
                py-3 min-[480px]:py-3 min-h-[44px]"
            />
            {errors[i] && (
              <div className="grade-error-tip">{errors[i]}</div>
            )}
          </div>
        ))}
      </div>

      {/* Live average */}
      <div className="mt-4 flex items-baseline gap-3">
        <span className="text-sm text-slate-500">
          {filled.length >= 4 ? `Top-${filled.length} Average` : 'Average'}
        </span>
        {avg !== null ? (
          <span className="text-3xl font-black text-white tracking-tight">
            {avg.toFixed(2)}
            <span className="text-lg text-slate-400 font-semibold ml-0.5">%</span>
          </span>
        ) : (
          <span className="text-2xl font-black text-slate-600">
            {filled.length}/6 entered
          </span>
        )}
      </div>
    </div>
  )
}

/* ── Probability Ring ──────────────────────────────────────── */
function ProbabilityRing({
  probability, ensembleProbability, confidenceInterval,
  dataWarning, nOffers, nRejections,
}) {
  // Show ensemble when available, fall back to kernel estimate
  const displayProb = ensembleProbability ?? probability
  const { text, ring, glow, label } = getProbColor(displayProb)
  const pct = displayProb ?? 0
  const radius     = 52
  const circ       = 2 * Math.PI * radius
  const strokeDash = `${(pct / 100) * circ} ${circ}`

  const ciWide = confidenceInterval
    ? (confidenceInterval.high - confidenceInterval.low) > 30
    : false

  return (
    <div className="flex flex-col items-center gap-3">
      <div className="relative">
        <svg width="140" height="140" className="-rotate-90">
          <circle cx="70" cy="70" r={radius} fill="none" stroke="#1e293b" strokeWidth="10" />
          {displayProb !== null && (
            <circle
              cx="70" cy="70" r={radius} fill="none"
              stroke="currentColor"
              strokeWidth="10"
              strokeLinecap="round"
              strokeDasharray={strokeDash}
              className={`${text} transition-all duration-700`}
            />
          )}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          {displayProb !== null ? (
            <>
              <span className={`text-3xl font-black leading-none ${text}`}>
                {pct.toFixed(0)}%
              </span>
              <span className={`text-xs font-semibold mt-0.5 ${text} opacity-80`}>{label}</span>
            </>
          ) : (
            <span className="text-2xl font-black text-slate-600">–</span>
          )}
        </div>
      </div>

      <div className="text-center space-y-1">
        {confidenceInterval && (
          <p className="text-xs text-slate-400 flex items-center justify-center gap-0.5">
            95% CI: {confidenceInterval.low}% – {confidenceInterval.high}%
            <InfoTooltip text="We are 95% confident your true admission probability falls within this range" />
          </p>
        )}
        {ciWide && (
          <div className="text-xs text-amber-400/80 max-w-[160px] leading-tight space-y-1">
            <p>⚠ Limited data — estimate less reliable</p>
            <p className="text-[10px] text-slate-500 leading-snug">
              Try a broader program category, or check the Data Sources table below to see which years have the most records.
            </p>
          </div>
        )}
        <p className="text-xs text-slate-500">
          {nOffers} offers · {nRejections} rejections
        </p>
        {dataWarning && !ciWide && (
          <p className="text-xs text-amber-400/80 max-w-[160px] leading-tight">
            ⚠ Few rejections — may be optimistic
          </p>
        )}
      </div>
    </div>
  )
}

/* ── Model Breakdown Panel ─────────────────────────────────── */
function ModelBreakdown({
  probability, logisticProbability, kdeProbability, ensembleProbability,
  kdeUsedUniversityFallback, usedSimilarityFallback, similarProgramsUsed,
}) {
  const [open, setOpen] = useState(false)

  const rows = [
    { icon: '📊', label: 'Historical Rate',   val: probability,          weight: '25%' },
    { icon: '📈', label: 'Logistic Model',    val: logisticProbability,  weight: '40%' },
    { icon: '〰', label: 'Density Model',     val: kdeProbability,       weight: '35%' },
  ]

  return (
    <div className="rounded-xl border border-slate-700/40 bg-slate-800/30 overflow-hidden">
      <button
        onClick={() => setOpen(o => !o)}
        className="w-full flex items-center justify-between px-4 py-3
          text-xs font-semibold text-slate-400 uppercase tracking-widest
          hover:bg-slate-700/20 transition-colors"
      >
        <span>Model Breakdown</span>
        <span className="text-slate-600">{open ? '▲' : '▼'}</span>
      </button>

      {open && (
        <div className="px-4 pb-4 space-y-2">
          {rows.map(({ icon, label, val, weight }) => (
            <div key={label} className="flex items-center justify-between text-sm">
              <span className="text-slate-400 flex items-center gap-2">
                <span>{icon}</span>
                <span>{label}</span>
                <span className="text-slate-600 text-xs">({weight})</span>
              </span>
              <span className="font-semibold text-slate-200">
                {val !== null && val !== undefined ? `${val.toFixed(0)}%` : '—'}
              </span>
            </div>
          ))}

          {/* Combined estimate */}
          <div className="flex items-center justify-between text-sm border-t border-slate-700/40 pt-2 mt-2">
            <span className="text-emerald-400 flex items-center gap-2">
              <span>✅</span>
              <span className="font-semibold">Combined Estimate</span>
            </span>
            <span className="font-bold text-emerald-400">
              {ensembleProbability !== null && ensembleProbability !== undefined
                ? `${ensembleProbability.toFixed(0)}%`
                : '—'}
            </span>
          </div>

          {/* Fallback badges */}
          {(kdeUsedUniversityFallback || usedSimilarityFallback) && (
            <div className="mt-2 space-y-1">
              {kdeUsedUniversityFallback && (
                <p className="text-xs text-amber-400/80 flex items-center gap-1">
                  ℹ Density model used university-wide data (limited program data)
                </p>
              )}
              {usedSimilarityFallback && (
                <div>
                  <p className="text-xs text-blue-400/80 flex items-center gap-1">
                    ℹ Blended with similar programs:
                  </p>
                  {similarProgramsUsed?.map(p => (
                    <p key={p} className="text-xs text-slate-500 ml-4">{p}</p>
                  ))}
                </div>
              )}
            </div>
          )}

          <p className="text-xs text-slate-600 mt-2 leading-tight">
            Statistical model (40%) + Density estimation (35%) + Historical rate (25%)
          </p>
        </div>
      )}
    </div>
  )
}

/* ── Stat Card ─────────────────────────────────────────────── */
function StatCard({ label, value, sub, accent, tooltip }) {
  return (
    <div className={`rounded-xl px-4 py-3.5 bg-slate-800/60 border
      ${accent ? 'border-blue-500/30 bg-blue-500/5' : 'border-slate-700/50'}`}>
      <p className="text-xs text-slate-500 uppercase tracking-wider flex items-center">
        {label}
        {tooltip && <InfoTooltip text={tooltip} />}
      </p>
      <p className={`text-xl font-bold mt-0.5 ${accent ? 'text-blue-300' : 'text-slate-100'}`}>
        {value}
      </p>
      {sub && <p className="text-xs text-slate-500 mt-0.5">{sub}</p>}
    </div>
  )
}

/* ── Standing Card ─────────────────────────────────────────── */
function StandingCard({ title, subtitle, topPercent, yourAvg, compareMedian, compareLabel, limitedData }) {
  // Fix "Top 0%": floor at 1, show "<1%" for top performers
  const displayTop = Math.max(1, topPercent)
  const topStr     = displayTop === 1 ? 'Top <1%' : `Top ${displayTop.toFixed(0)}%`

  const color = displayTop <= 25
    ? { text: 'text-emerald-400', border: 'border-emerald-500/20', bg: 'bg-emerald-500/5' }
    : displayTop <= 60
    ? { text: 'text-amber-400',   border: 'border-amber-500/20',   bg: 'bg-amber-500/5'   }
    : { text: 'text-rose-400',    border: 'border-rose-500/20',    bg: 'bg-rose-500/5'    }

  return (
    <div className={`rounded-xl px-4 py-3.5 bg-slate-800/60 border ${color.border} ${color.bg}`}>
      <div className="flex items-start justify-between mb-1">
        <div className="min-w-0 pr-1">
          {/* Allow wrapping instead of truncating */}
          <p className="text-xs text-slate-500 uppercase tracking-wider leading-none">{title}</p>
          <p className="text-[10px] text-slate-600 mt-0.5 leading-snug">{subtitle}</p>
        </div>
        {limitedData && (
          <span className="shrink-0 text-[9px] bg-amber-500/15 text-amber-400 border border-amber-500/25 px-1.5 py-0.5 rounded-full whitespace-nowrap">
            Limited data
          </span>
        )}
      </div>
      <p className={`text-2xl font-black mt-1 ${color.text}`}>
        {topStr}
      </p>
      <p className="text-[11px] text-slate-500 mt-1 leading-snug">
        Your {yourAvg.toFixed(1)}% avg vs. {compareLabel} median of {compareMedian.toFixed(1)}%
      </p>
    </div>
  )
}

/* ── Range mini-bar ────────────────────────────────────────── */
// Guaranteed no-overlap: YOU badge always at 40px above bar, MEDIAN always at 20px above bar.
// No collision detection needed — the fixed heights make overlap structurally impossible.
function RangeBar({ floor, max, median, userAvg, p25, p75 }) {
  const barRef = useRef(null)

  const lo    = Math.max(50, floor - 3)
  const hi    = Math.min(100, max + 3)
  const span  = hi - lo

  const pct      = v => clamp(((v - lo) / span) * 100, 0, 100)
  const userPct  = pct(userAvg)
  const medPct   = pct(median)
  const floorPct = pct(floor)

  // Below-bar labels: combine into one line when positions are within ~20% of each other
  const labelsClose = Math.abs(userPct - medPct) < 20

  // YOU connector: badge at top=0, connector height fills remaining 42px down to bar
  // MEDIAN connector: badge at top=20px, connector height fills remaining 22px down to bar
  // Badge height ≈ 18px — both connectors land flush at the bar regardless of position
  const YOU_TOP    = 0    // px from top of above-bar container
  const MED_TOP    = 20   // px from top of above-bar container — always below YOU
  const ABOVE_H    = 60   // total height of above-bar container (px)
  const BADGE_H    = 18   // approx pill badge height
  const YOU_CONN_H = ABOVE_H - YOU_TOP - BADGE_H   // 42px
  const MED_CONN_H = ABOVE_H - MED_TOP - BADGE_H   // 22px

  return (
    <div className="pb-2">

      {/* ── Above-bar badge area (fixed 60px) ─────────────────── */}
      {/* YOU is always on top row, MEDIAN always on bottom row — zero collision risk */}
      <div className="relative" style={{ height: `${ABOVE_H}px` }}>

        {/* YOU: badge + connector */}
        <div
          className="absolute flex flex-col items-center"
          style={{ left: `${userPct}%`, top: `${YOU_TOP}px`, transform: 'translateX(-50%)' }}
        >
          <span className="bg-blue-500 text-white text-[9px] font-black px-1.5 py-0.5
            rounded-full whitespace-nowrap leading-tight">
            YOU
          </span>
          <div style={{ width: '1px', height: `${YOU_CONN_H}px`, background: 'rgba(96,165,250,0.5)' }} />
        </div>

        {/* MEDIAN: badge + connector */}
        <div
          className="absolute flex flex-col items-center"
          style={{ left: `${medPct}%`, top: `${MED_TOP}px`, transform: 'translateX(-50%)' }}
        >
          <span className="bg-amber-400 text-slate-900 text-[9px] font-black px-1.5 py-0.5
            rounded-full whitespace-nowrap leading-tight">
            MEDIAN
          </span>
          <div style={{ width: '1px', height: `${MED_CONN_H}px`, background: 'rgba(251,191,36,0.5)' }} />
        </div>
      </div>

      {/* ── The bar ───────────────────────────────────────────── */}
      <div ref={barRef} className="relative h-3 bg-slate-700/60 rounded-full overflow-visible">
        {/* Offer range fill */}
        <div
          className="absolute inset-y-0 bg-emerald-500/20 rounded-full"
          style={{ left: `${floorPct}%`, right: `${100 - pct(max)}%` }}
        />
        {/* 25th / 75th percentile ticks */}
        {p25 != null && (
          <div className="absolute top-0 bottom-0 bg-slate-500/40"
            style={{ left: `${pct(p25)}%`, width: '1px', transform: 'translateX(-50%)' }} />
        )}
        {p75 != null && (
          <div className="absolute top-0 bottom-0 bg-slate-500/40"
            style={{ left: `${pct(p75)}%`, width: '1px', transform: 'translateX(-50%)' }} />
        )}
        {/* Median tick — amber, 3px */}
        <div
          className="absolute top-0 bottom-0 bg-amber-400"
          style={{ left: `${medPct}%`, width: '3px', transform: 'translateX(-50%)' }}
        />
        {/* You glow line */}
        <div
          className="absolute top-0 bottom-0 bg-white"
          style={{ left: `${userPct}%`, width: '2px', transform: 'translateX(-50%)',
                   boxShadow: '0 0 6px 2px rgba(59,130,246,0.7)' }}
        />
        {/* You dot */}
        <div
          className="absolute w-2.5 h-2.5 rounded-full bg-white border-2 border-blue-400"
          style={{ left: `${userPct}%`, top: '-4px',
                   transform: 'translateX(-50%)',
                   boxShadow: '0 0 6px 2px rgba(59,130,246,0.7)' }}
        />
      </div>

      {/* ── Below-bar labels ──────────────────────────────────── */}
      {labelsClose ? (
        // Combined centered row when markers are close
        <div className="mt-2 flex items-center justify-center gap-3 text-[11px] font-bold">
          <span className="flex items-center gap-1">
            <span className="w-1.5 h-1.5 rounded-full bg-blue-400 inline-block shrink-0" />
            <span className="text-white">Your avg: {userAvg.toFixed(1)}%</span>
          </span>
          <span className="text-slate-600">|</span>
          <span className="flex items-center gap-1">
            <span className="w-1.5 h-1.5 rounded-full bg-amber-400 inline-block shrink-0" />
            <span className="text-amber-400">Median: {median.toFixed(1)}%</span>
          </span>
        </div>
      ) : (
        <div className="relative h-5 mt-1">
          <div
            className="absolute text-[11px] font-bold text-white whitespace-nowrap"
            style={{ left: `${userPct}%`, transform: 'translateX(-50%)' }}
          >
            Your avg: {userAvg.toFixed(1)}%
          </div>
          <div
            className="absolute text-[11px] font-bold text-amber-400 whitespace-nowrap"
            style={{ left: `${medPct}%`, transform: 'translateX(-50%)' }}
          >
            Median: {median.toFixed(1)}%
          </div>
        </div>
      )}

      {/* Axis labels */}
      <div className="flex justify-between text-xs mt-1 text-slate-500">
        <span>{lo}%</span>
        <span>{hi}%</span>
      </div>

      {/* Percentile tick labels */}
      {(p25 != null || p75 != null) && (
        <div className="relative h-4 mt-0.5">
          {p25 != null && (
            <span className="absolute text-[9px] text-slate-600 -translate-x-1/2"
              style={{ left: `${pct(p25)}%` }}>25th</span>
          )}
          <span className="absolute text-[9px] text-slate-600 -translate-x-1/2"
            style={{ left: `${medPct}%` }}>50th</span>
          {p75 != null && (
            <span className="absolute text-[9px] text-slate-600 -translate-x-1/2"
              style={{ left: `${pct(p75)}%` }}>75th</span>
          )}
        </div>
      )}

      {/* Legend */}
      <div className="flex gap-4 mt-2 justify-center text-xs text-slate-500">
        <span className="flex items-center gap-1.5">
          <span className="inline-block w-2.5 h-2.5 rounded-full bg-white border-2 border-blue-400" />
          Your Average
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block w-3 h-0.5 bg-amber-400" style={{ marginTop: '1px' }} />
          Program Median
        </span>
      </div>
    </div>
  )
}

/* ── Distribution Chart ────────────────────────────────────── */
const ChartTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null
  return (
    <div className="bg-slate-800 border border-slate-600 rounded-xl px-3 py-2 shadow-xl text-sm">
      <p className="text-slate-300 font-semibold mb-1">{label}%</p>
      {payload.map(p => (
        <p key={p.dataKey} style={{ color: p.fill }}>
          {p.name}: <span className="font-semibold">{p.value}</span>
        </p>
      ))}
    </div>
  )
}

function DistributionChart({ histogram, userAvg, offerMedian, liveAvg, probCurve }) {
  if (!histogram?.length) return null
  const userBin   = String(Math.floor(userAvg))
  const medianBin = String(Math.floor(offerMedian))
  const samebin   = userBin === medianBin
  // Labels collide if lines are in the same or adjacent bins
  const binDiff   = Math.abs(Math.floor(userAvg) - Math.floor(offerMedian))
  const labsClose = binDiff <= 2

  // Overall standing annotation (updates live with slider)
  const lookupAvg   = liveAvg ?? userAvg
  const lookupEntry = probCurve?.find(p => p.average === Math.round(lookupAvg * 2) / 2)
  // Fix "Top 0%"
  const overallTop  = lookupEntry?.overall_percentile != null
    ? Math.max(1, 100 - lookupEntry.overall_percentile)
    : null
  const overallTopStr = overallTop === 1 ? '<1%' : `${overallTop}%`

  return (
    <div>
      <div className="flex items-start justify-between mb-4">
        <div>
          <p className="text-xs font-semibold text-slate-400 uppercase tracking-widest">
            Grade Distribution
          </p>
          {overallTop !== null && (
            <p className="text-[10px] text-slate-500 mt-0.5">
              Overall: Top <span className="text-slate-300 font-semibold">{overallTopStr}</span> of all applicants
            </p>
          )}
        </div>
        {/* Top-right legend */}
        <div className="flex items-center gap-3 text-xs text-slate-500">
          <span className="flex items-center gap-1">
            <span className="inline-block w-2 h-2 rounded-full bg-emerald-400" />
            Offers
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block w-2 h-2 rounded-full bg-rose-400" />
            Rejections
          </span>
          <span className="flex items-center gap-1.5 text-white font-semibold">
            <span className="inline-block w-3 border-t-2 border-white border-dashed" style={{ verticalAlign: 'middle' }} />
            You
          </span>
          <span className="flex items-center gap-1.5 text-amber-400">
            <span className="inline-block w-3 border-t-2 border-amber-400 border-dashed" style={{ verticalAlign: 'middle' }} />
            Median
          </span>
        </div>
      </div>

      <ResponsiveContainer width="100%" height={200}>
        <ComposedChart data={histogram} margin={{ top: 20, right: 8, left: -16, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" vertical={false} />
          <XAxis
            dataKey="label"
            tick={{ fill: '#475569', fontSize: 11 }}
            axisLine={{ stroke: '#1e293b' }}
            tickLine={false}
            interval={1}
          />
          <YAxis
            tick={{ fill: '#475569', fontSize: 11 }}
            axisLine={false}
            tickLine={false}
            allowDecimals={false}
          />
          <Tooltip content={<ChartTooltip />} />

          <Bar dataKey="offers"     name="Offers"     fill="#34d399" fillOpacity={0.75} radius={[3,3,0,0]} />
          <Bar dataKey="rejections" name="Rejections" fill="#f87171" fillOpacity={0.75} radius={[3,3,0,0]} />

          {/* Median line — amber dashed */}
          {/* dy always pushes MEDIAN down; extra offset when lines are within 3 bins */}
          <ReferenceLine
            x={medianBin}
            stroke="#fbbf24"
            strokeWidth={2}
            strokeDasharray="5 4"
            label={{
              value: 'MEDIAN',
              fill: '#fbbf24',
              fontSize: 9,
              fontWeight: 700,
              position: samebin ? 'insideTopRight' : 'insideTopLeft',
              dy: labsClose ? 30 : 20,
            }}
          />

          {/* YOU line — white/blue dashed */}
          {/* dy=0 keeps YOU at the top — always above MEDIAN's dy≥20 */}
          <ReferenceLine
            x={userBin}
            stroke="#ffffff"
            strokeWidth={2.5}
            strokeDasharray="5 4"
            style={{ filter: 'drop-shadow(0 0 4px rgba(59,130,246,0.8))' }}
            label={{
              value: 'YOU',
              fill: '#ffffff',
              fontSize: 9,
              fontWeight: 700,
              position: 'insideTopLeft',
              dy: 0,
            }}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  )
}

/* ── What-If Slider ────────────────────────────────────────── */
function WhatIfSlider({ probCurve, offerFloor, currentAvg, onSliderChange }) {
  const [sliderAvg, setSliderAvg] = useState(currentAvg)

  useEffect(() => {
    setSliderAvg(currentAvg)
    onSliderChange?.(currentAvg)
  }, [currentAvg])

  if (!probCurve?.length) return null

  const min = Math.max(50, Math.floor(offerFloor) - 8)

  const lookup = avg => {
    const target = Math.round(avg * 2) / 2
    return probCurve.find(p => p.average === target)
  }

  const handleMove = val => {
    setSliderAvg(val)
    onSliderChange?.(val)
  }

  const entry      = lookup(sliderAvg)
  const programPct = entry?.program_percentile ?? null
  const offPct     = entry?.offer_percentile   ?? null

  // Fix "Top 0%"
  const topPct     = programPct !== null ? Math.max(1, 100 - programPct) : null
  const topPctStr  = topPct === null ? null : topPct === 1 ? 'Top <1%' : `Top ${topPct.toFixed(0)}%`

  // Fix "100th rank" at slider maximum — convert percentile to approximate rank label
  const rankLabel  = offPct === null ? null
    : offPct >= 99 ? 'Highest'
    : offPct <= 1  ? 'Lowest'
    : ordinal(offPct)

  // Gradient fill for the range track
  const trackPct = ((sliderAvg - min) / (99 - min)) * 100
  const trackStyle = {
    background: `linear-gradient(to right, #3b82f6 0%, #3b82f6 ${trackPct}%, #1e293b ${trackPct}%, #1e293b 100%)`,
  }

  return (
    <div>
      <div className="border-l-2 border-blue-500 pl-3 mb-3">
        <p className="text-sm font-bold text-slate-200 uppercase tracking-widest">
          What If? — Drag to explore
        </p>
      </div>
      <p className="text-xs text-slate-500 mb-3">
        Drag to explore how a higher or lower average would change your standing ↓
      </p>

      {/* Current value display above slider */}
      <div className="text-center mb-2">
        <span className="text-2xl font-black text-white">{sliderAvg.toFixed(1)}</span>
        <span className="text-base text-slate-400 font-semibold ml-0.5">%</span>
      </div>

      <input
        type="range"
        min={min} max={99} step={0.5}
        value={sliderAvg}
        onChange={e => handleMove(parseFloat(e.target.value))}
        style={trackStyle}
        className="w-full slider-pulse-once"
      />
      <div className="flex justify-between text-xs text-slate-500 mt-1 mb-4 px-0.5">
        <span>Floor: {min}%</span>
        <span>99% (max)</span>
      </div>

      <div className="grid grid-cols-3 gap-3">
        <StatCard
          label="Average"
          value={`${sliderAvg.toFixed(1)}%`}
          accent
        />
        {topPctStr !== null && (
          <StatCard
            label="Your Standing"
            value={topPctStr}
            sub="In this program"
          />
        )}
        {rankLabel !== null && (
          <StatCard
            label="Your Rank"
            value={rankLabel}
            sub="Among accepted applicants"
          />
        )}
      </div>
    </div>
  )
}

/* ── Year colour palette ───────────────────────────────────── */
const YEAR_COLORS = {
  '2025-26': { dot: 'bg-blue-400',    badge: 'bg-blue-500/15 text-blue-300 border-blue-500/25' },
  '2024-25': { dot: 'bg-violet-400',  badge: 'bg-violet-500/15 text-violet-300 border-violet-500/25' },
  '2023-24': { dot: 'bg-amber-400',   badge: 'bg-amber-500/15 text-amber-300 border-amber-500/25' },
  '2022-23': { dot: 'bg-rose-400',    badge: 'bg-rose-500/15 text-rose-300 border-rose-500/25' },
}

/* ── Year Breakdown Panel ──────────────────────────────────── */
function YearBreakdown({ breakdown, trend }) {
  if (!breakdown?.length) return null

  const trendIcon  = trend?.direction === 'harder' ? '↑' :
                     trend?.direction === 'easier'  ? '↓' : '→'
  const trendColor = trend?.direction === 'harder' ? 'text-rose-400' :
                     trend?.direction === 'easier'  ? 'text-emerald-400' : 'text-slate-400'

  const crowdsourcedRows = breakdown.filter(yr => yr.source !== 'cudo_official')
  const cudoRow          = breakdown.find(yr  => yr.source === 'cudo_official')

  return (
    <div>
      <div className="flex items-center justify-between mb-3">
        <p className="text-xs font-semibold text-slate-400 uppercase tracking-widest flex items-center">
          Data Sources by Year
          <InfoTooltip text="Recent years are weighted more heavily in the model. 2025-26 ×1.0 · 2024-25 ×0.65 · 2023-24 ×0.40 · 2022-23 ×0.20" />
        </p>
        {trend && (
          <span className={`text-xs font-semibold ${trendColor} flex items-center gap-1`}>
            <span className="text-base leading-none">{trendIcon}</span>
            {trend.description}
          </span>
        )}
      </div>

      {/* Crowdsourced rows */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        {crowdsourcedRows.map(yr => {
          const colors = YEAR_COLORS[yr.year] || YEAR_COLORS['2022-23']
          return (
            <div key={yr.year}
              className="rounded-xl border border-slate-700/40 bg-slate-800/40 px-3 py-3">
              <div className="flex items-center gap-1.5 mb-2">
                <span className={`w-2 h-2 rounded-full ${colors.dot} shrink-0`} />
                <span className="text-xs font-bold text-slate-200">{yr.year}</span>
                <span className="text-xs text-slate-500 ml-auto">×{yr.weight}</span>
              </div>
              <p className="text-lg font-black text-white">{yr.n_total.toLocaleString()}</p>
              <p className="text-xs text-slate-500 mt-0.5">
                {yr.n_offers} offers · {yr.n_rejections} rejects
              </p>
              {yr.median_offer_avg && (
                <p className="text-xs text-slate-500 mt-0.5">
                  Median: <span className="text-slate-300">{yr.median_offer_avg}%</span>
                </p>
              )}
            </div>
          )
        })}
      </div>

      {/* CUDO official data row */}
      {cudoRow && (
        <div className="mt-3 rounded-xl border border-emerald-700/30 bg-emerald-900/10 px-4 py-3">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-emerald-400 shrink-0" />
              <span className="text-xs font-bold text-slate-200">
                📊 CUDO Official ({cudoRow.year.replace('CUDO ', '')})
              </span>
              <span className="text-[10px] bg-emerald-500/15 text-emerald-300 border border-emerald-500/30
                px-1.5 py-0.5 rounded-full font-semibold">
                Official
              </span>
            </div>
            <span className="text-xs text-slate-500">
              wt {cudoRow.weight.toFixed(3)}
              <InfoTooltip text="Council of Ontario Universities official aggregate data showing the grade distribution of admitted first-year students. Used to calibrate overall and school-level standings. No program breakdown — university-wide only." />
            </span>
          </div>
          <div className="flex items-baseline gap-4">
            <div>
              <p className="text-lg font-black text-white">{cudoRow.n_total.toLocaleString()}</p>
              <p className="text-xs text-slate-500">band records</p>
            </div>
            <div className="text-xs text-slate-500 leading-relaxed">
              Aggregate data from {cudoRow.year.replace('CUDO ', '')} · All admitted students ·
              University-wide (no program split) · Used for Overall & School standing calibration
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

/* ── Nearest Admits Table ──────────────────────────────────── */
function NearestAdmitsTable({ admits, userAvg }) {
  if (!admits?.length) return null

  return (
    <div>
      <p className="text-xs font-semibold text-slate-400 uppercase tracking-widest mb-4">
        5 Closest Admits in Dataset
      </p>
      <div className="rounded-xl overflow-hidden border border-slate-700/50">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-slate-800/80 border-b border-slate-700/50">
              <th className="px-4 py-3 text-left text-xs text-slate-500 font-semibold uppercase tracking-wide">#</th>
              <th className="px-4 py-3 text-left text-xs text-slate-500 font-semibold uppercase tracking-wide">Average</th>
              <th className="px-4 py-3 text-left text-xs text-slate-500 font-semibold uppercase tracking-wide">Δ from You</th>
              <th className="px-4 py-3 text-left text-xs text-slate-500 font-semibold uppercase tracking-wide">Year</th>
              <th className="px-4 py-3 text-left text-xs text-slate-500 font-semibold uppercase tracking-wide">Decision</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-700/30">
            {admits.map((a, i) => {
              const diff   = a.average - userAvg
              const colors = YEAR_COLORS[a.year] || YEAR_COLORS['2022-23']
              return (
                <tr key={i} className="bg-slate-800/20 hover:bg-slate-700/30 transition-colors">
                  <td className="px-4 py-3 text-slate-600 font-mono">{i + 1}</td>
                  <td className="px-4 py-3 font-mono font-semibold text-slate-100">
                    {a.average.toFixed(1)}%
                  </td>
                  <td className={`px-4 py-3 font-mono font-semibold ${
                    diff > 0 ? 'text-emerald-400' :
                    diff < 0 ? 'text-rose-400'    :
                    'text-slate-400'
                  }`}>
                    {diff === 0 ? '±0.0' : `${diff > 0 ? '+' : ''}${diff.toFixed(1)}`}
                  </td>
                  <td className="px-4 py-3">
                    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full
                      text-xs font-semibold border ${colors.badge}`}>
                      <span className={`w-1.5 h-1.5 rounded-full ${colors.dot} inline-block`} />
                      {a.year}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full
                      text-xs font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 inline-block" />
                      {a.decision}
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/* ── Main App ──────────────────────────────────────────────── */
export default function App() {
  const [grades,               setGrades]               = useState(['', '', '', '', '', ''])
  const [schools,              setSchools]              = useState([])
  const [programs,             setPrograms]             = useState([])
  const [school,               setSchool]               = useState('')
  const [program,              setProgram]              = useState('')
  const [loading,              setLoading]              = useState(false)
  const [results,              setResults]              = useState(null)
  const [error,                setError]                = useState(null)
  const [programCleared,       setProgramCleared]       = useState(false)
  const [liveSliderAvg,        setLiveSliderAvg]        = useState(null)
  const [comboResetKey,        setComboResetKey]        = useState(0)
  const [gradesChangedSinceResult, setGradesChangedSinceResult] = useState(false)
  const resultsRef = useRef(null)

  const filledGrades = grades.filter(g => g !== '' && !isNaN(parseFloat(g)))
  // Allow 4-6 grades
  const avg = filledGrades.length >= 4
    ? filledGrades.reduce((s, g) => s + clamp(parseFloat(g), 50, 100), 0) / filledGrades.length
    : null
  const canCheck = avg !== null && school && program

  // Load schools
  useEffect(() => {
    fetch(`${API}/api/schools`)
      .then(r => r.json())
      .then(d => setSchools(d.schools || []))
      .catch(() => setError('Cannot reach backend at localhost:8000. Is it running?'))
  }, [])

  // Load programs when school changes
  useEffect(() => {
    if (!school) { setPrograms([]); setProgram(''); setProgramCleared(false); return }
    fetch(`${API}/api/programs?school=${encodeURIComponent(school)}`)
      .then(r => r.json())
      .then(d => setPrograms(d.programs || []))
    setProgram('')
    setProgramCleared(true)
    setResults(null)
    setError(null)
    setGradesChangedSinceResult(false)
  }, [school])

  const handleGradesChange = newGrades => {
    setGrades(newGrades)
    if (results) setGradesChangedSinceResult(true)
  }

  const handleCheck = async () => {
    if (!canCheck) return
    setLoading(true)
    setError(null)
    try {
      const res  = await fetch(`${API}/api/check`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ school, program, average: avg }),
      })
      const data = await res.json()
      if (data.error) { setError(data.error); setResults(null) }
      else {
        setResults(data)
        setLiveSliderAvg(avg)
        setGradesChangedSinceResult(false)
        setTimeout(() => resultsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 300)
      }
    } catch {
      setError('Could not reach the backend. Make sure it is running on localhost:8000.')
    } finally {
      setLoading(false)
    }
  }

  const handleReset = () => {
    setGrades(['', '', '', '', '', ''])
    setSchool('')
    setProgram('')
    setResults(null)
    setError(null)
    setProgramCleared(false)
    setGradesChangedSinceResult(false)
    setComboResetKey(k => k + 1)  // force Combobox to clear internal query
  }

  const handleEnterSubmit = () => { if (canCheck) handleCheck() }

  return (
    <div className="min-h-screen bg-[#080f1a] pb-24">

      {/* ── Header ─────────────────────────────────────────── */}
      <header className="sticky top-0 z-40 border-b border-slate-800/80
        bg-[#080f1a]/90 backdrop-blur-md">
        <div className="max-w-4xl mx-auto px-6 py-4 flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center
            text-white font-black text-sm shadow-lg shadow-blue-600/30">A</div>
          <div>
            <h1 className="text-base font-bold text-white leading-none">
              Admission Checker
            </h1>
            <p className="text-xs text-slate-500 mt-0.5">
              Showing your standing among 8,000+ crowdsourced applications · 2025–26
            </p>
          </div>
        </div>
      </header>

      <main className="max-w-4xl mx-auto px-6 pt-8 space-y-5">

        {/* ── Input card ─────────────────────────────────────── */}
        <div className="rounded-2xl border border-slate-700/50 bg-slate-900/60
          backdrop-blur-sm shadow-xl shadow-black/20 p-6 space-y-6">
          <GradeInputs
            grades={grades}
            onChange={handleGradesChange}
            onEnter={handleEnterSubmit}
            onReset={handleReset}
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <p className="text-xs font-semibold text-slate-400 uppercase tracking-widest mb-2">
                School
              </p>
              <Combobox
                options={schools}
                value={school}
                onChange={v => { setSchool(v) }}
                onEnter={handleEnterSubmit}
                placeholder="Type to search…"
                resetKey={comboResetKey}
              />
            </div>
            <div>
              <p className="text-xs font-semibold text-slate-400 uppercase tracking-widest mb-2">
                Program
              </p>
              <Combobox
                options={programs}
                value={program}
                onChange={v => { setProgram(v); if (v) setProgramCleared(false) }}
                onEnter={handleEnterSubmit}
                placeholder={school ? 'Type to search…' : 'Select school first'}
                disabled={!school}
                resetKey={comboResetKey}
              />
              {programCleared && !program && (
                <p className="text-xs text-amber-400 mt-1.5 flex items-center gap-1">
                  <span>⚠</span> School changed — please select a program to continue
                </p>
              )}
            </div>
          </div>

          <button
            onClick={handleCheck}
            disabled={!canCheck || loading}
            title={!program && school ? 'Select a program first' : undefined}
            className={[
              'w-full py-3.5 rounded-xl text-base font-semibold transition-all duration-200',
              canCheck && !loading
                ? 'bg-blue-600 hover:bg-blue-500 text-white shadow-lg shadow-blue-600/25 active:scale-[0.99]'
                : 'bg-slate-800 text-slate-600 cursor-not-allowed border border-slate-700',
            ].join(' ')}
          >
            {loading ? (
              <span className="flex items-center justify-center gap-2.5">
                <svg className="animate-spin h-4 w-4" viewBox="0 0 24 24" fill="none">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.4 0 0 5.4 0 12h4z"/>
                </svg>
                Analysing…
              </span>
            ) : 'Check My Chances →'}
          </button>

          {error && (
            <div className="rounded-xl bg-rose-900/25 border border-rose-700/40 px-4 py-3
              text-sm text-rose-300 flex gap-2 items-start">
              <span className="shrink-0 mt-0.5">⚠</span>
              <span>{error}</span>
            </div>
          )}
        </div>

        {/* ── Results ────────────────────────────────────────── */}
        {results && avg !== null && (
          <div ref={resultsRef} className="space-y-4 animate-fade-up">

            {/* School / program header */}
            <div className="px-1">
              <h2 className="text-xl font-bold text-white">
                {results.n_total} applicants found
              </h2>
              <p className="text-sm text-slate-400 mt-0.5">
                {school} — {program}
              </p>
            </div>

            {/* Stale results banner — shown when grades change after results displayed */}
            {gradesChangedSinceResult && (
              <div className="rounded-xl bg-amber-900/20 border border-amber-600/30 px-4 py-3
                text-sm text-amber-300 flex gap-2 items-start">
                <span className="shrink-0 mt-0.5">⚠</span>
                <span>Your grades have changed since the last check. Hit <strong>Check My Chances</strong> again to update these results.</span>
              </div>
            )}

            {/* Floor warning — shown when user is below program floor */}
            {avg < results.offer_floor && (
              <div className="rounded-xl bg-rose-900/20 border border-rose-700/30 px-4 py-3
                text-sm text-rose-300 flex gap-2 items-start">
                <span className="shrink-0 mt-0.5">⚠</span>
                <span>
                  Your average is below the lowest recorded offer for this program. You would
                  rank in the bottom {Math.max(1, 100 - results.program_percentile).toFixed(0)}% of all
                  recorded applicants for this program.
                </span>
              </div>
            )}

            {/* Row 1: three standing cards */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <StandingCard
                title="Overall Standing"
                subtitle="vs all programs, all schools"
                topPercent={100 - results.overall_percentile}
                yourAvg={avg}
                compareMedian={results.overall_median}
                compareLabel="overall"
              />
              <StandingCard
                title={`Standing at ${school}`}
                subtitle={`vs all programs at ${school}`}
                topPercent={100 - results.school_percentile}
                yourAvg={avg}
                compareMedian={results.school_median}
                compareLabel={school}
              />
              <StandingCard
                title={`Standing in ${program}`}
                subtitle="vs applicants to this program"
                topPercent={100 - results.program_percentile}
                yourAvg={avg}
                compareMedian={results.offer_median}
                compareLabel="program"
                limitedData={results.n_total < 10}
              />
            </div>

            {/* Stats row */}
            <div className="rounded-2xl border border-slate-700/50 bg-slate-900/60
              backdrop-blur-sm p-5 space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <StatCard
                  label="Floor"
                  value={`${results.offer_floor.toFixed(1)}%`}
                  sub="Lowest offer seen"
                  tooltip="The lowest average among all recorded offers for this program"
                />
                <StatCard
                  label="Median"
                  value={`${results.offer_median.toFixed(1)}%`}
                  sub="Median offer"
                  tooltip="The middle average — half of all offers were above this, half below"
                />
                <StatCard
                  label="Your Rank"
                  value={`${ordinal(results.user_offer_rank)} of ${results.n_offers}`}
                  sub="Among accepted applicants"
                  tooltip="Your position among all recorded accepted applicants for this program, from highest to lowest average"
                  accent
                />
                <StatCard
                  label="Offers Seen"
                  value={`${results.n_offers} / ${results.n_total}`}
                  sub={`Historical offer rate: ${(results.n_offers / results.n_total * 100).toFixed(1)}%`}
                />
              </div>
              <RangeBar
                floor={results.offer_floor}
                max={results.offer_max}
                median={results.offer_median}
                userAvg={avg}
                p25={results.offer_p25}
                p75={results.offer_p75}
              />
            </div>

            {/* Disclaimer — prominent info box */}
            <div className="rounded-xl border border-blue-500/20 bg-blue-500/5 px-4 py-3
              flex gap-2.5 items-start text-sm text-slate-400">
              <span className="shrink-0 text-blue-400 mt-0.5 text-base leading-none">ℹ</span>
              <span>
                This data is <strong className="text-slate-300">crowdsourced</strong> and
                offer-biased — accepted students are more likely to submit their results.
                Use this as a <strong className="text-slate-300">directional guide only</strong>, not a prediction of your admission outcome.
              </span>
            </div>

            {/* Row 2: chart + slider */}
            <div className="rounded-2xl border border-slate-700/50 bg-slate-900/60
              backdrop-blur-sm p-6 space-y-8">
              <DistributionChart
                histogram={results.histogram}
                userAvg={avg}
                offerMedian={results.offer_median}
                liveAvg={liveSliderAvg}
                probCurve={results.probability_curve}
              />
              <div className="border-t border-slate-700/40 pt-6">
                <WhatIfSlider
                  probCurve={results.probability_curve}
                  offerFloor={results.offer_floor}
                  currentAvg={avg}
                  onSliderChange={setLiveSliderAvg}
                />
              </div>
            </div>

            {/* Row 3: year breakdown + trend */}
            <div className="rounded-2xl border border-slate-700/50 bg-slate-900/60
              backdrop-blur-sm p-6">
              <YearBreakdown breakdown={results.year_breakdown} trend={results.trend} />
            </div>

            {/* Row 4: nearest admits */}
            <div className="rounded-2xl border border-slate-700/50 bg-slate-900/60
              backdrop-blur-sm p-6">
              <NearestAdmitsTable admits={results.nearest_admits} userAvg={avg} />
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
