#!/usr/bin/env python3
"""Holt aktuelle ETF-Kurse (EUR) von Yahoo Finance fuer die ETF-Depot-App.

Aufruf: python3 etf-kurse/kurse.py <ordner-mit-depot-json> <ausgabe.json>
Der Ordner enthaelt die Dokumente aus data/users/me (t_*.json, s_*.json,
optional kurse.json mit bereits aufgeloesten Symbolen). Die Ausgabe ist das
neue Dokument "kurse" fuer die App.
"""
import datetime, glob, json, os, re, sys, time, urllib.parse, urllib.request

UA = {"User-Agent": "Mozilla/5.0"}
# Bevorzugte Boersenplaetze in EUR, beste zuerst
SUFFIX_RANG = [".DE", ".F", ".SG", ".DU", ".MU", ".BE", ".HM", ".AS", ".MI", ".PA", ".VI"]


def slug(s):
    return (re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", str(s).lower()))[:60]) or "x"


def get_json(url):
    for versuch in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            if versuch == 2 or getattr(e, "code", 0) == 404:
                print(f"  Fehler bei {url[:90]}: {e}", file=sys.stderr)
                return None
            time.sleep(1.5 * (versuch + 1))


def suche(q):
    u = "https://query2.finance.yahoo.com/v1/finance/search?" + urllib.parse.urlencode(
        {"q": q, "quotesCount": 15, "newsCount": 0, "lang": "de-DE", "region": "DE"})
    d = get_json(u) or {}
    return d.get("quotes", [])


def chart(symbol, rng="5d", interval="1d"):
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range={rng}&interval={interval}"
    d = get_json(u) or {}
    r = (d.get("chart") or {}).get("result") or []
    return r[0] if r else None


def rang(sym):
    for i, s in enumerate(SUFFIX_RANG):
        if sym.upper().endswith(s):
            return i
    return 99


def kurz(n):
    """'iShares Core MSCI World UCITS ETF USD (Acc)' -> 'iShares Core MSCI World'"""
    return re.split(r"\s+(UCITS|ETF)\b", re.sub(r"\(.*?\)", "", n))[0].strip()


def aufloesen(isin, name, mit_historie=False):
    """Findet ein Yahoo-Symbol, das in EUR notiert, aktuelle Kurse (und auf Wunsch Historie) hat."""
    kandidaten = []
    def dazu(sym):
        if sym and sym not in kandidaten:
            kandidaten.append(sym)
    isin_artig = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}\d\.")
    if isin:
        # Haupt-Ticker aus der ISIN-Suche, dann derselbe Ticker an EUR-Boersen
        isin_treffer = suche(isin)
        for t in isin_treffer:
            basis = (t.get("symbol") or "").split(".")[0]
            if basis and not isin_artig.match(basis + "."):
                for suf in SUFFIX_RANG:
                    dazu(basis + suf)
        dazu(isin + ".SG")
    if name or isin:
        namens = []
        fragen = [name, kurz(name)] + [kurz(t.get("longname") or "") for t in (isin_treffer if isin else []) if t.get("longname")]
        for q in dict.fromkeys(f for f in fragen if f):
            namens += [t.get("symbol") for t in suche(q) if t.get("symbol") and "." in t.get("symbol")]
        namens = [x for x in namens if not (isin and isin_artig.match(x) and not x.startswith(isin))]
        for x in sorted(dict.fromkeys(namens), key=rang):
            dazu(x)
    jetzt = time.time()
    for s in kandidaten[:24]:
        c = chart(s, "1mo" if mit_historie else "5d")
        m = (c or {}).get("meta") or {}
        if m.get("currency") != "EUR" or not m.get("regularMarketPrice") or jetzt - m.get("regularMarketTime", 0) > 10 * 86400:
            continue
        if mit_historie and len(c.get("timestamp") or []) < 5:
            continue
        return s
    return None


def main(ordner, ausgabe):
    docs = {}
    for f in glob.glob(os.path.join(ordner, "**", "*.json"), recursive=True):
        try:
            d = json.load(open(f, encoding="utf8"))
            if isinstance(d, dict) and isinstance(d.get("data"), dict) and ("version" in d or "id" in d):
                d = d["data"]  # Huelle aus ArtifactData-Export entfernen
            docs[os.path.splitext(os.path.basename(f))[0]] = d
        except Exception:  # noqa: BLE001
            pass
    alt = (docs.get("kurse") or {}).get("quotes") or {}
    instr = {}  # key -> {isin, name, seit}
    for i, d in docs.items():
        if i.startswith("t_") or i.startswith("s_"):
            isin = (d.get("isin") or "").strip().upper()
            name = d.get("name") or ""
            key = isin or slug(name)
            e = instr.setdefault(key, {"isin": isin, "name": name, "seit": None})
            start = d.get("start") if i.startswith("s_") else d.get("date")
            if start:
                e["seit"] = min(filter(None, [e["seit"], start]))
    quotes = {}
    for key, e in instr.items():
        sym = (alt.get(key) or {}).get("symbol") or aufloesen(e["isin"], e["name"], bool(e["seit"]))
        if not sym:
            print(f"Kein Kurs gefunden fuer {e['name'] or key}", file=sys.stderr)
            continue
        rng = "5d"
        if e["seit"]:
            jahre = (datetime.date.today() - datetime.date.fromisoformat(e["seit"])).days / 365 + 0.1
            rng = "1y" if jahre <= 1 else "2y" if jahre <= 2 else "5y" if jahre <= 5 else "10y"
        c = chart(sym, rng)
        if e["seit"] and len((c or {}).get("timestamp") or []) < 5:
            # gespeichertes Symbol liefert keinen Verlauf: neu suchen
            neu = aufloesen(e["isin"], e["name"], True)
            if neu and neu != sym:
                sym, c = neu, chart(neu, rng)
        m = (c or {}).get("meta") or {}
        if not m.get("regularMarketPrice"):
            print(f"Kein Kurs fuer {sym}", file=sys.stderr)
            continue
        t = datetime.datetime.fromtimestamp(m["regularMarketTime"], datetime.timezone.utc)
        q = {"symbol": sym, "price": round(m["regularMarketPrice"], 4), "currency": m.get("currency"),
             "time": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "date": t.strftime("%Y-%m-%d"),
             "name": m.get("longName") or m.get("shortName") or e["name"]}
        if e["seit"]:
            ts = c.get("timestamp") or []
            cl = ((c.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            hist = {}
            for a, b in zip(ts, cl):
                d = datetime.datetime.fromtimestamp(a, datetime.timezone.utc).strftime("%Y-%m-%d")
                if b and d >= e["seit"]:
                    hist[d] = round(b, 4)
            q["hist"] = hist
        # Intraday: letzter Handelstag in Minuten, letzte 5 Tage in 15 Minuten
        for feld, rng_i, iv in (("day", "1d", "1m"), ("week", "5d", "15m")):
            ci = chart(sym, rng_i, iv)
            if not ci:
                continue
            ts = ci.get("timestamp") or []
            cl = ((ci.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            t_out, c_out = [], []
            for a, b in zip(ts, cl):
                if b:
                    t_out.append(a); c_out.append(round(b, 4))
            if t_out:
                q[feld] = {"t": t_out, "c": c_out}
            if feld == "day":
                mi = ci.get("meta") or {}
                q["prev"] = mi.get("chartPreviousClose") or mi.get("previousClose")
                if mi.get("regularMarketPrice"):
                    q["price"] = round(mi["regularMarketPrice"], 4)
                    t = datetime.datetime.fromtimestamp(mi["regularMarketTime"], datetime.timezone.utc)
                    q["time"], q["date"] = t.strftime("%Y-%m-%dT%H:%M:%SZ"), t.strftime("%Y-%m-%d")
        quotes[key] = q
        print(f"{e['name'] or key}: {q['price']} {q['currency']} ({sym})")
    json.dump({"stand": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "quotes": quotes},
              open(ausgabe, "w", encoding="utf8"))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
