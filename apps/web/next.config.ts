import { join } from 'node:path';

import type { NextConfig } from 'next';

const nextConfig: NextConfig = {
  // `standalone` only when something asks for it, which in practice means the
  // Docker image.
  //
  // It ships a server carrying only what it imports rather than the whole
  // workspace. Without it the container needs `node_modules` at runtime —
  // which in this repo means the *root* `node_modules`, hoisted across four
  // packages, and an image several hundred megabytes larger than the app. So
  // `apps/web/Dockerfile` sets this and copies `.next/standalone`.
  //
  // It is conditional because Amplify Hosting cannot deploy that output.
  // Amplify's own Next.js adapter reads the default `.next` layout and writes
  // the `deploy-manifest.json` its deployment step requires; `standalone`
  // produces a different shape, and the build then *succeeds* and the deploy
  // fails on a missing file:
  //
  //     CustomerError: Failed to find the deploy-manifest.json file in the
  //     build output.
  //
  // Unset rather than some other value: `undefined` is what Next treats as
  // the default, and naming a mode here would be inventing a third one.
  output: process.env.WEB_OUTPUT_STANDALONE === '1' ? 'standalone' : undefined,

  // Tracing has to start at the workspace root or it stops at `apps/web` and
  // leaves out `@toktok/api-client`, `@toktok/contracts` and `@toktok/tokens`
  // — which are symlinks into `packages/`, not published dependencies. The
  // build succeeds either way; the container then fails at startup on a
  // module it cannot find, which is a poor place to learn about it.
  outputFileTracingRoot: join(import.meta.dirname, '../..'),
};

export default nextConfig;
