import { BROWSER_PLAY } from '../edition'
import { useEffect, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { useDialog } from '../hooks/useDialog'

interface Item { to: string; label: string; icon: string; hint?: string; needsInput?: boolean; browserPlay?: boolean; also?: string[] }
interface Group { id: string; label: string; icon: string; items: Item[] }

const HOME: Item = { to: '/', label: 'Home', icon: '◉', hint: "What's playing, your C64 and quick play" }
const SETTINGS: Item = { to: '/settings', label: 'Settings', icon: '⚙' }
const GROUPS: Group[] = [
  { id: 'play', label: 'Play', icon: '🎮', items: [
    { to: '/library', label: 'Library', icon: '▤', hint: 'Your games', also: ['/games'] },
    { to: '/on-this-pc', label: 'Games on this PC', icon: '🔎', hint: 'Find folders with C64 games and add the ones you want' },
    { to: '/tidy', label: 'Tidy my games', icon: '🧹', hint: 'See what is in your folders: copies, versions, gaps' },
    { to: '/catalog', label: 'Find games', icon: '⌕', hint: 'The online catalog', also: ['/assembly64'] },
    { to: '/downloads', label: 'Auto downloads', icon: '⤓', hint: 'Wish list and rules: new games come to your library by themselves' },
    { to: '/sync', label: 'Library sync', icon: '⇄', hint: 'Share one library between two copies of RetroPilot at home' },
    { to: '/emulate', label: 'Browser Play', icon: '◧', hint: 'Play in the emulator, anywhere', browserPlay: true },
    { to: '/playlists', label: 'Playlists', icon: '♫', hint: 'Game nights' },
    { to: '/compatibility', label: 'Compatibility', icon: '⚑', hint: "What worked and what didn't, and sharing it" },
    { to: '/gallery', label: 'Gallery', icon: '▦', hint: 'Screenshots & recordings' },
  ] },
  { id: 'c64', label: 'My C64 Ultimate', icon: '📺', items: [
    { to: '/stream', label: 'C64 Screen', icon: '▣', hint: 'Live picture + AI assist' },
    { to: '/controller', label: 'Controller', icon: '✥', needsInput: true },
    { to: '/jukebox', label: 'Jukebox', icon: '🎵', hint: 'SID music on the real chip' },
    { to: '/menu', label: 'Ultimate Menu', icon: '☰', hint: "The C64 Ultimate's own menu" },
    { to: '/stick', label: 'On my C64', icon: '💾', hint: "See what is on the USB stick in your C64 or on your TeensyROM, and which of it is in your app" },
    { to: '/files', label: 'Files', icon: '🗂', hint: 'Copy games to the C64, blank disks, transfers' },
    { to: '/devices', label: 'Devices', icon: '🖧', hint: 'Machines, drives, capabilities, hardware settings' },
    { to: '/troubleshooting', label: 'Troubleshooting', icon: '🩺' },
  ] },
  { id: 'discover', label: 'Discover', icon: '🌐', items: [
    { to: '/news', label: "What's new", icon: '🆕', hint: 'News, releases, videos, new hardware' },
    { to: '/store', label: 'Game Store', icon: '🛍', hint: 'Buy new C64 games from publishers worldwide' },
    { to: '/directory', label: 'Web directory', icon: '🧭', hint: 'Sites, communities and archives; load popular titles' },
    { to: '/events', label: 'Events', icon: '📅' },
    { to: '/magazines', label: 'Magazines', icon: '📚' },
    { to: '/bbs', label: 'BBS', icon: '📟', hint: 'Bulletin boards over telnet' },
  ] },
  { id: 'hobby', label: 'Hobby', icon: '🧰', items: [
    { to: '/studio', label: 'AI Studio', icon: '⌨', hint: 'Write BASIC, try it, load it on the C64' },
    { to: '/collection', label: 'Collection', icon: '📦' },
    { to: '/shop', label: 'Hardware', icon: '🛒' },
    { to: '/repair', label: 'Repair', icon: '🔧' },
  ] },
]

/** Every page of the menu, for the Ctrl+K list. */
export const PAGES: Item[] = [HOME, ...GROUPS.flatMap((g) => g.items), SETTINGS]

const KEY = 'c64.navCollapsed'
const matches = (item: Item, path: string) =>
  [item.to, ...(item.also ?? [])].some((p) => p !== '/' && (path === p || path.startsWith(p + '/')))

/**
 * The console's navigation, grouped by what you're doing: 🎮 Play · 📺 My C64 Ultimate · 🌐 Discover · 🧰 Hobby.
 * Desktop: a sidebar with collapsible groups (remembered; the current page's group stays open).
 * Phones: a bottom bar — Home · Play · C64 · Discover · More — each opening its group as a sheet.
 */
export function SideNav({ online, canInput, fresh }: { online: boolean; canInput: boolean; fresh: number }) {
  const { pathname } = useLocation()
  const groups = GROUPS.map((g) => ({ ...g, items: g.items.filter((i) => (!i.needsInput || canInput) && (BROWSER_PLAY || !i.browserPlay)) }))
  const current = groups.find((g) => g.items.some((i) => matches(i, pathname)))?.id ?? null
  const [collapsed, setCollapsed] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem(KEY) || '[]') } catch { return [] }
  })
  useEffect(() => { try { localStorage.setItem(KEY, JSON.stringify(collapsed)) } catch { /* private mode */ } }, [collapsed])
  const [sheet, setSheet] = useState<string | null>(null)
  useEffect(() => setSheet(null), [pathname])

  const toggle = (id: string) => setCollapsed((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]))
  const badge = (n: number) => n > 0 && <span className="nav-badge" aria-label={`${n} new`}>{n > 99 ? '99+' : n}</span>
  const link = (i: Item, groupId?: string) => (
    <NavLink key={i.to} to={i.to} end={i.to === '/'} title={groupId === 'c64' && !online ? `${i.hint ?? i.label} — your C64 is offline` : i.hint}
      className={({ isActive }) => `nav-link ${isActive || matches(i, pathname) ? 'active' : ''} ${groupId === 'c64' && !online ? 'nav-dim' : ''}`}>
      <span className="nav-icon" aria-hidden>{i.icon}</span>
      <span className="nav-label">{i.label}</span>
      {i.to === '/news' && badge(fresh)}
    </NavLink>
  )
  const heading = (g: Group, open: boolean) => (
    <button className="nav-head" onClick={() => toggle(g.id)} aria-expanded={open} title={open ? 'Fold this group' : 'Show this group'}>
      <span aria-hidden>{g.icon}</span>
      <span className="nav-head-label">{g.label}</span>
      {g.id === 'c64' && <span className={`nav-dot ${online ? 'on' : ''}`} title={online ? 'C64 online' : 'C64 offline'} />}
      {g.id === 'discover' && !open && badge(fresh)}
      <span className="nav-caret" aria-hidden>{open ? '▾' : '▸'}</span>
    </button>
  )

  // phones: four group tabs; Hobby and Settings share "More"
  const tabs = [
    { id: 'play', label: 'Play', icon: '🎮', groups: ['play'] },
    { id: 'c64', label: 'C64', icon: '📺', groups: ['c64'] },
    { id: 'discover', label: 'Discover', icon: '🌐', groups: ['discover'] },
    { id: 'more', label: 'More', icon: '☰', groups: ['hobby'] },
  ]
  const onSettings = pathname.startsWith('/settings')
  const sheetTab = tabs.find((t) => t.id === sheet)
  const sheetBox = useDialog(!!sheetTab, () => setSheet(null))

  return (
    <>
      <nav className="nav-desktop" aria-label="Main">
        {link(HOME)}
        {groups.map((g) => {
          const open = g.id === current || !collapsed.includes(g.id)
          return (
            <div key={g.id} className={`nav-section ${open ? 'open' : ''}`}>
              {heading(g, open)}
              {open && <div className="nav-items">{g.items.map((i) => link(i, g.id))}</div>}
            </div>
          )
        })}
        <div className="nav-bottom">{link(SETTINGS)}</div>
      </nav>

      <nav className="nav-mobile" aria-label="Main">
        <NavLink to="/" end className={({ isActive }) => `nav-tab ${isActive ? 'active' : ''}`}>
          <span aria-hidden>◉</span><span>Home</span>
        </NavLink>
        {tabs.map((t) => {
          const active = t.groups.includes(current ?? '') || (t.id === 'more' && onSettings)
          return (
            <button key={t.id} className={`nav-tab ${active ? 'active' : ''} ${sheet === t.id ? 'open' : ''}`}
              onClick={() => setSheet(sheet === t.id ? null : t.id)} aria-expanded={sheet === t.id}>
              <span aria-hidden>{t.icon}</span><span>{t.label}</span>
              {t.id === 'c64' && <span className={`nav-dot ${online ? 'on' : ''}`} />}
              {t.id === 'discover' && badge(fresh)}
            </button>
          )
        })}
      </nav>
      {sheetTab && (
        <div className="nav-sheet-backdrop" onClick={() => setSheet(null)}>
          <div ref={sheetBox} className="nav-sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-label={sheetTab.label}>
            {groups.filter((g) => sheetTab.groups.includes(g.id)).map((g) => (
              <div key={g.id}>
                <div className="nav-sheet-head">{g.icon} {g.label}{g.id === 'c64' && <span className="muted small"> · {online ? 'online' : 'offline'}</span>}</div>
                {g.items.map((i) => link(i, g.id))}
              </div>
            ))}
            {sheetTab.id === 'more' && link(SETTINGS)}
          </div>
        </div>
      )}
    </>
  )
}
