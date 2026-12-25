/** Where Tab goes at the edge of a dialog with `count` controls: an index, -1 for the dialog itself, null when the browser may do it. */
export function nextFocus(count: number, at: number, back: boolean): number | null {
  if (!count) return -1
  if (at < 0) return back ? count - 1 : 0
  if (back && at === 0) return count - 1
  if (!back && at === count - 1) return 0
  return null
}

/** How well `label` answers what was typed: 0 = not at all. Every word has to be in it; the start of a word counts more. */
export function rank(query: string, label: string, hint = ''): number {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  const name = label.toLowerCase()
  const more = hint.toLowerCase()
  let score = words.length ? 0 : 1
  for (const w of words) {
    if (name.startsWith(w)) score += 4
    else if (name.includes(` ${w}`)) score += 3
    else if (name.includes(w)) score += 2
    else if (more.includes(w)) score += 1
    else return 0
  }
  return score
}
