/* Pure offline Canvas/SVG poster text overlay studio (zero cloud API, zero CJK typos). */
(function (global) {
  "use strict";

  const FONT_PRESETS = [
    { id: "yahei", label: "现代黑体（雅黑）", css: "'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', sans-serif" },
    { id: "songti", label: "复古宋体", css: "'SimSun', 'Songti SC', 'Noto Serif SC', serif" },
    { id: "kaiti", label: "国风楷体", css: "'KaiTi', 'STKaiti', serif" },
    { id: "impact", label: "科技粗黑 / 英文", css: "'Segoe UI', 'Bahnschrift', 'Microsoft YaHei', sans-serif" },
  ];

  function createPosterOverlayDialog() {
    if (document.getElementById("posterOverlayDialog")) {
      return document.getElementById("posterOverlayDialog");
    }
    const dlg = document.createElement("dialog");
    dlg.id = "posterOverlayDialog";
    dlg.className = "modal-dialog poster-overlay-dialog";
    dlg.innerHTML = `
      <div class="poster-overlay-shell">
        <div class="poster-overlay-head">
          <div>
            <strong>无字底图 + 本地高清叠字海报（0 错字 · 可导出 SVG）</strong>
            <div class="muted-note">纯本地 Canvas/SVG 合成，不消耗算力、彻底告别「未来己来」错别字与乱码。</div>
          </div>
          <button type="button" class="btn-ghost" id="poCloseBtn">关闭</button>
        </div>
        <div class="poster-overlay-body">
          <div class="poster-canvas-wrap">
            <canvas id="poCanvas" width="768" height="1024"></canvas>
          </div>
          <div class="poster-controls">
            <label>主标题
              <input type="text" id="poTitle" value="未来已来" maxlength="40" />
            </label>
            <label>副标题 / 英文
              <input type="text" id="poSubtitle" value="NEXT GEN AI · 2026" maxlength="60" />
            </label>
            <label>底部小字
              <input type="text" id="poFooter" value="每日限量 · 高清无损直出" maxlength="60" />
            </label>
            <div class="po-row">
              <label>字体风格
                <select id="poFont">${FONT_PRESETS.map((f) => `<option value="${f.id}">${f.label}</option>`).join("")}</select>
              </label>
              <label>主字颜色
                <input type="color" id="poColor" value="#ffffff" />
              </label>
            </div>
            <div class="po-row">
              <label>主标题字号 <span id="poTitleSizeVal">72</span>px
                <input type="range" id="poTitleSize" min="28" max="160" value="72" />
              </label>
              <label>垂直位置 <span id="poTitleYVal">14</span>%
                <input type="range" id="poTitleY" min="6" max="90" value="14" />
              </label>
            </div>
            <div class="po-row">
              <label>字距 <span id="poLetterSpacingVal">6</span>px
                <input type="range" id="poLetterSpacing" min="0" max="28" value="6" />
              </label>
              <label>背景暗角压字
                <input type="checkbox" id="poScrim" checked />
              </label>
            </div>
            <div class="po-row">
              <label>描边/阴影加强
                <input type="checkbox" id="poShadow" checked />
              </label>
              <label>副标题位置
                <select id="poSubPos">
                  <option value="below">紧随主标题</option>
                  <option value="bottom">置于底栏上方</option>
                </select>
              </label>
            </div>
            <div class="po-actions">
              <button type="button" class="btn-primary" id="poExportPngBtn">导出高清 PNG</button>
              <button type="button" class="btn-secondary" id="poExportSvgBtn">导出可编辑 SVG</button>
            </div>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(dlg);
    return dlg;
  }

  function escapeXml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function getFontCss(id) {
    const found = FONT_PRESETS.find((f) => f.id === id);
    return found ? found.css : FONT_PRESETS[0].css;
  }

  function drawSpacedText(ctx, text, x, y, spacing) {
    const chars = Array.from(String(text || ""));
    if (!chars.length) return;
    if (!spacing) {
      ctx.fillText(text, x, y);
      return;
    }
    const widths = chars.map((ch) => ctx.measureText(ch).width);
    const totalW = widths.reduce((a, b) => a + b, 0) + spacing * (chars.length - 1);
    let cursor = x - totalW / 2;
    ctx.save();
    ctx.textAlign = "left";
    chars.forEach((ch, idx) => {
      ctx.fillText(ch, cursor, y);
      cursor += widths[idx] + spacing;
    });
    ctx.restore();
  }

  function openPosterOverlay(imageUrl, defaults) {
    if (!imageUrl) return;
    const dlg = createPosterOverlayDialog();
    const canvas = dlg.querySelector("#poCanvas");
    const ctx = canvas.getContext("2d");
    const opts = defaults || {};
    if (opts.title != null) dlg.querySelector("#poTitle").value = opts.title;
    if (opts.subtitle != null) dlg.querySelector("#poSubtitle").value = opts.subtitle;
    if (opts.footer != null) dlg.querySelector("#poFooter").value = opts.footer;

    const bgImg = new Image();
    bgImg.crossOrigin = "anonymous";
    let loaded = false;

    function readState() {
      return {
        title: dlg.querySelector("#poTitle").value,
        subtitle: dlg.querySelector("#poSubtitle").value,
        footer: dlg.querySelector("#poFooter").value,
        fontId: dlg.querySelector("#poFont").value,
        color: dlg.querySelector("#poColor").value,
        titleSize: Number(dlg.querySelector("#poTitleSize").value || 72),
        titleY: Number(dlg.querySelector("#poTitleY").value || 14),
        spacing: Number(dlg.querySelector("#poLetterSpacing").value || 6),
        scrim: dlg.querySelector("#poScrim").checked,
        shadow: dlg.querySelector("#poShadow").checked,
        subPos: dlg.querySelector("#poSubPos").value,
      };
    }

    function render() {
      if (!loaded) return;
      const w = bgImg.naturalWidth || 768;
      const h = bgImg.naturalHeight || 1024;
      canvas.width = w;
      canvas.height = h;
      const st = readState();
      dlg.querySelector("#poTitleSizeVal").textContent = String(st.titleSize);
      dlg.querySelector("#poTitleYVal").textContent = String(st.titleY);
      dlg.querySelector("#poLetterSpacingVal").textContent = String(st.spacing);

      ctx.clearRect(0, 0, w, h);
      ctx.drawImage(bgImg, 0, 0, w, h);

      if (st.scrim) {
        const gTop = ctx.createLinearGradient(0, 0, 0, h * 0.34);
        gTop.addColorStop(0, "rgba(0,0,0,0.46)");
        gTop.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = gTop;
        ctx.fillRect(0, 0, w, h * 0.34);

        const gBot = ctx.createLinearGradient(0, h * 0.72, 0, h);
        gBot.addColorStop(0, "rgba(0,0,0,0)");
        gBot.addColorStop(1, "rgba(0,0,0,0.48)");
        ctx.fillStyle = gBot;
        ctx.fillRect(0, h * 0.72, w, h * 0.28);
      }

      const fontCss = getFontCss(st.fontId);
      const scale = w / 768;
      const tSize = Math.round(st.titleSize * scale);
      const sSize = Math.max(18, Math.round(tSize * 0.34));
      const fSize = Math.max(14, Math.round(tSize * 0.24));
      const tY = Math.round((h * st.titleY) / 100);
      const sY = st.subPos === "below" ? tY + Math.round(tSize * 0.85) : h - Math.round(fSize * 4.0);
      const fY = h - Math.round(fSize * 1.8);

      ctx.save();
      ctx.fillStyle = st.color;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      if (st.shadow) {
        ctx.shadowColor = "rgba(0,0,0,0.68)";
        ctx.shadowBlur = Math.round(14 * scale);
        ctx.shadowOffsetY = Math.round(3 * scale);
      }
      ctx.font = `700 ${tSize}px ${fontCss}`;
      drawSpacedText(ctx, st.title, w / 2, tY, st.spacing * scale);

      if (st.subtitle.trim()) {
        ctx.globalAlpha = 0.92;
        ctx.font = `600 ${sSize}px ${fontCss}`;
        drawSpacedText(ctx, st.subtitle, w / 2, sY, Math.max(1, st.spacing * 0.35 * scale));
      }
      if (st.footer.trim()) {
        ctx.globalAlpha = 0.86;
        ctx.font = `500 ${fSize}px ${fontCss}`;
        drawSpacedText(ctx, st.footer, w / 2, fY, Math.max(1, st.spacing * 0.2 * scale));
      }
      ctx.restore();
    }

    bgImg.onload = function () {
      loaded = true;
      render();
    };
    bgImg.src = imageUrl;

    dlg.querySelectorAll("input, select").forEach((el) => {
      el.oninput = render;
      el.onchange = render;
    });
    dlg.querySelector("#poCloseBtn").onclick = () => dlg.close();
    dlg.querySelector("#poExportPngBtn").onclick = () => {
      if (!loaded) return;
      canvas.toBlob((blob) => {
        if (!blob) return;
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `poster_${Date.now()}.png`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1500);
      }, "image/png");
    };
    dlg.querySelector("#poExportSvgBtn").onclick = () => {
      if (!loaded) return;
      const w = canvas.width;
      const h = canvas.height;
      const st = readState();
      const tmp = document.createElement("canvas");
      tmp.width = w;
      tmp.height = h;
      tmp.getContext("2d").drawImage(bgImg, 0, 0, w, h);
      const dataUrl = tmp.toDataURL("image/png");
      const scale = w / 768;
      const tSize = Math.round(st.titleSize * scale);
      const sSize = Math.max(18, Math.round(tSize * 0.34));
      const fSize = Math.max(14, Math.round(tSize * 0.24));
      const tY = Math.round((h * st.titleY) / 100);
      const sY = st.subPos === "below" ? tY + Math.round(tSize * 0.85) : h - Math.round(fSize * 4.0);
      const fY = h - Math.round(fSize * 1.8);
      const fontCss = escapeXml(getFontCss(st.fontId));
      const svg = `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
  <image href="${dataUrl}" x="0" y="0" width="${w}" height="${h}" />
  <g font-family="${fontCss}" fill="${escapeXml(st.color)}" text-anchor="middle" dominant-baseline="central">
    <text x="${w / 2}" y="${tY}" font-size="${tSize}" font-weight="700" letter-spacing="${Math.round(st.spacing * scale)}">${escapeXml(st.title)}</text>
    ${st.subtitle.trim() ? `<text x="${w / 2}" y="${sY}" font-size="${sSize}" font-weight="600" opacity="0.92" letter-spacing="${Math.round(st.spacing * 0.35 * scale)}">${escapeXml(st.subtitle)}</text>` : ""}
    ${st.footer.trim() ? `<text x="${w / 2}" y="${fY}" font-size="${fSize}" font-weight="500" opacity="0.86" letter-spacing="${Math.round(st.spacing * 0.2 * scale)}">${escapeXml(st.footer)}</text>` : ""}
  </g>
</svg>`;
      const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `poster_${Date.now()}.svg`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1500);
    };

    if (typeof dlg.showModal === "function") {
      dlg.showModal();
    } else {
      dlg.setAttribute("open", "open");
    }
  }

  global.PosterOverlayStudio = { open: openPosterOverlay, FONT_PRESETS };
})(window);
