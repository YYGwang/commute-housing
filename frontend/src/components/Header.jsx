// 아직 연결된 페이지가 없어 메뉴 링크는 두지 않는다 (DESIGN.md 9장: 동작하지 않는 메뉴 금지)
// 로고를 누르면 첫 화면(검색 전)으로 돌아간다
export default function Header({ onHome }) {
  return (
    <header className="app-header">
      <button type="button" className="logo" onClick={onHome} aria-label="집구석탐색 첫 화면으로">
        집구석<span>탐색</span>
      </button>
    </header>
  )
}
