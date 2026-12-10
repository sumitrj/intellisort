// Gate for a 3D scene file. Usage: node scripts/check3d.mjs Galaxy3D|Arena3D|Podium3D
// Fails on placeholders, network fetches, borrowed franchise names/phrases, and scenes missing the required techniques.
// Workers must not edit this file.
import { readFileSync, existsSync } from "node:fs";

const name = process.argv[2];
const file = `src/three/${name}.tsx`;
const common = [/@react-three\/fiber/, /@react-three\/drei/, /useFrame/, /MeshToonMaterial|meshToonMaterial/, /Outlines/];
const must = {
  Galaxy3D: [...common, /OrbitControls/, /instancedMesh|InstancedMesh|<Instances/, /view\.points/, /view\.clusters/, /onFocus/, /\.z\b/,
             /useThree/, /Sky\b|<color attach="background"/],
  Arena3D: [...common, /Html/, /match\.scores/, /snap\.categories/, /\blive\b/, /\bhp\b|HP/i, /useThree/, /Direct hit/, /Glancing blow/,
            /Clean sweep/, /typewriter|visibleChars|slice\(0,/i],
  Podium3D: [...common, /OrbitControls/, /Html|<Text\b/, /rating_lo/, /rating_hi/, /rank_lo/, /rank_hi/],
}[name];
const bad = [/placeholder/i, /https?:\/\//, /preset\s*=/, /useGLTF|useTexture\(\s*["'`]/, /TODO/, /<Cloud/, /<Clouds/,
             /pok[eé]|pikachu|charizard|nintendo|game\s*freak|super effective|\bpp\b/i];
if (!must) { console.error("unknown scene", name); process.exit(2); }
if (!existsSync(file)) { console.error("missing", file); process.exit(1); }
const src = readFileSync(file, "utf8");
const fails = [];
if (src.split("\n").length < 140) fails.push("too short to be the full scene (need at least 140 lines)");
for (const r of must) if (!r.test(src)) fails.push(`missing ${r}`);
for (const r of bad) if (r.test(src)) fails.push(`forbidden ${r}`);
if (!/export default function/.test(src)) fails.push("needs `export default function`");
if (fails.length) { console.error(`${name}: FAIL\n - ` + fails.join("\n - ")); process.exit(1); }
console.log(`${name}: ok`);
