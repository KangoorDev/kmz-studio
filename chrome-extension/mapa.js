(() => {
  const params = new URLSearchParams(location.search);
  if (params.get("kmz_split") !== "1" || params.get("map_action") !== "pano") return;
  const mode=params.get("kmz_window") || (params.get("kmz_right")==="1" ? "right" : "tab");
  if (mode!=="tab") chrome.runtime.sendMessage({mode}).catch(()=>{});
  const ratio=params.get("kmz_ratio") || "1";
  if (ratio==="4") return;
  const fraction=ratio==="2" ? .70 : .50;
  // Google rewrites the URL after navigation. Only act on the original request.
  let attempts = 0, expandedAt = 0, stable = 0, drags = 0;
  const stop = () => {
    clearInterval(timer);
    document.removeEventListener("pointerdown", onInput, true);
  };
  function onInput(event) {
    if (event.isTrusted) stop();
  }

  function adjust(handle, rect) {
    const x = Math.round(rect.left + rect.width / 2);
    const y = Math.round(rect.top + rect.height / 2);
    const goal = Math.round(innerHeight * fraction);
    const send = (type, clientY) => {
      const init = {view: window, bubbles: true, cancelable: true, clientX: x,
        clientY, button: 0, buttons: type === "up" ? 0 : 1};
      handle.dispatchEvent(new PointerEvent("pointer" + type, {...init,
        pointerType: "mouse", pointerId: 1, isPrimary: true}));
      handle.dispatchEvent(new MouseEvent("mouse" + type, init));
    };
    send("down", y);
    send("move", y + Math.sign(goal - y) * 5);
    send("move", goal);
    send("up", goal);
  }

  const timer = setInterval(() => {
    if (++attempts > 120) return stop();
    if (document.hidden) return;
    if (ratio==="3") {
      const minimize=document.querySelector('[aria-label="Minimalizuj"],[aria-label="Minimize"]');
      if (minimize) { minimize.click(); stop(); }
      return;
    }
    const handles = document.querySelectorAll('[role="slider"],input[type="range"]');
    for (const handle of handles) {
      const r = handle.getBoundingClientRect();
      if (!r.width || !r.height || Math.abs(r.left + r.width/2 - innerWidth/2) > 85 ||
          r.top < innerHeight*.1 || r.bottom > innerHeight*.95) continue;
      const label = handle.getAttribute("aria-label") || handle.title || "";
      if (!/zmień rozmiar|resize|rozmiar mapy/i.test(label) &&
          !document.querySelector('[aria-label="Minimalizuj"],[aria-label="Minimize"]')) continue;
      if (Math.abs(r.top + r.height/2 - innerHeight*fraction) <= 5) {
        if (++stable >= 3) stop();
        return;
      }
      stable = 0;
      if (Date.now() - expandedAt < 800) return;
      if (++drags > 4) return stop();
      adjust(handle, r);
      expandedAt = Date.now();
      return;
    }
    if (Date.now() - expandedAt < 1800) return;
    const maps = document.querySelectorAll('[aria-label="Interaktywna mapa"],[aria-label="Interactive map"]');
    for (const map of maps) {
      const r = map.getBoundingClientRect();
      if (r.width < 40 || r.height < 30 || r.left > innerWidth*.3 ||
          r.bottom < innerHeight*.6 || r.width > innerWidth*.75) continue;
      for (const button of document.querySelectorAll('[aria-label="Rozwiń"],[aria-label="Expand"]')) {
        const b = button.getBoundingClientRect();
        if (button.disabled || !b.width || !b.height || b.left < r.left-30 || b.right > r.right+30 ||
            b.top < r.top-30 || b.bottom > r.bottom+30) continue;
        expandedAt = Date.now();
        button.click();
        return;
      }
    }
  }, 300);
  document.addEventListener("pointerdown", onInput, true);
  window.addEventListener("pagehide", stop, {once:true});
})();
