// Zone de séance (par défaut 9h–16h : Londres + New York) dessinée sur tous les graphiques :
// fond légèrement éclairé pendant la séance, traits pointillés à l'ouverture et à la fermeture,
// et bougies hors séance assombries pour qu'on puisse les ignorer.
// L'heure est celle affichée par le graphique (heure de l'appareil).
import { registerOverlay, type KLineData, type OverlayFigure, type OverlayTemplate } from 'klinecharts'

export interface SessionSettings { on: boolean; start: number; end: number }
const KEY = 'bbc_session'

function read(): SessionSettings {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<SessionSettings> | null
    if (s) return { on: s.on !== false, start: Number(s.start ?? 9), end: Number(s.end ?? 16) }
  } catch {
    /* stockage indisponible */
  }
  return { on: true, start: 9, end: 16 }
}

/** Réglages partagés par tous les graphiques ; `data` est fourni par chaque graphique au dessin. */
export const session: SessionSettings = read()
export function saveSession(next: Partial<SessionSettings>): void {
  Object.assign(session, next)
  try {
    localStorage.setItem(KEY, JSON.stringify(session))
  } catch {
    /* stockage indisponible : réglage gardé jusqu'au rechargement */
  }
  window.dispatchEvent(new Event('bbc-session'))
}

export const SESSION_OVERLAY = 'sessionZone'
const HOUR = 3600_000

/** Vrai si la bougie commence pendant la séance (heures pleines de début à fin, fin exclue). */
function inSession(ts: number): boolean {
  const d = new Date(ts)
  const h = d.getHours() + d.getMinutes() / 60
  const { start, end } = session
  return start <= end ? h >= start && h < end : h >= start || h < end // séance qui passe minuit
}

/** Les graphiques donnent ici leurs bougies (une fonction par graphique, retrouvée par l'identifiant de l'objet). */
export const sessionData = new Map<string, () => KLineData[]>()

const template: OverlayTemplate = {
  name: SESSION_OVERLAY,
  totalStep: 2,
  lock: true,
  needDefaultPointFigure: false,
  needDefaultXAxisFigure: false,
  needDefaultYAxisFigure: false,
  createPointFigures: ({ overlay, bounding, barSpace, xAxis }) => {
    if (!session.on || !xAxis) return []
    const list = sessionData.get(overlay.id)?.() ?? []
    if (list.length < 2) return []
    // Uniquement pour les unités de temps inférieures à 4 heures (sur le journalier, l'heure n'a pas de sens).
    const step = list[list.length - 1].timestamp - list[list.length - 2].timestamp
    if (step <= 0 || step > 2 * HOUR) return []
    const first = Math.max(0, Math.floor(xAxis.convertFromPixel(0)))
    const last = Math.min(list.length - 1, Math.ceil(xAxis.convertFromPixel(bounding.width)))
    const half = barSpace.bar / 2 + barSpace.gapBar / 2
    const figs: OverlayFigure[] = []
    const h = bounding.height
    let runStart = -1
    let outStart = -1
    const close = (from: number, to: number, inside: boolean): void => {
      const x0 = xAxis.convertToPixel(from) - half
      const x1 = xAxis.convertToPixel(to) + half
      figs.push({
        type: 'rect', ignoreEvent: true,
        attrs: { x: x0, y: 0, width: x1 - x0, height: h },
        styles: { style: 'fill', color: inside ? 'rgba(41, 98, 255, 0.07)' : 'rgba(0, 0, 0, 0.28)' },
      })
      if (inside) {
        for (const x of [x0, x1]) {
          figs.push({ type: 'line', ignoreEvent: true, attrs: { coordinates: [{ x, y: 0 }, { x, y: h }] }, styles: { color: 'rgba(41, 98, 255, 0.55)', size: 1, style: 'dashed', dashedValue: [4, 4] } })
        }
      }
    }
    for (let i = first; i <= last + 1; i++) {
      const ok = i <= last ? inSession(list[i].timestamp) : null
      if (ok === true) {
        if (outStart >= 0) close(outStart, i - 1, false)
        outStart = -1
        if (runStart < 0) runStart = i
      } else if (ok === false) {
        if (runStart >= 0) close(runStart, i - 1, true)
        runStart = -1
        if (outStart < 0) outStart = i
      } else {
        if (runStart >= 0) close(runStart, last, true)
        if (outStart >= 0) close(outStart, last, false)
      }
    }
    return figs
  },
}

let done = false
export function registerSessionZone(): void {
  if (done) return
  done = true
  registerOverlay(template)
}
