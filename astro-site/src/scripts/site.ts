// Runs on every page: the color theme toggle and the load time in the footer.

const THEME_KEY = "theme";

function applyTheme(theme: string | null) {
  if (theme) document.documentElement.dataset.theme = theme;
}

applyTheme(localStorage.getItem(THEME_KEY));

document.querySelector<HTMLButtonElement>("button.theme")?.addEventListener("click", () => {
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const current = document.documentElement.dataset.theme ?? (dark ? "dark" : "light");
  const next = current === "dark" ? "light" : "dark";
  localStorage.setItem(THEME_KEY, next);
  applyTheme(next);
});

document.querySelector("[data-served-from]")!.textContent = location.host;

// The navigation's load event, from the request to every image and script on the page.
addEventListener("load", () => {
  requestAnimationFrame(() => {
    const [navigation] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
    const element = document.querySelector("[data-load-time]");
    if (navigation && element) element.textContent = `${Math.round(navigation.loadEventStart)} ms`;
  });
});
