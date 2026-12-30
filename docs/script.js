(() => {
  "use strict";

  document.documentElement.classList.add("js-enabled");

  // 1. Light theme default with optional user-toggled dark mode
  const root = document.documentElement;
  const themeBtn = document.getElementById("theme-toggle");
  const savedTheme = localStorage.getItem("file-warden-theme");
  if (savedTheme === "dark" || savedTheme === "light") {
    root.setAttribute("data-theme", savedTheme);
  } else {
    root.setAttribute("data-theme", "light");
  }

  function syncThemeLabel() {
    if (!themeBtn) return;
    const isDark = root.getAttribute("data-theme") === "dark";
    themeBtn.setAttribute("aria-label", isDark ? "Switch to light theme" : "Switch to dark theme");
  }
  syncThemeLabel();

  themeBtn?.addEventListener("click", () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    localStorage.setItem("file-warden-theme", next);
    syncThemeLabel();
  });

  // 2. Accessible mobile navigation drawer
  const menuBtn = document.getElementById("mobile-menu-btn");
  const drawer = document.getElementById("mobile-drawer");

  function closeDrawer() {
    if (!menuBtn || !drawer) return;
    drawer.hidden = true;
    menuBtn.setAttribute("aria-expanded", "false");
    menuBtn.setAttribute("aria-label", "Open navigation menu");
  }

  menuBtn?.addEventListener("click", () => {
    if (!drawer) return;
    const open = drawer.hidden;
    drawer.hidden = !open;
    menuBtn.setAttribute("aria-expanded", String(open));
    menuBtn.setAttribute("aria-label", open ? "Close navigation menu" : "Open navigation menu");
  });

  drawer?.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", closeDrawer);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeDrawer();
  });

  // 3. Copy-to-clipboard buttons
  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const targetId = btn.getAttribute("data-copy-target");
      const target = targetId ? document.getElementById(targetId) : null;
      if (!target) return;
      const text = target.textContent?.trim() ?? "";
      try {
        await navigator.clipboard.writeText(text);
        const orig = btn.textContent;
        btn.textContent = "Copied";
        btn.classList.add("is-copied");
        setTimeout(() => {
          btn.textContent = orig;
          btn.classList.remove("is-copied");
        }, 1600);
      } catch {
        // Ignore clipboard failure in restricted contexts
      }
    });
  });

  // 4. Interactive command showcase tabs
  const COMMAND_DATA = {
    scan: {
      cmd: "file-warden scan ./downloads --top 5",
      title: "Inspect directory stats and largest files",
      desc: "Reports total files, folders, disk usage, top extensions, and the largest files while skipping ignored patterns and logging permission warnings safely.",
      snippet: "file-warden scan ./downloads --top 5\nfile-warden scan . --top 20 --hidden\nfile-warden scan /var/log --follow-symlinks",
      img: "assets/scan.png",
      alt: "Terminal output screenshot for file-warden scan",
    },
    dupes: {
      cmd: "file-warden dupes ./downloads --move-to ./downloads/_dupes --dry-run",
      title: "Find and reclaim duplicate files fast",
      desc: "Filters candidates by byte size, partial head+tail hash, and full SHA-256 before moving or deleting redundant copies while preserving your chosen copy.",
      snippet: "file-warden dupes ./downloads --min-size 100KB\nfile-warden dupes ./downloads --move-to ./_dupes --dry-run\nfile-warden dupes ./downloads --delete --keep oldest --yes",
      img: "assets/dupes.png",
      alt: "Terminal output screenshot for file-warden dupes dry-run",
    },
    organize: {
      cmd: "file-warden organize ./downloads --by type --dry-run",
      title: "Sort folders with previews and atomic undo",
      desc: "Categorizes files by type, date, extension, or custom rules, avoids destination collisions automatically, and records .file-warden-undo.json for rollback.",
      snippet: "file-warden organize ./downloads --by type --dry-run\nfile-warden organize ./downloads --by date --yes\nfile-warden organize ./downloads --undo --yes",
      img: "assets/organize.png",
      alt: "Terminal output screenshot for file-warden organize and undo",
    },
    config: {
      cmd: "file-warden --config ./file-warden.toml config show",
      title: "Validate TOML configuration on load",
      desc: "Initialize ~/.config/file-warden/config.toml with commented defaults, inspect resolved settings, or override via FILE_WARDEN_CONFIG.",
      snippet: "file-warden config init\nfile-warden config show\nfile-warden --config ./custom.toml config show",
      img: "",
      alt: "",
    },
  };

  const cmdTabs = document.querySelectorAll("[data-cmd]");
  const cmdText = document.getElementById("showcase-cmd-text");
  const cmdTitle = document.getElementById("showcase-title");
  const cmdDesc = document.getElementById("showcase-desc");
  const cmdSnippet = document.getElementById("showcase-snippet");
  const cmdImg = document.getElementById("showcase-img");
  const configTextOut = document.getElementById("showcase-text-output");

  cmdTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const key = tab.getAttribute("data-cmd");
      const entry = key ? COMMAND_DATA[key] : null;
      if (!entry) return;

      cmdTabs.forEach((t) => {
        t.classList.remove("is-active");
        t.setAttribute("aria-selected", "false");
      });
      tab.classList.add("is-active");
      tab.setAttribute("aria-selected", "true");

      if (cmdText) cmdText.textContent = entry.cmd;
      if (cmdTitle) cmdTitle.textContent = entry.title;
      if (cmdDesc) cmdDesc.textContent = entry.desc;
      if (cmdSnippet) cmdSnippet.textContent = entry.snippet;

      if (entry.img && cmdImg && configTextOut) {
        cmdImg.src = entry.img;
        cmdImg.alt = entry.alt;
        cmdImg.hidden = false;
        configTextOut.hidden = true;
      } else if (cmdImg && configTextOut) {
        cmdImg.hidden = true;
        configTextOut.hidden = false;
      }
    });
  });

  // 5. Installation tabs
  const INSTALL_SNIPPETS = {
    pipx: [
      "pipx install git+https://github.com/vipin-dev3/File-warden.git",
      "file-warden --version",
      "file-warden scan ./downloads",
      "file-warden dupes ./downloads --move-to ./downloads/_dupes --dry-run",
      "file-warden organize ./downloads --by type --dry-run",
    ].join("\n"),
    pip: [
      "pip install git+https://github.com/vipin-dev3/File-warden.git",
      "file-warden --version",
      "python -m file_warden scan ./downloads",
    ].join("\n"),
    source: [
      "git clone https://github.com/vipin-dev3/File-warden.git",
      "cd File-warden",
      "python -m venv .venv",
      "source .venv/bin/activate  # Windows: .\\.venv\\Scripts\\Activate.ps1",
      'pip install -e ".[dev]"',
      "pytest --cov=file_warden --cov-report=term-missing",
    ].join("\n"),
    docker: [
      "docker build -t file-warden:latest .",
      'docker run --rm -v "${PWD}/downloads:/data:ro" file-warden:latest scan /data --top 5',
      'docker run --rm -v "${PWD}/downloads:/data" file-warden:latest organize /data --by type --dry-run',
    ].join("\n"),
  };

  const installTabs = document.querySelectorAll("[data-install]");
  const installCode = document.getElementById("install-code");

  installTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const key = tab.getAttribute("data-install");
      const snippet = key ? INSTALL_SNIPPETS[key] : null;
      if (!snippet || !installCode) return;

      installTabs.forEach((t) => {
        t.classList.remove("is-active");
        t.setAttribute("aria-selected", "false");
      });
      tab.classList.add("is-active");
      tab.setAttribute("aria-selected", "true");
      installCode.textContent = snippet;
    });
  });

  // 6. Scroll reveal
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.08 }
    );
    document.querySelectorAll(".reveal").forEach((el) => observer.observe(el));
  } else {
    document.querySelectorAll(".reveal").forEach((el) => el.classList.add("is-visible"));
  }
})();
