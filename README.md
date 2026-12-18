# py-tenderi

RSS feed of **open public tenders in Bosnia and Herzegovina** for software development and IT services, built from the public [e-Nabavke OpenAPI](https://open.ejn.gov.ba/docs/index.html) of the BiH Public Procurement Agency. It needs no login, uses only the Python standard library, and works with any RSS reader (FreshRSS, Miniflux, …).

## How it works

1. It looks up CPV codes that start with the configured prefixes (`CpvCodes`).
2. It finds lots linked to those codes and updated in the last `LOOKBACK_DAYS` days (`LotCpvCodeLinks`).
3. It keeps lots that are still open: `Status = Announced` and the bid deadline is in the future (`Lots`).
4. It serves one RSS item per lot: tender name, contracting authority, estimated value in KM, bid deadline, procedure number and CPV codes.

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
| `CPV_PREFIXES` | `722,725,726,728` | CPV code prefixes to include |
| `LOOKBACK_DAYS` | `45` | only look at lots updated in this window |
| `REFRESH_MINUTES` | `60` | how often the feed is rebuilt |
| `LINK_TEMPLATE` | `https://next.ejn.gov.ba/advertisement/procurement/{procedure_id}` | item link; `{procedure_id}` and `{lot_id}` are available |
| `FEED_TITLE` | `e-Nabavke BiH – IT tenderi` | channel title |
| `PORT` | `8080` | HTTP port inside the container |

### Useful CPV prefixes

| Prefix | Meaning |
|---|---|
| `722` | software programming and consulting (`7221` package programming, `7222` systems/IT consulting, `7226` software development and maintenance) |
| `725` | computer-related services |
| `726` | computer support and consultancy |
| `728` | computer audit and testing |
| `48` | software packages (mostly licence purchases, so not included by default) |

## Notes

- The item link format of the portal (an Angular app) has not been verified. If a link doesn't open the tender, search the portal for the procedure number shown in the item.
- KD BiH activity code **62.01** (*Računarsko programiranje*) classifies companies, not tenders. Tenders are classified by CPV.
