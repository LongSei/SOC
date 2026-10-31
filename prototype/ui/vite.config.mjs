import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";
import theme from "../../app/ui/tailwind.config.js";
const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(
  new URL("../../app/ui/package.json", import.meta.url),
);
export default {
  root: here,
  base: "/prototype/",
  resolve: {
    alias: Object.fromEntries(
      ["react", "react-dom", "lucide-react"].map((name) => [
        name,
        path.join(here, "../../app/ui/node_modules", name),
      ]),
    ),
  },
  css: {
    postcss: {
      plugins: [
        require("tailwindcss")({
          ...theme,
          content: [
            path.join(here, "*.{html,tsx}"),
            ...["shell", "alerts", "brief"].map((dir) =>
              path.join(here, "../../app/ui", dir, "*.tsx"),
            ),
          ],
        }),
        require("autoprefixer")(),
      ],
    },
  },
  build: { outDir: path.join(here, "dist"), emptyOutDir: true },
};
