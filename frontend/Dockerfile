# CoETL web image.
#
# Node 24 (a long-term-support line) on Alpine, pinned to a patch release so a rebuild installs
# the same runtime. Next.js 16 needs 20.9 or later.
#
# Two stages: `build` compiles the app with every dependency, and `runtime` carries only
# `output: "standalone"`'s own result - a `server.js` with a tree-shaken `node_modules` already
# inside it. Neither the compiler, the linter, their dependency trees, nor a second `npm ci`
# reaches the image that gets deployed.

FROM node:24.22.1-alpine3.24 AS base

ENV NEXT_TELEMETRY_DISABLED=1

WORKDIR /app


FROM base AS build

# Anything named NEXT_PUBLIC_* is written into the browser bundle when the app is built, so the
# address of the API has to be known here rather than when the container starts.
ARG NEXT_PUBLIC_API_URL
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build


FROM base AS runtime

ENV NODE_ENV=production
ENV HOSTNAME="0.0.0.0"
ENV PORT=3000

# Standalone output does not include static assets - Next.js keeps them out so an edge cache can
# hold them separately - so they are copied in beside the server that would otherwise serve them.
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static

# The base image ships an unprivileged `node` user; nothing the server does needs root.
USER node

EXPOSE 3000

# The production server, not `next dev`: the dev server compiles on demand, ships its error
# overlay and source maps to the browser, and holds the source tree open.
CMD ["node", "server.js"]
