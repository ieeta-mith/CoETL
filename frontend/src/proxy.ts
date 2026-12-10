import { NextRequest, NextResponse } from "next/server";

// A fresh nonce per request, so a script tag not carrying it - one an attacker injected - is
// refused by the browser whatever else the page's markup says. Next.js's own scripts (the
// framework runtime, the hydration payload) pick up this same nonce automatically because it
// reads the Content-Security-Policy header this proxy sets.
//
// style-src keeps 'unsafe-inline' alongside the nonce: the editor's drag-and-drop renders
// `style="transform: …"` as a literal attribute during server rendering, which a nonce cannot
// cover - only a `<style>` element can carry one. A CSP3 browser ignores 'unsafe-inline' whenever
// a nonce is present, so this is not a wider policy for anything that already supports nonces.
function contentSecurityPolicy(nonce: string): string {
  const apiOrigin = (() => {
    try {
      return new URL(process.env.NEXT_PUBLIC_API_URL ?? "").origin;
    } catch {
      return "";
    }
  })();

  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    `connect-src 'self'${apiOrigin ? ` ${apiOrigin}` : ""}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const csp = contentSecurityPolicy(nonce);

  // Set on the request too: Next reads the nonce back off its own request headers while
  // rendering, which is how its injected scripts end up carrying it.
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  // Next's own static assets are hashed by content and served from the application's own
  // origin; the policy does not change what they may do, so there is nothing to compute a nonce
  // for.
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
