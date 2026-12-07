# USD fiscal / stablecoin transmission (research only)

The GENIUS Act (Public Law 119-27, 18 July 2025) includes cash, eligible deposits, short-maturity US Treasuries, qualified repo and government money market instruments as reserve options. Short-dated Treasuries are not compulsory for every dollar. The law's general effective-date rule is the earlier of 18 months after enactment and 120 days after final implementing regulations, subject to statutory exceptions. Stablecoin supply is not issuer reserve holdings or necessarily net new Treasury demand.

- US Treasury: [Debt to the Penny](https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/), [TBAC substitution discussion](https://home.treasury.gov/news/press-releases/sb0121).
- [GENIUS Act text](https://www.govinfo.gov/content/pkg/PLAW-119publ27/html/PLAW-119publ27.htm).
- [BIS working paper 1270](https://www.bis.org/publications/working-paper-1270-stablecoins-and-safe-asset-prices): short-term yield channel; long-term spillover is not established.
- DefiLlama [API](https://api-docs.defillama.com/), USD-pegged units (may include non-fiat-backed assets; no issuer-specific reserve proof).
- FRED current vintages, and existing GCR adjusted-close ETF source (GLD, SLV, CPER, SGOV, TLT, USO, TUR are proxies, not spot holdings or BIST index). No vintage backtest is claimed.

## Formulas and test plan

- 7/30/90 calendar-day stablecoin supply changes, absolute and percentage; 7-day standard/robust z-score based on previously visible non-overlapping weekly growth.
- Short-bill-policy spread: 100 × (3-month constant maturity yield minus effective Fed funds rate), same source date. This is not an OIS-adjusted expectation spread. 10-year minus 3-month term spread; real 10-year yield and breakeven inflation.
- Gross and publicly held debt change (30/365 days), official public debt/GDP, CPI YoY, domestic purchasing power 100 × (prior CPI/current CPI − 1), approximate real debt growth.
- Fed net-liquidity proxy on matching dates: WALCL − WTREGEN − 1000 × RRPONTSYD (USD million); 28-day change.
- Hypothetical net T-bill demand = change in USD-pegged supply × assumed reserve share × (1 − substitution share). Both assumptions are sensitivity values 0, 0.5, 1, never observed reserve holdings or guaranteed incremental funding.
- Forward trials on USD broad index, rates/curve, S&P, Nasdaq, BTC, oil, FX and ETF proxies; 7/14/30/90 calendar days, both signs, matched momentum comparison, no overlapping scored windows, first subsequent observed eligible market mark, no fabricated missing prices. 30 matched samples is only a minimum for review; no automatic winner, ACCEPT, causal inference or live/paper approval.
- Source receipts, observed date, exact formula inputs and immutable SHA-256 snapshots retained in history/usd_fiscal_stablecoin/events/. latest.json is the current observed context; summary.json contains compact trial counts and only measured/expired tracks. Missing, stale or partial sources remain explicit.

The existing daily macro workflow collects this additional lane. No trading logic, thresholds, or notification settings are modified. Historical data is used only to calculate features visible at collection time, not to manufacture earlier prospective evidence. Direct issuer reserve reports, auction buyers, Treasury issuance composition, gold holdings, official/private TIC and independent causal validation are future extensions; the current lane does not claim their observed values.
