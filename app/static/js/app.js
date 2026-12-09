/* Swim Backup Timer PWA — Alpine.js components, Swim Time Formatter & PWA Registration */

window.__swimEditing = false;

window.getI18n = function () {
  if (window.__swimI18n) return window.__swimI18n;
  const fallback = {
    event_matched_prefix: "Matched: #",
    heat_singular: "heat",
    heat_plural: "heats",
    range_to: "to",
    selected_suffix: "selected",
    lane: "Lane",
    tap: "Tap",
    selected: "Selected",
    check_all: "Check All",
    uncheck_all: "Uncheck All",
    send_request_singular: "Send Backup Request (1 lane)",
    send_request_plural: "Send Backup Request ({n} lanes)",
    save_as_prefix: "Save as",
    preview_type_more: "type more",
    preview_invalid: "invalid",
    preview_sec_gt_59: "sec > 59",
    preview_gt_zero: "> 0.00",
    preview_gt_final: "> final"
  };
  const el = document.getElementById("i18n-data");
  if (el) {
    try {
      window.__swimI18n = Object.assign({}, fallback, JSON.parse(el.textContent || "{}"));
      return window.__swimI18n;
    } catch (_err) {
      // Fall through to defaults
    }
  }
  window.__swimI18n = fallback;
  return fallback;
};

document.addEventListener("focusin", (e) => {
  if (e.target && e.target.closest("[data-pause-poll]")) {
    window.__swimEditing = true;
  }
});

document.addEventListener("focusout", () => {
  setTimeout(() => {
    const active = document.activeElement;
    window.__swimEditing = Boolean(active && active.closest("[data-pause-poll]"));
  }, 120);
});

document.addEventListener("htmx:afterSwap", () => {
  const active = document.activeElement;
  window.__swimEditing = Boolean(active && active.closest("[data-pause-poll]"));
});

/**
 * Parse and preview swim times entered on a mobile numeric keypad.
 * Mirrors app/time_utils.py so timers see instant visual confirmation.
 */
window.parseSwimTimePreview = function (raw) {
  const i18n = window.getI18n();
  const cleaned = String(raw || "").trim().replace(/\s+/g, "");
  if (!cleaned) {
    return { state: "empty", text: "--.--", cs: null };
  }

  let minutes = 0;
  let seconds = 0;
  let centis = 0;

  const minSecMatch = cleaned.match(/^(\d{1,2}):(\d{1,2})(?:[.,](\d{1,2}))?$/);
  const secMatch = cleaned.match(/^(\d{1,2})[.,](\d{1,2})$/);
  const digitsMatch = cleaned.match(/^\d{1,6}$/);

  if (minSecMatch) {
    minutes = parseInt(minSecMatch[1], 10);
    seconds = parseInt(minSecMatch[2], 10);
    const c = minSecMatch[3] || "";
    centis = c.length === 1 ? parseInt(c, 10) * 10 : c.length === 2 ? parseInt(c, 10) : 0;
  } else if (secMatch) {
    seconds = parseInt(secMatch[1], 10);
    const c = secMatch[2];
    centis = c.length === 1 ? parseInt(c, 10) * 10 : parseInt(c, 10);
  } else if (digitsMatch) {
    if (cleaned.length < 3) {
      return { state: "typing", text: i18n.preview_type_more, cs: null };
    }
    const padded = cleaned.padStart(6, "0");
    minutes = parseInt(padded.slice(0, 2), 10);
    seconds = parseInt(padded.slice(2, 4), 10);
    centis = parseInt(padded.slice(4, 6), 10);
  } else {
    return { state: "invalid", text: i18n.preview_invalid, cs: null };
  }

  if (seconds >= 60) {
    return { state: "invalid", text: i18n.preview_sec_gt_59, cs: null };
  }

  const totalCs = (minutes * 60 + seconds) * 100 + centis;
  if (totalCs <= 0) {
    return { state: "invalid", text: i18n.preview_gt_zero, cs: null };
  }

  const totalSec = Math.floor(totalCs / 100);
  const cs = totalCs % 100;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  const formatted =
    mins > 0
      ? `${mins}:${String(secs).padStart(2, "0")}.${String(cs).padStart(2, "0")}`
      : `${secs}.${String(cs).padStart(2, "0")}`;

  return { state: "valid", text: formatted, cs: totalCs };
};

/**
 * Infer race distance in meters from an event name (e.g. "200m", "4x100m").
 */
window.inferDistanceMeters = function (eventName) {
  const text = String(eventName || "").trim();
  if (!text) return null;
  const relay = text.match(/\b(\d{1,2})\s*[x×]\s*(\d{2,4})\s*m\b/i);
  if (relay) {
    const total = parseInt(relay[1], 10) * parseInt(relay[2], 10);
    if (total >= 25 && total <= 10000) return total;
  }
  const single = text.match(/\b(\d{2,4})\s*m\b/i);
  if (single) {
    const dist = parseInt(single[1], 10);
    if (dist >= 25 && dist <= 10000) return dist;
  }
  return null;
};

/**
 * Alpine.js component for the Request Backup page.
 */
window.requestForm = function (eventsElementId, defaultLanes) {
  let eventsList = [];
  const dataEl = document.getElementById(eventsElementId);
  if (dataEl) {
    try {
      eventsList = JSON.parse(dataEl.textContent || "[]");
    } catch (_err) {
      eventsList = [];
    }
  }
  const initialNum =
    Array.isArray(eventsList) && eventsList.length > 0
      ? String(eventsList[0].event_number)
      : "1";

  return {
    i18n: window.getI18n(),
    events: Array.isArray(eventsList) ? eventsList : [],
    defaultLanes: defaultLanes || 8,
    isCustomEvent: !Array.isArray(eventsList) || eventsList.length === 0,
    eventNumberInput: initialNum,
    selectedEventNumber: Array.isArray(eventsList) && eventsList.length > 0 ? initialNum : "",
    customEventName: "",
    heatNumber: 1,
    selectedLanes: [],
    splitLanes: [],
    notes: "",

    get submitButtonLabel() {
      const n = this.selectedLanes.length;
      if (n === 1) return this.i18n.send_request_singular;
      return String(this.i18n.send_request_plural || "").replace("{n}", String(n));
    },

    get activeEvent() {
      if (this.isCustomEvent) return null;
      const cleaned = String(this.eventNumberInput || "").trim();
      if (!cleaned) return null;
      return (
        this.events.find((e) => String(e.event_number) === cleaned) || null
      );
    },

    get resolvedEventName() {
      if (this.activeEvent) return this.activeEvent.event_name;
      return this.customEventName.trim();
    },

    get maxHeats() {
      return this.activeEvent ? Math.max(1, Number(this.activeEvent.heats || 1)) : 99;
    },

    get laneCount() {
      if (this.activeEvent && this.activeEvent.lanes) {
        return Number(this.activeEvent.lanes);
      }
      return this.defaultLanes;
    },

    get laneNumbers() {
      return Array.from({ length: this.laneCount }, (_, i) => i + 1);
    },

    get nextCustomEventNumber() {
      if (!this.events.length) return "1";
      const maxNum = this.events.reduce(
        (max, ev) => Math.max(max, Number(ev.event_number) || 0),
        0
      );
      return String(Math.min(9999, maxNum + 1));
    },

    get resolvedDistanceM() {
      if (this.activeEvent && this.activeEvent.distance_m) {
        return Number(this.activeEvent.distance_m);
      }
      return window.inferDistanceMeters(this.resolvedEventName);
    },

    get supports100mSplit() {
      if (!this.activeEvent) return true;
      return this.resolvedDistanceM !== null && this.resolvedDistanceM >= 200;
    },

    get sortedSelectedLanes() {
      return [...this.selectedLanes].sort((a, b) => a - b);
    },

    onCustomNameInput() {
      if (!this.supports100mSplit) {
        this.splitLanes = [];
      }
    },

    onEventNumberInput() {
      const digits = String(this.eventNumberInput || "").replace(/[^0-9]/g, "");
      this.eventNumberInput = digits;
      if (this.isCustomEvent) {
        this.selectedEventNumber = "";
      } else {
        const matched = this.events.find((e) => String(e.event_number) === digits);
        this.selectedEventNumber = matched ? String(matched.event_number) : "";
      }
      this.onEventChange();
    },

    onEventSelectChange(val) {
      const chosen =
        val !== undefined ? String(val) : String(this.selectedEventNumber || "");
      this.selectedEventNumber = chosen;
      if (chosen) {
        this.isCustomEvent = false;
        this.eventNumberInput = chosen;
        this.customEventName = "";
      } else {
        this.isCustomEvent = true;
        this.eventNumberInput = this.nextCustomEventNumber;
        this.customEventName = "";
      }
      this.onEventChange();
    },

    stepEvent(delta) {
      if (!this.isCustomEvent && this.events.length > 0) {
        const curIdx = this.events.findIndex(
          (e) => String(e.event_number) === String(this.eventNumberInput)
        );
        if (curIdx >= 0) {
          const nextIdx = Math.max(0, Math.min(this.events.length - 1, curIdx + delta));
          this.eventNumberInput = String(this.events[nextIdx].event_number);
          this.selectedEventNumber = this.eventNumberInput;
          this.onEventChange();
          return;
        }
      }
      const current = parseInt(this.eventNumberInput || "0", 10) || 0;
      const next = Math.max(1, Math.min(9999, current + delta));
      this.eventNumberInput = String(next);
      this.onEventNumberInput();
    },

    onEventChange() {
      if (this.heatNumber > this.maxHeats) {
        this.heatNumber = 1;
      }
      // Trim selected lanes if new event has fewer lanes
      this.selectedLanes = this.selectedLanes.filter((l) => l <= this.laneCount);
      if (!this.supports100mSplit) {
        this.splitLanes = [];
      } else {
        this.splitLanes = this.splitLanes.filter((l) => this.selectedLanes.includes(l));
      }
    },

    stepHeat(delta) {
      const next = Number(this.heatNumber || 1) + delta;
      this.heatNumber = Math.max(1, Math.min(200, next));
    },

    toggleLane(lane) {
      const idx = this.selectedLanes.indexOf(lane);
      if (idx >= 0) {
        this.selectedLanes.splice(idx, 1);
        this.splitLanes = this.splitLanes.filter((l) => l !== lane);
      } else {
        this.selectedLanes.push(lane);
      }
    },

    selectAllLanes() {
      this.selectedLanes = [...this.laneNumbers];
    },

    clearLanes() {
      this.selectedLanes = [];
      this.splitLanes = [];
    },

    toggleSplit(lane) {
      if (!this.supports100mSplit) return;
      const idx = this.splitLanes.indexOf(lane);
      if (idx >= 0) {
        this.splitLanes.splice(idx, 1);
      } else {
        this.splitLanes.push(lane);
      }
    },

    toggleAllSplits() {
      if (!this.supports100mSplit) {
        this.splitLanes = [];
        return;
      }
      if (this.splitLanes.length === this.selectedLanes.length) {
        this.splitLanes = [];
      } else {
        this.splitLanes = [...this.selectedLanes];
      }
    },

    resetAfterSubmit() {
      this.selectedLanes = [];
      this.splitLanes = [];
      this.notes = "";
    }
  };
};

/**
 * Alpine.js component for each Capture Time card.
 */
window.captureCard = function (dataset) {
  const ds = dataset || {};
  return {
    i18n: window.getI18n(),
    finalRaw: ds.final || "",
    splitRaw: ds.split || "",
    resultCode: ds.code || "OK",
    requireSplit: ds.requireSplit === "true",

    get finalPreview() {
      return window.parseSwimTimePreview(this.finalRaw);
    },

    get splitPreview() {
      return window.parseSwimTimePreview(this.splitRaw);
    },

    get splitOrderError() {
      if (this.resultCode !== "OK") return false;
      if (this.finalPreview.cs && this.splitPreview.cs) {
        return this.splitPreview.cs > this.finalPreview.cs;
      }
      return false;
    },

    get canSubmit() {
      if (this.resultCode !== "OK") return true;
      if (this.finalPreview.state !== "valid") return false;
      if (this.requireSplit && this.splitPreview.state !== "valid") return false;
      if (this.splitRaw.trim() && this.splitPreview.state !== "valid") return false;
      if (this.splitOrderError) return false;
      return true;
    },

    sanitizeNumeric(val) {
      // Allow digits, colon, dot, comma for mobile numeric keypad & paste
      return String(val || "").replace(/[^0-9:.,]/g, "").slice(0, 10);
    }
  };
};

/**
 * Alpine.js component for PWA install prompt (Android/Desktop Chrome/Edge).
 */
window.pwaInstaller = function () {
  return {
    deferredPrompt: null,
    showBanner: false,
    isStandalone: false,

    init() {
      this.isStandalone =
        window.matchMedia("(display-mode: standalone)").matches ||
        window.navigator.standalone === true;

      window.addEventListener("beforeinstallprompt", (event) => {
        event.preventDefault();
        this.deferredPrompt = event;
        if (!this.isStandalone) {
          this.showBanner = true;
        }
      });

      window.addEventListener("appinstalled", () => {
        this.showBanner = false;
        this.deferredPrompt = null;
        this.isStandalone = true;
      });
    },

    async install() {
      if (!this.deferredPrompt) return;
      this.deferredPrompt.prompt();
      await this.deferredPrompt.userChoice;
      this.deferredPrompt = null;
      this.showBanner = false;
    }
  };
};

// Register PWA Service Worker
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {
      // Non-fatal on plain HTTP LAN testing before HTTPS/CA cert is enabled
    });
  });
}
