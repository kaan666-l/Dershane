import { chartPath, chartPoints } from '../services/examAnalysis';

// points: { label, value }. value yoksa çizgi bölünür. Değerler ekran okuyucuya metin olarak verilir.
export default function LineChart({ points, label, unit = '', width = 240, height = 56, className = '' }) {
  const placed = chartPoints(points.map(point => point.value), width, height);
  const text = points.map(point => `${point.label} ${point.value == null ? 'veri yok' : point.value.toLocaleString('tr-TR') + unit}`).join(', ');
  return <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${label}: ${text}`} className={'block w-full overflow-visible text-accent-text ' + className}>
    <line x1="0" x2={width} y1={height - 1} y2={height - 1} className="stroke-line" />
    <path d={chartPath(placed)} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
    {placed.map((point, index) => point && <circle key={points[index].key ?? points[index].label} cx={point.x} cy={point.y} r="3" fill="currentColor">
      <title>{points[index].label} · {point.value.toLocaleString('tr-TR')}{unit}</title>
    </circle>)}
  </svg>;
}
