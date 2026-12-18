# py-tenderi

RSS feed of **open public tenders in Bosnia and Herzegovina** for software development and IT services, built from the public [e-Nabavke OpenAPI](https://open.ejn.gov.ba/docs/index.html) of the BiH Public Procurement Agency. It needs no login, uses only the Python standard library, and works with any RSS reader (FreshRSS, Miniflux, …).

## How it works

1. It looks up CPV codes that start with the configured prefixes (`CpvCodes`).
2. It finds lots linked to those codes and updated in the last `LOOKBACK_DAYS` days (`LotCpvCodeLinks`).
3. It keeps lots that are still open: `Status = Announced` and the bid deadline is in the future (`Lots`).
4. It adds notice data (`ProcurementNotices`): publication date, bidder requirements, contact person.
5. It serves one RSS item per lot: tender name, contracting authority, estimated value in KM, deadlines, procedure type, award criterion, contract duration, place of delivery, CPV codes, bidder requirements and contact. Fields that only say "see the tender documentation" are left out.

The API returns at most 50 rows per page. The script follows `@odata.nextLink` to get the rest.

## Run

```bash
docker compose up -d --build
# feed: http://<host>:8095/rss.xml   health: http://<host>:8095/health
```

Without Docker:

```bash
python3 tenderi.py                # serve on :8080
python3 tenderi.py --once out.xml # write the feed once and exit
```

## Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `CPV_PREFIXES` | `720,722,725,726,728,72413` | CPV code prefixes to include |
| `LOOKBACK_DAYS` | `45` | only look at lots updated in this window |
| `REFRESH_MINUTES` | `60` | how often the feed is rebuilt |
| `LINK_TEMPLATE` | `https://www.ejn.gov.ba/Announcement/Search` | item link; `{procedure_id}`, `{lot_id}` and `{procedure_number}` are available |
| `FEED_TITLE` | `e-Nabavke BiH – IT tenderi` | channel title |
| `PORT` | `8080` | HTTP port inside the container |

### Useful CPV prefixes

| Prefix | Meaning |
|---|---|
| `720` | the generic code 72000000 *IT services: consulting, software development, Internet and support*, often used for whole development contracts |
| `722` | software programming and consulting (`7221` package programming, `7222` systems/IT consulting, `7226` software development and maintenance) |
| `725` | computer-related services |
| `726` | computer support and consultancy |
| `728` | computer audit and testing |
| `72413` | website design |
| `480` | the generic code 48000000 *software packages and information systems*: mixes licences and whole systems (optional) |
| `48` | software packages (mostly licence purchases, so not included by default) |

## Why these defaults

Companies registered under KD BiH **62.01** (*Računarsko programiranje*, 462 companies) won 5,184 lots between January 2025 and December 2026. Their most common main CPV codes were 72267000 (software maintenance), 72000000 (generic IT services, the largest by value), 72267100, 72210000 and 48000000. The default prefixes cover 46% of the value of those contracts, or 58% with `480` added. Most of the rest is hardware and hardware maintenance (302, 503).

Reproduce with `python3 analysis/kd6201.py 2025-01-01 kd6201.json` (takes ~30 minutes, read-only API calls).

## Notes

- Neither e-Nabavke portal has a public link to a single tender: the old portal opens notices in a modal window and the new one needs a login. Items therefore link to the notice search; search by the procedure number shown in the item. The technical specification is only in the tender documentation, which bidders download after registering.
- KD BiH activity code **62.01** (*Računarsko programiranje*) classifies companies, not tenders. Tenders are classified by CPV.
