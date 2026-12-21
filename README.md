# Asset Price Display

Asset Price Display is a local web app for viewing three-month price charts and trend labels. It supports watchlists, price alarms, comparisons, and market data from several public sources.

The server uses Python 3 and its standard library. The page uses plain JavaScript. No package installation or build step is needed.

Run `python3 server.py` from the project folder. Then open `http://127.0.0.1:8000/` in a browser.

Moli is needed for Yahoo Finance chart data and some TradingView data. Other sources, including Binance and ECB reference rates, use standard HTTPS requests.

Run `python3 run_tests.py` to check the project.
