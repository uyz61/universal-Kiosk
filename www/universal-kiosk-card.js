/**
 * Universal Kiosk Wall-Tablet Card & Runtime Engine
 * Supports Front-Camera Motion Wake, Volume/Chime, Auto-Return Home, and Pixel-Shift.
 */
class UniversalKioskCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._pixelOffset = { x: 0, y: 0 };
    this._idleSeconds = 0;
    this._screensaverActive = false;
    this._lastCameraWakeAt = 0;
    this._prevFrame = null;
    this._volume = 65;
    this._muted = false;
    this._cameraActive = false;
    this._boundActivity = this._resetIdle.bind(this);
  }

  setConfig(config) {
    if (!config.tablet_id) {
      throw new Error("universal-kiosk-card: 'tablet_id' alanı zorunludur.");
    }
    this._config = {
      tablet_id: config.tablet_id,
      default_dashboard_path: config.default_dashboard_path ?? "/lovelace-wall/0",
      hide_sidebar: config.hide_sidebar ?? true,
      hide_header: config.hide_header ?? true,
      burn_in_protection: config.burn_in_protection ?? true,
      pixel_shift_interval_sec: config.pixel_shift_interval_sec ?? 180,
      screensaver_timeout_sec: config.screensaver_timeout_sec ?? 180,
      no_motion_screensaver: config.no_motion_screensaver ?? true,
      auto_aspect_ratio: config.auto_aspect_ratio ?? true,
      auto_return_sec: config.auto_return_sec ?? 120,
      camera_wake: config.camera_wake ?? true,
      camera_sensitivity: config.camera_sensitivity ?? 65,
      camera_cooldown_sec: config.camera_cooldown_sec ?? 15,
      chime_on_wake: config.chime_on_wake ?? true,
      touch_target_px: config.touch_target_px ?? 48,
      disable_pinch_zoom: config.disable_pinch_zoom ?? true,
      ...config,
    };
    this._aspectRatioLabel = this._detectScreenAspectRatio();
    this._boundResize = () => {
      this._aspectRatioLabel = this._detectScreenAspectRatio();
      this._updateEntityValues();
    };
    this._applyWallOptimizations();
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._subscribed && hass?.connection) {
      this._subscribed = true;
      hass.connection.subscribeEvents((ev) => {
        if (ev?.data?.tablet_id === this._config.tablet_id) {
          this._handleRemoteCommand(ev.data);
        }
      }, "universal_kiosk_command");
      this._startHeartbeat();
    }
    this._updateEntityValues();
  }

  connectedCallback() {
    ["pointerdown", "touchstart", "keydown"].forEach((evt) =>
      window.addEventListener(evt, this._boundActivity, { passive: true })
    );
    if (this._boundResize) {
      window.addEventListener("resize", this._boundResize);
      window.addEventListener("orientationchange", this._boundResize);
    }
    this._idleTimer = setInterval(() => {
      this._idleSeconds += 1;
      if (
        this._config?.no_motion_screensaver &&
        this._config?.screensaver_timeout_sec > 0 &&
        this._idleSeconds >= this._config.screensaver_timeout_sec &&
        !this._screensaverActive
      ) {
        this._screensaverActive = true;
        this._renderScreensaver();
      }
      if (
        this._config?.auto_return_sec > 0 &&
        this._idleSeconds >= this._config.auto_return_sec &&
        window.location.pathname !== this._config.default_dashboard_path
      ) {
        history.pushState(null, "", this._config.default_dashboard_path);
        window.dispatchEvent(new Event("location-changed"));
      }
    }, 1000);

    if (this._config?.burn_in_protection) {
      this._pixelTimer = setInterval(() => {
        const offsets = [-2, -1, 0, 1, 2];
        this._pixelOffset = {
          x: offsets[Math.floor(Math.random() * offsets.length)],
          y: offsets[Math.floor(Math.random() * offsets.length)],
        };
        document.documentElement.style.transform = `translate(${this._pixelOffset.x}px, ${this._pixelOffset.y}px)`;
      }, (this._config.pixel_shift_interval_sec || 180) * 1000);
    }

    if (this._config?.camera_wake) {
      this._startCameraMotionDetector();
    }
  }

  disconnectedCallback() {
    ["pointerdown", "touchstart", "keydown"].forEach((evt) =>
      window.removeEventListener(evt, this._boundActivity)
    );
    if (this._boundResize) {
      window.removeEventListener("resize", this._boundResize);
      window.removeEventListener("orientationchange", this._boundResize);
    }
    clearInterval(this._idleTimer);
    clearInterval(this._pixelTimer);
    clearInterval(this._heartbeatTimer);
    clearInterval(this._cameraTimer);
    if (this._cameraStream) {
      this._cameraStream.getTracks().forEach((t) => t.stop());
    }
    document.documentElement.style.transform = "";
  }

  _detectScreenAspectRatio() {
    const w = window.innerWidth || window.screen.width || 1920;
    const h = window.innerHeight || window.screen.height || 1080;
    const gcd = (a, b) => (b === 0 ? a : gcd(b, a % b));
    const d = gcd(w, h);
    let rw = Math.round(w / d);
    let rh = Math.round(h / d);
    const ratio = w / h;
    let label = `${rw}:${rh}`;
    if (Math.abs(ratio - 16 / 9) < 0.04) label = "16:9";
    else if (Math.abs(ratio - 16 / 10) < 0.04) label = "16:10";
    else if (Math.abs(ratio - 3 / 2) < 0.04) label = "3:2";
    else if (Math.abs(ratio - 4 / 3) < 0.04) label = "4:3";
    else if (Math.abs(ratio - 9 / 16) < 0.04) label = "9:16";

    if (this._config?.auto_aspect_ratio) {
      const cols = w < h ? 2 : ratio >= 1.7 ? 4 : 3;
      document.documentElement.style.setProperty("--kiosk-aspect-ratio", label);
      document.documentElement.style.setProperty("--kiosk-grid-cols", String(cols));
    }
    return `${label} (${w}x${h})`;
  }

  async _startCameraMotionDetector() {
    if (!navigator.mediaDevices?.getUserMedia || this._cameraActive) return;
    try {
      this._cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 160 }, height: { ideal: 120 } },
        audio: false,
      });
      this._cameraActive = true;
      const video = document.createElement("video");
      video.muted = true;
      video.playsInline = true;
      video.srcObject = this._cameraStream;
      await video.play();

      const canvas = document.createElement("canvas");
      canvas.width = 32;
      canvas.height = 24;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });

      this._cameraTimer = setInterval(() => {
        if (!ctx || video.readyState < 2) return;
        ctx.drawImage(video, 0, 0, 32, 24);
        const frame = ctx.getImageData(0, 0, 32, 24).data;
        if (this._prevFrame) {
          let diffSum = 0;
          for (let i = 0; i < frame.length; i += 4) {
            const lumNow = (frame[i] + frame[i + 1] + frame[i + 2]) / 3;
            const lumPrev = (this._prevFrame[i] + this._prevFrame[i + 1] + this._prevFrame[i + 2]) / 3;
            if (Math.abs(lumNow - lumPrev) > 22) diffSum += 1;
          }
          const changedRatio = (diffSum / (32 * 24)) * 100;
          const threshold = Math.max(2, 32 - (this._config.camera_sensitivity || 65) * 0.28);
          const nowMs = Date.now();
          if (
            changedRatio >= threshold &&
            nowMs - this._lastCameraWakeAt > (this._config.camera_cooldown_sec || 15) * 1000
          ) {
            this._lastCameraWakeAt = nowMs;
            this._onCameraMotionDetected();
          }
        }
        this._prevFrame = new Uint8ClampedArray(frame);
      }, 400);
    } catch (_) {
      this._cameraActive = false;
    }
  }

  async _onCameraMotionDetected() {
    const wasAsleep = this._screensaverActive;
    this._resetIdle();
    if (wasAsleep && this._config.chime_on_wake && !this._muted) {
      this._playChime();
    }
    if (this._hass) {
      try {
        await this._hass.callApi("POST", "universal_kiosk/heartbeat", {
          tablet_id: this._config.tablet_id,
          camera_motion: true,
          screen_on: true,
        });
        setTimeout(() => {
          this._hass?.callApi("POST", "universal_kiosk/heartbeat", {
            tablet_id: this._config.tablet_id,
            camera_motion: false,
          }).catch(() => {});
        }, 4000);
      } catch (_) {}
    }
  }

  _playChime() {
    if (this._muted) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(587.33, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.14);
      gain.gain.setValueAtTime(Math.max(0.02, (this._volume / 100) * 0.18), ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.36);
    } catch (_) {}
  }

  _resetIdle() {
    this._idleSeconds = 0;
    if (this._screensaverActive) {
      this._screensaverActive = false;
      this._renderScreensaver();
    }
  }

  _applyWallOptimizations() {
    if (this._config.disable_pinch_zoom) {
      document.documentElement.style.touchAction = "pan-x pan-y";
      document.documentElement.style.userSelect = "none";
      document.documentElement.style.webkitUserSelect = "none";
    }
    if (this._config.hide_header || this._config.hide_sidebar) {
      const styleId = "universal-kiosk-wall-css";
      if (!document.getElementById(styleId)) {
        const style = document.createElement("style");
        style.id = styleId;
        style.textContent = `
          ${this._config.hide_header ? "app-header, .header { display: none !important; }" : ""}
          ${this._config.hide_sidebar ? "ha-drawer::part(drawer), app-drawer { display: none !important; }" : ""}
        `;
        document.head.appendChild(style);
      }
    }
  }

  async _startHeartbeat() {
    const sendPing = async () => {
      if (!this._hass) return;
      let battery = 100;
      let charging = true;
      if (navigator.getBattery) {
        try {
          const b = await navigator.getBattery();
          battery = Math.round(b.level * 100);
          charging = b.charging;
        } catch (_) {}
      }
      try {
        await this._hass.callApi("POST", "universal_kiosk/heartbeat", {
          tablet_id: this._config.tablet_id,
          battery,
          charging,
          screen_on: !this._screensaverActive,
          volume: this._volume,
          muted: this._muted,
          aspect_ratio: this._aspectRatioLabel || "16:9",
          current_url: window.location.pathname,
        });
      } catch (_) {}
    };
    await sendPing();
    this._heartbeatTimer = setInterval(sendPing, 60000);
  }

  _handleRemoteCommand(data) {
    if (data.command === "reload_dashboard") {
      window.location.reload();
    } else if (data.command === "navigate" && data.url) {
      history.pushState(null, "", data.url);
      window.dispatchEvent(new Event("location-changed"));
    } else if (data.command === "screen_on") {
      this._resetIdle();
    } else if (data.command === "screen_off") {
      this._screensaverActive = true;
      this._renderScreensaver();
    } else if (data.command === "play_chime") {
      this._playChime();
    } else if (data.command === "set_volume" && typeof data.volume === "number") {
      this._volume = data.volume;
      this._updateVolumeDisplay();
    } else if (data.command === "mute") {
      this._muted = true;
      this._updateVolumeDisplay();
    } else if (data.command === "unmute") {
      this._muted = false;
      this._updateVolumeDisplay();
    }
  }

  _updateVolumeDisplay() {
    const volEl = this.shadowRoot?.getElementById("vol-val");
    const muteBtn = this.shadowRoot?.getElementById("btn-mute");
    if (volEl) volEl.textContent = this._muted ? "Sessiz" : `%${this._volume}`;
    if (muteBtn) muteBtn.textContent = this._muted ? "Sesi Aç" : "Sessize Al";
  }

  _updateEntityValues() {
    const el = this.shadowRoot?.getElementById("kiosk-status-line");
    if (!el || !this._hass) return;
    const batteryEntity = this._hass.states[`sensor.${this._config.tablet_id}_pil_seviyesi`];
    const batText = batteryEntity ? `${batteryEntity.state}%` : "AC Güç";
    const camText = this._cameraActive ? "Kamera Algılama Açık" : "Dokunmatik Mod";
    const ratioText = this._aspectRatioLabel ? ` · ${this._aspectRatioLabel}` : "";
    el.textContent = `${camText}${ratioText} · Pil: ${batText}`;
  }

  _renderScreensaver() {
    const overlay = this.shadowRoot?.getElementById("screensaver-overlay");
    if (!overlay) return;
    overlay.style.display = this._screensaverActive ? "flex" : "none";
    if (this._screensaverActive) {
      const now = new Date();
      overlay.querySelector(".clock").textContent = now.toLocaleTimeString("tr-TR", {
        hour: "2-digit",
        minute: "2-digit",
      });
    }
  }

  _render() {
    const minH = this._config.touch_target_px || 48;
    const localSettingsUrl = "http://127.0.0.1:8765/settings";
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; font-family: system-ui, -apple-system, sans-serif; }
        .card {
          background: var(--ha-card-background, #0f172a);
          color: var(--primary-text-color, #f8fafc);
          border: 1px solid rgba(148, 163, 184, 0.2);
          border-radius: 14px;
          padding: 16px;
        }
        .header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; gap: 8px; }
        .title { font-size: 16px; font-weight: 600; }
        .meta { font-size: 12px; opacity: 0.72; }
        .actions { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
        .audio-row { display: flex; align-items: center; gap: 10px; margin-top: 12px; }
        .audio-row input[type=range] { flex: 1; height: 32px; accent-color: #0284c7; }
        .settings-panel {
          display: none; margin-top: 12px; padding-top: 12px;
          border-top: 1px solid rgba(148, 163, 184, 0.2);
          gap: 10px; flex-direction: column;
        }
        .settings-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 13px; }
        button {
          min-height: ${minH}px;
          border-radius: 10px;
          border: 1px solid rgba(148, 163, 184, 0.25);
          background: rgba(30, 41, 59, 0.85);
          color: #f8fafc;
          font-size: 13px;
          font-weight: 600;
          padding: 0 12px;
          cursor: pointer;
        }
        button.primary { background: #0284c7; border-color: #0284c7; }
        button:active { opacity: 0.85; }
        #screensaver-overlay {
          position: fixed; inset: 0; z-index: 99999;
          background: #020617; color: #cbd5e1;
          display: none; flex-direction: column; align-items: center; justify-content: center;
        }
        #screensaver-overlay .clock { font-size: 72px; font-weight: 600; font-variant-numeric: tabular-nums; }
        #screensaver-overlay .hint { font-size: 13px; opacity: 0.55; margin-top: 10px; }
      </style>
      <div class="card">
        <div class="header">
          <div class="title">Salon Duvar Tableti</div>
          <div id="kiosk-status-line" class="meta">Duvar Modu Hazır</div>
        </div>
        <div class="actions">
          <button id="btn-reload">Panoyu Yenile</button>
          <button id="btn-dim">Ekran Koruyucu</button>
          <button id="btn-wake">Tam Parlaklık</button>
          <button id="btn-settings">Tablet Ayarları</button>
        </div>
        <div class="audio-row">
          <button id="btn-mute">Sessize Al</button>
          <input id="vol-slider" type="range" min="0" max="100" value="${this._volume}" />
          <span id="vol-val" style="font-size:12px;min-width:44px;text-align:right;font-variant-numeric:tabular-nums;">%${this._volume}</span>
          <button id="btn-chime">Uyarı Sesi</button>
        </div>
        <div id="quick-settings" class="settings-panel">
          <div class="settings-row">
            <span>Parlaklık Ayarı</span>
            <input id="br-slider" type="range" min="10" max="100" value="85" style="flex:1;accent-color:#0284c7" />
          </div>
          <div class="settings-row">
            <button id="btn-win-settings" class="primary" style="flex:1">Windows Ayar Sayfasını Aç</button>
            <button id="btn-close-settings">Kapat</button>
          </div>
        </div>
      </div>
      <div id="screensaver-overlay">
        <div class="clock">00:00</div>
        <div class="hint">Uyandırmak için kameranın önünden geçin veya ekrana dokunun</div>
      </div>
    `;

    this.shadowRoot.getElementById("btn-reload").onclick = () => window.location.reload();
    this.shadowRoot.getElementById("btn-dim").onclick = () => {
      this._screensaverActive = true;
      this._renderScreensaver();
    };
    this.shadowRoot.getElementById("btn-wake").onclick = () => {
      this._hass?.callService("universal_kiosk", "set_brightness", {
        tablet_id: this._config.tablet_id,
        brightness: 85,
      });
    };
    const settingsPanel = this.shadowRoot.getElementById("quick-settings");
    this.shadowRoot.getElementById("btn-settings").onclick = () => {
      settingsPanel.style.display = settingsPanel.style.display === "flex" ? "none" : "flex";
    };
    this.shadowRoot.getElementById("btn-close-settings").onclick = () => {
      settingsPanel.style.display = "none";
    };
    this.shadowRoot.getElementById("btn-win-settings").onclick = () => {
      window.location.href = localSettingsUrl;
    };
    this.shadowRoot.getElementById("br-slider").onchange = (e) => {
      this._hass?.callService("universal_kiosk", "set_brightness", {
        tablet_id: this._config.tablet_id,
        brightness: Number(e.target.value),
      });
    };
    this.shadowRoot.getElementById("btn-chime").onclick = () => this._playChime();
    this.shadowRoot.getElementById("btn-mute").onclick = () => {
      this._muted = !this._muted;
      this._updateVolumeDisplay();
      this._hass?.callService("universal_kiosk", this._muted ? "mute" : "unmute", {
        tablet_id: this._config.tablet_id,
      });
    };
    this.shadowRoot.getElementById("vol-slider").onchange = (e) => {
      this._volume = Number(e.target.value);
      this._updateVolumeDisplay();
      this._hass?.callService("universal_kiosk", "set_volume", {
        tablet_id: this._config.tablet_id,
        volume: this._volume,
      });
    };
    this.shadowRoot.getElementById("screensaver-overlay").onclick = () => this._resetIdle();
  }
}

customElements.define("universal-kiosk-card", UniversalKioskCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "universal-kiosk-card",
  name: "Universal Kiosk Duvar Kartı",
  description: "Kamera hareket uyandırma, ses kontrolü, ekran yanması ve kiosk kartı.",
});
