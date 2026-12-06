import fs from "node:fs";
import os from "node:os";
import { root, seedGateway } from "/ci-seed.mjs";

seedGateway(root, "ci@example.test");
const file = `${root}/openclaw.json`;
const config = JSON.parse(fs.readFileSync(file));
// Docker chooses this test bridge's subnet. Substitute only its two endpoint
// addresses, not a broader proxy trust rule, token or loopback auth exception.
config.gateway.customBindHost = Object.values(os.networkInterfaces()).flat().find(ip => ip.family === "IPv4" && !ip.internal).address;
config.gateway.trustedProxies = [process.env.CI_PROXY];
fs.writeFileSync(file, JSON.stringify(config));
