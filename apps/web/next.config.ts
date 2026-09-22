import { join } from 'node:path';

import type { NextConfig } from 'next';

const nextConfig: NextConfig = {
  // Ship a server that carries only what it imports, rather than the whole
  // workspace. Without this the container needs `node_modules` at runtime —
  // which in this repo means the *root* `node_modules`, hoisted across four
  // packages, and an image several hundred megabytes larger than the app.
  output: 'standalone',

  // Tracing has to start at the workspace root or it stops at `apps/web` and
  // leaves out `@toktok/api-client`, `@toktok/contracts` and `@toktok/tokens`
  // — which are symlinks into `packages/`, not published dependencies. The
  // build succeeds either way; the container then fails at startup on a
  // module it cannot find, which is a poor place to learn about it.
  outputFileTracingRoot: join(import.meta.dirname, '../..'),
};

export default nextConfig;
