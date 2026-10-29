/**
 * Regenerates the TypeScript contract from the Python backend.
 *
 * Pydantic models -> OpenAPI 3.1 + JSON Schema -> TypeScript. Nothing under
 * `packages/api-client/src/generated` or `packages/contracts/src/generated`
 * is hand-written, and CI runs this with `--check` so a renamed field breaks
 * the build rather than production.
 *
 *   node scripts/generate-client.mjs          regenerate in place
 *   node scripts/generate-client.mjs --check  fail if the output would change
 */
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync, existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import openapiTS, { astToString } from 'openapi-typescript';
import { compile } from 'json-schema-to-typescript';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const check = process.argv.includes('--check');

const BANNER = `/**
 * GENERATED FILE — DO NOT EDIT.
 *
 * Produced by \`npm run generate\` from the Pydantic models in
 * services/api. Change the Python models, then regenerate.
 */
`;

/** Write, or in --check mode record that the file would have changed. */
const drift = [];
function emit(path, contents) {
  const full = resolve(repoRoot, path);
  const existing = existsSync(full) ? readFileSync(full, 'utf8') : null;
  if (existing === contents) return;
  if (check) {
    drift.push(path);
    return;
  }
  mkdirSync(dirname(full), { recursive: true });
  writeFileSync(full, contents, 'utf8');
  process.stdout.write(`generated ${path}\n`);
}

// 1. Export OpenAPI + socket JSON Schema from the running Python models.
//    `uv run` so the script uses the workspace environment, not whatever
//    Python happens to be on PATH.
//
//    How uv itself is reached has to be discovered, because the two places
//    this runs install it two different ways. On a developer machine here it
//    came from pip, so it is a module of the Python on PATH and `python -m uv`
//    works — which is what every `uv` call in package.json assumes. On a CI
//    runner `astral-sh/setup-uv` drops a standalone binary on PATH and
//    installs no module, so `python -m uv` fails with:
//
//        /usr/bin/python: No module named uv
//
//    That failed every run of `generate:check` on main for at least four days.
//    It fails loudly and in the right job, so it was not dangerous — it was
//    simply never the thing anybody was looking at.
//
//    The binary is tried first because it is the form uv ships itself.
function uvCommand() {
  for (const candidate of [
    { file: 'uv', args: [] },
    { file: 'python', args: ['-m', 'uv'] },
    { file: 'python3', args: ['-m', 'uv'] },
  ]) {
    try {
      execFileSync(candidate.file, [...candidate.args, '--version'], { stdio: 'ignore' });
      return candidate;
    } catch {
      // Not this one. A missing interpreter and a missing module both land
      // here, and neither is worth distinguishing: the next candidate is the
      // answer either way.
    }
  }
  throw new Error(
    'Could not run uv. Tried `uv`, `python -m uv` and `python3 -m uv`. ' +
      'Install uv (https://docs.astral.sh/uv/) or add it to PATH.',
  );
}

const uv = uvCommand();
execFileSync(uv.file, [...uv.args, 'run', 'python', 'scripts/export_schemas.py'], {
  cwd: repoRoot,
  stdio: check ? 'pipe' : 'inherit',
});

// 2. REST types from the OpenAPI document.
const openapiPath = resolve(repoRoot, 'packages/api-client/openapi.json');
const ast = await openapiTS(readFileSync(openapiPath, 'utf8'), {
  alphabetize: true,
  emptyObjectsUnknown: true,
});
emit('packages/api-client/src/generated/schema.ts', BANNER + astToString(ast));

// 3. Socket payload types, plus the event-name constants.
const socket = JSON.parse(
  readFileSync(resolve(repoRoot, 'packages/contracts/socket-events.json'), 'utf8'),
);

const payloadTypes = await compile(socket.schema, 'SocketPayloadRegistry', {
  bannerComment: '',
  additionalProperties: false,
  style: { singleQuote: true },
});

const eventEntries = (obj) =>
  Object.entries(obj)
    .map(([event, model]) => `  '${event}': ${model};`)
    .join('\n');

const eventsModule = `${BANNER}
${payloadTypes}
/** Events the server emits, mapped to their payload type. */
export interface ServerEvents {
${eventEntries(socket.serverEvents)}
}

/** Events the server accepts, mapped to their payload type. */
export interface ClientEvents {
${eventEntries(socket.clientEvents)}
}

export const SERVER_EVENTS = ${JSON.stringify(Object.keys(socket.serverEvents), null, 2)} as const;
export const CLIENT_EVENTS = ${JSON.stringify(Object.keys(socket.clientEvents), null, 2)} as const;

export type ServerEventName = keyof ServerEvents;
export type ClientEventName = keyof ClientEvents;
`;

emit('packages/contracts/src/generated/events.ts', eventsModule);

if (check && drift.length > 0) {
  process.stderr.write(
    `\nGenerated client is out of date. These files would change:\n` +
      drift.map((p) => `  ${p}`).join('\n') +
      `\n\nRun \`npm run generate\` and commit the result.\n`,
  );
  process.exit(1);
}

process.stdout.write(check ? 'generated client is up to date\n' : 'done\n');
