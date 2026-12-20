// Existing browser tests use mocked API responses and a synthetic workspace.
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const runner = fileURLToPath(new URL("../node_modules/@playwright/test/cli.js", import.meta.url));
const result = spawnSync(process.execPath, [runner, "test", ...process.argv.slice(2)], {
  stdio: "inherit",
  env: { ...process.env, EPOREDIA_SYNTHETIC_DEMO: "1" },
});
process.exitCode = result.status ?? 1;
