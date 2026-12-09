// Guards against a silent failure mode of `vitest run`.
//
// Vitest reports `Test Files  N passed (N)`, where N is how many files it
// managed to run -- not how many exist. When a pool worker fails to start
// (e.g. `[vitest-pool]: Failed to start forks worker` after the hard-coded
// 60 s `START_TIMEOUT`), the affected file is dropped from the run entirely
// and the summary still reads as a clean pass: the only trace is an
// "Unhandled Errors" block in the middle of the log plus a non-zero exit code.
//
// This wrapper runs the suite unchanged (same reporter, same exit code) and
// additionally cross-checks the set of test files on disk against the set the
// JSON reporter actually executed. Any file that exists but never ran fails
// the command and is named explicitly.

import { spawnSync } from "node:child_process";
import {
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
} from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const frontendRoot = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
);
const srcDir = path.join(frontendRoot, "src");
const vitestEntry = path.join(frontendRoot, "node_modules", "vitest", "vitest.mjs");

// Test files that are deliberately kept out of the default run. Empty today:
// adding an entry is an explicit, reviewable decision, never a convenience.
const EXEMPT = new Set();

function toPosix(relativePath) {
  return relativePath.split(path.sep).join("/");
}

function collectTestFiles(dir, found = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      collectTestFiles(full, found);
    } else if (entry.isFile() && /\.test\.tsx?$/.test(entry.name)) {
      found.push(toPosix(path.relative(frontendRoot, full)));
    }
  }
  return found;
}

const expected = collectTestFiles(srcDir)
  .filter((file) => !EXEMPT.has(file))
  .sort();

const tmpDir = mkdtempSync(path.join(tmpdir(), "pmrf-fe-tests-"));
const reportPath = path.join(tmpDir, "vitest.json");

const result = spawnSync(
  process.execPath,
  [
    vitestEntry,
    "run",
    "--reporter=default",
    "--reporter=json",
    `--outputFile.json=${reportPath}`,
  ],
  { cwd: frontendRoot, stdio: "inherit" },
);

let report = null;
try {
  report = JSON.parse(readFileSync(reportPath, "utf8"));
} catch {
  report = null;
}

// Best-effort cleanup: a failure here must never change the verdict.
try {
  rmSync(tmpDir, { recursive: true, force: true });
} catch {
  // ignored on purpose
}

const vitestExit = result.status ?? 1;

if (report === null) {
  console.error(
    "\n[verify-test-files] No JSON report was produced -- vitest did not " +
      "complete, so the file coverage check could not run.",
  );
  process.exit(vitestExit === 0 ? 1 : vitestExit);
}

const ran = new Set(
  (report.testResults ?? []).map((entry) =>
    toPosix(path.relative(frontendRoot, path.resolve(entry.name))),
  ),
);
const missing = expected.filter((file) => !ran.has(file));

console.error(
  `\n[verify-test-files] on disk: ${expected.length}, executed: ${ran.size}`,
);

if (missing.length > 0) {
  console.error(
    `[verify-test-files] ${missing.length} test file(s) exist but never ran:`,
  );
  for (const file of missing) {
    console.error(`  - ${file}`);
  }
  console.error(
    "[verify-test-files] A dropped file is not a pass. Rerun the suite " +
      "without competing CPU load, or fix the pool worker failure above.",
  );
  process.exit(1);
}

process.exit(vitestExit);
