"""Which tenders (CPV codes) do companies with main activity KD 62.01 win? Read-only queries against open.ejn.gov.ba."""
import json, urllib.request, urllib.parse, collections, sys

BASE = "https://open.ejn.gov.ba/"
SINCE = sys.argv[1] if len(sys.argv) > 1 else "2025-01-01"


def get(entity, **params):
    # The server caps pages at 50 rows and returns @odata.nextLink for the rest.
    q = {f"${k}": v for k, v in params.items()}
    url, out = BASE + entity + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote), []
    while url:
        with urllib.request.urlopen(url, timeout=120) as r:
            page = json.load(r)
        out += page["value"]
        url = page.get("@odata.nextLink")
    return out


def get_in(entity, field, ids, extra="", **params):
    ids, out = sorted(set(ids)), []
    for i in range(0, len(ids), 80):
        chunk = ",".join(map(str, ids[i:i + 80]))
        f = f"{field} in ({chunk})" + (f" and {extra}" if extra else "")
        out += get(entity, filter=f, **params)
    return out


sup = get("SupplierActivityTypeLinks", filter="ActivityTypeId eq 1715 and IsMain eq true", select="SupplierId,SuppilerName")
names = {s["SupplierId"]: s["SuppilerName"] for s in sup}
print(f"62.01 suppliers: {len(names)}", file=sys.stderr)

links = get_in("SupplierGroupSupplierLinks", "SupplierId", names, select="SupplierGroupId,SupplierId")
grp_sup = collections.defaultdict(set)
for l in links:
    grp_sup[l["SupplierGroupId"]].add(l["SupplierId"])
groups = get_in("SupplierGroups", "Id", grp_sup, f"IsAwarded eq true and LastUpdated ge {SINCE}T00:00:00Z", select="Id,LotId")
lot_sup = collections.defaultdict(set)
for g in groups:
    if g["LotId"]:
        lot_sup[g["LotId"]] |= grp_sup[g["Id"]]
print(f"awarded lots since {SINCE}: {len(lot_sup)}", file=sys.stderr)

lots = {l["Id"]: l for l in get_in("Lots", "Id", lot_sup, select="Id,ProcedureName,ContractingAuthorityName,EstimatedValue,ContractType")}
cpvl = get_in("LotCpvCodeLinks", "LotId", lot_sup, "IsMain eq true", select="LotId,CpvCodeId")
cpv = {c["Id"]: c for c in get_in("CpvCodes", "Id", [c["CpvCodeId"] for c in cpvl], select="Id,Code,Description")}
lot_cpv = {c["LotId"]: cpv[c["CpvCodeId"]] for c in cpvl if c["CpvCodeId"] in cpv}

json.dump({"names": {str(k): v for k, v in names.items()},
           "lots": [{**lots.get(lid, {"Id": lid}), "suppliers": sorted(names[s] for s in ss),
                     "cpv": lot_cpv.get(lid, {}).get("Code"), "cpvDesc": lot_cpv.get(lid, {}).get("Description")}
                    for lid, ss in lot_sup.items()]},
          open(sys.argv[2] if len(sys.argv) > 2 else "kd6201.json", "w"), ensure_ascii=False)
print("ok", file=sys.stderr)
