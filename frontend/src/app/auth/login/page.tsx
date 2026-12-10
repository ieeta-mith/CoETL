"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { AuthCard, Notice } from "@/components/auth/AuthCard";
import { useAuth, type User } from "@/contexts/AuthContext";
import { consumeLinkFragment } from "@/lib/linkFragment";
import { apiClient } from "@/services/api";

interface SignInResponse {
  access_token: string;
  user: User;
}

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const router = useRouter();
  const { login, isAuthenticated } = useAuth();

  useEffect(() => {
    if (isAuthenticated) router.replace("/dashboard");
  }, [isAuthenticated, router]);

  // The link in the confirmation email lands here.
  useEffect(() => {
    const link = consumeLinkFragment();
    /* eslint-disable react-hooks/set-state-in-effect -- reading the address bar after mount */
    if (link.failed) setError("That link is invalid or has expired.");
    else if (link.accessToken) setNotice("Email address confirmed. You can now sign in.");
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    setNotice("");

    try {
      const data = await apiClient.post<SignInResponse>("/api/auth/signin", { email, password });
      login(data.access_token, data.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthCard title="Sign in">
      {error && <Notice kind="error">{error}</Notice>}
      {notice && <Notice kind="success">{notice}</Notice>}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="form-control">
          <label htmlFor="email" className="label">
            <span className="label-text">Email</span>
          </label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            className="input input-bordered w-full"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>

        <div className="form-control">
          <label htmlFor="password" className="label">
            <span className="label-text">Password</span>
          </label>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            className="input input-bordered w-full"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>

        <button type="submit" className="btn btn-primary w-full" disabled={loading}>
          {loading ? "Signing in..." : "Sign in"}
        </button>
      </form>

      <div className="divider">OR</div>

      <div className="space-y-2 text-center">
        <p>
          <Link href="/auth/reset-password" className="link link-primary">
            Forgot your password?
          </Link>
        </p>
        <p>
          Don&apos;t have an account?{" "}
          <Link href="/auth/signup" className="link link-primary">
            Sign up
          </Link>
        </p>
      </div>
    </AuthCard>
  );
}
