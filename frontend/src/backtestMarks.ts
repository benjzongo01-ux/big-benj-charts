// Trades d'un backtest dessinés sur le graphique : flèche d'entrée (achat ▲ / vente ▼), trait jusqu'à la sortie,
// rond de sortie vert (gagnant) ou rouge (perdant), résultat affiché quand on zoome assez.
// Un seul objet dessine tous les trades et ne trace que ceux visibles à l'écran : fluide même avec des milliers de trades.
import { registerOverlay, type KLineData, type OverlayFigure, type OverlayTemplate } from 'klinecharts'

export interface MarkTrade { side: number; entry_time: number; entry_price: number; exit_time: number; exit_price: number; pnl: number; reason: string }

/** Trades affichés, bougies du graphique (pour retrouver la position d'une date) et trade mis en avant. */
export const marks: { trades: MarkTrade[]; data: () => KLineData[]; focus: number } = { trades: [], data: () => [], focus: -1 }

export const BT_OVERLAY = 'btTrades'
const LONG = '#2962ff'
const SHORT = '#e040fb'
const WIN = '#26a69a'
const LOSS = '#ef5350'

/** Indice de la bougie qui contient cet instant (-1 s'il est avant les bougies chargées). */
function indexOf(list: KLineData[], ts: number): number {
  if (!list.length || ts < list[0].timestamp) return -1
  let lo = 0
  let hi = list.length - 1
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1
    if (list[mid].timestamp <= ts) lo = mid
    else hi = mid - 1
  }
  return lo
}

const fmtMoney = (v: number): string => `${v >= 0 ? '+' : ''}${v.toLocaleString('fr-FR', { maximumFractionDigits: 2 })}`

const template: OverlayTemplate = {
  name: BT_OVERLAY,
  totalStep: 2,
  lock: true,
  needDefaultPointFigure: false,
  needDefaultXAxisFigure: false,
  needDefaultYAxisFigure: false,
  createPointFigures: ({ bounding, barSpace, xAxis, yAxis }) => {
    if (!xAxis || !yAxis || !marks.trades.length) return []
    const list = marks.data()
    const figs: OverlayFigure[] = []
    const showText = barSpace.bar >= 5 // assez zoomé : on écrit le résultat de chaque trade
    marks.trades.forEach((t, k) => {
      const i0 = indexOf(list, t.entry_time)
      const i1 = indexOf(list, t.exit_time)
      if (i0 < 0 || i1 < 0) return
      const x0 = xAxis.convertToPixel(i0)
      const x1 = xAxis.convertToPixel(i1)
      if (x1 < -20 || x0 > bounding.width + 20) return // hors de l'écran
      const y0 = yAxis.convertToPixel(t.entry_price)
      const y1 = yAxis.convertToPixel(t.exit_price)
      const win = t.pnl > 0
      const focus = k === marks.focus
      const color = win ? WIN : LOSS
      figs.push({
        type: 'line', ignoreEvent: true,
        attrs: { coordinates: [{ x: x0, y: y0 }, { x: x1, y: y1 }] },
        styles: { color, size: focus ? 3 : 1.5, style: 'dashed', dashedValue: [4, 3] },
      })
      // Entrée : flèche sous la bougie pour un achat, au-dessus pour une vente.
      const up = t.side > 0
      const s = focus ? 9 : 7
      const ty = up ? y0 + 6 : y0 - 6
      figs.push({
        type: 'polygon', ignoreEvent: true,
        attrs: { coordinates: up
          ? [{ x: x0, y: ty }, { x: x0 - s, y: ty + s * 1.4 }, { x: x0 + s, y: ty + s * 1.4 }]
          : [{ x: x0, y: ty }, { x: x0 - s, y: ty - s * 1.4 }, { x: x0 + s, y: ty - s * 1.4 }] },
        styles: { style: 'fill', color: up ? LONG : SHORT },
      })
      // Sortie : rond vert (gagnant) ou rouge (perdant).
      figs.push({ type: 'circle', ignoreEvent: true, attrs: { x: x1, y: y1, r: focus ? 6 : 4 }, styles: { style: 'stroke_fill', color, borderColor: '#ffffff', borderSize: 1 } })
      if (showText || focus) {
        figs.push({
          type: 'text', ignoreEvent: true,
          attrs: { x: x0, y: up ? ty + s * 1.4 + 4 : ty - s * 1.4 - 4, text: up ? 'Achat' : 'Vente', align: 'center', baseline: up ? 'top' : 'bottom' },
          styles: { color: '#ffffff', backgroundColor: up ? LONG : SHORT, size: 10, paddingLeft: 3, paddingRight: 3, paddingTop: 2, paddingBottom: 2, borderRadius: 2 },
        })
        figs.push({
          type: 'text', ignoreEvent: true,
          attrs: { x: x1 + 8, y: y1, text: `${fmtMoney(t.pnl)} (${t.reason})`, align: 'left', baseline: 'middle' },
          styles: { color: '#ffffff', backgroundColor: color, size: 10, paddingLeft: 4, paddingRight: 4, paddingTop: 2, paddingBottom: 2, borderRadius: 2 },
        })
      }
    })
    return figs
  },
}

let done = false
export function registerBacktestMarks(): void {
  if (done) return
  done = true
  registerOverlay(template)
}
