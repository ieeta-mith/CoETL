// The browser's connection to the CoETL API. It holds the access token once a user has signed in
// and sends it with every request; nothing else in the application builds an HTTP call by hand.

type ErrorDetail = string | { msg?: string }[];

interface RequestOptions {
  // Send this token instead of the signed-in user's: used by the one flow where the credential is
  // not a session, a password-reset link.
  token?: string;
}

// The API answers a rejected field with a list and anything else with a sentence. Both become a
// sentence here, and the "Value error, " prefix pydantic puts on a custom rule is dropped.
function describe(detail: ErrorDetail | undefined, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item) => (item.msg ?? "").replace(/^Value error, /, ""))
      .filter(Boolean)
      .join(". ");
  }
  return fallback;
}

class ApiClient {
  private baseURL = process.env.NEXT_PUBLIC_API_URL || "";
  private token: string | null = null;
  private onAuthError?: () => void;

  setAuth(token: string | null, onAuthError?: () => void) {
    this.token = token;
    this.onAuthError = onAuthError;
  }

  // Sends a request with the signed-in user's token, and ends the session on a 401 that token earned.
  private async send(
    method: string,
    endpoint: string,
    init: { body?: BodyInit; json?: boolean },
    options: RequestOptions
  ): Promise<Response> {
    const token = options.token ?? this.token;
    const headers: Record<string, string> = {};
    if (init.json) headers["Content-Type"] = "application/json";
    if (token) headers.Authorization = `Bearer ${token}`;

    let response: Response;
    try {
      response = await fetch(`${this.baseURL}${endpoint}`, { method, headers, body: init.body });
    } catch {
      throw new Error("Could not reach the CoETL API. Check that it is running and that its address is right.");
    }

    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      // A 401 on a request that carried the signed-in user's own token means the session is over.
      // On a sign-in or a one-off token it is just the answer, and the caller shows it.
      if (response.status === 401 && token && token === this.token && this.onAuthError) {
        this.onAuthError();
      }
      // Without an address the request goes to the web server itself, which answers a path it does not
      // serve with a page, not with the API's JSON. That is a setup mistake, and worth saying so.
      const fallback = this.baseURL
        ? `Request failed (${response.status})`
        : `Request failed (${response.status}). NEXT_PUBLIC_API_URL is not set, so the web app is not talking to the API.`;
      throw new Error(describe(data.detail, fallback));
    }
    return response;
  }

  private async request<T>(
    method: string,
    endpoint: string,
    body?: unknown,
    options: RequestOptions = {}
  ): Promise<T> {
    const response = await this.send(
      method,
      endpoint,
      { body: body === undefined ? undefined : JSON.stringify(body), json: body !== undefined },
      options
    );
    return response.json();
  }

  // Uploads one file as multipart form data. The browser sets the content type, boundary included.
  async upload<T = unknown>(endpoint: string, file: File, options: RequestOptions = {}): Promise<T> {
    const form = new FormData();
    form.append("file", file);
    const response = await this.send("POST", endpoint, { body: form }, options);
    return response.json();
  }

  // Fetches a file the API serves, to be saved by the browser.
  async download(endpoint: string, options: RequestOptions = {}): Promise<Blob> {
    const response = await this.send("GET", endpoint, {}, options);
    return response.blob();
  }

  get<T = unknown>(endpoint: string, options?: RequestOptions) {
    return this.request<T>("GET", endpoint, undefined, options);
  }

  post<T = unknown>(endpoint: string, body?: unknown, options?: RequestOptions) {
    return this.request<T>("POST", endpoint, body ?? {}, options);
  }

  put<T = unknown>(endpoint: string, body?: unknown, options?: RequestOptions) {
    return this.request<T>("PUT", endpoint, body ?? {}, options);
  }

  delete<T = unknown>(endpoint: string, options?: RequestOptions) {
    return this.request<T>("DELETE", endpoint, undefined, options);
  }
}

export const apiClient = new ApiClient();
