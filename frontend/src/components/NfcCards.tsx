import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { errorMessage } from '../services/api'
import { hobbyApi } from '../services/hobbyApi'
import type { CollectionItem } from '../services/hobbyApi'
import { platformApi, saveJson } from '../services/platformApi'
import type { NfcCard, NfcScan, Volume } from '../services/platformApi'
import { Card, Modal } from './common'
import { useToast } from './Toasts'

// Chrome on Android can read and write tags itself, on a secure (https) page. Everywhere else: the TeensyROM's menu or a phone app.
interface TagEvent { message: { records: { recordType: string; data?: DataView; encoding?: string }[] } }
interface Reader { scan: (o: { signal: AbortSignal }) => Promise<void>; write: (m: unknown, o: { overwrite: boolean; signal: AbortSignal }) => Promise<void>
  onreading: ((e: TagEvent) => void) | null; onreadingerror: (() => void) | null }
const NDEF = (window as unknown as { NDEFReader?: new () => Reader }).NDEFReader
const textOf = (e: TagEvent) => {
  const r = e.message.records.find((x) => x.recordType === 'text' && x.data)
  return r ? new TextDecoder(r.encoding).decode(r.data) : ''
}

export function NfcCards({ volumes }: { volumes: Volume[] }) {
  const toast = useToast()
  const navigate = useNavigate()
  const [cards, setCards] = useState<NfcCard[]>([])
  const [damaged, setDamaged] = useState<string | null>(null)
  const [things, setThings] = useState<CollectionItem[]>([])
  const [text, setText] = useState('')
  const [scan, setScan] = useState<NfcScan | null>(null)
  const [writing, setWriting] = useState<NfcCard | null>(null)
  const [readBack, setReadBack] = useState('')
  const [check, setCheck] = useState<{ same: boolean; message: string; want?: string; read?: string; at?: number } | null>(null)
  const [stamp, setStamp] = useState(Date.now())
  const reading = useRef<AbortController | null>(null)
  const load = useCallback(() => { platformApi.cards().then((r) => { setCards(r.cards); setDamaged(r.damaged) }).catch(() => {}) }, [])
  useEffect(load, [load])
  useEffect(() => { hobbyApi.collection().then((r) => setThings(r.items)).catch(() => {}); return () => reading.current?.abort() }, [])
  if (!cards.length && !damaged && !volumes.some((v) => v.kind === 'teensyrom')) return null
  const act = async (fn: () => Promise<unknown>, ok?: string) => { try { await fn(); if (ok) toast(ok, 'ok'); load() } catch (e) { toast(errorMessage(e), 'error') } }
  const pick = (f: File | undefined) => f && act(async () => { const r = await platformApi.importCards(JSON.parse(await f.text())); toast(`${r.added} cards added`, 'ok') })
  const look = (t: string) => act(async () => { setText(t); setScan(await platformApi.scanCard(t)) })
  const listen = (then: (t: string) => void) => act(async () => {
    reading.current?.abort()
    const stop = reading.current = new AbortController()
    const r = new NDEF!()
    r.onreading = (e) => { stop.abort(); then(textOf(e)) }
    r.onreadingerror = () => toast('The card could not be read. Hold it still and try again.', 'error')
    await r.scan({ signal: stop.signal })
    toast('Hold the card to the phone.', 'ok')
  })
  const compare = (card: NfcCard, t: string) => act(async () => { setReadBack(t); setCheck(await platformApi.checkCard(card.id, t)) })
  const write = (card: NfcCard) => act(async () => {
    reading.current?.abort()
    const stop = reading.current = new AbortController()
    toast('Hold an empty card to the phone.', 'ok')
    // never over what is on a card already, and never locked
    await new NDEF!().write({ records: [{ recordType: 'text', data: card.text, lang: 'en' }] }, { overwrite: false, signal: stop.signal })
    toast('Written. Take the card away, then hold it there again to check it.', 'ok')
    await listen((t) => compare(card, t))
  })
  const start = (how: 'teensyrom' | 'c64u') => act(async () => {
    const r = await platformApi.tapCard(text, how)
    toast(r.message, r.started ? 'ok' : 'error')
    if (r.started) navigate('/stream')
  })
  return (
    <Card title="NFC cards for the TeensyROM" className="nfc" actions={<>
      <button className="btn btn-sm" disabled={!cards.length} onClick={() => window.print()}>Print</button>
      <button className="btn btn-sm" disabled={!cards.length} onClick={() => saveJson('c64-nfc-cards.json', cards)}>Export</button>
      <label className="btn btn-sm">Import<input type="file" accept="application/json" hidden onChange={(e) => { pick(e.target.files?.[0]); e.target.value = '' }} /></label>
    </>}>
      {damaged && <div className="banner banner-warn"><p>{damaged}</p>
        <button className="btn btn-sm" onClick={() => act(platformApi.newCards, 'New list started. The old file is kept.')}>Start a new list</button></div>}
      <p className="muted small">Add a card from a game&apos;s page after copying it to the cartridge, then press Write for the steps.</p>
      <form className="row-actions" onSubmit={(e) => { e.preventDefault(); look(text) }}>
        <input aria-label="Text on a card" placeholder="Try a card: SD:Games/file.prg" value={text} onChange={(e) => { setText(e.target.value); setScan(null) }} />
        <button className="btn btn-sm" disabled={!text.trim()}>What is this card?</button>
        {NDEF && <button type="button" className="btn btn-sm" onClick={() => listen(look)}>Read with this phone</button>}
      </form>
      {scan && <div role="status" className="banner banner-info"><p>{scan.message}</p>
        {scan.locationId && <button className="btn btn-sm" onClick={() => act(() => platformApi.addCard(scan.locationId!, ''), 'Card added')}>Add a card for it</button>}
        {scan.ways.map((w) => <button key={w.how} className="btn btn-sm btn-primary" onClick={() => start(w.how)}>{w.label}</button>)}</div>}
      <div className="nfc-print">{cards.map((c) => {
        const thing = things.find((t) => t.id === c.collectionId)
        return (
          <div key={c.id} className="nfc-card">
            {c.picture && <img className="nfc-art" src={`/api/nfc/cards/${c.id}/picture?v=${stamp}`} alt="" />}
            <strong>{c.label}</strong><code>{c.text}</code>
            {thing && <span className="small">{thing.title}{thing.location ? `, ${thing.location}` : ''}</span>}
            {c.gameId && <img width={72} height={72} alt="QR code to the game's page" title="Opens the game's page. It does not start the game."
              src={`/api/access/qr.svg?url=${encodeURIComponent(`${location.origin}/games/${c.gameId}`)}`} />}
            <div className="no-print">
              {!c.fileThere && <span className="badge badge-unverified">File not seen</span>}
              {c.checkedAt && <span className="badge badge-supported">Checked</span>}
              {!c.fitsNtag213 && <span className="muted small">Too long for an NTAG213. Use an NTAG215 or 216.</span>}
              {c.instead.map((x) => <button key={x.locationId} className="btn btn-sm" title="The card has to be written again afterwards"
                onClick={() => act(() => platformApi.changeCard(c.id, { locationId: x.locationId }), 'Changed. Write the card again.')}>Use {x.text}</button>)}
              <div className="row-actions">
                <button className="btn btn-sm btn-primary" onClick={() => { setWriting(c); setCheck(null); setReadBack('') }}>Write</button>
                <button className="btn btn-sm" onClick={() => { const n = prompt('Name on the card', c.label); if (n?.trim()) act(() => platformApi.changeCard(c.id, { label: n })) }}>Rename</button>
                <label className="btn btn-sm">Picture<input type="file" accept="image/*" hidden onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) act(async () => { await platformApi.cardPicture(c.id, f); setStamp(Date.now()) })
                  e.target.value = ''
                }} /></label>
                {c.picture && <button className="btn btn-sm btn-ghost" onClick={() => act(() => platformApi.cardPicture(c.id, null))}>No picture</button>}
                <button className="btn btn-sm btn-ghost" onClick={() => act(() => platformApi.removeCard(c.id))}>Remove</button>
              </div>
              {things.length > 0 && <select aria-label={`What ${c.label} belongs to`} value={c.collectionId ?? 0} onChange={(e) => act(() => platformApi.changeCard(c.id, { collectionId: Number(e.target.value) }))}>
                <option value={0}>Not in my collection</option>{things.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}</select>}
            </div>
          </div>)
      })}</div>
      <Modal open={!!writing} title={writing ? `Write ${writing.label}` : ''} onClose={() => { reading.current?.abort(); setWriting(null) }}>
        {writing && <>
          <ol>
            <li>Take a card that is an NTAG213, 215 or 216.</li>
            <li>On the TeensyROM, choose the file and write the tag from its own menu. Or use an NFC app on a phone: one record of the type Text, with exactly this text:<br />
              <code>{writing.text}</code> <button className="btn btn-sm" onClick={() => navigator.clipboard?.writeText(writing.text).then(() => toast('Copied', 'ok')).catch(() => toast('Copy it by hand.', 'error'))}>Copy</button></li>
            <li>Read the card again and put the text here to check it. Don&apos;t lock the card: a locked card can never be changed.</li>
          </ol>
          {NDEF && <button className="btn btn-primary" onClick={() => write(writing)}>Write with this phone</button>}
          <form className="row-actions" onSubmit={(e) => { e.preventDefault(); compare(writing, readBack) }}>
            <input aria-label="Text read from the card" placeholder="Text read from the card" value={readBack} onChange={(e) => { setReadBack(e.target.value); setCheck(null) }} />
            <button className="btn btn-sm">Check</button>
            {NDEF && <button type="button" className="btn btn-sm" onClick={() => listen((t) => compare(writing, t))}>Read it</button>}
          </form>
          {check && <div role="status" className={`banner ${check.same ? 'banner-info' : 'banner-warn'}`}><p>{check.message}</p>
            {!check.same && <p><code>{check.read?.slice(0, check.at)}<mark>{check.read?.slice(check.at) || '(ends here)'}</mark></code><br />should be<br />
              <code>{check.want?.slice(0, check.at)}<mark>{check.want?.slice(check.at) || '(ends here)'}</mark></code></p>}</div>}
        </>}
      </Modal>
    </Card>
  )
}
