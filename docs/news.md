# 🆕 What's new: C64 news, new releases and videos

The console checks these feeds every 30 minutes (Settings: `NEWS_MONITOR`, on by default):

| Source | What | In the app |
|---|---|---|
| CSDb latest releases | New games, cracks, demos, intros, music and graphics from the scene | ▶ 💻 play in the browser or 📺 on the C64 with one click. The file is downloaded from CSDb into the library; only files hosted on CSDb can be added this way. |
| itch.io, worldwide (newest, new & popular, tag C64), plus Psytronik's and Protovision's pages | Homebrew games | ⬇ Get it on itch.io ↗: play, buy or download it there. On the PC that RetroPilot runs on, the finished download is unpacked and added to your library by itself |
| Publishers' shops (🛍 Game Store, below) | New physical releases, once a day | 🛍 Buy ↗ on the publisher's site |
| Indie Retro News, RetroGamerNation, Commodore Spain, RetroMagazine World (Italy), Games That Weren't and Time Extension (UK), RetroRGB (US), TPUG (Canada), Individual Computers (Germany), demoparty.net and others. General retro sites are filtered to Commodore stories | News articles | Summary, plus a link to the article |
| YouTube: 27 channels (list in `app/services/news.py` → `FEEDS`). C64-only: Protovision, RetroGamerNation, FREEZE64, The Highlander C64 Gaming, Retro C64 Gaming, C64 Television, Commodore-64 longplays, Transmission64 Demoparty, EverythingSid, Official Commodore. Filtered: Retro Recipes, 8-Bit Show And Tell, Shallan, Chicken 64, Commodore Realm, Linus Åkesson, The 8-Bit Guy, Jan Beta, ChinnyVision, 20th Century Gaming, Adrian's Digital Basement, MonroeWorld, Noel's Retro Lab, The Retro Hour | Videos (kept for a year) | 🎬 Watched in the app with YouTube's privacy-enhanced player. Channels that aren't only about the C64 are filtered to videos that mention it. Shorts are skipped. |

| Web directory feeds (`app/data/directory.json`), every 2 hours | C64 blogs and publishers, Amiga news, firmware and emulator releases, remixes, Pouët demos and more YouTube channels | Topic buttons: C64, Amiga, Hardware & firmware, Emulators & tools, Music. Amiga items stay out of the C64 lists. Pouët demos stored on scene.org or CSDb load with one click. |

- **🔥 Being talked about:** names that at least two sites or channels mentioned in the last two weeks.
- **YouTube** refuses frequent readers, so each channel is read at most every 3 hours, one at a time. After three refusals
  in a row the console waits for the next check.
- **New-item alerts:** new items appear as a 🆕 badge on **What's new** in the menu and as a short pop-up message.
- **🤖 This week in C64:** the AI reads the last 7 days of items and picks the ones worth a look.

## 🔥 Most popular and 📈 Trending

Each source's own numbers are used:

- **CSDb:** downloads, comments, votes and the 0–10 user rating, read from the release page.
  - CSDb shows the average only after 8 votes, but the vote count is visible before then.
  - The rating is weighted by how many votes it has, so 3 votes of 10 don't beat 100 votes of 9.5.
- **itch.io:** number of ratings, the star average, and the place on its worldwide "new & popular" list.
- **Publishers' shops:** they share no sales numbers, so their games have no popularity and show under Newest.
- **YouTube:** views and likes (included in the channel feed).

Because downloads and views aren't on the same scale, each item gets a **percentile within its own source**. "🔥 Top 5%"
means it beats 95% of recent releases on that site.

**Trending** uses the same numbers divided by age, so a day-old release with 300 downloads beats a month-old one with 500.

Release pages are re-read every 6 hours for the first two weeks and daily until 60 days old. The console reads one page at a
time, about a second apart. Items older than 120 days are removed, except releases added to the library.

API:
- `GET /api/news?kind=release|news|video&category=&q=&sort=newest|popular|trending`
- `POST /api/news/refresh`
- `GET /api/news/new?since=`
- `GET|POST /api/news/digest`
- `POST /api/news/{id}/add` → `{gameId}`

**🌍 Where this comes from**, at the bottom of the page, lists every source with its country.

## 🧭 Web directory

C64 and Amiga sites, communities, archives, channels and user groups, with a search. Marks show which sites What's new
reads (📰), which ones load titles directly (🕹) and which ones are in the Game Store (🛍).

**Find a title and load it** searches the Internet Archive, C64.com, Games That Weren't, Pouët and Covert Bitops. 📺 Play on C64
or 💻 Play in browser downloads the title into the library and starts it. The shelves list the Internet Archive's most downloaded
C64 titles. Other sites open in a new tab: save the file there, then drop it into the Library.

| Refreshed | How often |
|---|---|
| News, releases and videos | every 30 minutes; directory feeds every 2 hours |
| Titles to load, Game Store prices, new hardware, events | daily |
| Every site in the directory, event sites, magazines, BBS list | weekly |

The weekly check notes sites that don't answer, stops linking addresses that have become something else (for example a
gambling site), starts reading news feeds it finds, and lists new sites from AMID64 and HVSC under **Newly found**.
Facebook, Reddit and YouTube pages are links only and aren't checked. Change the timetable, or run a check now, in
Settings → Sources & updates. To add a site, add a line to `backend/app/data/directory.json`.

API: `GET /api/directory`, `GET /api/directory/shelves`, `POST /api/directory/refresh`, `GET /api/news/topics`

## 🛍 Game Store

C64 games on sale, read once a day (or with **Check prices now**): cover, price, format and stock, with search and filters
by publisher, country and format. **Buy ↗** opens the seller's own page: the console takes no payment and earns nothing.

| Shop | Country |
|---|---|
| itch.io developers (paid C64 games) | Worldwide |
| Psytronik, Bitmap Soft, Thalamus Digital, RGCD, The Future Was 8 Bit | United Kingdom |
| Protovision, poly.play | Germany |
| Double Sided Games | Canada |

Knights of Bytes, Cronosoft, K&A Plus and EveryGameGoing are linked only: they have no readable product list, or refuse
or block automated readers. "Best sellers first" uses itch.io's own best-seller list, mixed with a game from each publisher
in turn. If a shop can't be reached, its last known list stays. To add a shop, add it to `SHOPS` in
`app/services/game_store.py` (Big Cartel and WooCommerce shops need only that one entry).

API: `GET /api/store`, `POST /api/store/refresh`
