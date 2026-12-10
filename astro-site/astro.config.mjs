// A static build: dist/ holds plain files that serve.mjs serves on the device.
import { defineConfig } from "astro/config";

export default defineConfig({
  output: "static",
  // Every page links its assets by path from the origin's root, so the site
  // works on whichever local port a forward picks.
  base: "/",
  build: { inlineStylesheets: "never" },
});
