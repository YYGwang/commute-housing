function formatPrice(p) {
  if (p.contract_type === '월세') {
    return `보증 ${p.deposit_man_won?.toLocaleString()}만 / 월 ${p.monthly_rent_man_won?.toLocaleString()}만`
  }
  return `전세 ${p.deposit_man_won?.toLocaleString()}만`
}

export default function PropertyList({ properties, mode, onFocus }) {
  if (!properties.length) {
    return (
      <div className="result-list">
        <div style={{ padding: '16px 20px', fontSize: 13, color: '#aaa' }}>
          조건에 맞는 매물이 없습니다.
        </div>
      </div>
    )
  }

  return (
    <div className="result-list">
      {properties.slice(0, 50).map(p => (
        <div key={p.id} className="prop-item" onClick={() => onFocus(p.id)}>
          <span className={`prop-tag tag-${p.contract_type}`}>{p.contract_type}</span>
          {mode === 'semantic' && p.similarity != null && (
            <span className="sim-badge">{Math.round(p.similarity * 100)}%</span>
          )}
          <div className="prop-price">{formatPrice(p)}</div>
          <div className="prop-info">
            {p.dong}
            {p.area_m2 ? ` · ${p.area_m2}㎡` : ''}
            {p.build_year ? ` · ${p.build_year}년` : ''}
          </div>
        </div>
      ))}
    </div>
  )
}
