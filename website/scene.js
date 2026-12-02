"use strict";

// Canvas 2D perspective projection. The scenes stay visible when WebGL is missing.
(function (global) {
  const COLORS = {
    rule: "#d6ccff",
    episode: "#7ee9ff",
    work: "#f7f4ff",
  };

  function reduceMotion() {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function sphereNodes(count) {
    const nodes = [];
    const golden = Math.PI * (3 - Math.sqrt(5));
    const last = Math.max(1, count - 1);
    for (let index = 0; index < count; index += 1) {
      const y = 1 - (index / last) * 2;
      const ring = Math.sqrt(Math.max(0, 1 - y * y));
      const theta = golden * index;
      nodes.push({
        x: Math.cos(theta) * ring,
        y: y * 0.9,
        z: Math.sin(theta) * ring,
        kind: index % 4 === 0 ? "episode" : "rule",
        r: index % 6 === 0 ? 1.35 : 0.8,
      });
    }
    return nodes;
  }

  function nearestEdges(nodes, neighbors) {
    const edges = [];
    const seen = new Set();
    nodes.forEach((node, index) => {
      const ranked = [];
      nodes.forEach((other, otherIndex) => {
        if (index === otherIndex) return;
        const dx = node.x - other.x;
        const dy = node.y - other.y;
        const dz = node.z - other.z;
        ranked.push({ otherIndex, distance: dx * dx + dy * dy + dz * dz });
      });
      ranked.sort((left, right) => left.distance - right.distance);
      ranked.slice(0, neighbors).forEach((item) => {
        const key =
          index < item.otherIndex
            ? `${index}:${item.otherIndex}`
            : `${item.otherIndex}:${index}`;
        if (seen.has(key)) return;
        seen.add(key);
        edges.push([index, item.otherIndex]);
      });
    });
    return edges;
  }

  function memoryModel() {
    const nodes = [
      { x: 0, y: 0.05, z: 0.05, kind: "work", r: 1.7, label: "Working set" },
      { x: -1.05, y: 0.62, z: 0.2, kind: "rule", r: 1.1, label: "Theme tokens" },
      { x: -0.15, y: 0.95, z: -0.25, kind: "rule", r: 1.05, label: "Real database" },
      { x: -0.95, y: -0.72, z: 0.18, kind: "rule", r: 1, label: "Ticket IDs" },
      { x: 1.02, y: 0.58, z: -0.12, kind: "episode", r: 1.1, label: "Hardcoded color" },
      { x: 0.18, y: -0.95, z: 0.22, kind: "episode", r: 1.05, label: "Missed query" },
      { x: 1.05, y: -0.42, z: -0.28, kind: "episode", r: 1, label: "Missing ticket" },
    ];
    return {
      nodes,
      edges: [
        [1, 2],
        [2, 3],
        [3, 1],
        [4, 5],
        [5, 6],
        [6, 4],
        [0, 1],
        [0, 2],
        [0, 3],
        [0, 4],
        [0, 5],
        [0, 6],
      ],
    };
  }

  function mount(canvas, spec) {
    if (!canvas) return { destroy() {} };
    const context = canvas.getContext("2d", { alpha: true });
    const fallback = spec.fallbackId
      ? document.getElementById(spec.fallbackId)
      : null;
    if (!context) {
      canvas.hidden = true;
      if (fallback) fallback.hidden = false;
      return { destroy() {} };
    }

    canvas.hidden = false;
    if (fallback) fallback.hidden = true;

    const reduceQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    const narrowQuery = window.matchMedia("(max-width: 700px)");
    let nodes = spec.nodes;
    let edges = spec.edges;
    let angle = spec.staticAngle;
    let pointer = 0;
    let visible = true;
    let running = false;
    let frameId = 0;
    let lastStamp = 0;

    function modelForSize() {
      if (!spec.responsive) return;
      const count = narrowQuery.matches ? 16 : 28;
      nodes = sphereNodes(count);
      edges = nearestEdges(nodes, 2);
    }

    function resize() {
      const rect = canvas.getBoundingClientRect();
      const width = Math.max(1, rect.width);
      const height = Math.max(1, rect.height);
      const ratio = Math.min(
        window.devicePixelRatio || 1,
        narrowQuery.matches ? 1.25 : 1.6,
      );
      const pixelWidth = Math.floor(width * ratio);
      const pixelHeight = Math.floor(height * ratio);
      if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
        canvas.width = pixelWidth;
        canvas.height = pixelHeight;
      }
      draw();
    }

    function project(node, yaw, pitch) {
      const cosYaw = Math.cos(yaw);
      const sinYaw = Math.sin(yaw);
      const x1 = node.x * cosYaw - node.z * sinYaw;
      const z1 = node.x * sinYaw + node.z * cosYaw;
      const cosPitch = Math.cos(pitch);
      const sinPitch = Math.sin(pitch);
      return {
        x: x1,
        y: node.y * cosPitch - z1 * sinPitch,
        z: node.y * sinPitch + z1 * cosPitch,
        node,
      };
    }

    function draw() {
      const width = canvas.width;
      const height = canvas.height;
      if (!width || !height) return;
      context.clearRect(0, 0, width, height);
      const yaw = angle + pointer;
      const pitch = spec.pitch;
      const cx = width * spec.originX;
      const cy = height * spec.originY;
      const radius = Math.min(width, height) * spec.radius;
      const focal = 3.15;
      const glow = context.createRadialGradient(
        cx,
        cy,
        radius * 0.08,
        cx,
        cy,
        radius * 1.25,
      );
      glow.addColorStop(0, "rgba(105, 56, 245, 0.42)");
      glow.addColorStop(0.42, "rgba(126, 233, 255, 0.08)");
      glow.addColorStop(1, "rgba(5, 5, 10, 0)");
      context.fillStyle = glow;
      context.beginPath();
      context.arc(cx, cy, radius * 1.25, 0, Math.PI * 2);
      context.fill();

      context.beginPath();
      context.ellipse(
        cx,
        cy,
        radius * 0.96,
        radius * 0.62,
        yaw * 0.15,
        0,
        Math.PI * 2,
      );
      context.strokeStyle = "rgba(126, 233, 255, 0.28)";
      context.lineWidth = Math.max(1, width / 640);
      context.stroke();

      const points = nodes.map((node) => {
        const item = project(node, yaw, pitch);
        const depth = focal / (focal + item.z);
        return {
          sx: cx + item.x * radius * depth,
          sy: cy + item.y * radius * depth,
          depth,
          z: item.z,
          node,
        };
      });

      edges.forEach(([from, to]) => {
        const start = points[from];
        const end = points[to];
        if (!start || !end) return;
        const alpha = Math.max(0.08, Math.min(start.depth, end.depth) * 0.5);
        context.beginPath();
        context.moveTo(start.sx, start.sy);
        context.lineTo(end.sx, end.sy);
        context.strokeStyle = `rgba(214, 204, 255, ${alpha})`;
        context.lineWidth = Math.max(1, width / 900);
        context.stroke();
      });

      const ordered = points.slice().sort((left, right) => left.z - right.z);
      const cssWidth = canvas.getBoundingClientRect().width;
      const placedLabels = [];
      const labelCandidates = [];
      ordered.forEach((point) => {
        const color = COLORS[point.node.kind] || COLORS.rule;
        const dot = Math.max(1.6, point.node.r * point.depth * (width / 520));
        const fill = context.createRadialGradient(
          point.sx,
          point.sy,
          0,
          point.sx,
          point.sy,
          dot * 3.2,
        );
        fill.addColorStop(0, color);
        fill.addColorStop(0.45, color);
        fill.addColorStop(1, "rgba(105, 56, 245, 0)");
        context.fillStyle = fill;
        context.beginPath();
        context.arc(point.sx, point.sy, dot * 3.2, 0, Math.PI * 2);
        context.fill();
        context.fillStyle = color;
        context.beginPath();
        context.arc(point.sx, point.sy, dot, 0, Math.PI * 2);
        context.fill();

        if (!point.node.label || cssWidth < 280) return;
        if (cssWidth < 430 && point.node.kind !== "work" && point.node.r < 1.12) {
          return;
        }
        labelCandidates.push({ point, dot });
      });

      const labelRank = { work: 0, rule: 1, episode: 2 };
      labelCandidates
        .sort(
          (left, right) =>
            (labelRank[left.point.node.kind] ?? 3) -
            (labelRank[right.point.node.kind] ?? 3),
        )
        .forEach(({ point, dot }) => {
          context.font = `${Math.max(11, width / 58)}px Sora, sans-serif`;
          const textWidth = context.measureText(point.node.label).width;
          const padX = 8;
          const boxWidth = textWidth + padX * 2;
          const boxHeight = Math.max(16, width / 52);
          const boxX = point.sx - boxWidth / 2;
          const boxY = point.sy - dot - boxHeight - 6;
          const labelBox = {
            left: boxX,
            right: boxX + boxWidth,
            top: boxY,
            bottom: boxY + boxHeight,
          };
          const collides = placedLabels.some(
            (other) =>
              !(
                other.right < labelBox.left ||
                labelBox.right < other.left ||
                other.bottom < labelBox.top ||
                labelBox.bottom < other.top
              ),
          );
          if (collides) return;
          placedLabels.push(labelBox);
          context.fillStyle = "rgba(8, 6, 16, 0.78)";
          context.beginPath();
          if (typeof context.roundRect === "function") {
            context.roundRect(boxX, boxY, boxWidth, boxHeight, 8);
          } else {
            context.rect(boxX, boxY, boxWidth, boxHeight);
          }
          context.fill();
          context.fillStyle = "#f7f4ff";
          context.textAlign = "center";
          context.textBaseline = "middle";
          context.fillText(point.node.label, point.sx, boxY + boxHeight / 2);
        });
    }

    function stop() {
      running = false;
      if (frameId) cancelAnimationFrame(frameId);
      frameId = 0;
    }

    function frame(stamp) {
      frameId = 0;
      if (!running) return;
      const minDelta = narrowQuery.matches ? 34 : 16;
      if (stamp - lastStamp < minDelta) {
        frameId = requestAnimationFrame(frame);
        return;
      }
      const delta = Math.min(48, stamp - lastStamp || minDelta);
      lastStamp = stamp;
      angle += delta * spec.speed;
      draw();
      frameId = requestAnimationFrame(frame);
    }

    function start() {
      if (running || reduceQuery.matches || document.hidden || !visible) return;
      running = true;
      lastStamp = 0;
      frameId = requestAnimationFrame(frame);
    }

    function syncMotion() {
      if (reduceQuery.matches) {
        stop();
        angle = spec.staticAngle;
        pointer = 0;
        draw();
        return;
      }
      start();
    }

    const observer = new IntersectionObserver(
      (entries) => {
        visible = entries.some((entry) => entry.isIntersecting);
        if (visible) {
          resize();
          start();
        } else {
          stop();
        }
      },
      { threshold: 0.08 },
    );
    observer.observe(canvas);

    const onResize = () => {
      modelForSize();
      resize();
    };
    const onHide = () => {
      if (document.hidden) stop();
      else start();
    };
    window.addEventListener("resize", onResize, { passive: true });
    document.addEventListener("visibilitychange", onHide);
    reduceQuery.addEventListener("change", syncMotion);
    narrowQuery.addEventListener("change", onResize);

    const stage = canvas.closest(spec.stageSelector);
    const onPointer = (event) => {
      if (
        reduceQuery.matches ||
        event.pointerType === "touch" ||
        !window.matchMedia("(hover: hover) and (pointer: fine)").matches
      ) {
        return;
      }
      const bounds = (stage || canvas).getBoundingClientRect();
      if (!bounds.width) return;
      pointer = ((event.clientX - bounds.left) / bounds.width - 0.5) * 0.45;
      if (!running) draw();
    };
    const onLeave = () => {
      pointer = 0;
      if (!running) draw();
    };
    if (stage) {
      stage.addEventListener("pointermove", onPointer, { passive: true });
      stage.addEventListener("pointerleave", onLeave);
    }

    modelForSize();
    resize();
    syncMotion();

    return {
      destroy() {
        stop();
        observer.disconnect();
        window.removeEventListener("resize", onResize);
        document.removeEventListener("visibilitychange", onHide);
        reduceQuery.removeEventListener("change", syncMotion);
        narrowQuery.removeEventListener("change", onResize);
        if (stage) {
          stage.removeEventListener("pointermove", onPointer);
          stage.removeEventListener("pointerleave", onLeave);
        }
      },
    };
  }

  function heroSpec() {
    return {
      nodes: sphereNodes(28),
      edges: nearestEdges(sphereNodes(28), 2),
      responsive: true,
      fallbackId: "hero-orb-fallback",
      stageSelector: ".hero-stage",
      staticAngle: 0.7,
      pitch: 0.42,
      originX: 0.38,
      originY: 0.5,
      radius: 0.34,
      speed: 0.00018,
    };
  }

  function memorySpec() {
    const model = memoryModel();
    return {
      nodes: model.nodes,
      edges: model.edges,
      responsive: false,
      fallbackId: "memory-graph-fallback",
      stageSelector: ".graph-panel",
      staticAngle: 0.55,
      pitch: 0.28,
      originX: 0.5,
      originY: 0.5,
      radius: 0.32,
      speed: 0.00022,
    };
  }

  global.SmartAssistScene = {
    mount,
    heroSpec,
    memorySpec,
    reduceMotion,
  };
})(window);
