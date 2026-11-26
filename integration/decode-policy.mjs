// Resolve the decode policy a miner env file serves from the public releases manifest, so no
// operator is ever sent one. The chain stores only policy hashes (modelRegistry.
// allowedDecodePolicies); releases.json publishes each preimage under its hash. Hashing the
// preimage here binds it, so the manifest host needs no trust. decode-policy.sh runs this inside
// the public flop CLI image, which carries @polkadot/api.
//   node decode-policy.mjs <miner env file>
// With DECODE_POLICY empty it picks the model's published policy (DECODE_POLICY_HASH selects one
// when several are allowlisted) and prints the DECODE_POLICY= and DECODE_POLICY_HASH= lines to
// write. A set DECODE_POLICY is kept and only checked, so it prints nothing. Either way it exits
// non-zero unless the policy hashes to DECODE_POLICY_HASH and the finalized chain allowlists that
// hash for MODEL_HASH. A policy that binds a serving profile (`serving`, see
// infra/miner/vllm-toploc/serving_profile.py) also fixes the backend's MAX_MODEL_LEN and
// MAX_NEW_TOKENS, so it prints those two lines as well, kept policy or not: the backend refuses
// to start on any other value, and nobody types them.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export const RELEASES_URL = 'https://flop.network/releases.json';
const DOMAIN = Buffer.from('FLOP_DECODE_POLICY_HASH_V1');
// hp_poui::DecodePolicy, mirrored from infra/miner/vllm-toploc/decode_policy.py: field order,
// widths and enum indices. Every field is required here; nothing is defaulted.
const CLASSES = ['TextGeneration', 'ImageDenoise', 'Rollout', 'ControlLoop'];
const SAMPLING = [['temperature_milli', 4], ['top_p_ppm', 4], ['top_k', 4],
  ['repetition_penalty_ppm', 4], ['beam_width', 2], ['seed', 8]];
const FIELDS = ['version', 'class', 'tokenizer_hash', 'sampling', 'stop_conditions_hash',
  'output_transform', 'class_policy_hash'];

function uint(value, size, name) {
  if (!(typeof value === 'bigint' || Number.isSafeInteger(value)) || value < 0
    || BigInt(value) >= 1n << BigInt(8 * size)) {
    throw new Error(`decode policy ${name} must be a u${8 * size}`);
  }
  const out = Buffer.alloc(size);
  for (let i = 0, rest = BigInt(value); i < size; i++, rest >>= 8n) out[i] = Number(rest & 0xffn);
  return out;
}

function h256(value, name) {
  const raw = typeof value === 'string' ? value.replace(/^0x/, '').toLowerCase() : '';
  if (!/^[0-9a-f]{64}$/.test(raw)) throw new Error(`decode policy ${name} must be 32-byte hex`);
  return Buffer.from(raw, 'hex');
}

function tagged(value, plain, objectKey, encode, name) {
  if (value && typeof value === 'object' && Object.keys(value).length === 1 && objectKey in value) {
    return Buffer.concat([Buffer.from([plain.length]), encode(value[objectKey])]);
  }
  if (!plain.includes(value)) throw new Error(`unknown decode policy ${name} ${JSON.stringify(value)}`);
  return Buffer.from([plain.indexOf(value)]);
}

export function encodeDecodePolicy(policy) {
  const missing = FIELDS.filter(field => !(field in (policy ?? {})));
  const sampling = policy?.sampling;
  if (sampling && typeof sampling === 'object') missing.push(...SAMPLING.map(([f]) => f).filter(f => !(f in sampling)));
  if (missing.length) throw new Error(`decode policy is missing ${missing.join(', ')}`);
  return Buffer.concat([
    uint(policy.version, 2, 'version'),
    tagged(policy.class, CLASSES, 'Other', v => uint(v, 2, 'class.Other'), 'class'),
    h256(policy.tokenizer_hash, 'tokenizer_hash'),
    ...SAMPLING.map(([field, size]) => uint(sampling[field], size, `sampling.${field}`)),
    h256(policy.stop_conditions_hash, 'stop_conditions_hash'),
    tagged(policy.output_transform, ['Identity'], 'TransformId',
      v => h256(v, 'output_transform.TransformId'), 'output_transform'),
    h256(policy.class_policy_hash, 'class_policy_hash'),
  ]);
}

/** 0x-prefixed sha256("FLOP_DECODE_POLICY_HASH_V1" || SCALE(policy)), the on-chain hash. */
export function decodePolicyHash(policy) {
  return `0x${createHash('sha256').update(DOMAIN).update(encodeDecodePolicy(policy)).digest('hex')}`;
}

/** JSON.parse that keeps integers beyond 2^53 (a u64 seed) exact instead of rounding them. */
export function parsePolicy(text) {
  return JSON.parse(text, (_key, value, context) =>
    typeof value === 'number' && !Number.isSafeInteger(value) && /^\d+$/.test(context?.source ?? '')
      ? BigInt(context.source) : value);
}

const serialize = policy => JSON.stringify(policy, (_key, value) =>
  typeof value === 'bigint' ? `@@${value}@@` : value).replace(/"@@(\d+)@@"/g, '$1');

/** The KEY=VALUE lines of a Compose env file, with single-quoted values unwrapped. */
export function parseEnv(text) {
  const env = {};
  for (const line of text.split('\n')) {
    const match = /^([A-Z0-9_]+)=(.*)$/.exec(line);
    if (match) env[match[1]] = match[2].replace(/^'(.*)'$/, '$1');
  }
  return env;
}

function hash32(value, name) {
  const lower = String(value ?? '').toLowerCase();
  if (!/^0x[0-9a-f]{64}$/.test(lower)) throw new Error(`${name} must be a 0x-prefixed 32-byte hash, not ${JSON.stringify(value)}`);
  return lower;
}

/** The MAX_MODEL_LEN/MAX_NEW_TOKENS lines a policy's serving profile fixes, or [] without one. */
export function servingLines(policy) {
  if (policy.serving === undefined) return [];
  const { max_model_len: window, max_output_tokens: output } = policy.serving ?? {};
  if (!Number.isSafeInteger(window) || !Number.isSafeInteger(output) || output < 1 || output > window) {
    throw new Error('decode policy serving profile has no valid max_model_len/max_output_tokens');
  }
  return [`MAX_MODEL_LEN=${window}`, `MAX_NEW_TOKENS=${output}`];
}

/**
 * The policy lines to write for `env`: none when an explicit DECODE_POLICY is kept, apart from the
 * limits a serving profile fixes.
 * `releases()` returns the manifest; `allowlisted(modelHash)` the finalized allowlist.
 */
export async function resolveDecodePolicy(env, { releases, allowlisted, url = RELEASES_URL }) {
  const model = hash32(env.MODEL_HASH, 'MODEL_HASH');
  const pinned = env.DECODE_POLICY_HASH ? hash32(env.DECODE_POLICY_HASH, 'DECODE_POLICY_HASH') : undefined;
  let policy, hash;
  if (env.DECODE_POLICY) {
    if (!pinned) throw new Error('DECODE_POLICY is set without DECODE_POLICY_HASH: set both, or clear DECODE_POLICY to take the published one');
    policy = parsePolicy(env.DECODE_POLICY);
    hash = pinned;
    if (decodePolicyHash(policy) !== hash) {
      throw new Error(`DECODE_POLICY hashes to ${decodePolicyHash(policy)}, not DECODE_POLICY_HASH ${hash}`);
    }
  }
  const allowed = new Set((await allowlisted(model)).map(item => hash32(item, 'allowlisted policy')));
  if (policy) {
    if (!allowed.has(hash)) throw new Error(`the chain does not allowlist decode policy ${hash} for model ${model}`);
    return servingLines(policy);
  }
  const entry = (await releases()).models?.[model];
  if (!entry || typeof entry.decode_policies !== 'object') throw new Error(`${url} publishes no decode policy for MODEL_HASH ${model}`);
  const published = Object.keys(entry.decode_policies);
  for (const candidate of published) {
    // A wrong preimage is refused outright: nothing published under a hash may differ from it.
    const measured = decodePolicyHash(entry.decode_policies[candidate]);
    if (measured !== candidate.toLowerCase()) throw new Error(`${url} lists decode policy ${candidate}, but its JSON hashes to ${measured}`);
  }
  if (pinned) {
    if ((entry.missing_decode_policies ?? []).includes(pinned)) {
      throw new Error(`decode policy ${pinned} has no published preimage; choose one of: ${published.join(', ') || 'none'}`);
    }
    if (!published.includes(pinned)) throw new Error(`${url} publishes no decode policy ${pinned} for model ${model}`);
    if (!allowed.has(pinned)) throw new Error(`the chain does not allowlist decode policy ${pinned} for model ${model}`);
    hash = pinned;
  } else {
    const usable = published.filter(candidate => allowed.has(candidate));
    if (usable.length === 0) throw new Error(`the chain allowlists none of the published decode policies for model ${model} (${published.join(', ')})`);
    if (usable.length > 1) throw new Error(`model ${model} has several allowlisted decode policies; set DECODE_POLICY_HASH to one of: ${usable.join(', ')}`);
    hash = usable[0];
  }
  const json = serialize(entry.decode_policies[hash]);
  // The env file single-quotes the value, so a quote inside could not be written back literally.
  if (json.includes("'")) throw new Error(`decode policy ${hash} contains a single quote`);
  return [`DECODE_POLICY='${json}'`, `DECODE_POLICY_HASH=${hash}`, ...servingLines(entry.decode_policies[hash])];
}

/** The manifest at `url`, parsed losslessly so a u64 seed hashes as published. */
export async function fetchReleases(url, fetchImpl = fetch) {
  // The edge refuses default agents with 403.
  const response = await fetchImpl(url, { headers: { 'User-Agent': 'flop-decode-policy' }, signal: AbortSignal.timeout(15_000) });
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  return parsePolicy(await response.text());
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [envFile] = process.argv.slice(2);
  if (!envFile) throw new Error('usage: decode-policy.mjs <miner env file>');
  const env = parseEnv(readFileSync(envFile, 'utf8'));
  const url = process.env.RELEASES_URL || RELEASES_URL;
  const rpc = process.env.FLOP_RPC || env.FLOP_RPC;
  if (!rpc) throw new Error('FLOP_RPC is not set in the env file');
  const lines = await resolveDecodePolicy(env, {
    url,
    releases: () => fetchReleases(url),
    allowlisted: async model => {
      const { ApiPromise, WsProvider } = await import('@polkadot/api');
      const api = await ApiPromise.create({ provider: new WsProvider(rpc), noInitWarn: true });
      try {
        const finalized = await api.at(await api.rpc.chain.getFinalizedHead());
        const raw = await finalized.query.modelRegistry.allowedDecodePolicies(model);
        return raw.isSome ? Array.from(raw.unwrap(), item => item.toHex()) : [];
      } finally {
        await api.disconnect();
      }
    },
  });
  if (lines.length) console.log(lines.join('\n'));
  else console.error('kept the explicit DECODE_POLICY: it hashes to DECODE_POLICY_HASH and the chain allowlists it');
}
