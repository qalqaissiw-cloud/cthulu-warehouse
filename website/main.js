(() => {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Fade-up reveals
  const reveals = document.querySelectorAll("[data-reveal]");
  if (!reduce && "IntersectionObserver" in window) {
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-in");
            io.unobserve(entry.target);
          }
        }
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.15 }
    );
    reveals.forEach((el, i) => {
      el.style.transitionDelay = `${Math.min(i % 4, 3) * 70}ms`;
      // Show above-the-fold content immediately (hero should never stay opacity 0)
      const r = el.getBoundingClientRect();
      if (r.top < window.innerHeight * 0.92 && r.bottom > 0) {
        el.classList.add("is-in");
      } else {
        io.observe(el);
      }
    });
  } else {
    reveals.forEach((el) => el.classList.add("is-in"));
  }

  // Active full-bleed panel + light parallax on background images
  const panels = Array.from(document.querySelectorAll("[data-panel]"));
  const imgs = panels
    .map((p) => p.querySelector(".panel__img:not(.kenburns)"))
    .filter(Boolean);

  const setActive = () => {
    const mid = window.innerHeight * 0.45;
    let best = null;
    let bestDist = Infinity;
    for (const panel of panels) {
      const r = panel.getBoundingClientRect();
      const center = r.top + r.height / 2;
      const dist = Math.abs(center - mid);
      if (r.bottom > 0 && r.top < window.innerHeight && dist < bestDist) {
        bestDist = dist;
        best = panel;
      }
    }
    for (const panel of panels) {
      panel.classList.toggle("is-active", panel === best);
    }

    if (reduce) return;
    for (const img of imgs) {
      const panel = img.closest(".panel");
      if (!panel) continue;
      const r = panel.getBoundingClientRect();
      const progress = (window.innerHeight / 2 - r.top) / (window.innerHeight + r.height);
      const y = Math.max(-8, Math.min(8, (progress - 0.5) * 16));
      img.style.transform = `scale(1.08) translate3d(0, ${y}%, 0)`;
    }
  };

  let ticking = false;
  const onScroll = () => {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(() => {
      setActive();
      ticking = false;
    });
  };

  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", onScroll);
  setActive();

  // Soft header contrast when scrolled past hero
  const top = document.querySelector(".top");
  const hero = document.querySelector(".panel--hero");
  const syncTop = () => {
    if (!top || !hero) return;
    const past = hero.getBoundingClientRect().bottom < 80;
    top.classList.toggle("top--solid", past);
  };
  window.addEventListener("scroll", syncTop, { passive: true });
  syncTop();

  // Phone nav drawer
  const toggle = document.querySelector(".top__toggle");
  const nav = document.getElementById("site-nav");
  const setOpen = (open) => {
    if (!top || !toggle) return;
    top.classList.toggle("is-open", open);
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    const labelOpen = document.documentElement.lang === "ar" ? "فتح القائمة" : "Open menu";
    const labelClose = document.documentElement.lang === "ar" ? "إغلاق القائمة" : "Close menu";
    toggle.setAttribute("aria-label", open ? labelClose : labelOpen);
  };
  if (toggle && top) {
    toggle.addEventListener("click", () => setOpen(!top.classList.contains("is-open")));
    if (nav) {
      nav.querySelectorAll("a").forEach((a) => {
        a.addEventListener("click", () => setOpen(false));
      });
    }
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") setOpen(false);
    });
    window.addEventListener("resize", () => {
      if (window.matchMedia("(min-width: 901px)").matches) setOpen(false);
    });
  }
})();
