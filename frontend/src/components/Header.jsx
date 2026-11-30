// 아직 연결된 페이지가 없어 메뉴 링크는 두지 않는다 (DESIGN.md 9장: 동작하지 않는 메뉴 금지)
export default function Header() {
  return (
    <header className="app-header">
      <div className="logo">집구석<span>탐색</span></div>
    </header>
  )
}
