// The links in the emails the auth service sends (confirm an address, reset a password) bring the
// user back with the outcome in the URL fragment: a short-lived token on success, an error code
// otherwise. A fragment is never sent to a server, but it stays in the address bar and the
// history, so it is read once and removed as soon as the page has it.

export interface LinkFragment {
  type: string | null;
  accessToken: string | null;
  failed: boolean;
}

export function consumeLinkFragment(): LinkFragment {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const result: LinkFragment = {
    type: params.get("type"),
    accessToken: params.get("access_token"),
    failed: params.has("error") || params.has("error_code"),
  };
  if (window.location.hash) {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }
  return result;
}
