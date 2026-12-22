(function () {
  const STORE_KEY = "fable-plays-catalog:saved";

  function readSaved() {
    try {
      const raw = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
      return Array.isArray(raw) ? raw.filter((item) => typeof item === "string") : [];
    } catch (err) {
      return [];
    }
  }

  function writeSaved(slugs) {
    localStorage.setItem(STORE_KEY, JSON.stringify(slugs));
  }

  function isSaved(slug) {
    return readSaved().includes(slug);
  }

  function toggleSaved(slug) {
    const current = readSaved();
    const next = current.includes(slug)
      ? current.filter((item) => item !== slug)
      : [slug].concat(current.filter((item) => item !== slug));
    writeSaved(next);
    return next.includes(slug);
  }

  function paintSaveButtons() {
    document.querySelectorAll("[data-save]").forEach((btn) => {
      const slug = btn.getAttribute("data-save");
      const on = isSaved(slug);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      btn.textContent = on ? "已收藏" : "收藏";
    });
    const count = document.getElementById("saved-count");
    if (count) count.textContent = String(readSaved().length);
  }

  function bindSaveButtons() {
    document.querySelectorAll("[data-save]").forEach((btn) => {
      if (btn.dataset.saveBound === "1") return;
      btn.dataset.saveBound = "1";
      btn.addEventListener("click", (event) => {
        event.preventDefault();
        toggleSaved(btn.getAttribute("data-save"));
        paintSaveButtons();
        if (document.body.dataset.page === "saved") renderSaved();
      });
    });
  }

  const navToggle = document.querySelector("[data-nav-toggle]");
  const navLinks = document.getElementById("site-nav-links");
  if (navToggle && navLinks) {
    navToggle.addEventListener("click", () => {
      const open = navLinks.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  function itemHref(item) {
    return item.href || `/e/${encodeURIComponent(item.slug)}.html`;
  }

  function mediaHtml(item) {
    if (item.image) {
      return `<a class="story-media" href="${itemHref(item)}"><img src="${item.image}" alt="${escapeHtml(item.title)} 的来源页截图" loading="lazy"></a>`;
    }
    return `<div class="story-media missing-shot"><strong>来源页截图缺失</strong><span>未使用生成图冒充原页</span></div>`;
  }

  function storyHtml(item) {
    const href = itemHref(item);
    return `<article class="story" data-slug="${escapeHtml(item.slug)}">
      ${mediaHtml(item)}
      <div class="story-body">
        <div class="meta"><span class="kicker">${escapeHtml(item.category_label)}</span><span>${escapeHtml(item.date || "日期未注明")}</span><span>${escapeHtml(item.author || "")}</span>${item.detail ? "<span>详稿</span>" : "<span>详稿整理中</span>"}</div>
        <h2><a href="${href}">${escapeHtml(item.title)}</a></h2>
        <p>${escapeHtml(item.dek || "")}</p>
        <div class="story-actions">
          <a class="text-link" href="${href}">阅读全文</a>
          <button type="button" class="save-btn" data-save="${escapeHtml(item.slug)}" aria-pressed="false">收藏</button>
        </div>
      </div>
    </article>`;
  }

  function escapeHtml(value) {
    return String(value || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function loadIndex() {
    const res = await fetch("/data/index.json");
    if (!res.ok) throw new Error("index missing");
    return res.json();
  }

  async function renderSearch() {
    const root = document.getElementById("search-results");
    if (!root) return;
    const params = new URLSearchParams(location.search);
    const qInput = document.getElementById("q");
    const catSelect = document.getElementById("search-category");
    const term = ((qInput && qInput.value) || params.get("q") || "").trim().toLowerCase();
    const category = (catSelect && catSelect.value) || params.get("category") || "all";
    if (qInput && !qInput.value && params.get("q")) qInput.value = params.get("q");
    if (catSelect && params.get("category")) catSelect.value = params.get("category");
    const status = document.getElementById("search-status");
    try {
      const items = await loadIndex();
      const hits = items.filter((item) => {
        const okCat = category === "all" || item.category === category;
        const hay = (item.search || "").toLowerCase();
        const okTerm = !term || hay.includes(term);
        return okCat && okTerm;
      });
      root.innerHTML = hits.length
        ? hits.map(storyHtml).join("")
        : `<div class="empty"><strong>没有符合的条目</strong><p>换一个分类，或缩短搜索词后再试。目录只显示已核验的公开用例。</p></div>`;
      if (status) status.textContent = `找到 ${hits.length} 条`;
      paintSaveButtons();
      bindSaveButtons();
    } catch (err) {
      root.innerHTML = `<div class="empty"><strong>检索索引未能载入</strong><p>请确认站点已完成构建后再试。</p></div>`;
    }
  }

  async function renderSaved() {
    const root = document.getElementById("saved-list");
    if (!root) return;
    const slugs = readSaved();
    if (!slugs.length) {
      root.innerHTML = `<div class="empty"><strong>还没有收藏</strong><p>在条目卡片或文章页点“收藏”，就会保存在这台设备的浏览器里。</p></div>`;
      return;
    }
    try {
      const items = await loadIndex();
      const bySlug = new Map(items.map((item) => [item.slug, item]));
      const rows = slugs.map((slug) => bySlug.get(slug)).filter(Boolean);
      root.innerHTML = rows.length
        ? rows.map(storyHtml).join("")
        : `<div class="empty"><strong>收藏记录已失效</strong><p>这些条目不在当前目录中。</p></div>`;
      paintSaveButtons();
      bindSaveButtons();
    } catch (err) {
      root.innerHTML = `<div class="empty"><strong>收藏列表未能载入</strong><p>请确认站点已完成构建后再试。</p></div>`;
    }
  }

  const searchForm = document.getElementById("search-form");
  if (searchForm) {
    searchForm.addEventListener("submit", (event) => {
      if (document.body.dataset.page === "search") {
        event.preventDefault();
        const q = document.getElementById("q");
        const category = document.getElementById("search-category");
        const params = new URLSearchParams();
        if (q && q.value.trim()) params.set("q", q.value.trim());
        if (category && category.value !== "all") params.set("category", category.value);
        const next = params.toString() ? `?${params.toString()}` : "";
        history.replaceState(null, "", `/search.html${next}`);
        renderSearch();
      }
    });
    const q = document.getElementById("q");
    const category = document.getElementById("search-category");
    if (q) q.addEventListener("input", () => {
      if (document.body.dataset.page === "search") renderSearch();
    });
    if (category) category.addEventListener("change", () => {
      if (document.body.dataset.page === "search") renderSearch();
    });
  }

  const browseFilter = document.getElementById("browse-q");
  if (browseFilter) {
    browseFilter.addEventListener("input", () => {
      const term = browseFilter.value.trim().toLowerCase();
      let shown = 0;
      document.querySelectorAll("[data-browse-item]").forEach((row) => {
        const hay = (row.getAttribute("data-search") || "").toLowerCase();
        const show = !term || hay.includes(term);
        row.hidden = !show;
        if (show) shown += 1;
      });
      const status = document.getElementById("browse-status");
      if (status) status.textContent = `当前显示 ${shown} 条`;
    });
  }

  bindSaveButtons();
  paintSaveButtons();
  if (document.body.dataset.page === "search") {
    renderSearch().then(bindSaveButtons);
  }
  if (document.body.dataset.page === "saved") {
    renderSaved().then(bindSaveButtons);
  }
})();
