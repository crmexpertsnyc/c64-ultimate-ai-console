import { PLACE, placeText } from '../services/places'
import type { PlaceName } from '../services/places'
import type { GamePlace } from '../shared/types'
import './places.css'

export function PlaceLabel({ place, text, away = false }: { place: PlaceName; text?: string; away?: boolean }) {
  const p = PLACE[place]
  return <span className={`place place-${place} ${away ? 'away' : ''}`}
    title={away ? `${p.tip} Not connected right now.` : p.tip}>{text ?? p.label}</span>
}

/** One label for each place a game is in. */
export function Places({ places }: { places: GamePlace[] | undefined }) {
  if (!places) return null
  return (
    <div className="places" aria-label="Where this game is">
      {places.length ? places.map((p) => <PlaceLabel key={p.place} place={p.place} text={placeText(p)} away={!p.connected} />)
        : <PlaceLabel place="nowhere" />}
    </div>
  )
}
