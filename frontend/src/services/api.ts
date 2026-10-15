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

  private async request<T>(
    method: string,
    endpoint: string,
    body?: unknown,
    options: RequestOptions = {}
  ): Promise<T> {
    const token = options.token ?? this.token;
    const headers: Record<string, string> = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (token) headers.Authorization = `Bearer ${token}`;

    const response = await fetch(`${this.baseURL}${endpoint}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });

    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      // A 401 on a request that carried the signed-in user's own token means the session is over.
      // On a sign-in or a one-off token it is just the answer, and the caller shows it.
      if (response.status === 401 && token && token === this.token && this.onAuthError) {
        this.onAuthError();
      }
      throw new Error(describe(data.detail, `Request failed (${response.status})`));
    }

    return response.json();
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
