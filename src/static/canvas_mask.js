// Lightweight HTML5 Canvas inpainting mask painter (supports brush + eraser)
(function () {
  class MaskPainter {
    constructor(baseCanvas, maskCanvas) {
      this.baseCanvas = baseCanvas;
      this.maskCanvas = maskCanvas;
      this.baseCtx = baseCanvas.getContext("2d");
      this.maskCtx = maskCanvas.getContext("2d");
      this.drawing = false;
      this.brushSize = 32;
      this.eraser = false;
      this.hasImage = false;
      this._bind();
    }

    _bind() {
      const getPos = (e) => {
        const rect = this.maskCanvas.getBoundingClientRect();
        const scaleX = this.maskCanvas.width / (rect.width || 1);
        const scaleY = this.maskCanvas.height / (rect.height || 1);
        return { x: (e.clientX - rect.left) * scaleX, y: (e.clientY - rect.top) * scaleY };
      };
      this.maskCanvas.addEventListener("pointerdown", (e) => {
        if (!this.hasImage) return;
        this.drawing = true;
        this.maskCanvas.setPointerCapture(e.pointerId);
        const p = getPos(e);
        this._paintDot(p.x, p.y);
      });
      this.maskCanvas.addEventListener("pointermove", (e) => {
        if (!this.drawing) return;
        const p = getPos(e);
        this._paintDot(p.x, p.y);
      });
      const stop = () => { this.drawing = false; };
      this.maskCanvas.addEventListener("pointerup", stop);
      this.maskCanvas.addEventListener("pointercancel", stop);
    }

    _paintDot(x, y) {
      this.maskCtx.fillStyle = this.eraser ? "#000000" : "#ffffff";
      this.maskCtx.beginPath();
      this.maskCtx.arc(x, y, this.brushSize / 2, 0, Math.PI * 2);
      this.maskCtx.fill();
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
          this.clearMask();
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
      return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          this.maskCtx.clearRect(0, 0, this.maskCanvas.width, this.maskCanvas.height);
          this.maskCtx.drawImage(img, 0, 0, this.maskCanvas.width, this.maskCanvas.height);
          this.hasImage = true;
          resolve({ width: img.width, height: img.height });
        };
        img.onerror = reject;
        img.src = dataUrl;
      });
    }

    clearMask() {
      this.maskCtx.fillStyle = "#000000";
      this.maskCtx.fillRect(0, 0, this.maskCanvas.width, this.maskCanvas.height);
    }

    exportMaskBase64() {
      if (!this.hasImage) return null;
      return this.maskCanvas.toDataURL("image/png").split(",")[1];
    }
  }

  window.MaskPainter = MaskPainter;
})();
