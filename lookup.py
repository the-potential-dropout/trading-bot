"""Turn what a person types into a stock the app can follow."""
import re
import unicodedata

from feed import TENCENT, YAHOO, Http, cn_code, is_cn, yahoo_chart


class Unknown(Exception):
    """Carries an i18n key."""


def to_symbol(text):
    """"600519", "sh600519", "00700", "aapl", "BRK.B" -> the symbol used everywhere else. Full-width digits are fine."""
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).upper()
    m = re.fullmatch(r"(SH|SZ|BJ)?\.?(\d{6})(?:\.(SS|SH|SZ|BJ))?", t)
    if m:
        where, code = (m[1] or m[3] or "").replace("SS", "SH"), m[2]
        if where == "BJ" or (not where and code[0] in "48") or code.startswith("92"):
            raise Unknown("add_beijing")
        if not where:
            where = "SH" if code[0] in "569" else "SZ"
        return code + (".SS" if where == "SH" else ".SZ")
    m = re.fullmatch(r"(?:HK)?\.?(\d{1,5})(?:\.HK)?", t)
    if m:
        return f"{int(m[1]):04d}.HK"
    m = re.fullmatch(r"(?:US\.)?(\^?[A-Z][A-Z0-9]{0,5}(?:[.-][A-Z]{1,2})?)", t)
    if m:
        s = m[1]
        return s if s.endswith((".TO", ".V", ".NE")) else s.replace(".", "-")
    raise Unknown("add_format")


def find(text):
    """A watchlist entry with English and Chinese names. Raises Unknown if there is no such stock."""
    sym = to_symbol(text)
    if is_cn(sym):
        code = cn_code(sym)
    elif sym.endswith(".HK"):
        code = "hk" + sym[:-3].zfill(5)
    else:
        code = "us" + sym.replace("-", ".")
    zh = ""
    try:
        f = Http(TENCENT).get("/q=" + code).decode("gbk", "replace").split("~")
        if len(f) > 3 and float(f[3] or 0) > 0:
            zh = f[1]
    except (OSError, ValueError):
        if is_cn(sym):
            raise
    if is_cn(sym):
        if not zh:
            raise Unknown("add_unknown")
        name = zh
        try:
            name = yahoo_chart(Http(YAHOO), sym, "1d", "5d")[0].get("shortName") or zh
        except Exception:
            pass  # only the English name is missing
    else:
        try:
            meta, bars = yahoo_chart(Http(YAHOO), sym, "1d", "5d")
        except OSError as e:
            raise Unknown("add_unknown") if "404" in str(e) else e
        if not bars:
            raise Unknown("add_unknown")
        name = meta.get("shortName") or meta.get("longName") or sym
    return {"symbol": sym, "label": name.title() if name.isupper() else name, "label_zh": zh or name, "above": None, "below": None}
