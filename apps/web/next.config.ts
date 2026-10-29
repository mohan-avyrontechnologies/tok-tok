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
  // Otherwise `export`: a directory of HTML, served from static hosting with
  // no server at all.
  //
  // Every one of the sixteen routes builds as `○ (Static)` — the whole app is
  // client-rendered against the API, and nothing in it needs a request on the
  // server. Checked rather than assumed before switching: no route handlers,
  // no middleware, no server actions, no `next/headers`, no `next/image`, no
  // dynamic segments, and no `redirects`/`rewrites`/`headers` here. Those are
  // the things `export` refuses, and the app uses none of them.
  //
  // What that buys is the whole SSR tier. On Amplify this is `WEB` rather than
  // `WEB_COMPUTE`: files on a CDN instead of a Node server kept running to
  // hand back pages it prerendered at build time anyway.
  //
  // Add any of the features above and this has to become `standalone` again —
  // the build will say so rather than failing quietly, because `export` is an
  // error at build time on an unsupported feature, not a silent fallback.
  output: process.env.WEB_OUTPUT_STANDALONE === '1' ? 'standalone' : 'export',

  // Tracing has to start at the workspace root or it stops at `apps/web` and
  // leaves out `@toktok/api-client`, `@toktok/contracts` and `@toktok/tokens`
  // — which are symlinks into `packages/`, not published dependencies. The
  // build succeeds either way; the container then fails at startup on a
  // module it cannot find, which is a poor place to learn about it.
  outputFileTracingRoot: join(import.meta.dirname, '../..'),
};

export default nextConfig;
