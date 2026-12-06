import { fileURLToPath } from "node:url";

export default {
  plugins: {
    "@tailwindcss/postcss": {},
    [fileURLToPath(new URL("./app/docs/scope-theme.cjs", import.meta.url))]: {},
  },
};
