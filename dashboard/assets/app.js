import {CandleChart} from "./chart.js";
import {getDeployment, GitHubClient, LocalClient} from "./client.js";
import {button, clock, escape, icon, link, money, pct, readableDate, tag} from "./format.js";
import {activityView, fullAssessment, overview, sidebar, signalsView, status} from "./views.js";

const main = document.querySelector("#main");
const rail = document.querySelector("#sidebar");
const topStatus = document.querySelector("#top-status");
const dialog = document.querySelector("#dialog");
const toast = document.querySelector("#toast");
const tabNames = new Set(["overview","signals","activity"]);
const intervals = [[60,"Every hour"],[180,"Every 3 hours"],[360,"Every 6 hours"],[720,"Every 12 hours"],[1440,"Daily"]];
const options = {range:"3M",overlays:new Set(["ema9","ema20","sma50"]),newsTab:"news",busy:false};
const filters = {symbol:"Any",origin:"Replay",confirmation:"Any"};
const blank = {assets:{},watchlist:[],signals:[],runs:[],accuracy:[],activity:[],alerts:[],system:{}};
let client, state = blank, selected = null, chart, signature, toastTimer, loading = false;
let mutation = false;

function notify(message, isError=false) {
  clearTimeout(toastTimer);
  toast.hidden = false;
  toast.textContent = message;
  toast.classList.toggle("error",isError);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 5000);
}

function route() {
  const key = location.hash.slice(1);
  return tabNames.has(key) ? key : "overview";
}

function optionsForView() {
  return {...options,refreshLabel:client?.mode === "github" && !client.connected ? "Refresh data" : "Refresh analysis"};
}

function render() {
  const current = route();
  const prior = chart?.options.symbol === selected && current === "overview"
    ? {end:chart.end,count:chart.count,latest:chart.prices.date} : null;
  chart?.dispose();
  chart = null;
  if (!state.watchlist.some(entry => entry.symbol === selected)) selected = state.watchlist[0]?.symbol || null;
  rail.innerHTML = sidebar(state, selected);
  topStatus.innerHTML = status(state);
  for (const element of document.querySelectorAll("[data-view]")) {
    if (element.dataset.view === current) element.setAttribute("aria-current","page");
    else element.removeAttribute("aria-current");
  }
  if (current === "signals") main.innerHTML = signalsView(state,filters);
  else if (current === "activity") main.innerHTML = activityView(state);
  else main.innerHTML = overview(state,selected,optionsForView());
  const canvas = main.querySelector("#chart");
  if (canvas) {
    const prices = state.assets[selected].prices;
    chart = new CandleChart(canvas, main.querySelector("#chart-status"), prices, {...options,symbol:selected});
    if (prior?.latest === prices.date) {
      chart.count = Math.min(prior.count,prices.bars.length);
      chart.end = chart.clampEnd(prior.end);
      chart.draw();
    }
  }
}

async function reload(force=false) {
  if (loading || !client) return;
  loading = true;
  try {
    const next = await client.state();
    const compare = JSON.stringify([next.watchlist,next.assets,next.runs,next.activity,next.signals.length,next.paper]);
    state = next;
    if (force || compare !== signature || route() === "activity") {
      signature = compare;
      render();
    }
  } finally {
    loading = false;
  }
}

function displayError(error) {
  const inline = dialog.open && dialog.querySelector(".inline-error");
  const message = error?.message || "The request could not be completed.";
  if (inline) inline.textContent = message;
  else notify(message,true);
}

function modal(title, body, kind, focus) {
  dialog.dataset.kind = kind;
  dialog.innerHTML = `<div class="dialog-top"><h2 class="dialog-title" id="dialog-title">${escape(title)}</h2>
    <button type="button" class="icon-button" data-action="close-dialog" aria-label="Close dialog">${icon("x")}</button></div>
    <div class="dialog-body">${body}</div>`;
  if (!dialog.open) dialog.showModal();
  if (focus) dialog.querySelector(focus)?.focus();
}

const githubLink = (path,label,cls="source-link") => client?.mode === "github" ?
  link(client.repositoryUrl + path,label,cls) : "";

function settings() {
  const system = state.system;
  const local = client?.mode !== "github";
  const setup = local
    ? `<p>Configure Massive credentials in the service environment. The research view uses the bundled CC0 archive while the price feed is unconfigured.</p>`
    : `<p>Scheduled checks use GitHub Actions. Edit the watchlist on GitHub or connect a repository-scoped token for controls in this dashboard.</p>
       ${githubLink(`/edit/${encodeURIComponent(client.branch)}/config/watchlist.json`,"Edit watchlist on GitHub")} ·
       ${githubLink("/actions","Workflow runs")}
       ${client.connected ? `<div class="dialog-form">${button("disconnect","Disconnect GitHub","github","quiet")}</div>` :
       `<form id="github-form" class="dialog-form" autocomplete="off">
         <label for="github-token">Repository-scoped token · This tab only</label>
         <input id="github-token" name="token" type="password" required autocomplete="off"
           placeholder="Fine-grained GitHub token" spellcheck="false">
         <button class="button primary" type="submit">${icon("github")}Connect</button></form>
       <p class="panel-sub">Grant Contents read/write for watchlist edits and Actions write for manual refresh.</p>`}`;
  modal("Settings", `<dl class="detail-facts">
    <div><dt>Price source</dt><dd>${escape(system.provider || "Pending")}</dd></div>
    <div><dt>Web notifications</dt><dd>${system.webhook ? "Enabled" : "In app"}</dd></div>
    <div><dt>Last run</dt><dd>${clock(state.runs[0]?.start,true)}</dd></div>
    <div><dt>Mode</dt><dd>Paper research</dd></div></dl>
    ${setup}<p class="inline-error" role="alert"></p>`, "settings");
}

function watchlist(focus=false) {
  if (!client?.connected) {
    modal("Manage watchlist",`<p>Connect GitHub to save changes from the dashboard. The repository watchlist controls which stocks scheduled checks analyze.</p>
      ${button("settings","Connect GitHub","github","primary")} ${githubLink(`/edit/${encodeURIComponent(client.branch)}/config/watchlist.json`,"Edit on GitHub","button quiet")}
      <p class="inline-error" role="alert"></p>`,"watchlist");
    return;
  }
  const content = state.watchlist.map(entry => `<div class="dialog-row" data-stock="${escape(entry.symbol)}">
    <span class="stock-name">${escape(entry.symbol)}<small>${entry.enabled ? "Monitoring" : "Paused"}</small></span>
    <select data-edit="frequency" aria-label="Monitoring frequency for ${escape(entry.symbol)}">
      ${intervals.map(([key,label]) => `<option value="${key}" ${key === entry.interval_minutes ? "selected" : ""}>${label}</option>`).join("")}</select>
    <button type="button" class="button quiet small" data-action="toggle-stock">${entry.enabled ? "Pause" : "Resume"}</button>
    <button type="button" class="icon-button" data-action="remove-stock" aria-label="Remove ${escape(entry.symbol)}" title="Remove ${escape(entry.symbol)}">${icon("x")}</button>
  </div>`).join("");
  modal("Manage watchlist",
    `<div class="dialog-list">${content || '<p>Your watchlist is empty.</p>'}</div>
    <form id="watchlist-form" class="dialog-form">
      <label for="new-ticker">US ticker symbol</label>
      <input id="new-ticker" name="symbol" placeholder="e.g. TTWO" maxlength="10" required autocomplete="off" spellcheck="false">
      <button type="submit" class="button primary">${icon("plus")}Add stock</button>
    </form><p class="inline-error" role="alert"></p>`,"watchlist",focus ? "#new-ticker" : null);
}

function showSignal(identifier) {
  const record = state.signals.find(item => item.id === identifier);
  if (!record) return;
  const result = record.outcome;
  modal(`${record.symbol} · ${record.pattern}`, `<dl class="detail-facts">
    <div><dt>Session</dt><dd>${readableDate(record.session,true)}</dd></div>
    <div><dt>Confirmation</dt><dd>${record.confirmed ? "Confirmed" : "Unconfirmed"}</dd></div>
    <div><dt>Test direction</dt><dd>${escape(record.direction)}</dd></div>
    <div><dt>Pattern level</dt><dd>${money(record.level)}</dd></div>
    <div><dt>Tracking mode</dt><dd>${record.origin === "Replay" ? "Historical replay" : "Forward paper study"}</dd></div>
    <div><dt>First eligible entry</dt><dd>${readableDate(record.entry_after,true)}</dd></div></dl>
    <section class="evidence-block"><h3>Pattern reasoning</h3>
      <ul>${record.reasoning.map(reason => `<li>${escape(reason)}</li>`).join("")}</ul></section>
    <section class="evidence-block"><h3>Paper outcome</h3>
      <p>${result ? `${escape(result.result)}${Number.isFinite(result.directed_return) ? ` · ${pct(result.directed_return)} in the tested direction` : ""} · ${readableDate(result.end_date,true)}` :
        `Pending ${record.horizon} complete trading sessions.`}</p></section>
    ${fullAssessment(record.assessment)}`, "signal");
}

function setDialogBusy(busy) {
  for (const control of dialog.querySelectorAll("button,input,select")) {
    if (control.dataset.action !== "close-dialog") control.disabled = busy;
  }
}

async function mutate(callback, message, nextSymbol=null) {
  if (mutation) return;
  mutation = true;
  setDialogBusy(true);
  try {
    await callback();
    if (nextSymbol) {
      selected = nextSymbol;
      if (route() !== "overview") location.hash = "overview";
    }
    await reload(true);
    if (dialog.open && dialog.dataset.kind === "watchlist") watchlist();
    notify(message);
  } catch (error) {
    displayError(error);
  } finally {
    mutation = false;
    setDialogBusy(false);
  }
}

async function refresh() {
  if (!client || options.busy) return;
  options.busy = true;
  render();
  try {
    const result = await client.refresh();
    await reload(true);
    const message = result.reloaded ? "Latest dashboard data loaded." :
      result.busy ? "An analysis is already running." : "Analysis queued. Results will refresh here.";
    notify(message);
    if (client.mode === "local") {
      for (const delay of [900, 3000, 8000]) setTimeout(() => reload().catch(() => {}),delay);
    }
  } catch (error) {
    displayError(error);
  } finally {
    options.busy = false;
    render();
  }
}

async function clickAction(control) {
  const {action,value,symbol} = control.dataset;
  const entry = state.watchlist.find(item => item.symbol === control.closest("[data-stock]")?.dataset.stock);
  if (action === "select-stock") {
    selected = symbol;
    if (route() !== "overview") location.hash = "overview";
    else render();
  } else if (action === "settings") settings();
  else if (action === "watchlist" || action === "add-stock") watchlist(action === "add-stock");
  else if (action === "close-dialog") dialog.close();
  else if (action === "refresh") await refresh();
  else if (action === "range") {
    options.range = value;
    chart?.setRange(value);
    for (const toggle of main.querySelectorAll('[data-action="range"]')) {
      toggle.setAttribute("aria-pressed",String(toggle.dataset.value === value));
    }
  } else if (action === "overlay") {
    const visible = !options.overlays.has(value);
    chart?.setOverlay(value,visible);
    control.setAttribute("aria-pressed",String(visible));
  } else if (action === "news-tab") {
    options.newsTab = value;
    render();
    main.querySelector(`[data-action="news-tab"][data-value="${CSS.escape(value)}"]`)?.focus();
  } else if (action === "assessment") {
    const item = state.assets[selected]?.assessment;
    if (item) modal(`${selected} · AI assessment`, fullAssessment(item), "assessment");
  } else if (action === "signal") showSignal(value);
  else if (action === "remove-stock" && entry) {
    await mutate(() => client.remove(entry.symbol), `${entry.symbol} removed from the watchlist.`);
  } else if (action === "toggle-stock" && entry) {
    await mutate(() => client.edit({symbol:entry.symbol, interval_minutes:entry.interval_minutes,enabled:!entry.enabled}),
      `${entry.symbol} monitoring ${entry.enabled ? "paused" : "resumed"}.`);
  } else if (action === "disconnect") {
    client.disconnect();
    await reload(true);
    settings();
    notify("GitHub disconnected from this tab.");
  }
}

document.addEventListener("click", event => {
  const control = event.target.closest("[data-action]");
  if (control) clickAction(control).catch(displayError);
});

document.addEventListener("change", event => {
  const target = event.target;
  if (target.dataset.filter) {
    const field = target.dataset.filter;
    filters[field] = target.value;
    render();
    main.querySelector(`[data-filter="${CSS.escape(field)}"]`)?.focus();
  } else if (target.dataset.edit === "frequency") {
    const symbol = target.closest("[data-stock]").dataset.stock;
    const entry = state.watchlist.find(item => item.symbol === symbol);
    const frequency = Number(target.value);
    mutate(() => client.edit({symbol, enabled:entry.enabled, interval_minutes:frequency}),
      `Updated the ${symbol} monitoring frequency.`).catch(displayError);
  }
});

dialog.addEventListener("submit", event => {
  event.preventDefault();
  const form = event.target;
  if (form.id === "watchlist-form") {
    const symbol = new FormData(form).get("symbol").trim().toUpperCase();
    if (!/^[A-Z][A-Z0-9]{0,5}(?:[.-][A-Z0-9]{1,2})?$/.test(symbol)) {
      displayError(new Error("Enter a ticker such as TTWO or BRK.B."));
      return;
    }
    mutate(() => client.add({symbol, enabled:true, interval_minutes:60}), `${symbol} added to the watchlist.`,symbol).catch(displayError);
  } else if (form.id === "github-form" && !mutation) {
    const token = new FormData(form).get("token").trim();
    form.reset();
    mutation = true;
    setDialogBusy(true);
    client.connect(token).then(() => reload(true)).then(() => {
      notify("GitHub connected for this tab.");
      if (dialog.open) watchlist();
    }).catch(displayError).finally(() => {
      mutation = false;
      setDialogBusy(false);
    });
  }
});

window.addEventListener("hashchange", () => {
  if (location.hash !== "#main") render();
});

async function start() {
  const deployment = await getDeployment();
  client = deployment ? new GitHubClient(deployment) : new LocalClient();
  try {
    await reload(true);
  } catch (error) {
    main.innerHTML = `<section class="panel empty-state"><h1>Waiting for research data</h1><p>${escape(error.message)}</p>
      ${githubLink("/actions","View workflow runs","button quiet")}</section>`;
  }
  setInterval(() => { if (!document.hidden && !mutation) reload().catch(() => {}); },
    client.mode === "local" ? 6000 : 90000);
}

start().catch(displayError);
