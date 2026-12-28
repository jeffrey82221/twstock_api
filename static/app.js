// API base：本機開發使相對路徑；deploy_website 會將下方 placeholder 替換成代理路徑。
const API_BASE = (function(){
  const placeholder = '__PORT_5000__';
  // 在使用者部署版會被替換為代理 URL；本機使用時仍為上述字串，退化為空。
  return placeholder.startsWith('__') ? '' : placeholder;
})();
const api = (path) => API_BASE + path;

const $ = (sel) => document.querySelector(sel);
const form = $("#searchForm");
const kw = $("#kw");
const asof = $("#asof");
const resultEl = $("#result");
const emptyEl = $("#empty");
const suggestEl = $("#suggest");

// 預設今天
asof.valueAsDate = new Date();

// ---------- 共用 ----------
const fmtInt = (n) =>
  n == null || isNaN(n) ? "—" : Number(n).toLocaleString("en-US");
const fmtFloat = (n, digits = 2) =>
  n == null || isNaN(n) ? "—" : Number(n).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

function fmtMoneyTW(n) {
  if (n == null || isNaN(n)) return "—";
  const v = Number(n);
  if (Math.abs(v) >= 1e8) return (v / 1e8).toFixed(2) + " 億";
  if (Math.abs(v) >= 1e4) return (v / 1e4).toFixed(2) + " 萬";
  return v.toLocaleString();
}

function fmtPct(p) {
  if (p == null || isNaN(p)) return "—";
  const cls = p >= 0 ? "delta-pos" : "delta-neg";
  const sign = p >= 0 ? "+" : "";
  return `<span class="${cls}">${sign}${Number(p).toFixed(2)}%</span>`;
}

function gmLabel(s) {
  if (!s) return "總經理";
  const m = s.match(/^(總裁|執行長|CEO)[:：]/i);
  return m ? `總經理 / ${m[1]}` : "總經理";
}
function gmValue(s) {
  if (!s) return "—";
  return s.replace(/^(總裁|執行長|CEO)[:：]\s*/i, "");
}

function escapeHtml(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ---------- 搜尋建議 ----------
let searchTimer = null;
kw.addEventListener("input", () => {
  clearTimeout(searchTimer);
  const q = kw.value.trim();
  if (q.length < 1) {
    suggestEl.innerHTML = "";
    return;
  }
  searchTimer = setTimeout(async () => {
    try {
      const r = await fetch(api(`/api/search?q=${encodeURIComponent(q)}&limit=8`));
      const data = await r.json();
      suggestEl.innerHTML = (data.results || [])
        .map(
          (it) =>
            `<span class="pill" data-code="${it.stock_id}">${it.stock_id} · ${it.short_name || it.company_name} <span class="muted">${it.market}</span></span>`
        )
        .join("");
      suggestEl.querySelectorAll(".pill").forEach((el) => {
        el.addEventListener("click", () => {
          kw.value = el.dataset.code;
          suggestEl.innerHTML = "";
          form.requestSubmit();
        });
      });
    } catch (e) {
      // ignore
    }
  }, 200);
});

document.querySelectorAll('.empty a[data-q]').forEach((a) =>
  a.addEventListener('click', (e) => {
    e.preventDefault();
    kw.value = a.dataset.q;
    form.requestSubmit();
  })
);

// ---------- 主流程 ----------
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = kw.value.trim();
  if (!q) return;
  let stockId = q;
  if (!/^\d{4,6}[A-Z]?$/.test(q)) {
    const r = await fetch(api(`/api/search?q=${encodeURIComponent(q)}&limit=1`));
    const data = await r.json();
    if (!data.results || data.results.length === 0) {
      renderFatalError(`查無「${q}」相關公司`);
      return;
    }
    stockId = data.results[0].stock_id;
  }
  await loadCompanyParallel(stockId, asof.value);
});

function renderFatalError(msg) {
  emptyEl.classList.add("hidden");
  resultEl.classList.remove("hidden");
  resultEl.innerHTML = `<div class="card"><div class="error">${escapeHtml(msg)}</div></div>`;
}

/**
 * 平行呼叫 6 個分項 endpoint，每張卡片各自獨立顯示載入/錯誤/結果。
 * basic 是骨架的關鍵：拿到後立刻填頭部；其他 5 個卡片獨立更新。
 */
async function loadCompanyParallel(stockId, asOf) {
  emptyEl.classList.add("hidden");
  resultEl.classList.remove("hidden");

  // 1. 立刻渲染所有區塊的 skeleton
  resultEl.innerHTML = renderSkeleton(stockId, asOf);
  resetSources();
  resultEl.scrollIntoView({ behavior: "smooth", block: "start" });

  // 2. 平行呼叫六個 endpoint
  const asOfQS = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
  const stockEnc = encodeURIComponent(stockId);

  const endpoints = [
    { key: "basic",         url: `/api/company/${stockEnc}/basic`,           asOf: false },
    { key: "businessItems", url: `/api/company/${stockEnc}/business-items`,  asOf: false },
    { key: "valueChain",    url: `/api/company/${stockEnc}/value-chain`,     asOf: false },
    { key: "financials",    url: `/api/company/${stockEnc}/financials`,      asOf: true  },
    { key: "revenue",       url: `/api/company/${stockEnc}/revenue`,         asOf: true  },
    { key: "productRevenue",url: `/api/company/${stockEnc}/product-revenue`, asOf: true  },
    { key: "dividend",      url: `/api/company/${stockEnc}/dividend`,        asOf: true  },
    { key: "news",          url: `/api/company/${stockEnc}/news/finmind`,    asOf: true  },
  ];

  // 啟動 6 個非阻塞請求；每個獨立 then() 更新對應卡片
  for (const ep of endpoints) {
    const url = api(ep.url + (ep.asOf ? asOfQS : ""));
    fetch(url)
      .then(async (r) => {
        const body = await r.json().catch(() => ({}));
        if (!r.ok) {
          updateCardError(ep.key, body.detail || `HTTP ${r.status}`);
          return;
        }
        updateCard(ep.key, body, stockId);
      })
      .catch((e) => {
        updateCardError(ep.key, e.message || "網路錯誤");
      });
  }
}

// ---------- Skeleton ----------
function renderSkeleton(stockId, asOf) {
  return `
    <div class="card" id="card-basic" data-loading="1">
      <div class="head skeleton-head">
        <span class="code">${escapeHtml(stockId)}</span>
        <span class="name skel skel-text" style="width:200px"></span>
        <span class="market skel skel-text" style="width:48px"></span>
        <span class="asof">基準日 ${escapeHtml(asOf || "—")}</span>
      </div>
      <div class="kv">${skelKvRows(12)}</div>
    </div>

    <div class="card" id="card-value-chain" data-loading="1">
      <h3 class="section-title">產業鏈上下游定位</h3>
      <div class="muted skel-line">載入中…</div>
    </div>

    <div class="card" id="card-business-items" data-loading="1">
      <h3 class="section-title">主要營業項目（公司登記所營事業）</h3>
      <div class="muted skel-line">載入中…</div>
    </div>

    <div class="card" id="card-financials" data-loading="1">
      <h3 class="section-title">獲利（TTM 滾動四季）</h3>
      <div class="kv">${skelKvRows(5)}</div>
    </div>

    <div class="card" id="card-revenue" data-loading="1">
      <h3 class="section-title">營收</h3>
      <div class="kv">${skelKvRows(3)}</div>
    </div>

    <div class="card" id="card-product-revenue" data-loading="1">
      <h3 class="section-title">主要產品比重（公開資訊觀測站）</h3>
      <div class="muted skel-line">載入中…</div>
    </div>

    <div class="card" id="card-dividend" data-loading="1">
      <h3 class="section-title">股利股息</h3>
      <div class="kv">${skelKvRows(4)}</div>
    </div>

    <div class="card" id="card-news" data-loading="1">
      <h3 class="section-title">個股新聞（FinMind）</h3>
      <div class="muted skel-line">載入中…</div>
    </div>

    <div class="card" id="card-sources">
      <h3 class="section-title">資料來源</h3>
      <div class="muted" id="sources-list" style="font-size:13px">—</div>
      <div class="muted" style="font-size:12px;margin-top:6px">註：TTM = trailing twelve months，回溯基準日往前的滾動四季 / 十二個月加總。基準日設為過去日期時，會以該日「已公告」的最後一份資料為準。前端會平行呼叫 6 個分項 endpoint，各區塊獨立載入與顯示錯誤。</div>
    </div>
  `;
}

// 收集所有卡片回傳的 source 字串，去重後渲染到「資料來源」卡片
const _sourcesSet = new Set();
function addSource(s) {
  if (!s) return;
  if (Array.isArray(s)) { s.forEach(addSource); return; }
  _sourcesSet.add(String(s));
  const el = document.getElementById('sources-list');
  if (el) el.textContent = Array.from(_sourcesSet).join(' · ');
}
function resetSources() {
  _sourcesSet.clear();
  const el = document.getElementById('sources-list');
  if (el) el.textContent = '—';
}

function skelKvRows(n) {
  let s = "";
  for (let i = 0; i < n; i++) {
    s += `<div><dt class="skel skel-text" style="width:60px"></dt><dd class="skel skel-text" style="width:120px;height:18px"></dd></div>`;
  }
  return s;
}

// ---------- 卡片更新分派 ----------
function updateCard(key, data, stockId) {
  // 任何 endpoint 回傳的 source 都累加到「資料來源」卡片
  if (data && data.source) addSource(data.source);
  switch (key) {
    case "basic":         return updateBasic(data, stockId);
    case "businessItems": return updateBusinessItems(data);
    case "valueChain":    return updateValueChain(data, stockId);
    case "financials":    return updateFinancials(data);
    case "revenue":       return updateRevenue(data);
    case "productRevenue":return updateProductRevenue(data);
    case "dividend":      return updateDividend(data);
    case "news":          return updateNews(data);
  }
}

function updateCardError(key, msg) {
  const idMap = {
    basic: "card-basic",
    businessItems: "card-business-items",
    valueChain: "card-value-chain",
    financials: "card-financials",
    revenue: "card-revenue",
    productRevenue: "card-product-revenue",
    dividend: "card-dividend",
    news: "card-news",
  };
  const titleMap = {
    basic: "公司基本資料",
    businessItems: "主要營業項目（公司登記所營事業）",
    valueChain: "產業鏈上下游定位",
    financials: "獲利（TTM 滾動四季）",
    revenue: "營收",
    productRevenue: "主要產品比重（公開資訊觀測站）",
    dividend: "股利股息",
    news: "個股新聞（FinMind）",
  };
  const el = document.getElementById(idMap[key]);
  if (!el) return;
  el.dataset.loading = "0";
  el.innerHTML = `
    <h3 class="section-title">${titleMap[key]}</h3>
    <div class="error">載入失敗：${escapeHtml(msg)}</div>
  `;
}

// ---------- basic ----------
function updateBasic(d, stockId) {
  const el = document.getElementById("card-basic");
  if (!el) return;
  el.dataset.loading = "0";

  if (!d.found) {
    el.innerHTML = `
      <div class="head">
        <span class="code">${escapeHtml(stockId)}</span>
        <span class="name">查無此公司</span>
      </div>
      <div class="error">${escapeHtml(d.error || "查無此公司基本資料（可能為興櫃或已下市）")}</div>
    `;
    return;
  }

  const asOf = d.as_of || asof.value || "";
  el.innerHTML = `
    <div class="head">
      <span class="code">${escapeHtml(stockId)}</span>
      <span class="name">${escapeHtml(d.short_name || d.company_name || "")}</span>
      <span class="market">${escapeHtml(d.market || "")}</span>
      <span class="asof">基準日 ${escapeHtml(asOf)}</span>
    </div>
    <div class="kv">
      <div><dt>公司全名</dt><dd>${escapeHtml(d.company_name) || "—"}</dd></div>
      <div><dt>英文名稱</dt><dd>${escapeHtml(d.english_name) || "—"}</dd></div>
      <div><dt>股票代號</dt><dd class="num">${escapeHtml(stockId)}</dd></div>
      <div><dt>統一編號</dt><dd class="num">${escapeHtml(d.tax_id) || "—"}</dd></div>
      <div><dt>實收資本額</dt><dd class="num big">${fmtMoneyTW(d.paid_in_capital)} <span class="unit">NTD</span></dd></div>
      <div><dt>產業別</dt><dd>${escapeHtml(d.industry_name) || "—"}</dd></div>
      <div><dt>${gmLabel(d.general_manager)}</dt><dd>${escapeHtml(gmValue(d.general_manager))}</dd></div>
      <div><dt>董事長</dt><dd>${escapeHtml(d.chairman) || "—"}</dd></div>
      <div><dt>成立日期</dt><dd class="num">${escapeHtml(d.incorporation_date) || "—"}</dd></div>
      <div><dt>上市/上櫃日期</dt><dd class="num">${escapeHtml(d.listing_date) || "—"}</dd></div>
      <div><dt>網站</dt><dd>${d.website ? `<a href="${escapeHtml(d.website)}" target="_blank" rel="noopener">${escapeHtml(d.website)}</a>` : "—"}</dd></div>
      <div><dt>地址</dt><dd>${escapeHtml(d.address) || "—"}</dd></div>
    </div>
  `;
}

// ---------- business-items ----------
function updateBusinessItems(d) {
  const el = document.getElementById("card-business-items");
  if (!el) return;
  el.dataset.loading = "0";

  if (!d.found) {
    el.innerHTML = `
      <h3 class="section-title">主要營業項目（公司登記所營事業）</h3>
      <div class="muted">${escapeHtml(d.error || "查無此公司的所營事業資料。")}</div>
    `;
    return;
  }

  const narrative = d.narrative || [];
  const categories = d.categories || [];

  el.innerHTML = `
    <h3 class="section-title">主要營業項目（公司登記所營事業）</h3>
    ${
      narrative.length
        ? `<ol class="biz-list">${narrative.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ol>`
        : `<div class="muted" style="margin-bottom:8px">本公司未填寫敘述性所營事業。</div>`
    }
    ${
      categories.length
        ? `<div class="biz-cats"><div class="muted" style="font-size:12px;margin-bottom:6px">行業分類（中華民國行業標準分類代碼）</div>${categories
            .map((c) => `<span class="cat-pill" title="${escapeHtml(c.code)}">${escapeHtml(c.desc)}</span>`)
            .join("")}</div>`
        : ""
    }
  `;
}

// ---------- value-chain ----------
function updateValueChain(d, stockId) {
  const el = document.getElementById("card-value-chain");
  if (!el) return;
  el.dataset.loading = "0";

  // 後端在背景索引中
  if (d.status === "loading") {
    el.innerHTML = `
      <h3 class="section-title">產業鏈上下游定位</h3>
      <div class="muted">首次查詢背景載入中（預計 5~15 秒），請稍後重新查詢。</div>
    `;
    return;
  }
  // 索引不可用
  if (d.status && d.status !== "ready") {
    el.innerHTML = `
      <h3 class="section-title">產業鏈上下游定位</h3>
      <div class="muted">產業鏈資料目前不可用。</div>
    `;
    return;
  }
  // 查無公司
  if (!d.found) {
    el.innerHTML = `
      <h3 class="section-title">產業鏈上下游定位</h3>
      <div class="muted">${escapeHtml(d.error || "查無此公司資料。")}</div>
    `;
    return;
  }

  const memberships = d.memberships || [];
  if (memberships.length === 0) {
    el.innerHTML = `
      <h3 class="section-title">產業鏈上下游定位</h3>
      <div class="muted">本公司未被櫃買中心『產業價值鏈資訊平台』列入任一產業鏈。</div>
    `;
    return;
  }

  // 依 ic_code 分組
  const groups = {};
  for (const m of memberships) {
    if (!groups[m.ic_code]) groups[m.ic_code] = { ic_name: m.ic_name, items: [] };
    groups[m.ic_code].items.push(m);
  }
  const neighbors = d.neighbors_by_chain || {};

  let html = `<h3 class="section-title">產業鏈上下游定位</h3>`;
  for (const ic_code of Object.keys(groups)) {
    const g = groups[ic_code];
    const nb = neighbors[ic_code] || {};
    const selfSegs = new Set(g.items.map((m) => m.segment));
    // 彈性讀取：優先使用新的 streams。舊版本未提供時才從上/中/下游組裝
    let streams = Array.isArray(nb.streams) ? nb.streams : null;
    if (!streams) {
      streams = [];
      if ((nb.upstream || []).length)   streams.push({ segment: '上游',   companies: nb.upstream });
      if ((nb.midstream || []).length)  streams.push({ segment: '中游',   companies: nb.midstream });
      if ((nb.downstream || []).length) streams.push({ segment: '下游',   companies: nb.downstream });
    }
    html += `
      <div class="chain-block" data-ic="${escapeHtml(ic_code)}">
        <div class="chain-head">
          <span class="chain-name">${escapeHtml(g.ic_name)}</span>
          <span class="chain-tag">${escapeHtml(ic_code)}</span>
          <button class="btn-expand" data-ic="${escapeHtml(ic_code)}">展開全圖</button>
        </div>
        <div class="chain-self">
          ${g.items.map((m) =>
            `<span class="seg-pill seg-${segCls(m.segment)}">
              <b>${escapeHtml(m.segment)}</b> · ${escapeHtml(m.top_name)}${m.sub_name && m.sub_name !== m.top_name ? ' → ' + escapeHtml(m.sub_name) : ''}
            </span>`
          ).join('')}
        </div>
        <div class="chain-stream">
          ${streams.map((s) => renderStreamRow(s.segment, s.companies, selfSegs.has(s.segment) ? stockId : null, 6)).join('')}
        </div>
        <div class="chain-full hidden" id="chain-full-${escapeHtml(ic_code)}"></div>
      </div>
    `;
  }
  el.innerHTML = html;

  // 綁定展開按鈕
  el.querySelectorAll('.btn-expand').forEach((btn) => {
    btn.addEventListener('click', () => {
      expandChainFull(btn.dataset.ic, stockId);
      btn.textContent = btn.textContent === '展開全圖' ? '收起全圖' : '展開全圖';
    });
  });
}

// 分段名轉換為 CSS 類名：預設上/中/下游保留原色套；其他名稱以 hash 輪流使用 alt1/alt2/alt3
function segCls(label) {
  if (label === '上游') return 'up';
  if (label === '中游') return 'mid';
  if (label === '下游') return 'down';
  let h = 0;
  for (let i = 0; i < (label || '').length; i++) h = (h * 31 + label.charCodeAt(i)) >>> 0;
  return 'alt' + (h % 3 + 1);
}

function renderStreamRow(label, list, selfId, maxShow) {
  if (!list || list.length === 0) return '';
  const shown = list.slice(0, maxShow);
  const moreCount = list.length - shown.length;
  const cls = segCls(label);
  return `
    <div class="stream-row stream-${cls}">
      <span class="stream-label">${label}</span>
      <span class="stream-companies">
        ${shown.map((c) =>
          `<a class="co-link${c.stk_code === selfId ? ' is-self' : ''}" data-stkcode="${escapeHtml(c.stk_code)}" title="${escapeHtml(c.top_name + ' / ' + c.sub_name)}">${escapeHtml(c.stk_code)} ${escapeHtml(c.name)}</a>`
        ).join('')}
        ${moreCount > 0 ? `<span class="more">+${moreCount}</span>` : ''}
      </span>
    </div>
  `;
}

async function expandChainFull(ic_code, selfId) {
  const target = document.getElementById(`chain-full-${ic_code}`);
  if (!target) return;
  if (!target.classList.contains('hidden')) {
    target.classList.add('hidden');
    target.innerHTML = '';
    return;
  }
  target.classList.remove('hidden');
  target.innerHTML = `<div class="muted">載入中…</div>`;
  try {
    const r = await fetch(api(`/api/chain/${encodeURIComponent(ic_code)}`));
    const data = await r.json();
    target.innerHTML = renderFullChain(data, selfId);
  } catch (e) {
    target.innerHTML = `<div class="error">載入失敗</div>`;
  }
}

function renderFullChain(chain, selfId) {
  if (!chain || !chain.segments) return '<div class="muted">無資料</div>';
  // 彈性順序：優先上中下游，其餘分段按官方出現順序接在後面
  const preferred = ['上游', '中游', '下游'];
  const allSegs = Object.keys(chain.segments);
  const segOrder = [
    ...preferred.filter((s) => allSegs.includes(s)),
    ...allSegs.filter((s) => !preferred.includes(s)),
  ];
  let html = '<div class="full-chain">';
  for (const seg of segOrder) {
    const tops = chain.segments[seg] || [];
    if (tops.length === 0) continue;
    const cls = segCls(seg);
    html += `<div class="full-seg full-seg-${cls}"><div class="full-seg-title">${escapeHtml(seg)}</div>`;
    for (const top of tops) {
      html += `<div class="full-top"><div class="full-top-name">${escapeHtml(top.top_name)}</div>`;
      for (const sub of top.sub_chains || []) {
        const showName = sub.sub_name && sub.sub_name !== top.top_name;
        html += `<div class="full-sub">${showName ? `<div class="full-sub-name">${escapeHtml(sub.sub_name)} <span class="muted">· ${(sub.companies||[]).length} 家</span></div>` : ''}
          <div class="full-companies">
            ${(sub.companies||[]).map((c) =>
              `<a class="co-link${c.stk_code === selfId ? ' is-self' : ''}" data-stkcode="${escapeHtml(c.stk_code)}">${escapeHtml(c.stk_code)} ${escapeHtml(c.name)}</a>`
            ).join('')}
          </div></div>`;
      }
      html += `</div>`;
    }
    html += `</div>`;
  }
  html += '</div>';
  return html;
}

// ---------- financials ----------
function updateFinancials(d) {
  const el = document.getElementById("card-financials");
  if (!el) return;
  el.dataset.loading = "0";

  if (!d.found) {
    el.innerHTML = `
      <h3 class="section-title">獲利（TTM 滾動四季）</h3>
      <div class="muted">${escapeHtml(d.error || "查無此公司的財報資料。")}</div>
    `;
    return;
  }

  const eps = d.eps || {};
  const ni = d.net_income || {};
  const epsTtmTag = (eps.ttm_quarters || []).map((q) => `<span class="q">${escapeHtml(q)}</span>`).join("");
  const niTtmTag = (ni.ttm_quarters || []).map((q) => `<span class="q">${escapeHtml(q)}</span>`).join("");
  const asOf = d.as_of || "";

  el.innerHTML = `
    <h3 class="section-title">獲利 · 截至 ${escapeHtml(asOf)}（TTM 滾動四季）</h3>
    <div class="kv">
      <div>
        <dt>EPS（TTM）</dt>
        <dd class="num big">${eps.ttm != null ? fmtFloat(eps.ttm, 2) : "—"} <span class="unit">元</span></dd>
        <div class="tag-row">${epsTtmTag || '<span class="muted">資料不足 4 季</span>'}</div>
      </div>
      <div>
        <dt>最新單季 EPS</dt>
        <dd class="num">${eps.latest_quarter_value != null ? fmtFloat(eps.latest_quarter_value, 2) + " 元" : "—"}</dd>
        <div class="tag-row">${eps.latest_quarter_date ? `<span class="q">${escapeHtml(eps.latest_quarter_date)}</span>` : ""}</div>
      </div>
      <div>
        <dt>淨利（TTM）</dt>
        <dd class="num big">${fmtMoneyTW(ni.ttm)} <span class="unit">NTD</span></dd>
        <div class="tag-row">${niTtmTag || '<span class="muted">資料不足 4 季</span>'}</div>
      </div>
      <div>
        <dt>最新單季淨利</dt>
        <dd class="num">${fmtMoneyTW(ni.latest_quarter_value)}</dd>
        <div class="tag-row">${ni.latest_quarter_date ? `<span class="q">${escapeHtml(ni.latest_quarter_date)}</span>` : ""}</div>
      </div>
      <div>
        <dt>營業利潤率（TTM）</dt>
        <dd class="num big">${d.operating_margin_pct != null ? fmtFloat(d.operating_margin_pct, 2) + "%" : "—"}</dd>
      </div>
    </div>
  `;
}

// ---------- revenue ----------
function updateRevenue(d) {
  const el = document.getElementById("card-revenue");
  if (!el) return;
  el.dataset.loading = "0";

  if (!d.found) {
    el.innerHTML = `
      <h3 class="section-title">營收</h3>
      <div class="muted">${escapeHtml(d.error || "查無此公司的月營收資料。")}</div>
    `;
    return;
  }

  el.innerHTML = `
    <h3 class="section-title">營收</h3>
    <div class="kv">
      <div>
        <dt>最新月營收 (${escapeHtml(d.latest_month_label) || "—"})</dt>
        <dd class="num big">${fmtMoneyTW(d.latest_month_value)} <span class="unit">NTD</span></dd>
        <div class="tag-row"><span class="q">YoY ${fmtPct(d.latest_month_yoy_pct)}</span></div>
      </div>
      <div>
        <dt>近 12 月營收（TTM）</dt>
        <dd class="num big">${fmtMoneyTW(d.ttm_value)} <span class="unit">NTD</span></dd>
        <div class="tag-row"><span class="q">YoY ${fmtPct(d.ttm_yoy_pct)}</span></div>
      </div>
      <div>
        <dt>季財報合計營收（參照）</dt>
        <dd class="num">${fmtMoneyTW(d.ttm_from_financial_statements)}</dd>
      </div>
    </div>
  `;
}

// ---------- product-revenue ----------
function updateProductRevenue(d) {
  const el = document.getElementById("card-product-revenue");
  if (!el) return;
  el.dataset.loading = "0";

  // 期間標籤：民國年 + 西元年轉換
  const periodLabel = (() => {
    if (!d.year || !d.month) return "";
    const ad = Number(d.year) + 1911;
    return ` · 民國 ${d.year}/${d.month}（西元 ${ad}/${d.month}）`;
  })();

  // 連線/解析錯誤
  if (d.error) {
    el.innerHTML = `
      <h3 class="section-title">主要產品比重（公開資訊觀測站）</h3>
      <div class="muted">${escapeHtml(d.error)}</div>
    `;
    return;
  }

  // 採用 IFRSs 後自願申報，或無資料
  if (!d.found) {
    el.innerHTML = `
      <h3 class="section-title">主要產品比重（公開資訊觀測站）</h3>
      <div class="muted">${escapeHtml(d.notes || "該公司未於MOPS申報「各項產品業務營收統計表」。")}</div>
    `;
    return;
  }

  const items = d.items || [];
  // 按金額降序排序（MOPS 原順為序號）
  const sorted = items.slice().sort((a, b) => (b.amount || 0) - (a.amount || 0));

  // 請注意：不含銷貨退回，兩者加起來才是 total_revenue + sales_return。
  // 這裡 donut 以 (各項加總 + sales_return) 為 100%，能讓退回並不會被忽略。
  const itemsSum = sorted.reduce((s, it) => s + (it.amount || 0), 0);
  const salesReturn = d.sales_return || 0;
  const denom = itemsSum + salesReturn || 1;

  // 以計算後的百分比（統一分母）佈局圖表
  const slices = sorted.map((it, i) => ({
    rank: it.rank || "",
    name: it.name,
    amount: it.amount || 0,
    pct: ((it.amount || 0) / denom) * 100,
    color: PRODUCT_COLORS[i % PRODUCT_COLORS.length],
  }));
  if (salesReturn > 0) {
    slices.push({
      rank: "−",
      name: "銷貨退回及折讓",
      amount: salesReturn,
      pct: (salesReturn / denom) * 100,
      color: "var(--text-muted)",
      isReturn: true,
    });
  }

  const donutSvg = renderDonut(slices, fmtMoneyTW(d.total_revenue));
  const legend = slices.map((s, i) => `
    <div class="pr-legend-row${s.isReturn ? " is-return" : ""}" data-idx="${i}">
      <span class="pr-swatch" style="background:${s.color}"></span>
      <span class="pr-leg-name" title="${escapeHtml(s.name)}">
        <span class="pr-rank">${escapeHtml(s.rank)}</span> ${escapeHtml(s.name)}
      </span>
      <span class="pr-leg-amount num">${fmtMoneyTW(s.amount)}</span>
      <span class="pr-leg-pct num">${fmtFloat(s.pct, 2)}%</span>
    </div>
  `).join("");

  el.innerHTML = `
    <h3 class="section-title">主要產品比重${periodLabel}</h3>
    <div class="pr-flex">
      <div class="pr-donut-wrap">${donutSvg}</div>
      <div class="pr-legend">
        <div class="pr-legend-row pr-legend-head">
          <span></span>
          <span>產品 / 業務項目</span>
          <span class="pr-leg-amount">金額</span>
          <span class="pr-leg-pct">佔比</span>
        </div>
        ${legend || '<div class="muted">未解析到產品項目。</div>'}
      </div>
    </div>
    <div class="pr-summary">
      <div><span class="muted">合計業務營收淨額</span><b class="num">${fmtMoneyTW(d.total_revenue)}</b></div>
      ${d.sales_return != null ? `<div><span class="muted">減：銷貨退回及折讓</span><b class="num">${fmtMoneyTW(d.sales_return)}</b></div>` : ""}
      ${d.company_name ? `<div><span class="muted">申報公司名稱</span><b>${escapeHtml(d.company_name)}</b></div>` : ""}
    </div>
    <div class="muted" style="font-size:12px;margin-top:8px">資料為 MOPS 上該公司最近一次「各項產品業務營收統計表」申報，原表金額單位為仟元，此處已轉換為元。Donut 以「各項產品 + 銷貨退回及折讓」為 100%，金額加總等於實際業務收入。</div>
  `;

  // hover 高亮聯動：legend «→» slice
  const svg = el.querySelector("svg.pr-donut");
  const rows = el.querySelectorAll(".pr-legend-row[data-idx]");
  rows.forEach((row) => {
    const idx = row.dataset.idx;
    row.addEventListener("mouseenter", () => highlightSlice(svg, idx, true));
    row.addEventListener("mouseleave", () => highlightSlice(svg, idx, false));
  });
  if (svg) {
    svg.querySelectorAll("path[data-idx]").forEach((p) => {
      const idx = p.dataset.idx;
      p.addEventListener("mouseenter", () => {
        highlightSlice(svg, idx, true);
        const row = el.querySelector(`.pr-legend-row[data-idx="${idx}"]`);
        if (row) row.classList.add("is-hover");
      });
      p.addEventListener("mouseleave", () => {
        highlightSlice(svg, idx, false);
        const row = el.querySelector(`.pr-legend-row[data-idx="${idx}"]`);
        if (row) row.classList.remove("is-hover");
      });
    });
  }
}

// 12 色調盤（主色 + 調和色）
const PRODUCT_COLORS = [
  "#1853d6", "#0d8348", "#d97706", "#9333ea",
  "#dc2626", "#0891b2", "#65a30d", "#ea580c",
  "#7c3aed", "#0284c7", "#be185d", "#4d7c0f",
];

// 純 SVG donut chart。slices: [{name, amount, pct, color, isReturn}]
function renderDonut(slices, centerLabel) {
  const size = 220;
  const cx = size / 2, cy = size / 2;
  const rOuter = 95;
  const rInner = 60;
  // start 從頂端（-90°）
  let angle = -Math.PI / 2;
  const totalPct = slices.reduce((s, x) => s + x.pct, 0) || 1;
  const paths = slices.map((s, i) => {
    const sweep = (s.pct / totalPct) * Math.PI * 2;
    const a0 = angle;
    const a1 = angle + sweep;
    angle = a1;
    // 只有一個 slice 時特別處理（畫成全環）
    if (sweep >= Math.PI * 2 - 1e-6) {
      return `<path data-idx="${i}" class="pr-slice" fill="${s.color}" d="
        M ${cx + rOuter} ${cy}
        A ${rOuter} ${rOuter} 0 1 1 ${cx - rOuter} ${cy}
        A ${rOuter} ${rOuter} 0 1 1 ${cx + rOuter} ${cy}
        M ${cx + rInner} ${cy}
        A ${rInner} ${rInner} 0 1 0 ${cx - rInner} ${cy}
        A ${rInner} ${rInner} 0 1 0 ${cx + rInner} ${cy} Z" fill-rule="evenodd">
        <title>${escapeHtml(s.name)} · ${fmtFloat(s.pct,2)}%</title>
      </path>`;
    }
    const largeArc = sweep > Math.PI ? 1 : 0;
    const x0o = cx + rOuter * Math.cos(a0), y0o = cy + rOuter * Math.sin(a0);
    const x1o = cx + rOuter * Math.cos(a1), y1o = cy + rOuter * Math.sin(a1);
    const x0i = cx + rInner * Math.cos(a1), y0i = cy + rInner * Math.sin(a1);
    const x1i = cx + rInner * Math.cos(a0), y1i = cy + rInner * Math.sin(a0);
    const d = `M ${x0o} ${y0o} A ${rOuter} ${rOuter} 0 ${largeArc} 1 ${x1o} ${y1o} L ${x0i} ${y0i} A ${rInner} ${rInner} 0 ${largeArc} 0 ${x1i} ${y1i} Z`;
    return `<path data-idx="${i}" class="pr-slice" fill="${s.color}" d="${d}"><title>${escapeHtml(s.name)} · ${fmtFloat(s.pct,2)}%</title></path>`;
  }).join("");

  return `
    <svg class="pr-donut" viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" role="img" aria-label="主要產品比重">
      ${paths}
      <text x="${cx}" y="${cy - 6}" text-anchor="middle" class="pr-donut-center-label">業務收入淨額</text>
      <text x="${cx}" y="${cy + 14}" text-anchor="middle" class="pr-donut-center-value">${escapeHtml(centerLabel)}</text>
    </svg>
  `;
}

function highlightSlice(svg, idx, on) {
  if (!svg) return;
  svg.querySelectorAll("path[data-idx]").forEach((p) => {
    if (p.dataset.idx === idx) {
      p.classList.toggle("is-hover", on);
    } else {
      p.classList.toggle("is-dim", on);
    }
  });
}

// ---------- dividend ----------
function updateDividend(d) {
  const el = document.getElementById("card-dividend");
  if (!el) return;
  el.dataset.loading = "0";

  if (!d.found) {
    el.innerHTML = `
      <h3 class="section-title">股利股息</h3>
      <div class="muted">${escapeHtml(d.error || "查無此公司的股利資料。")}</div>
    `;
    return;
  }

  const dv = d.dividend;
  const asOf = d.as_of || "";

  if (!dv) {
    el.innerHTML = `
      <h3 class="section-title">股利股息</h3>
      <div class="muted">截至 ${escapeHtml(asOf)} 無已公告之股利紀錄。</div>
    `;
    return;
  }

  el.innerHTML = `
    <h3 class="section-title">股利股息（截至 ${escapeHtml(asOf)} 的最後一次發放）</h3>
    <div class="kv">
      <div><dt>所屬期間</dt><dd>${escapeHtml(dv.year) || "—"}</dd></div>
      <div><dt>現金股利</dt><dd class="num big">${fmtFloat(dv.cash_dividend, 4)} <span class="unit">元/股</span></dd></div>
      <div><dt>股票股利</dt><dd class="num">${fmtFloat(dv.stock_dividend, 4)} 元/股</dd></div>
      <div><dt>除息交易日</dt><dd class="num">${escapeHtml(dv.cash_ex_dividend_date) || "—"}</dd></div>
      <div><dt>現金發放日</dt><dd class="num">${escapeHtml(dv.cash_payment_date) || "—"}</dd></div>
      <div><dt>除權交易日</dt><dd class="num">${escapeHtml(dv.stock_ex_dividend_date) || "—"}</dd></div>
      <div><dt>公告日</dt><dd class="num">${escapeHtml(dv.announcement_date) || "—"}</dd></div>
    </div>
  `;
}

// ---------- news ----------
function updateNews(d) {
  const el = document.getElementById("card-news");
  if (!el) return;
  el.dataset.loading = "0";
  if (!d.found) {
    el.innerHTML = `<h3 class="section-title">個股新聞（FinMind）</h3><div class="muted">指定日期沒有新聞。</div>`;
    return;
  }
  const items = (d.items || []).slice(0, 8).map((item) => `
    <li><a href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>
      <span class="muted">${escapeHtml(item.source)} · ${escapeHtml(item.date)}</span></li>
  `).join("");
  el.innerHTML = `
    <h3 class="section-title">個股新聞 · ${escapeHtml(d.data_date)}</h3>
    <div class="muted">只顯示指定日期的新聞，不做日期回溯。</div>
    <ul class="news-list">${items || '<li class="muted">沒有新聞。</li>'}</ul>
  `;
}

// ---------- 子公司連結點擊（事件委派）----------
resultEl.addEventListener('click', (e) => {
  const a = e.target.closest('.co-link');
  if (!a) return;
  e.preventDefault();
  const code = a.dataset.stkcode;
  if (!code) return;
  kw.value = code;
  suggestEl.innerHTML = '';
  form.requestSubmit();
});

// =====================================================================
// 三大法人買賣超（單日）查詢面板
// =====================================================================
(function initInstitutional() {
  const instForm = document.getElementById("instForm");
  const instStk = document.getElementById("instStk");
  const instDate = document.getElementById("instDate");
  const instResult = document.getElementById("instResult");
  if (!instForm || !instStk || !instDate || !instResult) return;

  // 預設日期：今天（同 asof）
  const today = new Date();
  const y = today.getFullYear();
  const m = String(today.getMonth() + 1).padStart(2, "0");
  const d = String(today.getDate()).padStart(2, "0");
  instDate.value = `${y}-${m}-${d}`;

  function fmtShares(n) {
    if (n === null || n === undefined) return "—";
    const num = Number(n);
    if (!Number.isFinite(num)) return "—";
    const s = Math.abs(num).toLocaleString("en-US");
    return num < 0 ? `-${s}` : num > 0 ? `+${s}` : s;
  }
  function signClass(n) {
    if (n === null || n === undefined) return "";
    const num = Number(n);
    if (!Number.isFinite(num) || num === 0) return "";
    return num > 0 ? "pos" : "neg";
  }
  function row(k, v) {
    const cls = signClass(v);
    return `<div class="inst-row"><span class="k">${escapeHtml(k)}</span>` +
      `<span class="v ${cls}">${escapeHtml(fmtShares(v))}</span></div>`;
  }
  function totalRow(k, v) {
    const cls = signClass(v);
    return `<div class="inst-row total"><span class="k">${escapeHtml(k)}</span>` +
      `<span class="v ${cls}">${escapeHtml(fmtShares(v))}</span></div>`;
  }

  function renderInst(data) {
    if (!data) {
      instResult.innerHTML = `<div class="inst-empty">查無資料。</div>`;
      return;
    }
    if (!data.found) {
      instResult.innerHTML =
        `<div class="inst-card"><div class="inst-empty">` +
        `找不到股票代號 <b>${escapeHtml(data.stk_code)}</b>。` +
        `請確認代號是否正確（僅支援 TWSE / TPEx 已上市/上櫃公司）。</div></div>`;
      return;
    }
    const r = data.row;
    if (!r) {
      instResult.innerHTML =
        `<div class="inst-card"><div class="head">` +
        `<span class="code">${escapeHtml(data.stk_code)}</span>` +
        `<span class="meta">${escapeHtml(data.market || "")} · ${escapeHtml(data.trade_date)}</span>` +
        `</div><div class="inst-empty">當日無三大法人資料（非交易日、當日尚未收盤、或上游暫時無回應）。</div>` +
        (data.source ? `<div class="inst-source">資料來源：${escapeHtml(data.source)}</div>` : "") +
        `</div>`;
      return;
    }
    instResult.innerHTML =
      `<div class="inst-card">
        <div class="head">
          <span class="name">${escapeHtml(r.stock_name || "")}</span>
          <span class="code">${escapeHtml(r.stk_code)}</span>
          <span class="meta">${escapeHtml(data.market || "")} · ${escapeHtml(r.trade_date)}</span>
        </div>
        <div class="inst-grid">
          ${row("外陸資買賣超（不含外資自營商）", r.foreign_investors_net_buy_sell)}
          ${row("外資自營商買賣超", r.foreign_dealers_net_buy_sell)}
          ${row("投信買賣超", r.investment_trust_net_buy_sell)}
          ${row("自營商合計", r.dealers_net_buy_sell)}
          ${row("自營商 · 自行買賣", r.dealers_proprietary_net_buy_sell)}
          ${row("自營商 · 避險", r.dealers_hedge_net_buy_sell)}
        </div>
        ${totalRow("三大法人買賣超合計（上游 payload 提供）", r.total_institutional_net_buy_sell)}
        ${data.source ? `<div class="inst-source">資料來源：${escapeHtml(data.source)}</div>` : ""}
      </div>`;
  }

  async function runInst() {
    const stk = instStk.value.trim();
    const date = instDate.value.trim();
    if (!stk || !date) return;
    const btn = instForm.querySelector("button");
    btn.disabled = true;
    instResult.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const r = await fetch(api(
        `/api/institutional-net-buy-sell?stk_code=${encodeURIComponent(stk)}` +
        `&date=${encodeURIComponent(date)}`
      ));
      if (!r.ok) {
        const detail = await r.text();
        let msg = detail;
        try { msg = JSON.parse(detail).detail || detail; } catch (_) {}
        instResult.innerHTML =
          `<div class="inst-card"><div class="inst-empty">錯誤：${escapeHtml(String(msg))}</div></div>`;
        return;
      }
      renderInst(await r.json());
    } catch (e) {
      instResult.innerHTML =
        `<div class="inst-card"><div class="inst-empty">請求失敗：${escapeHtml(String(e))}</div></div>`;
    } finally {
      btn.disabled = false;
    }
  }

  instForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runInst();
  });
})();

// ============================================================================
// MOPS 季度財務分析（as_of → 最近完整季度）
// ============================================================================
(function initQuarterlyFinancials() {
  const form = document.getElementById("qfForm");
  const stock = document.getElementById("qfStk");
  const asOf = document.getElementById("qfDate");
  const result = document.getElementById("qfResult");
  if (!form || !stock || !asOf || !result) return;

  asOf.value = new Date().toISOString().slice(0, 10);

  function value(n, digits = 2) {
    return n == null || !Number.isFinite(Number(n)) ? "—" : Number(n).toLocaleString("en-US", { maximumFractionDigits: digits });
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = stock.value.trim();
    if (!id || !asOf.value) return;
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="mv-card"><div class="mv-empty">查詢中…</div></div>`;
    try {
      const response = await fetch(api(`/api/company/${encodeURIComponent(id)}/quarterly-financials?as_of=${encodeURIComponent(asOf.value)}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        result.innerHTML = `<div class="mv-card"><div class="mv-empty">錯誤：${escapeHtml(body.detail || `HTTP ${response.status}`)}</div></div>`;
        return;
      }
      const d = body.data || {};
      const fallback = body.data_date && body.data_date !== body.as_of;
      result.innerHTML = `
        <div class="mv-card">
          <div class="mv-header"><div class="mv-title">${escapeHtml(body.company_name || body.stock_id)} · ${escapeHtml(body.market || "")}</div><div class="mv-date">Q${escapeHtml(body.quarter)} ${escapeHtml(String(body.fiscal_year))}</div></div>
          ${fallback ? `<div class="fo-notice">基準日 ${escapeHtml(body.as_of)} 沒有新的完整季度，已回溯至實際資料日 ${escapeHtml(body.data_date)}。</div>` : `<div class="mv-method">實際資料日：${escapeHtml(body.data_date || "—")}</div>`}
          <div class="mv-metrics">
            <div class="mv-metric"><div class="mv-label">營收（百萬元）</div><div class="mv-value">${value(d.revenue_millions)}</div></div>
            <div class="mv-metric"><div class="mv-label">毛利率</div><div class="mv-value">${value(d.gross_margin_pct)}%</div></div>
            <div class="mv-metric"><div class="mv-label">營業利益率</div><div class="mv-value">${value(d.operating_margin_pct)}%</div></div>
            <div class="mv-metric"><div class="mv-label">稅後純益率</div><div class="mv-value">${value(d.net_margin_pct)}%</div></div>
            <div class="mv-metric"><div class="mv-label">基本 EPS</div><div class="mv-value">${value(d.eps)} 元</div></div>
          </div>
          <div class="mv-source">資料來源：${escapeHtml(body.source || "MOPS")}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = `<div class="mv-card"><div class="mv-empty">請求失敗：${escapeHtml(error.message)}</div></div>`;
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 外資及陸資持股（單日 as_of，非交易日往前回溯）
// ============================================================================
(function initForeignOwnership() {
  const foForm = document.getElementById("foForm");
  const foStk = document.getElementById("foStk");
  const foDate = document.getElementById("foDate");
  const foResult = document.getElementById("foResult");
  if (!foForm || !foStk || !foDate || !foResult) return;

  const today = new Date();
  foDate.value = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;

  function num(value, digits = 0) {
    if (value == null || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-US", { maximumFractionDigits: digits });
  }

  function render(data) {
    if (!data.found || !data.row) {
      foResult.innerHTML = `<div class="inst-card"><div class="inst-empty">${escapeHtml(data.stock_id)} 在 ${escapeHtml(data.as_of)} 以前沒有可取得的外資持股資料。</div></div>`;
      return;
    }
    const r = data.row;
    const fallback = data.data_date !== data.as_of;
    foResult.innerHTML = `
      <div class="inst-card">
        <div class="head">
          <span class="name">${escapeHtml(r.stock_name || "")}</span>
          <span class="code">${escapeHtml(r.stock_id)}</span>
          <span class="meta">基準日 ${escapeHtml(data.as_of)} · 實際資料日 ${escapeHtml(data.data_date || r.trade_date)}</span>
        </div>
        ${fallback ? `<div class="fo-notice">基準日沒有交易資料，已回溯至 ${escapeHtml(data.data_date || r.trade_date)}。</div>` : ""}
        <div class="inst-grid">
          <div class="inst-row"><span class="k">外資及陸資持有股數</span><span class="v">${num(r.foreign_investment_shares)}</span></div>
          <div class="inst-row"><span class="k">外資及陸資持股比率</span><span class="v">${num(r.foreign_investment_ratio_pct, 2)}%</span></div>
          <div class="inst-row"><span class="k">發行股數</span><span class="v">${num(r.issued_shares)}</span></div>
          <div class="inst-row"><span class="k">尚可投資股數</span><span class="v">${num(r.foreign_investment_available_shares)}</span></div>
          <div class="inst-row"><span class="k">尚可投資比率</span><span class="v">${num(r.foreign_investment_available_ratio_pct, 2)}%</span></div>
          <div class="inst-row"><span class="k">外資投資上限比率</span><span class="v">${num(r.foreign_investment_limit_ratio_pct, 2)}%</span></div>
        </div>
        <div class="inst-source">資料來源：${escapeHtml(data.source || "TWSE MI_QFIIS")}</div>
      </div>`;
  }

  foForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const stockId = foStk.value.trim();
    const asOf = foDate.value;
    if (!stockId || !asOf) return;
    const button = foForm.querySelector("button");
    button.disabled = true;
    foResult.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const response = await fetch(api(`/api/company/${encodeURIComponent(stockId)}/foreign-ownership?as_of=${encodeURIComponent(asOf)}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        foResult.innerHTML = `<div class="inst-card"><div class="inst-empty">錯誤：${escapeHtml(body.detail || `HTTP ${response.status}`)}</div></div>`;
        return;
      }
      render(body);
    } catch (error) {
      foResult.innerHTML = `<div class="inst-card"><div class="inst-empty">請求失敗：${escapeHtml(error.message)}</div></div>`;
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// TWSE SBL 借券歷史還券明細
// ============================================================================
(function initSblHistory() {
  const form = document.getElementById("sblForm");
  const stock = document.getElementById("sblStk");
  const asOf = document.getElementById("sblDate");
  const result = document.getElementById("sblResult");
  if (!form || !stock || !asOf || !result) return;

  asOf.value = new Date().toISOString().slice(0, 10);

  function number(value, digits = 2) {
    if (value == null || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-US", { maximumFractionDigits: digits });
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = stock.value.trim();
    if (!id || !asOf.value) return;
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const response = await fetch(api(`/api/company/${encodeURIComponent(id)}/sbl-history?as_of=${encodeURIComponent(asOf.value)}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        result.innerHTML = `<div class="inst-card"><div class="inst-empty">錯誤：${escapeHtml(body.detail || `HTTP ${response.status}`)}</div></div>`;
        return;
      }
      const fallback = body.data_date !== body.as_of;
      const rows = (body.records || []).map((record) => `
        <tr><td>${escapeHtml(record.transaction_date || "—")}</td><td>${escapeHtml(record.transaction_type)}</td><td class="num">${number(record.quantity_lots, 0)}</td><td class="num">${number(record.fee_rate_pct)}%</td><td class="num">${number(record.completion_close_price)}</td><td>${escapeHtml(record.lending_days == null ? "—" : record.lending_days)}</td></tr>
      `).join("");
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.records?.[0]?.stock_name || body.stock_id)}</span><span class="code">${escapeHtml(body.stock_id)}</span><span class="meta">實際資料日 ${escapeHtml(body.data_date || "—")}</span></div>
          ${fallback ? `<div class="fo-notice">基準日 ${escapeHtml(body.as_of)} 沒有最近事件，已回溯至 ${escapeHtml(body.data_date)}。</div>` : ""}
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>借券成交日</th><th>交易方式</th><th>數量（張）</th><th>費率</th><th>還券日收盤價</th><th>借券天數</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：${escapeHtml(body.source || "TWSE SBL t13sa870")}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = `<div class="inst-card"><div class="inst-empty">請求失敗：${escapeHtml(error.message)}</div></div>`;
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 個股重大訊息：MOPS 官方版（/material-information）與歐噴歷史庫（/material-information/openfun）
// ============================================================================
["materialInfo", "openfunInfo"].forEach(function initMaterialInfo(prefix) {
  const path = prefix === "openfunInfo" ? "material-information/openfun" : "material-information";
  const form = document.getElementById(`${prefix}Form`);
  const stk = document.getElementById(`${prefix}Stk`);
  const day = document.getElementById(`${prefix}Date`);
  const result = document.getElementById(`${prefix}Result`);
  if (!form || !stk || !day || !result) return;

  const SESSIONS = { before_open: "開盤前", trading_hours: "盤中", after_close: "收盤後" };
  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const code = stk.value.trim();
    if (!code || !day.value) return;
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const response = await fetch(api(`/api/company/${encodeURIComponent(code)}/${path}?as_of=${encodeURIComponent(day.value)}`));
      const body = await response.json().catch(() => ({}));
      if (response.status === 404) {
        const gap = String(body.detail || "").includes("may be missing");
        result.innerHTML = message(gap ? `歐噴沒有 ${code} 在 ${day.value} 的重大訊息，但這天有漏抓的時段，請改查官方版。`
          : prefix === "openfunInfo" ? `歐噴沒有收錄 ${code} 在 ${day.value} 的重大訊息。` : `${code} 在 ${day.value} 沒有發布重大訊息。`);
        return;
      }
      if (!response.ok) {
        const detail = typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
        result.innerHTML = message(`錯誤：${detail}`);
        return;
      }
      const rows = body.items.map((item) => `
        <tr>
          <td>${escapeHtml(item.spoke_time || "—")}<br />${escapeHtml(SESSIONS[item.session] || "")}</td>
          <td><details><summary>${escapeHtml(item.subject)}</summary><pre style="white-space:pre-wrap">${escapeHtml(item.description ?? "歐噴沒有這則公告的全文，請改查官方版。")}</pre></details></td>
          <td>${item.clause == null ? "—" : `第 ${escapeHtml(String(item.clause))} 款`}</td>
          <td>${escapeHtml(item.event_date || "—")}</td>
          <td>${escapeHtml(item.correction_type || "")}</td>
        </tr>`).join("");
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.items[0].company_name)}</span><span class="code">${escapeHtml(body.stock_id)}</span><span class="meta">${escapeHtml(body.as_of)} 發布 ${body.count} 則</span></div>
          ${body.is_complete === false ? `<div class="fo-notice">今天還沒結束，之後可能還有新公告。</div>` : ""}
          ${(body.coverage_gaps || []).map((gap) => `<div class="fo-notice">歐噴這天 ${escapeHtml(gap.from)}–${escapeHtml(gap.to)} ${body.coverage_status === "gap_confirmed" ? "有" : "可能有"}漏抓的公告。</div>`).join("")}
          ${body.scope ? `<div class="fo-notice">${escapeHtml(body.scope)}。</div>` : ""}
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>發言時間</th><th>主旨（點開看全文）</th><th>符合條款</th><th>事實發生日</th><th>更正／補充</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：${escapeHtml(body.source)}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
});

// ============================================================================
// 公司登記歷史（GET /api/company/{stock_id}/registration/versions）
// ============================================================================
(function initRegistration() {
  const form = document.getElementById("registrationForm");
  const stk = document.getElementById("registrationStk");
  const result = document.getElementById("registrationResult");
  if (!form || !stk || !result) return;

  const FIELDS = {
    company_name: "名稱", status: "登記現況", authorized_capital: "資本總額", paid_in_capital: "實收資本額", address: "地址",
    registry_office: "登記機關", setup_date: "設立日期", business_item_codes: "所營事業", board: "董監事席次或持股",
    representative: "代表人", board_members: "董監事成員",
  };
  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const code = stk.value.trim();
    if (!code) return;
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const response = await fetch(api(`/api/company/${encodeURIComponent(code)}/registration/versions`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        result.innerHTML = message(response.status === 404 ? `${code} 不在現在的上市櫃名單。`
          : `錯誤：${typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`}`);
        return;
      }
      if (!body.found) {
        result.innerHTML = message(`${code} 在台灣沒有公司登記（多數 -KY 公司與存託憑證都沒有）。`);
        return;
      }
      const rows = [...body.versions].reverse().map((item) => `
        <tr>
          <td>${escapeHtml(item.available_date || "—")}</td>
          <td>${escapeHtml(item.approval_date || "—")}</td>
          <td>${escapeHtml(item.is_first ? "最早的版本" : item.changed_fields.map((f) => FIELDS[f]).filter(Boolean).join("、") || "只有核准日期")}</td>
          <td>${escapeHtml(item.company_name)}</td>
          <td>${item.paid_in_capital == null ? "—" : escapeHtml(item.paid_in_capital.toLocaleString())}</td>
          <td>${escapeHtml(item.address || "—")}</td>
        </tr>`).join("");
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.versions[body.count - 1].company_name)}</span><span class="code">${escapeHtml(body.stock_id)}</span><span class="meta">統一編號 ${escapeHtml(body.tax_id)}，共 ${body.count} 個版本</span></div>
          <div class="fo-notice">回測請用「可得日」。核准日當天外界還不知道。</div>
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>可得日</th><th>核准日</th><th>變更內容</th><th>公司名稱</th><th>實收資本額（元）</th><th>登記地址</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：${escapeHtml(body.source)}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 美國 HS4 品項貿易（GET /api/us-trade/hs4/{hs4}）
// ============================================================================
(function initUsTrade() {
  const form = document.getElementById("usTradeForm");
  const flow = document.getElementById("usTradeFlow");
  const hs4 = document.getElementById("usTradeHs4");
  const day = document.getElementById("usTradeDate");
  const result = document.getElementById("usTradeResult");
  if (!form || !flow || !hs4 || !day || !result) return;

  const BASIS = { official_release: "官方公布日", obtained: "本系統取得日" };
  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;
  const millions = (value) => value == null ? "—" : (value / 1e6).toLocaleString("en-US", { maximumFractionDigits: 1 });
  const percent = (value) => value == null ? "—" : `${value.toFixed(2)}%`;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!day.value) return;
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const start = `${Number(day.value.slice(0, 4)) - 2}${day.value.slice(4, 7)}-01`;
      const query = new URLSearchParams({ flow: flow.value, as_of: day.value, start });
      const response = await fetch(api(`/api/us-trade/hs4/${encodeURIComponent(hs4.value)}?${query}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
        result.innerHTML = message(`錯誤：${detail}`);
        return;
      }
      const rows = body.items.slice().reverse().map((item) => `
        <tr>
          <td>${escapeHtml(item.data_month.slice(0, 7))}</td>
          <td>${millions(item.taiwan_value_usd)}</td>
          <td>${millions(item.all_countries_value_usd)}</td>
          <td>${percent(item.taiwan_share_pct)}</td>
          <td>${escapeHtml(item.available_date)}（${escapeHtml(BASIS[item.available_basis] || item.available_basis)}）</td>
          <td>${item.is_revised_history ? `含 ${escapeHtml(item.vintage_date)} 的修正` : "否"}</td>
        </tr>`).join("");
      const notice = body.source_errors.length ? `<div class="fo-notice">檢查新月份失敗，以下是已保存的資料：${escapeHtml(body.source_errors[0])}</div>` : "";
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.hs4_name)}</span><span class="code">HS ${escapeHtml(body.hs4)}</span><span class="meta">查詢日 ${escapeHtml(body.as_of)}，最新資料月份 ${escapeHtml(body.data_month.slice(0, 7))}，台灣占比 ${percent(body.taiwan_share_pct)}</span></div>
          ${notice}
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>月份</th><th>台灣（百萬美元）</th><th>全部國家（百萬美元）</th><th>台灣占比</th><th>可得日</th><th>值含事後修正</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：${escapeHtml(body.source)}。${escapeHtml(body.notice)}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 美國公司財報（GET /api/sec/companies/{company}/financials）
// ============================================================================
(function initSec() {
  const form = document.getElementById("secForm");
  const company = document.getElementById("secCompany");
  const metric = document.getElementById("secMetric");
  const day = document.getElementById("secDate");
  const result = document.getElementById("secResult");
  if (!form || !company || !metric || !day || !result) return;

  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;
  const amount = (item) => item.unit.includes("/")
    ? `${item.value} ${item.unit}`
    : `${(item.value / 1e6).toLocaleString("en-US", { maximumFractionDigits: 1 })} 百萬 ${item.unit}`;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const query = new URLSearchParams({ as_of: day.value, metric: metric.value });
      for (const type of ["quarter", "annual", "instant"]) query.append("period_type", type);
      const response = await fetch(api(`/api/sec/companies/${encodeURIComponent(company.value.trim())}/financials?${query}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        result.innerHTML = message(`錯誤：${typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`}`);
        return;
      }
      const rows = body.items.slice(0, 16).map((item) => `
        <tr>
          <td>${escapeHtml(item.period_start || "")}${item.period_start ? " ～ " : ""}${escapeHtml(item.period_end)}${item.period_type === "annual" ? "（全年）" : ""}</td>
          <td>${escapeHtml(item.calendar_period || "")}</td>
          <td>${escapeHtml(amount(item))}${item.is_derived ? `（推算：${escapeHtml(item.derivation)}）` : ""}${item.scale_suspect ? "（單位可能有誤）" : ""}</td>
          <td>${escapeHtml(item.available_at.replace("T", " "))}</td>
          <td>${escapeHtml(item.form)}</td>
          <td>${escapeHtml(item.concept)}</td>
        </tr>`).join("");
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.company.name)}</span><span class="code">CIK ${escapeHtml(String(body.company.cik))}</span><span class="meta">查詢日 ${escapeHtml(body.as_of)}，會計年度結束 ${escapeHtml(body.company.fiscal_year_end || "")}（現值）</span></div>
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>期間</th><th>約當曆季</th><th>數值</th><th>台灣可得時間</th><th>表格</th><th>XBRL 科目</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：${escapeHtml(body.company.source)}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 美國公司申報裡的台灣公司（GET /api/sec/tw-mentions）
// ============================================================================
(function initSecTw() {
  const form = document.getElementById("secTwForm");
  const stock = document.getElementById("secTwStock");
  const relation = document.getElementById("secTwRelation");
  const day = document.getElementById("secTwDate");
  const result = document.getElementById("secTwResult");
  if (!form || !stock || !relation || !day || !result) return;

  const RELATIONS = { supplier: "供應商", customer: "客戶", competitor: "競爭者", joint_venture: "合資" };
  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const query = new URLSearchParams({ stock_id: stock.value.trim(), as_of: day.value, limit: "50" });
      if (relation.value) query.append("relation", relation.value);
      const response = await fetch(api(`/api/sec/tw-mentions?${query}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        result.innerHTML = message(`錯誤：${typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`}`);
        return;
      }
      if (!body.items.length) {
        result.innerHTML = message("已搜尋的申報沒有提到這家公司，或這家公司沒有可搜尋的英文名稱（見 /api/sec/tw-aliases）。");
        return;
      }
      const rows = body.items.map((item) => `
        <tr>
          <td>${escapeHtml(item.available_at.replace("T", " "))}</td>
          <td>${escapeHtml(item.ticker || String(item.cik))}</td>
          <td><a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.form)}${item.document_type === item.form ? "" : ` ${escapeHtml(item.document_type)}`}</a></td>
          <td>${escapeHtml(RELATIONS[item.relation] || "未分類")}</td>
          <td>${escapeHtml(item.evidence)}</td>
          <td>第 ${escapeHtml(String(item.paragraph_number))}／${escapeHtml(String(item.paragraph_count))} 段${item.section ? `，Item ${escapeHtml(item.section)}` : ""}</td>
        </tr>`).join("");
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.items[0].company_name || "")}</span><span class="code">${escapeHtml(body.items[0].stock_id)}</span><span class="meta">共 ${escapeHtml(String(body.total))} 句，顯示最新 ${escapeHtml(String(body.items.length))} 句</span></div>
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>台灣可得時間</th><th>申報公司</th><th>文件</th><th>關係</th><th>證據句</th><th>位置</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：${escapeHtml(body.source)}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 美股個股新聞（GET /api/us-news/finnhub/companies/{symbol}）
// ============================================================================
(function initFinnhub() {
  const form = document.getElementById("finnhubForm");
  const symbol = document.getElementById("finnhubSymbol");
  const mention = document.getElementById("finnhubMention");
  const day = document.getElementById("finnhubDate");
  const result = document.getElementById("finnhubResult");
  if (!form || !symbol || !mention || !day || !result) return;

  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;
  const places = { headline: "標題", summary: "摘要", none: "未提到" };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const query = new URLSearchParams({ as_of: day.value });
      if (mention.value) query.set("mention", mention.value);
      const response = await fetch(api(`/api/us-news/finnhub/companies/${encodeURIComponent(symbol.value.trim())}?${query}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        result.innerHTML = message(`錯誤：${typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`}`);
        return;
      }
      const title = (item) => /^https:\/\//.test(item.url)
        ? `<a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.headline)}</a>`
        : escapeHtml(item.headline);
      const rows = body.items.map((item) => `
        <tr>
          <td>${escapeHtml(item.available_at.slice(11, 16))}${item.available_basis === "obtained" ? "（改寫）" : ""}</td>
          <td>${title(item)}</td>
          <td>${escapeHtml(item.medium)}</td>
          <td>${escapeHtml(places[item.mention] || "")}</td>
        </tr>`).join("");
      const warnings = [body.is_cut_off ? "當天超過上游上限，較早的新聞拿不到" : "", body.is_settled ? "" : "下載較早，可能還有新聞沒收錄"].filter(Boolean);
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.symbol)}</span><span class="meta">${escapeHtml(body.as_of)}，顯示 ${body.count}／${body.total} 則${warnings.length ? `；${escapeHtml(warnings.join("；"))}` : ""}</span></div>
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>可得時間</th><th>標題</th><th>媒體</th><th>公司名稱出現在</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：Finnhub，限個人使用，不得散布</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 美股日線與估值（GET /api/us-stock/companies/{symbol}/prices、/valuation）
// ============================================================================
(function initUsStock() {
  const form = document.getElementById("usStockForm");
  const symbol = document.getElementById("usStockSymbol");
  const day = document.getElementById("usStockDate");
  const result = document.getElementById("usStockResult");
  if (!form || !symbol || !day || !result) return;

  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;
  const kinds = { share_split: "分割", stock_dividend: "股票股利", spin_off: "分拆", recapitalization: "資本重整", different_security: "換成另一種證券", unclassified: "未分類事件", special_dividend: "特別股利", doubtful_dividend: "股利可疑", corrected_dividend: "更正的股利" };
  const returnNotes = { value_missing: "分拆價值不明，當天報酬不可用", dividend_doubtful: "上游股利可疑，當天報酬不可用", unclassified: "當天報酬不可用" };
  const read = async (part, query) => {
    const response = await fetch(api(`/api/us-stock/companies/${encodeURIComponent(symbol.value.trim())}/${part}?${query}`));
    const body = await response.json().catch(() => ({}));
    return { ok: response.ok, status: response.status, body, error: typeof body.detail === "string" ? body.detail : `HTTP ${response.status}` };
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const query = new URLSearchParams({ as_of: day.value });
      const [prices, valuation] = await Promise.all([read("prices", `${query}&days=10`), read("valuation", query)]);
      if (!prices.ok) {
        result.innerHTML = message(`錯誤：${prices.error}`);
        return;
      }
      const body = prices.body;
      const event_ = (item) => [
        item.dividend ? `${item.event_kind === "spin_off" ? "分拆價值" : "股利"} ${fmtFloat(item.dividend, 4)}` : "",
        item.event_kind && !item.split_ratio && !item.dividend ? kinds[item.event_kind] : "",
        returnNotes[item.return_status] || "",
        item.split_ratio ? `${kinds[item.event_kind] || "調整"} ${fmtFloat(item.split_ratio, 4)}` : "",
      ].filter(Boolean).join("；");
      const rows = body.items.map((item) => `
        <tr>
          <td>${escapeHtml(item.trade_date)}</td>
          <td>${fmtFloat(item.open)}</td><td>${fmtFloat(item.high)}</td><td>${fmtFloat(item.low)}</td><td><b>${fmtFloat(item.close)}</b></td>
          <td>${fmtInt(item.volume)}</td>
          <td>${fmtFloat(item.split_adjusted_close)}</td><td>${fmtFloat(item.total_return_close)}</td>
          <td>${escapeHtml(event_(item))}</td>
        </tr>`).join("");
      let multiples;
      if (valuation.ok) {
        const v = valuation.body;
        const cell = (label, value, status, text) => `${label} ${status === "ok" ? value : `—（${escapeHtml(text)}）`}`;
        multiples = [
          cell("市值", `${fmtFloat(v.item.market_cap / 1e9, 1)} 十億美元`, v.item.market_cap_status, v.status_text.market_cap_status),
          ...(v.item.market_cap_status === "ok" ? [`股數 ${fmtInt(v.item.shares)}（${{ cover: "申報封面", balance_sheet: "資產負債表", basic_average: "基本平均", diluted_average: "稀釋平均" }[v.item.shares_source]}）`] : []),
          ...(v.item.market_cap_status === "ok" ? [
            cell("本益比", fmtFloat(v.item.pe_ttm), v.item.pe_status, v.status_text.pe_status),
            cell("股價淨值比", fmtFloat(v.item.pb), v.item.pb_status, v.status_text.pb_status),
            cell("股價營收比", fmtFloat(v.item.ps_ttm), v.item.ps_status, v.status_text.ps_status)] : []),
          ...(v.item.fx_rate ? [`匯率 1 美元 = ${fmtFloat(v.item.fx_rate, 3)} ${escapeHtml(v.basis.currency)}（${escapeHtml(v.item.fx_date)}）`] : []),
          `交易日 ${escapeHtml(v.data_date)}，${v.item.report_frequency === "annual" ? "只有年報，" : ""}財報期末 ${escapeHtml(v.basis.period_end || "—")}（${escapeHtml(v.basis.newest_form)}，${escapeHtml(v.basis.basis_date)} 起可用）`,
        ].join("；");
      } else {
        multiples = `沒有估值：${escapeHtml(valuation.error)}`;
      }
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.symbol)} ${escapeHtml(body.coverage.name || "")}</span><span class="meta">${escapeHtml(body.as_of)} 可得的最後交易日 ${escapeHtml(body.data_date)}</span></div>
          <div class="inst-empty">${multiples}</div>
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>交易日</th><th>開盤</th><th>最高</th><th>最低</th><th>實際收盤</th><th>成交量</th><th>分割調整</th><th>含息還原</th><th>事件</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：Yahoo Finance、SEC EDGAR，限自己的研究，不得散布</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 美國公債殖利率 / WTI 原油（GET /api/us-macro/series/{series_id}）
// ============================================================================
(function initUsMacro() {
  const form = document.getElementById("usMacroForm");
  const series = document.getElementById("usMacroSeries");
  const day = document.getElementById("usMacroDate");
  const result = document.getElementById("usMacroResult");
  if (!form || !series || !day || !result) return;

  const UNITS = { percent_per_year: "%", usd_per_barrel: " 美元／桶" };
  const BASIS = { obtained: "實際取得", release_schedule: "依發布時程推算", assumed: "推定（無時程佐證）" };
  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!day.value) return;
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const start = new Date(new Date(day.value).getTime() - 30 * 86400000).toISOString().slice(0, 10);
      const response = await fetch(api(`/api/us-macro/series/${encodeURIComponent(series.value)}?as_of=${encodeURIComponent(day.value)}&start=${start}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
        result.innerHTML = message(`錯誤：${detail}`);
        return;
      }
      const unit = UNITS[body.unit] || "";
      const rows = body.items.slice().reverse().map((item) => `
        <tr>
          <td>${escapeHtml(item.observation_date)}</td>
          <td>${escapeHtml(String(item.value))}${unit}${item.is_estimated ? "（推估）" : ""}</td>
          <td>${escapeHtml(item.available_date)}</td>
          <td>${escapeHtml(BASIS[item.available_basis] || item.available_basis)}</td>
        </tr>`).join("");
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(body.series_name)}</span><span class="code">${escapeHtml(String(body.value))}${unit}</span><span class="meta">查詢日 ${escapeHtml(body.as_of)}，實際資料日 ${escapeHtml(body.data_date)}</span></div>
          ${body.is_estimated ? `<div class="fo-notice">財政部當時沒有公布 30 年期，這是 H.15 的推估值。</div>` : ""}
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>資料日（美國）</th><th>數值</th><th>台灣可得日</th><th>可得日依據</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">資料來源：${escapeHtml(body.source)}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// UN Comtrade 各國雙邊貿易（GET /api/comtrade/trade）
// ============================================================================
(function initComtrade() {
  const form = document.getElementById("comtradeForm");
  const series = document.getElementById("comtradeSeries");
  const commodity = document.getElementById("comtradeCommodity");
  const day = document.getElementById("comtradeDate");
  const result = document.getElementById("comtradeResult");
  if (!form || !series || !commodity || !day || !result) return;

  day.value = new Date().toISOString().slice(0, 10);
  const STATUS = { not_listed: "沒有紀錄", code_not_in_edition: "當時的 HS 沒有這個代碼", not_reported: "尚未公布或缺報" };
  const BASIS = { official_release: "官方釋出", official_revision: "官方重新釋出（先前的值看不到）", obtained: "本系統取得日" };
  const message = (text) => `<div class="inst-card"><div class="inst-empty">${escapeHtml(text)}</div></div>`;
  const usd = (value) => `${(value / 1e6).toLocaleString("en-US", { maximumFractionDigits: 1 })} 百萬美元`;

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!day.value) return;
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...</div>`;
    try {
      const [reporter, partner, flow, frequency] = series.value.split(",");
      const query = new URLSearchParams({ reporter, partner, flow, frequency, commodity: commodity.value, as_of: day.value });
      const response = await fetch(api(`/api/comtrade/trade?${query}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`;
        result.innerHTML = message(`錯誤：${detail}`);
        return;
      }
      const rows = body.items.slice().reverse().map((item) => `
        <tr>
          <td>${escapeHtml(item.period)}</td>
          <td>${item.status === "reported" ? usd(item.value_usd) : escapeHtml(STATUS[item.status] || item.status)}</td>
          <td>${escapeHtml(item.available_date || "—")}</td>
          <td>${escapeHtml(BASIS[item.available_basis] || "—")}</td>
        </tr>`).join("");
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">${escapeHtml(series.selectedOptions[0].text)}</span><span class="code">${body.data_period ? usd(body.value_usd) : "沒有數值"}</span><span class="meta">${escapeHtml(body.commodity)} ${escapeHtml(body.commodity_name)}，查詢日 ${escapeHtml(body.as_of)}，資料期間 ${escapeHtml(body.data_period || "—")}</span></div>
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>期間</th><th>金額</th><th>可得日</th><th>可得日依據</th></tr></thead><tbody>${rows}</tbody></table></div>
          <div class="inst-source">${escapeHtml(body.source)}，不得對外散布。最近一次檢查上游：${escapeHtml(body.last_checked || "尚未完整檢查")}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = message(`請求失敗：${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// TAIFEX 臺股期貨 / 臺指選擇權每日摘要（GET /api/market-derivatives-summary）
// ============================================================================
(function initTaifexSummary() {
  const form = document.getElementById("taifexForm");
  const day = document.getElementById("taifexDate");
  const result = document.getElementById("taifexResult");
  if (!form || !day || !result) return;

  day.value = new Date().toISOString().slice(0, 10);

  function number(value, digits = 0) {
    if (value == null || !Number.isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-US", { maximumFractionDigits: digits });
  }
  const NAMES = { dealer: "自營商", investment_trust: "投信", foreign: "外資及陸資" };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!day.value) return;
    const button = form.querySelector("button");
    button.disabled = true;
    result.innerHTML = `<div class="inst-empty">查詢中 ...（冷快取時需下載整月 TXO 行情，約 10 秒）</div>`;
    try {
      const response = await fetch(api(`/api/market-derivatives-summary?date=${encodeURIComponent(day.value)}`));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        result.innerHTML = `<div class="inst-card"><div class="inst-empty">錯誤：${escapeHtml(body.detail || `HTTP ${response.status}`)}</div></div>`;
        return;
      }
      const f = body.futures || {};
      const o = body.options;
      const inst = body.institutional;
      const fallback = body.data_date !== body.date;
      const futRows = (inst?.futures || []).map((r) => `
        <tr><td>${escapeHtml(NAMES[r.identity_en] || r.identity)}</td><td class="num">${number(r.long_open_interest)}</td><td class="num">${number(r.short_open_interest)}</td><td class="num">${number(r.net_open_interest)}</td><td class="num">${number(r.net_trade_volume)}</td></tr>`).join("");
      const optRows = (inst?.options || []).map((r) => `
        <tr><td>${escapeHtml(r.call_put)}</td><td>${escapeHtml(NAMES[r.identity_en] || r.identity)}</td><td class="num">${number(r.buy_open_interest)}</td><td class="num">${number(r.sell_open_interest)}</td><td class="num">${number(r.net_open_interest)}</td></tr>`).join("");
      const instHtml = inst
        ? `<div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>臺股期貨</th><th>多方未平倉</th><th>空方未平倉</th><th>淨未平倉</th><th>淨交易口數</th></tr></thead><tbody>${futRows}</tbody></table></div>
           <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>臺指選擇權</th><th>身份別</th><th>買方未平倉</th><th>賣方未平倉</th><th>淨未平倉</th></tr></thead><tbody>${optRows}</tbody></table></div>`
        : `<div class="fo-notice">三大法人：${body.institutional_status === "outside_window" ? `${escapeHtml(body.institutional_window_start)} 以前沒有免費的資料來源` : "該日無資料"}。</div>`;
      result.innerHTML = `
        <div class="inst-card">
          <div class="head"><span class="name">TX ${escapeHtml(f.contract_month || "")}</span><span class="code">TAIFEX</span><span class="meta">實際交易日 ${escapeHtml(body.data_date || "—")}</span></div>
          ${fallback ? `<div class="fo-notice">${escapeHtml(body.date)} 不是交易日（或尚未收盤），已回溯至 ${escapeHtml(body.data_date)}。</div>` : ""}
          <div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>開</th><th>高</th><th>低</th><th>收</th><th>漲跌</th><th>結算</th><th>近月量</th><th>近月未平倉</th><th>全月份未平倉</th><th>總量（含盤後）</th></tr></thead>
            <tbody><tr><td class="num">${number(f.open)}</td><td class="num">${number(f.high)}</td><td class="num">${number(f.low)}</td><td class="num">${number(f.close)}</td><td class="num">${number(f.change)}</td><td class="num">${number(f.settlement_price)}</td><td class="num">${number(f.volume)}</td><td class="num">${number(f.open_interest)}</td><td class="num">${number(f.total_open_interest)}</td><td class="num">${number(f.total_volume)}</td></tr></tbody></table></div>
          ${o ? `<div class="mv-table-wrap"><table class="mv-table"><thead><tr><th>TXO</th><th>買權</th><th>賣權</th><th>PCR（本服務）</th><th>PCR %（TAIFEX）</th></tr></thead>
            <tbody><tr><td>成交量</td><td class="num">${number(o.quotes_call_volume)}</td><td class="num">${number(o.quotes_put_volume)}</td><td class="num">${number(o.pcr_volume, 4)}</td><td class="num">${number(o.put_call_volume_ratio_pct, 2)}</td></tr>
            <tr><td>未平倉</td><td class="num">${number(o.quotes_call_open_interest)}</td><td class="num">${number(o.quotes_put_open_interest)}</td><td class="num">${number(o.pcr_oi, 4)}</td><td class="num">${number(o.put_call_oi_ratio_pct, 2)}</td></tr></tbody></table></div>`
            : `<div class="fo-notice">臺指選擇權 2001-12-24 才上市。</div>`}
          ${instHtml}
          <div class="inst-source">資料來源：${escapeHtml(body.source || "TAIFEX")}${body.sources ? `：${escapeHtml(Object.entries(body.sources).map(([k, v]) => `${k}=${v || "無"}`).join("、"))}` : ""}</div>
        </div>`;
    } catch (error) {
      result.innerHTML = `<div class="inst-card"><div class="inst-empty">請求失敗：${escapeHtml(error.message)}</div></div>`;
    } finally {
      button.disabled = false;
    }
  });
})();

// ============================================================================
// 全市場估值查詢面板（GET /api/market-valuation-summary）
// ============================================================================
(function initMarketValuation() {
  const mvForm = document.getElementById("mvForm");
  const mvDate = document.getElementById("mvDate");
  const mvResult = document.getElementById("mvResult");
  if (!mvForm || !mvDate || !mvResult) return;

  // 預設值：昨天（今天的 payload 通常要收盤後才有）
  const y = new Date(Date.now() - 86400000);
  mvDate.value = y.toISOString().slice(0, 10);

  const fmtInt = (n) => {
    if (n === null || n === undefined) return "—";
    try { return Math.round(Number(n)).toLocaleString(); } catch (_) { return String(n); }
  };
  const fmtRatio = (n, digits) => {
    if (n === null || n === undefined) return "—";
    try { return Number(n).toFixed(digits == null ? 2 : digits); } catch (_) { return String(n); }
  };
  const fmtBn = (n) => {
    // 顯示成「兆」／「億」，讓量級一眼看得懂
    if (n === null || n === undefined) return "—";
    const v = Number(n);
    if (Math.abs(v) >= 1e12) return `${(v / 1e12).toFixed(2)} 兆`;
    if (Math.abs(v) >= 1e8)  return `${(v / 1e8).toFixed(2)} 億`;
    return v.toLocaleString();
  };

  function renderMV(data) {
    const s = data.summary || {};
    const samples = s.sample_constituents || [];
    const rows = samples.map((c, i) => `
      <tr>
        <td>${i + 1}</td>
        <td>${escapeHtml(c.stk_code || "")}</td>
        <td>${escapeHtml(c.stock_name || "")}</td>
        <td class="num">${fmtRatio(c.close_price)}</td>
        <td class="num">${fmtRatio(c.per)}</td>
        <td class="num">${fmtRatio(c.pbr)}</td>
        <td class="num">${fmtRatio(c.dividend_yield_pct)}</td>
        <td class="num">${fmtInt(c.estimated_shares)}</td>
        <td class="num">${fmtInt(c.market_cap)}</td>
        <td class="num">${fmtRatio(c.eps_ttm)}</td>
        <td class="num">${fmtRatio(c.bvps)}</td>
        <td class="num">${fmtRatio(c.dps)}</td>
      </tr>
    `).join("");

    mvResult.innerHTML = `
      <div class="mv-card">
        <div class="mv-header">
          <div class="mv-title">${escapeHtml(data.market_scope || "")}</div>
          <div class="mv-date">${escapeHtml(data.date || "")}</div>
        </div>
        <div class="mv-metrics">
          <div class="mv-metric">
            <div class="mv-label">市場本益比 (P/E)</div>
            <div class="mv-value">${fmtRatio(s.market_per)}</div>
          </div>
          <div class="mv-metric">
            <div class="mv-label">市場股價淨值比 (P/B)</div>
            <div class="mv-value">${fmtRatio(s.market_pbr)}</div>
          </div>
          <div class="mv-metric">
            <div class="mv-label">市場殖利率</div>
            <div class="mv-value">${fmtRatio(s.market_dividend_yield_pct)}%</div>
          </div>
        </div>
        <div class="mv-totals">
          <div><span>估總市值</span><b>${fmtBn(s.total_market_cap)}</b></div>
          <div><span>估總淨利</span><b>${fmtBn(s.total_net_income)}</b></div>
          <div><span>估總淨值</span><b>${fmtBn(s.total_book_value)}</b></div>
          <div><span>估總現金股利</span><b>${fmtBn(s.total_cash_dividend)}</b></div>
        </div>
        <div class="mv-counts">
          <span>原始筆數：<b>${s.total_rows ?? "—"}</b></span>
          <span>納入計算：<b>${s.constituent_count ?? "—"}</b></span>
          <span>排除：<b>${s.excluded_count ?? "—"}</b> <small>(缺價 ${s.excluded_no_price ?? 0} / 缺股數 ${s.excluded_no_shares ?? 0})</small></span>
        </div>
        <div class="mv-counts">
          <span>PER 納入：<b>${s.per_included ?? "—"}</b></span>
          <span>PBR 納入：<b>${s.pbr_included ?? "—"}</b></span>
          <span>殖利率納入：<b>${s.yield_included ?? "—"}</b></span>
        </div>
        <div class="mv-method">
          <b>計算方法</b>：${escapeHtml(data.calculation_method || "")}
        </div>
        ${samples.length > 0 ? `
          <details class="mv-details">
            <summary>成分股明細（前 ${samples.length} 筆，供交叉驗證）</summary>
            <div class="mv-table-wrap">
              <table class="mv-table">
                <thead>
                  <tr>
                    <th>#</th><th>代號</th><th>名稱</th>
                    <th class="num">收盤價</th>
                    <th class="num">PER</th><th class="num">PBR</th>
                    <th class="num">殖利率%</th>
                    <th class="num">估股數</th>
                    <th class="num">估市值</th>
                    <th class="num">EPS</th><th class="num">BVPS</th><th class="num">DPS</th>
                  </tr>
                </thead>
                <tbody>${rows}</tbody>
              </table>
            </div>
          </details>
        ` : ""}
        <div class="mv-source">資料來源：${escapeHtml(data.source || "")}</div>
      </div>
    `;
  }

  async function runMV() {
    const d = (mvDate.value || "").trim();
    if (!d) return;
    const btn = mvForm.querySelector("button");
    btn.disabled = true;
    mvResult.innerHTML = `<div class="mv-card"><div class="mv-empty">查詢中…</div></div>`;
    try {
      const url = api(`/api/market-valuation-summary?date=${encodeURIComponent(d)}&sample_size=10`);
      const r = await fetch(url);
      if (r.status === 404) {
        const detail = await r.text();
        let msg = detail;
        try { msg = JSON.parse(detail).detail || detail; } catch (_) {}
        mvResult.innerHTML =
          `<div class="mv-card"><div class="mv-empty">${escapeHtml(String(msg))}</div></div>`;
        return;
      }
      if (!r.ok) {
        const detail = await r.text();
        let msg = detail;
        try { msg = JSON.parse(detail).detail || detail; } catch (_) {}
        mvResult.innerHTML =
          `<div class="mv-card"><div class="mv-empty">錯誤：${escapeHtml(String(msg))}</div></div>`;
        return;
      }
      renderMV(await r.json());
    } catch (e) {
      mvResult.innerHTML =
        `<div class="mv-card"><div class="mv-empty">請求失敗：${escapeHtml(String(e))}</div></div>`;
    } finally {
      btn.disabled = false;
    }
  }

  mvForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runMV();
  });
})();


// =============================================================================
// 單一公司估值展開 (/api/company-valuation)
// =============================================================================
(function initCompanyValuation() {
  const cvForm = document.getElementById("cvForm");
  const cvStk = document.getElementById("cvStk");
  const cvDate = document.getElementById("cvDate");
  const cvResult = document.getElementById("cvResult");
  if (!cvForm || !cvStk || !cvDate || !cvResult) return;

  const today = new Date();
  const iso = today.toISOString().slice(0, 10);
  cvDate.value = iso;

  const _fmtInt = (n) => {
    if (n == null || Number.isNaN(n)) return "—";
    return Math.round(n).toLocaleString();
  };
  const _fmtRatio = (n, digits) => {
    if (n == null || Number.isNaN(n)) return "—";
    return Number(n).toFixed(digits == null ? 2 : digits);
  };
  const _fmtBn = (n) => {
    if (n == null || Number.isNaN(n)) return "—";
    const abs = Math.abs(n);
    if (abs >= 1e12) return (n / 1e12).toFixed(2) + " 兆";
    if (abs >= 1e8) return (n / 1e8).toFixed(2) + " 億";
    return Math.round(n).toLocaleString();
  };
  const _yesno = (b) => (b ? "✓ 已納入" : "— 未納入");

  function render(d) {
    if (!d.found || !d.constituent) {
      cvResult.innerHTML = `<div class="mv-card"><div class="mv-empty">no data (reason=${d.reason || "unknown"})</div></div>`;
      return;
    }
    const c = d.constituent;
    cvResult.innerHTML = `
      <div class="mv-card">
        <div class="mv-header">
          <div class="mv-title">${c.stk_code} ${c.stock_name || ""}</div>
          <div class="mv-date">${d.date}</div>
        </div>
        <div class="mv-metrics">
          <div class="mv-metric">
            <div class="mv-label">收盤價</div>
            <div class="mv-value">${_fmtRatio(c.close_price)}</div>
          </div>
          <div class="mv-metric">
            <div class="mv-label">估市值</div>
            <div class="mv-value">${_fmtBn(c.market_cap)}</div>
          </div>
          <div class="mv-metric">
            <div class="mv-label">估流通股數</div>
            <div class="mv-value">${_fmtInt(c.estimated_shares)}</div>
          </div>
        </div>
        <div class="mv-totals">
          <div><span>本益比 P/E</span><b>${_fmtRatio(c.per)}</b></div>
          <div><span>股價淨值比 P/B</span><b>${_fmtRatio(c.pbr)}</b></div>
          <div><span>殖利率</span><b>${_fmtRatio(c.dividend_yield_pct)}%</b></div>
          <div><span>反推 EPS</span><b>${_fmtRatio(c.eps_ttm)}</b></div>
        </div>
        <div class="mv-totals">
          <div><span>反推 BVPS</span><b>${_fmtRatio(c.bvps)}</b></div>
          <div><span>反推 DPS</span><b>${_fmtRatio(c.dps)}</b></div>
          <div><span>是否納入全市場 P/E</span><b>${_yesno(c.included_in_per)}</b></div>
          <div><span>是否納入全市場 P/B</span><b>${_yesno(c.included_in_pbr)}</b></div>
        </div>
        <div class="mv-method">
          <b>計算方法</b>${d.calculation_method}
        </div>
        <div class="mv-source">資料來源：${d.source}</div>
      </div>
    `;
  }

  async function runCV() {
    const stk = (cvStk.value || "").trim();
    const date = cvDate.value;
    if (!stk || !date) return;
    const btn = cvForm.querySelector("button");
    btn.disabled = true;
    cvResult.innerHTML = `<div class="mv-card"><div class="mv-empty">查詢中…</div></div>`;
    try {
      const url = api(`/api/company-valuation?stock_id=${encodeURIComponent(stk)}&date=${encodeURIComponent(date)}`);
      const res = await fetch(url);
      if (res.status === 404) {
        const j = await res.json().catch(() => ({}));
        cvResult.innerHTML = `<div class="mv-card"><div class="mv-empty">${j.detail || "no data"}</div></div>`;
        return;
      }
      if (!res.ok) {
        const j = await res.json().catch(() => ({}));
        cvResult.innerHTML = `<div class="mv-card"><div class="mv-empty">錯誤：${j.detail || res.status}</div></div>`;
        return;
      }
      const data = await res.json();
      render(data);
    } catch (err) {
      cvResult.innerHTML = `<div class="mv-card"><div class="mv-empty">錯誤：${err.message}</div></div>`;
    } finally {
      btn.disabled = false;
    }
  }

  cvForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runCV();
  });
})();


// —————————————————————————————————————————————————
// 年報財務分析（MOPS t51sb02）
// —————————————————————————————————————————————————
(function initFinancialAnalysis() {
  const faForm = document.getElementById("faForm");
  const faResult = document.getElementById("faResult");
  const faStk = document.getElementById("faStk");
  const faYear = document.getElementById("faYear");
  if (!faForm || !faResult) return;

  function _fmt(v, unit = "", digits = 2) {
    if (v === null || v === undefined) return `<span class="mv-na">N/A</span>`;
    if (typeof v !== "number" || !isFinite(v)) return `<span class="mv-na">N/A</span>`;
    return `${v.toFixed(digits)}${unit}`;
  }

  function render(payload) {
    const d = payload.data || {};
    const marketLabel = d.market === "sii" ? "上市" : d.market === "otc" ? "上櫃" : d.market || "-";

    // 三大指標（獲利能力：ROE / ROA / EPS）
    const heroHtml = `
      <div class="mv-metric-grid">
        <div class="mv-metric-card">
          <div class="mv-metric-label">權益報酬率 ROE</div>
          <div class="mv-metric-value">${_fmt(d.roe, " %")}</div>
        </div>
        <div class="mv-metric-card">
          <div class="mv-metric-label">總資產報酬率 ROA</div>
          <div class="mv-metric-value">${_fmt(d.roa, " %")}</div>
        </div>
        <div class="mv-metric-card">
          <div class="mv-metric-label">每股盈餘 EPS</div>
          <div class="mv-metric-value">${_fmt(d.eps, " 元")}</div>
        </div>
      </div>
    `;

    // 明細分四欄：獲利、償債、效率、現金流量
    const detailHtml = `
      <div class="mv-detail-grid">
        <div class="mv-detail-block">
          <div class="mv-detail-title">獲利能力</div>
          <div class="mv-detail-row"><span>純益率</span><span>${_fmt(d.net_profit_margin, " %")}</span></div>
          <div class="mv-detail-row"><span>稅前純益 / 實收資本</span><span>${_fmt(d.pretax_profit_to_capital_ratio, " %")}</span></div>
        </div>
        <div class="mv-detail-block">
          <div class="mv-detail-title">財務結構 / 償債</div>
          <div class="mv-detail-row"><span>負債佔資產比率</span><span>${_fmt(d.debt_ratio, " %")}</span></div>
          <div class="mv-detail-row"><span>長期資金 / 不動產廠房設備</span><span>${_fmt(d.lt_fund_to_ppe_ratio, " %")}</span></div>
          <div class="mv-detail-row"><span>流動比率</span><span>${_fmt(d.current_ratio, " %")}</span></div>
          <div class="mv-detail-row"><span>速動比率</span><span>${_fmt(d.quick_ratio, " %")}</span></div>
          <div class="mv-detail-row"><span>利息保障倍數</span><span>${_fmt(d.interest_coverage, " 倍")}</span></div>
        </div>
        <div class="mv-detail-block">
          <div class="mv-detail-title">經營效率</div>
          <div class="mv-detail-row"><span>應收帳款週轉率</span><span>${_fmt(d.ar_turnover, " 次")}</span></div>
          <div class="mv-detail-row"><span>平均收現日數</span><span>${_fmt(d.avg_collection_days, " 天")}</span></div>
          <div class="mv-detail-row"><span>存貨週轉率</span><span>${_fmt(d.inventory_turnover, " 次")}</span></div>
          <div class="mv-detail-row"><span>平均售貨日數</span><span>${_fmt(d.avg_sales_days, " 天")}</span></div>
          <div class="mv-detail-row"><span>固定資產週轉率</span><span>${_fmt(d.fixed_asset_turnover, " 次")}</span></div>
          <div class="mv-detail-row"><span>總資產週轉率</span><span>${_fmt(d.total_asset_turnover, " 次")}</span></div>
        </div>
        <div class="mv-detail-block">
          <div class="mv-detail-title">現金流量</div>
          <div class="mv-detail-row"><span>現金流量比率</span><span>${_fmt(d.cash_flow_ratio, " %")}</span></div>
          <div class="mv-detail-row"><span>現金流量允當比率</span><span>${_fmt(d.cash_flow_adequacy_ratio, " %")}</span></div>
          <div class="mv-detail-row"><span>現金再投資比率</span><span>${_fmt(d.cash_reinvestment_ratio, " %")}</span></div>
        </div>
      </div>
    `;

    faResult.innerHTML = `
      <div class="mv-card">
        <div class="mv-title">
          <span>${d.stock_id || "-"} ${d.company_name || ""}</span>
          <span class="mv-sub">${d.year} 年報 · ${marketLabel}</span>
        </div>
        ${heroHtml}
        ${detailHtml}
        <div class="mv-footer">來源：${payload.source || "-"}</div>
      </div>
    `;
  }

  async function runFA() {
    const stk = (faStk.value || "").trim();
    const year = parseInt(faYear.value, 10);
    if (!stk || !year) {
      faResult.innerHTML = `<div class="mv-card"><div class="mv-empty">請輸入股票代號與西元年</div></div>`;
      return;
    }
    const btn = faForm.querySelector("button");
    btn.disabled = true;
    faResult.innerHTML = `<div class="mv-card"><div class="mv-empty">查詢中…</div></div>`;
    try {
      const url = api(`/api/v1/fundamentals/financial-analysis?stock_id=${encodeURIComponent(stk)}&year=${year}`);
      const res = await fetch(url);
      if (res.status === 404) {
        const j = await res.json().catch(() => ({}));
        faResult.innerHTML = `<div class="mv-card"><div class="mv-empty">${j.detail || "no data"}</div></div>`;
        return;
      }
      if (!res.ok) {
        const j = await res.json().catch(() => ({}));
        faResult.innerHTML = `<div class="mv-card"><div class="mv-empty">錯誤：${j.detail || res.status}</div></div>`;
        return;
      }
      const data = await res.json();
      render(data);
    } catch (err) {
      faResult.innerHTML = `<div class="mv-card"><div class="mv-empty">錯誤：${err.message}</div></div>`;
    } finally {
      btn.disabled = false;
    }
  }

  faForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runFA();
  });
})();
