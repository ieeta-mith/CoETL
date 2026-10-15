# CoETL web

The CoETL web application: Next.js (App Router), React, Tailwind CSS and daisyUI.

Requires Node 24.

```
npm ci            # install exactly what package-lock.json records
npm run dev       # development server on http://localhost:3000
npm run lint      # eslint
npm run typecheck # tsc --noEmit
npm run build     # production build
npm start         # serve the production build
```

The deployed image is built from `Dockerfile` and runs the production server as an unprivileged
user. From the repository root:

```
docker compose build coetl-web
```

Any `NEXT_PUBLIC_*` variable is inlined into the browser bundle at build time and is therefore
public. Nothing secret belongs in one. `NEXT_PUBLIC_API_URL` is the address the browser reaches the
API on; set it before `npm run build` or `npm run dev`, and pass it as a build argument to the
image (Compose does this from `.env`).
