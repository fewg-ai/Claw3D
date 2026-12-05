// Set a human face photo for one agent's Claw3D avatar.
//
// Usage (inside the fewg-claw3d one-off container):
//   node set-agent-face.mjs <agent-id> <face-image-path>
//
// The face image stays VM-only: deploy.sh passes
// /opt/fewg/claw3d/secrets/<agent-id>-face.jpg read-only into this
// run. The photo is stored as a data URL in Studio settings
// (avatars[gatewayKey][agentId].faceImage) on the claw3d-data
// volume. Never commit face photos to Git — the FEWG fork is public.

import { readFileSync, renameSync, writeFileSync } from "node:fs";

const [agentId, facePath] = process.argv.slice(2);
if (!agentId || !facePath) {
  console.error("usage: set-agent-face.mjs <agent-id> <face-image-path>");
  process.exit(2);
}

const gatewayKey = "ws://fewg-openclaw:18789";
const settingsPath = "/data/openclaw/claw3d/settings.json";

const mimeByExt = {
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".png": "image/png",
  ".webp": "image/webp",
};
const ext = facePath.slice(facePath.lastIndexOf(".")).toLowerCase();
const mime = mimeByExt[ext];
if (!mime) {
  console.error(`unsupported face image extension: ${ext}`);
  process.exit(2);
}

const faceBytes = readFileSync(facePath);
if (faceBytes.length > 300_000) {
  console.error(`face image too large: ${faceBytes.length} bytes (max 300000)`);
  process.exit(2);
}
const faceImage = `data:${mime};base64,${faceBytes.toString("base64")}`;

const settings = JSON.parse(readFileSync(settingsPath, "utf8"));
settings.avatars =
  settings.avatars && typeof settings.avatars === "object" ? settings.avatars : {};
settings.avatars[gatewayKey] =
  settings.avatars[gatewayKey] && typeof settings.avatars[gatewayKey] === "object"
    ? settings.avatars[gatewayKey]
    : {};

const existing = settings.avatars[gatewayKey][agentId];
const profile =
  existing && typeof existing === "object"
    ? { ...existing }
    : {
        version: 1,
        seed: agentId,
        body: { skinTone: "#d8a06e" },
        hair: { style: "bun", color: "#151515" },
        clothing: {
          topStyle: "tee",
          topColor: "#f59e0b",
          bottomStyle: "pants",
          bottomColor: "#2d3748",
          shoesColor: "#7c4a2d",
        },
        accessories: {
          glasses: false,
          headset: false,
          hatStyle: "none",
          backpack: false,
        },
      };
profile.faceImage = faceImage;
settings.avatars[gatewayKey][agentId] = profile;

const tmpPath = `${settingsPath}.tmp`;
writeFileSync(tmpPath, `${JSON.stringify(settings, null, 2)}\n`);
renameSync(tmpPath, settingsPath);
console.log(`face photo set for agent ${agentId} (${faceBytes.length} bytes)`);
