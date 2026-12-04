const forceHeaders = {"Content-Type":"application/json", "X-SignalDesk-Request":"dashboard"};
const repoFormat = /^[a-zA-Z0-9_.-]+\/[A-Za-z0-9_.-]+$/;

async function jsonResponse(response, fallback) {
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const message = body.error || body.message || fallback;
    throw new Error(`${message}${response.status === 409 ? " Reload the current settings and try again." : ""}`);
  }
  return response.json();
}

export async function getDeployment() {
  const response = await fetch("./deployment.json", {cache:"no-store"}).catch(() => null);
  if (!response?.ok) return null;
  const deployment = await response.json().catch(() => null);
  return deployment && repoFormat.test(deployment.repository) ? deployment : null;
}

export class LocalClient {
  mode = "local";
  connected = true;

  async state() {
    return jsonResponse(await fetch("./api/state", {cache:"no-store"}), "The local research service is unavailable.");
  }

  async request(path, method, payload) {
    return jsonResponse(await fetch(`./api/${path}`, {
      method, headers:forceHeaders, body:JSON.stringify(payload),
    }), "The request failed.");
  }

  add(entry) { return this.request("watchlist", "POST", entry); }
  edit(entry) { return this.request(`watchlist/${encodeURIComponent(entry.symbol)}`, "PATCH", entry); }
  remove(symbol) { return this.request(`watchlist/${encodeURIComponent(symbol)}`, "DELETE", {}); }
  refresh() { return this.request("run", "POST", {}); }
}

export class GitHubClient {
  mode = "github";
  #token = "";
  #watchlist = null;

  constructor(deployment) {
    this.repository = deployment.repository;
    this.branch = deployment.branch || "main";
    this.publicState = deployment.public_state !== false;
    this.repositoryUrl = `https://github.com/${this.repository}`;
    this.api = `https://api.github.com/repos/${this.repository}`;
  }

  get connected() { return Boolean(this.#token); }

  async github(path, options = {}) {
    const headers = {Accept:"application/vnd.github+json", ...options.headers};
    if (this.#token) headers.Authorization = `Bearer ${this.#token}`;
    return fetch(`${this.api}/${path}`, {...options, headers, redirect:"error", cache:"no-store"});
  }

  async state() {
    let response;
    if (this.connected) {
      response = await this.github("contents/snapshot.json?ref=agent-state", {
        headers:{Accept:"application/vnd.github.raw+json"},
      }).catch(() => null);
    } else if (this.publicState) {
      const url = `https://raw.githubusercontent.com/${this.repository}/agent-state/snapshot.json`;
      response = await fetch(url, {cache:"no-store"}).catch(() => null);
    }
    if (!response?.ok) response = await fetch("./snapshot.json", {cache:"no-store"}).catch(() => null);
    if (!response?.ok) throw new Error("The first analysis snapshot is still being generated. Check the repository’s Actions runs.");
    const snapshot = await response.json();
    if (this.#watchlist) {
      snapshot.watchlist = this.#watchlist.map(item => ({
        ...snapshot.watchlist.find(stock => stock.symbol === item.symbol), ...item,
      }));
    }
    return snapshot;
  }

  async readWatchlist() {
    const response = await this.github(`contents/config/watchlist.json?ref=${encodeURIComponent(this.branch)}`);
    const file = await jsonResponse(response, "GitHub could not load the watchlist.");
    const bytes = Uint8Array.from(atob(file.content), character => character.charCodeAt(0));
    const config = JSON.parse(new TextDecoder().decode(bytes));
    if (!Array.isArray(config.stocks) || !file.sha) throw new Error("The repository watchlist format is invalid.");
    return {file, stocks:config.stocks};
  }

  async connect(token) {
    if (!token || /\s/.test(token)) throw new Error("Enter the complete GitHub token.");
    this.#token = token;
    try {
      const result = await this.readWatchlist();
      // A public repo can serve unauthenticated GETs. An invalid token still returns 401.
      this.#watchlist = result.stocks;
    } catch (error) {
      this.disconnect();
      throw error;
    }
  }

  disconnect() {
    this.#token = "";
    this.#watchlist = null;
  }

  async changeWatchlist(transform) {
    if (!this.connected) throw new Error("Connect your GitHub account to change the scheduled watchlist.");
    const {file, stocks} = await this.readWatchlist();
    const updated = transform(stocks);
    const config = new TextEncoder().encode(JSON.stringify({stocks:updated}, null, 2) + "\n");
    const result = await this.github("contents/config/watchlist.json", {
      method:"PUT", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({message:"Update SignalDesk watchlist", sha:file.sha, branch:this.branch,
                           content:btoa(String.fromCharCode(...config))}),
    });
    await jsonResponse(result, "GitHub could not save changes to the watchlist.");
    this.#watchlist = updated;
  }

  add(entry) {
    return this.changeWatchlist(stocks => {
      if (stocks.some(item => item.symbol === entry.symbol)) throw new Error("This ticker is already on the watchlist.");
      if (stocks.length >= 20) throw new Error("The watchlist supports up to 20 stocks.");
      return [...stocks, entry];
    });
  }

  edit(entry) { return this.changeWatchlist(stocks => stocks.map(item => item.symbol === entry.symbol ? entry : item)); }
  remove(symbol) { return this.changeWatchlist(stocks => stocks.filter(item => item.symbol !== symbol)); }

  async refresh() {
    if (!this.connected) return {reloaded:true};
    const response = await this.github("actions/workflows/analysis.yml/dispatches", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({ref:this.branch, inputs:{force:"true"}}),
    });
    if (!response.ok) await jsonResponse(response, "GitHub could not queue an analysis.");
    return {accepted:true};
  }
}
