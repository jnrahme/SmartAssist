"use strict";

// Enhance the readable static page; all install instructions remain visible without JS.
document.documentElement.classList.add("js-enabled");
const siteHeader = document.querySelector(".site-header");
function syncHeader() {
  siteHeader.classList.toggle("is-scrolled", window.scrollY > 8);
}
syncHeader();
window.addEventListener("scroll", syncHeader, { passive: true });

const revealQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
if (!revealQuery.matches && "IntersectionObserver" in window) {
  const revealNodes = document.querySelectorAll(
    ".section, .agent-strip, .closing-section, .site-footer",
  );
  const revealObserver = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add("is-in");
        revealObserver.unobserve(entry.target);
      });
    },
    { threshold: 0.14, rootMargin: "0px 0px -8% 0px" },
  );
  revealNodes.forEach((node) => {
    node.classList.add("reveal");
    const rect = node.getBoundingClientRect();
    if (rect.top < window.innerHeight * 0.92 && rect.bottom > 0) {
      node.classList.add("is-in");
    } else {
      revealObserver.observe(node);
    }
  });
}

const menuButton = document.querySelector(".menu-toggle");
const mainNav = document.querySelector("#main-nav");
function closeMenu() {
  mainNav.classList.remove("is-open");
  menuButton.setAttribute("aria-expanded", "false");
}
menuButton.addEventListener("click", () => {
  const open = menuButton.getAttribute("aria-expanded") !== "true";
  menuButton.setAttribute("aria-expanded", String(open));
  mainNav.classList.toggle("is-open", open);
});
mainNav.addEventListener("click", (event) => {
  if (event.target.closest("a")) closeMenu();
});
document.addEventListener("keydown", (event) => {
  if (
    event.key === "Escape" &&
    menuButton.getAttribute("aria-expanded") === "true"
  ) {
    closeMenu();
    menuButton.focus();
  }
});

// Keyboard navigation follows the WAI-ARIA tabs pattern (manual selection is not needed).
function wireTabs(container, onSelect) {
  const tabs = [...container.querySelectorAll('[role="tab"]')];
  function select(tab, focus, input = "programmatic") {
    const changed = tab.getAttribute("aria-selected") !== "true";
    tabs.forEach((item) => {
      const active = item === tab;
      item.setAttribute("aria-selected", String(active));
      item.tabIndex = active ? 0 : -1;
    });
    onSelect(tab, { input, changed });
    if (focus) tab.focus();
  }
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", (event) =>
      select(tab, false, event.detail === 0 ? "keyboard" : "pointer"),
    );
    tab.addEventListener("keydown", (event) => {
      const vertical =
        container.getAttribute("aria-orientation") === "vertical";
      let next;
      if (event.key === "Home") next = 0;
      else if (event.key === "End") next = tabs.length - 1;
      else if (
        event.key === "ArrowRight" ||
        (vertical && event.key === "ArrowDown")
      )
        next = (index + 1) % tabs.length;
      else if (
        event.key === "ArrowLeft" ||
        (vertical && event.key === "ArrowUp")
      )
        next = (index - 1 + tabs.length) % tabs.length;
      if (next !== undefined) {
        event.preventDefault();
        select(tabs[next], true, "keyboard");
      }
    });
  });
  return { select, tabs };
}

// Motion is limited to the two explanatory demos. State never waits for an exit.
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)");
const motionTokens = getComputedStyle(document.documentElement);
const motionEase = motionTokens.getPropertyValue("--ease-out").trim();
const runningAnimations = new Map();

function prepareMotion(elements) {
  // Read the whole batch before canceling animations or changing content.
  const snapshots = elements.map((element) => {
    const animation = runningAnimations.get(element);
    const style = animation ? getComputedStyle(element) : null;
    return {
      element,
      interrupted: Boolean(animation),
      opacity: style ? style.opacity : null,
      transform: style ? style.transform : null,
    };
  });
  snapshots.forEach(({ element }) => {
    runningAnimations.get(element)?.cancel();
    runningAnimations.delete(element);
  });
  return snapshots;
}

function revealMotion(snapshot, { input, duration = 200, delay = 0, x = 0 }) {
  const { element, interrupted, opacity, transform } = snapshot;
  if (input === "keyboard" || reducedMotion.matches || !element.animate) return;
  const from = { opacity: interrupted ? opacity : 0.72 };
  const to = { opacity: 1 };
  if (x !== 0) {
    from.transform = interrupted ? transform : `translateX(${x}px)`;
    to.transform = "translateX(0px)";
  }
  const animation = element.animate([from, to], {
    duration,
    delay,
    easing: motionEase,
    fill: "backwards",
  });
  runningAnimations.set(element, animation);
  const clear = () => {
    if (runningAnimations.get(element) === animation) {
      runningAnimations.delete(element);
    }
  };
  animation.onfinish = clear;
  animation.oncancel = clear;
}

const deck = document.querySelector(".memory-deck");
const deckSurface = document.querySelector("#hero-example");
const deckPoses = { design: [4, -6], testing: [3, 3], git: [5, -2] };
let deckPose = deckPoses.design;
let pointerOffset = [0, 0];
let deckBounds = null;
let pointerFrame = null;
let latestPointer = null;

function renderDeck() {
  if (reducedMotion.matches) {
    deck.style.removeProperty("transform");
    return;
  }
  deck.style.transform = `rotateX(${deckPose[0] + pointerOffset[0]}deg) rotateY(${deckPose[1] + pointerOffset[1]}deg)`;
}

function resetDeck() {
  if (pointerFrame !== null) cancelAnimationFrame(pointerFrame);
  pointerFrame = null;
  latestPointer = null;
  pointerOffset = [0, 0];
  renderDeck();
}

function pointerTilt(event) {
  if (
    !finePointer.matches ||
    reducedMotion.matches ||
    event.pointerType === "touch"
  )
    return;
  if (document.documentElement.classList.contains("keyboard-input")) return;
  latestPointer = [event.clientX, event.clientY];
  if (pointerFrame !== null) return;
  pointerFrame = requestAnimationFrame(() => {
    pointerFrame = null;
    if (!latestPointer || !finePointer.matches || reducedMotion.matches) return;
    // Resize/scroll invalidates the cached surface, so this single read precedes the write.
    if (!deckBounds) deckBounds = deckSurface.getBoundingClientRect();
    const x = Math.max(
      -0.5,
      Math.min(
        0.5,
        (latestPointer[0] - deckBounds.left) / deckBounds.width - 0.5,
      ),
    );
    const y = Math.max(
      -0.5,
      Math.min(
        0.5,
        (latestPointer[1] - deckBounds.top) / deckBounds.height - 0.5,
      ),
    );
    pointerOffset = [-y * 6, x * 8];
    renderDeck();
  });
}

deckSurface.addEventListener("pointerenter", (event) => {
  if (!finePointer.matches || reducedMotion.matches) return;
  deckBounds = deckSurface.getBoundingClientRect();
  pointerTilt(event);
});
deckSurface.addEventListener("pointermove", pointerTilt, { passive: true });
deckSurface.addEventListener("pointerleave", resetDeck);
deckSurface.addEventListener("pointercancel", resetDeck);
window.addEventListener(
  "resize",
  () => {
    deckBounds = null;
  },
  { passive: true },
);
window.addEventListener(
  "scroll",
  () => {
    deckBounds = null;
  },
  { passive: true },
);
document.addEventListener("keydown", () => {
  document.documentElement.classList.add("keyboard-input");
  resetDeck();
});
document.addEventListener(
  "pointerdown",
  () => {
    document.documentElement.classList.remove("keyboard-input");
  },
  { passive: true },
);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) resetDeck();
});
function updateMotionPreference() {
  if (reducedMotion.matches) {
    runningAnimations.forEach((animation) => animation.cancel());
    runningAnimations.clear();
  }
  resetDeck();
}
reducedMotion.addEventListener("change", updateMotionPreference);
finePointer.addEventListener("change", () => {
  deckBounds = null;
  resetDeck();
});

const scenarios = {
  design: {
    feedback: "“Use our theme tokens,\nnot hardcoded colors.”",
    topic: "Design system",
    rule: "Use semantic\ntheme tokens.",
    reason: "Keep colors consistent with the project’s design system.",
    history: "Hardcoded colors were corrected in an earlier UI change.",
  },
  testing: {
    feedback: "“Use a real database\nfor integration tests.”",
    topic: "Testing",
    rule: "Test with a\nreal database.",
    reason: "Exercise the actual database behavior in integration tests.",
    history: "Mocked database tests missed a query issue in an earlier change.",
  },
  git: {
    feedback: "“Include our ticket ID\nin commit messages.”",
    topic: "Git workflow",
    rule: "Keep the ticket\nwith the change.",
    reason: "Connect commit history to the work it belongs to.",
    history: "An earlier commit needed its missing ticket reference added.",
  },
};
const scenarioText = document.querySelector("#hero-feedback");
const heroRule = document.querySelector("#hero-rule");
scenarioText.style.whiteSpace = "pre-line";
heroRule.style.whiteSpace = "pre-line";
wireTabs(
  document.querySelector(".scenario-picker"),
  (tab, { input, changed }) => {
    if (!changed) return;
    const snapshots = prepareMotion([
      document.querySelector(".feedback-note"),
      document.querySelector(".sheet-content"),
    ]);
    const example = scenarios[tab.dataset.scenario];
    scenarioText.textContent = example.feedback;
    heroRule.textContent = example.rule;
    document.querySelector("#hero-topic").textContent = example.topic;
    document.querySelector("#hero-reason").textContent = example.reason;
    document.querySelector("#hero-history").textContent = example.history;
    document
      .querySelector("#hero-example")
      .setAttribute("aria-labelledby", tab.id);
    deckPose = deckPoses[tab.dataset.scenario];
    renderDeck();
    revealMotion(snapshots[0], { input, duration: 160 });
    revealMotion(snapshots[1], { input, duration: 200, delay: 30 });
  },
);

const learningSteps = [
  {
    label: "Feedback",
    person: "You",
    message:
      "“:( Please use semantic theme tokens instead of hardcoded colors in this project.”",
    title: "A useful correction, worth keeping.",
    response:
      "SmartAssist can turn this feedback into a reusable lesson and retain the correction that gave it context.",
    code: "Feedback detected\nCategory    code_edit\nContext     project design system",
    bottom: "Your feedback supplies the signal.",
    next: "See what it remembers",
  },
  {
    label: "Project memory",
    person: "A reusable lesson",
    message:
      "Use semantic color tokens from the project theme instead of hardcoded color values.",
    title: "The rule and its history stay distinct.",
    response:
      "The durable rule is semantic memory. The earlier correction is episodic memory. Both can inform a future task.",
    code: "Project rule       Use theme tokens\nPast correction    Hardcoded colors corrected\nCanonical store    Local SQLite",
    bottom: "Existing lessons can be reinforced or merged.",
    next: "Start the next task",
  },
  {
    label: "Next session",
    person: "You, on a later task",
    message: "“Build the settings screen for this project.”",
    title: "Relevant context joins the task.",
    response:
      "The agent can retrieve the theme rule and its correction history. Claude hooks inject automatically; other agents use their instruction and tool surfaces.",
    code: "Working memory\n  Project rule       Use semantic theme tokens\n  Past correction    Avoid repeating the color issue",
    bottom: "Later feedback helps refine lesson ranking.",
    next: "Replay the example",
  },
];
let activeStep = 0;
const learningTabs = wireTabs(
  document.querySelector(".step-tabs"),
  (tab, { input, changed }) => {
    if (!changed) return;
    const snapshots = prepareMotion([
      document.querySelector(".demo-message"),
      document.querySelector(".demo-response"),
    ]);
    const previousStep = activeStep;
    activeStep = Number(tab.dataset.step);
    const step = learningSteps[activeStep];
    document.querySelector("#demo-stage-label").textContent = step.label;
    document.querySelector("#demo-person").textContent = step.person;
    document.querySelector("#demo-message").textContent = step.message;
    document.querySelector("#demo-response-title").textContent = step.title;
    document.querySelector("#demo-response-text").textContent = step.response;
    document.querySelector("#demo-code").textContent = step.code;
    document.querySelector("#demo-bottom-text").textContent = step.bottom;
    const nextButton = document.querySelector("#demo-next");
    nextButton.replaceChildren(document.createTextNode(step.next + " "));
    const plus = document.createElement("span");
    plus.setAttribute("aria-hidden", "true");
    plus.textContent = "+";
    nextButton.append(plus);
    document
      .querySelector("#learning-panel")
      .setAttribute("aria-labelledby", tab.id);
    revealMotion(snapshots[0], {
      input,
      duration: 220,
      x: activeStep > previousStep ? 8 : -8,
    });
    revealMotion(snapshots[1], { input, duration: 200, delay: 30 });
  },
);
document.querySelector("#demo-next").addEventListener("click", (event) => {
  learningTabs.select(
    learningTabs.tabs[(activeStep + 1) % learningSteps.length],
    false,
    event.detail === 0 ? "keyboard" : "pointer",
  );
});

const tools = [
  [
    "Find the lesson that fits.",
    "Search project rules and past corrections using the same ranking path as the prompt hook.",
    "“Search our memory for design-system conventions.”",
    "Returns relevant rules and past corrections, kept distinguishable in the result.",
  ],
  [
    "See how the memory is doing.",
    "Inspect category-level Thompson reliability, corpus statistics, and feedback metrics.",
    "“Show our memory dashboard and weak categories.”",
    "Category reliability is separate from the per-lesson ranking loop.",
  ],
  [
    "Tell it what helped.",
    "Record whether a suggestion was helpful so the system can learn from feedback.",
    "“That testing suggestion was useful. Record positive feedback.”",
    "Feedback provides evidence for the learning loop.",
  ],
  [
    "Turn feedback into guidance.",
    "Normalize a correction, check for overlaps, and reinforce, merge, or create the right reusable lesson.",
    "“Remember: use our theme tokens when changing UI.”",
    "This is the shared feedback workflow across supported agents.",
  ],
  [
    "Keep a project lesson.",
    "Store a new actionable lesson with quality gates and a Thompson update.",
    "“Create a lesson about this repository’s integration-test convention.”",
    "Use for a clear new lesson. The feedback protocol can check for existing overlap first.",
  ],
  [
    "Compare before storing.",
    "Draft a lesson for A/B comparison with the hook-generated version.",
    "“Draft a comparison lesson from this correction.”",
    "Comparison drafts are logged for review and are not stored as active lessons.",
  ],
  [
    "Reinforce what works.",
    "Increase a useful lesson’s Thompson priority when it deserves more weight.",
    "“Boost the lesson about using our existing form components.”",
    "Reinforcement helps useful guidance rise in future ranking.",
  ],
  [
    "Let a lesson step back.",
    "Reduce a lesson’s priority or retire guidance that no longer fits the project.",
    "“Demote the outdated lesson about our previous test runner.”",
    "Keep the memory aligned as conventions change.",
  ],
  [
    "Bring overlapping lessons together.",
    "Consolidate overlapping lessons into one clear, reusable principle.",
    "“Merge these two lessons about semantic color tokens.”",
    "Fewer duplicates, with the useful guidance retained.",
  ],
];
wireTabs(document.querySelector(".tool-tabs"), (tab) => {
  const tool = tools[Number(tab.dataset.tool)];
  ["tool-title", "tool-description", "tool-example", "tool-note"].forEach(
    (id, index) => {
      document.getElementById(id).textContent = tool[index];
    },
  );
  document.querySelector("#tool-panel").setAttribute("aria-labelledby", tab.id);
});
wireTabs(document.querySelector(".install-tabs"), (tab) => {
  document.querySelectorAll(".install-panel").forEach((panel) => {
    panel.hidden = panel.id !== tab.getAttribute("aria-controls");
  });
});
document.querySelectorAll(".install-panel").forEach((panel) => {
  panel.hidden = panel.id !== "install-panel-claude";
});

let copyResetTimer;
document.querySelectorAll("[data-copy]").forEach((button) => {
  button.addEventListener("click", async () => {
    const status = document.querySelector("#copy-status");
    const command = button.dataset.copy;
    let copied = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(command);
        copied = true;
      } else {
        const textarea = document.createElement("textarea");
        textarea.value = command;
        textarea.setAttribute("readonly", "");
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.append(textarea);
        textarea.select();
        copied = document.execCommand("copy");
        textarea.remove();
        button.focus();
      }
    } catch (_) {
      copied = false;
    }
    if (copied) {
      document.querySelectorAll("[data-copy]").forEach((other) => {
        other.textContent = "Copy";
      });
      button.textContent = "Copied";
      status.textContent = "Command copied to your clipboard.";
      window.clearTimeout(copyResetTimer);
      copyResetTimer = window.setTimeout(() => {
        button.textContent = "Copy";
      }, 2200);
    } else {
      status.textContent =
        "Copy is unavailable. Select the command text and copy it manually.";
      const range = document.createRange();
      range.selectNodeContents(button.previousElementSibling);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
  });
});

function clearDepth(card) {
  ["--ry", "--rx", "--sx", "--sy", "--px", "--py"].forEach((name) => {
    card.style.removeProperty(name);
  });
}

function bindDepthCards() {
  const cards = [...document.querySelectorAll(".depth-card")];
  cards.forEach((card) => {
    card.addEventListener(
      "pointermove",
      (event) => {
        if (
          !finePointer.matches ||
          reducedMotion.matches ||
          event.pointerType === "touch" ||
          document.documentElement.classList.contains("keyboard-input")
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
        card.style.setProperty("--ry", `${(x * 8).toFixed(2)}deg`);
        card.style.setProperty("--rx", `${(-y * 7).toFixed(2)}deg`);
        card.style.setProperty("--sx", `${(x * 18).toFixed(1)}px`);
        card.style.setProperty("--sy", `${(y * 12).toFixed(1)}px`);
        card.style.setProperty("--px", `${(x * -8).toFixed(1)}px`);
        card.style.setProperty("--py", `${(y * -6).toFixed(1)}px`);
      },
      { passive: true },
    );
    card.addEventListener("pointerleave", () => clearDepth(card));
    card.addEventListener("pointercancel", () => clearDepth(card));
  });
  reducedMotion.addEventListener("change", () => {
    cards.forEach(clearDepth);
  });
}

function mountScenes() {
  const scene = window.SmartAssistScene;
  if (!scene) return;
  try {
    const hero = document.getElementById("hero-orb");
    const graph = document.getElementById("memory-graph");
    if (hero) scene.mount(hero, scene.heroSpec());
    if (graph) scene.mount(graph, scene.memorySpec());
  } catch (_) {
    document.querySelectorAll(".scene-canvas").forEach((canvas) => {
      canvas.hidden = true;
    });
    document.querySelectorAll(".scene-fallback").forEach((node) => {
      node.hidden = false;
    });
  }
}

bindDepthCards();
mountScenes();
