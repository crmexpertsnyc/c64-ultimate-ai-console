# Sharing "worked / did not work" results

Compatibility, Shared: save a file with your own results, or bring in a file of somebody else. Nothing is sent by the app, and
the page shows exactly what the file holds before you save it.

## The file, version 1
```json
{"format": "retropilot-results", "version": 1, "results": [
  {"id": "16 hex digits", "sha256": "64 hex digits", "title": "Orbit Runner", "worked": true, "kind": "hardware",
   "product": "C64 Ultimate", "firmware": "1.2.1", "method": "run_prg", "format": "prg", "month": "2026-12"}]}
```
- Needed: `id`, `sha256` (of the file that was started), `title`, `worked`, `kind` (`hardware` or `simulator`), `month`.
- Optional: `product`, `firmware`, `method`, `format`, `needs`, `note` (only when you tick it).
- Left out on purpose: names, paths, addresses, exact times, pictures and files. Text that looks like one is removed.
- Limits: 500 results and 1 MB a file. Another version number is refused; unreadable lines are counted and left out.

## Bringing one in
It waits until you say yes, and can be taken back as a whole. The same result counts once, however often it arrives. It counts
as "community": your own results always come first, disagreement is shown, and small numbers are called small. A result never
becomes a setting.

## Exchange point (off by default)
With `EXCHANGE_POINT` on, others on your network can leave a file at `POST /api/exchange/v1/results` (10 an hour each) and
fetch what you approved with `GET`. The sender gets a receipt to take it back with `DELETE`. An agent can't turn this on.

There is no public service. To run one you would need a computer that is always on, HTTPS in front of the console, a console
password, and somebody who reads what arrives. It has only been tested on one computer.
