"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { AuthCard, Notice, PasswordRules } from "@/components/auth/AuthCard";
import { consumeLinkFragment } from "@/lib/linkFragment";
import { apiClient } from "@/services/api";

// Two steps on one page. Asked for with no link, it takes an address and sends the email. Arrived
// at from the link in that email, it holds a short-lived token and takes the new password.
export default function ResetPasswordPage() {
  const [recoveryToken, setRecoveryToken] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const router = useRouter();

  useEffect(() => {
    const link = consumeLinkFragment();
    /* eslint-disable react-hooks/set-state-in-effect -- reading the address bar after mount */
    if (link.failed) setError("That link is invalid or has expired. Request a new one.");
    else if (link.type === "recovery" && link.accessToken) setRecoveryToken(link.accessToken);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  const requestLink = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    setSuccess("");

    try {
      const data = await apiClient.post<{ message: string }>("/api/auth/reset-password", { email });
      setSuccess(data.message);
      setEmail("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reset request failed");
    } finally {
      setLoading(false);
    }
  };

  const setNewPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!recoveryToken) return;
    setError("");

    if (password !== confirmPassword) {
      setError("The passwords do not match.");
      return;
    }

    setLoading(true);
    try {
      await apiClient.put("/api/auth/update-profile", { password }, { token: recoveryToken });
      // The link signed the user in for the length of this one step; end that session so the new
      // password is what gets them in next time.
      await apiClient.post("/api/auth/signout", undefined, { token: recoveryToken }).catch(() => {});
      setRecoveryToken(null);
      setSuccess("Password updated. Redirecting to sign in...");
      setTimeout(() => router.push("/auth/login"), 1500);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Password update failed");
    } finally {
      setLoading(false);
    }
  };

  if (recoveryToken) {
    return (
      <AuthCard title="Choose a new password">
        {error && <Notice kind="error">{error}</Notice>}

        <form onSubmit={setNewPassword} className="space-y-4">
          <div className="form-control">
            <label htmlFor="password" className="label">
              <span className="label-text">New password</span>
            </label>
            <input
              id="password"
              type="password"
              autoComplete="new-password"
              className="input input-bordered w-full"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
            <PasswordRules />
          </div>

          <div className="form-control">
            <label htmlFor="confirm-password" className="label">
              <span className="label-text">Confirm new password</span>
            </label>
            <input
              id="confirm-password"
              type="password"
              autoComplete="new-password"
              className="input input-bordered w-full"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
            />
          </div>

          <button type="submit" className="btn btn-primary w-full" disabled={loading}>
            {loading ? "Saving..." : "Save password"}
          </button>
        </form>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Reset password">
      <p className="mb-4 text-center text-base-content/70">
        Enter your email address and we&apos;ll send you a link to reset your password.
      </p>

      {error && <Notice kind="error">{error}</Notice>}
      {success && <Notice kind="success">{success}</Notice>}

      <form onSubmit={requestLink} className="space-y-4">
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

        <button type="submit" className="btn btn-primary w-full" disabled={loading}>
          {loading ? "Sending..." : "Send reset link"}
        </button>
      </form>

      <div className="divider">OR</div>

      <p className="text-center">
        Remember your password?{" "}
        <Link href="/auth/login" className="link link-primary">
          Sign in
        </Link>
      </p>
    </AuthCard>
  );
}
