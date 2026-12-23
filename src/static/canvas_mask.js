// HTML5 Canvas inpainting mask painter (smooth strokes, undo/redo, brush cursor, zoom sync)
(function () {
  const MAX_HISTORY = 20;

  class MaskPainter {
    constructor(baseCanvas, maskCanvas, options = {}) {
      this.baseCanvas = baseCanvas;
      this.maskCanvas = maskCanvas;
      this.baseCtx = baseCanvas.getContext("2d");
      this.maskCtx = maskCanvas.getContext("2d");
      this.drawing = false;
      this.lastPoint = null;
      this.startPoint = null;
      this._dragSnap = null;
      this.tool = "brush"; // brush | ellipse | rect
      this.brushSize = 32;
      this.eraser = false;
      this.hasImage = false;
      this.history = [];
      this.redoStack = [];
      this.onHistoryChange = typeof options.onHistoryChange === "function" ? options.onHistoryChange : null;
      this.onMaskChange = typeof options.onMaskChange === "function" ? options.onMaskChange : null;
      this.cursorEl = options.cursorEl || null;
      this._bind();
    }

    _getPos(e) {
      const rect = this.maskCanvas.getBoundingClientRect();
      const scaleX = this.maskCanvas.width / (rect.width || 1);
      const scaleY = this.maskCanvas.height / (rect.height || 1);
      return {
        x: (e.clientX - rect.left) * scaleX,
        y: (e.clientY - rect.top) * scaleY,
        localX: e.clientX - rect.left,
        localY: e.clientY - rect.top,
        displayScale: (rect.width || 1) / (this.maskCanvas.width || 1),
      };
    }

    _updateCursor(e) {
      if (!this.cursorEl || !this.hasImage || this.tool !== "brush") {
        if (this.cursorEl) this.cursorEl.style.display = "none";
        return;
      }
      const p = this._getPos(e);
      const d = Math.max(6, this.brushSize * p.displayScale);
      this.cursorEl.style.display = "block";
      this.cursorEl.style.width = `${d}px`;
      this.cursorEl.style.height = `${d}px`;
      this.cursorEl.style.left = `${p.localX}px`;
      this.cursorEl.style.top = `${p.localY}px`;
      this.cursorEl.classList.toggle("is-eraser", this.eraser);
    }

    _emitHistory() {
      if (this.onHistoryChange) this.onHistoryChange(this.canUndo(), this.canRedo());
    }

    _emitMaskChange() {
      if (this.onMaskChange) this.onMaskChange();
    }

    _pushHistory() {
      if (!this.hasImage || !this.maskCanvas.width || !this.maskCanvas.height) return;
      try {
        const snap = this.maskCtx.getImageData(0, 0, this.maskCanvas.width, this.maskCanvas.height);
        this.history.push(snap);
        if (this.history.length > MAX_HISTORY) this.history.shift();
        this.redoStack = [];
        this._emitHistory();
      } catch (_err) {
        // Ignore tainted canvas errors
      }
    }

    setTool(tool) {
      const t = String(tool || "brush").toLowerCase();
      this.tool = (t === "ellipse" || t === "rect") ? t : "brush";
      if (this.maskCanvas) {
        this.maskCanvas.style.cursor = this.tool === "brush" ? "crosshair" : "cell";
      }
      if (this.tool !== "brush" && this.cursorEl) {
        this.cursorEl.style.display = "none";
      }
      return this.tool;
    }

    _drawShape(x0, y0, x1, y1) {
      const ctx = this.maskCtx;
      ctx.fillStyle = this.eraser ? "#000000" : "#ffffff";
      const minX = Math.min(x0, x1);
      const minY = Math.min(y0, y1);
      const w = Math.abs(x1 - x0);
      const h = Math.abs(y1 - y0);
      if (this.tool === "rect") {
        ctx.fillRect(minX, minY, w, h);
      } else if (this.tool === "ellipse") {
        const cx = (x0 + x1) / 2;
        const cy = (y0 + y1) / 2;
        const rx = Math.max(1, w / 2);
        const ry = Math.max(1, h / 2);
        ctx.beginPath();
        ctx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    invertMask(recordHistory = true) {
      if (!this.hasImage || !this.maskCanvas.width || !this.maskCanvas.height) return false;
      if (recordHistory) this._pushHistory();
      const imgData = this.maskCtx.getImageData(0, 0, this.maskCanvas.width, this.maskCanvas.height);
      const d = imgData.data;
      for (let i = 0; i < d.length; i += 4) {
        const inv = d[i] > 127 ? 0 : 255;
        d[i] = inv;
        d[i + 1] = inv;
        d[i + 2] = inv;
        d[i + 3] = 255;
      }
      this.maskCtx.putImageData(imgData, 0, 0);
      this._emitMaskChange();
      return true;
    }

    _bind() {
      this.maskCanvas.addEventListener("pointerdown", (e) => {
        if (!this.hasImage) return;
        this._pushHistory();
        this.drawing = true;
        if (typeof this.maskCanvas.setPointerCapture === "function") {
          this.maskCanvas.setPointerCapture(e.pointerId);
        }
        const p = this._getPos(e);
        this.startPoint = { x: p.x, y: p.y };
        this.lastPoint = { x: p.x, y: p.y };
        if (this.tool === "brush") {
          this._paintDot(p.x, p.y);
        } else {
          try {
            this._dragSnap = this.maskCtx.getImageData(0, 0, this.maskCanvas.width, this.maskCanvas.height);
          } catch (_err) {
            this._dragSnap = null;
          }
        }
        this._updateCursor(e);
      });
      this.maskCanvas.addEventListener("pointermove", (e) => {
        this._updateCursor(e);
        if (!this.drawing) return;
        const p = this._getPos(e);
        if (this.tool === "brush") {
          if (this.lastPoint) {
            this._paintLine(this.lastPoint.x, this.lastPoint.y, p.x, p.y);
          } else {
            this._paintDot(p.x, p.y);
          }
        } else if (this.startPoint) {
          if (this._dragSnap) this.maskCtx.putImageData(this._dragSnap, 0, 0);
          this._drawShape(this.startPoint.x, this.startPoint.y, p.x, p.y);
        }
        this.lastPoint = { x: p.x, y: p.y };
      });
      const stop = () => {
        if (!this.drawing) return;
        this.drawing = false;
        this.lastPoint = null;
        this.startPoint = null;
        this._dragSnap = null;
        this._emitMaskChange();
      };
      this.maskCanvas.addEventListener("pointerup", stop);
      this.maskCanvas.addEventListener("pointercancel", stop);
      this.maskCanvas.addEventListener("pointerleave", () => {
        if (this.cursorEl) this.cursorEl.style.display = "none";
      });
    }

    _paintDot(x, y) {
      this.maskCtx.fillStyle = this.eraser ? "#000000" : "#ffffff";
      this.maskCtx.beginPath();
      this.maskCtx.arc(x, y, this.brushSize / 2, 0, Math.PI * 2);
      this.maskCtx.fill();
    }

    _paintLine(x0, y0, x1, y1) {
      this.maskCtx.strokeStyle = this.eraser ? "#000000" : "#ffffff";
      this.maskCtx.lineWidth = this.brushSize;
      this.maskCtx.lineCap = "round";
      this.maskCtx.lineJoin = "round";
      this.maskCtx.beginPath();
      this.maskCtx.moveTo(x0, y0);
      this.maskCtx.lineTo(x1, y1);
      this.maskCtx.stroke();
    }

    canUndo() { return this.history.length > 0; }
    canRedo() { return this.redoStack.length > 0; }

    undo() {
      if (!this.canUndo()) return false;
      const cur = this.maskCtx.getImageData(0, 0, this.maskCanvas.width, this.maskCanvas.height);
      const prev = this.history.pop();
      this.redoStack.push(cur);
      this.maskCtx.putImageData(prev, 0, 0);
      this._emitHistory();
      this._emitMaskChange();
      return true;
    }

    redo() {
      if (!this.canRedo()) return false;
      const cur = this.maskCtx.getImageData(0, 0, this.maskCanvas.width, this.maskCanvas.height);
      const next = this.redoStack.pop();
      this.history.push(cur);
      this.maskCtx.putImageData(next, 0, 0);
      this._emitHistory();
      this._emitMaskChange();
      return true;
    }

    resetHistory() {
      this.history = [];
      this.redoStack = [];
      this._emitHistory();
    }

    hasMaskPixels() {
      if (!this.hasImage || !this.maskCanvas.width || !this.maskCanvas.height) return false;
      try {
        const data = this.maskCtx.getImageData(0, 0, this.maskCanvas.width, this.maskCanvas.height).data;
        for (let i = 0; i < data.length; i += 16) {
          if (data[i] > 16) return true;
        }
        return false;
      } catch (_err) {
        return false;
      }
    }

    loadDataUrl(dataUrl) {
      return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          this.baseCanvas.width = img.width;
          this.baseCanvas.height = img.height;
          this.maskCanvas.width = img.width;
          this.maskCanvas.height = img.height;
          this.baseCtx.clearRect(0, 0, img.width, img.height);
          this.baseCtx.drawImage(img, 0, 0);
          this.clearMask(false);
          this.resetHistory();
          this.hasImage = true;
          resolve({ width: img.width, height: img.height });
        };
        img.onerror = reject;
        img.src = dataUrl;
      });
    }

    setBaseDataUrl(dataUrl) {
      return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          if (this.baseCanvas.width !== img.width || this.baseCanvas.height !== img.height) {
            this.baseCanvas.width = img.width;
            this.baseCanvas.height = img.height;
            this.maskCanvas.width = img.width;
            this.maskCanvas.height = img.height;
          }
          this.baseCtx.clearRect(0, 0, img.width, img.height);
          this.baseCtx.drawImage(img, 0, 0);
          this.hasImage = true;
          resolve({ width: img.width, height: img.height });
        };
        img.onerror = reject;
        img.src = dataUrl;
      });
    }

    loadMaskDataUrl(dataUrl) {
      const emitChange = arguments.length < 2 ? true : Boolean(arguments[1]);
      return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          this.maskCtx.clearRect(0, 0, this.maskCanvas.width, this.maskCanvas.height);
          this.maskCtx.drawImage(img, 0, 0, this.maskCanvas.width, this.maskCanvas.height);
          this.hasImage = true;
          if (emitChange) this._emitMaskChange();
          resolve({ width: img.width, height: img.height });
        };
        img.onerror = reject;
        img.src = dataUrl;
      });
    }

    clearMask(recordHistory = true) {
      if (recordHistory && this.hasImage) this._pushHistory();
      this.maskCtx.fillStyle = "#000000";
      this.maskCtx.fillRect(0, 0, this.maskCanvas.width, this.maskCanvas.height);
      this._emitMaskChange();
    }

    exportMaskDataUrl() {
      if (!this.hasImage) return null;
      return this.maskCanvas.toDataURL("image/png");
    }

    exportMaskBase64() {
      const url = this.exportMaskDataUrl();
      return url ? url.split(",")[1] : null;
    }
  }

  window.MaskPainter = MaskPainter;
})();
