"use client";

import { useState } from "react";
import Link from "next/link";
import { AuthCard, Notice, PasswordRules } from "@/components/auth/AuthCard";
import { apiClient } from "@/services/api";

export default function SignupPage() {
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");

    if (password !== confirmPassword) {
      setError("The passwords do not match.");
      return;
    }

    setLoading(true);
    try {
      const data = await apiClient.post<{ message: string }>("/api/auth/signup", {
        email,
        full_name: fullName,
        password,
      });
      setDone(data.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    } finally {
      setLoading(false);
    }
  };

  if (done) {
    return (
      <AuthCard title="Check your email">
        <Notice kind="success">{done}</Notice>
        <Link href="/auth/login" className="btn btn-primary w-full">
          Go to sign in
        </Link>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Create an account">
      {error && <Notice kind="error">{error}</Notice>}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="form-control">
          <label htmlFor="full-name" className="label">
            <span className="label-text">Full name</span>
          </label>
          <input
            id="full-name"
            type="text"
            autoComplete="name"
            maxLength={100}
            className="input input-bordered w-full"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            required
          />
        </div>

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
            <span className="label-text">Confirm password</span>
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
          {loading ? "Creating account..." : "Sign up"}
        </button>
      </form>

      <div className="divider">OR</div>

      <p className="text-center">
        Already have an account?{" "}
        <Link href="/auth/login" className="link link-primary">
          Sign in
        </Link>
      </p>
    </AuthCard>
  );
}
