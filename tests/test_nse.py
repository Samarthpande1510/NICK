import io
import urllib.error
import zipfile
from datetime import date, timedelta

import polars as pl
import pytest

from nick.cli import main
from nick.data import nse
from nick.data.nifty import Dataset, load, read_events, read_membership, save, to_panel

OLD_HEAD = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n"
NEW_HEAD = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,"
    "StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,"
    "SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd\n"
)


def old_row(sym, px, series="EQ", vol=1000):
    return f"{sym},{series},{px},{px + 1},{px - 1},{px},{px},{px},{vol},1,28-MAR-2014,10,INE,\n"


def new_row(sym, px, series="EQ", vol=1000):
    return f"d,d,CM,NSE,STK,1,INE,{sym},{series},,,,,{sym},{px},{px + 1},{px - 1},{px},{px},{px},,{px},,,{vol},1,1\n"


def zipped(text):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", text)
    return b.getvalue()


def test_urls():
    assert nse.day_url(date(2014, 3, 28)).endswith(
        "/historical/EQUITIES/2014/MAR/cm28MAR2014bhav.csv.zip"
    )
    assert nse.day_url(date(2024, 7, 8)).endswith(
        "/cm/BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip"
    )


def test_both_formats_give_the_same_rows():
    a = nse.parse_day(OLD_HEAD + old_row("HDFC", 100) + old_row("HDFC", 5, "N1"))
    b = nse.parse_day(NEW_HEAD + new_row("HDFC", 100) + new_row("HDFC", 5, "N1"))
    assert a == b
    assert a[0]["close"] == "100" and a[0]["volume"] == "1000"
    with pytest.raises(ValueError, match="CLOSE"):
        nse.parse_day("SYMBOL,SERIES,OPEN\nA,EQ,1\n")


def test_cache_retry_and_missing_day(tmp_path):
    calls = []

    def get(url):
        calls.append(url)
        if len(calls) == 1:
            raise OSError("reset")
        return zipped(OLD_HEAD + old_row("HDFC", 100))

    d = date(2014, 3, 28)
    first = nse.read_day(d, tmp_path, get, wait=0)
    assert len(calls) == 2
    assert nse.read_day(d, tmp_path, get) == first
    assert len(calls) == 2

    def none(url):
        raise urllib.error.HTTPError(url, 404, "no", {}, None)

    assert nse.read_day(date(2014, 3, 31), tmp_path, none) is None

    def blocked(url):
        raise urllib.error.HTTPError(url, 403, "no", {}, None)

    with pytest.raises(OSError):
        nse.read_day(date(2014, 4, 1), tmp_path, blocked, wait=0)


def days(start, n):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def dataset(ds, names, failed):
    rows = [
        {
            "date": d,
            "symbol": s,
            "open": 50.0,
            "high": 51.0,
            "low": 49.0,
            "close": 50.0,
            "volume": 9.0,
        }
        for s in names
        for d in ds
    ]
    acts = pl.DataFrame(
        schema={"symbol": pl.Utf8, "ex_date": pl.Date, "kind": pl.Utf8, "value": pl.Float64}
    )
    return Dataset(pl.DataFrame(rows), acts, read_membership(), {"failed": failed})


def serve(ds, row):
    def get(url):
        day = next((d for d in ds if nse.day_url(d) == url), None)
        if day is None:
            raise urllib.error.HTTPError(url, 404, "no", {}, None)
        text = row(day)
        return zipped((NEW_HEAD if day >= nse.NEW_FORMAT_FROM else OLD_HEAD) + text)

    return get


def test_every_price_comes_from_nse(tmp_path, monkeypatch, capsys):
    ds = days(date(2010, 8, 10), 12)
    saturday = date(2010, 8, 14)
    old = dataset(ds, ["HDFCBANK"], ["HDFC: no data", "NOPE: no data"])
    old.meta["dividends"] = "as paid"
    save(old, tmp_path / "d")

    def row(day):
        px = 3000 if day < date(2010, 8, 18) else 600
        return old_row("HDFC", px, "BE") + old_row("HDFC", px) + old_row("HDFCBANK", 70)

    get = serve([*ds, saturday], row)
    monkeypatch.setattr(nse.replace_prices, "__defaults__", (get, 2, False))
    args = ["data", "nse", str(tmp_path / "d"), "--cache", str(tmp_path / "c")]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "saved 26 rows for 2 stocks" in out and "no prices: NOPE" in out
    new = load(tmp_path / "d")
    assert saturday in new.prices["date"].to_list()
    assert new.prices.filter(pl.col("symbol") == "HDFCBANK")["close"].unique().to_list() == [70]
    assert new.actions.to_dicts() == [
        {"symbol": "HDFC", "ex_date": date(2010, 8, 18), "kind": "split", "value": 5.0}
    ]
    assert new.meta["issues"] == []
    assert [a.split for a in to_panel(new).actions] == [5.0]
    assert "2010-08-15" in (tmp_path / "c" / "no_file.txt").read_text()

    assert main(args) == 0
    assert "already has NSE's prices" in capsys.readouterr().out


def test_an_old_download_is_refused(tmp_path, capsys):
    save(dataset(days(date(2010, 8, 10), 2), ["HDFCBANK"], []), tmp_path / "d")
    assert main(["data", "nse", str(tmp_path / "d"), "--cache", str(tmp_path / "c")]) == 1
    assert "run `nk data download` again" in capsys.readouterr().out


def test_days_without_a_file_are_asked_once(tmp_path):
    asked = []

    def get(url):
        asked.append(url)
        raise urllib.error.HTTPError(url, 404, "no", {}, None)

    today = date.today()
    for _ in range(2):
        nse.prices(["A"], [date(2014, 1, 26), today], tmp_path, get, progress=False)
    assert len(asked) == 3


def test_old_symbols_get_the_new_name(tmp_path):
    ds = [date(2025, 10, 23), date(2025, 10, 24)]

    def row(day):
        if day == ds[0]:
            return new_row("TATAMOTORS", 400)
        return new_row("TATAMOTORS", 1) + new_row("TMPV", 410)

    p = nse.prices(["TMPV"], ds, tmp_path, serve(ds, row), progress=False)
    assert p["close"].to_list() == [400, 410]


def test_demerger_is_paid_out_and_merger_ends_the_stock(tmp_path):
    ds = days(date(2015, 9, 25), 10) + days(date(2024, 10, 7), 5)

    def row(day):
        px = 140 if day < date(2015, 10, 1) else 60
        if day.year == 2015:
            return old_row("IDFC", px) + old_row("IDFCBANK", 50)
        return new_row("IDFCFIRSTB", 50) + (new_row("IDFC", px) if day < date(2024, 10, 10) else "")

    new = nse.replace_prices(
        dataset(ds, ["IDFCFIRSTB"], ["IDFC: no data"]),
        tmp_path,
        get=serve(ds, row),
        workers=16,
        progress=False,
    )
    assert new.meta["failed"] == []
    acts = new.actions.filter(pl.col("kind") != "dividend")
    assert acts["kind"].to_list() == ["demerger"]
    assert acts["value"].to_list() == [80.0]
    p = to_panel(new)
    act = p.actions[0]
    assert act.split == 1.0 and act.ratio == pytest.approx(140 / 60)
    end = p.endings[0]
    assert (p.symbols[end.symbol], p.symbols[end.into], end.ratio) == ("IDFC", "IDFCFIRSTB", 1.55)
    assert p.dates[end.bar] == date(2024, 10, 10)


def test_events_are_complete():
    ev = read_events()
    assert set(ev["kind"]) == {
        "split",
        "bonus",
        "demerger",
        "rights",
        "merged",
        "delisted",
        "dividend",
    }
    assert ev.filter((pl.col("kind") == "merged") & pl.col("into").is_null()).is_empty()
    assert ev.filter((pl.col("kind") == "delisted") & pl.col("cash").is_null()).is_empty()
    shares = ev.filter(pl.col("kind").is_in(["split", "bonus"]))
    assert (shares["ratio"] > 1).all()
    rights = ev.filter(pl.col("kind") == "rights")
    assert rights["ratio"].null_count() == 0 and rights["cash"].null_count() == 0
    assert ev.select("symbol", "date", "kind").is_unique().all()
    dividends = ev.filter(pl.col("kind") == "dividend")
    assert (dividends["cash"] >= 0).all() and dividends["ratio"].null_count() == len(dividends)
