#!/usr/bin/env node
"use strict";

// Local stdio launcher only. This file is not an npm publish.
const { spawn } = require("child_process");

const child = spawn("python3", ["-m", "signetrail", "mcp"], {
  stdio: "inherit",
  env: process.env,
});

child.on("exit", (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
    return;
  }
  process.exit(code ?? 1);
});
