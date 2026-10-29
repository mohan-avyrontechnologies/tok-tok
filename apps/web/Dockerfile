# The Next.js app.
#
# Built from the repository root, not from `apps/web`: the app imports three
# workspace packages by symlink, and a build context that starts here cannot
# see them. Every path below is therefore relative to the root, and
# `render.yaml` sets `dockerContext: .` to match.

FROM node:22-slim AS deps

WORKDIR /repo

# Manifests only, so this layer is reused whenever nothing was installed.
# npm needs every workspace's package.json to resolve the tree at all.
COPY package.json package-lock.json ./
COPY apps/web/package.json apps/web/
COPY apps/mobile/package.json apps/mobile/
COPY packages/api-client/package.json packages/api-client/
COPY packages/contracts/package.json packages/contracts/
COPY packages/tokens/package.json packages/tokens/

# `--ignore-scripts` keeps the mobile app's native postinstall hooks out of a
# container that will never run them.
RUN npm ci --ignore-scripts


FROM node:22-slim AS build

WORKDIR /repo
COPY --from=deps /repo/node_modules node_modules
COPY . .

# `tokens` compiles to `dist`, and the web app imports it from there. Metro
# reads its TypeScript directly, so a mobile build does not need this step —
# which is exactly how the missing build went unnoticed until an EAS builder
# ran `npm install` and nothing else.
RUN npm run build --workspace @toktok/tokens

# Baked into the bundle at build time, not read at runtime: `NEXT_PUBLIC_*`
# is inlined by the compiler. Changing the API URL means rebuilding this
# image, which is why render.yaml passes it as a build argument.
ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_WS_URL
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_PUBLIC_WS_URL=$NEXT_PUBLIC_WS_URL \
    NEXT_TELEMETRY_DISABLED=1

# This image is the one thing that wants `output: 'standalone'`, so it is the
# thing that asks for it. The runtime stage below copies `.next/standalone`
# and fails to start without it; `next.config.ts` explains why it cannot
# simply be on for everybody.
ENV WEB_OUTPUT_STANDALONE=1

RUN npm run build --workspace @toktok/web


FROM node:22-slim AS runtime

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000

WORKDIR /app

# Not root. The app serves the public internet and has no reason to be able
# to write to its own code.
RUN useradd --system --uid 1001 --create-home nextjs

# `standalone` puts a self-contained server here, with the workspace layout
# preserved — hence the nested path. `static` and `public` are not traced
# into it and have to be placed by hand.
COPY --from=build --chown=nextjs:nextjs /repo/apps/web/.next/standalone ./
COPY --from=build --chown=nextjs:nextjs /repo/apps/web/.next/static ./apps/web/.next/static
COPY --from=build --chown=nextjs:nextjs /repo/apps/web/public ./apps/web/public

USER nextjs
EXPOSE 3000

# Bind every interface, explicitly.
#
# Next's standalone server listens on `process.env.HOSTNAME` and falls back to
# 0.0.0.0 only when it is unset — and every Kubernetes-derived platform sets
# HOSTNAME to the *pod name*. So the server came up bound to one interface
# named after a pod, the platform's port probe took five minutes to find it on
# the first deploy, and after the container hibernated and woke it never found
# it at all. The symptom is a service the dashboard calls live, whose logs say
# "Ready", answering every request with 502.
#
# PORT is left to the platform, which supplies it; this only fixes the address.
ENV HOSTNAME=0.0.0.0

CMD ["node", "apps/web/server.js"]
