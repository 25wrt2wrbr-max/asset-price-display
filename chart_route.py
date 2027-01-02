"""The chart route: one symbol, one range, one payload.

Split out of \`server.py\` on 2026-11-18. \`chart_key\` (the cache key a chart
is stored under), \`retry_sparse_research\` and \`chart_data\` (the route logic
every chart request and the warm-up go through) live here.

Every name is re-exported by \`server.py\`, and every function body reads the
server's names as \`S.x\`, so \`server.chart_data\` and
\`mock.patch.object(server, ...)\` keep working.
"""

from __future__ import annotations

import pse_edge
import time
import urllib.parse

import coinsph
import crypto
import faults
import flip
import nasdaq_bars
import ondo
import ondo_quote
import onset as onset_module
import phfunds
import phpcoins
import preipo
import probability
import pse
import pse_breakout
import pse_live
import rates
import recent
import research_judgment
import reversal
import trend
import turnover
import tv
import wise

import server as S
import ranges

# Currencies shown with more decimals than their size alone would give.
# KRW/PHP sits near 0.04, where the size rule gives four (0.0403); six
# shows the daily moves (0.040312).
FX_EXTRA_DECIMALS = {"KRWPHP=X": 6}

# Oldest saved chart (seconds) that may be served ahead of a fetch: none. A
# saved copy could show a rise that had already turned down. A copy goes out
# only when the fetch fails, stamped `cached`, and the page does not draw it.
CHART_MAX_STALE = 0


def chart_key(symbol: str, span: str, interval: str) -> str:
    """The cache key a chart is stored under, for either upstream.

    Lifted out of `chart_data` because the row warmer needs to ask "is this
    symbol's chart fresh?" without going through the chart itself -- and the
    answer is only honest if it reads through the *same* key the chart writes
    through, the way `LEADERS_KEY` keeps `warm_routes` and `api_top` honest.
    The Yahoo leg is the URL itself; the PSE and bond legs are synthetic
    because TradingView has no URL to key on. A bond key is deliberately *not*
    the key its raw bars live under (`tv.BOND_CACHE_PREFIX`): the bars are
    shared with the recent table's row, the finished chart is not.
    """
    if tv.is_bond_symbol(symbol):
        return f"tv:{symbol.strip().upper()}:{span}:{interval}"
    if pse.is_pse_symbol(symbol) or pse_edge.is_edge_symbol(symbol):
        return f"pse:{symbol.strip().upper()}:{span}:{interval}"
    if phfunds.is_fund_symbol(symbol):
        # The fund's own synthetic key, for the same reason the bond's is: the
        # bars live under their own key (`phfunds.CACHE_PREFIX`) because they
        # are shared with the recent table's row, and the finished chart is not.
        return f"fund:{symbol.strip().upper()}:{span}:{interval}"
    if ondo.is_ondo_symbol(symbol):
        # A token Yahoo has no spelling for at all (see `ondo.py`), so its chart
        # needs a key of its own; nothing else in the project stores a `ondo:`.
        return f"ondo:{symbol.strip().upper()}:{span}:{interval}"
    quoted = urllib.parse.quote(symbol, safe="")
    return (f"https://{S.CHART_HOST}/v8/finance/chart/{quoted}"
            f"?range={span}&interval={interval}")


def retry_sparse_research(symbol, data, answer, refs, now, fetch_pse, fetch_pse_peers):
    """Try longer same-source histories without changing the studied window or chart."""
    if pse.is_pse_symbol(symbol) or data.get("cached"):
        return answer
    if not any(answer.get(d, {}).get("reason") == research_judgment.TOO_FEW_WINDOW_BARS
               for d in ("bullish", "bearish")):
        return answer
    for span in ("2y", "5y"):
        try:
            history = S.chart_data(symbol, span, "1d")
            # Never combine feeds, identities, stale data or adjusted price
            # series. Re-evaluate the original window from one complete series.
            if (history.get("cached") or not data.get("symbol") or
                    str(history.get("symbol", "")).upper() != str(data["symbol"]).upper() or
                    history.get("source") != data.get("source") or
                    history.get("type") != data.get("type")):
                continue
            candidate = research_judgment.evaluate(symbol, history, refs, now,
                                                   fetch_pse, fetch_pse_peers)
            if any(candidate.get(d, {}).get("status") != "unavailable"
                   for d in ("bullish", "bearish")):
                return candidate
        except Exception as exc:
            faults.note("research retry", exc)
            # A failed research-only fetch cannot change the chart or invent a call.
            continue
    return answer


def coverage(points: list, span: str, interval: str, now: float) -> dict | None:
    """How much of the requested span the drawn bars actually cover.

    A source whose history starts later than the requested window (a newly
    tokenized asset, a recent IPO, a venue's bar cap) used to draw a shorter
    line under a "six-month move" headline. Ship the comparison so the page
    names the real history instead of claiming a range the bars do not reach.
    A few days of slack absorb weekends and holidays at the boundary.
    """
    months = S.SPAN_MONTHS.get(span)
    if not months or not points:
        return None
    try:
        first = int(points[0]["t"])
        last = int(points[-1]["t"])
    except (KeyError, TypeError, ValueError):
        return None
    cutoff = onset_module.months_back(int(now), months)
    start_day = onset_module.day_start(first)
    end_day = onset_module.day_start(last)
    slack = (10 if interval == "1wk" else 4) * onset_module.DAY
    span_days = onset_module.DAY
    return {
        "requested": span,
        "requestedFrom": time.strftime("%Y-%m-%d", time.gmtime(cutoff)),
        "from": time.strftime("%Y-%m-%d", time.gmtime(start_day)),
        "to": time.strftime("%Y-%m-%d", time.gmtime(end_day)),
        "short": first > cutoff + slack,
        "days": max(0, int(round((end_day - start_day) / span_days))),
        "requestedDays": max(0, int(round((end_day - cutoff) / span_days))),
    }


def turn_evidence(stamps, closes, volumes, since, days, months, want, judge=None):
    """Read the first labelled bar with its own historical window."""
    if since not in stamps:
        return None
    end = stamps.index(since)
    _, result = next(onset_module.history_windows(
        stamps, closes, volumes, first=end, days=days, months=months,
        judge=judge), (None, None))
    if not result or result.get("label") != want or "reversal" in result:
        return None
    side = 1 if want == "bullish" else -1
    return {"score": result["score"], "drift": result["significance"],
            "entryScore": side * trend.ENTER_SCORE, "entryDrift": side * trend.ENTER_T,
            "held": result.get("held", False)}


def chart_data(symbol: str, span: str, interval: str) -> dict:
    """The chart payload for one symbol, from cache or upstream.

    The route logic, lifted out of `Handler` so the startup prewarm can ask for
    the first paint's chart through the same code a request takes -- warming and
    serving cannot then drift apart. Validation stays in the route (bad input is
    a caller error, and the prewarm only ever passes constants).

    Raises LookupError (Yahoo "no such symbol") or `pse.PseNotFound` for a
    symbol no source knows; UpstreamError / `pse.PseError` for transport, which
    is a verdict about the network, not the symbol.
    """
    # A PSE symbol is served entirely from TradingView. Routed before the
    # Yahoo URL is even built, because Yahoo has no PSE equities: asking it
    # would spend a Moli round trip to earn a guaranteed 404.
    if tv.is_bond_symbol(symbol):
        # A Philippine bond yield has the same problem, one market over: Yahoo
        # quotes no Philippine yield at all, so the route would earn a 404 for
        # `TVC:PH10Y` -- a spelling Yahoo does not even tokenise as a ticker.
        # `tv.py` reads the series off the same TradingView socket the PSE rows
        # use, and the row that opened this chart was judged on that very
        # series (see `recent.bond_rows`), so the badge and the table agree.
        def bond_produce():
            return tv.chart(symbol, span, interval)

        data = S.cached(S.chart_key(symbol, span, interval), bond_produce,
                        max_stale=CHART_MAX_STALE)
    elif phfunds.is_fund_symbol(symbol):
        # A fund is the third instrument neither Yahoo nor TradingView quotes:
        # it has no ticker and no exchange, only the NAVPU its manager strikes
        # once a business day. Routed here before the Yahoo URL is built, for
        # the same reason the PSE and bond symbols are -- Yahoo would spend a
        # Moli round trip to answer 404 -- and drawn from the very series the
        # recent table's row was judged on (see `recent.fund_rows`), so the
        # badge and the row agree by construction.
        def fund_produce():
            return phfunds.chart(symbol, span, interval)

        data = S.cached(S.chart_key(symbol, span, interval), fund_produce,
                        max_stale=CHART_MAX_STALE)
    elif symbol.strip().upper().startswith(phfunds.PREFIX):
        # A `FUND:` spelling this module does not know is a verdict about the
        # symbol, not something to ask Yahoo about: Yahoo has never quoted a
        # Philippine fund, so the only thing a round trip could add is a
        # misleading "may be delisted".
        raise LookupError("%r is not one of the funds this page charts." % symbol)
    elif ondo.is_ondo_symbol(symbol):
        # A token neither Yahoo nor TradingView quotes: OUSG has no spelling
        # Yahoo's index or chart route answers at all (measured 2026-11-02 --
        # see `ondo.py`), so asking it would spend a Moli round trip to earn a
        # guaranteed 404. DeFiLlama prices the contract on chain.
        def token_produce():
            return ondo.chart(symbol, span, interval)

        data = S.cached(S.chart_key(symbol, span, interval), token_produce,
                        max_stale=CHART_MAX_STALE)
    elif symbol.strip().upper().startswith(ondo.PREFIX):
        # The same verdict the fund prefix earns: an `ONDO:` spelling this
        # module does not know is about the symbol, not about the wire.
        raise LookupError("%r is not one of the Ondo tokens this page charts."
                          % symbol)
    elif pse.is_pse_symbol(symbol) or pse_edge.is_edge_symbol(symbol):

        def pse_produce():
            return pse.chart(symbol, span, interval)

        data = S.cached(S.chart_key(symbol, span, interval), pse_produce,
                        max_stale=CHART_MAX_STALE)
    else:
        url = S.chart_key(symbol, span, interval)
        # What Yahoo is asked for, versus what the chart draws: one span wider,
        # so the badge has bars behind its window (`FETCH_SPAN`). The cache key
        # stays the requested span's URL, because that is the chart this entry
        # holds -- and the entry is the trimmed chart, not Yahoo's answer.
        fetch_url = S.chart_key(symbol, S.FETCH_SPAN.get(span, span), interval)

        def produce():
            # Yahoo's answer is the default, crypto or not.
            yahoo = None
            yahoo_error = None
            # A cross with no dollar leg is drawn from TradingView (below), so
            # that read starts now instead of waiting for Yahoo's.
            upper = symbol.upper()
            # A coin priced in pesos is calculated here (`phpcoins`), not read
            # from Yahoo. None: not a coin, and Yahoo answers as before.
            if phpcoins.base_of(upper):
                try:
                    in_pesos = phpcoins.chart(upper, span, interval)
                except phpcoins.RateError as exc:
                    raise S.UpstreamError(str(exc)) from exc
                if in_pesos is not None:
                    return in_pesos
            if (S.FX_CROSS_RE.fullmatch(upper)
                    and "USD" not in (upper[:3], upper[3:6])):
                S.tv_fx_prefetch(upper, span, interval)
            # A currency against the peso is Wise's series first. On a miss, a
            # dollar pair goes on to Yahoo; a cross is drawn by TradingView
            # (already reading, above) without waiting on Yahoo.
            if wise.base_of(upper):
                from_wise = wise.chart(upper, span, interval)
                if from_wise is not None:
                    return from_wise
                if S.FX_CROSS_RE.fullmatch(upper) and "USD" not in upper[:6]:
                    try:
                        live = S.tv_fx_chart(upper, span, interval)
                        live["marketPrice"] = live["points"][-1]["c"]
                        return live
                    except (LookupError, pse.PseError) as exc:
                        faults.note("chart_route.wise_backup", exc)
            try:
                yahoo = S.yahoo_chart(fetch_url, symbol, span, interval)
            except LookupError as exc:
                yahoo_error = exc          # Yahoo has no such instrument
            except S.UpstreamError:
                # A coin has its own live source, so a Yahoo outage need not
                # hide its chart: Binance answers over plain HTTPS.
                if symbol.strip().upper().endswith("-USD"):
                    coin_chart = crypto.try_chart(symbol, span, interval)
                    if coin_chart is not None:
                        return coin_chart
                # A currency has one too: TradingView's FX feed, read now.
                if S.FX_ANY_RE.fullmatch(symbol.strip().upper()):
                    fx_chart = S.fx_outage_chart(symbol.strip().upper(),
                                                 span, interval)
                    if fx_chart is not None:
                        return fx_chart
                # When Yahoo/Moli is down for a daily US equity/ETF, fall back
                # to Nasdaq daily closes so clicking a Nasdaq-rescued row on
                # the recent table opens the same series on a cold cache.
                if interval == "1d" and nasdaq_bars.TICKER_RE.match(symbol.strip().upper()):
                    nasdaq_payload = nasdaq_bars.chart(symbol, span, interval)
                    if nasdaq_payload is not None:
                        return nasdaq_payload
                raise

            # Yahoo lists no `AEDPHP=X` or `SARPHP=X` at all (404), yet both
            # currencies have a dollar leg it charts (`AED=X`, `SAR=X`) and so
            # does the peso. A dollar-less cross Yahoo refuses is divided out of
            # those legs; a leg that is missing too leaves Yahoo's verdict.
            if yahoo is None and S.FX_CROSS_RE.fullmatch(symbol.upper()):
                pair = symbol.upper()[:-2]
                if "USD" not in (pair[:3], pair[3:]):
                    try:
                        return S.fx_cross_chart(symbol.upper(), span, interval)
                    except (LookupError, ZeroDivisionError) as exc:
                        faults.note("chart_route.fx_cross", exc)

            # A bare futures ticker is not one of Yahoo's symbols -- the
            # Treasury contract is `ZB=F` -- so "zb" submitted straight from
            # the search box used to end in "no usable price data" for a
            # contract that charts perfectly well. Asked again as the contract,
            # and only after Yahoo refused the bare spelling: `UB` is a real
            # ETF and keeps its own chart. The payload names the symbol it
            # actually drew, so the meta line says where the price came from.
            if yahoo is None and isinstance(yahoo_error, LookupError):
                alias = rates.chart_alias(symbol)
                if alias:
                    try:
                        yahoo = S.yahoo_chart(
                            S.chart_key(alias, S.FETCH_SPAN.get(span, span),
                                      interval),
                            alias, span, interval)
                    except LookupError as exc:
                        faults.note("chart_route.futures_alias", exc)

            # Ask the crypto module for the coin's own chart once. It is both
            # the independent price for the disagreement test below and the
            # series to draw if Yahoo is quoting a different instrument --
            # and it is the very series the recent table's row was judged on.
            #
            # Measured 2026-11-10: BEAM-USD is a *different* coin on Yahoo
            # (0.00633 and falling, neutral) than the Beam the crypto index
            # and the table chart from Kraken (0.004288 and rising, bullish
            # +212%). The old test asked only `latest_close`, which answers
            # None while Binance's pair has stopped printing and is cached
            # for five minutes -- so Yahoo's different coin stood in silently
            # and the row and its chart disagreed. One chart read settles it
            # for a live coin and a delisted one alike. A pair whose every
            # venue is silent answers None here and Yahoo stands: a missing
            # fetch is not a verdict about the coin.
            # A listing whose exchange history is younger than the market's
            # interest in it: ANT began Nasdaq trading on 2026-11-19, so its
            # `3mo` chart is three bars. The stretch traded before the listing
            # is put back in front, in the listing's own units (`preipo.py`).
            # Done here, before the disagreement test and every return below,
            # so the whole read sees one series; the cache holds the spliced
            # payload, so a repeat read cannot splice it twice.
            if yahoo is not None:
                yahoo = preipo.extend(yahoo, symbol, interval, span)

            coin = None
            crypto_tried = False
            if yahoo is not None and yahoo.get("type") == "CRYPTOCURRENCY":
                crypto_tried = True
                coin = crypto.try_chart(symbol, span, interval)

            if yahoo is not None and not S.yahoo_is_wrong(
                    symbol, yahoo, coin, tried=crypto_tried):
                # A cross with no dollar leg is one Yahoo composes rather than
                # charts, and its composed series carries a phantom weekly
                # "Sunday reopen" bar ~3% below the true cross -- the fix
                # snapshot is one per business day, so those bars cannot exist
                # there. Only such crosses route here: a USD-leg cross
                # (`USDPHP=X`) has genuine Sunday bars -- the FX week really
                # does open Sunday 21:05 GMT -- and keeps Yahoo's series.
                # None (an outage, or a pair outside the ECB set) leaves
                # Yahoo's chart standing rather than failing the symbol.
                if S.FX_CROSS_RE.fullmatch(symbol.upper()):
                    pair = symbol.upper()[:-2]
                    if "USD" not in (pair[:3], pair[3:]):
                        # TradingView's FX_IDC feed first: weekdays only (no
                        # phantom Sunday), and today's bar is still forming,
                        # where the ECB fix is once a day and lags a day
                        # (INRPHP=X stuck on yesterday's fix, 2026-12-02).
                        try:
                            live = S.tv_fx_chart(symbol.upper(), span, interval, yahoo)
                            # Yahoo's cross quote is the composed one, and goes
                            # quiet; the headline is the feed's newest close.
                            live["marketPrice"] = live["points"][-1]["c"]
                            return live
                        except (LookupError, pse.PseError) as exc:
                            faults.note("chart_route.tv_cross", exc)
                        substituted = S.ecb_route(symbol, span, interval, yahoo)
                        if substituted is not None:
                            return substituted
                result = S.fill_missing_days(yahoo, coin, interval)
                check = S.venue_check(yahoo, coin) if interval == "1d" else None
                return dict(result, venueCheck=check) if check else result

            if coin is None and not crypto_tried:
                coin = crypto.try_chart(symbol, span, interval)
            if coin is not None:
                return coin
            if yahoo is not None:
                return yahoo               # disagreement, but nothing better
            raise yahoo_error

        try:
            data = S.cached(url, produce, max_stale=CHART_MAX_STALE)
        except LookupError:
            # A bare token ticker is not one of Yahoo's symbols and Yahoo has no
            # spelling for the token at all, so "ousg" typed into the search box
            # and submitted without picking the suggestion ended in "No usable
            # price data" for an instrument the page can chart. Asked as the
            # token, and only after Yahoo refused the typed spelling -- the same
            # rule the Treasury contracts follow, so a listing that really
            # trades under the bare ticker keeps its own chart. The chart is
            # stored under the token's own key, so the second read of "OUSG"
            # costs nothing upstream.
            token_symbol = ondo.alias(symbol)
            if not token_symbol:
                raise
            data = S.cached(S.chart_key(token_symbol, span, interval),
                          lambda: ondo.chart(token_symbol, span, interval),
                          max_stale=CHART_MAX_STALE)

        # A currency cross Yahoo quotes but has no history for -- one bar,
        # not a series -- is divided out of its dollar legs instead. Guarded
        # on the snapshot shape, so a pair Yahoo does chart (EURUSD=X) keeps
        # its own series untouched. A missing leg is a verdict about the
        # legs, not the cross: fall back to Yahoo's snapshot rather than
        # failing the symbol. A leg *outage* is treated the same way: online
        # it means one wire hiccup costs the cross its series for a memo
        # lifetime, and offline it is the difference between the chart the
        # user clicked for and a 502 -- `fx_cross_chart`'s own contract is
        # "the caller treats every failure as serve what Yahoo gave", and
        # this block is that caller.
        if (S.FX_CROSS_RE.fullmatch(symbol.upper())
                and len(data.get("points") or []) < 2):
            try:
                data = S.fx_cross_chart(symbol.upper(), span, interval, data)
            except (LookupError, ZeroDivisionError) as exc:
                faults.note("chart_route.fx_cross_fill", exc)
            except S.TRANSIENT_ERRORS as exc:
                # An outage during synthesis: the legs failed offline while
                # the cross's own copy was rescued, so `data` still carries
                # the stamped copy. Serving it beats failing the symbol,
                # and keeping it stamped keeps `cached`'s memo entry the
                # same shape a direct rescue would have produced.
                faults.note("chart_route.fx_cross_outage", exc)
            else:
                # Synthesis succeeded: persist the composed series under the
                # cross's own key, so the disk copy a later outage rescues
                # is the full chart and not the one-bar snapshot Yahoo
                # stores. A stale rescue is a chart, not a headline. The
                # stamps are stripped when `data` itself was a rescue -- the
                # disk copy is stored plain, the way `cached` would have.
                S._store_chart(url, {k: v for k, v in data.items()
                                   if k not in ("cached", "fetchedAt",
                                                "cacheError")})

        # Still one bar: a currency Yahoo quotes but keeps no history for at
        # all, not even on a dollar leg (`GEL=X`, the lari, 2026-12-01). Its
        # daily closes come from TradingView's FX feed instead; a miss there
        # keeps Yahoo's snapshot, the same contract as the cross above.
        if (S.FX_ANY_RE.fullmatch(symbol.strip().upper())
                and len(data.get("points") or []) < 2):
            try:
                data = S.tv_fx_chart(symbol.upper(), span, interval, data)
            except (LookupError, pse.PseError) as exc:
                faults.note("chart_route.tv_fx_fill", exc)
            else:
                S._store_chart(url, {k: v for k, v in data.items()
                                   if k not in ("cached", "fetchedAt",
                                                "cacheError")})

        # A currency whose Yahoo line is two feeds stitched together: PKR=X
        # flips between ~276 (the State Bank of Pakistan's rate) and ~267
        # every few days (2026-12-01). Redrawn from TradingView's FX feed,
        # badge included; a miss there keeps Yahoo's chart. Checked on every
        # read, so an older bad disk copy is repaired too; a repaired series
        # no longer flips, so it is not fetched twice.
        if interval == "1d" and S.is_two_feed(symbol, data.get("points")):
            try:
                data = S.two_feed_repair(symbol, span, interval, data)
            except (LookupError, pse.PseError) as exc:
                faults.note("chart_route.two_feed", exc)
            else:
                S._store_chart(url, {k: v for k, v in data.items()
                                   if k not in ("cached", "fetchedAt",
                                                "cacheError")})

    # The cache holds one shared dict; the range/interval stamps are per
    # response, so callers get a copy, never the entry itself.
    out = dict(data)
    # The peso pair's weekend, drawn from Coins.ph's USDC/PHP book: the FX week
    # is Monday to Friday, so a chart read on a Saturday or a Sunday otherwise
    # stops at Friday's close. Applied to the copy, after the memo, so the
    # Yahoo-only answer stays what is stored and a weekend bar is never
    # mistaken for a bar Yahoo published. Before the re-score below, because
    # the badge must read the series the plot draws.
    if interval == "1d" and coinsph.is_usd_php(symbol):
        out = S.weekend_proxy(out)
    # CNY/PHP has the same weekend, composed (see `cross_weekend_proxy`).
    code = S.SYNTHETIC_WEEKEND.get(symbol.strip().upper())
    if interval == "1d" and code:
        out = S.cross_weekend_proxy(out, code)
    # The session trading now, when Yahoo has not published a bar for it yet:
    # the chart draws that print as today's point instead of stopping at
    # yesterday's official close (see `live_point`). Before the re-score below,
    # because the badge reads the series the plot draws.
    if interval == "1d":
        out = S.live_point(out)
    # The peso pair on a weekday night: the FX week is open but Yahoo's print
    # has gone quiet, so Coins.ph's USDC/PHP price stands in for the newest
    # bar (see `live_proxy`). Before the re-score, like the two above.
    if interval == "1d" and coinsph.is_usd_php(symbol):
        out = S.live_proxy(out)
    if pse.is_pse_symbol(symbol) and out.get("source") == "TradingView" and not out.get("longTermContext"):
        out["longTermContext"] = {"status": "insufficient",
                                  "reason": "Longer history was not saved in this cached chart"}
    # Older offline chart copies contain the previous classifier's verdict.
    # Re-score the exact points drawn, so an outage cannot resurrect that call.
    points = out.get("points") or []
    # Same idea for FX decimals: a disk copy may still carry Yahoo's flat
    # priceHint of 4, which collapses a micro cross (VND/PHP ~0.0025) so every
    # bar prints the same. Raise from the last close on every read.
    if ((out.get("type") or "").upper() == "CURRENCY"
            and points and isinstance(points[-1], dict)):
        last_c = points[-1].get("c")
        if isinstance(last_c, (int, float)) and last_c > 0:
            try:
                old = int(out.get("priceHint") or 0)
            except (TypeError, ValueError):
                old = 0
            out["priceHint"] = max(old, crypto.price_hint(last_c),
                                   FX_EXTRA_DECIMALS.get(symbol.strip().upper(), 0))
    try:
        drawn_closes = [p["c"] for p in points]
        call = trend.classify(drawn_closes)
    except (KeyError, TypeError, ValueError):
        call = None
        drawn_closes = []
    # Philippine stocks, Ondo assets and coins carry the label whose neutral and
    # bearish points follow the price (`reversal.py`). Others keep the shared one.
    label_read = label_judge = None
    if call is not None and interval == "1d" and reversal.rule_for(symbol, span)[0]:
        full_stamps, full_closes = reversal.series(points, out.get("historyTail"))
        call = reversal.apply(call, full_stamps, full_closes, symbol, span)
        label_read = reversal.read_for(points, out.get("historyTail"), symbol, span)
        label_judge = reversal.judge_for(full_stamps, symbol, span)
    # Where the newest price would turn the label (see flip.py). Same closes,
    # same classifier; only daily charts with a label to read.
    flip_levels = None
    if call is not None and interval == "1d":
        try:
            flip_levels = flip.flips(
                [p["c"] for p in points],
                read=label_read)
            if label_read:
                flip_levels = reversal.settle(flip_levels, call, int(points[-1]["t"]))
        except Exception as exc:
            faults.note("chart_route.flip", exc)
    # Where all three labels sit, for the pills beside the badge.
    label_levels = None
    if call is not None and interval == "1d":
        try:
            label_levels = flip.levels(flip_levels, call, (
                reversal.ahead(call) if label_read
                else {**flip.gradual([p["c"] for p in points], call),
                      **flip.nearby([p["c"] for p in points], call)}))
        except Exception as exc:
            faults.note("chart_route.levels", exc)
    # ... and then the one place the steady-lean rule is applied to a badge, so
    # the chart, the watchlist tag and the leaning table agree about the same
    # asset at the same moment (2026-11-07). The drawn window and the bars
    # behind it (`historyTail`, shipped by every producer that has them) are
    # handed over together; a series with no tail keeps its lean, because an
    # unanswerable question is not a negative one.
    if call is not None:
        drawn = [p for p in points
                 if isinstance(p, dict) and p.get("t") is not None
                 and p.get("c") is not None]
        tail = [p for p in (out.get("historyTail") or [])
                if isinstance(p, dict) and p.get("t") is not None
                and p.get("c") is not None]
        # Only when every drawn point can be read: a payload this code cannot
        # align is not one to decorate from, so the badge keeps its plain call.
        if drawn and len(drawn) == len(points):
            full = tail + drawn
            stamps = [int(p["t"]) for p in full]
            closes = [float(p["c"]) for p in full]
            volumes = [p.get("v") or 0.0 for p in full]
            # Calendar months wherever the source trims by them: Yahoo, Nasdaq
            # and the coin chart (`crypto.RANGE_MONTHS`), the same window the
            # badge and the recent row read.
            yahoo_months = (S.SPAN_MONTHS.get(span)
                            if (out.get("source") in ("Yahoo", nasdaq_bars.SOURCE, "Ondo")
                                or out.get("type") == "CRYPTOCURRENCY") else None)
            span_days = pse.RANGE_DAYS.get(span, pse.RANGE_DAYS["3mo"])
            call = onset_module.decorate(
                call, stamps, closes, volumes,
                months=yahoo_months,
                days=span_days)
            # Compute the onset bar for bullish/bearish labels so the chart can
            # mark where the current run started (Invariant 2: same walk as the
            # tables). Cross-check recent_state if the tail was short/censored.
            if interval == "1d" and call.get("label") in ("bullish", "bearish"):
                onset_res = onset_module.onset(
                    stamps, closes, volumes,
                    want=call["label"], months=yahoo_months, days=span_days,
                    judge=label_judge)
                turned = call.get("reversal") or {}
                if (onset_res is not None and onset_res["censored"]
                        and (turned.get("rule") or {}).get("weekdays")
                        and turned["changed"] < onset_res["since"]):
                    # USD, CNY and SGD in pesos on 5y: Wise has no bars behind the window, so the
                    # walk stops today. The replay itself knows the turning day.
                    onset_res = dict(onset_res, since=turned["changed"], censored=False,
                                     run=sum(t >= turned["changed"] for t in stamps))
                if onset_res is not None:
                    out["onset"] = {
                        "since": onset_res["since"],
                        "run": onset_res["run"],
                        "censored": bool(onset_res["censored"]),
                    }
    if out.get("yieldSeries"):
        # A bond yield's badge reads as a bond price, not as the yield's own
        # direction -- the same reversal the recent table's row makes, applied
        # here so a row and the chart its click opens cannot label one series
        # two ways. `yieldTrend` keeps the classifier's unreversed call beside
        # it, because "the yield rose" is the fact and "bonds bearish" is the
        # inference drawn from it.
        out["yieldTrend"] = call
        call = tv.bond_price_call(call)
        flip_levels = flip.for_bond(flip_levels)
        label_levels = flip.levels_for_bond(label_levels)
    # Cross-check the swept onset of this range's list when the chart's own
    # history was too short to date the run.
    if (interval == "1d" and isinstance(call, dict)
            and call.get("label") in ("bullish", "bearish")
            and (not out.get("onset") or out["onset"].get("censored"))):
        try:
            rec = S.recent_state() if span == "3mo" else ranges.state(span)
            sym_up = str(out.get("symbol") or symbol).strip().upper()
            bucket = "rows" if call["label"] == "bullish" else "bearish"
            for row in rec.get(bucket) or []:
                if (isinstance(row, dict)
                        and str(row.get("chartSymbol") or row.get("symbol") or "").upper() == sym_up
                        and row.get("since")):
                    out["onset"] = {
                        "since": int(row["since"]),
                        "run": row.get("run"),
                        "censored": bool(row.get("censored")),
                    }
                    break
        except Exception as exc:
            faults.note("chart_route.onset", exc)
    if interval == "1d" and out.get("source") in ("Yahoo", nasdaq_bars.SOURCE):
        drawn_stamps = [p["t"] for p in points
                        if isinstance(p, dict) and p.get("t") is not None]
        gap = recent.stale_gap(drawn_stamps)
        if gap is not None:
            out["staleDays"] = int(round(gap))
            out["staleBar"] = recent.utc_day(max(drawn_stamps))
            out.pop("onset", None)
            call = None
        elif "staleDays" in out:
            # A copy cannot keep a staleness claim it did not earn on this read
            # -- the same rule `lastBarBasis` follows: decided from the drawn
            # bars and the clock, never carried.
            out.pop("staleDays", None)
            out.pop("staleBar", None)
    turn = out.get("onset")
    if (call and turn and not turn.get("censored") and interval == "1d"
            and drawn and len(drawn) == len(points) and turn.get("since") >= drawn[0]["t"]):
        direction = (out.get("yieldTrend") or call).get("label")
        evidence = turn_evidence(stamps, closes, volumes, turn["since"], span_days,
                                 yahoo_months, direction,
                                 judge=label_judge)
        if evidence:
            out["onset"] = {**turn, "evidence": evidence}
    out["trend"] = call
    # A stale series has no badge (above), so no level either.
    out["flip"] = flip_levels if call is not None else None
    out["levels"] = label_levels if call is not None else None
    out["range"] = span
    out["interval"] = interval
    out["coverage"] = coverage(points, span, interval, time.time())
    if (out.get("source") == "Ondo" and span in S.ondopeso.PROXY_SPANS
            and out["coverage"] and out["coverage"]["short"]):
        out.setdefault("ondoProxyUnavailable", "Price history does not cover the full range.")
    # Finished PSE session volumes in pesos: close times shares traded.
    # Use the current session clock on every read. Compute before adding the
    # exchange's live price so the daily closes and volumes stay aligned.
    out.pop("turnover5dPhp", None)
    if interval == "1d" and (pse.is_pse_symbol(symbol) or pse_edge.is_edge_symbol(symbol)):
        now = time.time()
        volumes = out.get("volumes") or []
        traded_day, traded_shares, traded_value = pse.completed_trade(
            points, volumes, now=now)
        out["tradedDay"] = traded_day
        out["tradedShares"] = traded_shares
        out["tradedTurnover"] = traded_value
        if span == "5y" and str(out.get("type", "")).lower() == "stock":
            out["pseFiveYearTrade"] = pse_breakout.chart_signal(
                points, traded_day if not out.get("cached") else None, out["coverage"])
        if (volumes and any(v is not None for v in volumes)
                and out.get("currency") == "PHP" and out.get("type") != "index"
                and not out.get("cached") and out.get("staleDays") is None):
            out["turnover5dPhp"] = turnover.average(
                [p["t"] for p in points], [p["c"] for p in points], volumes,
                turnover.pse_cutoff(now) or now, require_full=True)
        try:
            halt = pse_edge.halt_for(symbol)
            if halt:
                out["halt"] = halt
        except Exception as exc:
            faults.note("pse_edge.halt_for", exc)
    # Separate from the descriptive badge: project the drawn daily returns,
    # including mean-estimation uncertainty and assumed round-trip costs.
    # Withheld for a series that has stopped (`staleDays` above): an estimate
    # about the next three months of an instrument the source no longer prints
    # is an estimate about nothing.
    out["profitProbability"] = (None if out.get("staleDays") is not None
                                else probability.estimate(out))
    # What the newest bar's number is -- a live price, an extended-hours print
    # or a settled close -- decided from the payload and the clock *now*, so a
    # chart served from the memory memo or from a disk copy cannot claim to be
    # live on the strength of what was true when it was fetched.
    # PSE bars run 15 minutes late: the newest price comes from the exchange.
    # After the label and estimate above, which stay on the tables' bars.
    if interval == "1d" and pse.is_pse_symbol(symbol):
        before = out.get("points") or []
        out = pse_live.apply(out, symbol)
        # The badge stays on the delayed bars. A live price put in after it
        # (a new bar, or a new newest close) would sit against a flip level
        # read from other bars, so the level is withdrawn.
        after = out.get("points") or []
        if (len(after) != len(before)
                or (after and before and after[-1].get("c") != before[-1].get("c"))):
            out["flip"] = None
            # Moving points belong to the badge's own bars, like the badge.
            if not (out.get("trend") or {}).get("reversal"):
                out["levels"] = None
    out["lastBarBasis"] = S.last_bar_basis(out)
    # US overnight: Yahoo has no price, but the share's Ondo token trades. Its
    # price per share (token price / shares per token) is shown beside the
    # chart, never drawn as a bar, so the label stays on the closes the
    # recent table scores too (see `ondo_quote`).
    out.pop("ondoOvernight", None)
    if (out["lastBarBasis"] == "overnight" and interval == "1d"
            and not out.get("cached") and points):
        try:
            quote = ondo_quote.overnight(out.get("symbol") or symbol,
                                         points[-1].get("c"))
            if quote:
                out["ondoOvernight"] = quote
        except Exception as exc:
            faults.note("chart_route.ondo_overnight", exc)
    return out

