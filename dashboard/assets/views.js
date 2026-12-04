import {button, clock, compact, direction, escape, icon, link, money, number, panelHead, pct,
        pressed, readableDate, relativeDay, sign, tag} from "./format.js";

export const OVERLAYS = {ema9:"EMA 9",ema20:"EMA 20",sma50:"SMA 50",sma200:"SMA 200"};
export const RANGES = ["1M","3M","6M","1Y","All"];
const dash = "—";

function rowLink(item, status, tone="") {
  return `<div class="row"><div class="row-body">
    ${link(item.url,item.title,"row-title")}
    <p class="row-sub">${escape(item.source)} · ${readableDate(item.date)}</p></div>
    ${status ? tag(status,tone) : ""}</div>`;
}

export function sidebar(state, selected) {
  const {assets, watchlist, system} = state;
  const entries = watchlist.map(stock => {
    const asset = assets[stock.symbol];
    const prices = asset?.prices;
    return `<button type="button" class="watchrow ${stock.symbol === selected ? "active" : ""}"
      data-action="select-stock" data-symbol="${escape(stock.symbol)}" ${pressed(stock.symbol === selected)}>
      <span class="stock-mark">${escape(stock.symbol.slice(0,2))}</span>
      <span><strong class="watch-symbol">${escape(stock.symbol)}</strong>
      <span class="watch-name">${escape(stock.enabled ? stock.name || stock.symbol : "Paused")}</span></span>
      <span class="watch-price">${money(prices?.close)}<span class="watch-change ${direction(prices?.change_pct)}">${pct(prices?.change_pct)}</span></span>
    </button>`;
  });
  const active = watchlist.filter(item => item.enabled).length;
  return `<div class="sidebar-heading"><p class="meta">Watchlist</p>
    <button type="button" class="icon-button" data-action="add-stock" aria-label="Add stock" title="Add stock">${icon("plus")}</button></div>
    <div class="watchlist">${entries.join("") || '<p class="row-sub">Your watchlist is empty.</p>'}</div>
    <button type="button" class="sidebar-link" data-action="watchlist">${icon("sliders")}Manage watchlist</button>
    <section class="sidebar-section"><h2 class="meta">Data sources</h2>
      <ul class="source-stack">
        <li>${icon("market")}${escape(system.provider || "Daily prices")}</li>
        <li>${icon("news")}SEC EDGAR</li>
        <li>${icon("calendar")}BLS release calendar</li>
      </ul>
    </section>
    <div class="sidebar-end">${icon("monitor")}<div>Paper research<small>${active} monitoring ${active === 1 ? "schedule" : "schedules"}</small></div></div>`;
}

export function status(state) {
  const {system, runs} = state;
  const run = runs[0];
  if (!run) return '<span class="dot"></span>Awaiting first run';
  if (run.state === "Running") return '<span class="dot ok"></span>Analysis running';
  if (run.state === "Failed" || run.state === "Degraded") return '<span class="dot warn"></span>Feed needs attention';
  return system.provider === "Massive" ? '<span class="dot ok"></span>Daily feed' : '<span class="dot warn"></span>Archive feed';
}

function hero(asset, stock, options) {
  const prices = asset.prices;
  const movement = prices?.change_pct;
  const info = prices?.mode === "Archive" ? tag("Historical prices","gold") :
    prices?.mode === "Stale" ? tag("Stale price feed","gold") : prices ? tag("Daily close","green") : "";
  return `<section class="hero" aria-labelledby="ticker-title">
    <div class="hero-left">
      <div class="hero-title">
        <span class="hero-mark">${escape(asset.symbol.slice(0,2))}</span>
        <h1 id="ticker-title">${escape(asset.symbol)}</h1>
        ${asset.symbol === "TTWO" ? tag("NASDAQ") : tag("US Equity")}
        ${info} ${stock?.enabled === false ? tag("Paused","gold") : ""}
      </div>
      <p class="hero-name">${escape(asset.name)}</p>
      <div class="quote"><span class="quote-price">${money(prices?.close)}</span>
        ${Number.isFinite(movement) ? `<span class="quote-change ${direction(movement)}">${icon(movement >= 0 ? "up" : "down")}
            ${sign(prices.change)}${money(Math.abs(prices.change))} (${pct(movement)})</span>` : ""}
      </div>
    </div>
    <div class="hero-right">
      <button type="button" class="button quiet ${options.busy ? "spinning" : ""}" data-action="refresh" ${options.busy ? "disabled" : ""}>
        ${icon("refresh")}${options.busy ? "Refreshing" : options.refreshLabel}</button>
      <small>${icon("clock")}${prices?.date ? `Close · ${readableDate(prices.date,true)}` : "Awaiting prices"}</small>
    </div>
  </section>`;
}

function chart(asset, options) {
  const prices = asset.prices;
  const timeframe = `<div class="toggle-strip" role="group" aria-label="Chart range">
    ${RANGES.map(range => `<button type="button" data-action="range" data-value="${range}" ${pressed(range === options.range)}>${range}</button>`).join("")}
  </div>`;
  const toggles = Object.entries(OVERLAYS).map(([name,label]) =>
    `<button type="button" class="overlay" data-action="overlay" data-value="${name}" ${pressed(options.overlays.has(name))}>
      <span class="swatch ${name}"></span>${label} <span class="muted">${number(asset.indicators?.[name])}</span></button>`).join("");
  return `<section class="panel chart-panel">
    ${panelHead("Price action","line",prices?.bars?.length ? `<div class="chart-toolbar">${timeframe}</div>` : "")}
    ${prices?.bars?.length ? `<div class="indicators">${toggles}<span id="chart-status" class="chart-status"></span></div>
      <div class="chart-frame"><canvas id="chart" tabindex="0" aria-label="${escape(asset.symbol)} daily candlestick chart. Arrow keys pan. Plus and minus zoom."></canvas></div>
      <div class="chart-footer"><span>${link(prices.source_url,prices.mode === "Archive" ? "CC0 historical archive" : prices.source)} · Daily bars · USD</span>
      <span title="${escape(prices.adjustment)}">Drag to pan · Ctrl + scroll to zoom</span></div>` :
      `<div class="chart-empty">${icon("info")}${escape(asset.price_error || "Price data will appear after the next analysis run.")}</div>`}
  </section>`;
}

function metrics(asset) {
  if (!asset.indicators) return "";
  const i = asset.indicators;
  const items = [
    ["RSI (14)", number(i.rsi,1), i.rsi >= 70 ? "Upper extreme" : i.rsi <= 30 ? "Lower extreme" : "Daily momentum", "pulse", i.rsi != null && (i.rsi >= 70 || i.rsi <= 30) ? "warn" : ""],
    ["MACD", number(i.macd), `Signal ${number(i.macd_signal)}`, "line", direction(i.macd_hist)],
    ["Volume", compact(i.volume), `${number(i.relative_volume)}× average`, "volume", ""],
    ["Volatility", Number.isFinite(i.volatility) ? `${number(i.volatility,1)}%` : dash,
      `ATR ${number(i.atr_pct,2)}%`, "pulse", ""],
  ];
  return `<div class="metrics" aria-label="Daily technical indicators">${items.map(([title,value,note,name,tone]) =>
    `<section class="panel metric"><h2 class="metric-heading">${icon(name)}${title}</h2>
    <div class="metric-value ${tone}">${value}</div><p class="metric-note">${note}</p></section>`).join("")}</div>`;
}

function biasTone(bias) {
  return bias?.toLowerCase().includes("bullish") ? "bullish" : bias?.toLowerCase().includes("bearish") ? "bearish" : "neutral";
}

function assessment(asset) {
  const item = asset.assessment, prices = asset.prices;
  const header = panelHead("AI assessment", "pulse", prices?.mode === "Archive" ? tag("Historical","gold") : "");
  if (!item) return `<section class="panel">${header}<p class="body-pad panel-sub">An assessment needs completed price bars.</p></section>`;
  const tone = biasTone(item.bias);
  const mark = tone === "bullish" ? "trend-up" : tone === "bearish" ? "trend-down" : "pulse";
  return `<section class="panel assessment ${tone}">${header}<div class="assess-inner">
    <div class="assess-bias"><span class="assess-mark">${icon(mark)}</span>
      <div><h3>${escape(item.bias)}</h3><p>Daily trend · ${readableDate(prices.date,true)}</p></div>
    </div>
    <div class="evidence-block"><h3 class="up">${icon("check")}Supporting evidence</h3>
      <p>${escape(item.supporting.slice(0,2).map(e => e.text).join(" "))}</p></div>
    <div class="evidence-block"><h3 class="warn">${icon("dashed")}Conflicting signals</h3>
      <p>${escape(item.conflicting[0]?.text)}</p></div>
    <div class="evidence-block"><h3>${icon("warning")}Risks</h3><p>${escape(item.risks[0])}</p></div>
    <div class="assess-more"><button type="button" class="text-button" data-action="assessment">View full reasoning</button>
      ${tag(`${item.uncertainty} uncertainty`, item.uncertainty === "High" ? "gold" : "blue")}</div>
  </div></section>`;
}

function levels(asset) {
  const row = asset.indicators;
  if (!row) return "";
  return `<section class="panel">${panelHead("Key levels","crosshair")}
    <div class="levels">
      <div class="level"><span>Support</span><strong>${money(row.support)}</strong></div>
      <div class="level"><span>Resistance</span><strong>${money(row.resistance)}</strong></div>
      <div class="level level-wide"><span>Price structure</span><strong>${escape(row.structure)}</strong></div>
    </div>
  </section>`;
}

function researchFeed(asset, selected) {
  const data = asset.research || {};
  const tabs = [["news","Company news"],["filings","Filings"],["industry","Industry"]].map(([key,label]) =>
    `<button type="button" data-action="news-tab" data-value="${key}" ${pressed(key === selected)}>${label}</button>`).join("");
  let rows;
  if (selected === "filings") {
    rows = (data.filings || []).slice(0,6).map(item =>
      rowLink({...item,title:`Form ${item.form} · ${item.title}`},"SEC filed","green"));
  } else {
    rows = (selected === "industry" ? data.industry_news || [] : data.news || []).slice(0,6).map(item =>
      rowLink(item,item.category,item.category === "Issuer release" ? "green" : item.category === "Reporting" ? "blue" : "gold"));
  }
  return `<section class="panel">${panelHead("Research feed","news",data.checked_at ? tag(`Checked ${readableDate(data.checked_at)}`) : "")}
    <div class="body-pad"><div class="compact-tabs filters" role="group" aria-label="Research feed filter">${tabs}</div>
    <div class="rows">${rows.join("") || '<p class="panel-sub">This source has no entries for the selected ticker.</p>'}</div></div></section>`;
}

function earnings(asset, today) {
  const data = asset.research || {};
  const event = data.upcoming_earnings;
  const figures = data.figures || [];
  const estimate = data.analyst_expectation;
  const earningsReport = data.earnings_results?.[0];
  const details = !estimate && earningsReport ? earningsReport : estimate;
  const guidance = data.guidance?.[0];
  const issuer = data.issuer_guidance;
  const badge = event ? tag(relativeDay(event.date,today),event.projected ? "gold" : "green") : "";
  const estimates = details ? [["EPS",details.estimated_eps,details.actual_eps],["Revenue",details.estimated_revenue,details.actual_revenue]]
    .filter(([,estimated,actual]) => Number.isFinite(estimated) || Number.isFinite(actual)) : [];
  return `<section class="panel">${panelHead("Earnings & outlook","calendar",badge)}
    <div class="body-pad rows">
      <div class="row"><div class="row-body"><p class="row-title">${event ? link(event.url,
        event.projected ? "Projected earnings date" : "Announced earnings date","row-title") : "Awaiting issuer date"}</p>
      <p class="row-sub">${event ? escape(event.source) : "The connected sources have no upcoming date."}</p></div>
      ${event ? `<span class="row-date">${readableDate(event.date,true)}</span>` : ""}</div>
      ${figures.map(row => `<div class="row"><div class="row-body"><p class="row-title">${row.url ? link(row.url,row.label,"row-title") : escape(row.label)}</p>
        <p class="row-sub">Quarter ended ${readableDate(row.period_end,true)} · SEC filing</p></div>
        <span class="row-date">${row.label === "Revenue" ? `$${compact(row.value)}` : money(row.value)}</span></div>`).join("")}
      ${estimates.length ? estimates.map(([label,expected,actual]) =>
        `<div class="row"><div class="row-body"><p class="row-title">${label} · Analyst consensus</p>
          <p class="row-sub">${escape(details.source)} · ${escape(details.period)}${actual != null ? ` · Actual ${label === "Revenue" ? compact(actual) : money(actual)}` : ""}</p></div>
          <span class="row-date">${expected != null ? label === "Revenue" ? `$${compact(expected)}` : money(expected) : dash}</span></div>`).join("") :
        '<div class="row"><p class="row-sub">Analyst consensus is unavailable.</p></div>'}
      ${guidance ? `<div class="row"><div class="row-body"><p class="row-title">${link(guidance.url,"Company guidance","row-title")}</p>
        <p class="row-sub">${escape(guidance.period)} · ${readableDate(guidance.date)}</p>
        <p class="row-sub">${guidance.min_revenue_guidance != null ? `Revenue $${compact(guidance.min_revenue_guidance)}–$${compact(guidance.max_revenue_guidance)}` : ""}
        ${guidance.min_eps_guidance != null ? ` · EPS ${money(guidance.min_eps_guidance)}–${money(guidance.max_eps_guidance)}` : ""}</p></div>${tag("Projection","gold")}</div>` :
        issuer ? `<div class="row"><div class="row-body"><p class="row-title">${link(issuer.url,"Company outlook update","row-title")}</p>
        <p class="row-sub">${issuer.guidance_summary ? escape(issuer.guidance_summary) : readableDate(issuer.date,true)}</p></div>${tag("Projection","gold")}</div>` : ""}
    </div></section>`;
}

function macro(asset) {
  const data = asset.research || {};
  const market = asset.market || [];
  return `<section class="panel">${panelHead("Market context","globe",market.length ? tag("As of price session") : "")}
    <div class="rows body-pad">
      ${market.map(item => `<div class="row"><div class="row-body"><p class="row-title">${escape(item.symbol)}</p>
        <p class="row-sub">20-session price change · ${readableDate(item.session,true)}</p></div>
        <span class="row-date ${direction(item.return_20)}">${pct(item.return_20)}</span></div>`).join("")}
      ${(data.events || []).slice(0,4).map(item => `<div class="row"><div class="row-body"><p class="row-title">${link(item.url,item.title,"row-title")}</p>
        <p class="row-sub">${escape(item.source)} · ${item.time ? clock(item.time,true) : readableDate(item.date,true)}</p></div></div>`).join("")}
      ${!market.length && !data.events?.length ? '<p class="panel-sub">Market benchmarks and economic releases are pending.</p>' : ""}
    </div></section>`;
}

function historyRows(records) {
  return `<div class="table-shell"><table class="table">
    <thead><tr><th scope="col">Session</th><th scope="col">Pattern</th><th scope="col">Status</th>
      <th scope="col">Outcome</th><th scope="col" class="align-right">Close</th></tr></thead>
    <tbody>${records.map(record => {
      const result = record.outcome?.result || "Pending";
      const tone = result === "Hit" ? "green" : result === "Miss" ? "red" : result === "Pending" ? "blue" : "";
      return `<tr><td class="numeric">${readableDate(record.session,true)}<div class="row-sub">${escape(record.symbol)} · ${escape(record.origin)}</div></td>
        <td><button type="button" class="text-button" data-action="signal" data-value="${escape(record.id)}">${escape(record.pattern)}</button></td>
        <td>${tag(record.confirmed ? "Confirmed" : "Unconfirmed",record.confirmed ? "green" : "gold")}</td>
        <td>${tag(result,tone)}</td><td class="numeric align-right">${money(record.price)}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

function recentSignals(records, asset) {
  const shortlist = records.filter(record => record.symbol === asset.symbol).slice(0,4);
  return `<section class="panel">${panelHead("Detected signals","market",'<a href="#signals" class="text-button">View history</a>')}
    ${shortlist.length ? historyRows(shortlist) : '<p class="body-pad panel-sub">Patterns appear when a close crosses a range or reclaims a trend level.</p>'}</section>`;
}

export function overview(state, selected, options) {
  if (!selected) return `<section class="panel empty-state"><h1>Start a watchlist</h1><p>Add a US ticker to schedule research.</p>
    ${button("add-stock","Add stock","plus","primary")}</section>`;
  const stock = state.watchlist.find(item => item.symbol === selected);
  const asset = state.assets[selected] || {symbol:selected,name:stock?.name || selected,research:{}};
  const issue = asset.prices?.issue && asset.prices?.mode === "Stale"
    ? `<div class="notice">${icon("warning")}${escape(asset.prices.issue)}</div>` : "";
  return `${hero(asset,stock,options)}${issue}
    <div class="workspace-grid">
      <div class="column">${chart(asset,options)}${metrics(asset)}${recentSignals(state.signals,asset)}${researchFeed(asset,options.newsTab)}</div>
      <div class="column sidebar-column">${assessment(asset)}${levels(asset)}${earnings(asset,state.system.research_date)}${macro(asset)}</div>
    </div>`;
}

function accuracy(state, selected, origin, confirmed) {
  const rows = state.accuracy.filter(record => (selected === "Any" || record.symbol === selected) &&
    record.origin === origin && (confirmed === "Any" || record.confirmation === confirmed));
  const sum = name => rows.reduce((total,row) => total + row[name],0);
  const hits = sum("hits"), misses = sum("misses"), flats = sum("flat"), pending = sum("pending");
  const checked = hits + misses;
  const rate = checked ? `${number(hits/checked*100,1)}%` : dash;
  return `<section class="panel">${panelHead("Historical signal accuracy","volume",tag(origin === "Replay" ? "Historical replay" : "Forward tracking","blue"))}
    <div class="stat-grid">
      <div class="stat-block"><span>Directional hit rate</span><strong class="up">${rate}</strong></div>
      <div class="stat-block"><span>Directional results</span><strong>${checked}</strong></div>
      <div class="stat-block"><span>Flat outcomes</span><strong>${flats}</strong></div>
      <div class="stat-block"><span>Pending outcomes</span><strong>${pending}</strong></div>
    </div><p class="body-pad panel-sub">Measured from an eligible session’s open to the fifth session’s close. Moves under 1% and incomplete price windows are excluded from the hit rate. Paper results exclude costs.</p>
  </section>`;
}

export function signalsView(state, filters) {
  const symbols = [...new Set([...state.watchlist.map(stock => stock.symbol),...state.signals.map(record => record.symbol)])].sort();
  const selections = (items,current) => items.map(item => `<option value="${escape(item)}" ${item === current ? "selected" : ""}>${item === "Any" ? "All" : escape(item)}</option>`).join("");
  const filtered = state.signals.filter(record => record.origin === filters.origin
    && (filters.symbol === "Any" || record.symbol === filters.symbol)
    && (filters.confirmation === "Any" || (filters.confirmation === "Confirmed") === record.confirmed));
  return `<section class="section-header"><div><h1>Signal history</h1><p>Review paper patterns and outcomes across monitored stocks.</p></div></section>
    <div class="filter-row filters">
      <select data-filter="symbol" aria-label="Filter by ticker">${selections(["Any",...symbols],filters.symbol)}</select>
      <select data-filter="origin" aria-label="Filter by tracking mode">${selections(["Replay","Forward"],filters.origin)}</select>
      <select data-filter="confirmation" aria-label="Filter by confirmation">${selections(["Any","Confirmed","Unconfirmed"],filters.confirmation)}</select>
    </div>
    <div class="section-stack">
      ${accuracy(state,filters.symbol,filters.origin,filters.confirmation)}
      <section class="panel">${panelHead("Recorded patterns","market",tag(`${filtered.length} patterns`))}
        ${filtered.length ? historyRows(filtered.slice(0,250)) : '<p class="table-note">No recorded patterns match these filters.</p>'}</section>
    </div>`;
}

function paperOrders(paper, scheduler) {
  const {orders = [], positions = {}, cash, feed_configured} = paper || {};
  const controls = scheduler === "github" ? link(
    "https://github.com/jimmuuuu/Tradingbot/actions/workflows/analysis.yml", "Open analysis workflow") : "";
  return `<section class="panel" id="paper-orders">
    ${panelHead("Paper orders","market",tag(feed_configured ? "Quote feed configured" : "Awaiting quote feed", feed_configured ? "blue" : "gold"))}
    <div class="rows body-pad">
      <p class="panel-sub">Virtual cash ${money(Number(cash ?? 10000))} · ${Object.entries(positions).map(([symbol,shares]) =>
        `${escape(symbol)} × ${shares}`).join(", ") || "No open positions"}</p>
      ${orders.map(order => `<div class="row"><div class="row-body">
        <p class="row-title">${escape(order.symbol)} · ${escape(order.side)} 1 share</p>
        <p class="row-sub">Order ${escape(order.id)} · ${clock(order.submitted,true)}
        ${order.price ? ` · Fill ${money(Number(order.price))} · ${clock(new Date(Number(BigInt(order.quote_ns) / 1000000n)).toISOString(),true)}` : ""}
        ${order.reason ? ` · ${escape(order.reason)}` : ""}</p></div>
        ${tag(order.status,order.status === "Filled" ? "green" : "gold")}</div>`).join("") || '<p class="panel-sub">No paper orders yet.</p>'}
      ${controls}
    </div></section>`;
}

export function activityView(state) {
  const {activity,runs,alerts,system,assets} = state;
  const newest = runs[0];
  const next = new Date(system.next_due || "invalid");
  const late = Number.isFinite(+next) && Date.now() - +next > 90 * 60 * 1000;
  const allSources = Object.assign({}, ...Object.values(assets).map(asset => asset.research?.sources || {}));
  return `<section class="section-header"><div><h1>Agent activity</h1><p>Scheduled checks, data coverage, and notifications.</p></div></section>
    <div class="section-stack"><div class="data-split">
      <section class="panel">${panelHead("System status","monitor",tag(newest?.state || "Pending",newest?.state === "Completed" ? "green" : "blue"))}
        <div class="rows body-pad">
          <div class="row"><span class="row-title">Scheduler</span><span class="row-date">${system.scheduler === "github" ? "GitHub Actions" : "Local worker"}</span></div>
          <div class="row"><span class="row-title">Last check</span><span class="row-date">${clock(newest?.start,true)}</span></div>
          <div class="row"><span class="row-title">Next eligible check</span><span class="row-date">${clock(system.next_due,true)}</span></div>
          <div class="row"><span class="row-title">Expected price session</span><span class="row-date">${readableDate(system.expected_session,true)}</span></div>
          ${late ? '<p class="stripe">A check is overdue. GitHub may delay scheduled runs. Check the workflow or refresh analysis.</p>' : ""}
        </div>
      </section>
      <section class="panel">${panelHead("Source coverage","globe")}
        <div class="rows body-pad"><div class="row"><span class="row-title">Daily price feed</span>${tag(system.provider || "Pending",system.provider === "Massive" ? "blue" : "gold")}</div>
        ${Object.entries(allSources).map(([name,value]) => `<div class="row"><div class="row-body"><p class="row-title">${escape(name)}</p>
          ${value.message ? `<p class="row-sub">${escape(value.message)}${value.checked_at ? ` Cached ${readableDate(value.checked_at,true)}.` : ""}</p>` : ""}</div>
          ${tag(value.state === "ok" ? "Ready" : value.state, value.state === "ok" ? "green" : "gold")}</div>`).join("")}</div>
      </section>
    </div>
    <section class="panel">${panelHead("Activity log","activity",tag(`${activity.length} recent events`))}
      <div class="log-list">${activity.length ? activity.map(item => `<div class="log-row">
        <time datetime="${escape(item.time)}">${clock(item.time,true)}</time>
        ${tag(item.level,item.level === "Success" || item.level === "Signal" ? "green" : item.level === "Warning" ? "gold" : item.level === "Error" ? "red" : "")}
        <span class="symbol">${escape(item.symbol || "Agent")}</span><span class="log-message">${escape(item.message)}</span></div>`).join("")
        : '<p class="panel-sub">The next run will add log entries.</p>'}</div>
    </section>
    ${paperOrders(state.paper,system.scheduler)}
    <section class="panel">${panelHead("Notifications","bell",tag(system.webhook ? "Webhook enabled" : "In app"))}
      <div class="rows body-pad">${alerts.length ? alerts.map(alert => `<div class="row"><div class="row-body">
        <p class="row-title">${escape(alert.payload.symbol)} · ${escape(alert.payload.pattern)}</p>
        <p class="row-sub">${readableDate(alert.payload.session,true)} · Paper signal</p></div>${tag(alert.state)}</div>`).join("")
        : '<p class="panel-sub">New confirmed forward signals will appear here.</p>'}</div>
    </section></div>`;
}

export function fullAssessment(assessment) {
  const block = (title, items) => `<section class="evidence-block"><h3>${title}</h3>
    <ul>${items.map(item => `<li>${typeof item === "string" ? escape(item) : item.url
      ? link(item.url,item.text) : escape(item.text)}</li>`).join("")}</ul></section>`;
  return `<dl class="detail-facts">
      <div><dt>Classification</dt><dd>${escape(assessment.bias)}</dd></div>
      <div><dt>Uncertainty</dt><dd>${escape(assessment.uncertainty)}</dd></div>
      <div><dt>Model training examples</dt><dd>${escape(assessment.samples)}</dd></div>
      <div><dt>Model’s upside score</dt><dd>${Number.isFinite(assessment.probability_up) ? `${number(assessment.probability_up * 100,1)}%` : dash}</dd></div>
    </dl>
    ${block("Supporting evidence",assessment.supporting)}${block("Conflicting signals",assessment.conflicting)}
    ${block("Risks",assessment.risks)}
    ${assessment.limitations.length ? block("Sources of uncertainty",assessment.limitations) : ""}
    <p class="panel-sub">${escape(assessment.model)} · Score is an uncalibrated estimate.</p>`;
}
