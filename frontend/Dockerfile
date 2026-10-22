# CoETL web image.
#
# Node 24 (a long-term-support line) on Alpine, pinned to a patch release so a rebuild installs
# the same runtime. Next.js 16 needs 20.9 or later.
#
# Three stages: `build` compiles the app with every dependency, `prod-deps` installs only what
# the running server needs, and `runtime` combines the compiled output with those. The compiler,
# the linter and their dependency trees never reach the image that gets deployed.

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


FROM base AS prod-deps

COPY package.json package-lock.json ./
RUN npm ci --omit=dev && npm cache clean --force


FROM base AS runtime

ENV NODE_ENV=production

COPY --from=prod-deps --chown=node:node /app/node_modules ./node_modules
COPY --from=build --chown=node:node /app/.next ./.next
COPY --chown=node:node package.json next.config.ts ./

# The base image ships an unprivileged `node` user; nothing the server does needs root.
USER node

EXPOSE 3000

# The production server, not `next dev`: the dev server compiles on demand, ships its error
# overlay and source maps to the browser, and holds the source tree open.
CMD ["node_modules/.bin/next", "start", "--hostname", "0.0.0.0", "--port", "3000"]
