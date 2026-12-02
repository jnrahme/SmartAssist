"use strict";

(() => {
  const page = document.querySelector(".arch-page");
  const menu = document.querySelector(".arch-menu-toggle");
  const nav = document.getElementById("arch-nav");
  const tablist = document.querySelector(".arch-tabs");
  const tabs = [...tablist.querySelectorAll('[role="tab"]')];
  const panels = [...document.querySelectorAll(".arch-step")];
  const deck = document.querySelector(".arch-deck");
  const scene = document.querySelector(".arch-scene");
  const layerToggle = document.querySelector(".arch-layer-toggle");
  const next = document.querySelector(".arch-next");
  const progress = document.querySelector(".arch-progress");
  const status = document.getElementById("arch-status");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)");
  let activeStep = 0;
  let panelAnimation;

  function closeMenu() {
    menu.setAttribute("aria-expanded", "false");
    nav.classList.remove("is-open");
  }

  menu.addEventListener("click", () => {
    const open = menu.getAttribute("aria-expanded") !== "true";
    menu.setAttribute("aria-expanded", String(open));
    nav.classList.toggle("is-open", open);
  });
  nav.addEventListener("click", (event) => {
    if (event.target.closest("a")) closeMenu();
  });
  document.addEventListener("keydown", (event) => {
    if (
      event.key === "Escape" &&
      menu.getAttribute("aria-expanded") === "true"
    ) {
      closeMenu();
      menu.focus();
    }
  });

  function cancelPanelAnimation() {
    if (panelAnimation) {
      panelAnimation.cancel();
      panelAnimation = undefined;
    }
  }

  function selectStep(
    index,
    { focus = false, animate = false, announce = true } = {},
  ) {
    cancelPanelAnimation();
    page.classList.toggle("arch-instant", !animate || reduceMotion.matches);
    activeStep = index;
    tabs.forEach((tab, tabIndex) => {
      const selected = tabIndex === index;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panels[tabIndex].hidden = !selected;
    });
    deck.dataset.phase = String(index);
    deck.dataset.expanded = "false";
    layerToggle.setAttribute("aria-pressed", "false");
    layerToggle.textContent = "Separate the memory layers";
    next.textContent =
      index === tabs.length - 1 ? "Replay walkthrough" : "Next step";
    progress.textContent = `${index + 1} / ${tabs.length}`;
    if (focus) tabs[index].focus();
    if (announce)
      status.textContent = `Step ${index + 1} of ${tabs.length}. ${panels[index].querySelector("h3").textContent}`;

    // State and accessible content update immediately; motion is optional polish.
    if (
      animate &&
      !reduceMotion.matches &&
      typeof panels[index].animate === "function"
    ) {
      panelAnimation = panels[index].animate(
        [
          { opacity: 0.45, transform: "translateY(5px)" },
          { opacity: 1, transform: "translateY(0)" },
        ],
        { duration: 180, easing: "cubic-bezier(0.23, 1, 0.32, 1)" },
      );
      panelAnimation.finished.catch(() => {});
    }
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", (event) =>
      selectStep(index, { animate: event.detail > 0 }),
    );
    tab.addEventListener("keydown", (event) => {
      let nextIndex;
      if (event.key === "ArrowRight") nextIndex = (index + 1) % tabs.length;
      else if (event.key === "ArrowLeft")
        nextIndex = (index - 1 + tabs.length) % tabs.length;
      else if (event.key === "Home") nextIndex = 0;
      else if (event.key === "End") nextIndex = tabs.length - 1;
      if (nextIndex !== undefined) {
        event.preventDefault();
        selectStep(nextIndex, { focus: true });
      }
    });
  });

  next.addEventListener("click", (event) => {
    selectStep((activeStep + 1) % tabs.length, { animate: event.detail > 0 });
  });
  layerToggle.addEventListener("click", (event) => {
    page.classList.toggle(
      "arch-instant",
      event.detail === 0 || reduceMotion.matches,
    );
    const expanded = layerToggle.getAttribute("aria-pressed") !== "true";
    layerToggle.setAttribute("aria-pressed", String(expanded));
    deck.dataset.expanded = String(expanded);
    layerToggle.textContent = expanded
      ? "Bring the layers together"
      : "Separate the memory layers";
    status.textContent = expanded
      ? "Layers separated: the project rule, past correction, and task context have different roles. Their descriptions follow the walkthrough."
      : "Memory layers brought together.";
  });

  function updateMotionPreference() {
    cancelPanelAnimation();
    page.classList.toggle("arch-static-motion", reduceMotion.matches);
  }
  reduceMotion.addEventListener("change", updateMotionPreference);
  finePointer.addEventListener("change", cancelPanelAnimation);

  // Measure only when card layout changes, never while animating. Text zoom and
  // narrow layouts need more room between the separated, readable layers.
  function sizeMemoryLayers() {
    const height = Math.max(
      ...[...deck.children].map((layer) => layer.offsetHeight),
    );
    scene.style.setProperty("--arch-card-height", `${height}px`);
    scene.style.setProperty("--arch-layer-gap", `${height + 30}px`);
  }
  if (typeof ResizeObserver === "function") {
    const layerObserver = new ResizeObserver(sizeMemoryLayers);
    [...deck.children].forEach((layer) => layerObserver.observe(layer));
  } else {
    window.addEventListener("resize", sizeMemoryLayers);
  }
  if (document.fonts) document.fonts.ready.then(sizeMemoryLayers);

  panels.forEach((panel, index) => {
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tabs[index].id);
    panel.tabIndex = 0;
  });
  selectStep(0, { announce: false });
  page.classList.add("arch-enhanced");
  document.documentElement.classList.add("js-enabled");
  const header = document.querySelector(".site-header");
  const syncHeader = () =>
    header.classList.toggle("is-scrolled", window.scrollY > 8);
  syncHeader();
  window.addEventListener("scroll", syncHeader, { passive: true });
  if (!reduceMotion.matches && "IntersectionObserver" in window) {
    const nodes = document.querySelectorAll(".section, .arch-intro, .arch-closing");
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          entry.target.classList.add("is-in");
          observer.unobserve(entry.target);
        });
      },
      { threshold: 0.12, rootMargin: "0px 0px -8% 0px" },
    );
    nodes.forEach((node) => {
      node.classList.add("reveal");
      const rect = node.getBoundingClientRect();
      if (rect.top < window.innerHeight * 0.92 && rect.bottom > 0) {
        node.classList.add("is-in");
      } else observer.observe(node);
    });
  }
  [
    menu,
    tablist,
    layerToggle,
    document.querySelector(".arch-step-actions"),
  ].forEach((control) => {
    control.hidden = false;
  });
  updateMotionPreference();
  sizeMemoryLayers();

  let sceneYaw = 0;
  let scenePitch = 0;
  let sceneFrame = 0;
  let sceneVisible = true;
  let pointerSteers = false;
  const narrowScene = window.matchMedia("(max-width: 760px)");

  function paintDeck() {
    if (reduceMotion.matches) {
      deck.style.removeProperty("--arch-yaw");
      deck.style.removeProperty("--arch-pitch");
      return;
    }
    deck.style.setProperty("--arch-yaw", `${sceneYaw.toFixed(2)}deg`);
    deck.style.setProperty("--arch-pitch", `${scenePitch.toFixed(2)}deg`);
  }

  function stopScene() {
    if (sceneFrame) cancelAnimationFrame(sceneFrame);
    sceneFrame = 0;
  }

  function sceneTick(now) {
    sceneFrame = 0;
    if (reduceMotion.matches || document.hidden || !sceneVisible || narrowScene.matches) {
      return;
    }
    if (!pointerSteers) {
      sceneYaw = Math.sin(now / 2200) * 6;
      scenePitch = Math.sin(now / 3100) * 3;
      paintDeck();
    }
    sceneFrame = requestAnimationFrame(sceneTick);
  }

  function startScene() {
    if (
      sceneFrame ||
      reduceMotion.matches ||
      narrowScene.matches ||
      document.hidden ||
      !sceneVisible
    ) {
      return;
    }
    sceneFrame = requestAnimationFrame(sceneTick);
  }

  if ("IntersectionObserver" in window) {
    const sceneObserver = new IntersectionObserver(
      (entries) => {
        sceneVisible = entries.some((entry) => entry.isIntersecting);
        if (sceneVisible) startScene();
        else stopScene();
      },
      { threshold: 0.12 },
    );
    sceneObserver.observe(scene);
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopScene();
    else startScene();
  });
  function settleScene() {
    pointerSteers = false;
    if (reduceMotion.matches || narrowScene.matches) {
      stopScene();
      sceneYaw = 0;
      scenePitch = 0;
      paintDeck();
      return;
    }
    startScene();
  }
  reduceMotion.addEventListener("change", settleScene);
  narrowScene.addEventListener("change", settleScene);
  scene.addEventListener(
    "pointermove",
    (event) => {
      if (
        reduceMotion.matches ||
        !finePointer.matches ||
        event.pointerType === "touch"
      ) {
        return;
      }
      const bounds = scene.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      pointerSteers = true;
      const x = (event.clientX - bounds.left) / bounds.width - 0.5;
      const y = (event.clientY - bounds.top) / bounds.height - 0.5;
      sceneYaw = x * 12;
      scenePitch = -y * 8;
      paintDeck();
    },
    { passive: true },
  );
  scene.addEventListener("pointerleave", () => {
    pointerSteers = false;
  });

  document.querySelectorAll(".depth-card").forEach((card) => {
    const reset = () => {
      ["--ry", "--rx", "--sx", "--sy", "--px", "--py"].forEach((name) => {
        card.style.removeProperty(name);
      });
    };
    card.addEventListener(
      "pointermove",
      (event) => {
        if (
          reduceMotion.matches ||
          !finePointer.matches ||
          event.pointerType === "touch"
        ) {
          return;
        }
        const bounds = card.getBoundingClientRect();
        if (!bounds.width || !bounds.height) return;
        const x = Math.max(
          -0.5,
          Math.min(0.5, (event.clientX - bounds.left) / bounds.width - 0.5),
        );
        const y = Math.max(
          -0.5,
          Math.min(0.5, (event.clientY - bounds.top) / bounds.height - 0.5),
        );
        card.style.setProperty("--ry", `${(x * 7).toFixed(2)}deg`);
        card.style.setProperty("--rx", `${(-y * 6).toFixed(2)}deg`);
        card.style.setProperty("--px", `${(x * -6).toFixed(1)}px`);
        card.style.setProperty("--py", `${(y * -4).toFixed(1)}px`);
      },
      { passive: true },
    );
    card.addEventListener("pointerleave", reset);
    card.addEventListener("pointercancel", reset);
  });
  startScene();
})();
