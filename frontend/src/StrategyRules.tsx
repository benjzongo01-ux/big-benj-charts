// Stratégie « à règles » : on choisit des conditions dans des listes, sans écrire de code.
// Achat quand TOUTES les conditions d'achat sont vraies, vente quand toutes celles de vente le sont ;
// sorties facultatives (une seule suffit). Le serveur calcule (engine/rules.py).
import { useState } from 'react'

export type Kind = 'close' | 'open' | 'high' | 'low' | 'sma' | 'ema' | 'rsi' | 'atr' | 'macd' | 'macd_signal'
  | 'bb_up' | 'bb_mid' | 'bb_low' | 'highest' | 'lowest' | 'value'
export interface Operand { kind: Kind; period?: number; value?: number }
export type Op = 'gt' | 'lt' | 'cross_up' | 'cross_down'
export interface Cond { a: Operand; op: Op; b: Operand }
export interface Rules { long: Cond[]; short: Cond[]; exit_long: Cond[]; exit_short: Cond[] }
type Group = keyof Rules

const KINDS: [Kind, string, number?][] = [
  ['close', 'Clôture'], ['open', 'Ouverture'], ['high', 'Plus haut'], ['low', 'Plus bas'],
  ['ema', 'Moyenne exponentielle (EMA)', 20], ['sma', 'Moyenne simple (SMA)', 50], ['rsi', 'RSI', 14],
  ['macd', 'MACD (12, 26)'], ['macd_signal', 'Signal du MACD (9)'],
  ['bb_up', 'Bollinger haute', 20], ['bb_mid', 'Bollinger milieu', 20], ['bb_low', 'Bollinger basse', 20],
  ['highest', 'Plus haut des N bougies', 20], ['lowest', 'Plus bas des N bougies', 20], ['atr', 'ATR', 14],
  ['value', 'Nombre'],
]
const LABEL = Object.fromEntries(KINDS.map(([k, l]) => [k, l])) as Record<Kind, string>
const DEFAULT_PERIOD = Object.fromEntries(KINDS.map(([k, , p]) => [k, p])) as Record<Kind, number | undefined>
const OPS: [Op, string][] = [['cross_up', 'croise au-dessus de'], ['cross_down', 'croise en dessous de'], ['gt', 'est au-dessus de'], ['lt', 'est en dessous de']]
const OP_LABEL = Object.fromEntries(OPS) as Record<Op, string>

const o = (kind: Kind, n?: number): Operand => (kind === 'value' ? { kind, value: n ?? 0 } : { kind, period: n ?? DEFAULT_PERIOD[kind] })
const c = (a: Operand, op: Op, b: Operand): Cond => ({ a, op, b })
const EMPTY: Rules = { long: [], short: [], exit_long: [], exit_short: [] }

/** Modèles prêts à l'emploi, modifiables ensuite. */
export const PRESETS: { name: string; rules: Rules }[] = [
  {
    name: 'Croisement EMA 9 / 21 dans la tendance (EMA 200)',
    rules: { ...EMPTY,
      long: [c(o('ema', 9), 'cross_up', o('ema', 21)), c(o('close'), 'gt', o('ema', 200))],
      short: [c(o('ema', 9), 'cross_down', o('ema', 21)), c(o('close'), 'lt', o('ema', 200))] },
  },
  {
    name: 'RSI : achat en survente, vente en surachat',
    rules: { ...EMPTY,
      long: [c(o('rsi', 14), 'cross_up', o('value', 30))],
      short: [c(o('rsi', 14), 'cross_down', o('value', 70))],
      exit_long: [c(o('rsi', 14), 'gt', o('value', 60))],
      exit_short: [c(o('rsi', 14), 'lt', o('value', 40))] },
  },
  {
    name: 'Cassure du plus haut / plus bas des 20 bougies',
    rules: { ...EMPTY,
      long: [c(o('close'), 'gt', o('highest', 20))],
      short: [c(o('close'), 'lt', o('lowest', 20))] },
  },
  {
    name: 'Rebond sur les bandes de Bollinger',
    rules: { ...EMPTY,
      long: [c(o('close'), 'cross_up', o('bb_low', 20))],
      short: [c(o('close'), 'cross_down', o('bb_up', 20))],
      exit_long: [c(o('close'), 'gt', o('bb_mid', 20))],
      exit_short: [c(o('close'), 'lt', o('bb_mid', 20))] },
  },
  {
    name: 'MACD croise son signal',
    rules: { ...EMPTY,
      long: [c(o('macd'), 'cross_up', o('macd_signal'))],
      short: [c(o('macd'), 'cross_down', o('macd_signal'))] },
  },
]

const needsPeriod = (k: Kind): boolean => DEFAULT_PERIOD[k] !== undefined
/** Noms courts pour la phrase qui résume la stratégie. */
const SHORT: Partial<Record<Kind, string>> = {
  ema: 'EMA', sma: 'SMA', close: 'la clôture', open: 'l’ouverture', high: 'le plus haut', low: 'le plus bas',
  macd: 'le MACD', macd_signal: 'son signal', bb_up: 'la Bollinger haute', bb_mid: 'la Bollinger du milieu', bb_low: 'la Bollinger basse',
  highest: 'le plus haut des', lowest: 'le plus bas des', rsi: 'le RSI', atr: 'l’ATR',
}
export const operandText = (x: Operand): string => {
  if (x.kind === 'value') return String(x.value ?? 0).replace('.', ',')
  const name = SHORT[x.kind] ?? LABEL[x.kind]
  if (!needsPeriod(x.kind)) return name
  const n = x.period ?? DEFAULT_PERIOD[x.kind]
  return x.kind === 'highest' || x.kind === 'lowest' ? `${name} ${n} dernières bougies` : `${name} ${n}`
}
const condText = (x: Cond): string => `${operandText(x.a)} ${OP_LABEL[x.op]} ${operandText(x.b)}`

/** La stratégie en une phrase, pour comprendre ce qu'elle fait. */
export function describe(r: Rules): string[] {
  const out: string[] = []
  if (r.long.length) out.push(`Achat quand ${r.long.map(condText).join(' ET ')}.`)
  if (r.short.length) out.push(`Vente quand ${r.short.map(condText).join(' ET ')}.`)
  if (r.exit_long.length) out.push(`Sortie d’un achat quand ${r.exit_long.map(condText).join(' OU ')}.`)
  if (r.exit_short.length) out.push(`Sortie d’une vente quand ${r.exit_short.map(condText).join(' OU ')}.`)
  out.push('Sinon, la position reste ouverte jusqu’au signal inverse, au stop loss ou au take profit.')
  return out
}

// ---------------------------------------------------------------- mémorisation (dans ce navigateur)
const SAVED_KEY = 'bbc_rules_saved'
const CURRENT_KEY = 'bbc_rules_current'
function readSaved(): Record<string, Rules> {
  try {
    return JSON.parse(localStorage.getItem(SAVED_KEY) ?? '{}') as Record<string, Rules>
  } catch {
    return {}
  }
}
export function loadCurrentRules(): Rules {
  try {
    const r = JSON.parse(localStorage.getItem(CURRENT_KEY) ?? 'null') as Rules | null
    if (r && Array.isArray(r.long)) return { ...EMPTY, ...r }
  } catch {
    /* stockage indisponible */
  }
  return PRESETS[0].rules
}
function store(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value))
  } catch {
    /* stockage indisponible : on continue sans mémoriser */
  }
}

// ---------------------------------------------------------------- éditeur
function OperandPick({ value, onChange }: { value: Operand; onChange: (v: Operand) => void }): JSX.Element {
  return (
    <div className="r-operand">
      <select value={value.kind} onChange={(e) => onChange(o(e.target.value as Kind))}>
        {KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
      </select>
      {value.kind === 'value' && (
        <input inputMode="decimal" value={value.value ?? 0} title="Nombre"
          onChange={(e) => onChange({ ...value, value: Number(e.target.value.replace(',', '.')) || 0 })} />
      )}
      {needsPeriod(value.kind) && (
        <input inputMode="numeric" value={value.period ?? DEFAULT_PERIOD[value.kind]} title="Période (nombre de bougies)"
          onChange={(e) => onChange({ ...value, period: Math.max(1, Math.round(Number(e.target.value) || 1)) })} />
      )}
    </div>
  )
}

const GROUPS: [Group, string, string][] = [
  ['long', 'Achat', 'toutes ces conditions vraies'],
  ['short', 'Vente', 'toutes ces conditions vraies'],
  ['exit_long', 'Sortie d’un achat', 'facultatif · une seule suffit'],
  ['exit_short', 'Sortie d’une vente', 'facultatif · une seule suffit'],
]

export function RulesEditor({ rules, onChange }: { rules: Rules; onChange: (r: Rules) => void }): JSX.Element {
  const [saved, setSaved] = useState(readSaved)
  const set = (r: Rules): void => {
    onChange(r)
    store(CURRENT_KEY, r)
  }
  const edit = (g: Group, i: number, cond: Cond | null): void => {
    const list = [...rules[g]]
    if (cond) list[i] = cond
    else list.splice(i, 1)
    set({ ...rules, [g]: list })
  }
  const save = (): void => {
    const name = window.prompt('Nom de la stratégie :', 'Ma stratégie')?.trim()
    if (!name) return
    const next = { ...saved, [name]: rules }
    setSaved(next)
    store(SAVED_KEY, next)
  }
  const remove = (name: string): void => {
    const next = { ...saved }
    delete next[name]
    setSaved(next)
    store(SAVED_KEY, next)
  }

  return (
    <div className="rules">
      <div className="r-top">
        <select value="" onChange={(e) => {
          const v = e.target.value
          if (v.startsWith('p:')) set(PRESETS[Number(v.slice(2))].rules)
          else if (v.startsWith('s:') && saved[v.slice(2)]) set({ ...EMPTY, ...saved[v.slice(2)] })
          else if (v.startsWith('d:') && window.confirm(`Supprimer « ${v.slice(2)} » ?`)) remove(v.slice(2))
        }}>
          <option value="">Charger une stratégie…</option>
          <optgroup label="Modèles">
            {PRESETS.map((p, i) => <option key={p.name} value={`p:${i}`}>{p.name}</option>)}
          </optgroup>
          {Object.keys(saved).length > 0 && (
            <optgroup label="Mes stratégies">
              {Object.keys(saved).map((n) => <option key={n} value={`s:${n}`}>{n}</option>)}
            </optgroup>
          )}
          {Object.keys(saved).length > 0 && (
            <optgroup label="Supprimer">
              {Object.keys(saved).map((n) => <option key={n} value={`d:${n}`}>Supprimer « {n} »</option>)}
            </optgroup>
          )}
        </select>
        <button onClick={save} title="Garder ces règles sous un nom">Enregistrer</button>
        <button onClick={() => set(EMPTY)} title="Tout effacer">Vider</button>
      </div>
      {GROUPS.map(([g, title, hint]) => (
        <div key={g} className={`r-group r-${g}`}>
          <div className="r-head"><b>{title}</b><small>{hint}</small></div>
          {rules[g].map((cond, i) => (
            <div key={i} className="r-cond">
              <OperandPick value={cond.a} onChange={(a) => edit(g, i, { ...cond, a })} />
              <div className="r-op">
                <select value={cond.op} onChange={(e) => edit(g, i, { ...cond, op: e.target.value as Op })}>
                  {OPS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
                <button className="icon" title="Retirer cette condition" onClick={() => edit(g, i, null)}>✕</button>
              </div>
              <OperandPick value={cond.b} onChange={(b) => edit(g, i, { ...cond, b })} />
            </div>
          ))}
          <button className="r-add" onClick={() => set({ ...rules, [g]: [...rules[g], c(o('close'), 'cross_up', o('ema', 20))] })}>+ Ajouter une condition</button>
        </div>
      ))}
      <div className="r-text">{describe(rules).map((t) => <p key={t}>{t}</p>)}</div>
    </div>
  )
}
